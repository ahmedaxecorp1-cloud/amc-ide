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
import { redactNexusSecrets } from './nexusRedaction.js';
import {
	createDisconnectedProviderStatuses,
	createEmptySessionUsage,
	getNexusProviderDescriptor,
	INexusApprovalRequest,
	INexusBackendHealth,
	INexusChatHistoryItem,
	INexusExecutionTraceStep,
	INexusProviderConnectionStatus,
	INexusProviderDescriptor,
	INexusStreamEvent,
	INexusToolCallItem,
	INexusTurn,
	isNexusProviderId,
	NEXUS_PROVIDERS,
	NexusApprovalDecision,
	NexusProviderId
} from './nexusTypes.js';

export const INexusService = createDecorator<INexusService>('nexusService');

const NEXUS_ACTIVE_PROVIDER_STORAGE_KEY = 'nexus.activeProvider';

export interface INexusService {
	readonly _serviceBrand: undefined;

	readonly onDidChangeActiveProvider: Event<NexusProviderId>;
	readonly onDidChangeTurns: Event<readonly INexusTurn[]>;
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth>;
	readonly onDidChangeStreamingState: Event<boolean>;
	readonly onDidRequestOpenSettings: Event<NexusProviderId | undefined>;

	getProviders(): readonly INexusProviderDescriptor[];
	getActiveProvider(): NexusProviderId;
	setActiveProvider(providerId: NexusProviderId): void;
	getBackendHealth(): INexusBackendHealth;
	getProviderStatus(providerId: NexusProviderId): INexusProviderConnectionStatus;
	refreshBackendHealth(): Promise<INexusBackendHealth>;
	connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus>;
	validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus>;
	disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus>;
	isStreaming(): boolean;
	getTurns(): readonly INexusTurn[];
	submitRequest(prompt: string): Promise<void>;
	cancelActiveRequest(): Promise<boolean>;
	clearSession(): void;
	openProviderSettings(providerId?: NexusProviderId): void;
	resolveApproval(approvalId: string, decision: NexusApprovalDecision, reason?: string): Promise<INexusApprovalRequest>;
}

export class NexusClientServiceBase extends Disposable implements INexusService {

	declare readonly _serviceBrand: undefined;

	private readonly _onDidChangeActiveProvider = this._register(new Emitter<NexusProviderId>());
	readonly onDidChangeActiveProvider: Event<NexusProviderId> = this._onDidChangeActiveProvider.event;

	private readonly _onDidChangeTurns = this._register(new Emitter<readonly INexusTurn[]>());
	readonly onDidChangeTurns: Event<readonly INexusTurn[]> = this._onDidChangeTurns.event;

	private readonly _onDidChangeBackendHealth = this._register(new Emitter<INexusBackendHealth>());
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth> = this._onDidChangeBackendHealth.event;

	private readonly _onDidChangeStreamingState = this._register(new Emitter<boolean>());
	readonly onDidChangeStreamingState: Event<boolean> = this._onDidChangeStreamingState.event;

	private readonly _onDidRequestOpenSettings = this._register(new Emitter<NexusProviderId | undefined>());
	readonly onDidRequestOpenSettings: Event<NexusProviderId | undefined> = this._onDidRequestOpenSettings.event;

	private _activeProvider: NexusProviderId;
	private _sessionId: string = `nexus_${generateUuid()}`;
	private _turns: INexusTurn[] = [];
	private _backendHealth: INexusBackendHealth;
	private _activeRequestId: string | undefined;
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
			phase: 5,
			state: 'starting',
			backendSupervisorConfigured: false,
			configuredProviders: [],
			providers: createDisconnectedProviderStatuses(),
			sessionUsage: createEmptySessionUsage(),
			electronSecurityPreserved: true,
			message: localize('nexus.health.starting', "Starting supervised NEXUS Python/FastAPI backend..."),
			checkedAt: Date.now()
		};

		this._register(this.bridge.onDidChangeBackendHealth(health => {
			if (!this._disposed) {
				this._backendHealth = health;
				this._onDidChangeBackendHealth.fire(health);
			}
		}));

		this._register(this.bridge.onDidStreamEvent(event => {
			if (!this._disposed) {
				this.handleStreamEvent(event);
			}
		}));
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

	getProviderStatus(providerId: NexusProviderId): INexusProviderConnectionStatus {
		const found = this._backendHealth.providers.find(p => p.providerId === providerId);
		if (found) {
			return found;
		}
		return {
			providerId,
			connected: false,
			validated: false,
			maskedHint: null,
			discoveredModelCount: 0,
			models: [],
			lastValidatedAt: null,
			lastError: null
		};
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
			const message = error instanceof Error ? redactNexusSecrets(error.message) : localize('nexus.health.ipcError', "Unable to query main-process NEXUS bridge.");
			this.logService.error('[nexus] Failed to retrieve backend health via IPC', message);
			const degradedHealth: INexusBackendHealth = {
				phase: 5,
				state: 'error',
				backendSupervisorConfigured: false,
				configuredProviders: [],
				providers: this._backendHealth.providers,
				sessionUsage: this._backendHealth.sessionUsage,
				electronSecurityPreserved: true,
				message,
				checkedAt: Date.now()
			};
			if (!this._disposed) {
				this._backendHealth = degradedHealth;
				this._onDidChangeBackendHealth.fire(degradedHealth);
			}
			return degradedHealth;
		}
	}

	async connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		const status = await this.bridge.connectProvider(providerId, apiKey);
		await this.refreshBackendHealth();
		return status;
	}

	async validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		const status = await this.bridge.validateProvider(providerId);
		await this.refreshBackendHealth();
		return status;
	}

	async disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		const status = await this.bridge.disconnectProvider(providerId);
		await this.refreshBackendHealth();
		return status;
	}

	isStreaming(): boolean {
		return this._activeRequestId !== undefined;
	}

	getTurns(): readonly INexusTurn[] {
		return this._turns;
	}

	openProviderSettings(providerId?: NexusProviderId): void {
		this._onDidRequestOpenSettings.fire(providerId);
	}

	async resolveApproval(approvalId: string, decision: NexusApprovalDecision, reason?: string): Promise<INexusApprovalRequest> {
		const updatedApproval = await this.bridge.resolveApproval({ approvalId, decision, reason });
		if (!this._disposed) {
			this._turns = this._turns.map(turn => {
				if (!turn.masterPlan || !turn.masterPlan.pendingApprovals) {
					return turn;
				}
				const nextApprovals = turn.masterPlan.pendingApprovals.map(a =>
					a.approvalId === approvalId ? updatedApproval : a
				);
				return {
					...turn,
					masterPlan: {
						...turn.masterPlan,
						pendingApprovals: nextApprovals
					}
				};
			});
			this._onDidChangeTurns.fire(this.getTurns());
		}
		return updatedApproval;
	}

	private buildHistorySnapshot(): INexusChatHistoryItem[] {
		const items: INexusChatHistoryItem[] = [];
		for (const turn of this._turns) {
			if (turn.role === 'user') {
				items.push({ role: 'user', content: turn.content });
			} else if (turn.role === 'assistant' && turn.status === 'completed') {
				items.push({
					role: 'assistant',
					content: turn.content,
					toolCalls: turn.toolCalls,
					opaqueState: turn.opaqueState
				});
			}
		}
		return items;
	}

	async submitRequest(prompt: string): Promise<void> {
		const trimmed = prompt.trim();
		if (!trimmed || this._activeRequestId) {
			return;
		}

		const providerId = this._activeProvider;
		const history = this.buildHistorySnapshot();
		const requestId = `req_${generateUuid()}`;

		const userTurn: INexusTurn = {
			id: generateUuid(),
			role: 'user',
			providerId,
			timestamp: Date.now(),
			content: trimmed,
			status: 'completed'
		};

		const assistantTurn: INexusTurn = {
			id: generateUuid(),
			requestId,
			role: 'assistant',
			providerId,
			timestamp: Date.now(),
			content: '',
			status: 'running',
			trace: [
				{
					id: 'model-routing',
					label: localize('nexus.trace.routing', "Automatic Model Selection"),
					status: 'running',
					detail: localize('nexus.trace.routingPending', "Evaluating eligible models within {0}...", getNexusProviderDescriptor(providerId).label)
				}
			]
		};

		this._activeRequestId = requestId;
		this._onDidChangeStreamingState.fire(true);
		this._turns = [...this._turns, userTurn, assistantTurn];
		this._onDidChangeTurns.fire(this.getTurns());

		try {
			await this.bridge.startChatStream({
				requestId,
				sessionId: this._sessionId,
				providerId,
				prompt: trimmed,
				history
			});
		} catch (error) {
			const safeMessage = error instanceof Error ? redactNexusSecrets(error.message) : localize('nexus.eval.ipcFailure', "NEXUS backend stream failed to start.");
			this.logService.error('[nexus] Stream start failed:', safeMessage);
			if (!this._disposed) {
				this.finishActiveRequest();
				this.updateTurnByRequestId(requestId, existing => ({
					...existing,
					role: 'diagnostic',
					status: 'failed',
					summary: localize('nexus.eval.failedSummary', "Request Failed"),
					content: safeMessage
				}));
			}
		}
	}

	async cancelActiveRequest(): Promise<boolean> {
		const requestId = this._activeRequestId;
		if (!requestId) {
			return false;
		}
		try {
			return await this.bridge.cancelChatStream(requestId);
		} catch (error) {
			this.logService.warn('[nexus] Failed to cancel active request:', error instanceof Error ? redactNexusSecrets(error.message) : String(error));
			return false;
		}
	}

	clearSession(): void {
		if (this._activeRequestId) {
			void this.cancelActiveRequest();
			this.finishActiveRequest();
		}
		const previousSessionId = this._sessionId;
		this._sessionId = `nexus_${generateUuid()}`;
		if (this._turns.length > 0) {
			this._turns = [];
			this._onDidChangeTurns.fire(this.getTurns());
		}
		void this.bridge.clearBackendSession(previousSessionId).then(() => this.refreshBackendHealth()).catch(err => {
			this.logService.warn('[nexus] Failed to clear backend session:', err instanceof Error ? redactNexusSecrets(err.message) : String(err));
		});
	}

	private finishActiveRequest(): void {
		if (this._activeRequestId !== undefined) {
			this._activeRequestId = undefined;
			this._onDidChangeStreamingState.fire(false);
		}
	}

	private updateTurnByRequestId(requestId: string, updater: (turn: INexusTurn) => INexusTurn): void {
		const index = this._turns.findIndex(t => t.requestId === requestId);
		if (index === -1) {
			return;
		}
		const updated = [...this._turns];
		updated[index] = updater(updated[index]);
		this._turns = updated;
		this._onDidChangeTurns.fire(this.getTurns());
	}

	private upsertTraceStep(existing: readonly INexusExecutionTraceStep[] | undefined, next: INexusExecutionTraceStep): readonly INexusExecutionTraceStep[] {
		const list = [...(existing ?? [])];
		const idx = list.findIndex(s => s.id === next.id);
		if (idx >= 0) {
			list[idx] = next;
		} else {
			list.push(next);
		}
		return list;
	}

	private handleStreamEvent(event: INexusStreamEvent): void {
		if (event.sessionId && event.sessionId !== this._sessionId) {
			return;
		}

		switch (event.type) {
			case 'routing':
				this.updateTurnByRequestId(event.requestId, turn => ({
					...turn,
					modelId: event.modelId ?? turn.modelId
				}));
				break;
			case 'master_plan':
				if (event.masterPlan) {
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						masterPlan: event.masterPlan,
						modelId: event.modelId ?? turn.modelId
					}));
				}
				break;
			case 'trace_step':
				if (event.stepId && event.stepLabel && event.stepStatus) {
					const step: INexusExecutionTraceStep = {
						id: event.stepId,
						label: event.stepLabel,
						status: event.stepStatus,
						detail: redactNexusSecrets(event.stepDetail ?? '')
					};
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						trace: this.upsertTraceStep(turn.trace, step)
					}));
				}
				break;
			case 'thinking_delta':
				if (event.delta) {
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						thinking: (turn.thinking ?? '') + event.delta
					}));
				}
				break;
			case 'text_delta':
				if (event.delta) {
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						content: turn.content + event.delta
					}));
				}
				break;
			case 'tool_call':
				if (event.toolCall) {
					const tc: INexusToolCallItem = event.toolCall;
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						toolCalls: [...(turn.toolCalls ?? []), tc]
					}));
				}
				break;
			case 'structured_output':
				if (event.structuredOutputJson) {
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						structuredOutputJson: event.structuredOutputJson
					}));
				}
				break;
			case 'usage':
				if (event.usage) {
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						usage: event.usage
					}));
				}
				break;
			case 'done':
				this.finishActiveRequest();
				this.updateTurnByRequestId(event.requestId, turn => ({
					...turn,
					status: 'completed',
					opaqueState: event.opaqueState ?? turn.opaqueState
				}));
				void this.refreshBackendHealth();
				break;
			case 'canceled':
				this.finishActiveRequest();
				this.updateTurnByRequestId(event.requestId, turn => ({
					...turn,
					status: 'canceled',
					summary: localize('nexus.turn.canceled', "Canceled")
				}));
				void this.refreshBackendHealth();
				break;
			case 'error': {
				this.finishActiveRequest();
				const safeMsg = redactNexusSecrets(event.errorMessage ?? localize('nexus.error.unknown', "Provider gateway returned an error."));
				this.updateTurnByRequestId(event.requestId, turn => ({
					...turn,
					role: 'diagnostic',
					status: 'failed',
					summary: event.errorCode ?? localize('nexus.error.summary', "Gateway Error"),
					content: safeMsg,
					errorCode: event.errorCode,
					retryable: event.retryable
				}));
				void this.refreshBackendHealth();
				break;
			}
		}
	}
}
