/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { ChildProcessWithoutNullStreams, spawn } from 'child_process';
import * as crypto from 'crypto';
import * as fs from 'fs';
import { Disposable } from '../../../base/common/lifecycle.js';
import { join } from '../../../base/common/path.js';
import { isWindows } from '../../../base/common/platform.js';
import { IEnvironmentMainService } from '../../environment/electron-main/environmentMainService.js';
import { ILifecycleMainService } from '../../lifecycle/electron-main/lifecycleMainService.js';
import { ILogService } from '../../log/common/log.js';
import { redactNexusSecrets } from '../common/nexusRedaction.js';
import {
	INexusApprovalRequest,
	INexusBackendHealth,
	INexusMasterPlanSummary,
	INexusMemoryItem,
	INexusModelSummary,
	INexusProviderConnectionStatus,
	INexusResolveApprovalArgs,
	INexusSessionUsageSummary,
	INexusStartChatStreamArgs,
	INexusStreamEvent,
	INexusTaskNodeSummary,
	INexusTestExecutionSummary,
	INexusToolCallItem,
	INexusToolExecutionEvidence,
	INexusUsageMetrics,
	INexusWorkspaceIndexStatus,
	isNexusProviderId,
	NexusExecutionStageStatus,
	NexusMetadataProvenance,
	NexusProviderId,
	NexusStreamEventType
} from '../common/nexusTypes.js';

interface IRawModelSummary {
	readonly model_id: string;
	readonly display_name: string;
	readonly context_window: number | null;
	readonly supports_tools: boolean | null;
	readonly supports_structured_output: boolean | null;
	readonly supports_reasoning: boolean | null;
	readonly supports_vision: boolean | null;
	readonly metadata_provenance: NexusMetadataProvenance;
}

interface IRawProviderStatus {
	readonly provider_id: NexusProviderId;
	readonly connected: boolean;
	readonly validated: boolean;
	readonly masked_hint: string | null;
	readonly discovered_model_count: number;
	readonly models: readonly IRawModelSummary[];
	readonly last_validated_at: number | null;
	readonly last_error: string | null;
}

interface IRawSessionUsage {
	readonly total_requests: number;
	readonly total_input_tokens: number;
	readonly total_output_tokens: number;
	readonly total_tokens: number;
	readonly total_estimated_cost_usd: number;
	readonly has_unpriced_calls: boolean;
}

interface IRawHealthResponse {
	readonly phase: number;
	readonly status: string;
	readonly version: string;
	readonly providers: readonly IRawProviderStatus[];
	readonly session_usage: IRawSessionUsage;
}

interface IRawToolCall {
	readonly call_id: string;
	readonly name: string;
	readonly arguments_json: string;
	readonly opaque_thought_signature?: string | null;
}

interface IRawTestExecutionSummary {
	readonly framework: string;
	readonly command: string;
	readonly passed: boolean;
	readonly exit_code: number;
	readonly passed_count?: number;
	readonly failed_count?: number;
	readonly skipped_count?: number;
	readonly failed_tests?: readonly string[];
	readonly failure_diagnostics?: string;
}

interface IRawToolExecutionEvidence {
	readonly execution_id: string;
	readonly call_id: string;
	readonly task_id: string;
	readonly specialist_id: string;
	readonly tool_id: string;
	readonly tool_version?: string;
	readonly status: string;
	readonly risk_level?: string;
	readonly approval_request_id?: string | null;
	readonly summary: string;
	readonly stdout?: string;
	readonly stderr?: string;
	readonly exit_code?: number | null;
	readonly diff_preview?: string;
	readonly modified_files?: readonly string[];
	readonly checkpoint_ref?: string | null;
	readonly test_summary?: IRawTestExecutionSummary | null;
	readonly error_message?: string | null;
	readonly duration_ms?: number;
}

interface IRawApprovalRequest {
	readonly approval_id: string;
	readonly run_id: string;
	readonly task_id: string;
	readonly session_id: string;
	readonly specialist_id: string;
	readonly specialist_display_name: string;
	readonly tool_id: string;
	readonly requested_action: string;
	readonly target_resources?: readonly string[];
	readonly exact_command_or_change?: string;
	readonly risk_level?: string;
	readonly expected_impact?: string;
	readonly status: 'pending' | 'approved' | 'rejected' | 'canceled';
	readonly decision_reason?: string | null;
}

interface IRawTaskNodeSummary {
	readonly task_id: string;
	readonly title: string;
	readonly specialist_role: string;
	readonly dependencies?: readonly string[];
	readonly status: string;
	readonly agent_id?: string | null;
	readonly agent_display_name?: string | null;
	readonly agent_version?: string | null;
	readonly agent_source?: 'reused' | 'created' | null;
	readonly agent_lifecycle?: string | null;
	readonly execution_mode?: string | null;
	readonly worktree_path?: string | null;
	readonly checkpoint_ref?: string | null;
	readonly tool_executions?: readonly IRawToolExecutionEvidence[];
	readonly selected_model_id?: string | null;
	readonly routing_reason?: string | null;
	readonly requires_approval?: boolean;
	readonly approval_reason?: string | null;
	readonly result_summary?: string | null;
}

interface IRawMemoryItem {
	readonly memory_id: string;
	readonly category: string;
	readonly title: string;
	readonly content: string;
	readonly summary_type?: 'verified_fact' | 'model_summary' | 'user_preference';
	readonly verification_status?: 'verified' | 'unverified' | 'stale' | 'invalidated';
	readonly source_provenance?: string;
	readonly related_files?: readonly string[];
	readonly invalidation_reason?: string | null;
	readonly updated_at?: number;
}

interface IRawWorkspaceIndexStatus {
	readonly workspace_id: string;
	readonly workspace_root: string;
	readonly status: 'idle' | 'indexing' | 'completed' | 'canceled' | 'error';
	readonly total_files?: number;
	readonly total_chunks?: number;
	readonly total_symbols?: number;
	readonly last_duration_ms?: number;
}

interface IRawMasterPlanSummary {
	readonly run_id: string;
	readonly intent: string;
	readonly complexity_tier: string;
	readonly desired_outcome: string;
	readonly acceptance_criteria?: readonly string[];
	readonly parallel_layers?: readonly (readonly string[])[];
	readonly requires_approval?: boolean;
	readonly approval_reasons?: readonly string[];
	readonly verification_status?: string;
	readonly verification_summary?: string;
	readonly pending_approvals?: readonly IRawApprovalRequest[];
	readonly retrieved_memories?: readonly IRawMemoryItem[];
	readonly stale_memories?: readonly IRawMemoryItem[];
	readonly index_status?: IRawWorkspaceIndexStatus | null;
	readonly tasks?: readonly IRawTaskNodeSummary[];
}

interface IRawUsageMetrics {
	readonly model_id: string;
	readonly input_tokens: number;
	readonly output_tokens: number;
	readonly cached_input_tokens: number;
	readonly reasoning_tokens: number;
	readonly total_tokens: number;
	readonly estimated_cost_usd: number | null;
	readonly cost_provenance: 'verified_pricing' | 'unknown';
	readonly latency_ms: number;
}

interface IRawStreamEvent {
	readonly type: NexusStreamEventType;
	readonly request_id: string;
	readonly session_id: string;
	readonly provider_id: NexusProviderId;
	readonly model_id?: string | null;
	readonly delta?: string | null;
	readonly step_id?: string | null;
	readonly step_label?: string | null;
	readonly step_status?: NexusExecutionStageStatus | null;
	readonly step_detail?: string | null;
	readonly master_plan?: IRawMasterPlanSummary | null;
	readonly tool_call?: IRawToolCall | null;
	readonly structured_output_json?: string | null;
	readonly usage?: IRawUsageMetrics | null;
	readonly error_code?: string | null;
	readonly error_message?: string | null;
	readonly retryable?: boolean;
	readonly opaque_state?: Record<string, unknown> | null;
}

function mapModelSummary(raw: IRawModelSummary): INexusModelSummary {
	return {
		modelId: raw.model_id,
		displayName: raw.display_name,
		contextWindow: raw.context_window ?? null,
		supportsTools: raw.supports_tools ?? null,
		supportsStructuredOutput: raw.supports_structured_output ?? null,
		supportsReasoning: raw.supports_reasoning ?? null,
		supportsVision: raw.supports_vision ?? null,
		metadataProvenance: raw.metadata_provenance ?? 'unknown'
	};
}

export function mapProviderStatus(raw: IRawProviderStatus): INexusProviderConnectionStatus {
	return {
		providerId: raw.provider_id,
		connected: Boolean(raw.connected),
		validated: Boolean(raw.validated),
		maskedHint: raw.masked_hint ?? null,
		discoveredModelCount: Number(raw.discovered_model_count ?? 0),
		models: Array.isArray(raw.models) ? raw.models.map(mapModelSummary) : [],
		lastValidatedAt: raw.last_validated_at ?? null,
		lastError: raw.last_error ? redactNexusSecrets(raw.last_error) : null
	};
}

function mapUsageMetrics(raw: IRawUsageMetrics): INexusUsageMetrics {
	return {
		modelId: raw.model_id,
		inputTokens: Number(raw.input_tokens ?? 0),
		outputTokens: Number(raw.output_tokens ?? 0),
		cachedInputTokens: Number(raw.cached_input_tokens ?? 0),
		reasoningTokens: Number(raw.reasoning_tokens ?? 0),
		totalTokens: Number(raw.total_tokens ?? 0),
		estimatedCostUsd: typeof raw.estimated_cost_usd === 'number' ? raw.estimated_cost_usd : null,
		costProvenance: raw.cost_provenance === 'verified_pricing' ? 'verified_pricing' : 'unknown',
		latencyMs: Number(raw.latency_ms ?? 0)
	};
}

function mapSessionUsage(raw: IRawSessionUsage | undefined): INexusSessionUsageSummary {
	if (!raw) {
		return {
			totalRequests: 0,
			totalInputTokens: 0,
			totalOutputTokens: 0,
			totalTokens: 0,
			totalEstimatedCostUsd: 0,
			hasUnpricedCalls: false
		};
	}
	return {
		totalRequests: Number(raw.total_requests ?? 0),
		totalInputTokens: Number(raw.total_input_tokens ?? 0),
		totalOutputTokens: Number(raw.total_output_tokens ?? 0),
		totalTokens: Number(raw.total_tokens ?? 0),
		totalEstimatedCostUsd: Number(raw.total_estimated_cost_usd ?? 0),
		hasUnpricedCalls: Boolean(raw.has_unpriced_calls)
	};
}

function mapToolCall(raw: IRawToolCall): INexusToolCallItem {
	return {
		callId: raw.call_id,
		name: raw.name,
		argumentsJson: raw.arguments_json,
		opaqueThoughtSignature: raw.opaque_thought_signature ?? null
	};
}

function mapTestSummary(raw: IRawTestExecutionSummary): INexusTestExecutionSummary {
	return {
		framework: raw.framework,
		command: redactNexusSecrets(raw.command),
		passed: Boolean(raw.passed),
		exitCode: Number(raw.exit_code ?? 0),
		passedCount: Number(raw.passed_count ?? 0),
		failedCount: Number(raw.failed_count ?? 0),
		skippedCount: Number(raw.skipped_count ?? 0),
		failedTests: Array.isArray(raw.failed_tests) ? raw.failed_tests : [],
		failureDiagnostics: raw.failure_diagnostics ? redactNexusSecrets(raw.failure_diagnostics) : ''
	};
}

function mapToolExecutionEvidence(raw: IRawToolExecutionEvidence): INexusToolExecutionEvidence {
	return {
		executionId: raw.execution_id,
		callId: raw.call_id,
		taskId: raw.task_id,
		specialistId: raw.specialist_id,
		toolId: raw.tool_id,
		toolVersion: raw.tool_version ?? '1.0.0',
		status: raw.status,
		riskLevel: raw.risk_level ?? 'low',
		approvalRequestId: raw.approval_request_id ?? null,
		summary: redactNexusSecrets(raw.summary),
		stdout: raw.stdout ? redactNexusSecrets(raw.stdout) : undefined,
		stderr: raw.stderr ? redactNexusSecrets(raw.stderr) : undefined,
		exitCode: raw.exit_code ?? null,
		diffPreview: raw.diff_preview ? redactNexusSecrets(raw.diff_preview) : undefined,
		modifiedFiles: Array.isArray(raw.modified_files) ? raw.modified_files : [],
		checkpointRef: raw.checkpoint_ref ?? null,
		testSummary: raw.test_summary ? mapTestSummary(raw.test_summary) : null,
		errorMessage: raw.error_message ? redactNexusSecrets(raw.error_message) : null,
		durationMs: Number(raw.duration_ms ?? 0)
	};
}

function mapApprovalRequest(raw: IRawApprovalRequest): INexusApprovalRequest {
	return {
		approvalId: raw.approval_id,
		runId: raw.run_id,
		taskId: raw.task_id,
		sessionId: raw.session_id,
		specialistId: raw.specialist_id,
		specialistDisplayName: raw.specialist_display_name,
		toolId: raw.tool_id,
		requestedAction: redactNexusSecrets(raw.requested_action),
		targetResources: Array.isArray(raw.target_resources) ? raw.target_resources : [],
		exactCommandOrChange: raw.exact_command_or_change ? redactNexusSecrets(raw.exact_command_or_change) : '',
		riskLevel: raw.risk_level ?? 'high',
		expectedImpact: raw.expected_impact ? redactNexusSecrets(raw.expected_impact) : '',
		status: raw.status,
		decisionReason: raw.decision_reason ?? null
	};
}

function mapTaskNodeSummary(raw: IRawTaskNodeSummary): INexusTaskNodeSummary {
	return {
		taskId: raw.task_id,
		title: raw.title,
		specialistRole: raw.specialist_role,
		dependencies: Array.isArray(raw.dependencies) ? raw.dependencies : [],
		status: raw.status,
		agentId: raw.agent_id ?? null,
		agentDisplayName: raw.agent_display_name ?? null,
		agentVersion: raw.agent_version ?? null,
		agentSource: raw.agent_source === 'created' || raw.agent_source === 'reused' ? raw.agent_source : null,
		agentLifecycle: raw.agent_lifecycle ?? null,
		executionMode: raw.execution_mode ?? null,
		worktreePath: raw.worktree_path ?? null,
		checkpointRef: raw.checkpoint_ref ?? null,
		toolExecutions: Array.isArray(raw.tool_executions) ? raw.tool_executions.map(mapToolExecutionEvidence) : [],
		selectedModelId: raw.selected_model_id ?? null,
		routingReason: raw.routing_reason ?? null,
		requiresApproval: Boolean(raw.requires_approval),
		approvalReason: raw.approval_reason ?? null,
		resultSummary: raw.result_summary ? redactNexusSecrets(raw.result_summary) : null
	};
}

function mapMemoryItem(raw: IRawMemoryItem): INexusMemoryItem {
	return {
		memoryId: raw.memory_id,
		category: raw.category,
		title: redactNexusSecrets(raw.title),
		content: redactNexusSecrets(raw.content),
		summaryType: raw.summary_type ?? 'verified_fact',
		verificationStatus: raw.verification_status ?? 'verified',
		sourceProvenance: raw.source_provenance ?? 'workspace',
		relatedFiles: Array.isArray(raw.related_files) ? raw.related_files : [],
		invalidationReason: raw.invalidation_reason ? redactNexusSecrets(raw.invalidation_reason) : null,
		updatedAt: Number(raw.updated_at ?? Date.now())
	};
}

function mapWorkspaceIndexStatus(raw: IRawWorkspaceIndexStatus): INexusWorkspaceIndexStatus {
	return {
		workspaceId: raw.workspace_id,
		workspaceRoot: raw.workspace_root,
		status: raw.status ?? 'completed',
		totalFiles: Number(raw.total_files ?? 0),
		totalChunks: Number(raw.total_chunks ?? 0),
		totalSymbols: Number(raw.total_symbols ?? 0),
		lastDurationMs: Number(raw.last_duration_ms ?? 0)
	};
}

function mapMasterPlanSummary(raw: IRawMasterPlanSummary): INexusMasterPlanSummary {
	return {
		runId: raw.run_id,
		intent: raw.intent,
		complexityTier: raw.complexity_tier,
		desiredOutcome: redactNexusSecrets(raw.desired_outcome),
		acceptanceCriteria: Array.isArray(raw.acceptance_criteria) ? raw.acceptance_criteria : [],
		parallelLayers: Array.isArray(raw.parallel_layers) ? raw.parallel_layers : [],
		requiresApproval: Boolean(raw.requires_approval),
		approvalReasons: Array.isArray(raw.approval_reasons) ? raw.approval_reasons : [],
		verificationStatus: raw.verification_status ?? 'planning',
		verificationSummary: raw.verification_summary ? redactNexusSecrets(raw.verification_summary) : '',
		pendingApprovals: Array.isArray(raw.pending_approvals) ? raw.pending_approvals.map(mapApprovalRequest) : [],
		retrievedMemories: Array.isArray(raw.retrieved_memories) ? raw.retrieved_memories.map(mapMemoryItem) : [],
		staleMemories: Array.isArray(raw.stale_memories) ? raw.stale_memories.map(mapMemoryItem) : [],
		indexStatus: raw.index_status ? mapWorkspaceIndexStatus(raw.index_status) : undefined,
		tasks: Array.isArray(raw.tasks) ? raw.tasks.map(mapTaskNodeSummary) : []
	};
}

function mapStreamEvent(raw: IRawStreamEvent): INexusStreamEvent {
	return {
		type: raw.type,
		requestId: raw.request_id,
		sessionId: raw.session_id,
		providerId: isNexusProviderId(raw.provider_id) ? raw.provider_id : 'openai',
		modelId: raw.model_id ?? undefined,
		delta: raw.delta ?? undefined,
		stepId: raw.step_id ?? undefined,
		stepLabel: raw.step_label ?? undefined,
		stepStatus: raw.step_status ?? undefined,
		stepDetail: raw.step_detail ? redactNexusSecrets(raw.step_detail) : undefined,
		masterPlan: raw.master_plan ? mapMasterPlanSummary(raw.master_plan) : undefined,
		toolCall: raw.tool_call ? mapToolCall(raw.tool_call) : undefined,
		structuredOutputJson: raw.structured_output_json ?? undefined,
		usage: raw.usage ? mapUsageMetrics(raw.usage) : undefined,
		errorCode: raw.error_code ?? undefined,
		errorMessage: raw.error_message ? redactNexusSecrets(raw.error_message) : undefined,
		retryable: Boolean(raw.retryable),
		opaqueState: raw.opaque_state ?? undefined
	};
}

/**
 * Supervises the local Python/FastAPI backend child process on 127.0.0.1 with an ephemeral
 * stdin-delivered bearer token and clean lifecycle teardown when NEXUS IDE closes.
 */
export class NexusBackendSupervisor extends Disposable {

	private _child: ChildProcessWithoutNullStreams | undefined;
	private _port: number | undefined;
	private _authToken: string | undefined;
	private _startPromise: Promise<void> | undefined;
	private _stopping = false;

	constructor(
		private readonly environmentMainService: IEnvironmentMainService,
		private readonly lifecycleMainService: ILifecycleMainService,
		private readonly logService: ILogService
	) {
		super();
		this._register(this.lifecycleMainService.onWillShutdown(e => {
			e.join('nexusBackendSupervisor', this.stop());
		}));
	}

	isRunning(): boolean {
		return this._child !== undefined && this._port !== undefined && this._authToken !== undefined;
	}

	async ensureStarted(): Promise<void> {
		if (this.isRunning()) {
			return;
		}
		if (this._stopping) {
			throw new Error('NEXUS backend supervisor is shutting down.');
		}
		if (!this._startPromise) {
			this._startPromise = this.spawnBackend().finally(() => {
				this._startPromise = undefined;
			});
		}
		return this._startPromise;
	}

	async getHealth(backendMessage?: string): Promise<INexusBackendHealth> {
		await this.ensureStarted();
		const raw = await this.requestJson<IRawHealthResponse>('GET', '/v1/health');
		const providers = raw.providers.map(mapProviderStatus);
		const configuredProviders = providers.filter(p => p.connected).map(p => p.providerId);
		return {
			phase: 8,
			state: 'connected',
			backendSupervisorConfigured: true,
			configuredProviders,
			providers,
			sessionUsage: mapSessionUsage(raw.session_usage),
			electronSecurityPreserved: true,
			message: backendMessage ?? `Supervised FastAPI Master Agent & Project Intelligence Engine v${raw.version} active on 127.0.0.1:${this._port}.`,
			checkedAt: Date.now()
		};
	}

	async connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		await this.ensureStarted();
		const raw = await this.requestJson<IRawProviderStatus>('POST', `/v1/providers/${providerId}/connect`, {
			api_key: apiKey,
			validate_live: true
		}, [apiKey]);
		return mapProviderStatus(raw);
	}

	async hydrateProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		await this.ensureStarted();
		const raw = await this.requestJson<IRawProviderStatus>('POST', `/v1/providers/${providerId}/hydrate`, {
			api_key: apiKey,
			validate_live: true
		}, [apiKey]);
		return mapProviderStatus(raw);
	}

	async validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		await this.ensureStarted();
		const raw = await this.requestJson<IRawProviderStatus>('POST', `/v1/providers/${providerId}/validate`);
		return mapProviderStatus(raw);
	}

	async disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		await this.ensureStarted();
		const raw = await this.requestJson<IRawProviderStatus>('POST', `/v1/providers/${providerId}/disconnect`);
		return mapProviderStatus(raw);
	}

	async clearSession(sessionId: string): Promise<void> {
		await this.ensureStarted();
		await this.requestJson('DELETE', `/v1/sessions/${encodeURIComponent(sessionId)}`);
	}

	async resolveApproval(args: INexusResolveApprovalArgs): Promise<INexusApprovalRequest> {
		await this.ensureStarted();
		const raw = await this.requestJson<IRawApprovalRequest>(
			'POST',
			`/v1/approvals/${encodeURIComponent(args.approvalId)}/resolve`,
			{
				decision: args.decision,
				reason: args.reason ?? null
			}
		);
		return mapApprovalRequest(raw);
	}

	async cancelStream(requestId: string): Promise<boolean> {
		if (!this.isRunning()) {
			return false;
		}
		const res = await this.requestJson<{ canceled?: boolean }>('POST', `/v1/chat/cancel/${encodeURIComponent(requestId)}`);
		return Boolean(res.canceled);
	}

	async streamChat(
		args: INexusStartChatStreamArgs,
		onEvent: (event: INexusStreamEvent) => void,
		signal: AbortSignal
	): Promise<void> {
		await this.ensureStarted();

		const payload = {
			request_id: args.requestId,
			session_id: args.sessionId,
			provider_id: args.providerId,
			prompt: args.prompt,
			context_paths: args.contextPaths ?? [],
			history: args.history.map(item => ({
				role: item.role,
				content: item.content,
				tool_calls: (item.toolCalls ?? []).map(tc => ({
					call_id: tc.callId,
					name: tc.name,
					arguments_json: tc.argumentsJson,
					opaque_thought_signature: tc.opaqueThoughtSignature ?? null
				})),
				tool_call_id: item.toolCallId ?? null,
				tool_name: item.toolName ?? null,
				opaque_state: item.opaqueState ?? null
			}))
		};

		await this.streamNdjson('/v1/chat/stream', payload, lineObj => {
			onEvent(mapStreamEvent(lineObj as IRawStreamEvent));
		}, signal);
	}

	async stop(): Promise<void> {
		this._stopping = true;
		const child = this._child;
		this._child = undefined;
		this._port = undefined;
		this._authToken = undefined;

		if (!child) {
			return;
		}

		try {
			child.stdin.end();
		} catch {
			// Pipe already closed
		}

		await new Promise<void>(resolve => {
			if (child.exitCode !== null || child.killed) {
				resolve();
				return;
			}
			const timer = setTimeout(() => {
				try {
					child.kill();
				} catch {
					// Already exited
				}
				resolve();
			}, 1200);
			child.once('exit', () => {
				clearTimeout(timer);
				resolve();
			});
		});
	}

	override dispose(): void {
		void this.stop();
		super.dispose();
	}

	private async resolvePythonExecutable(): Promise<string> {
		const appRoot = this.environmentMainService.appRoot;
		const candidates = isWindows
			? [
				join(appRoot, 'nexus-backend-dist', 'nexus-backend-engine.exe'),
				join(appRoot, '.build', 'nexus-backend-dist', 'nexus-backend-engine.exe'),
				join(appRoot, '.build', 'nexus-venv', 'Scripts', 'python.exe'),
				join(appRoot, 'nexus-backend', '.venv', 'Scripts', 'python.exe')
			]
			: [
				join(appRoot, 'nexus-backend-dist', 'bin', 'nexus-backend-engine'),
				join(appRoot, '.build', 'nexus-backend-dist', 'bin', 'nexus-backend-engine'),
				join(appRoot, '.build', 'nexus-venv', 'bin', 'python'),
				join(appRoot, 'nexus-backend', '.venv', 'bin', 'python')
			];

		for (const candidate of candidates) {
			try {
				await fs.promises.access(candidate);
				return candidate;
			} catch {
				// Try next candidate
			}
		}
		return isWindows ? 'python' : 'python3';
	}

	private async spawnBackend(): Promise<void> {
		const pythonExe = await this.resolvePythonExecutable();
		const appRoot = this.environmentMainService.appRoot;
		const backendDir = join(appRoot, 'nexus-backend');
		const backendSrc = join(backendDir, 'src');
		const nexusDataDir = join(this.environmentMainService.userDataPath, 'nexus');
		await fs.promises.mkdir(nexusDataDir, { recursive: true });
		const dbPath = join(nexusDataDir, 'nexus.sqlite3');

		const isStandaloneBundle = pythonExe.includes('nexus-backend-dist');
		let hasDevBackendDir = false;
		try {
			await fs.promises.access(backendDir);
			hasDevBackendDir = true;
		} catch {
			hasDevBackendDir = false;
		}

		const authToken = crypto.randomBytes(32).toString('hex');
		const childEnv: NodeJS.ProcessEnv = {
			...process.env,
			PYTHONUNBUFFERED: '1',
			PYTHONUTF8: '1'
		};
		if (!isStandaloneBundle && hasDevBackendDir) {
			childEnv.PYTHONPATH = backendSrc;
		} else {
			delete childEnv.PYTHONPATH;
			delete childEnv.PYTHONHOME;
		}
		delete childEnv.ELECTRON_RUN_AS_NODE;

		const spawnCwd = hasDevBackendDir ? backendDir : nexusDataDir;
		this.logService.info(`[nexus] Spawning supervised FastAPI backend using ${pythonExe} (standalone=${isStandaloneBundle})`);

		const child = spawn(pythonExe, ['-m', 'nexus_backend.main', '--port', '0', '--db-path', dbPath], {
			cwd: spawnCwd,
			env: childEnv,
			stdio: ['pipe', 'pipe', 'pipe'],
			windowsHide: true
		});

		this._child = child;
		this._authToken = authToken;

		child.stderr.on('data', (chunk: Buffer) => {
			const text = redactNexusSecrets(chunk.toString('utf8'), [authToken]).trim();
			if (text) {
				this.logService.trace(`[nexus-backend] ${text}`);
			}
		});

		child.once('exit', (code, signal) => {
			this.logService.info(`[nexus] FastAPI backend exited (code=${code}, signal=${signal})`);
			if (this._child === child) {
				this._child = undefined;
				this._port = undefined;
				this._authToken = undefined;
			}
		});

		const readyPort = await new Promise<number>((resolve, reject) => {
			let stdoutBuffer = '';
			let settled = false;

			const timeoutHandle = setTimeout(() => {
				if (!settled) {
					settled = true;
					reject(new Error('Timed out waiting for NEXUS Python backend readiness banner.'));
				}
			}, 15000);

			const cleanup = (): void => {
				clearTimeout(timeoutHandle);
				child.stdout.off('data', onData);
				child.off('error', onError);
				child.off('exit', onEarlyExit);
			};

			const onError = (err: Error): void => {
				if (!settled) {
					settled = true;
					cleanup();
					reject(err);
				}
			};

			const onEarlyExit = (code: number | null): void => {
				if (!settled) {
					settled = true;
					cleanup();
					reject(new Error(`NEXUS backend exited prematurely with code ${code ?? 'null'}.`));
				}
			};

			const onData = (chunk: Buffer): void => {
				stdoutBuffer += chunk.toString('utf8');
				const lines = stdoutBuffer.split(/\r?\n/);
				stdoutBuffer = lines.pop() ?? '';
				for (const line of lines) {
					const trimmed = line.trim();
					if (!trimmed.startsWith('{')) {
						continue;
					}
					try {
						const parsed = JSON.parse(trimmed) as { ready?: boolean; port?: number };
						if (parsed.ready && typeof parsed.port === 'number' && parsed.port > 0) {
							if (!settled) {
								settled = true;
								cleanup();
								resolve(parsed.port);
							}
							return;
						}
					} catch {
						// Ignore non-JSON stdout banner lines
					}
				}
			};

			child.stdout.on('data', onData);
			child.once('error', onError);
			child.once('exit', onEarlyExit);

			child.stdin.write(`${JSON.stringify({ auth_token: authToken })}\n`);
		});

		this._port = readyPort;
		await this.waitUntilListening();
		this.logService.info(`[nexus] Supervised FastAPI backend listening on 127.0.0.1:${readyPort}`);
	}

	private async waitUntilListening(): Promise<void> {
		for (let attempt = 0; attempt < 30; attempt++) {
			try {
				await this.requestJson<IRawHealthResponse>('GET', '/v1/health');
				return;
			} catch {
				await new Promise<void>(resolve => setTimeout(resolve, 100));
			}
		}
		throw new Error('NEXUS FastAPI server did not respond on 127.0.0.1 after printing readiness banner.');
	}

	private async requestJson<T>(
		method: string,
		path: string,
		body?: unknown,
		extraSecrets: readonly string[] = []
	): Promise<T> {
		const port = this._port;
		const authToken = this._authToken;
		if (!port || !authToken) {
			throw new Error('NEXUS backend is not running.');
		}

		const serializedBody = body !== undefined ? JSON.stringify(body) : undefined;
		const secrets = [authToken, ...extraSecrets];
		const http = await import('http');

		return await new Promise<T>((resolve, reject) => {
			const req = http.request({
				hostname: '127.0.0.1',
				port,
				path,
				method,
				headers: {
					'Authorization': `Bearer ${authToken}`,
					'Content-Type': 'application/json',
					...(serializedBody ? { 'Content-Length': Buffer.byteLength(serializedBody, 'utf8') } : {})
				},
				timeout: 30000
			}, res => {
				const chunks: Buffer[] = [];
				res.on('data', (chunk: Buffer) => chunks.push(chunk));
				res.on('end', () => {
					const rawText = Buffer.concat(chunks).toString('utf8');
					const statusCode = res.statusCode ?? 500;
					if (statusCode < 200 || statusCode >= 300) {
						reject(new Error(redactNexusSecrets(`Backend HTTP ${statusCode}: ${rawText}`, secrets)));
						return;
					}
					try {
						resolve(JSON.parse(rawText) as T);
					} catch {
						reject(new Error('Invalid JSON response from NEXUS backend.'));
					}
				});
			});

			req.on('error', err => reject(new Error(redactNexusSecrets(err.message, secrets))));
			req.on('timeout', () => {
				req.destroy(new Error('Timed out calling NEXUS backend.'));
			});
			if (serializedBody) {
				req.write(serializedBody);
			}
			req.end();
		});
	}

	private async streamNdjson(
		path: string,
		body: unknown,
		onObject: (obj: unknown) => void,
		signal: AbortSignal
	): Promise<void> {
		const port = this._port;
		const authToken = this._authToken;
		if (!port || !authToken) {
			throw new Error('NEXUS backend is not running.');
		}

		const serializedBody = JSON.stringify(body);
		const http = await import('http');

		await new Promise<void>((resolve, reject) => {
			const req = http.request({
				hostname: '127.0.0.1',
				port,
				path,
				method: 'POST',
				headers: {
					'Authorization': `Bearer ${authToken}`,
					'Content-Type': 'application/json',
					'Content-Length': Buffer.byteLength(serializedBody, 'utf8')
				}
			}, res => {
				const statusCode = res.statusCode ?? 500;
				if (statusCode < 200 || statusCode >= 300) {
					const errChunks: Buffer[] = [];
					res.on('data', (chunk: Buffer) => errChunks.push(chunk));
					res.on('end', () => {
						const text = Buffer.concat(errChunks).toString('utf8');
						reject(new Error(redactNexusSecrets(`Backend stream HTTP ${statusCode}: ${text}`, [authToken])));
					});
					return;
				}

				let lineBuffer = '';
				res.on('data', (chunk: Buffer) => {
					lineBuffer += chunk.toString('utf8');
					const lines = lineBuffer.split(/\r?\n/);
					lineBuffer = lines.pop() ?? '';
					for (const line of lines) {
						const trimmed = line.trim();
						if (!trimmed) {
							continue;
						}
						try {
							onObject(JSON.parse(trimmed));
						} catch {
							// Skip malformed NDJSON fragment
						}
					}
				});

				res.on('end', () => {
					const remaining = lineBuffer.trim();
					if (remaining) {
						try {
							onObject(JSON.parse(remaining));
						} catch {
							// Ignore trailing partial line
						}
					}
					cleanupAbort();
					resolve();
				});
			});

			const onAbort = (): void => {
				req.destroy();
				cleanupAbort();
				resolve();
			};

			const cleanupAbort = (): void => {
				signal.removeEventListener('abort', onAbort);
			};

			if (signal.aborted) {
				req.destroy();
				resolve();
				return;
			}
			signal.addEventListener('abort', onAbort, { once: true });

			req.on('error', err => {
				cleanupAbort();
				if (signal.aborted) {
					resolve();
					return;
				}
				reject(new Error(redactNexusSecrets(err.message, [authToken])));
			});

			req.write(serializedBody);
			req.end();
		});
	}
}
