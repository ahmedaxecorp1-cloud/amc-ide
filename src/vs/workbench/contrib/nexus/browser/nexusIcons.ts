/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { Codicon } from '../../../../base/common/codicons.js';
import { localize } from '../../../../nls.js';
import { registerIcon } from '../../../../platform/theme/common/iconRegistry.js';

export const nexusViewIcon = registerIcon('nexus-view-icon', Codicon.sparkle, localize('nexusViewIcon', "View icon for the NEXUS AI Assistant view."));
export const nexusSendIcon = registerIcon('nexus-send-icon', Codicon.send, localize('nexusSendIcon', "Send icon for submitting a NEXUS request."));
export const nexusClearIcon = registerIcon('nexus-clear-icon', Codicon.clearAll, localize('nexusClearIcon', "Clear icon for resetting the active NEXUS session."));
export const nexusTraceIcon = registerIcon('nexus-trace-icon', Codicon.pulse, localize('nexusTraceIcon', "Icon representing NEXUS execution trace steps."));
