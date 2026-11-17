/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { Event } from '../../../base/common/event.js';
import { IChannel, IServerChannel } from '../../../base/parts/ipc/common/ipc.js';
import {
	INexusApprovalRequest,
	INexusBackendHealth,
	INexusConnectProviderArgs,
	INexusProviderConnectionStatus,
	INexusResolveApprovalArgs,
	INexusStartChatStreamArgs,
	INexusStreamEvent,
	isNexusProviderId,
	NexusProviderId
} from './nexusTypes.js';

export const NEXUS_IPC_CHANNEL = 'nexusBridge';

export const enum NexusBridgeCommand {
	GetBackendHealth = 'getBackendHealth',
	ConnectProvider = 'connectProvider',
	ValidateProvider = 'validateProvider',
	DisconnectProvider = 'disconnectProvider',
	StartChatStream = 'startChatStream',
	CancelChatStream = 'cancelChatStream',
	ClearBackendSession = 'clearBackendSession',
	ResolveApproval = 'resolveApproval'
}

export const enum NexusBridgeEvent {
	OnDidChangeBackendHealth = 'onDidChangeBackendHealth',
	OnDidStreamEvent = 'onDidStreamEvent'
}

export interface INexusMainBridgeService {
	readonly onDidChangeBackendHealth: Event<INexusBackendHealth>;
	readonly onDidStreamEvent: Event<INexusStreamEvent>;

	getBackendHealth(): Promise<INexusBackendHealth>;
	connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus>;
	validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus>;
	disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus>;
	startChatStream(args: INexusStartChatStreamArgs): Promise<void>;
	cancelChatStream(requestId: string): Promise<boolean>;
	clearBackendSession(sessionId: string): Promise<void>;
	resolveApproval(args: INexusResolveApprovalArgs): Promise<INexusApprovalRequest>;
}

const MAX_API_KEY_LENGTH = 512;
const MAX_ID_LENGTH = 128;

function isNonEmptyBoundedString(value: unknown, maxLen: number): value is string {
	return typeof value === 'string' && value.trim().length > 0 && value.length <= maxLen;
}

function isConnectProviderArgs(value: unknown): value is INexusConnectProviderArgs {
	if (typeof value !== 'object' || value === null) {
		return false;
	}
	const candidate = value as Partial<INexusConnectProviderArgs>;
	return isNexusProviderId(candidate.providerId)
		&& isNonEmptyBoundedString(candidate.apiKey, MAX_API_KEY_LENGTH);
}

function isStartChatStreamArgs(value: unknown): value is INexusStartChatStreamArgs {
	if (typeof value !== 'object' || value === null) {
		return false;
	}
	const candidate = value as Partial<INexusStartChatStreamArgs>;
	return isNonEmptyBoundedString(candidate.requestId, MAX_ID_LENGTH)
		&& isNonEmptyBoundedString(candidate.sessionId, MAX_ID_LENGTH)
		&& isNexusProviderId(candidate.providerId)
		&& typeof candidate.prompt === 'string'
		&& candidate.prompt.trim().length > 0
		&& Array.isArray(candidate.history);
}

function isResolveApprovalArgs(value: unknown): value is INexusResolveApprovalArgs {
	if (typeof value !== 'object' || value === null) {
		return false;
	}
	const candidate = value as Partial<INexusResolveApprovalArgs>;
	return isNonEmptyBoundedString(candidate.approvalId, MAX_ID_LENGTH)
		&& (candidate.decision === 'approve' || candidate.decision === 'reject' || candidate.decision === 'cancel');
}

export class NexusMainChannel implements IServerChannel<unknown> {

	constructor(private readonly service: INexusMainBridgeService) { }

	listen<T>(_ctx: unknown, event: string): Event<T> {
		switch (event) {
			case NexusBridgeEvent.OnDidChangeBackendHealth:
				return this.service.onDidChangeBackendHealth as Event<T>;
			case NexusBridgeEvent.OnDidStreamEvent:
				return this.service.onDidStreamEvent as Event<T>;
			default:
				throw new Error(`Event not found: ${event}`);
		}
	}

	async call<T>(_ctx: unknown, command: string, arg?: unknown): Promise<T> {
		switch (command) {
			case NexusBridgeCommand.GetBackendHealth:
				return await this.service.getBackendHealth() as T;
			case NexusBridgeCommand.ConnectProvider: {
				if (!isConnectProviderArgs(arg)) {
					throw new Error('Invalid arguments for connectProvider');
				}
				return await this.service.connectProvider(arg.providerId, arg.apiKey) as T;
			}
			case NexusBridgeCommand.ValidateProvider: {
				if (!isNexusProviderId(arg)) {
					throw new Error('Invalid providerId for validateProvider');
				}
				return await this.service.validateProvider(arg) as T;
			}
			case NexusBridgeCommand.DisconnectProvider: {
				if (!isNexusProviderId(arg)) {
					throw new Error('Invalid providerId for disconnectProvider');
				}
				return await this.service.disconnectProvider(arg) as T;
			}
			case NexusBridgeCommand.StartChatStream: {
				if (!isStartChatStreamArgs(arg)) {
					throw new Error('Invalid arguments for startChatStream');
				}
				await this.service.startChatStream(arg);
				return undefined as T;
			}
			case NexusBridgeCommand.CancelChatStream: {
				if (!isNonEmptyBoundedString(arg, MAX_ID_LENGTH)) {
					throw new Error('Invalid requestId for cancelChatStream');
				}
				return await this.service.cancelChatStream(arg) as T;
			}
			case NexusBridgeCommand.ClearBackendSession: {
				if (!isNonEmptyBoundedString(arg, MAX_ID_LENGTH)) {
					throw new Error('Invalid sessionId for clearBackendSession');
				}
				await this.service.clearBackendSession(arg);
				return undefined as T;
			}
			case NexusBridgeCommand.ResolveApproval: {
				if (!isResolveApprovalArgs(arg)) {
					throw new Error('Invalid arguments for resolveApproval');
				}
				return await this.service.resolveApproval(arg) as T;
			}
			default:
				throw new Error(`Command not found: ${command}`);
		}
	}
}

export class NexusChannelClient implements INexusMainBridgeService {

	readonly onDidChangeBackendHealth: Event<INexusBackendHealth>;
	readonly onDidStreamEvent: Event<INexusStreamEvent>;

	constructor(private readonly channel: IChannel) {
		this.onDidChangeBackendHealth = this.channel.listen<INexusBackendHealth>(NexusBridgeEvent.OnDidChangeBackendHealth);
		this.onDidStreamEvent = this.channel.listen<INexusStreamEvent>(NexusBridgeEvent.OnDidStreamEvent);
	}

	getBackendHealth(): Promise<INexusBackendHealth> {
		return this.channel.call<INexusBackendHealth>(NexusBridgeCommand.GetBackendHealth);
	}

	connectProvider(providerId: NexusProviderId, apiKey: string): Promise<INexusProviderConnectionStatus> {
		const args: INexusConnectProviderArgs = { providerId, apiKey };
		return this.channel.call<INexusProviderConnectionStatus>(NexusBridgeCommand.ConnectProvider, args);
	}

	validateProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		return this.channel.call<INexusProviderConnectionStatus>(NexusBridgeCommand.ValidateProvider, providerId);
	}

	disconnectProvider(providerId: NexusProviderId): Promise<INexusProviderConnectionStatus> {
		return this.channel.call<INexusProviderConnectionStatus>(NexusBridgeCommand.DisconnectProvider, providerId);
	}

	startChatStream(args: INexusStartChatStreamArgs): Promise<void> {
		return this.channel.call<void>(NexusBridgeCommand.StartChatStream, args);
	}

	cancelChatStream(requestId: string): Promise<boolean> {
		return this.channel.call<boolean>(NexusBridgeCommand.CancelChatStream, requestId);
	}

	clearBackendSession(sessionId: string): Promise<void> {
		return this.channel.call<void>(NexusBridgeCommand.ClearBackendSession, sessionId);
	}

	resolveApproval(args: INexusResolveApprovalArgs): Promise<INexusApprovalRequest> {
		return this.channel.call<INexusApprovalRequest>(NexusBridgeCommand.ResolveApproval, args);
	}
}
