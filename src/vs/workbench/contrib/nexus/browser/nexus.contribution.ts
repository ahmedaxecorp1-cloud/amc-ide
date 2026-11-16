/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { KeyCode, KeyMod } from '../../../../base/common/keyCodes.js';
import { Disposable, MutableDisposable } from '../../../../base/common/lifecycle.js';
import { localize, localize2 } from '../../../../nls.js';
import { Action2, MenuId, registerAction2 } from '../../../../platform/actions/common/actions.js';
import { Extensions as ConfigurationExtensions, IConfigurationRegistry } from '../../../../platform/configuration/common/configurationRegistry.js';
import { ContextKeyExpr, IContextKeyService } from '../../../../platform/contextkey/common/contextkey.js';
import { SyncDescriptor } from '../../../../platform/instantiation/common/descriptors.js';
import { ServicesAccessor } from '../../../../platform/instantiation/common/instantiation.js';
import { KeybindingWeight } from '../../../../platform/keybinding/common/keybindingsRegistry.js';
import { INexusService } from '../../../../platform/nexus/common/nexusService.js';
import { getNexusProviderDescriptor, NexusProviderId } from '../../../../platform/nexus/common/nexusTypes.js';
import { IQuickInputService, IQuickPickItem } from '../../../../platform/quickinput/common/quickInput.js';
import { Registry } from '../../../../platform/registry/common/platform.js';
import { IStorageService, StorageScope, StorageTarget } from '../../../../platform/storage/common/storage.js';
import { ViewPaneContainer } from '../../../browser/parts/views/viewPaneContainer.js';
import { IWorkbenchContribution, registerWorkbenchContribution2, WorkbenchPhase } from '../../../common/contributions.js';
import { Extensions as ViewContainerExtensions, IViewContainersRegistry, IViewsRegistry, ViewContainerLocation } from '../../../common/views.js';
import { ChatEntitlementContextKeys } from '../../../services/chat/common/chatEntitlementService.js';
import { IStatusbarEntryAccessor, IStatusbarService, StatusbarAlignment } from '../../../services/statusbar/browser/statusbar.js';
import { IViewsService } from '../../../services/views/common/viewsService.js';
import { NexusChatViewPane } from './nexusChatViewPane.js';
import {
	NEXUS_ACTIVE_PROVIDER_CONTEXT,
	NEXUS_BACKEND_STATE_CONTEXT,
	NEXUS_CHAT_VIEW_ID,
	NEXUS_HAS_TURNS_CONTEXT,
	NEXUS_IS_STREAMING_CONTEXT,
	NEXUS_VIEW_CONTAINER_ID
} from './nexusContextKeys.js';
import { nexusClearIcon, nexusSettingsIcon, nexusStopIcon, nexusViewIcon } from './nexusIcons.js';

const NEXUS_INITIAL_VIEW_OPENED_STORAGE_KEY = 'nexus.phase1.initialViewOpened';

const viewContainersRegistry = Registry.as<IViewContainersRegistry>(ViewContainerExtensions.ViewContainersRegistry);
const viewContainer = viewContainersRegistry.registerViewContainer({
	id: NEXUS_VIEW_CONTAINER_ID,
	title: localize2('nexus.viewContainerTitle', "NEXUS"),
	ctorDescriptor: new SyncDescriptor(ViewPaneContainer, [NEXUS_VIEW_CONTAINER_ID, { mergeViewWithContainerWhenSingleView: true }]),
	icon: nexusViewIcon,
	order: 0,
	hideIfEmpty: false,
}, ViewContainerLocation.AuxiliaryBar, { isDefault: true });

const viewsRegistry = Registry.as<IViewsRegistry>(ViewContainerExtensions.ViewsRegistry);
viewsRegistry.registerViews([{
	id: NEXUS_CHAT_VIEW_ID,
	containerTitle: localize('nexus.chatContainerTitle', "NEXUS"),
	name: localize2('nexus.chatViewName', "NEXUS Assistant"),
	singleViewPaneContainerTitle: localize('nexus.chatSingleTitle', "NEXUS Assistant"),
	ctorDescriptor: new SyncDescriptor(NexusChatViewPane),
	canToggleVisibility: true,
	canMoveView: true,
	weight: 100,
	order: 1,
	containerIcon: nexusViewIcon
}], viewContainer);

// Neutralize upstream Copilot / legacy chat onboarding clutter by default while preserving underlying Code-OSS infrastructure.
Registry.as<IConfigurationRegistry>(ConfigurationExtensions.Configuration).registerDefaultConfigurations([{
	overrides: {
		'chat.disableAIFeatures': true,
		'chat.commandCenter.enabled': false,
		'workbench.welcomePage.experimentalOnboarding': false
	}
}]);

interface INexusProviderPickItem extends IQuickPickItem {
	readonly providerId: NexusProviderId;
}

class NexusWorkbenchContribution extends Disposable implements IWorkbenchContribution {

	static readonly ID = 'workbench.contrib.nexus';

	private readonly statusEntry = this._register(new MutableDisposable<IStatusbarEntryAccessor>());

	constructor(
		@IContextKeyService contextKeyService: IContextKeyService,
		@INexusService private readonly nexusService: INexusService,
		@IViewsService private readonly viewsService: IViewsService,
		@IStatusbarService private readonly statusbarService: IStatusbarService,
		@IStorageService private readonly storageService: IStorageService
	) {
		super();

		ChatEntitlementContextKeys.Setup.hidden.bindTo(contextKeyService).set(true);

		const activeProviderKey = NEXUS_ACTIVE_PROVIDER_CONTEXT.bindTo(contextKeyService);
		const backendStateKey = NEXUS_BACKEND_STATE_CONTEXT.bindTo(contextKeyService);
		const hasTurnsKey = NEXUS_HAS_TURNS_CONTEXT.bindTo(contextKeyService);
		const isStreamingKey = NEXUS_IS_STREAMING_CONTEXT.bindTo(contextKeyService);

		activeProviderKey.set(this.nexusService.getActiveProvider());
		backendStateKey.set(this.nexusService.getBackendHealth().state);
		hasTurnsKey.set(this.nexusService.getTurns().length > 0);
		isStreamingKey.set(this.nexusService.isStreaming());

		this._register(this.nexusService.onDidChangeActiveProvider(providerId => {
			activeProviderKey.set(providerId);
			this.updateStatusBarEntry();
		}));

		this._register(this.nexusService.onDidChangeBackendHealth(health => {
			backendStateKey.set(health.state);
			this.updateStatusBarEntry();
		}));

		this._register(this.nexusService.onDidChangeTurns(turns => {
			hasTurnsKey.set(turns.length > 0);
		}));

		this._register(this.nexusService.onDidChangeStreamingState(streaming => {
			isStreamingKey.set(streaming);
			this.updateStatusBarEntry();
		}));

		this.updateStatusBarEntry();
		void this.nexusService.refreshBackendHealth();

		if (!this.storageService.getBoolean(NEXUS_INITIAL_VIEW_OPENED_STORAGE_KEY, StorageScope.PROFILE, false)) {
			this.storageService.store(NEXUS_INITIAL_VIEW_OPENED_STORAGE_KEY, true, StorageScope.PROFILE, StorageTarget.USER);
			void this.viewsService.openView(NEXUS_CHAT_VIEW_ID, false);
		}
	}

	private updateStatusBarEntry(): void {
		const activeId = this.nexusService.getActiveProvider();
		const providerLabel = getNexusProviderDescriptor(activeId).label;
		const health = this.nexusService.getBackendHealth();
		const providerStatus = this.nexusService.getProviderStatus(activeId);
		const streaming = this.nexusService.isStreaming();

		let text: string;
		let detail: string;
		if (streaming) {
			text = `$(sync~spin) NEXUS: ${providerLabel} (Streaming)`;
			detail = localize('nexus.status.streamingDetail', "Streaming response from {0}", providerLabel);
		} else if (health.state === 'error' || health.state === 'starting') {
			const stateLabel = health.state === 'starting' ? 'Starting' : 'Backend Error';
			text = `$(warning) NEXUS: ${providerLabel} (${stateLabel})`;
			detail = health.message;
		} else if (providerStatus.connected && providerStatus.validated) {
			text = `$(sparkle) NEXUS: ${providerLabel} (${providerStatus.discoveredModelCount} models)`;
			detail = localize('nexus.status.connectedDetail', "{0} connected ({1})", providerLabel, providerStatus.maskedHint ?? 'API key');
		} else {
			text = `$(key) NEXUS: ${providerLabel} (Key Required)`;
			detail = localize('nexus.status.keyRequiredDetail', "Configure an official API key for {0}", providerLabel);
		}

		const entry = {
			name: localize('nexus.statusBarName', "NEXUS AI Status"),
			text,
			ariaLabel: `${providerLabel} — ${detail}`,
			tooltip: `${detail} · ${health.message}`,
			command: 'nexus.focusChat'
		};

		if (this.statusEntry.value) {
			this.statusEntry.value.update(entry);
		} else {
			this.statusEntry.value = this.statusbarService.addEntry(entry, 'nexus.status', StatusbarAlignment.RIGHT, 100);
		}
	}
}

registerWorkbenchContribution2(
	NexusWorkbenchContribution.ID,
	NexusWorkbenchContribution,
	WorkbenchPhase.AfterRestored
);

const NEXUS_CATEGORY = localize2('nexus.category', "NEXUS");

registerAction2(class extends Action2 {
	constructor() {
		super({
			id: 'nexus.focusChat',
			title: localize2('nexus.focusChat', "Focus NEXUS Assistant"),
			category: NEXUS_CATEGORY,
			f1: true,
			keybinding: {
				weight: KeybindingWeight.WorkbenchContrib,
				primary: KeyMod.CtrlCmd | KeyMod.Shift | KeyCode.KeyN
			}
		});
	}

	async run(accessor: ServicesAccessor): Promise<void> {
		const viewsService = accessor.get(IViewsService);
		await viewsService.openView(NEXUS_CHAT_VIEW_ID, true);
	}
});

registerAction2(class extends Action2 {
	constructor() {
		super({
			id: 'nexus.selectProvider',
			title: localize2('nexus.selectProvider', "Select AI Provider"),
			category: NEXUS_CATEGORY,
			f1: true
		});
	}

	async run(accessor: ServicesAccessor): Promise<void> {
		const nexusService = accessor.get(INexusService);
		const quickInputService = accessor.get(IQuickInputService);
		const activeId = nexusService.getActiveProvider();

		const items: INexusProviderPickItem[] = nexusService.getProviders().map(provider => {
			const status = nexusService.getProviderStatus(provider.id);
			const stateSuffix = status.connected ? localize('nexus.pick.connected', "{0} models", status.discoveredModelCount) : localize('nexus.pick.notConnected', "Key required");
			return {
				providerId: provider.id,
				label: provider.label,
				description: provider.id === activeId
					? localize('nexus.provider.activeTag', "Active · {0}", stateSuffix)
					: stateSuffix,
				detail: provider.routingPolicySummary
			};
		});

		const picked = await quickInputService.pick(items, {
			placeHolder: localize('nexus.selectProvider.placeholder', "Select an official AI provider (Gateway chooses eligible model automatically)")
		});
		if (picked) {
			nexusService.setActiveProvider(picked.providerId);
		}
	}
});

registerAction2(class extends Action2 {
	constructor() {
		super({
			id: 'nexus.openProviderSettings',
			title: localize2('nexus.openProviderSettings', "Configure AI Provider API Keys"),
			category: NEXUS_CATEGORY,
			icon: nexusSettingsIcon,
			f1: true,
			menu: [{
				id: MenuId.ViewTitle,
				when: ContextKeyExpr.equals('view', NEXUS_CHAT_VIEW_ID),
				group: 'navigation',
				order: 2
			}]
		});
	}

	async run(accessor: ServicesAccessor): Promise<void> {
		const viewsService = accessor.get(IViewsService);
		const nexusService = accessor.get(INexusService);
		await viewsService.openView(NEXUS_CHAT_VIEW_ID, true);
		nexusService.openProviderSettings(nexusService.getActiveProvider());
	}
});

registerAction2(class extends Action2 {
	constructor() {
		super({
			id: 'nexus.cancelRequest',
			title: localize2('nexus.cancelRequest', "Cancel Active NEXUS Request"),
			category: NEXUS_CATEGORY,
			icon: nexusStopIcon,
			precondition: NEXUS_IS_STREAMING_CONTEXT,
			f1: true
		});
	}

	async run(accessor: ServicesAccessor): Promise<void> {
		const nexusService = accessor.get(INexusService);
		await nexusService.cancelActiveRequest();
	}
});

registerAction2(class extends Action2 {
	constructor() {
		super({
			id: 'nexus.clearSession',
			title: localize2('nexus.clearSession', "Clear NEXUS Session"),
			category: NEXUS_CATEGORY,
			icon: nexusClearIcon,
			f1: true,
			menu: [{
				id: MenuId.ViewTitle,
				when: ContextKeyExpr.and(ContextKeyExpr.equals('view', NEXUS_CHAT_VIEW_ID), NEXUS_HAS_TURNS_CONTEXT),
				group: 'navigation',
				order: 1
			}]
		});
	}

	run(accessor: ServicesAccessor): void {
		const nexusService = accessor.get(INexusService);
		nexusService.clearSession();
	}
});
