/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { $, addDisposableListener, append, EventType } from '../../../../base/browser/dom.js';
import { Codicon } from '../../../../base/common/codicons.js';
import { Disposable } from '../../../../base/common/lifecycle.js';
import { ThemeIcon } from '../../../../base/common/themables.js';
import { localize } from '../../../../nls.js';
import { INexusExecutionTraceStep, NexusExecutionStageStatus } from '../../../../platform/nexus/common/nexusTypes.js';
import { nexusTraceIcon } from './nexusIcons.js';

export class NexusTraceWidget extends Disposable {

	private expanded = false;
	private readonly toggleButton: HTMLButtonElement;
	private readonly chevronEl: HTMLElement;
	private readonly listEl: HTMLElement;

	constructor(
		container: HTMLElement,
		steps: readonly INexusExecutionTraceStep[],
		initialExpanded = false,
		onExpandedChange?: (expanded: boolean) => void
	) {
		super();

		const root = append(container, $('.nexus-trace-widget'));
		this.toggleButton = append(root, $('button.nexus-trace-toggle', {
			type: 'button',
			'aria-expanded': initialExpanded ? 'true' : 'false'
		})) as HTMLButtonElement;

		this.chevronEl = append(this.toggleButton, $('span.nexus-trace-chevron'));
		this.chevronEl.className = `nexus-trace-chevron ${ThemeIcon.asClassName(initialExpanded ? Codicon.chevronDown : Codicon.chevronRight)}`;

		const pulseEl = append(this.toggleButton, $('span.nexus-trace-pulse'));
		pulseEl.className = `nexus-trace-pulse ${ThemeIcon.asClassName(nexusTraceIcon)}`;

		append(this.toggleButton, $('span.nexus-trace-toggle-label', undefined, localize(
			'nexus.trace.toggleLabel',
			"Execution Trace ({0} Stages)",
			steps.length
		)));

		this.listEl = append(root, $('.nexus-trace-list'));
		this.expanded = initialExpanded;
		this.listEl.hidden = !initialExpanded;

		for (const step of steps) {
			const row = append(this.listEl, $('.nexus-trace-step'));
			row.dataset.status = step.status;

			const iconEl = append(row, $('span.nexus-trace-step-icon'));
			iconEl.className = `nexus-trace-step-icon ${ThemeIcon.asClassName(this.getStatusIcon(step.status))}`;

			const bodyEl = append(row, $('.nexus-trace-step-body'));
			const topEl = append(bodyEl, $('.nexus-trace-step-top'));
			append(topEl, $('span.nexus-trace-step-label', undefined, step.label));
			append(topEl, $('span.nexus-trace-step-status', undefined, this.getStatusLabel(step.status)));
			append(bodyEl, $('.nexus-trace-step-detail', undefined, step.detail));
		}

		this._register(addDisposableListener(this.toggleButton, EventType.CLICK, () => {
			this.setExpanded(!this.expanded);
			onExpandedChange?.(this.expanded);
		}));
	}

	private setExpanded(expanded: boolean): void {
		this.expanded = expanded;
		this.toggleButton.setAttribute('aria-expanded', expanded ? 'true' : 'false');
		this.listEl.hidden = !expanded;
		const icon = expanded ? Codicon.chevronDown : Codicon.chevronRight;
		this.chevronEl.className = `nexus-trace-chevron ${ThemeIcon.asClassName(icon)}`;
	}

	private getStatusIcon(status: NexusExecutionStageStatus): ThemeIcon {
		switch (status) {
			case 'completed':
				return Codicon.pass;
			case 'running':
				return Codicon.sync;
			case 'blocked':
				return Codicon.shield;
			case 'canceled':
				return Codicon.circleSlash;
			case 'failed':
				return Codicon.error;
			case 'pending':
			default:
				return Codicon.clock;
		}
	}

	private getStatusLabel(status: NexusExecutionStageStatus): string {
		switch (status) {
			case 'completed':
				return localize('nexus.trace.status.completed', "Completed");
			case 'running':
				return localize('nexus.trace.status.running', "Running");
			case 'blocked':
				return localize('nexus.trace.status.blocked', "Blocked");
			case 'canceled':
				return localize('nexus.trace.status.canceled', "Canceled");
			case 'failed':
				return localize('nexus.trace.status.failed', "Failed");
			case 'pending':
			default:
				return localize('nexus.trace.status.pending', "Pending");
		}
	}
}
