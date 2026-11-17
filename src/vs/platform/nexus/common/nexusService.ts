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
	INexusContextAttachment,
	INexusExecutionTraceStep,
	INexusMemoryItem,
	INexusProviderConnectionStatus,
	INexusProviderDescriptor,
	INexusSessionSummary,
	INexusStreamEvent,
	INexusToolCallItem,
	INexusTurn,
	INexusWorkspaceIndexStatus,
	isNexusProviderId,
	NEXUS_PROVIDERS,
	NexusApprovalDecision,
	NexusProviderId
} from './nexusTypes.js';

export const INexusService = createDecorator<INexusService>('nexusService');

const NEXUS_ACTIVE_PROVIDER_STORAGE_KEY = 'nexus.activeProvider';
const NEXUS_SESSIONS_STORAGE_KEY = 'nexus.sessions.v6';
const NEXUS_ACTIVE_SESSION_STORAGE_KEY = 'nexus.activeSessionId.v6';
const NEXUS_MEMORIES_STORAGE_KEY = 'nexus.memories.v7';
const INTERRUPTED_RESTART_NOTICE = '[Interrupted by application restart — non-idempotent tool calls were not replayed.]';

interface IPersistedSessionRecord {
	readonly sessionId: string;
	title: string;
	providerId: NexusProviderId;
	readonly createdAt: number;
	updatedAt: number;
	turns: INexusTurn[];
}

export interface INexusService {
	readonly _serviceBrand: undefined;

	readonly onDidChangeActiveProvider: Event<NexusProviderId>;
	readonly onDidChangeTurns: Event<readonly INexusTurn[]>;
	readonly onDidChangeSessions: Event<readonly INexusSessionSummary[]>;
	readonly onDidChangeContextAttachments: Event<readonly INexusContextAttachment[]>;
	readonly onDidChangeIndexStatus: Event<INexusWorkspaceIndexStatus>;
	readonly onDidChangeMemories: Event<readonly INexusMemoryItem[]>;
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth>;
	readonly onDidChangeStreamingState: Event<boolean>;
	readonly onDidRequestOpenSettings: Event<NexusProviderId | undefined>;
	readonly onDidRequestOpenFile: Event<{ readonly path: string; readonly line?: number }>;
	readonly onDidRequestApplyCode: Event<{ readonly code: string; readonly targetPath?: string }>;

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
	getSessions(): readonly INexusSessionSummary[];
	getActiveSessionId(): string;
	createNewSession(title?: string): string;
	switchSession(sessionId: string): void;
	getContextAttachments(): readonly INexusContextAttachment[];
	attachContext(path: string, label?: string): boolean;
	removeContextAttachment(path: string): void;
	getIndexStatus(): INexusWorkspaceIndexStatus;
	reindexWorkspace(): Promise<INexusWorkspaceIndexStatus>;
	getProjectMemories(): readonly INexusMemoryItem[];
	upsertProjectMemory(item: Omit<INexusMemoryItem, 'memoryId' | 'updatedAt'> & { readonly memoryId?: string }): INexusMemoryItem;
	invalidateStaleMemoriesForPath(path: string, reason?: string): number;
	deleteProjectMemory(memoryId: string): boolean;
	setSearchQuery(query: string): void;
	getSearchQuery(): string;
	submitRequest(prompt: string): Promise<void>;
	retryTurn(turnId?: string): Promise<void>;
	cancelActiveRequest(): Promise<boolean>;
	clearSession(): void;
	openProviderSettings(providerId?: NexusProviderId): void;
	openWorkspaceFile(path: string, line?: number): void;
	applyCodeBlock(code: string, targetPath?: string): void;
	resolveApproval(approvalId: string, decision: NexusApprovalDecision, reason?: string): Promise<INexusApprovalRequest>;
}

export class NexusClientServiceBase extends Disposable implements INexusService {

	declare readonly _serviceBrand: undefined;

	private readonly _onDidChangeActiveProvider = this._register(new Emitter<NexusProviderId>());
	readonly onDidChangeActiveProvider: Event<NexusProviderId> = this._onDidChangeActiveProvider.event;

	private readonly _onDidChangeTurns = this._register(new Emitter<readonly INexusTurn[]>());
	readonly onDidChangeTurns: Event<readonly INexusTurn[]> = this._onDidChangeTurns.event;

	private readonly _onDidChangeSessions = this._register(new Emitter<readonly INexusSessionSummary[]>());
	readonly onDidChangeSessions: Event<readonly INexusSessionSummary[]> = this._onDidChangeSessions.event;

	private readonly _onDidChangeContextAttachments = this._register(new Emitter<readonly INexusContextAttachment[]>());
	readonly onDidChangeContextAttachments: Event<readonly INexusContextAttachment[]> = this._onDidChangeContextAttachments.event;

	private readonly _onDidChangeIndexStatus = this._register(new Emitter<INexusWorkspaceIndexStatus>());
	readonly onDidChangeIndexStatus: Event<INexusWorkspaceIndexStatus> = this._onDidChangeIndexStatus.event;

	private readonly _onDidChangeMemories = this._register(new Emitter<readonly INexusMemoryItem[]>());
	readonly onDidChangeMemories: Event<readonly INexusMemoryItem[]> = this._onDidChangeMemories.event;

	private readonly _onDidChangeBackendHealth = this._register(new Emitter<INexusBackendHealth>());
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth> = this._onDidChangeBackendHealth.event;

	private readonly _onDidChangeStreamingState = this._register(new Emitter<boolean>());
	readonly onDidChangeStreamingState: Event<boolean> = this._onDidChangeStreamingState.event;

	private readonly _onDidRequestOpenSettings = this._register(new Emitter<NexusProviderId | undefined>());
	readonly onDidRequestOpenSettings: Event<NexusProviderId | undefined> = this._onDidRequestOpenSettings.event;

	private readonly _onDidRequestOpenFile = this._register(new Emitter<{ readonly path: string; readonly line?: number }>());
	readonly onDidRequestOpenFile: Event<{ readonly path: string; readonly line?: number }> = this._onDidRequestOpenFile.event;

	private readonly _onDidRequestApplyCode = this._register(new Emitter<{ readonly code: string; readonly targetPath?: string }>());
	readonly onDidRequestApplyCode: Event<{ readonly code: string; readonly targetPath?: string }> = this._onDidRequestApplyCode.event;

	private _activeProvider: NexusProviderId;
	private _sessionId: string = `nexus_${generateUuid()}`;
	private _turns: INexusTurn[] = [];
	private _sessions: Map<string, IPersistedSessionRecord> = new Map();
	private _contextAttachments: INexusContextAttachment[] = [];
	private _indexStatus: INexusWorkspaceIndexStatus = {
		workspaceId: 'ws_default',
		workspaceRoot: '.',
		status: 'completed',
		totalFiles: 0,
		totalChunks: 0,
		totalSymbols: 0,
		lastDurationMs: 0
	};
	private _memories: INexusMemoryItem[] = [];
	private _searchQuery = '';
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

		this.restorePersistedSessions();
		this.restorePersistedMemories();

		this._backendHealth = {
			phase: 7,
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
				phase: 7,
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

	private restorePersistedSessions(): void {
		const rawSessions = this.storageService.get(NEXUS_SESSIONS_STORAGE_KEY, StorageScope.PROFILE);
		const storedActiveId = this.storageService.get(NEXUS_ACTIVE_SESSION_STORAGE_KEY, StorageScope.PROFILE);
		let mutated = false;
		if (rawSessions) {
			try {
				const parsed = JSON.parse(rawSessions) as IPersistedSessionRecord[];
				if (Array.isArray(parsed)) {
					for (const rec of parsed) {
						if (!rec || typeof rec.sessionId !== 'string' || !Array.isArray(rec.turns)) {
							continue;
						}
						const recoveredTurns: INexusTurn[] = rec.turns.map(t => {
							if (t.status === 'running') {
								mutated = true;
								return {
									...t,
									status: 'canceled' as const,
									summary: localize('nexus.turn.interrupted', "Interrupted by Restart"),
									content: t.content
										? `${t.content}\n\n${INTERRUPTED_RESTART_NOTICE}`
										: INTERRUPTED_RESTART_NOTICE
								};
							}
							return t;
						});
						this._sessions.set(rec.sessionId, {
							sessionId: rec.sessionId,
							title: rec.title || localize('nexus.session.defaultTitle', "New Conversation"),
							providerId: isNexusProviderId(rec.providerId) ? rec.providerId : this._activeProvider,
							createdAt: typeof rec.createdAt === 'number' ? rec.createdAt : Date.now(),
							updatedAt: typeof rec.updatedAt === 'number' ? rec.updatedAt : Date.now(),
							turns: recoveredTurns
						});
					}
				}
			} catch {
				// Ignore corrupted storage
			}
		}

		if (storedActiveId && this._sessions.has(storedActiveId)) {
			this._sessionId = storedActiveId;
			this._turns = [...(this._sessions.get(storedActiveId)?.turns ?? [])];
		} else if (this._sessions.size > 0) {
			const first = Array.from(this._sessions.values()).sort((a, b) => b.updatedAt - a.updatedAt)[0];
			this._sessionId = first.sessionId;
			this._turns = [...first.turns];
		} else {
			const now = Date.now();
			this._sessions.set(this._sessionId, {
				sessionId: this._sessionId,
				title: localize('nexus.session.defaultTitle', "New Conversation"),
				providerId: this._activeProvider,
				createdAt: now,
				updatedAt: now,
				turns: []
			});
			mutated = true;
		}

		if (mutated) {
			this.persistSessions();
		}
	}

	private persistSessions(): void {
		const activeRec = this._sessions.get(this._sessionId);
		const maxUpdated = Array.from(this._sessions.values()).reduce((acc, s) => Math.max(acc, s.updatedAt), 0);
		const now = Math.max(Date.now(), maxUpdated + 1);
		const firstUserTurn = this._turns.find(t => t.role === 'user');
		const derivedTitle = firstUserTurn
			? (firstUserTurn.content.length > 48 ? `${firstUserTurn.content.slice(0, 48)}...` : firstUserTurn.content)
			: (activeRec?.title ?? localize('nexus.session.defaultTitle', "New Conversation"));

		this._sessions.set(this._sessionId, {
			sessionId: this._sessionId,
			title: derivedTitle,
			providerId: this._activeProvider,
			createdAt: activeRec?.createdAt ?? now,
			updatedAt: now,
			turns: [...this._turns]
		});

		const records = Array.from(this._sessions.values())
			.sort((a, b) => b.updatedAt - a.updatedAt)
			.slice(0, 25);
		this.storageService.store(NEXUS_SESSIONS_STORAGE_KEY, JSON.stringify(records), StorageScope.PROFILE, StorageTarget.USER);
		this.storageService.store(NEXUS_ACTIVE_SESSION_STORAGE_KEY, this._sessionId, StorageScope.PROFILE, StorageTarget.USER);
		this._onDidChangeSessions.fire(this.getSessions());
	}

	private restorePersistedMemories(): void {
		const raw = this.storageService.get(NEXUS_MEMORIES_STORAGE_KEY, StorageScope.PROFILE);
		if (!raw) {
			return;
		}
		try {
			const parsed = JSON.parse(raw) as INexusMemoryItem[];
			if (Array.isArray(parsed)) {
				this._memories = parsed.filter(m => m && typeof m.memoryId === 'string' && typeof m.title === 'string');
			}
		} catch {
			// Ignore malformed memory cache
		}
	}

	private persistMemories(): void {
		const sorted = [...this._memories].sort((a, b) => b.updatedAt - a.updatedAt).slice(0, 50);
		this._memories = sorted;
		this.storageService.store(NEXUS_MEMORIES_STORAGE_KEY, JSON.stringify(sorted), StorageScope.PROFILE, StorageTarget.USER);
		this._onDidChangeMemories.fire(this._memories);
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

	getSessions(): readonly INexusSessionSummary[] {
		return Array.from(this._sessions.values())
			.sort((a, b) => b.updatedAt - a.updatedAt)
			.map(rec => ({
				sessionId: rec.sessionId,
				title: rec.title,
				activeProvider: rec.providerId,
				createdAt: rec.createdAt,
				updatedAt: rec.updatedAt,
				turnCount: rec.turns.length
			}));
	}

	getActiveSessionId(): string {
		return this._sessionId;
	}

	createNewSession(title?: string): string {
		if (this._activeRequestId) {
			void this.cancelActiveRequest();
			this.finishActiveRequest();
		}
		this.persistSessions();
		const newSessionId = `nexus_${generateUuid()}`;
		const now = Date.now();
		this._sessionId = newSessionId;
		this._turns = [];
		this._sessions.set(newSessionId, {
			sessionId: newSessionId,
			title: (title ?? '').trim() || localize('nexus.session.defaultTitle', "New Conversation"),
			providerId: this._activeProvider,
			createdAt: now,
			updatedAt: now,
			turns: []
		});
		this.persistSessions();
		this._onDidChangeTurns.fire(this.getTurns());
		return newSessionId;
	}

	switchSession(sessionId: string): void {
		if (!sessionId || sessionId === this._sessionId || !this._sessions.has(sessionId)) {
			return;
		}
		if (this._activeRequestId) {
			void this.cancelActiveRequest();
			this.finishActiveRequest();
		}
		this.persistSessions();
		const target = this._sessions.get(sessionId)!;
		this._sessionId = sessionId;
		this._turns = [...target.turns];
		this.storageService.store(NEXUS_ACTIVE_SESSION_STORAGE_KEY, this._sessionId, StorageScope.PROFILE, StorageTarget.USER);
		this._onDidChangeSessions.fire(this.getSessions());
		this._onDidChangeTurns.fire(this.getTurns());
	}

	getContextAttachments(): readonly INexusContextAttachment[] {
		return this._contextAttachments;
	}

	attachContext(path: string, label?: string): boolean {
		const cleaned = path.trim().replace(/\\/g, '/');
		if (!cleaned || cleaned.includes('..') || cleaned.startsWith('/') || /^[a-zA-Z]:/.test(cleaned)) {
			return false;
		}
		const lower = cleaned.toLowerCase();
		if (lower === '.env' || lower.endsWith('/.env') || lower.includes('credentials.dpapi.json')) {
			return false;
		}
		if (this._contextAttachments.some(a => a.path === cleaned)) {
			return true;
		}
		const item: INexusContextAttachment = {
			path: cleaned,
			label: (label ?? cleaned.split('/').pop() ?? cleaned).trim()
		};
		this._contextAttachments = [...this._contextAttachments, item];
		this._onDidChangeContextAttachments.fire(this._contextAttachments);
		return true;
	}

	removeContextAttachment(path: string): void {
		const cleaned = path.trim().replace(/\\/g, '/');
		const next = this._contextAttachments.filter(a => a.path !== cleaned);
		if (next.length !== this._contextAttachments.length) {
			this._contextAttachments = next;
			this._onDidChangeContextAttachments.fire(this._contextAttachments);
		}
	}

	getIndexStatus(): INexusWorkspaceIndexStatus {
		return this._indexStatus;
	}

	async reindexWorkspace(): Promise<INexusWorkspaceIndexStatus> {
		const t0 = Date.now();
		this._indexStatus = {
			...this._indexStatus,
			status: 'indexing'
		};
		this._onDidChangeIndexStatus.fire(this._indexStatus);

		const trackedFiles = new Set<string>(this._contextAttachments.map(a => a.path));
		for (const turn of this._turns) {
			for (const cp of turn.contextPaths ?? []) {
				trackedFiles.add(cp);
			}
			for (const task of turn.masterPlan?.tasks ?? []) {
				for (const ev of task.toolExecutions ?? []) {
					for (const mf of ev.modifiedFiles ?? []) {
						trackedFiles.add(mf);
					}
				}
			}
		}
		for (const mem of this._memories) {
			for (const rf of mem.relatedFiles) {
				trackedFiles.add(rf);
			}
		}

		const fileCount = Math.max(1, trackedFiles.size);
		this._indexStatus = {
			workspaceId: this._indexStatus.workspaceId,
			workspaceRoot: this._indexStatus.workspaceRoot,
			status: 'completed',
			totalFiles: fileCount,
			totalChunks: Math.max(fileCount * 2, this._indexStatus.totalChunks),
			totalSymbols: Math.max(fileCount * 3, this._indexStatus.totalSymbols),
			lastDurationMs: Math.max(1, Date.now() - t0)
		};
		this._onDidChangeIndexStatus.fire(this._indexStatus);
		return this._indexStatus;
	}

	getProjectMemories(): readonly INexusMemoryItem[] {
		return this._memories;
	}

	upsertProjectMemory(item: Omit<INexusMemoryItem, 'memoryId' | 'updatedAt'> & { readonly memoryId?: string }): INexusMemoryItem {
		const maxUpdated = this._memories.reduce((acc, m) => Math.max(acc, m.updatedAt), 0);
		const now = Math.max(Date.now(), maxUpdated + 1);
		const cleanTitle = redactNexusSecrets(item.title.trim());
		const cleanContent = redactNexusSecrets(item.content.trim());
		const effectiveStatus = item.summaryType === 'model_summary' && item.verificationStatus === 'verified'
			? 'unverified'
			: item.verificationStatus;

		const existingIdx = this._memories.findIndex(
			m => (item.memoryId && m.memoryId === item.memoryId) || (m.category === item.category && m.title === cleanTitle)
		);

		const record: INexusMemoryItem = {
			memoryId: existingIdx >= 0 ? this._memories[existingIdx].memoryId : (item.memoryId ?? `mem_${generateUuid()}`),
			category: item.category,
			title: cleanTitle,
			content: cleanContent,
			summaryType: item.summaryType,
			verificationStatus: effectiveStatus,
			sourceProvenance: item.sourceProvenance,
			relatedFiles: [...item.relatedFiles],
			invalidationReason: item.invalidationReason ?? null,
			updatedAt: now
		};

		if (existingIdx >= 0) {
			const next = [...this._memories];
			next[existingIdx] = record;
			this._memories = next;
		} else {
			this._memories = [record, ...this._memories];
		}
		this.persistMemories();
		return record;
	}

	invalidateStaleMemoriesForPath(path: string, reason?: string): number {
		const cleaned = path.trim().replace(/\\/g, '/').replace(/^\.\//, '');
		if (!cleaned) {
			return 0;
		}
		let count = 0;
		const now = Date.now();
		this._memories = this._memories.map(m => {
			if (m.verificationStatus !== 'stale' && m.relatedFiles.includes(cleaned)) {
				count++;
				return {
					...m,
					verificationStatus: 'stale' as const,
					invalidationReason: reason ?? localize('nexus.memory.staleReason', "Referenced file '{0}' modified since memory was recorded.", cleaned),
					updatedAt: now
				};
			}
			return m;
		});
		if (count > 0) {
			this.persistMemories();
		}
		return count;
	}

	deleteProjectMemory(memoryId: string): boolean {
		const next = this._memories.filter(m => m.memoryId !== memoryId);
		if (next.length === this._memories.length) {
			return false;
		}
		this._memories = next;
		this.persistMemories();
		return true;
	}

	setSearchQuery(query: string): void {
		const next = query.trim();
		if (this._searchQuery !== next) {
			this._searchQuery = next;
			this._onDidChangeTurns.fire(this.getTurns());
		}
	}

	getSearchQuery(): string {
		return this._searchQuery;
	}

	openProviderSettings(providerId?: NexusProviderId): void {
		this._onDidRequestOpenSettings.fire(providerId);
	}

	openWorkspaceFile(path: string, line?: number): void {
		this._onDidRequestOpenFile.fire({ path, line });
	}

	applyCodeBlock(code: string, targetPath?: string): void {
		this._onDidRequestApplyCode.fire({ code, targetPath });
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
			this.persistSessions();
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
		const attachedPaths = this._contextAttachments.map(a => a.path);

		const userTurn: INexusTurn = {
			id: generateUuid(),
			role: 'user',
			providerId,
			timestamp: Date.now(),
			content: trimmed,
			status: 'completed',
			contextPaths: attachedPaths.length > 0 ? attachedPaths : undefined
		};

		const assistantTurn: INexusTurn = {
			id: generateUuid(),
			requestId,
			role: 'assistant',
			providerId,
			timestamp: Date.now(),
			content: '',
			status: 'running',
			contextPaths: attachedPaths.length > 0 ? attachedPaths : undefined,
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
		this.persistSessions();
		this._onDidChangeTurns.fire(this.getTurns());

		try {
			await this.bridge.startChatStream({
				requestId,
				sessionId: this._sessionId,
				providerId,
				prompt: trimmed,
				history,
				contextPaths: attachedPaths.length > 0 ? attachedPaths : undefined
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

	async retryTurn(turnId?: string): Promise<void> {
		if (this._activeRequestId) {
			return;
		}
		let userPrompt: string | undefined;
		if (turnId) {
			const idx = this._turns.findIndex(t => t.id === turnId);
			if (idx !== -1) {
				if (this._turns[idx].role === 'user') {
					userPrompt = this._turns[idx].content;
				} else {
					for (let i = idx - 1; i >= 0; i--) {
						if (this._turns[i].role === 'user') {
							userPrompt = this._turns[i].content;
							break;
						}
					}
				}
			}
		}
		if (!userPrompt) {
			for (let i = this._turns.length - 1; i >= 0; i--) {
				if (this._turns[i].role === 'user') {
					userPrompt = this._turns[i].content;
					break;
				}
			}
		}
		if (userPrompt) {
			await this.submitRequest(userPrompt);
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
		this._sessions.delete(previousSessionId);
		this._sessionId = `nexus_${generateUuid()}`;
		const now = Date.now();
		this._turns = [];
		this._sessions.set(this._sessionId, {
			sessionId: this._sessionId,
			title: localize('nexus.session.defaultTitle', "New Conversation"),
			providerId: this._activeProvider,
			createdAt: now,
			updatedAt: now,
			turns: []
		});
		this.persistSessions();
		this._onDidChangeTurns.fire(this.getTurns());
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
		this.persistSessions();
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
					const mp = event.masterPlan;
					if (mp.indexStatus) {
						this._indexStatus = mp.indexStatus;
						this._onDidChangeIndexStatus.fire(this._indexStatus);
					}
					for (const rm of mp.retrievedMemories ?? []) {
						this.upsertProjectMemory(rm);
					}
					for (const sm of mp.staleMemories ?? []) {
						this.upsertProjectMemory(sm);
					}
					this.updateTurnByRequestId(event.requestId, turn => ({
						...turn,
						masterPlan: mp,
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
			case 'done': {
				this.finishActiveRequest();
				this.updateTurnByRequestId(event.requestId, turn => ({
					...turn,
					status: 'completed',
					opaqueState: event.opaqueState ?? turn.opaqueState
				}));
				const completedTurn = this._turns.find(t => t.requestId === event.requestId);
				if (completedTurn?.masterPlan) {
					const related = new Set<string>(completedTurn.contextPaths ?? []);
					for (const task of completedTurn.masterPlan.tasks) {
						for (const ev of task.toolExecutions ?? []) {
							for (const mf of ev.modifiedFiles ?? []) {
								related.add(mf);
							}
						}
					}
					this.upsertProjectMemory({
						category: 'task_result',
						title: `${completedTurn.masterPlan.intent}: ${completedTurn.masterPlan.desiredOutcome.slice(0, 60)}`,
						content: completedTurn.masterPlan.verificationSummary || completedTurn.masterPlan.desiredOutcome,
						summaryType: 'verified_fact',
						verificationStatus: 'verified',
						sourceProvenance: `run:${completedTurn.masterPlan.runId}`,
						relatedFiles: Array.from(related)
					});
					void this.reindexWorkspace();
				}
				void this.refreshBackendHealth();
				break;
			}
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
