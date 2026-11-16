/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import assert from 'assert';
import { mainWindow } from '../../../../../base/browser/window.js';
import { toDisposable } from '../../../../../base/common/lifecycle.js';
import { ensureNoDisposablesAreLeakedInTestSuite } from '../../../../../base/test/common/utils.js';
import { NullLogService } from '../../../../../platform/log/common/log.js';
import { INexusMainBridgeService } from '../../../../../platform/nexus/common/nexusIpc.js';
import { NexusClientServiceBase } from '../../../../../platform/nexus/common/nexusService.js';
import { getNexusProviderDescriptor, INexusBackendHealth, INexusPhase1EvaluationResult, NexusProviderId } from '../../../../../platform/nexus/common/nexusTypes.js';
import { InMemoryStorageService } from '../../../../../platform/storage/common/storage.js';
import { NexusChatWidget } from '../../browser/nexusChatWidget.js';

class StubNexusBridge implements INexusMainBridgeService {

	async getBackendHealth(): Promise<INexusBackendHealth> {
		return {
			phase: 1,
			state: 'unconfigured_phase_1',
			backendSupervisorConfigured: false,
			configuredProviders: [],
			electronSecurityPreserved: true,
			message: 'Phase 1 foundation active.',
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
			message: `NEXUS cannot complete "${descriptor.label}" requests in Phase 1.`,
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

suite('NexusChatWidget', () => {
	const store = ensureNoDisposablesAreLeakedInTestSuite();

	function mountWidget(): { container: HTMLElement; service: NexusClientServiceBase; widget: NexusChatWidget } {
		const container = mainWindow.document.createElement('div');
		mainWindow.document.body.appendChild(container);
		store.add(toDisposable(() => container.remove()));

		const storageService = store.add(new InMemoryStorageService());
		const logService = store.add(new NullLogService());
		const service = store.add(new NexusClientServiceBase(new StubNexusBridge(), storageService, logService));
		const widget = store.add(new NexusChatWidget(container, service));

		return { container, service, widget };
	}

	test('renders strictly three official AI providers and empty readiness card', () => {
		const { container } = mountWidget();

		const select = container.querySelector('.nexus-provider-select') as HTMLSelectElement | null;
		assert.ok(select);
		const optionValues = Array.from(select.options).map(o => o.value);
		const optionLabels = Array.from(select.options).map(o => o.textContent);
		assert.deepStrictEqual(optionValues, ['openai', 'anthropic', 'gemini']);
		assert.deepStrictEqual(optionLabels, ['OpenAI', 'Anthropic Claude', 'Google Gemini']);

		assert.ok(container.querySelector('.nexus-empty-state'));
		assert.strictEqual((container.querySelector('.nexus-clear-button') as HTMLElement).hidden, true);
	});

	test('switching provider updates service state', () => {
		const { container, service } = mountWidget();

		const select = container.querySelector('.nexus-provider-select') as HTMLSelectElement;
		select.value = 'anthropic';
		select.dispatchEvent(new Event('change'));

		assert.strictEqual(service.getActiveProvider(), 'anthropic');
	});

	test('submits prompt, renders truthful blocked diagnostic turn, toggles execution trace, and clears session', async () => {
		const { container, service } = mountWidget();

		const select = container.querySelector('.nexus-provider-select') as HTMLSelectElement;
		select.value = 'gemini';
		select.dispatchEvent(new Event('change'));

		const input = container.querySelector('.nexus-composer-input') as HTMLTextAreaElement;
		const sendButton = container.querySelector('.nexus-send-button') as HTMLButtonElement;
		input.value = 'Analyze repository architecture';
		sendButton.click();

		// Wait for async IPC resolution
		await new Promise(resolve => setTimeout(resolve, 10));

		assert.strictEqual(service.getTurns().length, 2);
		assert.ok(container.querySelector('.nexus-turn-user'));
		const diagnosticCard = container.querySelector('.nexus-turn-diagnostic') as HTMLElement | null;
		assert.ok(diagnosticCard);
		assert.ok(diagnosticCard.textContent?.includes('Blocked — Phase 1 Desktop Foundation'));

		const traceToggle = container.querySelector('.nexus-trace-toggle') as HTMLButtonElement | null;
		const traceList = container.querySelector('.nexus-trace-list') as HTMLElement | null;
		assert.ok(traceToggle);
		assert.ok(traceList);
		assert.strictEqual(traceToggle.getAttribute('aria-expanded'), 'false');
		assert.strictEqual(traceList.hidden, true);

		traceToggle.click();
		assert.strictEqual(traceToggle.getAttribute('aria-expanded'), 'true');
		assert.strictEqual(traceList.hidden, false);
		assert.strictEqual(traceList.querySelectorAll('.nexus-trace-step').length, 4);

		const clearButton = container.querySelector('.nexus-clear-button') as HTMLButtonElement;
		assert.strictEqual(clearButton.hidden, false);
		clearButton.click();

		assert.strictEqual(service.getTurns().length, 0);
		assert.ok(container.querySelector('.nexus-empty-state'));
	});
});
