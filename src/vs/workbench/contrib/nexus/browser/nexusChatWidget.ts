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
import { getNexusProviderDescriptor, INexusBackendHealth, INexusContextAttachment, INexusMemoryItem, INexusSessionSummary, INexusTurn, INexusWorkspaceIndexStatus, isNexusProviderId } from '../../../../platform/nexus/common/nexusTypes.js';
import { nexusClearIcon, nexusSendIcon, nexusSettingsIcon, nexusStopIcon, nexusViewIcon } from './nexusIcons.js';
import { NexusProviderSettingsWidget } from './nexusProviderSettingsWidget.js';
import { NexusTraceWidget } from './nexusTraceWidget.js';

const MAX_WINDOWED_TURNS = 20;

export class NexusChatWidget extends Disposable {

	private readonly rootElement: HTMLElement;
	private readonly statusPillEl: HTMLElement;
	private readonly settingsToggleBtn: HTMLButtonElement;
	private readonly providerSelectEl: HTMLSelectElement;
	private readonly routingNoteEl: HTMLElement;
	private readonly sessionSwitcherEl: HTMLElement;
	private readonly newSessionBtnEl: HTMLButtonElement;
	private readonly searchInputEl: HTMLInputElement;
	private readonly indexStatusBadgeEl: HTMLElement;
	private readonly reindexBtnEl: HTMLButtonElement;
	private readonly memoryToggleBtnEl: HTMLButtonElement;
	private readonly memoryPanelEl: HTMLElement;
	private readonly settingsWidget: NexusProviderSettingsWidget;
	private readonly streamElement: HTMLElement;
	private readonly contextInputEl: HTMLInputElement;
	private readonly attachBtnEl: HTMLButtonElement;
	private readonly contextChipsEl: HTMLElement;
	private readonly composerInputEl: HTMLTextAreaElement;
	private readonly composerHintEl: HTMLElement;
	private readonly clearButtonEl: HTMLButtonElement;
	private readonly stopButtonEl: HTMLButtonElement;
	private readonly sendButtonEl: HTMLButtonElement;
	private readonly turnDisposables = this._register(new DisposableStore());
	private readonly sessionDisposables = this._register(new DisposableStore());
	private readonly contextDisposables = this._register(new DisposableStore());
	private readonly memoryDisposables = this._register(new DisposableStore());
	private readonly expandedTraceTurnIds = new Set<string>();
	private memoryExpanded = false;
	private showAllHistory = false;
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

		const headerControls = append(headerTop, $('.nexus-header-controls'));
		this.statusPillEl = append(headerControls, $('span.nexus-status-pill'));
		this.settingsToggleBtn = append(headerControls, $('button.nexus-settings-toggle', {
			type: 'button',
			'aria-expanded': 'false',
			title: localize('nexus.chat.apiKeysTitle', "Configure Official AI Provider API Keys")
		})) as HTMLButtonElement;
		const keyIconEl = append(this.settingsToggleBtn, $('span'));
		keyIconEl.className = ThemeIcon.asClassName(nexusSettingsIcon);
		append(this.settingsToggleBtn, $('span', undefined, localize('nexus.chat.apiKeysButton', "API Keys")));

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

		const sessionBar = append(header, $('.nexus-session-bar'));
		this.sessionSwitcherEl = append(sessionBar, $('.nexus-session-switcher', {
			role: 'tablist',
			'aria-label': localize('nexus.chat.sessionsAriaLabel', "Conversations")
		}));
		this.newSessionBtnEl = append(sessionBar, $('button.nexus-new-session-btn', {
			type: 'button',
			title: localize('nexus.chat.newSessionTitle', "Start New Conversation")
		}, localize('nexus.chat.newSessionBtn', "+ New"))) as HTMLButtonElement;

		this.searchInputEl = append(sessionBar, $('input.nexus-search-input', {
			type: 'search',
			placeholder: localize('nexus.chat.searchPlaceholder', "Search turns..."),
			'aria-label': localize('nexus.chat.searchAriaLabel', "Search conversation")
		})) as HTMLInputElement;

		const intelBar = append(header, $('.nexus-intel-bar'));
		this.indexStatusBadgeEl = append(intelBar, $('span.nexus-index-status-badge'));
		const intelActions = append(intelBar, $('.nexus-intel-actions'));
		this.reindexBtnEl = append(intelActions, $('button.nexus-reindex-btn', {
			type: 'button',
			title: localize('nexus.intel.reindexTitle', "Incrementally reindex workspace files and symbols")
		}, localize('nexus.intel.reindexBtn', "Reindex"))) as HTMLButtonElement;
		this.memoryToggleBtnEl = append(intelActions, $('button.nexus-memory-toggle-btn', {
			type: 'button',
			'aria-expanded': 'false',
			title: localize('nexus.intel.memoryTitle', "Inspect and manage persistent project memories")
		}, localize('nexus.intel.memoryBtn', "Memory (0)"))) as HTMLButtonElement;

		this.memoryPanelEl = append(this.rootElement, $('.nexus-memory-panel'));
		this.memoryPanelEl.hidden = true;

		this.settingsWidget = this._register(new NexusProviderSettingsWidget(
			this.rootElement,
			this.nexusService,
			expanded => {
				this.settingsToggleBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
				this.settingsToggleBtn.classList.toggle('is-active', expanded);
			}
		));

		this.streamElement = append(this.rootElement, $('.nexus-chat-stream', {
			role: 'log',
			'aria-live': 'polite'
		}));

		const composer = append(this.rootElement, $('.nexus-chat-composer'));
		const contextBar = append(composer, $('.nexus-context-bar'));
		const contextControls = append(contextBar, $('.nexus-context-controls'));
		this.contextInputEl = append(contextControls, $('input.nexus-context-input', {
			type: 'text',
			placeholder: localize('nexus.chat.contextPlaceholder', "Attach workspace file (e.g. src/app.ts)..."),
			'aria-label': localize('nexus.chat.contextAriaLabel', "Workspace file path to attach")
		})) as HTMLInputElement;
		this.attachBtnEl = append(contextControls, $('button.nexus-attach-btn', {
			type: 'button',
			title: localize('nexus.chat.attachBtnTitle', "Attach Workspace File")
		}, localize('nexus.chat.attachBtn', "+ Attach File"))) as HTMLButtonElement;
		this.contextChipsEl = append(contextBar, $('.nexus-context-chips'));

		this.composerInputEl = append(composer, $('textarea.nexus-composer-input', {
			rows: '3',
			placeholder: localize('nexus.chat.inputPlaceholder', "Ask NEXUS (Gateway selects eligible model automatically)...")
		})) as HTMLTextAreaElement;

		const footer = append(composer, $('.nexus-composer-footer'));
		this.composerHintEl = append(footer, $('.nexus-composer-hint'));

		const actions = append(footer, $('.nexus-composer-actions'));
		this.clearButtonEl = append(actions, $('button.nexus-clear-button', {
			type: 'button',
			title: localize('nexus.chat.clearTitle', "Clear Session")
		})) as HTMLButtonElement;
		const clearIconEl = append(this.clearButtonEl, $('span'));
		clearIconEl.className = ThemeIcon.asClassName(nexusClearIcon);
		append(this.clearButtonEl, $('span', undefined, localize('nexus.chat.clear', "Clear")));

		this.stopButtonEl = append(actions, $('button.nexus-stop-button', {
			type: 'button',
			title: localize('nexus.chat.stopTitle', "Cancel Active Stream")
		})) as HTMLButtonElement;
		const stopIconEl = append(this.stopButtonEl, $('span'));
		stopIconEl.className = ThemeIcon.asClassName(nexusStopIcon);
		append(this.stopButtonEl, $('span', undefined, localize('nexus.chat.stop', "Stop")));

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
		this.syncStreamingControls(this.nexusService.isStreaming());
		this.renderSessionSwitcher(this.nexusService.getSessions());
		this.renderContextAttachments(this.nexusService.getContextAttachments());
		this.renderIndexStatus(this.nexusService.getIndexStatus());
		this.renderMemoryPanel(this.nexusService.getProjectMemories());
		this.renderTurns(this.nexusService.getTurns());
	}

	private registerEvents(): void {
		this._register(addDisposableListener(this.settingsToggleBtn, EventType.CLICK, () => {
			this.settingsWidget.setExpanded(!this.settingsWidget.isExpanded(), this.nexusService.getActiveProvider());
		}));

		this._register(addDisposableListener(this.reindexBtnEl, EventType.CLICK, () => {
			void this.nexusService.reindexWorkspace();
		}));

		this._register(addDisposableListener(this.memoryToggleBtnEl, EventType.CLICK, () => {
			this.memoryExpanded = !this.memoryExpanded;
			this.memoryPanelEl.hidden = !this.memoryExpanded;
			this.memoryToggleBtnEl.setAttribute('aria-expanded', this.memoryExpanded ? 'true' : 'false');
			this.memoryToggleBtnEl.classList.toggle('is-active', this.memoryExpanded);
		}));

		this._register(addDisposableListener(this.providerSelectEl, EventType.CHANGE, () => {
			if (isNexusProviderId(this.providerSelectEl.value)) {
				this.nexusService.setActiveProvider(this.providerSelectEl.value);
			}
		}));

		this._register(addDisposableListener(this.newSessionBtnEl, EventType.CLICK, () => {
			this.expandedTraceTurnIds.clear();
			this.showAllHistory = false;
			this.nexusService.createNewSession();
		}));

		this._register(addDisposableListener(this.searchInputEl, EventType.INPUT, () => {
			this.nexusService.setSearchQuery(this.searchInputEl.value);
		}));

		this._register(addDisposableListener(this.attachBtnEl, EventType.CLICK, () => {
			this.handleAttachContext();
		}));

		this._register(addDisposableListener(this.contextInputEl, EventType.KEY_DOWN, (e: KeyboardEvent) => {
			const keyEvent = new StandardKeyboardEvent(e);
			if (keyEvent.keyCode === KeyCode.Enter) {
				e.preventDefault();
				this.handleAttachContext();
			}
		}));

		this._register(addDisposableListener(this.sendButtonEl, EventType.CLICK, () => {
			void this.handleSubmit();
		}));

		this._register(addDisposableListener(this.stopButtonEl, EventType.CLICK, () => {
			void this.nexusService.cancelActiveRequest();
		}));

		this._register(addDisposableListener(this.clearButtonEl, EventType.CLICK, () => {
			this.expandedTraceTurnIds.clear();
			this.showAllHistory = false;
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

		this._register(this.nexusService.onDidChangeSessions(sessions => {
			this.renderSessionSwitcher(sessions);
		}));

		this._register(this.nexusService.onDidChangeContextAttachments(attachments => {
			this.renderContextAttachments(attachments);
		}));

		this._register(this.nexusService.onDidChangeIndexStatus(status => {
			this.renderIndexStatus(status);
		}));

		this._register(this.nexusService.onDidChangeMemories(memories => {
			this.renderMemoryPanel(memories);
		}));

		this._register(this.nexusService.onDidChangeTurns(turns => {
			if (turns.length === 0) {
				this.expandedTraceTurnIds.clear();
				this.showAllHistory = false;
			}
			this.renderTurns(turns);
		}));

		this._register(this.nexusService.onDidChangeBackendHealth(health => {
			this.syncHealthState(health);
			this.syncProviderState();
			if (this.nexusService.getTurns().length === 0) {
				this.renderTurns(this.nexusService.getTurns());
			}
		}));

		this._register(this.nexusService.onDidChangeStreamingState(streaming => {
			this.syncStreamingControls(streaming);
		}));

		this._register(this.nexusService.onDidRequestOpenSettings(providerId => {
			this.settingsWidget.setExpanded(true, providerId ?? this.nexusService.getActiveProvider());
		}));
	}

	private handleAttachContext(): void {
		const rawPath = this.contextInputEl.value.trim();
		if (!rawPath) {
			return;
		}
		if (this.nexusService.attachContext(rawPath)) {
			this.contextInputEl.value = '';
		}
	}

	private renderSessionSwitcher(sessions: readonly INexusSessionSummary[]): void {
		this.sessionDisposables.clear();
		clearNode(this.sessionSwitcherEl);
		const activeSessionId = this.nexusService.getActiveSessionId();

		for (const sess of sessions.slice(0, 6)) {
			const isActive = sess.sessionId === activeSessionId;
			const pill = append(this.sessionSwitcherEl, $('button.nexus-session-pill', {
				type: 'button',
				role: 'tab',
				'aria-selected': isActive ? 'true' : 'false',
				title: `${sess.title} (${sess.turnCount} turns)`
			}, sess.title)) as HTMLButtonElement;
			pill.dataset.sessionId = sess.sessionId;
			if (isActive) {
				pill.classList.add('is-active');
			}
			this.sessionDisposables.add(addDisposableListener(pill, EventType.CLICK, () => {
				this.showAllHistory = false;
				this.nexusService.switchSession(sess.sessionId);
			}));
		}
	}

	private renderContextAttachments(attachments: readonly INexusContextAttachment[]): void {
		this.contextDisposables.clear();
		clearNode(this.contextChipsEl);
		this.contextChipsEl.hidden = attachments.length === 0;

		for (const att of attachments) {
			const chip = append(this.contextChipsEl, $('.nexus-context-chip'));
			const openBtn = append(chip, $('button.nexus-context-chip-label', {
				type: 'button',
				title: localize('nexus.chat.openAttachedFile', "Open {0}", att.path)
			}, att.path)) as HTMLButtonElement;
			const removeBtn = append(chip, $('button.nexus-context-chip-remove', {
				type: 'button',
				'aria-label': localize('nexus.chat.removeAttachment', "Remove {0}", att.path),
				title: localize('nexus.chat.removeAttachment', "Remove {0}", att.path)
			}, '×')) as HTMLButtonElement;

			this.contextDisposables.add(addDisposableListener(openBtn, EventType.CLICK, () => {
				this.nexusService.openWorkspaceFile(att.path);
			}));
			this.contextDisposables.add(addDisposableListener(removeBtn, EventType.CLICK, () => {
				this.nexusService.removeContextAttachment(att.path);
			}));
		}
	}

	private renderIndexStatus(status: INexusWorkspaceIndexStatus): void {
		this.indexStatusBadgeEl.dataset.status = status.status;
		if (status.status === 'indexing') {
			this.indexStatusBadgeEl.textContent = localize('nexus.intel.indexing', "Indexing workspace...");
		} else {
			this.indexStatusBadgeEl.textContent = localize(
				'nexus.intel.indexReady',
				"Index Ready · {0} files · {1} symbols",
				status.totalFiles,
				status.totalSymbols
			);
		}
	}

	private renderMemoryPanel(memories: readonly INexusMemoryItem[]): void {
		this.memoryDisposables.clear();
		clearNode(this.memoryPanelEl);
		const staleCount = memories.filter(m => m.verificationStatus === 'stale').length;
		this.memoryToggleBtnEl.textContent = staleCount > 0
			? localize('nexus.intel.memoryBtnStale', "Memory ({0} · {1} stale)", memories.length, staleCount)
			: localize('nexus.intel.memoryBtnCount', "Memory ({0})", memories.length);

		const header = append(this.memoryPanelEl, $('.nexus-memory-panel-header'));
		append(header, $('span.nexus-memory-panel-title', undefined, localize('nexus.intel.memoryPanelTitle', "Project Memory (Workspace-Scoped)")));

		if (memories.length === 0) {
			append(this.memoryPanelEl, $('p.nexus-memory-empty', undefined, localize('nexus.intel.memoryEmpty', "No project memories recorded yet. Verified task outcomes are persisted automatically.")));
			return;
		}

		const list = append(this.memoryPanelEl, $('.nexus-memory-list'));
		for (const mem of memories) {
			const card = append(list, $('.nexus-memory-card'));
			card.dataset.status = mem.verificationStatus;

			const top = append(card, $('.nexus-memory-card-top'));
			const badges = append(top, $('.nexus-memory-badges'));
			append(badges, $('span.nexus-memory-category', undefined, mem.category));
			append(badges, $('span.nexus-memory-status', undefined, mem.verificationStatus));

			const deleteBtn = append(top, $('button.nexus-memory-delete-btn', {
				type: 'button',
				title: localize('nexus.intel.deleteMemoryTitle', "Delete memory record")
			}, localize('nexus.intel.deleteMemoryBtn', "Delete"))) as HTMLButtonElement;
			this.memoryDisposables.add(addDisposableListener(deleteBtn, EventType.CLICK, () => {
				this.nexusService.deleteProjectMemory(mem.memoryId);
			}));

			append(card, $('.nexus-memory-title', undefined, mem.title));
			append(card, $('.nexus-memory-content', undefined, mem.content));

			if (mem.verificationStatus === 'stale' && mem.invalidationReason) {
				append(card, $('.nexus-stale-memory-warning', undefined, localize('nexus.intel.staleWarning', "Stale Memory Warning: {0}", mem.invalidationReason)));
			}

			if (mem.relatedFiles.length > 0) {
				const filesRow = append(card, $('.nexus-memory-files'));
				for (const rf of mem.relatedFiles) {
					const pill = append(filesRow, $('button.nexus-file-ref-pill', {
						type: 'button',
						title: localize('nexus.intel.openMemoryFile', "Open {0}", rf)
					}, rf)) as HTMLButtonElement;
					this.memoryDisposables.add(addDisposableListener(pill, EventType.CLICK, () => {
						this.nexusService.openWorkspaceFile(rf);
					}));
				}
			}
		}
	}

	private async handleSubmit(): Promise<void> {
		if (this.submitting || this.nexusService.isStreaming()) {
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
			this.syncStreamingControls(this.nexusService.isStreaming());
		}
	}

	private syncStreamingControls(streaming: boolean): void {
		this.stopButtonEl.hidden = !streaming;
		this.sendButtonEl.disabled = streaming || this.submitting;
	}

	private syncProviderState(): void {
		const activeId = this.nexusService.getActiveProvider();
		const descriptor = getNexusProviderDescriptor(activeId);
		const status = this.nexusService.getProviderStatus(activeId);
		this.providerSelectEl.value = activeId;

		if (status.connected && status.validated) {
			this.routingNoteEl.textContent = localize(
				'nexus.routing.connectedSummary',
				"Connected ({0}) · {1} models discovered · Auto model routing",
				status.maskedHint ?? descriptor.authMechanismLabel,
				status.discoveredModelCount
			);
		} else {
			this.routingNoteEl.textContent = localize(
				'nexus.routing.unconfiguredSummary',
				"{0} ({1}) · Key not connected · {2}",
				descriptor.authMechanismLabel,
				descriptor.apiKeyEnvHint,
				descriptor.routingPolicySummary
			);
		}
	}

	private syncHealthState(health: INexusBackendHealth): void {
		this.statusPillEl.dataset.state = health.state;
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
			default:
				this.statusPillEl.textContent = localize('nexus.status.error', "Backend Error");
				break;
		}

		const usage = health.sessionUsage;
		if (usage.totalRequests > 0) {
			const costText = usage.hasUnpricedCalls
				? localize('nexus.usage.costMixed', "~${0} (+unpriced)", usage.totalEstimatedCostUsd.toFixed(4))
				: `~$${usage.totalEstimatedCostUsd.toFixed(4)}`;
			this.composerHintEl.textContent = localize(
				'nexus.chat.sessionUsageHint',
				"Session: {0} tok · {1} ({2} reqs)",
				usage.totalTokens,
				costText,
				usage.totalRequests
			);
		} else {
			this.composerHintEl.textContent = localize(
				'nexus.chat.hint',
				"Enter to send · Shift+Enter newline · Official API Keys via safeStorage"
			);
		}
	}

	private renderTurns(turns: readonly INexusTurn[]): void {
		const wasNearBottom = (this.streamElement.scrollHeight - this.streamElement.scrollTop - this.streamElement.clientHeight) <= 80;
		this.turnDisposables.clear();
		clearNode(this.streamElement);

		this.clearButtonEl.hidden = turns.length === 0;

		if (turns.length === 0) {
			const activeId = this.nexusService.getActiveProvider();
			const activeDescriptor = getNexusProviderDescriptor(activeId);
			const activeStatus = this.nexusService.getProviderStatus(activeId);
			const emptyCard = append(this.streamElement, $('.nexus-empty-state'));

			append(emptyCard, $('h3.nexus-empty-title', undefined, localize('nexus.empty.title', "NEXUS Model Gateway Ready")));
			append(emptyCard, $('p.nexus-empty-description', undefined, activeStatus.connected
				? localize(
					'nexus.empty.descConnected',
					"Active Provider: {0} ({1} models discovered). Send a prompt and NEXUS selects the eligible model automatically.",
					activeDescriptor.label,
					activeStatus.discoveredModelCount
				)
				: localize(
					'nexus.empty.descDisconnected',
					"Active Provider: {0}. Connect an official API key in Provider Settings to stream live responses.",
					activeDescriptor.label
				)));

			if (!activeStatus.connected) {
				const ctaBtn = append(emptyCard, $('button.nexus-configure-cta', {
					type: 'button'
				}, localize('nexus.empty.configureCta', "Configure {0} API Key", activeDescriptor.label))) as HTMLButtonElement;
				this.turnDisposables.add(addDisposableListener(ctaBtn, EventType.CLICK, () => {
					this.settingsWidget.setExpanded(true, activeId);
				}));
			}

			const facts = append(emptyCard, $('.nexus-empty-facts'));
			this.appendFact(facts, Codicon.shield, localize('nexus.empty.factSecurity', "Keys encrypted with OS safeStorage (DPAPI); zero secrets in renderer or SQLite"));
			this.appendFact(facts, Codicon.key, localize('nexus.empty.factProviders', "Official API keys only: OpenAI, Anthropic Claude, Google Gemini"));
			this.appendFact(facts, Codicon.pulse, localize('nexus.empty.factRouting', "Capability-aware automatic model routing with live streaming & cancellation"));
			return;
		}

		const query = this.nexusService.getSearchQuery().toLowerCase();
		const filteredTurns = query
			? turns.filter(t =>
				t.content.toLowerCase().includes(query) ||
				(t.modelId && t.modelId.toLowerCase().includes(query)) ||
				(t.summary && t.summary.toLowerCase().includes(query)) ||
				(t.masterPlan && t.masterPlan.desiredOutcome.toLowerCase().includes(query))
			)
			: turns;

		if (filteredTurns.length === 0) {
			const noMatch = append(this.streamElement, $('.nexus-search-empty'));
			append(noMatch, $('p', undefined, localize('nexus.search.noMatches', "No conversation turns match \"{0}\".", this.nexusService.getSearchQuery())));
			return;
		}

		const visibleTurns = (!this.showAllHistory && filteredTurns.length > MAX_WINDOWED_TURNS)
			? filteredTurns.slice(filteredTurns.length - MAX_WINDOWED_TURNS)
			: filteredTurns;

		if (!this.showAllHistory && filteredTurns.length > MAX_WINDOWED_TURNS) {
			const hiddenCount = filteredTurns.length - visibleTurns.length;
			const windowBtn = append(this.streamElement, $('button.nexus-history-window-btn', {
				type: 'button'
			}, localize('nexus.history.loadOlder', "Showing recent {0} of {1} turns — Load {2} earlier turns", visibleTurns.length, filteredTurns.length, hiddenCount))) as HTMLButtonElement;
			this.turnDisposables.add(addDisposableListener(windowBtn, EventType.CLICK, () => {
				this.showAllHistory = true;
				this.renderTurns(this.nexusService.getTurns());
			}));
		}

		for (const turn of visibleTurns) {
			const providerLabel = getNexusProviderDescriptor(turn.providerId).label;
			if (turn.role === 'user') {
				const userCard = append(this.streamElement, $('.nexus-turn.nexus-turn-user'));
				const meta = append(userCard, $('.nexus-turn-meta'));
				append(meta, $('span', undefined, localize('nexus.turn.userHeader', "You · {0}", providerLabel)));
				if (turn.contextPaths && turn.contextPaths.length > 0) {
					const ctxRow = append(userCard, $('.nexus-turn-context-chips'));
					for (const cp of turn.contextPaths) {
						const pill = append(ctxRow, $('button.nexus-file-ref-pill', {
							type: 'button',
							title: localize('nexus.turn.openContextFile', "Open {0}", cp)
						}, cp)) as HTMLButtonElement;
						this.turnDisposables.add(addDisposableListener(pill, EventType.CLICK, () => {
							this.nexusService.openWorkspaceFile(cp);
						}));
					}
				}
				append(userCard, $('p.nexus-turn-content', undefined, turn.content));
			} else if (turn.role === 'assistant') {
				const status = turn.status ?? 'completed';
				const assistantCard = append(this.streamElement, $('.nexus-turn.nexus-turn-assistant'));
				assistantCard.dataset.status = status;

				const meta = append(assistantCard, $('.nexus-turn-meta'));
				const leftMeta = append(meta, $('.nexus-turn-meta-left'));
				append(leftMeta, $('span.nexus-turn-provider-tag', undefined, providerLabel));
				if (turn.modelId) {
					append(leftMeta, $('span.nexus-model-badge', undefined, turn.modelId));
				}

				const rightMeta = append(meta, $('.nexus-turn-meta-right'));
				if (turn.status === 'running') {
					append(rightMeta, $('span.nexus-turn-state.is-streaming', undefined, localize('nexus.turn.streamingState', "Streaming...")));
				} else {
					if (status === 'canceled') {
						append(rightMeta, $('span.nexus-turn-state.is-canceled', undefined, localize('nexus.turn.canceledState', "Canceled")));
					}
					const retryBtn = append(rightMeta, $('button.nexus-retry-btn', {
						type: 'button',
						title: localize('nexus.turn.regenerateTitle', "Regenerate response")
					}, localize('nexus.turn.retryBtn', "Retry"))) as HTMLButtonElement;
					this.turnDisposables.add(addDisposableListener(retryBtn, EventType.CLICK, () => {
						void this.nexusService.retryTurn(turn.id);
					}));
				}

				if (turn.masterPlan) {
					const plan = turn.masterPlan;
					const planBox = append(assistantCard, $('.nexus-master-plan'));
					planBox.dataset.verification = plan.verificationStatus;

					const planHeader = append(planBox, $('.nexus-plan-header'));
					append(planHeader, $('span.nexus-plan-title', undefined, localize('nexus.plan.title', "Master Agent Plan")));
					const badgeRow = append(planHeader, $('.nexus-plan-badges'));
					append(badgeRow, $('span.nexus-plan-badge', undefined, plan.intent));
					append(badgeRow, $('span.nexus-plan-badge', undefined, plan.complexityTier));
					append(badgeRow, $('span.nexus-plan-status', undefined, plan.verificationStatus));

					append(planBox, $('.nexus-plan-outcome', undefined, plan.desiredOutcome));

					if (plan.retrievedMemories && plan.retrievedMemories.length > 0) {
						const memRow = append(planBox, $('.nexus-plan-memories'));
						append(memRow, $('span.nexus-plan-memories-label', undefined, localize('nexus.plan.retrievedMemories', "Verified Memory Context ({0}):", plan.retrievedMemories.length)));
						for (const rm of plan.retrievedMemories) {
							append(memRow, $('span.nexus-plan-memory-pill', undefined, `${rm.category}: ${rm.title}`));
						}
					}

					if (plan.staleMemories && plan.staleMemories.length > 0) {
						for (const sm of plan.staleMemories) {
							append(planBox, $('.nexus-stale-memory-warning', undefined, localize('nexus.plan.staleMemoryNotice', "Stale Context Invalidated ({0}): {1}", sm.title, sm.invalidationReason ?? 'underlying file modified')));
						}
					}

					if (plan.acceptanceCriteria && plan.acceptanceCriteria.length > 0) {
						const analysisDetails = append(planBox, $('details.nexus-plan-analysis-details'));
						append(analysisDetails, $('summary.nexus-plan-analysis-summary', undefined, localize('nexus.plan.analysisSummary', "Request Analysis & Acceptance Criteria ({0})", plan.acceptanceCriteria.length)));
						const critList = append(analysisDetails, $('ul.nexus-plan-criteria-list'));
						for (const crit of plan.acceptanceCriteria) {
							append(critList, $('li', undefined, crit));
						}
					}

					if (plan.tasks.length > 0) {
						const taskList = append(planBox, $('.nexus-dag-task-list'));
						for (const task of plan.tasks) {
							const taskRow = append(taskList, $('.nexus-dag-task'));
							taskRow.dataset.status = task.status;

							const taskTop = append(taskRow, $('.nexus-dag-task-top'));
							append(taskTop, $('span.nexus-dag-task-title', undefined, `${task.taskId}: ${task.title}`));
							append(taskTop, $('span.nexus-dag-task-status', undefined, task.status));

							const taskMeta = append(taskRow, $('.nexus-dag-task-meta'));
							const specLabel = task.agentDisplayName
								? `${task.agentDisplayName}${task.agentVersion ? ` v${task.agentVersion}` : ''}`
								: `${task.specialistRole}${task.agentVersion ? ` v${task.agentVersion}` : ''}`;
							append(taskMeta, $('span.nexus-dag-specialist-badge', undefined, specLabel));

							if (task.agentSource) {
								const lifecycleSuffix = task.agentLifecycle ? ` · ${task.agentLifecycle}` : '';
								const sourceLabel = task.agentSource === 'created'
									? localize('nexus.plan.agentCreated', "Created{0}", lifecycleSuffix)
									: localize('nexus.plan.agentReused', "Reused{0}", lifecycleSuffix);
								const sourceBadge = append(taskMeta, $('span.nexus-dag-source-badge', undefined, sourceLabel));
								sourceBadge.dataset.source = task.agentSource;
							}

							if (task.selectedModelId) {
								append(taskMeta, $('span.nexus-model-badge', undefined, task.selectedModelId));
							}

							if (task.executionMode) {
								append(taskMeta, $('span.nexus-dag-mode-badge', undefined, task.executionMode));
							}

							if (task.checkpointRef) {
								append(taskMeta, $('span.nexus-dag-checkpoint-badge', undefined, localize('nexus.plan.checkpointBadge', "Checkpoint: {0}", task.checkpointRef.split('/').pop() ?? task.checkpointRef)));
							}

							const depLabel = task.dependencies.length > 0
								? localize('nexus.plan.dependsOn', "depends on: {0}", task.dependencies.join(', '))
								: localize('nexus.plan.rootTask', "root task");
							append(taskMeta, $('span.nexus-dag-deps', undefined, depLabel));

							if (task.toolExecutions && task.toolExecutions.length > 0) {
								const toolExecList = append(taskRow, $('.nexus-task-tools'));
								for (const ev of task.toolExecutions) {
									const evRow = append(toolExecList, $('.nexus-tool-evidence'));
									evRow.dataset.status = ev.status;

									const evHeader = append(evRow, $('.nexus-tool-evidence-header'));
									append(evHeader, $('span.nexus-tool-evidence-id', undefined, ev.toolId));
									append(evHeader, $('span.nexus-tool-evidence-status', undefined, ev.status));
									append(evHeader, $('span.nexus-tool-evidence-summary', undefined, ev.summary));

									if (ev.modifiedFiles && ev.modifiedFiles.length > 0) {
										const modRow = append(evRow, $('.nexus-modified-files'));
										for (const mf of ev.modifiedFiles) {
											const fileBtn = append(modRow, $('button.nexus-file-ref-pill', {
												type: 'button',
												title: localize('nexus.plan.openModifiedFile', "Open {0}", mf)
											}, mf)) as HTMLButtonElement;
											this.turnDisposables.add(addDisposableListener(fileBtn, EventType.CLICK, () => {
												this.nexusService.openWorkspaceFile(mf);
											}));
										}
									}

									if (ev.testSummary) {
										const ts = ev.testSummary;
										const testBadge = append(evRow, $('.nexus-test-summary-badge'));
										testBadge.dataset.passed = ts.passed ? 'true' : 'false';
										testBadge.textContent = localize(
											'nexus.plan.testSummary',
											"Tests ({0}): {1} · {2} passed, {3} failed (exit {4})",
											ts.framework,
											ts.passed ? 'PASSED' : 'FAILED',
											ts.passedCount,
											ts.failedCount,
											ts.exitCode
										);
									}

									if (ev.diffPreview) {
										const diffDetails = append(evRow, $('details.nexus-diff-details'));
										append(diffDetails, $('summary.nexus-diff-summary', undefined, localize('nexus.plan.diffPreviewSummary', "Diff Preview ({0})", (ev.modifiedFiles ?? []).join(', ') || ev.toolId)));
										append(diffDetails, $('pre.nexus-diff-preview', undefined, ev.diffPreview));
									}

									if (ev.stdout || ev.stderr) {
										const termDetails = append(evRow, $('details.nexus-terminal-details'));
										append(termDetails, $('summary.nexus-terminal-summary', undefined, localize('nexus.plan.terminalOutputSummary', "Terminal Output (exit {0})", ev.exitCode ?? 0)));
										const combinedOut = [ev.stdout, ev.stderr].filter(Boolean).join('\n');
										append(termDetails, $('pre.nexus-terminal-output', undefined, combinedOut));
									}
								}
							}
						}
					}

					if (plan.pendingApprovals && plan.pendingApprovals.length > 0) {
						const approvalsWrap = append(planBox, $('.nexus-approvals-section'));
						for (const appr of plan.pendingApprovals) {
							const apprCard = append(approvalsWrap, $('.nexus-approval-card'));
							apprCard.dataset.status = appr.status;
							apprCard.dataset.risk = appr.riskLevel;

							const apprHeader = append(apprCard, $('.nexus-approval-header'));
							append(apprHeader, $('span.nexus-approval-title', undefined, localize('nexus.approval.title', "Human Approval Gate")));
							const apprBadges = append(apprHeader, $('.nexus-approval-badges'));
							append(apprBadges, $('span.nexus-approval-risk', undefined, appr.riskLevel.toUpperCase()));
							append(apprBadges, $('span.nexus-approval-status', undefined, appr.status));

							append(apprCard, $('.nexus-approval-row', undefined, localize('nexus.approval.action', "Action: {0}", appr.requestedAction)));
							append(apprCard, $('.nexus-approval-row', undefined, localize('nexus.approval.specialist', "Specialist: {0} · Tool: {1}", appr.specialistDisplayName, appr.toolId)));
							if (appr.targetResources.length > 0) {
								append(apprCard, $('.nexus-approval-row', undefined, localize('nexus.approval.targets', "Target Resources: {0}", appr.targetResources.join(', '))));
							}
							if (appr.expectedImpact) {
								append(apprCard, $('.nexus-approval-row', undefined, localize('nexus.approval.impact', "Expected Impact: {0}", appr.expectedImpact)));
							}
							if (appr.exactCommandOrChange) {
								append(apprCard, $('pre.nexus-approval-code', undefined, appr.exactCommandOrChange));
							}

							if (appr.status === 'pending') {
								const btnRow = append(apprCard, $('.nexus-approval-actions'));
								const approveBtn = append(btnRow, $('button.nexus-approval-btn.is-approve', {
									type: 'button'
								}, localize('nexus.approval.approveBtn', "Approve"))) as HTMLButtonElement;
								const rejectBtn = append(btnRow, $('button.nexus-approval-btn.is-reject', {
									type: 'button'
								}, localize('nexus.approval.rejectBtn', "Reject"))) as HTMLButtonElement;
								const cancelBtn = append(btnRow, $('button.nexus-approval-btn.is-cancel', {
									type: 'button'
								}, localize('nexus.approval.cancelBtn', "Cancel"))) as HTMLButtonElement;

								this.turnDisposables.add(addDisposableListener(approveBtn, EventType.CLICK, () => {
									void this.nexusService.resolveApproval(appr.approvalId, 'approve');
								}));
								this.turnDisposables.add(addDisposableListener(rejectBtn, EventType.CLICK, () => {
									void this.nexusService.resolveApproval(appr.approvalId, 'reject');
								}));
								this.turnDisposables.add(addDisposableListener(cancelBtn, EventType.CLICK, () => {
									void this.nexusService.resolveApproval(appr.approvalId, 'cancel');
								}));
							}
						}
					}

					if (plan.verificationSummary) {
						append(planBox, $('.nexus-plan-verification', undefined, plan.verificationSummary));
					}
				}

				if (turn.thinking) {
					const thinkingDetails = append(assistantCard, $('details.nexus-thinking-details'));
					append(thinkingDetails, $('summary.nexus-thinking-summary', undefined, localize('nexus.turn.thinkingSummary', "Reasoning Summary")));
					append(thinkingDetails, $('.nexus-thinking-body', undefined, turn.thinking));
				}

				if (turn.content) {
					const contentBox = append(assistantCard, $('.nexus-turn-content'));
					this.renderSafeMarkdownContent(contentBox, turn.content, turn.contextPaths?.[0]);
				} else if (status === 'running') {
					append(assistantCard, $('.nexus-turn-content.is-waiting', undefined, localize('nexus.turn.waitingOutput', "Connecting to {0}...", providerLabel)));
				}

				if (turn.toolCalls && turn.toolCalls.length > 0) {
					const toolsWrap = append(assistantCard, $('.nexus-tool-calls'));
					for (const tc of turn.toolCalls) {
						const tcRow = append(toolsWrap, $('.nexus-tool-call'));
						append(tcRow, $('.nexus-tool-call-name', undefined, localize('nexus.turn.toolCallLabel', "Tool Call: {0}", tc.name)));
						append(tcRow, $('pre.nexus-tool-call-args', undefined, tc.argumentsJson));
					}
				}

				if (turn.structuredOutputJson) {
					const structWrap = append(assistantCard, $('.nexus-structured-output'));
					append(structWrap, $('.nexus-structured-output-label', undefined, localize('nexus.turn.structuredLabel', "Structured Output (JSON)")));
					append(structWrap, $('pre.nexus-structured-output-json', undefined, turn.structuredOutputJson));
				}

				if (turn.usage) {
					const costLabel = turn.usage.costProvenance === 'verified_pricing' && turn.usage.estimatedCostUsd !== null
						? `~$${turn.usage.estimatedCostUsd.toFixed(6)}`
						: localize('nexus.turn.pricingUnknown', "pricing unknown");
					append(assistantCard, $('.nexus-usage-footer', undefined, localize(
						'nexus.turn.usageFooter',
						"{0} in · {1} out · {2} total tok · {3}",
						turn.usage.inputTokens,
						turn.usage.outputTokens,
						turn.usage.totalTokens,
						costLabel
					)));
				}

				if (turn.trace && turn.trace.length > 0) {
					const traceWidget = new NexusTraceWidget(
						assistantCard,
						turn.trace,
						this.expandedTraceTurnIds.has(turn.id),
						expanded => {
							if (expanded) {
								this.expandedTraceTurnIds.add(turn.id);
							} else {
								this.expandedTraceTurnIds.delete(turn.id);
							}
						}
					);
					this.turnDisposables.add(traceWidget);
				}
			} else {
				const status = turn.status ?? 'blocked';
				const diagnosticCard = append(this.streamElement, $('.nexus-turn.nexus-turn-diagnostic'));
				diagnosticCard.dataset.status = status;

				const meta = append(diagnosticCard, $('.nexus-turn-meta'));
				const badge = append(meta, $('.nexus-diagnostic-badge'));
				const badgeIcon = append(badge, $('span'));
				badgeIcon.className = ThemeIcon.asClassName(status === 'failed' ? Codicon.error : Codicon.shield);
				append(badge, $('span', undefined, turn.summary ?? localize('nexus.turn.defaultSummary', "Gateway Diagnostic")));
				const rightDiag = append(meta, $('.nexus-turn-meta-right'));
				append(rightDiag, $('span', undefined, providerLabel));
				const retryBtn = append(rightDiag, $('button.nexus-retry-btn', {
					type: 'button',
					title: localize('nexus.turn.retryTitle', "Retry request")
				}, localize('nexus.turn.retryBtn', "Retry"))) as HTMLButtonElement;
				this.turnDisposables.add(addDisposableListener(retryBtn, EventType.CLICK, () => {
					void this.nexusService.retryTurn(turn.id);
				}));

				append(diagnosticCard, $('p.nexus-turn-content', undefined, turn.content));

				if (turn.errorCode === 'PROVIDER_NOT_CONNECTED' || turn.errorCode === 'AUTH_INVALID') {
					const ctaBtn = append(diagnosticCard, $('button.nexus-configure-cta', {
						type: 'button'
					}, localize('nexus.turn.configureKeyCta', "Configure {0} API Key", providerLabel))) as HTMLButtonElement;
					this.turnDisposables.add(addDisposableListener(ctaBtn, EventType.CLICK, () => {
						this.settingsWidget.setExpanded(true, turn.providerId);
					}));
				}

				if (turn.trace && turn.trace.length > 0) {
					const traceWidget = new NexusTraceWidget(
						diagnosticCard,
						turn.trace,
						this.expandedTraceTurnIds.has(turn.id),
						expanded => {
							if (expanded) {
								this.expandedTraceTurnIds.add(turn.id);
							} else {
								this.expandedTraceTurnIds.delete(turn.id);
							}
						}
					);
					this.turnDisposables.add(traceWidget);
				}
			}
		}

		if (wasNearBottom) {
			this.streamElement.scrollTop = this.streamElement.scrollHeight;
		}
	}

	private renderSafeMarkdownContent(container: HTMLElement, markdown: string, defaultTargetPath?: string): void {
		const fenceRegex = /```([a-zA-Z0-9_-]*)\r?\n([\s\S]*?)```/g;
		let lastIndex = 0;
		let match: RegExpExecArray | null;

		while ((match = fenceRegex.exec(markdown)) !== null) {
			if (match.index > lastIndex) {
				this.renderMarkdownTextBlock(container, markdown.slice(lastIndex, match.index));
			}
			const lang = (match[1] || 'text').trim();
			const code = match[2].replace(/\r?\n$/, '');
			this.renderCodeBlock(container, lang, code, defaultTargetPath);
			lastIndex = fenceRegex.lastIndex;
		}

		if (lastIndex < markdown.length) {
			this.renderMarkdownTextBlock(container, markdown.slice(lastIndex));
		}
	}

	private renderMarkdownTextBlock(container: HTMLElement, text: string): void {
		const lines = text.split(/\r?\n/);
		let currentList: HTMLElement | undefined;

		for (const rawLine of lines) {
			const trimmed = rawLine.trim();
			if (!trimmed) {
				currentList = undefined;
				continue;
			}
			if (trimmed.startsWith('### ') || trimmed.startsWith('## ') || trimmed.startsWith('# ')) {
				currentList = undefined;
				const headingText = trimmed.replace(/^#{1,3}\s+/, '');
				const headingEl = append(container, $('h4.nexus-md-heading'));
				this.renderInlineSegments(headingEl, headingText);
			} else if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
				if (!currentList) {
					currentList = append(container, $('ul.nexus-md-list'));
				}
				const li = append(currentList, $('li.nexus-md-list-item'));
				this.renderInlineSegments(li, trimmed.slice(2));
			} else {
				currentList = undefined;
				const p = append(container, $('p.nexus-md-paragraph'));
				this.renderInlineSegments(p, rawLine);
			}
		}
	}

	private renderInlineSegments(parent: HTMLElement, text: string): void {
		const inlineCodeRegex = /`([^`]+)`/g;
		let lastIdx = 0;
		let match: RegExpExecArray | null;

		while ((match = inlineCodeRegex.exec(text)) !== null) {
			if (match.index > lastIdx) {
				append(parent, $('span', undefined, text.slice(lastIdx, match.index)));
			}
			const token = match[1].trim();
			const fileMatch = /^([a-zA-Z0-9_./-]+\.[a-zA-Z0-9]{1,8})(?::(\d+))?$/.exec(token);
			if (fileMatch && !token.includes('..')) {
				const filePath = fileMatch[1];
				const lineNum = fileMatch[2] ? parseInt(fileMatch[2], 10) : undefined;
				const fileBtn = append(parent, $('button.nexus-file-ref-pill', {
					type: 'button',
					title: localize('nexus.md.openFileRef', "Open {0}", token)
				}, token)) as HTMLButtonElement;
				this.turnDisposables.add(addDisposableListener(fileBtn, EventType.CLICK, () => {
					this.nexusService.openWorkspaceFile(filePath, lineNum);
				}));
			} else {
				append(parent, $('code.nexus-inline-code', undefined, token));
			}
			lastIdx = inlineCodeRegex.lastIndex;
		}

		if (lastIdx < text.length) {
			append(parent, $('span', undefined, text.slice(lastIdx)));
		}
	}

	private renderCodeBlock(container: HTMLElement, language: string, code: string, targetPath?: string): void {
		const block = append(container, $('.nexus-code-block'));
		const header = append(block, $('.nexus-code-header'));
		append(header, $('span.nexus-code-lang', undefined, language));

		const actions = append(header, $('.nexus-code-actions'));
		const copyBtn = append(actions, $('button.nexus-code-copy-btn', {
			type: 'button',
			title: localize('nexus.code.copyTitle', "Copy code block to clipboard")
		}, localize('nexus.code.copyBtn', "Copy"))) as HTMLButtonElement;
		const applyBtn = append(actions, $('button.nexus-code-apply-btn', {
			type: 'button',
			title: localize('nexus.code.applyTitle', "Apply code block to workspace file")
		}, localize('nexus.code.applyBtn', "Apply"))) as HTMLButtonElement;

		this.turnDisposables.add(addDisposableListener(copyBtn, EventType.CLICK, () => {
			void navigator.clipboard?.writeText(code).catch(() => { /* ignore clipboard errors in headless environments */ });
			copyBtn.textContent = localize('nexus.code.copiedBtn', "Copied");
		}));

		this.turnDisposables.add(addDisposableListener(applyBtn, EventType.CLICK, () => {
			this.nexusService.applyCodeBlock(code, targetPath);
			applyBtn.textContent = localize('nexus.code.appliedBtn', "Applied");
		}));

		const pre = append(block, $('pre.nexus-code-pre'));
		append(pre, $('code.nexus-code-content', undefined, code));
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
