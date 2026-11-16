/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { localize } from '../../../../nls.js';
import { RawContextKey } from '../../../../platform/contextkey/common/contextkey.js';

export const NEXUS_VIEW_CONTAINER_ID = 'workbench.view.nexus';
export const NEXUS_CHAT_VIEW_ID = 'workbench.panel.nexus.chat';

export const NEXUS_ACTIVE_PROVIDER_CONTEXT = new RawContextKey<string>(
	'nexus.activeProvider',
	'openai',
	localize('nexus.activeProviderContext', "Currently selected official AI provider in NEXUS.")
);

export const NEXUS_BACKEND_STATE_CONTEXT = new RawContextKey<string>(
	'nexus.backendState',
	'starting',
	localize('nexus.backendStateContext', "Current connection state of the NEXUS backend supervisor.")
);

export const NEXUS_HAS_TURNS_CONTEXT = new RawContextKey<boolean>(
	'nexus.hasTurns',
	false,
	localize('nexus.hasTurnsContext', "Whether the active NEXUS session contains conversation turns.")
);

export const NEXUS_IS_STREAMING_CONTEXT = new RawContextKey<boolean>(
	'nexus.isStreaming',
	false,
	localize('nexus.isStreamingContext', "Whether NEXUS is actively streaming a response.")
);
