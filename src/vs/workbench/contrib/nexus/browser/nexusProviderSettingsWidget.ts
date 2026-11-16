/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { $, addDisposableListener, append, EventType } from '../../../../base/browser/dom.js';
import { Disposable } from '../../../../base/common/lifecycle.js';
import { ThemeIcon } from '../../../../base/common/themables.js';
import { localize } from '../../../../nls.js';
import { INexusService } from '../../../../platform/nexus/common/nexusService.js';
import { INexusProviderConnectionStatus, NEXUS_PROVIDERS, NexusProviderId } from '../../../../platform/nexus/common/nexusTypes.js';
import { nexusConnectedIcon, nexusSettingsIcon } from './nexusIcons.js';

interface IProviderCardElements {
	readonly cardEl: HTMLElement;
	readonly badgeEl: HTMLElement;
	readonly inputEl: HTMLInputElement;
	readonly connectBtn: HTMLButtonElement;
	readonly validateBtn: HTMLButtonElement;
	readonly disconnectBtn: HTMLButtonElement;
	readonly errorEl: HTMLElement;
}

/**
 * Collapsible API-key management panel storing keys exclusively via Electron main-process
 * OS credential vault (DPAPI) and immediately wiping password input values on submit.
 */
export class NexusProviderSettingsWidget extends Disposable {

	private readonly panelEl: HTMLElement;
	private readonly cards = new Map<NexusProviderId, IProviderCardElements>();
	private expanded = false;

	constructor(
		container: HTMLElement,
		private readonly nexusService: INexusService,
		private readonly onToggleChanged?: (expanded: boolean) => void
	) {
		super();

		this.panelEl = append(container, $('.nexus-settings-panel', {
			role: 'region',
			'aria-label': localize('nexus.settings.regionLabel', "Official AI Provider API Keys")
		}));
		this.panelEl.hidden = true;

		const intro = append(this.panelEl, $('.nexus-settings-intro'));
		const iconEl = append(intro, $('span'));
		iconEl.className = ThemeIcon.asClassName(nexusSettingsIcon);
		append(intro, $('span', undefined, localize(
			'nexus.settings.securityNote',
			"Official API keys are encrypted via Electron OS safeStorage (DPAPI) and never persisted in renderer storage or SQLite."
		)));

		for (const descriptor of NEXUS_PROVIDERS) {
			const cardEl = append(this.panelEl, $('.nexus-provider-card'));
			cardEl.dataset.provider = descriptor.id;

			const cardHeader = append(cardEl, $('.nexus-provider-card-header'));
			append(cardHeader, $('span.nexus-provider-card-title', undefined, descriptor.label));
			const badgeEl = append(cardHeader, $('span.nexus-provider-card-badge'));

			if (descriptor.id === 'gemini') {
				append(cardEl, $('div.nexus-provider-privacy-note', undefined, localize(
					'nexus.settings.geminiPrivacy',
					"Note: Google AI Studio Free tier may log prompts under Google terms; Paid API billing provides zero prompt training."
				)));
			}

			const inputRow = append(cardEl, $('.nexus-provider-key-row'));
			const inputId = `nexus-api-key-${descriptor.id}`;
			const inputEl = append(inputRow, $('input.nexus-api-key-input', {
				id: inputId,
				type: 'password',
				autocomplete: 'off',
				spellcheck: 'false',
				'data-provider': descriptor.id,
				placeholder: localize('nexus.settings.keyPlaceholder', "Paste {0} ({1})", descriptor.authMechanismLabel, descriptor.apiKeyEnvHint),
				'aria-label': localize('nexus.settings.keyAria', "{0} API Key", descriptor.label)
			})) as HTMLInputElement;

			const actionsRow = append(cardEl, $('.nexus-provider-card-actions'));
			const connectBtn = append(actionsRow, $('button.nexus-key-action-primary', {
				type: 'button',
				'data-action': 'connect',
				'data-provider': descriptor.id
			}, localize('nexus.settings.connect', "Connect"))) as HTMLButtonElement;

			const validateBtn = append(actionsRow, $('button.nexus-key-action-secondary', {
				type: 'button',
				'data-action': 'validate',
				'data-provider': descriptor.id
			}, localize('nexus.settings.validate', "Validate"))) as HTMLButtonElement;

			const disconnectBtn = append(actionsRow, $('button.nexus-key-action-secondary', {
				type: 'button',
				'data-action': 'disconnect',
				'data-provider': descriptor.id
			}, localize('nexus.settings.disconnect', "Disconnect"))) as HTMLButtonElement;

			const errorEl = append(cardEl, $('.nexus-provider-error'));
			errorEl.hidden = true;

			this.cards.set(descriptor.id, {
				cardEl,
				badgeEl,
				inputEl,
				connectBtn,
				validateBtn,
				disconnectBtn,
				errorEl
			});

			this._register(addDisposableListener(connectBtn, EventType.CLICK, () => {
				void this.handleConnect(descriptor.id);
			}));
			this._register(addDisposableListener(validateBtn, EventType.CLICK, () => {
				void this.handleValidate(descriptor.id);
			}));
			this._register(addDisposableListener(disconnectBtn, EventType.CLICK, () => {
				void this.handleDisconnect(descriptor.id);
			}));
		}

		this._register(this.nexusService.onDidChangeBackendHealth(() => {
			this.syncAllCards();
		}));

		this.syncAllCards();
	}

	isExpanded(): boolean {
		return this.expanded;
	}

	setExpanded(expanded: boolean, focusProviderId?: NexusProviderId): void {
		this.expanded = expanded;
		this.panelEl.hidden = !expanded;
		this.onToggleChanged?.(expanded);
		if (expanded && focusProviderId) {
			const card = this.cards.get(focusProviderId);
			card?.inputEl.focus();
		}
	}

	private async handleConnect(providerId: NexusProviderId): Promise<void> {
		const card = this.cards.get(providerId);
		if (!card) {
			return;
		}
		const rawKey = card.inputEl.value.trim();
		// Wipe input immediately so secret never remains inspectable in DOM.
		card.inputEl.value = '';
		if (!rawKey) {
			card.errorEl.textContent = localize('nexus.settings.emptyKey', "Enter an official API key before clicking Connect.");
			card.errorEl.hidden = false;
			return;
		}

		this.setCardBusy(card, true);
		try {
			const status = await this.nexusService.connectProvider(providerId, rawKey);
			this.updateCard(status);
		} catch (error) {
			card.errorEl.textContent = error instanceof Error ? error.message : String(error);
			card.errorEl.hidden = false;
		} finally {
			this.setCardBusy(card, false);
		}
	}

	private async handleValidate(providerId: NexusProviderId): Promise<void> {
		const card = this.cards.get(providerId);
		if (!card) {
			return;
		}
		this.setCardBusy(card, true);
		try {
			const status = await this.nexusService.validateProvider(providerId);
			this.updateCard(status);
		} catch (error) {
			card.errorEl.textContent = error instanceof Error ? error.message : String(error);
			card.errorEl.hidden = false;
		} finally {
			this.setCardBusy(card, false);
		}
	}

	private async handleDisconnect(providerId: NexusProviderId): Promise<void> {
		const card = this.cards.get(providerId);
		if (!card) {
			return;
		}
		card.inputEl.value = '';
		this.setCardBusy(card, true);
		try {
			const status = await this.nexusService.disconnectProvider(providerId);
			this.updateCard(status);
		} finally {
			this.setCardBusy(card, false);
		}
	}

	private setCardBusy(card: IProviderCardElements, busy: boolean): void {
		card.connectBtn.disabled = busy;
		card.validateBtn.disabled = busy;
		card.disconnectBtn.disabled = busy;
		card.inputEl.disabled = busy;
	}

	private syncAllCards(): void {
		for (const descriptor of NEXUS_PROVIDERS) {
			this.updateCard(this.nexusService.getProviderStatus(descriptor.id));
		}
	}

	private updateCard(status: INexusProviderConnectionStatus): void {
		const card = this.cards.get(status.providerId);
		if (!card) {
			return;
		}

		card.cardEl.dataset.connected = status.connected ? 'true' : 'false';
		card.badgeEl.className = 'nexus-provider-card-badge';

		if (status.connected && status.validated) {
			const hintPart = status.maskedHint ? ` · ${status.maskedHint}` : '';
			card.badgeEl.textContent = localize('nexus.settings.connectedBadge', "Connected · {0} models{1}", status.discoveredModelCount, hintPart);
			card.badgeEl.classList.add('is-connected');
			card.badgeEl.prepend(this.createConnectedIcon());
		} else if (status.connected) {
			card.badgeEl.textContent = localize('nexus.settings.unvalidatedBadge', "Loaded · Validation Needed");
			card.badgeEl.classList.add('is-warning');
		} else {
			card.badgeEl.textContent = localize('nexus.settings.disconnectedBadge', "Not Connected");
		}

		card.validateBtn.hidden = !status.connected;
		card.disconnectBtn.hidden = !status.connected;
		card.connectBtn.textContent = status.connected
			? localize('nexus.settings.replaceKey', "Update Key")
			: localize('nexus.settings.connect', "Connect");

		if (status.lastError) {
			card.errorEl.textContent = status.lastError;
			card.errorEl.hidden = false;
		} else {
			card.errorEl.textContent = '';
			card.errorEl.hidden = true;
		}
	}

	private createConnectedIcon(): HTMLElement {
		const el = $('span.nexus-connected-icon');
		el.className = `nexus-connected-icon ${ThemeIcon.asClassName(nexusConnectedIcon)}`;
		return el;
	}
}
