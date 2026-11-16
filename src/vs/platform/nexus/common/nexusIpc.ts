/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { Event } from '../../../base/common/event.js';
import { IChannel, IServerChannel } from '../../../base/parts/ipc/common/ipc.js';
import { INexusBackendHealth, INexusEvaluatePhase1RequestArgs, INexusPhase1EvaluationResult, isNexusProviderId, NexusProviderId } from './nexusTypes.js';

export const NEXUS_IPC_CHANNEL = 'nexusBridge';

export const enum NexusBridgeCommand {
	GetBackendHealth = 'getBackendHealth',
	EvaluatePhase1Request = 'evaluatePhase1Request'
}

export interface INexusMainBridgeService {
	getBackendHealth(): Promise<INexusBackendHealth>;
	evaluatePhase1Request(providerId: NexusProviderId, promptLength: number): Promise<INexusPhase1EvaluationResult>;
}

function isNexusEvaluatePhase1RequestArgs(value: unknown): value is INexusEvaluatePhase1RequestArgs {
	if (typeof value !== 'object' || value === null) {
		return false;
	}
	const candidate = value as Partial<INexusEvaluatePhase1RequestArgs>;
	return isNexusProviderId(candidate.providerId)
		&& typeof candidate.promptLength === 'number'
		&& Number.isFinite(candidate.promptLength)
		&& candidate.promptLength >= 0;
}

export class NexusMainChannel implements IServerChannel<unknown> {

	constructor(private readonly service: INexusMainBridgeService) { }

	listen<T>(_ctx: unknown, event: string): Event<T> {
		throw new Error(`Event not found: ${event}`);
	}

	async call<T>(_ctx: unknown, command: string, arg?: unknown): Promise<T> {
		switch (command) {
			case NexusBridgeCommand.GetBackendHealth:
				return await this.service.getBackendHealth() as T;
			case NexusBridgeCommand.EvaluatePhase1Request: {
				if (!isNexusEvaluatePhase1RequestArgs(arg)) {
					throw new Error('Invalid arguments for evaluatePhase1Request');
				}
				return await this.service.evaluatePhase1Request(arg.providerId, arg.promptLength) as T;
			}
			default:
				throw new Error(`Command not found: ${command}`);
		}
	}
}

export class NexusChannelClient implements INexusMainBridgeService {

	constructor(private readonly channel: IChannel) { }

	getBackendHealth(): Promise<INexusBackendHealth> {
		return this.channel.call<INexusBackendHealth>(NexusBridgeCommand.GetBackendHealth);
	}

	evaluatePhase1Request(providerId: NexusProviderId, promptLength: number): Promise<INexusPhase1EvaluationResult> {
		const args: INexusEvaluatePhase1RequestArgs = {
			providerId,
			promptLength
		};
		return this.channel.call<INexusPhase1EvaluationResult>(NexusBridgeCommand.EvaluatePhase1Request, args);
	}
}
