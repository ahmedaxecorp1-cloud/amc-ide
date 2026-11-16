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
	NEXUS_VIEW_CONTAINER_ID
} from './nexusContextKeys.js';
import { nexusClearIcon, nexusViewIcon } from './nexusIcons.js';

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

		activeProviderKey.set(this.nexusService.getActiveProvider());
		backendStateKey.set(this.nexusService.getBackendHealth().state);
		hasTurnsKey.set(this.nexusService.getTurns().length > 0);

		this._register(this.nexusService.onDidChangeActiveProvider(providerId => {
			activeProviderKey.set(providerId);
			this.updateStatusBarEntry();
		}));

		this._register(this.nexusService.onDidChangeBackendHealth(health => {
			backendStateKey.set(health.state);
		}));

		this._register(this.nexusService.onDidChangeTurns(turns => {
			hasTurnsKey.set(turns.length > 0);
		}));

		this.updateStatusBarEntry();
		void this.nexusService.refreshBackendHealth();

		if (!this.storageService.getBoolean(NEXUS_INITIAL_VIEW_OPENED_STORAGE_KEY, StorageScope.PROFILE, false)) {
			this.storageService.store(NEXUS_INITIAL_VIEW_OPENED_STORAGE_KEY, true, StorageScope.PROFILE, StorageTarget.USER);
			void this.viewsService.openView(NEXUS_CHAT_VIEW_ID, false);
		}
	}

	private updateStatusBarEntry(): void {
		const providerLabel = getNexusProviderDescriptor(this.nexusService.getActiveProvider()).label;
		const entry = {
			name: localize('nexus.statusBarName', "NEXUS AI Status"),
			text: `$(sparkle) NEXUS: ${providerLabel} (Phase 1)`,
			ariaLabel: localize('nexus.statusBarAria', "NEXUS Assistant active provider {0}, Phase 1 Standby", providerLabel),
			tooltip: localize('nexus.statusBarTooltip', "NEXUS AI Assistant ({0}) — Official API Keys and Model Gateway arrive in Phase 2", providerLabel),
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

		const items: INexusProviderPickItem[] = nexusService.getProviders().map(provider => ({
			providerId: provider.id,
			label: provider.label,
			description: provider.id === activeId ? localize('nexus.provider.activeTag', "Active · {0}", provider.authMechanismLabel) : provider.authMechanismLabel,
			detail: provider.routingPolicySummary
		}));

		const picked = await quickInputService.pick(items, {
			placeHolder: localize('nexus.selectProvider.placeholder', "Select an official AI provider (Model chosen by Master Agent in Phase 2/3)")
		});
		if (picked) {
			nexusService.setActiveProvider(picked.providerId);
		}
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
