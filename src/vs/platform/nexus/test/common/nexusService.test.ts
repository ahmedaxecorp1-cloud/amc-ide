/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import assert from 'assert';
import { Emitter, Event } from '../../../../base/common/event.js';
import { Disposable } from '../../../../base/common/lifecycle.js';
import { IChannel } from '../../../../base/parts/ipc/common/ipc.js';
import { ensureNoDisposablesAreLeakedInTestSuite } from '../../../../base/test/common/utils.js';
import { NullLogService } from '../../../log/common/log.js';
import { InMemoryStorageService, StorageScope } from '../../../storage/common/storage.js';
import { INexusMainBridgeService, NexusBridgeCommand, NexusChannelClient, NexusMainChannel } from '../../common/nexusIpc.js';
import { maskApiKeyHint, redactNexusSecrets } from '../../common/nexusRedaction.js';
import { NexusClientServiceBase } from '../../common/nexusService.js';
import {
	createEmptySessionUsage,
	INexusApprovalRequest,
	INexusBackendHealth,
	INexusProviderConnectionStatus,
	INexusResolveApprovalArgs,
	INexusStartChatStreamArgs,
	INexusStreamEvent,
	NEXUS_PROVIDERS,
	NexusProviderId
} from '../../common/nexusTypes.js';

class TestBridgeImplementation extends Disposable implements INexusMainBridgeService {

	private readonly _onDidChangeBackendHealth = this._register(new Emitter<INexusBackendHealth>());
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth> = this._onDidChangeBackendHealth.event;

	private readonly _onDidStreamEvent = this._register(new Emitter<INexusStreamEvent>());
	readonly onDidStreamEvent: Event<INexusStreamEvent> = this._onDidStreamEvent.event;

	private readonly providerStates = new Map<NexusProviderId, INexusProviderConnectionStatus>();
	private readonly canceledRequestIds = new Set<string>();
	public slowMode = false;

	constructor() {
		super();
		for (const p of NEXUS_PROVIDERS) {
			this.providerStates.set(p.id, {
				providerId: p.id,
				connected: false,
				validated: false,
				maskedHint: null,
				discoveredModelCount: 0,
				models: [],
				lastValidatedAt: null,
				lastError: null
			});
		}
	}

	async getBackendHealth(): Promise<INexusBackendHealth> {
		const providers = NEXUS_PROVIDERS.map(p => this.providerStates.get(p.id)!);
		const configuredProviders = providers.filter(p => p.connected).map(p => p.providerId);
		return {
			phase: 2,
			state: 'connected',
			backendSupervisorConfigured: true,
			configuredProviders,
			providers,
			sessionUsage: createEmptySessionUsage(),
			electronSecurityPreserved: true,
			message: 'Supervised FastAPI Model Gateway v0.2.0 active.',
			checkedAt: 2000
		};
	}

	async connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		const status: INexusProviderConnectionStatus = {
			providerId,
			connected: true,
			validated: true,
			maskedHint: maskApiKeyHint(apiKey),
			discoveredModelCount: 2,
			models: [
				{
					modelId: providerId === 'openai' ? 'gpt-5-mini' : providerId === 'anthropic' ? 'claude-sonnet-4-5' : 'gemini-2.5-flash',
					displayName: providerId,
					contextWindow: 200_000,
					supportsTools: true,
					supportsStructuredOutput: true,
					supportsReasoning: true,
					supportsVision: true,
					metadataProvenance: 'verified_overlay'
				}
			],
			lastValidatedAt: 2000,
			lastError: null
		};
		this.providerStates.set(providerId, status);
		this._onDidChangeBackendHealth.fire(await this.getBackendHealth());
		return status;
	}

	async validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		return this.providerStates.get(providerId)!;
	}

	async disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		const status: INexusProviderConnectionStatus = {
			providerId,
			connected: false,
			validated: false,
			maskedHint: null,
			discoveredModelCount: 0,
			models: [],
			lastValidatedAt: null,
			lastError: null
		};
		this.providerStates.set(providerId, status);
		this._onDidChangeBackendHealth.fire(await this.getBackendHealth());
		return status;
	}

	async startChatStream(args: INexusStartChatStreamArgs): Promise<void> {
		const modelId = args.providerId === 'openai' ? 'gpt-5-mini' : 'claude-sonnet-4-5';
		queueMicrotask(() => {
			this._onDidStreamEvent.fire({
				type: 'master_plan',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				modelId,
				masterPlan: {
					runId: 'run_test_1',
					intent: 'code_implementation',
					complexityTier: 'tier_2_multi_dag',
					desiredOutcome: 'Fulfill code_implementation request',
					acceptanceCriteria: ['Honor user-selected AI provider'],
					parallelLayers: [['task_1_research'], ['task_2_backend']],
					requiresApproval: true,
					approvalReasons: ['Requires user confirmation'],
					verificationStatus: 'paused_approval_gate',
					verificationSummary: 'All DAG tasks validated and routed.',
					pendingApprovals: [
						{
							approvalId: 'appr_test_1',
							runId: 'run_test_1',
							taskId: 'task_1_research',
							sessionId: args.sessionId,
							specialistId: 'dyn_research_graphql_v1_0_0',
							specialistDisplayName: 'Codebase Researcher (Graphql)',
							toolId: 'run_terminal',
							requestedAction: 'Execute verification command',
							targetResources: ['terminal'],
							exactCommandOrChange: 'pytest -q',
							riskLevel: 'high',
							expectedImpact: 'Runs test suite',
							status: 'pending'
						}
					],
					tasks: [
						{
							taskId: 'task_1_research',
							title: 'Inspect project context',
							specialistRole: 'research',
							dependencies: [],
							status: 'completed',
							agentId: 'dyn_research_graphql_v1_0_0',
							agentDisplayName: 'Codebase Researcher (Graphql)',
							agentVersion: '1.0.0',
							agentSource: 'created',
							agentLifecycle: 'permanent',
							executionMode: 'autonomous_phase5',
							checkpointRef: 'refs/nexus/checkpoints/run_test_1/cp01',
							toolExecutions: [
								{
									executionId: 'texec_1',
									callId: 'call_1',
									taskId: 'task_1_research',
									specialistId: 'dyn_research_graphql_v1_0_0',
									toolId: 'apply_patch',
									toolVersion: '1.0.0',
									status: 'completed',
									riskLevel: 'medium',
									summary: 'Applied validated patch to src/calc.py',
									diffPreview: '@@ -1 +1 @@\n-old\n+new',
									modifiedFiles: ['src/calc.py'],
									checkpointRef: 'refs/nexus/checkpoints/run_test_1/cp01'
								}
							],
							selectedModelId: modelId
						}
					]
				}
			});
			this._onDidStreamEvent.fire({
				type: 'routing',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				modelId
			});
			this._onDidStreamEvent.fire({
				type: 'trace_step',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				modelId,
				stepId: 'model-routing',
				stepLabel: 'Automatic Model Selection',
				stepStatus: 'completed',
				stepDetail: `Auto-selected ${modelId}`
			});
			this._onDidStreamEvent.fire({
				type: 'thinking_delta',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				delta: 'Analyzing code... '
			});
			this._onDidStreamEvent.fire({
				type: 'text_delta',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				delta: 'Hello '
			});

			if (this.slowMode) {
				setTimeout(() => {
					if (this.canceledRequestIds.has(args.requestId)) {
						this._onDidStreamEvent.fire({
							type: 'canceled',
							requestId: args.requestId,
							sessionId: args.sessionId,
							providerId: args.providerId,
							modelId
						});
					}
				}, 15);
				return;
			}

			this._onDidStreamEvent.fire({
				type: 'tool_call',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				toolCall: { callId: 'tc_1', name: 'read_file', argumentsJson: '{"path":"AGENTS.md"}' }
			});
			this._onDidStreamEvent.fire({
				type: 'text_delta',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				delta: 'from NEXUS.'
			});
			this._onDidStreamEvent.fire({
				type: 'usage',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				usage: {
					modelId,
					inputTokens: 120,
					outputTokens: 30,
					cachedInputTokens: 0,
					reasoningTokens: 10,
					totalTokens: 150,
					estimatedCostUsd: 0.00045,
					costProvenance: 'verified_pricing',
					latencyMs: 25
				}
			});
			this._onDidStreamEvent.fire({
				type: 'done',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				modelId
			});
		});
	}

	async cancelChatStream(requestId: string): Promise<boolean> {
		this.canceledRequestIds.add(requestId);
		return true;
	}

	async clearBackendSession(_sessionId: string): Promise<void> { }

	async resolveApproval(args: INexusResolveApprovalArgs): Promise<INexusApprovalRequest> {
		return {
			approvalId: args.approvalId,
			runId: 'run_test_1',
			taskId: 'task_1_research',
			sessionId: 'sess_1',
			specialistId: 'dyn_research_graphql_v1_0_0',
			specialistDisplayName: 'Codebase Researcher (Graphql)',
			toolId: 'run_terminal',
			requestedAction: 'Execute verification command',
			targetResources: ['terminal'],
			exactCommandOrChange: 'pytest -q',
			riskLevel: 'high',
			expectedImpact: 'Runs test suite',
			status: args.decision === 'approve' ? 'approved' : args.decision === 'reject' ? 'rejected' : 'canceled',
			decisionReason: args.reason ?? null
		};
	}
}

class InMemoryServerChannelClient implements IChannel {

	constructor(private readonly serverChannel: NexusMainChannel) { }

	call<T>(command: string, arg?: unknown): Promise<T> {
		return this.serverChannel.call<T>(undefined, command, arg);
	}

	listen<T>(event: string): Event<T> {
		return this.serverChannel.listen<T>(undefined, event);
	}
}

suite('NexusService', () => {
	const store = ensureNoDisposablesAreLeakedInTestSuite();

	function createHarness(): { service: NexusClientServiceBase; bridge: TestBridgeImplementation; storage: InMemoryStorageService } {
		const bridge = store.add(new TestBridgeImplementation());
		const serverChannel = new NexusMainChannel(bridge);
		const client = new NexusChannelClient(new InMemoryServerChannelClient(serverChannel));
		const storage = store.add(new InMemoryStorageService());
		const logService = store.add(new NullLogService());
		const service = store.add(new NexusClientServiceBase(client, storage, logService));
		return { service, bridge, storage };
	}

	test('redacts provider credentials, headers, and query parameters', () => {
		const fakeOpenAI = 'sk-proj-secretOpenAIKey9876543210';
		const fakeAnt = 'sk-ant-api03-secretAnthropic123456';
		const fakeGem = 'AIzaSyFakeGeminiSecret1234567890';
		const raw = `Authorization: Bearer ${fakeOpenAI} x-api-key=${fakeAnt} url=https://x.test?key=${fakeGem}`;

		const clean = redactNexusSecrets(raw);
		assert.strictEqual(clean.includes(fakeOpenAI), false);
		assert.strictEqual(clean.includes(fakeAnt), false);
		assert.strictEqual(clean.includes(fakeGem), false);
		assert.strictEqual(maskApiKeyHint(fakeOpenAI), '••••3210');
		assert.strictEqual(maskApiKeyHint('short'), '••••••••');
	});

	test('exposes strictly three official AI providers and enforces IPC validation', async () => {
		const { service, bridge } = createHarness();
		assert.deepStrictEqual(service.getProviders().map(p => p.id), ['openai', 'anthropic', 'gemini']);
		assert.strictEqual(service.getActiveProvider(), 'openai');

		const serverChannel = new NexusMainChannel(bridge);
		await assert.rejects(
			() => serverChannel.call(undefined, NexusBridgeCommand.ConnectProvider, { providerId: 'copilot', apiKey: 'abc' }),
			/Invalid arguments/
		);
		await assert.rejects(
			() => serverChannel.call(undefined, NexusBridgeCommand.ConnectProvider, { providerId: 'openai', apiKey: '   ' }),
			/Invalid arguments/
		);
		await assert.rejects(
			() => serverChannel.call(undefined, NexusBridgeCommand.StartChatStream, { providerId: 'openai', prompt: '' }),
			/Invalid arguments/
		);
		await assert.rejects(
			() => serverChannel.call(undefined, 'unknownCommand'),
			/Command not found/
		);
	});

	test('connects and disconnects provider without storing raw keys in storageService', async () => {
		const { service, storage } = createHarness();
		const fakeKey = 'sk-proj-testStorageClean1234567890';

		const connected = await service.connectProvider('openai', fakeKey);
		assert.strictEqual(connected.connected, true);
		assert.strictEqual(connected.maskedHint, '••••7890');
		assert.strictEqual(connected.discoveredModelCount, 2);

		const serializedStorage = JSON.stringify(Array.from(storage.keys(StorageScope.PROFILE, 0)));
		assert.strictEqual(serializedStorage.includes(fakeKey), false);
		assert.strictEqual(storage.get('nexus.activeProvider', StorageScope.PROFILE) ?? 'openai', 'openai');

		const disconnected = await service.disconnectProvider('openai');
		assert.strictEqual(disconnected.connected, false);
		assert.strictEqual(disconnected.discoveredModelCount, 0);
	});

	test('assembles live streaming deltas, tool calls, usage, cancellation, and live provider switching', async () => {
		const { service, bridge } = createHarness();
		await service.connectProvider('openai', 'sk-proj-streamkey1234567890');

		await service.submitRequest('Analyze repository');
		await new Promise(resolve => setTimeout(resolve, 25));

		let turns = service.getTurns();
		assert.strictEqual(turns.length, 2);
		assert.strictEqual(turns[0].role, 'user');
		assert.strictEqual(turns[1].role, 'assistant');
		assert.strictEqual(turns[1].modelId, 'gpt-5-mini');
		assert.strictEqual(turns[1].masterPlan?.intent, 'code_implementation');
		assert.strictEqual(turns[1].masterPlan?.tasks.length, 1);
		assert.strictEqual(turns[1].masterPlan?.tasks[0].agentSource, 'created');
		assert.strictEqual(turns[1].masterPlan?.tasks[0].agentVersion, '1.0.0');
		assert.strictEqual(turns[1].masterPlan?.tasks[0].executionMode, 'autonomous_phase5');
		assert.strictEqual(turns[1].masterPlan?.tasks[0].toolExecutions?.length, 1);
		assert.strictEqual(turns[1].masterPlan?.pendingApprovals?.[0].status, 'pending');

		const resolvedAppr = await service.resolveApproval('appr_test_1', 'approve', 'Verified safe');
		assert.strictEqual(resolvedAppr.status, 'approved');
		assert.strictEqual(service.getTurns()[1].masterPlan?.pendingApprovals?.[0].status, 'approved');
		assert.strictEqual(turns[1].content, 'Hello from NEXUS.');
		assert.strictEqual(turns[1].thinking, 'Analyzing code... ');
		assert.strictEqual(turns[1].toolCalls?.length, 1);
		assert.strictEqual(turns[1].usage?.totalTokens, 150);
		assert.strictEqual(turns[1].status, 'completed');
		assert.strictEqual(service.isStreaming(), false);

		// Live switch provider without restart & test cancellation
		service.setActiveProvider('anthropic');
		assert.strictEqual(service.getActiveProvider(), 'anthropic');
		bridge.slowMode = true;

		await service.submitRequest('Slow stream');
		assert.strictEqual(service.isStreaming(), true);
		const canceled = await service.cancelActiveRequest();
		assert.strictEqual(canceled, true);

		await new Promise(resolve => setTimeout(resolve, 40));
		turns = service.getTurns();
		const lastTurn = turns[turns.length - 1];
		assert.strictEqual(lastTurn.providerId, 'anthropic');
		assert.strictEqual(lastTurn.status, 'canceled');
		assert.strictEqual(service.isStreaming(), false);

		service.clearSession();
		assert.strictEqual(service.getTurns().length, 0);
	});

	test('supports multi-session switching, context attachments, retry, and restart recovery without replaying interrupted streams', async () => {
		const { service, bridge, storage } = createHarness();
		await service.connectProvider('openai', 'sk-proj-phase6key1234567890');

		// Context attachments enforce workspace boundaries and block secret files
		assert.strictEqual(service.attachContext('../outside.py'), false);
		assert.strictEqual(service.attachContext('.env'), false);
		assert.strictEqual(service.attachContext('src/app.py'), true);
		assert.strictEqual(service.getContextAttachments().length, 1);

		const firstSessionId = service.getActiveSessionId();
		await service.submitRequest('First session request');
		await new Promise(resolve => setTimeout(resolve, 25));
		assert.strictEqual(service.getTurns().length, 2);
		assert.deepStrictEqual(service.getTurns()[0].contextPaths, ['src/app.py']);

		// Create second session and switch between sessions
		const secondSessionId = service.createNewSession('Second Session');
		assert.notStrictEqual(secondSessionId, firstSessionId);
		assert.strictEqual(service.getTurns().length, 0);
		assert.strictEqual(service.getSessions().length, 2);

		service.switchSession(firstSessionId);
		assert.strictEqual(service.getActiveSessionId(), firstSessionId);
		assert.strictEqual(service.getTurns().length, 2);

		// Retry / Regenerate turn
		await service.retryTurn(service.getTurns()[1].id);
		await new Promise(resolve => setTimeout(resolve, 25));
		assert.strictEqual(service.getTurns().length, 4);

		// Simulate interrupted running turn followed by IDE restart using the same storageService
		bridge.slowMode = true;
		await service.submitRequest('Interrupted streaming turn');
		assert.strictEqual(service.getTurns()[service.getTurns().length - 1].status, 'running');

		const serverChannel2 = new NexusMainChannel(bridge);
		const client2 = new NexusChannelClient(new InMemoryServerChannelClient(serverChannel2));
		const logService2 = store.add(new NullLogService());
		const restartedService = store.add(new NexusClientServiceBase(client2, storage, logService2));

		const recoveredTurns = restartedService.getTurns();
		const lastRecovered = recoveredTurns[recoveredTurns.length - 1];
		assert.strictEqual(lastRecovered.status, 'canceled');
		assert.strictEqual(lastRecovered.content.includes('non-idempotent tool calls were not replayed'), true);
	});

	test('manages project intelligence index status, persistent memories, stale invalidation, and secret redaction', async () => {
		const { service } = createHarness();

		const mem = service.upsertProjectMemory({
			category: 'architecture',
			title: 'Service Layer Pattern',
			content: 'Uses DI decorators (redacted sk-proj-secretKey9876543210123456).',
			summaryType: 'verified_fact',
			verificationStatus: 'verified',
			sourceProvenance: 'user',
			relatedFiles: ['src/app.py']
		});
		assert.strictEqual(mem.content.includes('sk-proj-secretKey'), false);
		assert.strictEqual(mem.verificationStatus, 'verified');

		// Model summaries cannot claim verified status automatically
		const modelMem = service.upsertProjectMemory({
			category: 'implementation_history',
			title: 'Model Summary',
			content: 'Summary of module.',
			summaryType: 'model_summary',
			verificationStatus: 'verified',
			sourceProvenance: 'model',
			relatedFiles: []
		});
		assert.strictEqual(modelMem.verificationStatus, 'unverified');

		// Invalidate stale memories when underlying file changes
		const invalidated = service.invalidateStaleMemoriesForPath('src/app.py');
		assert.strictEqual(invalidated, 1);
		const updatedMem = service.getProjectMemories().find(m => m.memoryId === mem.memoryId)!;
		assert.strictEqual(updatedMem.verificationStatus, 'stale');

		// Reindex workspace and delete memory
		const idxStatus = await service.reindexWorkspace();
		assert.strictEqual(idxStatus.status, 'completed');
		assert.strictEqual(service.deleteProjectMemory(modelMem.memoryId), true);
		assert.strictEqual(service.getProjectMemories().length, 1);
	});
});
