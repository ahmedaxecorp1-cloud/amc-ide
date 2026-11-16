/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { Disposable } from '../../../base/common/lifecycle.js';
import { localize } from '../../../nls.js';
import { IEnvironmentMainService } from '../../environment/electron-main/environmentMainService.js';
import { createDecorator } from '../../instantiation/common/instantiation.js';
import { ILogService } from '../../log/common/log.js';
import { INexusMainBridgeService, NEXUS_IPC_CHANNEL } from '../common/nexusIpc.js';
import {
	getNexusProviderDescriptor,
	INexusBackendHealth,
	INexusExecutionTraceStep,
	INexusPhase1EvaluationResult,
	isNexusProviderId,
	NexusProviderId
} from '../common/nexusTypes.js';

export const INexusMainService = createDecorator<INexusMainService>('nexusMainService');

export interface INexusMainService extends INexusMainBridgeService {
	readonly _serviceBrand: undefined;
}

export class NexusMainService extends Disposable implements INexusMainService {

	declare readonly _serviceBrand: undefined;

	constructor(
		@ILogService private readonly logService: ILogService,
		@IEnvironmentMainService private readonly environmentMainService: IEnvironmentMainService
	) {
		super();
		this.logService.trace(`[nexus] Initialized NexusMainService (Phase 1, data path: ${this.environmentMainService.userDataPath})`);
	}

	async getBackendHealth(): Promise<INexusBackendHealth> {
		return {
			phase: 1,
			state: 'unconfigured_phase_1',
			backendSupervisorConfigured: false,
			configuredProviders: [],
			electronSecurityPreserved: true,
			message: localize('nexus.main.healthMessage', "Phase 1 foundation verified. Official Model Gateway and Python backend launch in Phase 2."),
			checkedAt: Date.now()
		};
	}

	async evaluatePhase1Request(providerId: NexusProviderId, promptLength: number): Promise<INexusPhase1EvaluationResult> {
		if (!isNexusProviderId(providerId)) {
			throw new Error(`Unsupported NEXUS provider: ${String(providerId)}`);
		}

		const descriptor = getNexusProviderDescriptor(providerId);
		const health = await this.getBackendHealth();

		const trace: readonly INexusExecutionTraceStep[] = [
			{
				id: 'ipc-bridge',
				label: localize('nexus.trace.ipc', "Validated Electron IPC Bridge"),
				status: 'completed',
				detail: localize('nexus.trace.ipc.detail', "Delivered {0}-character request over validated main-process channel '{1}'.", promptLength, NEXUS_IPC_CHANNEL)
			},
			{
				id: 'provider-context',
				label: localize('nexus.trace.provider', "Selected Provider Context"),
				status: 'completed',
				detail: localize('nexus.trace.provider.detail', "Scoped request to {0} (Official API Key policy via {1}).", descriptor.label, descriptor.apiKeyEnvHint)
			},
			{
				id: 'backend-gateway',
				label: localize('nexus.trace.gateway', "Python/FastAPI Backend & Model Gateway"),
				status: 'blocked',
				detail: localize('nexus.trace.gateway.detail', "No Python orchestration daemon or API key vault is active in Phase 1. Official provider gateway wiring begins in Phase 2.")
			},
			{
				id: 'master-routing',
				label: localize('nexus.trace.routing', "Master Agent Automatic Model Routing"),
				status: 'pending',
				detail: localize('nexus.trace.routing.detail', "Eligible model selection awaits Phase 2 Model Gateway and Phase 3 Master Agent activation.")
			}
		];

		this.logService.info(`[nexus] Phase 1 truthful diagnostic evaluation completed for provider=${providerId}, promptLength=${promptLength}`);

		return {
			providerId,
			blocked: true,
			summary: localize('nexus.eval.summary', "Blocked — Phase 1 Desktop Foundation"),
			message: localize(
				'nexus.eval.message',
				"NEXUS cannot complete \"{0}\" requests yet because live API-key authentication and the supervised Python/FastAPI backend are scheduled for Phase 2. Phase 1 preserves strict Electron security boundaries and does not simulate AI responses.",
				descriptor.label
			),
			trace,
			health
		};
	}
}
