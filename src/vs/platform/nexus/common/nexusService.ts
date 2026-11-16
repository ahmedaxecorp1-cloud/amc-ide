/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { Emitter, Event } from '../../../base/common/event.js';
import { Disposable } from '../../../base/common/lifecycle.js';
import { generateUuid } from '../../../base/common/uuid.js';
import { localize } from '../../../nls.js';
import { createDecorator } from '../../instantiation/common/instantiation.js';
import { ILogService } from '../../log/common/log.js';
import { IStorageService, StorageScope, StorageTarget } from '../../storage/common/storage.js';
import { INexusMainBridgeService } from './nexusIpc.js';
import {
	getNexusProviderDescriptor,
	INexusBackendHealth,
	INexusProviderDescriptor,
	INexusTurn,
	isNexusProviderId,
	NEXUS_PROVIDERS,
	NexusProviderId
} from './nexusTypes.js';

export const INexusService = createDecorator<INexusService>('nexusService');

const NEXUS_ACTIVE_PROVIDER_STORAGE_KEY = 'nexus.activeProvider';

export interface INexusService {
	readonly _serviceBrand: undefined;

	readonly onDidChangeActiveProvider: Event<NexusProviderId>;
	readonly onDidChangeTurns: Event<readonly INexusTurn[]>;
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth>;

	getProviders(): readonly INexusProviderDescriptor[];
	getActiveProvider(): NexusProviderId;
	setActiveProvider(providerId: NexusProviderId): void;
	getBackendHealth(): INexusBackendHealth;
	refreshBackendHealth(): Promise<INexusBackendHealth>;
	getTurns(): readonly INexusTurn[];
	submitRequest(prompt: string): Promise<void>;
	clearSession(): void;
}

export class NexusClientServiceBase extends Disposable implements INexusService {

	declare readonly _serviceBrand: undefined;

	private readonly _onDidChangeActiveProvider = this._register(new Emitter<NexusProviderId>());
	readonly onDidChangeActiveProvider: Event<NexusProviderId> = this._onDidChangeActiveProvider.event;

	private readonly _onDidChangeTurns = this._register(new Emitter<readonly INexusTurn[]>());
	readonly onDidChangeTurns: Event<readonly INexusTurn[]> = this._onDidChangeTurns.event;

	private readonly _onDidChangeBackendHealth = this._register(new Emitter<INexusBackendHealth>());
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth> = this._onDidChangeBackendHealth.event;

	private _activeProvider: NexusProviderId;
	private _turns: INexusTurn[] = [];
	private _backendHealth: INexusBackendHealth;
	private _disposed = false;

	constructor(
		private readonly bridge: INexusMainBridgeService,
		private readonly storageService: IStorageService,
		private readonly logService: ILogService
	) {
		super();

		const storedProvider = this.storageService.get(NEXUS_ACTIVE_PROVIDER_STORAGE_KEY, StorageScope.PROFILE);
		this._activeProvider = isNexusProviderId(storedProvider) ? storedProvider : 'openai';

		this._backendHealth = {
			phase: 1,
			state: 'unconfigured_phase_1',
			backendSupervisorConfigured: false,
			configuredProviders: [],
			electronSecurityPreserved: true,
			message: localize('nexus.health.initial', "Phase 1 desktop foundation active. Live Model Gateway and API-key vault begin in Phase 2."),
			checkedAt: Date.now()
		};
	}

	override dispose(): void {
		this._disposed = true;
		super.dispose();
	}

	getProviders(): readonly INexusProviderDescriptor[] {
		return NEXUS_PROVIDERS;
	}

	getActiveProvider(): NexusProviderId {
		return this._activeProvider;
	}

	setActiveProvider(providerId: NexusProviderId): void {
		if (!isNexusProviderId(providerId) || this._activeProvider === providerId) {
			return;
		}
		this._activeProvider = providerId;
		this.storageService.store(NEXUS_ACTIVE_PROVIDER_STORAGE_KEY, providerId, StorageScope.PROFILE, StorageTarget.USER);
		this._onDidChangeActiveProvider.fire(providerId);
		this.logService.info(`[nexus] Active provider changed to ${providerId}`);
	}

	getBackendHealth(): INexusBackendHealth {
		return this._backendHealth;
	}

	async refreshBackendHealth(): Promise<INexusBackendHealth> {
		try {
			const health = await this.bridge.getBackendHealth();
			if (!this._disposed) {
				this._backendHealth = health;
				this._onDidChangeBackendHealth.fire(health);
			}
			return health;
		} catch (error) {
			this.logService.error('[nexus] Failed to retrieve backend health via IPC', error);
			const degradedHealth: INexusBackendHealth = {
				phase: 1,
				state: 'error',
				backendSupervisorConfigured: false,
				configuredProviders: [],
				electronSecurityPreserved: true,
				message: localize('nexus.health.ipcError', "Unable to query main-process NEXUS bridge."),
				checkedAt: Date.now()
			};
			if (!this._disposed) {
				this._backendHealth = degradedHealth;
				this._onDidChangeBackendHealth.fire(degradedHealth);
			}
			return degradedHealth;
		}
	}

	getTurns(): readonly INexusTurn[] {
		return this._turns;
	}

	async submitRequest(prompt: string): Promise<void> {
		const trimmed = prompt.trim();
		if (!trimmed) {
			return;
		}

		const providerId = this._activeProvider;
		const userTurn: INexusTurn = {
			id: generateUuid(),
			role: 'user',
			providerId,
			timestamp: Date.now(),
			content: trimmed
		};
		this._turns = [...this._turns, userTurn];
		this._onDidChangeTurns.fire(this.getTurns());

		try {
			const evaluation = await this.bridge.evaluatePhase1Request(providerId, trimmed.length);
			if (this._disposed) {
				return;
			}
			this._backendHealth = evaluation.health;
			this._onDidChangeBackendHealth.fire(evaluation.health);

			const diagnosticTurn: INexusTurn = {
				id: generateUuid(),
				role: 'diagnostic',
				providerId: evaluation.providerId,
				timestamp: Date.now(),
				content: evaluation.message,
				status: 'blocked',
				summary: evaluation.summary,
				trace: evaluation.trace
			};
			this._turns = [...this._turns, diagnosticTurn];
			this._onDidChangeTurns.fire(this.getTurns());
		} catch (error) {
			this.logService.error('[nexus] Phase 1 diagnostic evaluation failed', error);
			if (this._disposed) {
				return;
			}
			const descriptor = getNexusProviderDescriptor(providerId);
			const failureTurn: INexusTurn = {
				id: generateUuid(),
				role: 'diagnostic',
				providerId,
				timestamp: Date.now(),
				content: localize('nexus.eval.ipcFailure', "NEXUS main-process diagnostic bridge failed while checking {0} readiness.", descriptor.label),
				status: 'failed',
				summary: localize('nexus.eval.ipcFailureSummary', "Failed — Main-Process Bridge Error")
			};
			this._turns = [...this._turns, failureTurn];
			this._onDidChangeTurns.fire(this.getTurns());
		}
	}

	clearSession(): void {
		if (this._turns.length === 0) {
			return;
		}
		this._turns = [];
		this._onDidChangeTurns.fire(this.getTurns());
	}
}
