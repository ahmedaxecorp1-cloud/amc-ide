/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import './media/nexusChat.css';
import { $, addDisposableListener, append, clearNode, EventType } from '../../../../base/browser/dom.js';
import { StandardKeyboardEvent } from '../../../../base/browser/keyboardEvent.js';
import { Codicon } from '../../../../base/common/codicons.js';
import { KeyCode } from '../../../../base/common/keyCodes.js';
import { Disposable, DisposableStore } from '../../../../base/common/lifecycle.js';
import { ThemeIcon } from '../../../../base/common/themables.js';
import { localize } from '../../../../nls.js';
import { INexusService } from '../../../../platform/nexus/common/nexusService.js';
import { getNexusProviderDescriptor, INexusBackendHealth, INexusTurn, isNexusProviderId } from '../../../../platform/nexus/common/nexusTypes.js';
import { nexusClearIcon, nexusSendIcon, nexusViewIcon } from './nexusIcons.js';
import { NexusTraceWidget } from './nexusTraceWidget.js';

export class NexusChatWidget extends Disposable {

	private readonly rootElement: HTMLElement;
	private readonly statusPillEl: HTMLElement;
	private readonly providerSelectEl: HTMLSelectElement;
	private readonly routingNoteEl: HTMLElement;
	private readonly streamElement: HTMLElement;
	private readonly composerInputEl: HTMLTextAreaElement;
	private readonly clearButtonEl: HTMLButtonElement;
	private readonly sendButtonEl: HTMLButtonElement;
	private readonly traceDisposables = this._register(new DisposableStore());
	private submitting = false;

	constructor(
		container: HTMLElement,
		@INexusService private readonly nexusService: INexusService
	) {
		super();

		this.rootElement = append(container, $('.nexus-chat-widget'));

		const header = append(this.rootElement, $('.nexus-chat-header'));
		const headerTop = append(header, $('.nexus-header-top'));
		const identity = append(headerTop, $('.nexus-header-identity'));
		const logoEl = append(identity, $('span'));
		logoEl.className = ThemeIcon.asClassName(nexusViewIcon);
		append(identity, $('h2.nexus-header-title', undefined, localize('nexus.chat.title', "NEXUS Assistant")));

		this.statusPillEl = append(headerTop, $('span.nexus-status-pill'));

		const providerRow = append(header, $('.nexus-provider-row'));
		const selectId = 'nexus-provider-select-input';
		append(providerRow, $('label.nexus-provider-label', { for: selectId }, localize('nexus.chat.providerLabel', "Provider")));
		this.providerSelectEl = append(providerRow, $('select.nexus-provider-select', {
			id: selectId,
			'aria-label': localize('nexus.chat.providerAriaLabel', "AI Provider")
		})) as HTMLSelectElement;

		for (const provider of this.nexusService.getProviders()) {
			append(this.providerSelectEl, $('option', { value: provider.id }, provider.label));
		}

		this.routingNoteEl = append(header, $('.nexus-routing-note'));

		this.streamElement = append(this.rootElement, $('.nexus-chat-stream', {
			role: 'log',
			'aria-live': 'polite'
		}));

		const composer = append(this.rootElement, $('.nexus-chat-composer'));
		this.composerInputEl = append(composer, $('textarea.nexus-composer-input', {
			rows: '3',
			placeholder: localize('nexus.chat.inputPlaceholder', "Ask NEXUS (Phase 1 runs local diagnostic verification without simulated AI output)...")
		})) as HTMLTextAreaElement;

		const footer = append(composer, $('.nexus-composer-footer'));
		append(footer, $('.nexus-composer-hint', undefined, localize('nexus.chat.hint', "Enter to verify · Shift+Enter newline · Official API Keys in Phase 2")));

		const actions = append(footer, $('.nexus-composer-actions'));
		this.clearButtonEl = append(actions, $('button.nexus-clear-button', {
			type: 'button',
			title: localize('nexus.chat.clearTitle', "Clear Session")
		})) as HTMLButtonElement;
		const clearIconEl = append(this.clearButtonEl, $('span'));
		clearIconEl.className = ThemeIcon.asClassName(nexusClearIcon);
		append(this.clearButtonEl, $('span', undefined, localize('nexus.chat.clear', "Clear")));

		this.sendButtonEl = append(actions, $('button.nexus-send-button', {
			type: 'button',
			title: localize('nexus.chat.sendTitle', "Submit Request")
		})) as HTMLButtonElement;
		const sendIconEl = append(this.sendButtonEl, $('span'));
		sendIconEl.className = ThemeIcon.asClassName(nexusSendIcon);
		append(this.sendButtonEl, $('span', undefined, localize('nexus.chat.send', "Send")));

		this.registerEvents();
		this.syncProviderState();
		this.syncHealthState(this.nexusService.getBackendHealth());
		this.renderTurns(this.nexusService.getTurns());
	}

	private registerEvents(): void {
		this._register(addDisposableListener(this.providerSelectEl, EventType.CHANGE, () => {
			if (isNexusProviderId(this.providerSelectEl.value)) {
				this.nexusService.setActiveProvider(this.providerSelectEl.value);
			}
		}));

		this._register(addDisposableListener(this.sendButtonEl, EventType.CLICK, () => {
			void this.handleSubmit();
		}));

		this._register(addDisposableListener(this.clearButtonEl, EventType.CLICK, () => {
			this.nexusService.clearSession();
		}));

		this._register(addDisposableListener(this.composerInputEl, EventType.KEY_DOWN, (e: KeyboardEvent) => {
			if (e.isComposing) {
				return;
			}
			const keyEvent = new StandardKeyboardEvent(e);
			if (keyEvent.keyCode === KeyCode.Enter && !keyEvent.shiftKey) {
				e.preventDefault();
				void this.handleSubmit();
			}
		}));

		this._register(this.nexusService.onDidChangeActiveProvider(() => {
			this.syncProviderState();
			if (this.nexusService.getTurns().length === 0) {
				this.renderTurns(this.nexusService.getTurns());
			}
		}));

		this._register(this.nexusService.onDidChangeTurns(turns => {
			this.renderTurns(turns);
		}));

		this._register(this.nexusService.onDidChangeBackendHealth(health => {
			this.syncHealthState(health);
		}));
	}

	private async handleSubmit(): Promise<void> {
		if (this.submitting) {
			return;
		}
		const text = this.composerInputEl.value;
		if (!text.trim()) {
			return;
		}

		this.submitting = true;
		this.sendButtonEl.disabled = true;
		this.composerInputEl.value = '';
		try {
			await this.nexusService.submitRequest(text);
		} finally {
			this.submitting = false;
			this.sendButtonEl.disabled = false;
		}
	}

	private syncProviderState(): void {
		const activeId = this.nexusService.getActiveProvider();
		const descriptor = getNexusProviderDescriptor(activeId);
		this.providerSelectEl.value = activeId;
		this.routingNoteEl.textContent = `${descriptor.authMechanismLabel} (${descriptor.apiKeyEnvHint}) · ${descriptor.routingPolicySummary}`;
	}

	private syncHealthState(health: INexusBackendHealth): void {
		switch (health.state) {
			case 'connected':
				this.statusPillEl.textContent = localize('nexus.status.connected', "Backend Connected");
				break;
			case 'starting':
				this.statusPillEl.textContent = localize('nexus.status.starting', "Backend Starting");
				break;
			case 'degraded':
				this.statusPillEl.textContent = localize('nexus.status.degraded', "Backend Degraded");
				break;
			case 'error':
				this.statusPillEl.textContent = localize('nexus.status.error', "Bridge Error");
				break;
			case 'unconfigured_phase_1':
			default:
				this.statusPillEl.textContent = localize('nexus.status.phase1', "Phase 1 · Standby");
				break;
		}
	}

	private renderTurns(turns: readonly INexusTurn[]): void {
		this.traceDisposables.clear();
		clearNode(this.streamElement);

		this.clearButtonEl.hidden = turns.length === 0;

		if (turns.length === 0) {
			const activeDescriptor = getNexusProviderDescriptor(this.nexusService.getActiveProvider());
			const emptyCard = append(this.streamElement, $('.nexus-empty-state'));
			append(emptyCard, $('h3.nexus-empty-title', undefined, localize('nexus.empty.title', "NEXUS Desktop Foundation Active")));
			append(emptyCard, $('p.nexus-empty-description', undefined, localize(
				'nexus.empty.desc',
				"Active Provider: {0}. Live Model Gateway authentication, automatic Master Agent model selection, and the Python/FastAPI supervisor arrive in Phase 2.",
				activeDescriptor.label
			)));

			const facts = append(emptyCard, $('.nexus-empty-facts'));
			this.appendFact(facts, Codicon.shield, localize('nexus.empty.factSecurity', "Electron sandbox, contextIsolation, and validated IPC active"));
			this.appendFact(facts, Codicon.key, localize('nexus.empty.factProviders', "Official API keys only: OpenAI, Anthropic Claude, Google Gemini"));
			this.appendFact(facts, Codicon.pulse, localize('nexus.empty.factTruthful', "Phase 1 reports honest Blocked diagnostics instead of mock replies"));
			return;
		}

		for (const turn of turns) {
			const providerLabel = getNexusProviderDescriptor(turn.providerId).label;
			if (turn.role === 'user') {
				const userCard = append(this.streamElement, $('.nexus-turn.nexus-turn-user'));
				const meta = append(userCard, $('.nexus-turn-meta'));
				append(meta, $('span', undefined, localize('nexus.turn.userHeader', "Request · {0}", providerLabel)));
				append(userCard, $('p.nexus-turn-content', undefined, turn.content));
			} else {
				const status = turn.status ?? 'blocked';
				const diagnosticCard = append(this.streamElement, $('.nexus-turn.nexus-turn-diagnostic'));
				diagnosticCard.dataset.status = status;

				const meta = append(diagnosticCard, $('.nexus-turn-meta'));
				const badge = append(meta, $('.nexus-diagnostic-badge'));
				const badgeIcon = append(badge, $('span'));
				badgeIcon.className = ThemeIcon.asClassName(status === 'failed' ? Codicon.error : Codicon.shield);
				append(badge, $('span', undefined, turn.summary ?? localize('nexus.turn.defaultSummary', "Blocked — Phase 1 Foundation")));
				append(meta, $('span', undefined, providerLabel));

				append(diagnosticCard, $('p.nexus-turn-content', undefined, turn.content));

				if (turn.trace && turn.trace.length > 0) {
					this.traceDisposables.add(new NexusTraceWidget(diagnosticCard, turn.trace));
				}
			}
		}

		this.streamElement.scrollTop = this.streamElement.scrollHeight;
	}

	private appendFact(container: HTMLElement, icon: ThemeIcon, text: string): void {
		const row = append(container, $('.nexus-empty-fact'));
		const iconEl = append(row, $('span'));
		iconEl.className = ThemeIcon.asClassName(icon);
		append(row, $('span', undefined, text));
	}

	focusInput(): void {
		this.composerInputEl.focus();
	}

	layout(_height: number, _width: number): void {
		// Responsive flex container adapts naturally to Auxiliary Bar dimensions.
	}
}
