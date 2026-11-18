/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import assert from 'assert';
import { mainWindow } from '../../../../../base/browser/window.js';
import { Emitter, Event as VsEvent } from '../../../../../base/common/event.js';
import { Disposable, toDisposable } from '../../../../../base/common/lifecycle.js';
import { ensureNoDisposablesAreLeakedInTestSuite } from '../../../../../base/test/common/utils.js';
import { NullLogService } from '../../../../../platform/log/common/log.js';
import { INexusMainBridgeService } from '../../../../../platform/nexus/common/nexusIpc.js';
import { maskApiKeyHint } from '../../../../../platform/nexus/common/nexusRedaction.js';
import { NexusClientServiceBase } from '../../../../../platform/nexus/common/nexusService.js';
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
} from '../../../../../platform/nexus/common/nexusTypes.js';
import { InMemoryStorageService } from '../../../../../platform/storage/common/storage.js';
import { NexusChatWidget } from '../../browser/nexusChatWidget.js';

class StubNexusBridge extends Disposable implements INexusMainBridgeService {

	private readonly _onDidChangeBackendHealth = this._register(new Emitter<INexusBackendHealth>());
	readonly onDidChangeBackendHealth: VsEvent<INexusBackendHealth> = this._onDidChangeBackendHealth.event;

	private readonly _onDidStreamEvent = this._register(new Emitter<INexusStreamEvent>());
	readonly onDidStreamEvent: VsEvent<INexusStreamEvent> = this._onDidStreamEvent.event;

	private readonly statuses = new Map<NexusProviderId, INexusProviderConnectionStatus>();
	private readonly canceled = new Set<string>();
	public slowStream = false;

	constructor() {
		super();
		for (const p of NEXUS_PROVIDERS) {
			this.statuses.set(p.id, {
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
		const providers = NEXUS_PROVIDERS.map(p => this.statuses.get(p.id)!);
		return {
			phase: 8,
			state: 'connected',
			backendSupervisorConfigured: true,
			configuredProviders: providers.filter(p => p.connected).map(p => p.providerId),
			providers,
			sessionUsage: createEmptySessionUsage(),
			electronSecurityPreserved: true,
			message: 'Supervised FastAPI Model Gateway active.',
			checkedAt: 2000
		};
	}

	fireBackendHealth(health: INexusBackendHealth): void {
		this._onDidChangeBackendHealth.fire(health);
	}

	async connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		const status: INexusProviderConnectionStatus = {
			providerId,
			connected: true,
			validated: true,
			maskedHint: maskApiKeyHint(apiKey),
			discoveredModelCount: 3,
			models: [],
			lastValidatedAt: 2000,
			lastError: null
		};
		this.statuses.set(providerId, status);
		this._onDidChangeBackendHealth.fire(await this.getBackendHealth());
		return status;
	}

	async validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		return this.statuses.get(providerId)!;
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
		this.statuses.set(providerId, status);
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
					runId: 'run_ui_1',
					intent: 'architecture_design',
					complexityTier: 'tier_2_multi_dag',
					desiredOutcome: 'Summarize repository architecture',
					acceptanceCriteria: ['Honor selected provider'],
					parallelLayers: [['task_1_research']],
					requiresApproval: false,
					approvalReasons: [],
					verificationStatus: 'paused_approval_gate',
					verificationSummary: 'Validated 1 DAG task.',
					pendingApprovals: [
						{
							approvalId: 'appr_ui_1',
							runId: 'run_ui_1',
							taskId: 'task_1_research',
							sessionId: args.sessionId,
							specialistId: 'dyn_research_graphql_v1_0_0',
							specialistDisplayName: 'Codebase Researcher (Graphql)',
							toolId: 'run_terminal',
							requestedAction: 'Run destructive command requires explicit user approval.',
							targetResources: ['terminal'],
							exactCommandOrChange: 'git reset --hard',
							riskLevel: 'critical',
							expectedImpact: 'Resets working tree',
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
							checkpointRef: 'refs/nexus/checkpoints/run_ui_1/cp99',
							toolExecutions: [
								{
									executionId: 'texec_ui_1',
									callId: 'c_ui_1',
									taskId: 'task_1_research',
									specialistId: 'dyn_research_graphql_v1_0_0',
									toolId: 'apply_patch',
									toolVersion: '1.0.0',
									status: 'completed',
									riskLevel: 'medium',
									summary: 'Patched src/service.py',
									diffPreview: '@@ -1 +1 @@\n-a\n+b',
									modifiedFiles: ['src/service.py'],
									checkpointRef: 'refs/nexus/checkpoints/run_ui_1/cp99',
									testSummary: {
										framework: 'pytest',
										command: 'pytest -q',
										passed: true,
										exitCode: 0,
										passedCount: 2,
										failedCount: 0,
										skippedCount: 0,
										failedTests: [],
										failureDiagnostics: ''
									}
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
				stepDetail: `Selected ${modelId} for ${args.providerId}`
			});
			this._onDidStreamEvent.fire({
				type: 'text_delta',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				delta: 'Streaming response chunk in `src/service.py`:\n```python\ndef greet():\n    return "hi"\n```'
			});

			if (this.slowStream) {
				setTimeout(() => {
					if (this.canceled.has(args.requestId)) {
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
				type: 'usage',
				requestId: args.requestId,
				sessionId: args.sessionId,
				providerId: args.providerId,
				usage: {
					modelId,
					inputTokens: 200,
					outputTokens: 50,
					cachedInputTokens: 0,
					reasoningTokens: 0,
					totalTokens: 250,
					estimatedCostUsd: 0.00015,
					costProvenance: 'verified_pricing',
					latencyMs: 18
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
		this.canceled.add(requestId);
		return true;
	}

	async clearBackendSession(_sessionId: string): Promise<void> { }

	async resolveApproval(args: INexusResolveApprovalArgs): Promise<INexusApprovalRequest> {
		return {
			approvalId: args.approvalId,
			runId: 'run_ui_1',
			taskId: 'task_1_research',
			sessionId: 'sess_ui',
			specialistId: 'dyn_research_graphql_v1_0_0',
			specialistDisplayName: 'Codebase Researcher (Graphql)',
			toolId: 'run_terminal',
			requestedAction: 'Run destructive command requires explicit user approval.',
			targetResources: ['terminal'],
			exactCommandOrChange: 'git reset --hard',
			riskLevel: 'critical',
			expectedImpact: 'Resets working tree',
			status: args.decision === 'approve' ? 'approved' : args.decision === 'reject' ? 'rejected' : 'canceled',
			decisionReason: args.reason ?? null
		};
	}
}

suite('NexusChatWidget', () => {
	const store = ensureNoDisposablesAreLeakedInTestSuite();

	function mountWidget(): { container: HTMLElement; service: NexusClientServiceBase; widget: NexusChatWidget; bridge: StubNexusBridge } {
		const container = mainWindow.document.createElement('div');
		mainWindow.document.body.appendChild(container);
		store.add(toDisposable(() => container.remove()));

		const bridge = store.add(new StubNexusBridge());
		const storageService = store.add(new InMemoryStorageService());
		const logService = store.add(new NullLogService());
		const service = store.add(new NexusClientServiceBase(bridge, storageService, logService));
		const widget = store.add(new NexusChatWidget(container, service));

		return { container, service, widget, bridge };
	}

	test('renders strictly three official providers with zero manual model pickers', () => {
		const { container } = mountWidget();

		const selects = container.querySelectorAll('select');
		assert.strictEqual(selects.length, 1);

		const select = selects[0] as HTMLSelectElement;
		assert.deepStrictEqual(Array.from(select.options).map(o => o.value), ['openai', 'anthropic', 'gemini']);
		assert.ok(container.querySelector('.nexus-empty-state'));
		assert.strictEqual((container.querySelector('.nexus-clear-button') as HTMLElement).hidden, true);
		assert.strictEqual((container.querySelector('.nexus-stop-button') as HTMLElement).hidden, true);
	});

	test('connects provider key in settings drawer, wipes password input, and displays connected badge', async () => {
		const { container } = mountWidget();

		const toggleBtn = container.querySelector('.nexus-settings-toggle') as HTMLButtonElement;
		const settingsPanel = container.querySelector('.nexus-settings-panel') as HTMLElement;
		assert.strictEqual(settingsPanel.hidden, true);

		toggleBtn.click();
		assert.strictEqual(settingsPanel.hidden, false);

		const openaiInput = container.querySelector('.nexus-api-key-input[data-provider="openai"]') as HTMLInputElement;
		const connectBtn = container.querySelector('.nexus-key-action-primary[data-provider="openai"]') as HTMLButtonElement;
		openaiInput.value = 'sk-proj-testUiKeySecret99887766';
		connectBtn.click();

		// Password field must be wiped immediately before async resolution.
		assert.strictEqual(openaiInput.value, '');

		await new Promise(resolve => setTimeout(resolve, 15));

		const openaiCard = container.querySelector('.nexus-provider-card[data-provider="openai"]') as HTMLElement;
		assert.strictEqual(openaiCard.dataset.connected, 'true');
		assert.ok(openaiCard.textContent?.includes('3 models'));
		assert.ok(openaiCard.textContent?.includes('••••7766'));
	});

	test('streams assistant output with model badge and usage, supports live switch, and cancels active stream', async () => {
		const { container, service, bridge } = mountWidget();
		await service.connectProvider('openai', 'sk-proj-streamUiTestKey123456');

		const input = container.querySelector('.nexus-composer-input') as HTMLTextAreaElement;
		const sendButton = container.querySelector('.nexus-send-button') as HTMLButtonElement;
		input.value = 'Summarize architecture';
		sendButton.click();

		await new Promise(resolve => setTimeout(resolve, 25));

		const assistantCard = container.querySelector('.nexus-turn-assistant') as HTMLElement | null;
		assert.ok(assistantCard);
		assert.ok(assistantCard.textContent?.includes('Streaming response chunk'));
		assert.ok(assistantCard.querySelector('.nexus-master-plan')?.textContent?.includes('architecture_design'));
		assert.strictEqual(assistantCard.querySelectorAll('.nexus-dag-task').length, 1);
		assert.ok(assistantCard.querySelector('.nexus-dag-source-badge')?.textContent?.includes('Created'));
		assert.ok(assistantCard.querySelector('.nexus-tool-evidence')?.textContent?.includes('apply_patch'));
		assert.ok(assistantCard.querySelector('.nexus-test-summary-badge')?.textContent?.includes('PASSED'));
		assert.ok(assistantCard.querySelector('.nexus-approval-card'));
		assert.ok(assistantCard.querySelector('.nexus-code-block'));
		assert.ok(assistantCard.querySelector('.nexus-code-copy-btn'));
		assert.ok(assistantCard.querySelector('.nexus-code-apply-btn'));
		assert.ok(assistantCard.querySelector('.nexus-file-ref-pill'));

		const approveBtn = assistantCard.querySelector('.nexus-approval-btn.is-approve') as HTMLButtonElement;
		assert.ok(approveBtn);
		approveBtn.click();
		await new Promise(resolve => setTimeout(resolve, 15));
		const updatedApprCard = container.querySelector('.nexus-approval-card') as HTMLElement;
		assert.strictEqual(updatedApprCard.dataset.status, 'approved');
		assert.ok(assistantCard.querySelector('.nexus-model-badge')?.textContent?.includes('gpt-5-mini'));
		assert.ok(assistantCard.querySelector('.nexus-usage-footer')?.textContent?.includes('250 total tok'));

		const traceToggle = container.querySelector('.nexus-trace-toggle') as HTMLButtonElement;
		traceToggle.click();
		assert.strictEqual(traceToggle.getAttribute('aria-expanded'), 'true');

		// Switch provider live and verify Stop button cancels slow stream.
		const select = container.querySelector('.nexus-provider-select') as HTMLSelectElement;
		select.value = 'anthropic';
		select.dispatchEvent(new Event('change'));
		assert.strictEqual(service.getActiveProvider(), 'anthropic');

		bridge.slowStream = true;
		input.value = 'Long task';
		sendButton.click();

		await new Promise(resolve => setTimeout(resolve, 5));
		const stopButton = container.querySelector('.nexus-stop-button') as HTMLButtonElement;
		assert.strictEqual(stopButton.hidden, false);
		stopButton.click();

		await new Promise(resolve => setTimeout(resolve, 40));
		const cards = container.querySelectorAll('.nexus-turn-assistant');
		const lastCard = cards[cards.length - 1] as HTMLElement;
		assert.strictEqual(lastCard.dataset.status, 'canceled');
		assert.ok(lastCard.textContent?.includes('Canceled'));

		const clearButton = container.querySelector('.nexus-clear-button') as HTMLButtonElement;
		clearButton.click();
		assert.strictEqual(service.getTurns().length, 0);
	});

	test('supports session switcher pills, context attachment chips, code block Apply/Copy actions, and search filtering', async () => {
		const { container, service } = mountWidget();
		await service.connectProvider('openai', 'sk-proj-uiPhase6Key123456');

		// Attach context via UI
		const ctxInput = container.querySelector('.nexus-context-input') as HTMLInputElement;
		const attachBtn = container.querySelector('.nexus-attach-btn') as HTMLButtonElement;
		ctxInput.value = 'src/service.py';
		attachBtn.click();
		assert.strictEqual(container.querySelectorAll('.nexus-context-chip').length, 1);

		// Submit prompt
		const input = container.querySelector('.nexus-composer-input') as HTMLTextAreaElement;
		const sendButton = container.querySelector('.nexus-send-button') as HTMLButtonElement;
		input.value = 'Update service';
		sendButton.click();
		await new Promise(resolve => setTimeout(resolve, 25));

		// Verify user turn context chip and code block Apply event
		assert.strictEqual(container.querySelectorAll('.nexus-turn-user .nexus-file-ref-pill').length, 1);
		let appliedCode = '';
		const sub = service.onDidRequestApplyCode(ev => {
			appliedCode = ev.code;
		});
		const applyBtn = container.querySelector('.nexus-code-apply-btn') as HTMLButtonElement;
		applyBtn.click();
		assert.ok(appliedCode.includes('def greet():'));
		sub.dispose();

		// Create new session via + New button and switch back via session pill
		const newSessionBtn = container.querySelector('.nexus-new-session-btn') as HTMLButtonElement;
		newSessionBtn.click();
		assert.ok(container.querySelector('.nexus-empty-state'));
		const pills = container.querySelectorAll('.nexus-session-pill');
		assert.strictEqual(pills.length, 2);
		(pills[1] as HTMLButtonElement).click();
		assert.strictEqual(container.querySelectorAll('.nexus-turn').length, 2);

		// Filter turns via search input
		const searchInput = container.querySelector('.nexus-search-input') as HTMLInputElement;
		searchInput.value = 'nonexistent_query_xyz';
		searchInput.dispatchEvent(new Event('input'));
		assert.ok(container.querySelector('.nexus-search-empty'));

		// Inspect Project Memory drawer, stale warning, reindex, and delete controls
		service.invalidateStaleMemoriesForPath('src/service.py', 'src/service.py modified on disk');
		const memToggleBtn = container.querySelector('.nexus-memory-toggle-btn') as HTMLButtonElement;
		assert.ok(memToggleBtn.textContent?.includes('stale'));
		memToggleBtn.click();
		const memPanel = container.querySelector('.nexus-memory-panel') as HTMLElement;
		assert.strictEqual(memPanel.hidden, false);
		assert.ok(memPanel.querySelector('.nexus-stale-memory-warning'));

		const reindexBtn = container.querySelector('.nexus-reindex-btn') as HTMLButtonElement;
		reindexBtn.click();
		await new Promise(resolve => setTimeout(resolve, 10));
		assert.ok(container.querySelector('.nexus-index-status-badge')?.textContent?.includes('Index Ready'));

		const delBtn = memPanel.querySelector('.nexus-memory-delete-btn') as HTMLButtonElement;
		delBtn.click();
		assert.strictEqual(service.getProjectMemories().length, 0);
	});

	test('handles Phase 8 backend supervisor disconnected and recovery health transitions cleanly', async () => {
		const { container, service, bridge } = mountWidget();
		await service.refreshBackendHealth();

		assert.strictEqual(service.getBackendHealth().phase, 8);
		assert.strictEqual(service.getBackendHealth().electronSecurityPreserved, true);

		const badge = container.querySelector('.nexus-status-pill') as HTMLElement;
		assert.strictEqual(badge.dataset.state, 'connected');
		assert.ok(badge.textContent?.includes('Backend Connected'));

		bridge.fireBackendHealth({
			phase: 8,
			state: 'error',
			backendSupervisorConfigured: true,
			configuredProviders: [],
			providers: [],
			sessionUsage: createEmptySessionUsage(),
			electronSecurityPreserved: true,
			message: 'Supervised FastAPI backend exited unexpectedly.',
			checkedAt: 3000
		});

		assert.strictEqual(badge.dataset.state, 'error');
		assert.ok(badge.textContent?.includes('Backend Error'));

		bridge.fireBackendHealth(await bridge.getBackendHealth());
		assert.strictEqual(badge.dataset.state, 'connected');
		assert.ok(badge.textContent?.includes('Backend Connected'));
	});
});
