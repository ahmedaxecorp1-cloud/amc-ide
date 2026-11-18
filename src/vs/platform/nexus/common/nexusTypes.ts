/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { localize } from '../../../nls.js';

export type NexusProviderId = 'openai' | 'anthropic' | 'gemini';

export interface INexusProviderDescriptor {
	readonly id: NexusProviderId;
	readonly label: string;
	readonly vendor: string;
	readonly apiKeyEnvHint: string;
	readonly authMechanismLabel: string;
	readonly routingPolicySummary: string;
}

export const NEXUS_PROVIDERS: readonly INexusProviderDescriptor[] = [
	{
		id: 'openai',
		label: localize('nexus.provider.openai', "OpenAI"),
		vendor: 'OpenAI',
		apiKeyEnvHint: 'OPENAI_API_KEY',
		authMechanismLabel: localize('nexus.auth.officialApiKey', "Official API Key"),
		routingPolicySummary: localize('nexus.routing.autoGatewayOpenAI', "Gateway selects eligible OpenAI model automatically")
	},
	{
		id: 'anthropic',
		label: localize('nexus.provider.anthropic', "Anthropic Claude"),
		vendor: 'Anthropic',
		apiKeyEnvHint: 'ANTHROPIC_API_KEY',
		authMechanismLabel: localize('nexus.auth.officialApiKey', "Official API Key"),
		routingPolicySummary: localize('nexus.routing.autoGatewayAnthropic', "Gateway selects eligible Anthropic Claude model automatically")
	},
	{
		id: 'gemini',
		label: localize('nexus.provider.gemini', "Google Gemini"),
		vendor: 'Google',
		apiKeyEnvHint: 'GEMINI_API_KEY',
		authMechanismLabel: localize('nexus.auth.officialApiKey', "Official API Key"),
		routingPolicySummary: localize('nexus.routing.autoGatewayGemini', "Gateway selects eligible Google Gemini model automatically")
	}
];

export function isNexusProviderId(value: unknown): value is NexusProviderId {
	return value === 'openai' || value === 'anthropic' || value === 'gemini';
}

export function getNexusProviderDescriptor(providerId: NexusProviderId): INexusProviderDescriptor {
	const found = NEXUS_PROVIDERS.find(provider => provider.id === providerId);
	return found ?? NEXUS_PROVIDERS[0];
}

export type NexusBackendConnectionState = 'starting' | 'connected' | 'degraded' | 'error';

export type NexusExecutionStageStatus = 'completed' | 'running' | 'blocked' | 'pending' | 'failed' | 'canceled';

export interface INexusExecutionTraceStep {
	readonly id: string;
	readonly label: string;
	readonly status: NexusExecutionStageStatus;
	readonly detail: string;
}

export type NexusMetadataProvenance = 'live_api' | 'verified_overlay' | 'unknown';
export type NexusCostProvenance = 'verified_pricing' | 'unknown';

export interface INexusModelSummary {
	readonly modelId: string;
	readonly displayName: string;
	readonly contextWindow: number | null;
	readonly supportsTools: boolean | null;
	readonly supportsStructuredOutput: boolean | null;
	readonly supportsReasoning: boolean | null;
	readonly supportsVision: boolean | null;
	readonly metadataProvenance: NexusMetadataProvenance;
}

export interface INexusProviderConnectionStatus {
	readonly providerId: NexusProviderId;
	readonly connected: boolean;
	readonly validated: boolean;
	readonly maskedHint: string | null;
	readonly discoveredModelCount: number;
	readonly models: readonly INexusModelSummary[];
	readonly lastValidatedAt: number | null;
	readonly lastError: string | null;
}

export interface INexusUsageMetrics {
	readonly modelId: string;
	readonly inputTokens: number;
	readonly outputTokens: number;
	readonly cachedInputTokens: number;
	readonly reasoningTokens: number;
	readonly totalTokens: number;
	readonly estimatedCostUsd: number | null;
	readonly costProvenance: NexusCostProvenance;
	readonly latencyMs: number;
}

export interface INexusSessionUsageSummary {
	readonly totalRequests: number;
	readonly totalInputTokens: number;
	readonly totalOutputTokens: number;
	readonly totalTokens: number;
	readonly totalEstimatedCostUsd: number;
	readonly hasUnpricedCalls: boolean;
}

export interface INexusToolCallItem {
	readonly callId: string;
	readonly name: string;
	readonly argumentsJson: string;
	readonly opaqueThoughtSignature?: string | null;
}

export interface INexusTestExecutionSummary {
	readonly framework: string;
	readonly command: string;
	readonly passed: boolean;
	readonly exitCode: number;
	readonly passedCount: number;
	readonly failedCount: number;
	readonly skippedCount: number;
	readonly failedTests: readonly string[];
	readonly failureDiagnostics: string;
}

export interface INexusToolExecutionEvidence {
	readonly executionId: string;
	readonly callId: string;
	readonly taskId: string;
	readonly specialistId: string;
	readonly toolId: string;
	readonly toolVersion: string;
	readonly status: string;
	readonly riskLevel: string;
	readonly approvalRequestId?: string | null;
	readonly summary: string;
	readonly stdout?: string;
	readonly stderr?: string;
	readonly exitCode?: number | null;
	readonly diffPreview?: string;
	readonly modifiedFiles?: readonly string[];
	readonly checkpointRef?: string | null;
	readonly testSummary?: INexusTestExecutionSummary | null;
	readonly errorMessage?: string | null;
	readonly durationMs?: number;
}

export type NexusApprovalDecision = 'approve' | 'reject' | 'cancel';

export interface INexusApprovalRequest {
	readonly approvalId: string;
	readonly runId: string;
	readonly taskId: string;
	readonly sessionId: string;
	readonly specialistId: string;
	readonly specialistDisplayName: string;
	readonly toolId: string;
	readonly requestedAction: string;
	readonly targetResources: readonly string[];
	readonly exactCommandOrChange: string;
	readonly riskLevel: string;
	readonly expectedImpact: string;
	readonly status: 'pending' | 'approved' | 'rejected' | 'canceled';
	readonly decisionReason?: string | null;
}

export interface INexusResolveApprovalArgs {
	readonly approvalId: string;
	readonly decision: NexusApprovalDecision;
	readonly reason?: string;
}

export interface INexusTaskNodeSummary {
	readonly taskId: string;
	readonly title: string;
	readonly specialistRole: string;
	readonly dependencies: readonly string[];
	readonly status: string;
	readonly agentId?: string | null;
	readonly agentDisplayName?: string | null;
	readonly agentVersion?: string | null;
	readonly agentSource?: 'reused' | 'created' | null;
	readonly agentLifecycle?: string | null;
	readonly executionMode?: string | null;
	readonly worktreePath?: string | null;
	readonly checkpointRef?: string | null;
	readonly toolExecutions?: readonly INexusToolExecutionEvidence[];
	readonly selectedModelId?: string | null;
	readonly routingReason?: string | null;
	readonly requiresApproval?: boolean;
	readonly approvalReason?: string | null;
	readonly resultSummary?: string | null;
}

export interface INexusWorkspaceIndexStatus {
	readonly workspaceId: string;
	readonly workspaceRoot: string;
	readonly status: 'idle' | 'indexing' | 'completed' | 'canceled' | 'error';
	readonly totalFiles: number;
	readonly totalChunks: number;
	readonly totalSymbols: number;
	readonly lastDurationMs: number;
}

export interface INexusMemoryItem {
	readonly memoryId: string;
	readonly category: string;
	readonly title: string;
	readonly content: string;
	readonly summaryType: 'verified_fact' | 'model_summary' | 'user_preference';
	readonly verificationStatus: 'verified' | 'unverified' | 'stale' | 'invalidated';
	readonly sourceProvenance: string;
	readonly relatedFiles: readonly string[];
	readonly invalidationReason?: string | null;
	readonly updatedAt: number;
}

export interface INexusMasterPlanSummary {
	readonly runId: string;
	readonly intent: string;
	readonly complexityTier: string;
	readonly desiredOutcome: string;
	readonly acceptanceCriteria: readonly string[];
	readonly parallelLayers: readonly (readonly string[])[];
	readonly requiresApproval: boolean;
	readonly approvalReasons: readonly string[];
	readonly verificationStatus: string;
	readonly verificationSummary: string;
	readonly pendingApprovals?: readonly INexusApprovalRequest[];
	readonly retrievedMemories?: readonly INexusMemoryItem[];
	readonly staleMemories?: readonly INexusMemoryItem[];
	readonly indexStatus?: INexusWorkspaceIndexStatus;
	readonly tasks: readonly INexusTaskNodeSummary[];
}

export interface INexusChatHistoryItem {
	readonly role: 'system' | 'user' | 'assistant' | 'tool';
	readonly content: string;
	readonly toolCalls?: readonly INexusToolCallItem[];
	readonly toolCallId?: string;
	readonly toolName?: string;
	readonly opaqueState?: Readonly<Record<string, unknown>>;
}

export type NexusTurnRole = 'user' | 'assistant' | 'diagnostic';

export interface INexusSessionSummary {
	readonly sessionId: string;
	readonly title: string;
	readonly activeProvider: NexusProviderId;
	readonly turnCount: number;
	readonly createdAt: number;
	readonly updatedAt: number;
}

export interface INexusContextAttachment {
	readonly path: string;
	readonly label: string;
}

export interface INexusTurn {
	readonly id: string;
	readonly requestId?: string;
	readonly role: NexusTurnRole;
	readonly providerId: NexusProviderId;
	readonly modelId?: string;
	readonly timestamp: number;
	readonly content: string;
	readonly thinking?: string;
	readonly contextPaths?: readonly string[];
	readonly masterPlan?: INexusMasterPlanSummary;
	readonly toolCalls?: readonly INexusToolCallItem[];
	readonly structuredOutputJson?: string;
	readonly usage?: INexusUsageMetrics;
	readonly opaqueState?: Readonly<Record<string, unknown>>;
	readonly status?: NexusExecutionStageStatus;
	readonly summary?: string;
	readonly errorCode?: string;
	readonly retryable?: boolean;
	readonly trace?: readonly INexusExecutionTraceStep[];
}

export interface INexusBackendHealth {
	readonly phase: 2 | 3 | 4 | 5 | 6 | 7 | 8;
	readonly state: NexusBackendConnectionState;
	readonly backendSupervisorConfigured: boolean;
	readonly configuredProviders: readonly NexusProviderId[];
	readonly providers: readonly INexusProviderConnectionStatus[];
	readonly sessionUsage: INexusSessionUsageSummary;
	readonly electronSecurityPreserved: boolean;
	readonly message: string;
	readonly checkedAt: number;
}

export type NexusStreamEventType =
	| 'routing'
	| 'master_plan'
	| 'task_update'
	| 'trace_step'
	| 'thinking_delta'
	| 'text_delta'
	| 'tool_call'
	| 'structured_output'
	| 'usage'
	| 'done'
	| 'canceled'
	| 'error';

export interface INexusStreamEvent {
	readonly type: NexusStreamEventType;
	readonly requestId: string;
	readonly sessionId: string;
	readonly providerId: NexusProviderId;
	readonly modelId?: string;
	readonly delta?: string;
	readonly stepId?: string;
	readonly stepLabel?: string;
	readonly stepStatus?: NexusExecutionStageStatus;
	readonly stepDetail?: string;
	readonly masterPlan?: INexusMasterPlanSummary;
	readonly toolCall?: INexusToolCallItem;
	readonly structuredOutputJson?: string;
	readonly usage?: INexusUsageMetrics;
	readonly errorCode?: string;
	readonly errorMessage?: string;
	readonly retryable?: boolean;
	readonly opaqueState?: Readonly<Record<string, unknown>>;
}

export interface INexusConnectProviderArgs {
	readonly providerId: NexusProviderId;
	readonly apiKey: string;
}

export interface INexusStartChatStreamArgs {
	readonly requestId: string;
	readonly sessionId: string;
	readonly providerId: NexusProviderId;
	readonly prompt: string;
	readonly history: readonly INexusChatHistoryItem[];
	readonly contextPaths?: readonly string[];
}

export function createEmptySessionUsage(): INexusSessionUsageSummary {
	return {
		totalRequests: 0,
		totalInputTokens: 0,
		totalOutputTokens: 0,
		totalTokens: 0,
		totalEstimatedCostUsd: 0,
		hasUnpricedCalls: false
	};
}

export function createDisconnectedProviderStatuses(): readonly INexusProviderConnectionStatus[] {
	return NEXUS_PROVIDERS.map(provider => ({
		providerId: provider.id,
		connected: false,
		validated: false,
		maskedHint: null,
		discoveredModelCount: 0,
		models: [],
		lastValidatedAt: null,
		lastError: null
	}));
}
