/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import { InstantiationType, registerSingleton } from '../../instantiation/common/extensions.js';
import { IMainProcessService } from '../../ipc/common/mainProcessService.js';
import { ILogService } from '../../log/common/log.js';
import { IStorageService } from '../../storage/common/storage.js';
import { NEXUS_IPC_CHANNEL, NexusChannelClient } from '../common/nexusIpc.js';
import { INexusService, NexusClientServiceBase } from '../common/nexusService.js';

/**
 * Desktop renderer implementation of {@link INexusService} communicating
 * with the main process over the validated Electron IPC channel.
 */
export class NativeNexusService extends NexusClientServiceBase {

	constructor(
		@IMainProcessService mainProcessService: IMainProcessService,
		@IStorageService storageService: IStorageService,
		@ILogService logService: ILogService
	) {
		super(
			new NexusChannelClient(mainProcessService.getChannel(NEXUS_IPC_CHANNEL)),
			storageService,
			logService
		);
	}
}

registerSingleton(INexusService, NativeNexusService, InstantiationType.Delayed);
