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
import { nexusClearIcon, nexusSendIcon, nexusSettingsIcon, nexusStopIcon, nexusViewIcon } from './nexusIcons.js';
import { NexusProviderSettingsWidget } from './nexusProviderSettingsWidget.js';
import { NexusTraceWidget } from './nexusTraceWidget.js';

export class NexusChatWidget extends Disposable {

	private readonly rootElement: HTMLElement;
	private readonly statusPillEl: HTMLElement;
	private readonly settingsToggleBtn: HTMLButtonElement;
	private readonly providerSelectEl: HTMLSelectElement;
	private readonly routingNoteEl: HTMLElement;
	private readonly settingsWidget: NexusProviderSettingsWidget;
	private readonly streamElement: HTMLElement;
	private readonly composerInputEl: HTMLTextAreaElement;
	private readonly composerHintEl: HTMLElement;
	private readonly clearButtonEl: HTMLButtonElement;
	private readonly stopButtonEl: HTMLButtonElement;
	private readonly sendButtonEl: HTMLButtonElement;
	private readonly turnDisposables = this._register(new DisposableStore());
	private readonly expandedTraceTurnIds = new Set<string>();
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
		this.renderTurns(this.nexusService.getTurns());
	}

	private registerEvents(): void {
		this._register(addDisposableListener(this.settingsToggleBtn, EventType.CLICK, () => {
			this.settingsWidget.setExpanded(!this.settingsWidget.isExpanded(), this.nexusService.getActiveProvider());
		}));

		this._register(addDisposableListener(this.providerSelectEl, EventType.CHANGE, () => {
			if (isNexusProviderId(this.providerSelectEl.value)) {
				this.nexusService.setActiveProvider(this.providerSelectEl.value);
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
			if (turns.length === 0) {
				this.expandedTraceTurnIds.clear();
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

		for (const turn of turns) {
			const providerLabel = getNexusProviderDescriptor(turn.providerId).label;
			if (turn.role === 'user') {
				const userCard = append(this.streamElement, $('.nexus-turn.nexus-turn-user'));
				const meta = append(userCard, $('.nexus-turn-meta'));
				append(meta, $('span', undefined, localize('nexus.turn.userHeader', "You · {0}", providerLabel)));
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

				if (turn.status === 'running') {
					append(meta, $('span.nexus-turn-state.is-streaming', undefined, localize('nexus.turn.streamingState', "Streaming...")));
				} else if (status === 'canceled') {
					append(meta, $('span.nexus-turn-state.is-canceled', undefined, localize('nexus.turn.canceledState', "Canceled")));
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
					append(assistantCard, $('.nexus-turn-content', undefined, turn.content));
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
				append(meta, $('span', undefined, providerLabel));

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
