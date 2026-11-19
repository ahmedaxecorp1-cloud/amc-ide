/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { refineServiceDecorator } from '../../../../platform/instantiation/common/instantiation.js';
import { Event } from '../../../../base/common/event.js';
import { Color } from '../../../../base/common/color.js';
import { IColorTheme, IThemeService, IFileIconTheme, IProductIconTheme } from '../../../../platform/theme/common/themeService.js';
import { ConfigurationTarget } from '../../../../platform/configuration/common/configuration.js';
import { isBoolean, isString } from '../../../../base/common/types.js';
import { IconContribution, IconDefinition } from '../../../../platform/theme/common/iconRegistry.js';
import { ColorScheme, ThemeTypeSelector } from '../../../../platform/theme/common/theme.js';
import { IDisposable } from '../../../../base/common/lifecycle.js';

export const IWorkbenchThemeService = refineServiceDecorator<IThemeService, IWorkbenchThemeService>(IThemeService);

export const THEME_SCOPE_OPEN_PAREN = '[';
export const THEME_SCOPE_CLOSE_PAREN = ']';
export const THEME_SCOPE_WILDCARD = '*';

export const themeScopeRegex = /\[(.+?)\]/g;

export enum ThemeSettings {
	COLOR_THEME = 'workbench.colorTheme',
	FILE_ICON_THEME = 'workbench.iconTheme',
	PRODUCT_ICON_THEME = 'workbench.productIconTheme',
	COLOR_CUSTOMIZATIONS = 'workbench.colorCustomizations',
	TOKEN_COLOR_CUSTOMIZATIONS = 'editor.tokenColorCustomizations',
	SEMANTIC_TOKEN_COLOR_CUSTOMIZATIONS = 'editor.semanticTokenColorCustomizations',

	PREFERRED_DARK_THEME = 'workbench.preferredDarkColorTheme',
	PREFERRED_LIGHT_THEME = 'workbench.preferredLightColorTheme',
	PREFERRED_HC_DARK_THEME = 'workbench.preferredHighContrastColorTheme', /* id kept for compatibility reasons */
	PREFERRED_HC_LIGHT_THEME = 'workbench.preferredHighContrastLightColorTheme',
	DETECT_COLOR_SCHEME = 'window.autoDetectColorScheme',
	DETECT_HC = 'window.autoDetectHighContrast',

	SYSTEM_COLOR_THEME = 'window.systemColorTheme'
}

export namespace ThemeSettingDefaults {
	export const COLOR_THEME_DARK = 'NEXUS Dark';
	export const COLOR_THEME_LIGHT = 'NEXUS Light';
	export const COLOR_THEME_HC_DARK = 'Default High Contrast';
	export const COLOR_THEME_HC_LIGHT = 'Default High Contrast Light';

	export const FILE_ICON_THEME = 'vs-seti';
	export const PRODUCT_ICON_THEME = 'Default';
}

/**
 * Migrates legacy theme settings IDs to their current equivalents.
 * Theme IDs were simplified: "Default" prefix was removed from built-in themes,
 * and "Experimental" prefix was replaced when VS Code themes became GA.
 */
export function migrateThemeSettingsId(settingsId: string): string {
	switch (settingsId) {
		case 'Default Dark Modern': return 'Dark Modern';
		case 'Default Light Modern': return 'Light Modern';
		case 'Default Dark+': return 'Dark+';
		case 'Default Light+': return 'Light+';
		case 'Experimental Dark':
		case 'VS Code Dark':
			return ThemeSettingDefaults.COLOR_THEME_DARK;
		case 'Experimental Light':
		case 'VS Code Light':
			return ThemeSettingDefaults.COLOR_THEME_LIGHT;
	}
	return settingsId;
}

export const COLOR_THEME_DARK_INITIAL_COLORS = {
	'actionBar.toggledBackground': '#181C26',
	'activityBar.activeBorder': '#2DD4BF',
	'activityBar.background': '#08090C',
	'activityBar.border': '#181C26',
	'activityBar.foreground': '#F3F4F6',
	'activityBar.inactiveForeground': '#5A6272',
	'activityBarBadge.background': '#0D9488',
	'activityBarBadge.foreground': '#FFFFFF',
	'badge.background': '#0D9488',
	'badge.foreground': '#FFFFFF',
	'button.background': '#0D9488',
	'button.border': '#2DD4BF33',
	'button.foreground': '#FFFFFF',
	'button.hoverBackground': '#0F766E',
	'button.secondaryBackground': '#141821',
	'button.secondaryForeground': '#D5D9E2',
	'button.secondaryHoverBackground': '#1C212E',
	'chat.slashCommandBackground': '#14B8A626',
	'chat.slashCommandForeground': '#2DD4BF',
	'chat.editedFileForeground': '#FBBF24',
	'checkbox.background': '#12151E',
	'checkbox.border': '#262C3C',
	'debugToolBar.background': '#08090C',
	'descriptionForeground': '#8A92A3',
	'dropdown.background': '#12151E',
	'dropdown.border': '#1E2330',
	'dropdown.foreground': '#E6E8EE',
	'dropdown.listBackground': '#10131B',
	'editor.background': '#0D1017',
	'editor.findMatchBackground': '#F59E0B44',
	'editor.foreground': '#E6E8EE',
	'editor.inactiveSelectionBackground': '#1B213088',
	'editor.selectionHighlightBackground': '#14B8A622',
	'editorGroup.border': '#181C26',
	'editorGroupHeader.tabsBackground': '#08090C',
	'editorGroupHeader.tabsBorder': '#181C26',
	'editorGutter.addedBackground': '#10B981',
	'editorGutter.deletedBackground': '#F87171',
	'editorGutter.modifiedBackground': '#38BDF8',
	'editorIndentGuide.activeBackground1': '#2E3546',
	'editorIndentGuide.background1': '#181C26',
	'editorLineNumber.activeForeground': '#C8CEDB',
	'editorLineNumber.foreground': '#3F4654',
	'editorOverviewRuler.border': '#08090C',
	'editorWidget.background': '#11141C',
	'errorForeground': '#F87171',
	'focusBorder': '#14B8A6',
	'foreground': '#E6E8EE',
	'icon.foreground': '#949CB0',
	'input.background': '#11141C',
	'input.border': '#1E2330',
	'input.foreground': '#E6E8EE',
	'input.placeholderForeground': '#5A6272',
	'inputOption.activeBackground': '#14B8A626',
	'inputOption.activeBorder': '#14B8A6',
	'keybindingLabel.foreground': '#D5D9E2',
	'list.activeSelectionIconForeground': '#2DD4BF',
	'list.dropBackground': '#14B8A61F',
	'menu.background': '#11141C',
	'menu.border': '#1E2330',
	'menu.foreground': '#E6E8EE',
	'menu.selectionBackground': '#14B8A62E',
	'menu.separatorBackground': '#1C202B',
	'notificationCenterHeader.background': '#0B0D12',
	'notificationCenterHeader.foreground': '#E6E8EE',
	'notifications.background': '#11141C',
	'notifications.border': '#1E2330',
	'notifications.foreground': '#E6E8EE',
	'panel.background': '#0B0D12',
	'panel.border': '#181C26',
	'panelInput.border': '#1E2330',
	'panelTitle.activeBorder': '#2DD4BF',
	'panelTitle.activeForeground': '#FFFFFF',
	'panelTitle.inactiveForeground': '#6E7787',
	'peekViewEditor.background': '#0B0D12',
	'peekViewEditor.matchHighlightBackground': '#F59E0B44',
	'peekViewResult.background': '#08090C',
	'peekViewResult.matchHighlightBackground': '#F59E0B44',
	'pickerGroup.border': '#1E2330',
	'ports.iconRunningProcessForeground': '#10B981',
	'progressBar.background': '#14B8A6',
	'quickInput.background': '#11141C',
	'quickInput.foreground': '#E6E8EE',
	'settings.dropdownBackground': '#12151E',
	'settings.dropdownBorder': '#1E2330',
	'settings.headerForeground': '#FFFFFF',
	'settings.modifiedItemIndicator': '#14B8A6',
	'sideBar.background': '#0B0D12',
	'sideBar.border': '#181C26',
	'sideBar.foreground': '#C8CEDB',
	'sideBarSectionHeader.background': '#0B0D12',
	'sideBarSectionHeader.border': '#181C26',
	'sideBarSectionHeader.foreground': '#8A92A3',
	'sideBarTitle.foreground': '#E6E8EE',
	'statusBar.background': '#08090C',
	'statusBar.border': '#181C26',
	'statusBar.debuggingBackground': '#0D9488',
	'statusBar.debuggingForeground': '#FFFFFF',
	'statusBar.focusBorder': '#14B8A6',
	'statusBar.foreground': '#8A92A3',
	'statusBar.noFolderBackground': '#08090C',
	'statusBarItem.focusBorder': '#14B8A6',
	'statusBarItem.prominentBackground': '#12161F',
	'statusBarItem.remoteBackground': '#0D9488',
	'statusBarItem.remoteForeground': '#FFFFFF',
	'tab.activeBackground': '#0D1017',
	'tab.activeBorder': '#0D1017',
	'tab.activeBorderTop': '#2DD4BF',
	'tab.activeForeground': '#FFFFFF',
	'tab.border': '#181C26',
	'tab.hoverBackground': '#11151E',
	'tab.inactiveBackground': '#08090C',
	'tab.inactiveForeground': '#6E7787',
	'tab.lastPinnedBorder': '#181C26',
	'tab.selectedBackground': '#11151E',
	'tab.selectedBorderTop': '#2DD4BF',
	'tab.selectedForeground': '#FFFFFF',
	'tab.unfocusedActiveBorder': '#0D1017',
	'tab.unfocusedActiveBorderTop': '#181C26',
	'tab.unfocusedHoverBackground': '#11151E',
	'terminal.foreground': '#D5D9E2',
	'terminal.inactiveSelectionBackground': '#1B213088',
	'terminal.tab.activeBorder': '#2DD4BF',
	'textBlockQuote.background': '#11141C',
	'textBlockQuote.border': '#14B8A6',
	'textCodeBlock.background': '#11141C',
	'textLink.activeForeground': '#5EEAD4',
	'textLink.foreground': '#2DD4BF',
	'textPreformat.background': '#131720',
	'textPreformat.foreground': '#D5D9E2',
	'textSeparator.foreground': '#1C202B',
	'titleBar.activeBackground': '#08090C',
	'titleBar.activeForeground': '#C8CEDB',
	'titleBar.border': '#181C26',
	'titleBar.inactiveBackground': '#08090C',
	'titleBar.inactiveForeground': '#5A6272',
	'welcomePage.progress.foreground': '#14B8A6',
	'welcomePage.tileBackground': '#11141C',
	'widget.border': '#1C202B'
};

export const COLOR_THEME_LIGHT_INITIAL_COLORS = {
	'actionBar.toggledBackground': '#E2E8F0',
	'activityBar.activeBorder': '#0D9488',
	'activityBar.background': '#F1F5F9',
	'activityBar.border': '#E2E8F0',
	'activityBar.foreground': '#0F172A',
	'activityBar.inactiveForeground': '#64748B',
	'activityBarBadge.background': '#0D9488',
	'activityBarBadge.foreground': '#FFFFFF',
	'badge.background': '#0D9488',
	'badge.foreground': '#FFFFFF',
	'button.background': '#0D9488',
	'button.border': '#0F766E26',
	'button.foreground': '#FFFFFF',
	'button.hoverBackground': '#0F766E',
	'button.secondaryBackground': '#F1F5F9',
	'button.secondaryForeground': '#1E293B',
	'button.secondaryHoverBackground': '#E2E8F0',
	'chat.slashCommandBackground': '#0D94881F',
	'chat.slashCommandForeground': '#0F766E',
	'chat.editedFileForeground': '#B45309',
	'checkbox.background': '#FFFFFF',
	'checkbox.border': '#CBD5E1',
	'descriptionForeground': '#475569',
	'diffEditor.unchangedRegionBackground': '#F8FAFC',
	'dropdown.background': '#FFFFFF',
	'dropdown.border': '#CBD5E1',
	'dropdown.foreground': '#0F172A',
	'dropdown.listBackground': '#FFFFFF',
	'editor.background': '#FFFFFF',
	'editor.foreground': '#0F172A',
	'editor.inactiveSelectionBackground': '#E2E8F0',
	'editor.selectionHighlightBackground': '#0D948822',
	'editorGroup.border': '#E2E8F0',
	'editorGroupHeader.tabsBackground': '#F1F5F9',
	'editorGroupHeader.tabsBorder': '#E2E8F0',
	'editorGutter.addedBackground': '#10B981',
	'editorGutter.deletedBackground': '#DC2626',
	'editorGutter.modifiedBackground': '#0D9488',
	'editorIndentGuide.activeBackground1': '#94A3B8',
	'editorIndentGuide.background1': '#E2E8F0',
	'editorLineNumber.activeForeground': '#0F172A',
	'editorLineNumber.foreground': '#94A3B8',
	'editorOverviewRuler.border': '#E2E8F0',
	'editorSuggestWidget.background': '#FFFFFF',
	'editorWidget.background': '#FFFFFF',
	'errorForeground': '#DC2626',
	'focusBorder': '#0D9488',
	'foreground': '#0F172A',
	'icon.foreground': '#475569',
	'input.background': '#FFFFFF',
	'input.border': '#CBD5E1',
	'input.foreground': '#0F172A',
	'input.placeholderForeground': '#94A3B8',
	'inputOption.activeBackground': '#0D94881F',
	'inputOption.activeBorder': '#0D9488',
	'inputOption.activeForeground': '#0F766E',
	'keybindingLabel.foreground': '#1E293B',
	'list.activeSelectionBackground': '#0D94881F',
	'list.activeSelectionForeground': '#0F172A',
	'list.activeSelectionIconForeground': '#0F766E',
	'list.focusAndSelectionOutline': '#0D9488',
	'list.hoverBackground': '#F1F5F9',
	'menu.border': '#E2E8F0',
	'menu.selectionBackground': '#0D94881F',
	'menu.selectionForeground': '#0F172A',
	'notebook.cellBorderColor': '#E2E8F0',
	'notebook.selectedCellBackground': '#0D948814',
	'notificationCenterHeader.background': '#F8FAFC',
	'notificationCenterHeader.foreground': '#0F172A',
	'notifications.background': '#FFFFFF',
	'notifications.border': '#E2E8F0',
	'notifications.foreground': '#0F172A',
	'panel.background': '#F8FAFC',
	'panel.border': '#E2E8F0',
	'panelInput.border': '#CBD5E1',
	'panelTitle.activeBorder': '#0D9488',
	'panelTitle.activeForeground': '#0F172A',
	'panelTitle.inactiveForeground': '#64748B',
	'peekViewEditor.matchHighlightBackground': '#F59E0B33',
	'peekViewResult.background': '#F8FAFC',
	'peekViewResult.matchHighlightBackground': '#F59E0B33',
	'pickerGroup.border': '#E2E8F0',
	'pickerGroup.foreground': '#475569',
	'ports.iconRunningProcessForeground': '#059669',
	'progressBar.background': '#0D9488',
	'quickInput.background': '#FFFFFF',
	'quickInput.foreground': '#0F172A',
	'searchEditor.textInputBorder': '#CBD5E1',
	'settings.dropdownBackground': '#FFFFFF',
	'settings.dropdownBorder': '#CBD5E1',
	'settings.headerForeground': '#0F172A',
	'settings.modifiedItemIndicator': '#0D9488',
	'settings.numberInputBorder': '#CBD5E1',
	'settings.textInputBorder': '#CBD5E1',
	'sideBar.background': '#F8FAFC',
	'sideBar.border': '#E2E8F0',
	'sideBar.foreground': '#1E293B',
	'sideBarSectionHeader.background': '#F8FAFC',
	'sideBarSectionHeader.border': '#E2E8F0',
	'sideBarSectionHeader.foreground': '#475569',
	'sideBarTitle.foreground': '#0F172A',
	'statusBar.background': '#F1F5F9',
	'statusBar.border': '#E2E8F0',
	'statusBar.debuggingBackground': '#0D9488',
	'statusBar.debuggingForeground': '#FFFFFF',
	'statusBar.focusBorder': '#0D9488',
	'statusBar.foreground': '#334155',
	'statusBar.noFolderBackground': '#F1F5F9',
	'statusBarItem.compactHoverBackground': '#E2E8F0',
	'statusBarItem.errorBackground': '#DC2626',
	'statusBarItem.focusBorder': '#0D9488',
	'statusBarItem.hoverBackground': '#E2E8F080',
	'statusBarItem.prominentBackground': '#E2E8F0',
	'statusBarItem.remoteBackground': '#0D9488',
	'statusBarItem.remoteForeground': '#FFFFFF',
	'tab.activeBackground': '#FFFFFF',
	'tab.activeBorder': '#FFFFFF',
	'tab.activeBorderTop': '#0D9488',
	'tab.activeForeground': '#0F172A',
	'tab.border': '#E2E8F0',
	'tab.hoverBackground': '#F8FAFC',
	'tab.inactiveBackground': '#F1F5F9',
	'tab.inactiveForeground': '#64748B',
	'tab.lastPinnedBorder': '#CBD5E1',
	'tab.selectedBackground': '#F8FAFC',
	'tab.selectedBorderTop': '#0D9488',
	'tab.selectedForeground': '#0F172A',
	'tab.unfocusedActiveBorder': '#FFFFFF',
	'tab.unfocusedActiveBorderTop': '#E2E8F0',
	'tab.unfocusedHoverBackground': '#F8FAFC',
	'terminal.foreground': '#0F172A',
	'terminal.inactiveSelectionBackground': '#E2E8F0',
	'terminal.tab.activeBorder': '#0D9488',
	'terminalCursor.foreground': '#0D9488',
	'textBlockQuote.background': '#F1F5F9',
	'textBlockQuote.border': '#0D9488',
	'textCodeBlock.background': '#F1F5F9',
	'textLink.activeForeground': '#0D9488',
	'textLink.foreground': '#0F766E',
	'textPreformat.background': '#F1F5F9',
	'textPreformat.foreground': '#1E293B',
	'textSeparator.foreground': '#E2E8F0',
	'titleBar.activeBackground': '#F1F5F9',
	'titleBar.activeForeground': '#1E293B',
	'titleBar.border': '#E2E8F0',
	'titleBar.inactiveBackground': '#F1F5F9',
	'titleBar.inactiveForeground': '#64748B',
	'welcomePage.tileBackground': '#FFFFFF',
	'widget.border': '#E2E8F0'
};

export interface IWorkbenchTheme {
	readonly id: string;
	readonly label: string;
	readonly extensionData?: ExtensionData;
	readonly description?: string;
	readonly settingsId: string | null;
}

export interface IWorkbenchColorTheme extends IWorkbenchTheme, IColorTheme {
	readonly settingsId: string;
	readonly tokenColors: ITextMateThemingRule[];
}

export interface IColorMap {
	[id: string]: Color;
}

export interface IWorkbenchFileIconTheme extends IWorkbenchTheme, IFileIconTheme {
}

export interface IWorkbenchProductIconTheme extends IWorkbenchTheme, IProductIconTheme {
	readonly settingsId: string;

	getIcon(icon: IconContribution): IconDefinition | undefined;
}

export type ThemeSettingTarget = ConfigurationTarget | undefined | 'auto' | 'preview';


export interface IWorkbenchThemeService extends IThemeService {
	readonly _serviceBrand: undefined;
	setColorTheme(themeId: string | undefined | IWorkbenchColorTheme, settingsTarget: ThemeSettingTarget): Promise<IWorkbenchColorTheme | null>;
	getColorTheme(): IWorkbenchColorTheme;
	/** Returns the selected theme and user customizations without window-local overlays. */
	getBaseColorTheme(): IWorkbenchColorTheme;
	getColorThemes(): Promise<IWorkbenchColorTheme[]>;
	getMarketplaceColorThemes(publisher: string, name: string, version: string): Promise<IWorkbenchColorTheme[]>;
	readonly onDidColorThemeChange: Event<IWorkbenchColorTheme>;

	/** Applies window-local colors computed from the base theme, without persisting them or changing the selected theme. */
	registerColorThemeOverlay(getColors: (theme: IWorkbenchColorTheme) => IColorMap): IDisposable;

	getPreferredColorScheme(): ColorScheme | undefined;

	setFileIconTheme(iconThemeId: string | undefined | IWorkbenchFileIconTheme, settingsTarget: ThemeSettingTarget): Promise<IWorkbenchFileIconTheme>;
	getFileIconTheme(): IWorkbenchFileIconTheme;
	getFileIconThemes(): Promise<IWorkbenchFileIconTheme[]>;
	getMarketplaceFileIconThemes(publisher: string, name: string, version: string): Promise<IWorkbenchFileIconTheme[]>;
	readonly onDidFileIconThemeChange: Event<IWorkbenchFileIconTheme>;

	setProductIconTheme(iconThemeId: string | undefined | IWorkbenchProductIconTheme, settingsTarget: ThemeSettingTarget): Promise<IWorkbenchProductIconTheme>;
	getProductIconTheme(): IWorkbenchProductIconTheme;
	getProductIconThemes(): Promise<IWorkbenchProductIconTheme[]>;
	getMarketplaceProductIconThemes(publisher: string, name: string, version: string): Promise<IWorkbenchProductIconTheme[]>;
	readonly onDidProductIconThemeChange: Event<IWorkbenchProductIconTheme>;
}

export interface IThemeScopedColorCustomizations {
	[colorId: string]: string;
}

export interface IColorCustomizations {
	[colorIdOrThemeScope: string]: IThemeScopedColorCustomizations | string;
}

export interface IThemeScopedTokenColorCustomizations {
	[groupId: string]: ITextMateThemingRule[] | ITokenColorizationSetting | boolean | string | undefined;
	comments?: string | ITokenColorizationSetting;
	strings?: string | ITokenColorizationSetting;
	numbers?: string | ITokenColorizationSetting;
	keywords?: string | ITokenColorizationSetting;
	types?: string | ITokenColorizationSetting;
	functions?: string | ITokenColorizationSetting;
	variables?: string | ITokenColorizationSetting;
	textMateRules?: ITextMateThemingRule[];
	semanticHighlighting?: boolean; // deprecated, use ISemanticTokenColorCustomizations.enabled instead
}

export interface ITokenColorCustomizations {
	[groupIdOrThemeScope: string]: IThemeScopedTokenColorCustomizations | ITextMateThemingRule[] | ITokenColorizationSetting | boolean | string | undefined;
	comments?: string | ITokenColorizationSetting;
	strings?: string | ITokenColorizationSetting;
	numbers?: string | ITokenColorizationSetting;
	keywords?: string | ITokenColorizationSetting;
	types?: string | ITokenColorizationSetting;
	functions?: string | ITokenColorizationSetting;
	variables?: string | ITokenColorizationSetting;
	textMateRules?: ITextMateThemingRule[];
	semanticHighlighting?: boolean; // deprecated, use ISemanticTokenColorCustomizations.enabled instead
}

export interface IThemeScopedSemanticTokenColorCustomizations {
	[styleRule: string]: ISemanticTokenRules | boolean | undefined;
	enabled?: boolean;
	rules?: ISemanticTokenRules;
}

export interface ISemanticTokenColorCustomizations {
	[styleRuleOrThemeScope: string]: IThemeScopedSemanticTokenColorCustomizations | ISemanticTokenRules | boolean | undefined;
	enabled?: boolean;
	rules?: ISemanticTokenRules;
}

export interface IThemeScopedExperimentalSemanticTokenColorCustomizations {
	[themeScope: string]: ISemanticTokenRules | undefined;
}

export interface IExperimentalSemanticTokenColorCustomizations {
	[styleRuleOrThemeScope: string]: IThemeScopedExperimentalSemanticTokenColorCustomizations | ISemanticTokenRules | undefined;
}

export type IThemeScopedCustomizations =
	IThemeScopedColorCustomizations
	| IThemeScopedTokenColorCustomizations
	| IThemeScopedExperimentalSemanticTokenColorCustomizations
	| IThemeScopedSemanticTokenColorCustomizations;

export type IThemeScopableCustomizations =
	IColorCustomizations
	| ITokenColorCustomizations
	| IExperimentalSemanticTokenColorCustomizations
	| ISemanticTokenColorCustomizations;

export interface ISemanticTokenRules {
	[selector: string]: string | ISemanticTokenColorizationSetting | undefined;
}

export interface ITextMateThemingRule {
	name?: string;
	scope?: string | string[];
	settings: ITokenColorizationSetting;
}

export interface ITokenColorizationSetting {
	foreground?: string;
	background?: string;
	fontStyle?: string; /* [italic|bold|underline|strikethrough] */
	fontFamily?: string;
	fontSize?: number;
	lineHeight?: number;
}

export interface ISemanticTokenColorizationSetting {
	foreground?: string;
	fontStyle?: string; /* [italic|bold|underline|strikethrough] */
	bold?: boolean;
	underline?: boolean;
	strikethrough?: boolean;
	italic?: boolean;
}

export interface ExtensionData {
	extensionId: string;
	extensionPublisher: string;
	extensionName: string;
	extensionIsBuiltin: boolean;
}

export namespace ExtensionData {
	export function toJSONObject(d: ExtensionData | undefined): any {
		return d && { _extensionId: d.extensionId, _extensionIsBuiltin: d.extensionIsBuiltin, _extensionName: d.extensionName, _extensionPublisher: d.extensionPublisher };
	}
	export function fromJSONObject(o: any): ExtensionData | undefined {
		if (o && isString(o._extensionId) && isBoolean(o._extensionIsBuiltin) && isString(o._extensionName) && isString(o._extensionPublisher)) {
			return { extensionId: o._extensionId, extensionIsBuiltin: o._extensionIsBuiltin, extensionName: o._extensionName, extensionPublisher: o._extensionPublisher };
		}
		return undefined;
	}
	export function fromName(publisher: string, name: string, isBuiltin = false): ExtensionData {
		return { extensionPublisher: publisher, extensionId: `${publisher}.${name}`, extensionName: name, extensionIsBuiltin: isBuiltin };
	}
}

export interface IThemeExtensionPoint {
	id: string;
	label?: string;
	description?: string;
	path: string;
	uiTheme?: ThemeTypeSelector;
	_watch: boolean; // unsupported options to watch location
}
