/*---------------------------------------------------------------------------------------------
 *  Copyright (c) Microsoft Corporation. All rights reserved.
 *  Licensed under the MIT License. See License.txt in the project root for license information.
 *--------------------------------------------------------------------------------------------*/

import * as crypto from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import packageJson from '../../package.json' with { type: 'json' };
import product from '../../product.json' with { type: 'json' };
import { getProductionDependencies } from '../lib/dependencies.ts';
import { getVersion } from '../lib/getVersion.ts';
import { computeNLSMetadataHash } from '../lib/nlsMetadata.ts';

const repoRoot = path.resolve(import.meta.dirname, '../..');
const destRoot = path.join(path.dirname(repoRoot), 'VSCode-win32-x64');
const appRoot = path.join(destRoot, 'resources', 'app');
const commit = getVersion(repoRoot) || 'phase8-release';
const quality = (product as { quality?: string }).quality || 'dev';
const version = quality && quality !== 'stable' ? `${packageJson.version}-${quality}` : packageJson.version;

function computeChecksum(filePath: string): string {
	const contents = fs.readFileSync(filePath);
	return crypto.createHash('sha256').update(contents).digest('base64').replace(/=+$/, '');
}

function copyDirFiltered(src: string, dest: string, skipDirNames: Set<string>): void {
	if (!fs.existsSync(src)) {
		return;
	}
	fs.mkdirSync(dest, { recursive: true });
	for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
		if (skipDirNames.has(entry.name)) {
			continue;
		}
		const s = path.join(src, entry.name);
		const d = path.join(dest, entry.name);
		if (entry.isDirectory()) {
			copyDirFiltered(s, d, skipDirNames);
		} else if (entry.isFile()) {
			fs.copyFileSync(s, d);
		}
	}
}

const isIncremental = process.argv.includes('--incremental') && fs.existsSync(path.join(destRoot, 'NEXUS.exe'));
console.log(`[stage-nexus-win32] Staging ${destRoot} (incremental=${isIncremental})...`);
if (!isIncremental && fs.existsSync(destRoot)) {
	fs.rmSync(destRoot, { recursive: true, force: true });
}
fs.mkdirSync(appRoot, { recursive: true });

// 1. Copy Electron runtime from .build/electron
if (!isIncremental) {
	const electronSrc = path.join(repoRoot, '.build', 'electron');
	const excludedRootFiles = new Set(['electron_proxy.exe', 'version', 'LICENSE']);
	for (const entry of fs.readdirSync(electronSrc, { withFileTypes: true })) {
		if (excludedRootFiles.has(entry.name)) {
			continue;
		}
		const srcPath = path.join(electronSrc, entry.name);
		const dstPath = path.join(destRoot, entry.name);
		if (entry.name === 'resources') {
			fs.mkdirSync(dstPath, { recursive: true });
			for (const resEntry of fs.readdirSync(srcPath, { withFileTypes: true })) {
				if (resEntry.name === 'default_app.asar') {
					continue;
				}
				fs.cpSync(path.join(srcPath, resEntry.name), path.join(dstPath, resEntry.name), { recursive: true, force: true });
			}
		} else {
			fs.cpSync(srcPath, dstPath, { recursive: true, force: true });
		}
	}
}

// 2. VisualElementsManifest.xml & bin scripts
const manifestRaw = fs.readFileSync(path.join(repoRoot, 'resources', 'win32', 'VisualElementsManifest.xml'), 'utf8');
fs.writeFileSync(
	path.join(destRoot, `${product.nameShort}.VisualElementsManifest.xml`),
	manifestRaw.replace(/@@VERSIONFOLDER@@/g, ''),
	'utf8'
);

const binDir = path.join(destRoot, 'bin');
fs.mkdirSync(binDir, { recursive: true });
const codeJsSrc = path.join(repoRoot, 'resources', 'win32', 'bin', 'code.js');
if (fs.existsSync(codeJsSrc)) {
	fs.copyFileSync(codeJsSrc, path.join(binDir, 'code.js'));
}
const cmdRaw = fs.readFileSync(path.join(repoRoot, 'resources', 'win32', 'bin', 'code.cmd'), 'utf8');
fs.writeFileSync(
	path.join(binDir, `${product.applicationName}.cmd`),
	cmdRaw.replace(/@@NAME@@/g, product.nameShort),
	'utf8'
);
const shRaw = fs.readFileSync(path.join(repoRoot, 'resources', 'win32', 'bin', 'code.sh'), 'utf8');
fs.writeFileSync(
	path.join(binDir, product.applicationName),
	shRaw
		.replace(/@@NAME@@/g, product.nameShort)
		.replace(/@@PRODNAME@@/g, product.nameLong)
		.replace(/@@VERSION@@/g, version)
		.replace(/@@COMMIT@@/g, commit)
		.replace(/@@APPNAME@@/g, product.applicationName)
		.replace(/@@SERVERDATAFOLDER@@/g, product.serverDataFolderName || '.vscode-remote')
		.replace(/@@QUALITY@@/g, quality),
	'utf8'
);

function patchUnpackedNodeModulesReferences(dir: string): void {
	for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			patchUnpackedNodeModulesReferences(fullPath);
		} else if (entry.isFile() && entry.name.endsWith('.js')) {
			const raw = fs.readFileSync(fullPath, 'utf8');
			if (raw.includes('node_modules.asar')) {
				const patched = raw
					.replaceAll('node_modules.asar.unpacked', 'node_modules')
					.replaceAll('node_modules.asar', 'node_modules');
				fs.writeFileSync(fullPath, patched, 'utf8');
			}
		}
	}
}

// 3. Copy bundled desktop client (out-vscode-min -> resources/app/out)
console.log('[stage-nexus-win32] Copying bundled client (out-vscode-min -> resources/app/out)...');
const outSrc = path.join(repoRoot, 'out-vscode-min');
const outDest = path.join(appRoot, 'out');
fs.cpSync(outSrc, outDest, { recursive: true, force: true });
patchUnpackedNodeModulesReferences(outDest);
const dtsDestDir = path.join(outDest, 'vscode-dts');
fs.mkdirSync(dtsDestDir, { recursive: true });
fs.copyFileSync(path.join(repoRoot, 'src', 'vscode-dts', 'vscode.d.ts'), path.join(dtsDestDir, 'vscode.d.ts'));

// 4. Copy built-in extensions (themes, language grammars)
console.log('[stage-nexus-win32] Copying built-in extensions...');
const extDest = path.join(appRoot, 'extensions');
fs.mkdirSync(extDest, { recursive: true });
const buildExtSrc = path.join(repoRoot, '.build', 'extensions');
if (fs.existsSync(buildExtSrc)) {
	fs.cpSync(buildExtSrc, extDest, { recursive: true, force: true });
}
const essentialBuiltinExts = [
	'theme-defaults',
	'theme-seti',
	'markdown-basics',
	'python',
	'javascript',
	'typescript-basics',
	'json',
	'html',
	'css',
	'powershell',
	'shellscript',
	'sql',
	'yaml',
	'xml'
];
for (const extName of essentialBuiltinExts) {
	const srcExt = path.join(repoRoot, 'extensions', extName);
	const dstExt = path.join(extDest, extName);
	if (fs.existsSync(srcExt) && !fs.existsSync(dstExt)) {
		copyDirFiltered(srcExt, dstExt, new Set(['node_modules', '.git', 'test']));
	}
}

// 5. Copy Win32 icons and license files into resources/app
const win32ResDest = path.join(appRoot, 'resources', 'win32');
fs.mkdirSync(win32ResDest, { recursive: true });
const win32ResSrc = path.join(repoRoot, 'resources', 'win32');
for (const entry of fs.readdirSync(win32ResSrc)) {
	if (entry.endsWith('.ico') || entry === 'code_70x70.png' || entry === 'code_150x150.png') {
		fs.copyFileSync(path.join(win32ResSrc, entry), path.join(win32ResDest, entry));
	}
}
for (const docFile of ['LICENSE.txt', 'ThirdPartyNotices.txt']) {
	const srcDoc = path.join(repoRoot, docFile);
	if (fs.existsSync(srcDoc)) {
		fs.copyFileSync(srcDoc, path.join(appRoot, docFile));
	}
}

// 6. Copy production node_modules into resources/app/node_modules
if (!isIncremental || !fs.existsSync(path.join(appRoot, 'node_modules', '@vscode', 'ripgrep-universal'))) {
	console.log('[stage-nexus-win32] Copying production node_modules...');
	const prodDeps = getProductionDependencies(repoRoot);
	const skipNodeModuleDirs = new Set(['.bin', 'test', 'tests', '.github', 'obj']);
	for (const dep of prodDeps) {
		const relFolder = path.relative(repoRoot, dep.folder);
		if (
			relFolder.includes('foundry-local-sdk') ||
			relFolder.includes('copilot-sdk-darwin') ||
			relFolder.includes('copilot-sdk-linux')
		) {
			continue;
		}
		const targetFolder = path.join(appRoot, relFolder);
		copyDirFiltered(dep.source, targetFolder, skipNodeModuleDirs);
	}
}

// 7. Write package.json, product.json, and inline package metadata into bootstrap entrypoints
console.log('[stage-nexus-win32] Writing package.json and product.json...');
const stagedPackageJson = {
	...packageJson,
	name: product.nameShort,
	version
};
const packageJsonStr = JSON.stringify(stagedPackageJson, null, 2);
fs.writeFileSync(path.join(appRoot, 'package.json'), packageJsonStr, 'utf8');

const checksumTargets = [
	'vs/base/parts/sandbox/electron-browser/preload.js',
	'vs/workbench/workbench.desktop.main.js',
	'vs/workbench/workbench.desktop.main.css',
	'vs/workbench/api/node/extensionHostProcess.js',
	'vs/code/electron-browser/workbench/workbench.html',
	'vs/code/electron-browser/workbench/workbench.js',
	'vs/sessions/sessions.desktop.main.js',
	'vs/sessions/sessions.desktop.main.css',
	'vs/sessions/electron-browser/sessions.html',
	'vs/sessions/electron-browser/sessions.js'
];
const checksums: Record<string, string> = {};
for (const rel of checksumTargets) {
	const full = path.join(outDest, rel);
	if (fs.existsSync(full)) {
		checksums[rel] = computeChecksum(full);
	}
}

const stagedProductJson = {
	...product,
	commit,
	nlsMetadataHash: computeNLSMetadataHash(outDest, commit),
	date: new Date().toISOString(),
	checksums,
	version
};
fs.writeFileSync(path.join(appRoot, 'product.json'), JSON.stringify(stagedProductJson, null, '\t'), 'utf8');

const packageMarker = 'BUILD_INSERT_PACKAGE_CONFIGURATION:"BUILD_INSERT_PACKAGE_CONFIGURATION"';
for (const entryJs of ['main.js', 'mainImpl.js', 'cli.js', 'bootstrap-fork.js']) {
	const entryPath = path.join(outDest, entryJs);
	if (fs.existsSync(entryPath)) {
		const raw = fs.readFileSync(entryPath, 'utf8');
		if (raw.includes(packageMarker)) {
			const inlined = raw.replace(packageMarker, JSON.stringify(stagedPackageJson).slice(1, -1));
			fs.writeFileSync(entryPath, inlined, 'utf8');
		}
	}
}

// 8. Bundle standalone NEXUS Python 3.14 FastAPI + SQLite FTS5 distribution
const backendDistSrc = path.join(repoRoot, '.build', 'nexus-backend-dist');
const backendDistDst = path.join(appRoot, 'nexus-backend-dist');
if (!fs.existsSync(backendDistSrc)) {
	throw new Error(`Missing standalone backend distribution at ${backendDistSrc}`);
}
if (!isIncremental || !fs.existsSync(path.join(backendDistDst, 'nexus-backend-engine.exe'))) {
	console.log('[stage-nexus-win32] Bundling nexus-backend-dist into resources/app/nexus-backend-dist...');
	fs.cpSync(backendDistSrc, backendDistDst, { recursive: true, force: true });
}

console.log(`[stage-nexus-win32] Successfully staged packaged application at ${destRoot}`);
