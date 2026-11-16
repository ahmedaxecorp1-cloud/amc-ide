/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import * as fs from 'fs';
import { dirname, join } from '../../../base/common/path.js';
import { IEncryptionMainService } from '../../encryption/common/encryptionService.js';
import { IEnvironmentMainService } from '../../environment/electron-main/environmentMainService.js';
import { ILogService } from '../../log/common/log.js';
import { redactNexusSecrets } from '../common/nexusRedaction.js';
import { isNexusProviderId, NexusProviderId } from '../common/nexusTypes.js';

interface ICredentialFileEntry {
	readonly ciphertext: string;
	readonly updatedAt: number;
}

interface ICredentialFilePayload {
	readonly version: 1;
	readonly entries: Partial<Record<NexusProviderId, ICredentialFileEntry>>;
}

/**
 * Persists official provider API keys exclusively as OS-encrypted ciphertexts (DPAPI on Windows)
 * via Electron safeStorage, never writing raw credentials or placing secrets in SQLite/renderer state.
 */
export class NexusCredentialStore {

	private readonly filePath: string;
	private writeQueue: Promise<void> = Promise.resolve();

	constructor(
		private readonly encryptionMainService: IEncryptionMainService,
		private readonly environmentMainService: IEnvironmentMainService,
		private readonly logService: ILogService
	) {
		this.filePath = join(this.environmentMainService.userDataPath, 'nexus', 'credentials.dpapi.json');
	}

	async saveKey(providerId: NexusProviderId, rawKey: string): Promise<boolean> {
		const cleaned = rawKey.trim();
		if (!cleaned) {
			throw new Error('Cannot save empty API key.');
		}

		const available = await this.encryptionMainService.isEncryptionAvailable();
		if (!available) {
			this.logService.warn('[nexus] OS safeStorage encryption unavailable; keeping API key in backend RAM only.');
			return false;
		}

		const ciphertext = await this.encryptionMainService.encrypt(cleaned);
		await this.enqueueWrite(async () => {
			const payload = await this.readPayload();
			const updated: ICredentialFilePayload = {
				version: 1,
				entries: {
					...payload.entries,
					[providerId]: {
						ciphertext,
						updatedAt: Date.now()
					}
				}
			};
			await this.writePayload(updated);
		});
		return true;
	}

	async deleteKey(providerId: NexusProviderId): Promise<void> {
		await this.enqueueWrite(async () => {
			const payload = await this.readPayload();
			if (!payload.entries[providerId]) {
				return;
			}
			const nextEntries: Partial<Record<NexusProviderId, ICredentialFileEntry>> = { ...payload.entries };
			delete nextEntries[providerId];
			await this.writePayload({
				version: 1,
				entries: nextEntries
			});
		});
	}

	async loadAllKeys(): Promise<Map<NexusProviderId, string>> {
		const resolved = new Map<NexusProviderId, string>();
		let available = false;
		try {
			available = await this.encryptionMainService.isEncryptionAvailable();
		} catch (error) {
			this.logService.warn('[nexus] Failed checking OS safeStorage availability:', error instanceof Error ? redactNexusSecrets(error.message) : String(error));
			return resolved;
		}

		if (!available) {
			return resolved;
		}

		const payload = await this.readPayload();
		for (const [key, entry] of Object.entries(payload.entries)) {
			if (!isNexusProviderId(key) || !entry || typeof entry.ciphertext !== 'string') {
				continue;
			}
			try {
				const decrypted = (await this.encryptionMainService.decrypt(entry.ciphertext)).trim();
				if (decrypted.length > 0) {
					resolved.set(key, decrypted);
				}
			} catch (error) {
				const safeErr = error instanceof Error ? redactNexusSecrets(error.message) : String(error);
				this.logService.warn(`[nexus] Unable to decrypt stored credential for provider=${key}: ${safeErr}`);
			}
		}

		return resolved;
	}

	private async enqueueWrite(operation: () => Promise<void>): Promise<void> {
		const next = this.writeQueue.then(operation, operation);
		this.writeQueue = next.catch(() => { /* Errors propagate to caller */ });
		return next;
	}

	private async readPayload(): Promise<ICredentialFilePayload> {
		try {
			const raw = await fs.promises.readFile(this.filePath, 'utf8');
			const parsed = JSON.parse(raw) as Partial<ICredentialFilePayload>;
			if (parsed && parsed.version === 1 && parsed.entries && typeof parsed.entries === 'object') {
				return {
					version: 1,
					entries: parsed.entries
				};
			}
		} catch (error) {
			const nodeError = error as NodeJS.ErrnoException;
			if (nodeError.code !== 'ENOENT') {
				this.logService.warn('[nexus] Failed reading DPAPI credential store:', redactNexusSecrets(String(error)));
			}
		}
		return { version: 1, entries: {} };
	}

	private async writePayload(payload: ICredentialFilePayload): Promise<void> {
		const dir = dirname(this.filePath);
		await fs.promises.mkdir(dir, { recursive: true });
		const tempPath = `${this.filePath}.tmp`;
		await fs.promises.writeFile(tempPath, JSON.stringify(payload, null, 2), { encoding: 'utf8', mode: 0o600 });
		await fs.promises.rename(tempPath, this.filePath);
	}
}
