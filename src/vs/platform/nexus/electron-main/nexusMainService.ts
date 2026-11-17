/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { Emitter, Event } from '../../../base/common/event.js';
import { Disposable } from '../../../base/common/lifecycle.js';
import { localize } from '../../../nls.js';
import { IEncryptionMainService } from '../../encryption/common/encryptionService.js';
import { IEnvironmentMainService } from '../../environment/electron-main/environmentMainService.js';
import { createDecorator } from '../../instantiation/common/instantiation.js';
import { ILifecycleMainService } from '../../lifecycle/electron-main/lifecycleMainService.js';
import { ILogService } from '../../log/common/log.js';
import { INexusMainBridgeService } from '../common/nexusIpc.js';
import { redactNexusSecrets } from '../common/nexusRedaction.js';
import {
	createDisconnectedProviderStatuses,
	createEmptySessionUsage,
	INexusApprovalRequest,
	INexusBackendHealth,
	INexusProviderConnectionStatus,
	INexusResolveApprovalArgs,
	INexusStartChatStreamArgs,
	INexusStreamEvent,
	isNexusProviderId,
	NexusProviderId
} from '../common/nexusTypes.js';
import { NexusBackendSupervisor } from './nexusBackendSupervisor.js';
import { NexusCredentialStore } from './nexusCredentialStore.js';

export const INexusMainService = createDecorator<INexusMainService>('nexusMainService');

export interface INexusMainService extends INexusMainBridgeService {
	readonly _serviceBrand: undefined;
}

export class NexusMainService extends Disposable implements INexusMainService {

	declare readonly _serviceBrand: undefined;

	private readonly _onDidChangeBackendHealth = this._register(new Emitter<INexusBackendHealth>());
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth> = this._onDidChangeBackendHealth.event;

	private readonly _onDidStreamEvent = this._register(new Emitter<INexusStreamEvent>());
	readonly onDidStreamEvent: Event<INexusStreamEvent> = this._onDidStreamEvent.event;

	private readonly supervisor: NexusBackendSupervisor;
	private readonly credentialStore: NexusCredentialStore;
	private readonly activeAbortControllers = new Map<string, AbortController>();

	private _initPromise: Promise<void> | undefined;
	private _hydrated = false;

	constructor(
		@ILogService private readonly logService: ILogService,
		@IEnvironmentMainService environmentMainService: IEnvironmentMainService,
		@IEncryptionMainService encryptionMainService: IEncryptionMainService,
		@ILifecycleMainService lifecycleMainService: ILifecycleMainService
	) {
		super();
		this.supervisor = this._register(new NexusBackendSupervisor(environmentMainService, lifecycleMainService, logService));
		this.credentialStore = new NexusCredentialStore(encryptionMainService, environmentMainService, logService);

		this.logService.trace(`[nexus] Initialized NexusMainService (Phase 2 supervisor + DPAPI credential vault ready)`);
		void this.ensureInitialized();
	}

	private async ensureInitialized(): Promise<void> {
		if (this._hydrated && this.supervisor.isRunning()) {
			return;
		}
		if (!this._initPromise) {
			this._initPromise = (async () => {
				try {
					await this.supervisor.ensureStarted();
					const savedKeys = await this.credentialStore.loadAllKeys();
					for (const [providerId, rawKey] of savedKeys.entries()) {
						try {
							const status = await this.supervisor.hydrateProvider(providerId, rawKey);
							if (!status.connected && status.lastError) {
								this.logService.info(`[nexus] Stored credential for ${providerId} was cleared or rejected during startup hydration.`);
							}
						} catch (error) {
							this.logService.warn(`[nexus] Failed hydrating provider ${providerId}:`, error instanceof Error ? redactNexusSecrets(error.message, [rawKey]) : String(error));
						}
					}
					this._hydrated = true;
					const health = await this.supervisor.getHealth();
					this._onDidChangeBackendHealth.fire(health);
				} catch (error) {
					const safeMessage = error instanceof Error ? redactNexusSecrets(error.message) : String(error);
					this.logService.error('[nexus] Supervised backend initialization failed:', safeMessage);
				}
			})().finally(() => {
				this._initPromise = undefined;
			});
		}
		await this._initPromise;
	}

	async getBackendHealth(): Promise<INexusBackendHealth> {
		try {
			await this.ensureInitialized();
			return await this.supervisor.getHealth();
		} catch (error) {
			const safeMessage = error instanceof Error ? redactNexusSecrets(error.message) : localize('nexus.main.backendUnavailable', "Supervised Python backend unavailable.");
			return {
				phase: 7,
				state: 'error',
				backendSupervisorConfigured: false,
				configuredProviders: [],
				providers: createDisconnectedProviderStatuses(),
				sessionUsage: createEmptySessionUsage(),
				electronSecurityPreserved: true,
				message: safeMessage,
				checkedAt: Date.now()
			};
		}
	}

	async connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		if (!isNexusProviderId(providerId)) {
			throw new Error(`Unsupported NEXUS provider: ${String(providerId)}`);
		}
		await this.ensureInitialized();
		const status = await this.supervisor.connectProvider(providerId, apiKey);
		if (status.connected && status.validated) {
			await this.credentialStore.saveKey(providerId, apiKey);
		}
		void this.emitHealthUpdate();
		return status;
	}

	async validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		if (!isNexusProviderId(providerId)) {
			throw new Error(`Unsupported NEXUS provider: ${String(providerId)}`);
		}
		await this.ensureInitialized();
		const status = await this.supervisor.validateProvider(providerId);
		if (!status.connected) {
			await this.credentialStore.deleteKey(providerId);
		}
		void this.emitHealthUpdate();
		return status;
	}

	async disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		if (!isNexusProviderId(providerId)) {
			throw new Error(`Unsupported NEXUS provider: ${String(providerId)}`);
		}
		await this.ensureInitialized();
		await this.credentialStore.deleteKey(providerId);
		const status = await this.supervisor.disconnectProvider(providerId);
		void this.emitHealthUpdate();
		return status;
	}

	async startChatStream(args: INexusStartChatStreamArgs): Promise<void> {
		if (!isNexusProviderId(args.providerId)) {
			throw new Error(`Unsupported NEXUS provider: ${String(args.providerId)}`);
		}
		await this.ensureInitialized();

		const abortController = new AbortController();
		this.activeAbortControllers.set(args.requestId, abortController);

		void this.supervisor.streamChat(
			args,
			event => this._onDidStreamEvent.fire(event),
			abortController.signal
		).catch(error => {
			const safeMsg = error instanceof Error ? redactNexusSecrets(error.message) : localize('nexus.main.streamFailure', "Backend stream interrupted.");
			this._onDidStreamEvent.fire({
				type: 'error',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				errorCode: 'BACKEND_STREAM_ERROR',
				errorMessage: safeMsg,
				retryable: true
			});
		}).finally(() => {
			this.activeAbortControllers.delete(args.requestId);
		});
	}

	async cancelChatStream(requestId: string): Promise<boolean> {
		const backendCanceled = await this.supervisor.cancelStream(requestId);
		return backendCanceled || this.activeAbortControllers.has(requestId);
	}

	async clearBackendSession(sessionId: string): Promise<void> {
		await this.ensureInitialized();
		await this.supervisor.clearSession(sessionId);
		void this.emitHealthUpdate();
	}

	async resolveApproval(args: INexusResolveApprovalArgs): Promise<INexusApprovalRequest> {
		await this.ensureInitialized();
		return await this.supervisor.resolveApproval(args);
	}

	private async emitHealthUpdate(): Promise<void> {
		const health = await this.getBackendHealth();
		this._onDidChangeBackendHealth.fire(health);
	}

	override dispose(): void {
		for (const controller of this.activeAbortControllers.values()) {
			controller.abort();
		}
		this.activeAbortControllers.clear();
		super.dispose();
	}
}
