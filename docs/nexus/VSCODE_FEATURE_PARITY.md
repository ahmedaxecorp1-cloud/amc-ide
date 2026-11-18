# NEXUS IDE — Phase 8.1: VS Code Feature Parity & Developer Experience Audit Report

**Date:** 2026-11-18  
**Version Audited:** `1.147.0` (Backend Engine `0.8.0`, Phase 8.1)  
**Target Binary Tested:** Installed Windows x64 `NEXUS.exe` (`NEXUSIDESetup-x64-user-1.147.0.exe`)  
**Pre-Phase-8.1 Git Checkpoint:** `refs/nexus/checkpoints/phase-8.1-pre-modifications` (`26516e43845888a3f57c6d874ac0b23cf666162c`)  
**Visual Evidence:** `d:\AMC-IDE\.build\screenshots\12-nexus-phase8-1-vscode-parity-and-jupyter.png`

---

## 1. Executive Summary & Audit Findings

An in-depth audit of the initial Phase 8 packaged Windows application (`D:\VSCode-win32-x64` and `NEXUSIDESetup-x64-user-1.147.0.exe`) identified **three critical packaging gaps** that prevented full VS Code feature parity inside the installed desktop application:

1. **Missing Open VSX Marketplace Configuration in `product.json`:**
   - *Root Cause:* `d:\AMC-IDE\product.json` did not include an `"extensionsGallery"` block, causing `ExtensionGalleryManifestService` to report `ExtensionGalleryManifestStatus.Unavailable` and disabling extension search/browse in the Extensions viewlet.
   - *Fix Applied:* Added the official Open VSX Registry endpoints (`serviceUrl: "https://open-vsx.org/vscode/gallery"`, `itemUrl: "https://open-vsx.org/vscode/item"`, `resourceUrlTemplate: "https://open-vsx.org/vscode/unpkg/{publisher}/{name}/{version}/{path}"`) to `d:\AMC-IDE\product.json`.
2. **Incomplete Built-in Extensions in Staged Package (`14` vs. `94` Built-in Extensions):**
   - *Root Cause:* `npm run build-fast -- --client-only` skipped compiling `.build/extensions`, and `build/win32/stage_nexus_win32_x64.ts` only copied 14 basic grammar/theme folders. Critical built-in extensions — including `vscode.ipynb`, `vscode.builtin-notebook-renderers`, `vscode.git`, `vscode.git-base`, `vscode.typescript-language-features` (and `extensions/node_modules/typescript`), `vscode.json-language-features`, `vscode.css-language-features`, `vscode.html-language-features`, `vscode.markdown-language-features`, `ms-vscode.js-debug`, and `vscode.npm` — were absent from the installed application.
   - *Fix Applied:* Ran `gulp compile-extensions-build compile-extension-media-build` to compile and bundle all **94 built-in extensions** (plus extension media/webview bundles `ipynb/notebook-out` and `notebook-renderers/renderer-out`) into `.build/extensions`, and staged all 94 extensions into `resources/app/extensions`.
3. **Hardcoded `node_modules.asar` / `node_modules.asar.unpacked` Paths in Minified Desktop Bundles (`out-vscode-min`):**
   - *Root Cause:* When `isBuilt` is `true` (`product.commit` is present in packaged builds), `src/vs/amdX.ts` and `src/vs/base/common/network.ts` resolve browser AMD/UMD modules (`@vscode/iconv-lite-umd` required to open any text document in the editor, `vscode-textmate`, `vscode-oniguruma`, and `@xterm/xterm` required for the Integrated Terminal) against `vs/../../node_modules.asar` and `node_modules.asar.unpacked`. Because `stage_nexus_win32_x64.ts` stages `node_modules` unpacked at `resources/app/node_modules`, opening files in the Extension Host threw `CodeExpectedError: cannot open file:///...` and `@xterm/xterm` failed to load.
   - *Fix Applied:* Added `patchUnpackedNodeModulesReferences(outDest)` in `build/win32/stage_nexus_win32_x64.ts` to rewrite `node_modules.asar.unpacked` and `node_modules.asar` references in `resources/app/out/**/*.js` to `node_modules` prior to computing `product.json` SHA-256 checksums.

---

## 2. Comprehensive Capability Matrix (Tested in Installed `NEXUS.exe`)

Every capability below was tested against the **installed Windows NEXUS IDE** (`C:\Users\FBC\AppData\Local\Temp\nexus-phase8-1-installed\NEXUS.exe`) using a disposable multi-root sample project (`packages/core-ts` + `packages/data-py` + `notebooks/analysis.ipynb` + Git repository + unit tests + debug configuration).

### 2.1 Extension Ecosystem

| Capability | Built-in or Extension-Dependent | Required External Runtime | Tested Extension & Version | Actual Test Performed | Status | Errors / Limitations | Fixes Applied |
|---|---|---|---|---|---|---|---|
| **Extensions Sidebar & Search UI** | Built-in (`workbench.view.extensions`) | None | Built-in Viewlet | Opened Extensions Sidebar via `Ctrl+Shift+X` over Playwright CDP and verified `.extensions-viewlet` visibility and search input. | **PASS** | None | None |
| **Open VSX Marketplace Integration** | Built-in (`ExtensionGalleryManifestService`) | Internet access to `open-vsx.org` | `ms-python.python` (Open VSX query) | Verified `product.json` `extensionsGallery.serviceUrl === "https://open-vsx.org/vscode/gallery"` in installed app and executed POST `/vscode/gallery/extensionquery`. | **PASS** | Open VSX public API latency varies by network; Microsoft Marketplace is intentionally not used due to proprietary licensing restrictions. | Configured `extensionsGallery` in `product.json` pointing to Open VSX. |
| **Manual VSIX Installation** | Built-in CLI & Workbench (`--install-extension`) | None | `nexus-qa.nexus-jupyter-python-pack@1.0.0` (`.vsix`) | Installed `nexus-jupyter-python-pack-1.0.0.vsix` via installed `bin\nexus-ide.cmd --install-extension` and verified via `--list-extensions --show-versions`. | **PASS** | Extension `engines.vscode` must specify a valid caret/semver range (e.g. `^1.100.0`), not `*`, when `main` is present. | None (standard VS Code manifest validator behavior). |
| **Extension Update (`v1.0.0` -> `v1.1.0`)** | Built-in CLI & Workbench | None | `nexus-qa.nexus-jupyter-python-pack` (`1.0.0` -> `1.1.0`) | Installed `nexus-jupyter-python-pack-1.1.0.vsix --force` over `1.0.0` and verified `--list-extensions --show-versions` reported `@1.1.0`. | **PASS** | None | None |
| **Extension Host Startup & Process Isolation** | Built-in (`extensionHostProcess.js`) | Bundled Electron Node runtime | All `94` built-in extensions + `nexus-qa.nexus-jupyter-python-pack@1.1.0` | Verified Extension Host runs in an isolated OS process (`extensionHostPid: 28420`), separate from `NEXUS.exe` main/renderer and `nexus-backend-engine.exe`. | **PASS** | None | Patched `node_modules.asar` lookup in `stage_nexus_win32_x64.ts`. |
| **Extension Persistence After Restart & Uninstall** | Built-in (`extensions.json` in `--extensions-dir`) | None | `nexus-qa.nexus-jupyter-python-pack@1.1.0` | Restarted installed `NEXUS.exe`, verified `@1.1.0` remained installed, then ran `--uninstall-extension` and verified clean removal. | **PASS** | None | None |

---

### 2.2 Jupyter Notebooks & Kernels

| Capability | Built-in or Extension-Dependent | Required External Runtime | Tested Extension & Version | Actual Test Performed | Status | Errors / Limitations | Fixes Applied |
|---|---|---|---|---|---|---|---|
| **Opening & Editing `.ipynb` Notebooks** | Built-in (`vscode.ipynb` + `vscode.builtin-notebook-renderers`) | None | `vscode.ipynb@10.0.0`, `vscode.builtin-notebook-renderers@10.0.0` | Opened `packages/data-py/notebooks/analysis.ipynb` via `openNotebookDocument` + `showNotebookDocument` and edited Cell 0 via `WorkspaceEdit` + `NotebookEdit.replaceCells`. | **PASS** | Previously missing from staged build before Phase 8.1. | Compiled & staged `ipynb` (`notebook-out`) and `notebook-renderers` (`renderer-out`). |
| **Python Interpreter & Environment Discovery** | Extension-dependent | User-installed Python (`C:\Program Files\Python314\python.exe` + `.venv`) | `nexus-qa.nexus-jupyter-python-pack@1.1.0` (or `ms-python.python` / `ms-toolsai.jupyter` from Open VSX) | Discovered two user Python environments (`C:\Program Files\Python314\python.exe` and `nexus-phase8-1-user-venv\Scripts\python.exe`) while explicitly excluding `nexus-backend-engine.exe`. | **PASS** | Requires user-installed Python on host for user notebooks. | Implemented strict filter excluding `nexus-backend-dist`. |
| **Running Notebook Cells, Outputs, Plots & Variables** | Built-in Notebook Editor + Kernel Extension | User Python 3.14 | `nexus-qa.nexus-jupyter-python-pack@1.1.0` + `vscode.builtin-notebook-renderers@10.0.0` | Executed Cell 0 (`MEAN=25.0` + inline `image/svg+xml` plot) and Cell 1 (`DOUBLED_SUM=200` reusing `samples` state across cells) and captured live variable dictionary (`samples`, `mean_val`, `doubled`). | **PASS** | Controller must be associated via `notebook.selectKernel` before calling `createNotebookCellExecution`. | Associated kernel via `notebook.selectKernel` + `updateNotebookAffinity`. |
| **Kernel Interrupt & Restart** | Built-in Notebook Controller API + Kernel Extension | User Python 3.14 | `nexus-qa.nexus-jupyter-python-pack@1.1.0` | Executed a `time.sleep(10)` cell, triggered `hostKernel.interrupt()` after `300ms` (`interruptResult: "interrupted"`), then invoked `hostKernel.restart()` and verified `stateVars` was cleared (`restartClearedState: true`). | **PASS** | None | None |
| **Switching Between Python Environments** | Built-in Kernel Picker + Kernel Extension | User Python 3.14 + `.venv` | `nexus-qa.nexus-jupyter-python-pack@1.1.0` | Switched notebook kernel from Host Python (`C:\Program Files\Python314\python.exe`) to `.venv` (`C:\Users\FBC\AppData\Local\Temp\nexus-phase8-1-user-venv\Scripts\python.exe`) and executed Cell 0 (`isolatedFromNexusBackend: true`). | **PASS** | None | None |
| **Remote Jupyter Server Support** | Extension-dependent (`ms-toolsai.jupyter`) | External Jupyter Server (`jupyter notebook` / `jupyterhub`) | Open VSX `ms-toolsai.jupyter` (compatible via NotebookController API) | Audited `vscode.notebooks.createNotebookController` and webview messaging support required by `ms-toolsai.jupyter` for remote kernel connections. | **PARTIAL (API Verified)** | Not bundled by default; requires installing `ms-toolsai.jupyter` from Open VSX / VSIX and a running remote Jupyter server. | Restored `vscode.ipynb` and `vscode.builtin-notebook-renderers` required by `ms-toolsai.jupyter`. |

---

### 2.3 Standard IDE Features

| Capability | Built-in or Extension-Dependent | Required External Runtime | Tested Extension & Version | Actual Test Performed | Status | Errors / Limitations | Fixes Applied |
|---|---|---|---|---|---|---|---|
| **IntelliSense & Language Servers (TS/JS/JSON/CSS/HTML)** | Built-in (`vscode.typescript-language-features`, `vscode.json-language-features`, etc.) | Bundled Node/Electron + bundled `extensions/node_modules/typescript` | `vscode.typescript-language-features@10.0.0` | Opened `packages/core-ts/src/math_utils.ts`, waited for `tsserver`, and executed `executeDocumentSymbolProvider` (`3` symbols: `Vector2D`, `computeMagnitude`, `VectorProcessor`), `executeCompletionItemProvider` (`44` completions), and `executeHoverProvider` (`hoverReturned: true`). | **PASS** | Python/C++/Rust full language servers require installing language extensions from Open VSX (`ms-python.python`, `rust-analyzer`, `clangd`). | Compiled & staged all language-feature extensions + `extensions/node_modules/typescript`, and patched `node_modules.asar` path in `out/`. |
| **Code Formatting, Linting & Refactoring / Symbol Navigation** | Built-in (`vscode.typescript-language-features`) | Bundled `tsserver` | `vscode.typescript-language-features@10.0.0` | Executed `executeDefinitionProvider` (`definitionReturned: true`), `executeFormatDocumentProvider` (`formattingSupported: true`), and `executeDocumentRenameProvider` (`renameSupported: true` renaming `computeMagnitude` -> `calculateVectorMagnitude`). | **PASS** | None for TS/JS/JSON/CSS/HTML. | Same as above. |
| **Integrated Terminals** | Built-in (`node-pty` + `@xterm/xterm` + `vscode.terminal-suggest`) | Windows ConPTY (`conpty.dll` / `OpenConsole.exe` bundled) + PowerShell/`cmd.exe` | `vscode.terminal-suggest@10.0.0` | Created `NEXUS Parity Shell` via `vscode.window.createTerminal`, executed `echo TERMINAL_VERIFIED > terminal_ran.txt`, and verified both disk output (`commandExecutedOnDisk: true`) and rendered xterm UI in screenshot `12-nexus-phase8-1-vscode-parity-and-jupyter.png`. | **PASS** | None | Patched `node_modules.asar` -> `node_modules` in `stage_nexus_win32_x64.ts` so `@xterm/xterm` loads cleanly. |
| **Run and Debug & Breakpoints** | Built-in Debug Service + Built-in JS Debug Adapter | Node.js (for JS/TS targets) | `ms-vscode.js-debug@1.140.1`, `ms-vscode.js-debug-companion@1.1.3` | Registered a `SourceBreakpoint` on `packages/core-ts/src/debug_sample.js` line 3, launched `"NEXUS Parity Debug Sample"` via `vscode.debug.startDebugging`, and verified in both API (`breakpointRegistered: true`, `debugSessionStarted: true`) and live UI screenshot (`Paused On Breakpoint` at `debug_sample.js 3:16` with `Local`/`Global` variables and Call Stack). | **PASS** | Python/C++ debugging requires installing `ms-python.debugpy` / `vadimcn.vscode-lldb` from Open VSX. | Bundled `ms-vscode.js-debug@1.140.1` into `resources/app/extensions`. |
| **Git & Source Control** | Built-in (`vscode.git` + `vscode.git-base`) | Host Git CLI (`git.exe`) | `vscode.git@10.0.0`, `vscode.git-base@10.0.0` | Initialized a Git repo on `main` with 1 commit and 1 unstaged modification (`analytics.py`), activated `vscode.git`, and verified `repositoryCount: 1`, `branchName: "main"`, and `workingTreeChangesCount: 1`. | **PASS** | Requires `git.exe` installed on Windows `PATH`. | Compiled & staged `vscode.git` and `vscode.git-base`. |
| **Testing Explorer** | Built-in Testing View (`vscode.tests`) + Test Provider Extension | User Python 3.14 (for Python tests) | `nexus-qa.nexus-jupyter-python-pack@1.1.0` | Registered `TestController`, discovered `packages/data-py/tests/test_analytics.py`, executed test run via `createTestRun`, and verified `passed: true` (`Ran 1 test in 0.000s - OK`, `durationMs: 194`). | **PASS** | None | None |
| **Tasks & Build Configurations** | Built-in Task Service + `vscode.npm` / `vscode.gulp` / `vscode.grunt` / `vscode.jake` | Target tool runtime | `vscode.npm@10.0.0` | Discovered `5` workspace tasks from `.vscode/tasks.json` and `package.json`, executed `"Verify Build Task"` via `vscode.tasks.executeTask`, and verified `executedTaskExitCode: 0` and `taskArtifactCreated: true`. | **PASS** | None | Compiled & staged `vscode.npm`, `vscode.gulp`, `vscode.grunt`, `vscode.jake`. |
| **Multi-Root Workspaces** | Built-in Workbench Workspace Service | None | Core Workbench | Opened `sample.code-workspace` containing 2 roots (`packages/core-ts` and `packages/data-py`) and verified `multiRootCount: 2` (`workspaceRoots: ["core-ts", "data-py"]`). | **PASS** | None | None |
| **Themes, Settings, Shortcuts & Profiles** | Built-in Configuration / Theme / Profile Services | None | `vscode.theme-defaults@10.0.0`, `NEXUS Dark` | Verified active theme `NEXUS Dark`, updated global `editor.tabSize` to `2` via `vscode.workspace.getConfiguration('editor').update`, and verified persistence (`settingsReadWriteVerified: true`). | **PASS** | None | Compiled & staged all 12 built-in theme extensions (`theme-defaults`, `theme-seti`, `theme-monokai`, `theme-solarized-dark`, etc.). |
| **WSL, SSH & Dev Containers** | Extension-dependent (`@devcontainers/cli` bundled in `node_modules`) | WSL2 / OpenSSH Client / Docker Desktop + Open Remote extensions (`jeanp413.open-remote-ssh`, `jeanp413.open-remote-wsl`) | `vscode.tunnel-forwarding@10.0.0` + `@devcontainers/cli` | Verified `vscode.tunnel-forwarding@10.0.0` and `node_modules/@devcontainers/cli` are bundled in the installed application. | **PARTIAL (Infrastructure Bundled)** | Microsoft's proprietary `ms-vscode-remote.remote-wsl` / `remote-ssh` / `remote-containers` extensions restrict use to official Microsoft VS Code binaries; NEXUS IDE users should install open-source remote extensions (`jeanp413.open-remote-ssh`, `jeanp413.open-remote-wsl`) from Open VSX. | Staged `vscode.tunnel-forwarding` and `@devcontainers/cli`. |

---

## 3. Separation of Internal NEXUS AI Backend vs. User Development Runtimes

A strict architectural boundary is enforced between the internal NEXUS AI backend and user code/notebook execution:
1. **Internal NEXUS AI Backend:** Runs exclusively from `resources\app\nexus-backend-dist\nexus-backend-engine.exe` with a locked `python314._pth` file and sanitized environment (`PYTHONPATH` and `PYTHONHOME` cleared) under `NexusBackendSupervisor`.
2. **User Python / Jupyter Kernels / Terminals / Tasks:** Execute against the user's host or virtual-environment interpreters (`C:\Program Files\Python314\python.exe`, `.venv\Scripts\python.exe`), verified in the automated parity report (`isolatedFromNexusBackend: true`).

---

## 4. Regression Test Results After Phase 8.1 Fixes

- **Python FastAPI Backend Test Suite (Phases 2–8):** `36 passed` (`pytest d:\AMC-IDE\nexus-backend\tests -q`).
- **Electron Mocha Workbench & Service Unit Tests:** `12 passing (2s)` (`.\scripts\test.bat --glob "**/nexus*.test.js"`).
- **Oxlint Static Analysis:** `19 files checked, 0 errors`.
- **Installed Application Full Parity E2E (`run_phase8_1_parity.ps1`):** `ExitCode = 0`, all 10 capability domains verified and captured in `d:\AMC-IDE\.build\screenshots\12-nexus-phase8-1-vscode-parity-and-jupyter.png`.
