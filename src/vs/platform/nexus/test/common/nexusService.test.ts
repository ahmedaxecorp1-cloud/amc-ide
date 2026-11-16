/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import assert from 'assert';
import { Event } from '../../../../base/common/event.js';
import { IChannel } from '../../../../base/parts/ipc/common/ipc.js';
import { ensureNoDisposablesAreLeakedInTestSuite } from '../../../../base/test/common/utils.js';
import { NullLogService } from '../../../log/common/log.js';
import { InMemoryStorageService } from '../../../storage/common/storage.js';
import { INexusMainBridgeService, NexusChannelClient, NexusMainChannel } from '../../common/nexusIpc.js';
import { NexusClientServiceBase } from '../../common/nexusService.js';
import {
	getNexusProviderDescriptor,
	INexusBackendHealth,
	INexusPhase1EvaluationResult,
	NEXUS_PROVIDERS,
	NexusProviderId
} from '../../common/nexusTypes.js';

class TestBridgeImplementation implements INexusMainBridgeService {

	async getBackendHealth(): Promise<INexusBackendHealth> {
		return {
			phase: 1,
			state: 'unconfigured_phase_1',
			backendSupervisorConfigured: false,
			configuredProviders: [],
			electronSecurityPreserved: true,
			message: 'Phase 1 foundation verified.',
			checkedAt: 1000
		};
	}

	async evaluatePhase1Request(providerId: NexusProviderId, promptLength: number): Promise<INexusPhase1EvaluationResult> {
		const descriptor = getNexusProviderDescriptor(providerId);
		const health = await this.getBackendHealth();
		return {
			providerId,
			blocked: true,
			summary: 'Blocked — Phase 1 Desktop Foundation',
			message: `Live gateway not connected for ${descriptor.label} (Phase 1).`,
			trace: [
				{ id: 'ipc-bridge', label: 'Validated Electron IPC Bridge', status: 'completed', detail: `Delivered ${promptLength} chars.` },
				{ id: 'provider-context', label: 'Selected Provider Context', status: 'completed', detail: descriptor.label },
				{ id: 'backend-gateway', label: 'Python/FastAPI Backend & Model Gateway', status: 'blocked', detail: 'Scheduled for Phase 2.' },
				{ id: 'master-routing', label: 'Master Agent Automatic Model Routing', status: 'pending', detail: 'Scheduled for Phase 2/3.' }
			],
			health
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

	function createService(): NexusClientServiceBase {
		const serverChannel = new NexusMainChannel(new TestBridgeImplementation());
		const client = new NexusChannelClient(new InMemoryServerChannelClient(serverChannel));
		const storageService = store.add(new InMemoryStorageService());
		const logService = store.add(new NullLogService());
		return store.add(new NexusClientServiceBase(client, storageService, logService));
	}

	test('exposes strictly three official AI providers defaulting to OpenAI', () => {
		const service = createService();
		const providers = service.getProviders();
		assert.strictEqual(providers.length, 3);
		assert.deepStrictEqual(providers.map(p => p.id), ['openai', 'anthropic', 'gemini']);
		assert.deepStrictEqual(NEXUS_PROVIDERS.map(p => p.label), ['OpenAI', 'Anthropic Claude', 'Google Gemini']);
		assert.strictEqual(service.getActiveProvider(), 'openai');
	});

	test('switches provider, persists selection, and emits change event', () => {
		const service = createService();
		const observed: NexusProviderId[] = [];
		store.add(service.onDidChangeActiveProvider(provider => observed.push(provider)));

		service.setActiveProvider('anthropic');
		assert.strictEqual(service.getActiveProvider(), 'anthropic');
		assert.deepStrictEqual(observed, ['anthropic']);

		service.setActiveProvider('gemini');
		assert.strictEqual(service.getActiveProvider(), 'gemini');
		assert.deepStrictEqual(observed, ['anthropic', 'gemini']);

		// Re-selecting active provider is a no-op
		service.setActiveProvider('gemini');
		assert.deepStrictEqual(observed, ['anthropic', 'gemini']);
	});

	test('validates IPC arguments on NexusMainChannel', async () => {
		const serverChannel = new NexusMainChannel(new TestBridgeImplementation());
		await assert.rejects(
			() => serverChannel.call(undefined, 'evaluatePhase1Request', { providerId: 'copilot', promptLength: 10 }),
			/Invalid arguments/
		);
		await assert.rejects(
			() => serverChannel.call(undefined, 'unknownCommand'),
			/Command not found/
		);
	});

	test('submits prompt over IPC channel and records truthful blocked diagnostic trace', async () => {
		const service = createService();
		service.setActiveProvider('anthropic');

		// Empty/whitespace requests are ignored cleanly
		await service.submitRequest('   ');
		assert.strictEqual(service.getTurns().length, 0);

		await service.submitRequest('Inspect workspace architecture');
		const turns = service.getTurns();
		assert.strictEqual(turns.length, 2);

		const userTurn = turns[0];
		assert.strictEqual(userTurn.role, 'user');
		assert.strictEqual(userTurn.providerId, 'anthropic');
		assert.strictEqual(userTurn.content, 'Inspect workspace architecture');

		const diagnosticTurn = turns[1];
		assert.strictEqual(diagnosticTurn.role, 'diagnostic');
		assert.strictEqual(diagnosticTurn.status, 'blocked');
		assert.strictEqual(diagnosticTurn.trace?.length, 4);
		assert.strictEqual(diagnosticTurn.trace?.[2].status, 'blocked');
		assert.strictEqual(service.getBackendHealth().state, 'unconfigured_phase_1');

		service.clearSession();
		assert.strictEqual(service.getTurns().length, 0);
	});
});
