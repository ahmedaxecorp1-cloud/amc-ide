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
		routingPolicySummary: localize('nexus.routing.autoPhase23', "Master Agent selects model automatically (Phase 2/3)")
	},
	{
		id: 'anthropic',
		label: localize('nexus.provider.anthropic', "Anthropic Claude"),
		vendor: 'Anthropic',
		apiKeyEnvHint: 'ANTHROPIC_API_KEY',
		authMechanismLabel: localize('nexus.auth.officialApiKey', "Official API Key"),
		routingPolicySummary: localize('nexus.routing.autoPhase23', "Master Agent selects model automatically (Phase 2/3)")
	},
	{
		id: 'gemini',
		label: localize('nexus.provider.gemini', "Google Gemini"),
		vendor: 'Google',
		apiKeyEnvHint: 'GEMINI_API_KEY',
		authMechanismLabel: localize('nexus.auth.officialApiKey', "Official API Key"),
		routingPolicySummary: localize('nexus.routing.autoPhase23', "Master Agent selects model automatically (Phase 2/3)")
	}
];

export function isNexusProviderId(value: unknown): value is NexusProviderId {
	return value === 'openai' || value === 'anthropic' || value === 'gemini';
}

export function getNexusProviderDescriptor(providerId: NexusProviderId): INexusProviderDescriptor {
	const found = NEXUS_PROVIDERS.find(provider => provider.id === providerId);
	return found ?? NEXUS_PROVIDERS[0];
}

export type NexusBackendConnectionState = 'unconfigured_phase_1' | 'starting' | 'connected' | 'degraded' | 'error';

export type NexusExecutionStageStatus = 'completed' | 'blocked' | 'pending' | 'failed';

export interface INexusExecutionTraceStep {
	readonly id: string;
	readonly label: string;
	readonly status: NexusExecutionStageStatus;
	readonly detail: string;
}

export type NexusTurnRole = 'user' | 'diagnostic';

export interface INexusTurn {
	readonly id: string;
	readonly role: NexusTurnRole;
	readonly providerId: NexusProviderId;
	readonly timestamp: number;
	readonly content: string;
	readonly status?: NexusExecutionStageStatus;
	readonly summary?: string;
	readonly trace?: readonly INexusExecutionTraceStep[];
}

export interface INexusBackendHealth {
	readonly phase: 1;
	readonly state: NexusBackendConnectionState;
	readonly backendSupervisorConfigured: boolean;
	readonly configuredProviders: readonly NexusProviderId[];
	readonly electronSecurityPreserved: boolean;
	readonly message: string;
	readonly checkedAt: number;
}

export interface INexusEvaluatePhase1RequestArgs {
	readonly providerId: NexusProviderId;
	readonly promptLength: number;
}

export interface INexusPhase1EvaluationResult {
	readonly providerId: NexusProviderId;
	readonly blocked: true;
	readonly summary: string;
	readonly message: string;
	readonly trace: readonly INexusExecutionTraceStep[];
	readonly health: INexusBackendHealth;
}
