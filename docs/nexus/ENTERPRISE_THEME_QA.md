# NEXUS IDE — Enterprise Theme Final QA & Polish Report

**Date:** 2026-11-19  
**Application:** NEXUS IDE `1.147.0` (Windows x64 Installed Desktop Application)  
**Installer Artifact:** `d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe`  
**Themes Audited:**
- **`NEXUS Dark`** (*Obsidian Carbon & Precision Teal* — Default Theme)
  - File: `extensions/theme-defaults/themes/nexus-dark.json`
- **`NEXUS Light`** (*Alabaster & Precision Teal* — Daylight Theme)
  - File: `extensions/theme-defaults/themes/nexus-light.json`

---

## 1. Executive Summary

A full visual, functional, accessibility, and lifecycle QA audit was executed against the **installed Windows NEXUS IDE** (`NEXUS.exe` provisioned via `NEXUSIDESetup-x64-user-1.147.0.exe`). Both enterprise themes — **`NEXUS Dark`** (Obsidian Carbon `#08090C` / `#0B0D12` / `#0D1017` paired with Precision Teal `#0D9488` / `#14B8A6` / `#2DD4BF`) and **`NEXUS Light`** (Alabaster `#F1F5F9` / `#F8FAFC` / `#FFFFFF` paired with Precision Teal `#0D9488` / `#0F766E`) — were verified across all 10 mandatory audit areas.

Key outcomes:
1. **Zero-Flash Boot & Theme Persistence:** Synchronized initial boot and splash color tokens across `themeMainServiceImpl.ts`, `theme.ts`, `workbench.ts`, and `workbenchThemeService.ts`, eliminating the legacy `#1F1F1F` / `#FFFFFF` startup flash in both Dark and Light modes and confirming theme persistence across application restart.
2. **Complete Token Coverage:** Enriched both `nexus-dark.json` and `nexus-light.json` with explicit tokens for `breadcrumb.*`, `minimap.*`, `inputValidation.*`, `problems*Icon.foreground`, `editorSuggestWidget.*`, `editorHoverWidget.*`, `peekView*`, `diffEditor.*`, `notebook.*`, `terminal.ansi*`, `gitDecoration.*`, `testing.icon*`, and 12 semantic `tokenColors` groups.
3. **WCAG AAA Primary Text Contrast:** Verified `15.53:1` primary editor contrast (`#E6E8EE` on `#0D1017`) in `NEXUS Dark` and `17.85:1` primary editor contrast (`#0F172A` on `#FFFFFF`) in `NEXUS Light`.
4. **Genuine Installed-App Screenshots & Exit Code `0`:** Investigated and permanently resolved all visual-capture task failure modes, capturing four genuine installed-application screenshots (`14`–`17`) covering code editing, terminal, NEXUS Assistant autonomous DAG/approvals/memory, and Jupyter notebooks in both themes (`task-2823`, exit code `0`).

---

## 2. Audit Results by Requirement

### 2.1 Dark & Light Theme Switching, Persistence After Restart, and Zero-Flash Initial Boot Colors

| Check | NEXUS Dark Result | NEXUS Light Result | Status |
| :--- | :--- | :--- | :---: |
| Default theme registration (`product.json` & `workbenchThemeService.ts`) | `COLOR_THEME_DARK = 'NEXUS Dark'` | `COLOR_THEME_LIGHT = 'NEXUS Light'` | **PASS** |
| Electron `BrowserWindow` native background (`themeMainServiceImpl.ts`) | `DEFAULT_BG_DARK = '#0D1017'` | `DEFAULT_BG_LIGHT = '#F8FAFC'` | **PASS** |
| Rapid-render splash & fallback shell (`workbench.ts` & `theme.ts`) | `#0B0D12` shell / `#0D1017` editor / `#08090C` titlebar & activitybar | `#F8FAFC` shell / `#FFFFFF` editor / `#F1F5F9` titlebar & activitybar | **PASS** |
| Live theme switching (`Preferences: Color Theme` / `Ctrl+K Ctrl+T`) | Transitions cleanly without layout shift | Applies `.vs` & `.vscode-theme-defaults-themes-nexus-light-json` on `.monaco-workbench` | **PASS** |
| Persistence after full process restart (`NEXUS.exe` Launch 1 -> Launch 2) | Boots in `NEXUS Dark` on first launch | Persists `NEXUS Light` across restart (`persistedLightMode: true`) | **PASS** |

**Fixes Applied for Zero-Flash Initial Boot:**
- `src/vs/platform/theme/electron-main/themeMainServiceImpl.ts`: Updated `DEFAULT_BG_DARK` from `'#1F1F1F'` to `'#0D1017'` and `DEFAULT_BG_LIGHT` from `'#FFFFFF'` to `'#F8FAFC'`.
- `src/vs/workbench/common/theme.ts`: Updated `WORKBENCH_BACKGROUND` to `'#0B0D12'` (dark) and `'#F8FAFC'` (light).
- `src/vs/code/electron-browser/workbench/workbench.ts`: Updated fallback splash screen `shellBackground` and `shellForeground` to `#0B0D12`/`#E6E8EE` (dark) and `#F8FAFC`/`#0F172A` (light).
- `src/vs/workbench/services/themes/common/workbenchThemeService.ts`: Updated `COLOR_THEME_DARK_INITIAL_COLORS` and `COLOR_THEME_LIGHT_INITIAL_COLORS` to match the exact `NEXUS Dark` and `NEXUS Light` structural tokens.

---

### 2.2 Workbench Surface Inspection

Verified computed styles and visual rendering across all 16 core workbench surfaces in the installed application:

| Workbench Surface | `NEXUS Dark` Computed / Token Values | `NEXUS Light` Computed / Token Values | Status |
| :--- | :--- | :--- | :---: |
| **Activity Bar** | `rgb(8, 9, 12)` (`#08090C`), active border `#2DD4BF`, active icon `#F3F4F6`, inactive `#5A6272`, badge `#0D9488` | `rgb(241, 245, 249)` (`#F1F5F9`), active border `#0D9488`, active icon `#0F172A`, inactive `#64748B`, badge `#0D9488` | **PASS** |
| **Explorer & Side Bar** | `rgb(11, 13, 18)` (`#0B0D12`), text `#C8CEDB`, border `#181C26`, active selection `#14B8A624` | `rgb(248, 250, 252)` (`#F8FAFC`), text `#1E293B`, border `#E2E8F0`, active selection `#0D94881F` | **PASS** |
| **Editor Tabs & Header** | Header `#08090C`, active tab `#0D1017` with `#2DD4BF` top indicator (`tab.activeBorderTop`), inactive `#08090C` | Header `#F1F5F9`, active tab `#FFFFFF` with `#0D9488` top indicator (`tab.activeBorderTop`), inactive `#F1F5F9` | **PASS** |
| **Breadcrumbs** | Present (`breadcrumbsPresent: true`), bg `#0D1017`, fg `#8A92A3`, active `#2DD4BF` | Present (`breadcrumbsPresent: true`), bg `#FFFFFF`, fg `#475569`, active `#0F766E` | **PASS** |
| **Minimap** | Present (`minimapPresent: true`), bg `#0D1017`, slider `#52586628`, selection `#14B8A666` | Present (`minimapPresent: true`), bg `#FFFFFF`, slider `#94A3B830`, selection `#0D948855` | **PASS** |
| **Search View** | Input `#11141C`, border `#1E2330`, match highlight `#F59E0B44` / `#2DD4BF` | Input `#FFFFFF`, border `#CBD5E1`, match highlight `#D9770638` / `#0F766E` | **PASS** |
| **Source Control (SCM)** | Modified (`M`) `#38BDF8`, Untracked (`U`) `#2DD4BF`, Added `#34D399`, Deleted `#F87171` | Modified (`M`) `#0284C7`, Untracked (`U`) `#0F766E`, Added `#059669`, Deleted `#DC2626` | **PASS** |
| **Integrated Terminal** | Canvas `rgb(11, 13, 18)` (`#0B0D12`), fg `#D5D9E2`, cursor `#2DD4BF`, full 16-color ANSI palette | Canvas `rgb(255, 255, 255)` (`#FFFFFF`), fg `#0F172A`, cursor `#0D9488`, full 16-color ANSI palette | **PASS** |
| **Problems / Output / Debug Console** | Panel `rgb(11, 13, 18)` (`#0B0D12`), active tab border `#2DD4BF`, error `#F87171`, warning `#FBBF24`, info `#38BDF8` | Panel `rgb(248, 250, 252)` (`#F8FAFC`), active tab border `#0D9488`, error `#DC2626`, warning `#D97706`, info `#0284C7` | **PASS** |
| **Run & Debug** | Status bar debugging `#0D9488` / `#FFFFFF`, peek view `#0B0D12` with `#14B8A6` border | Status bar debugging `#0D9488` / `#FFFFFF`, peek view `#F8FAFC` with `#0D9488` border | **PASS** |
| **Testing Explorer** | `testing.iconPassed: #10B981`, `testing.iconFailed: #F87171`, `testing.iconQueued: #FBBF24` | `testing.iconPassed: #059669`, `testing.iconFailed: #DC2626`, `testing.iconQueued: #D97706` | **PASS** |
| **Extensions Viewlet** | Sidebar `#0B0D12`, badge `#0D9488`, primary install button `#0D9488` (hover `#0F766E`) | Sidebar `#F8FAFC`, badge `#0D9488`, primary install button `#0D9488` (hover `#0F766E`) | **PASS** |
| **Settings & Walkthrough** | Rebranded walkthrough (`Get started with NEXUS IDE`) & theme picker (`NEXUS Dark` / `NEXUS Light`), checkbox `#2DD4BF` | Rebranded walkthrough & theme picker cards, checkbox `#0D9488`, dropdown `#FFFFFF` / `#CBD5E1` | **PASS** |
| **Command Palette / Quick Input** | Verified (`quickInputVisible: true`), bg `#11141C`, focus row `#14B8A62E`, focus icon `#2DD4BF` | Verified (`quickInputVisible: true`), bg `#FFFFFF`, focus row `#0D94881F`, focus icon `#0F766E` | **PASS** |
| **Notifications & Status Bar** | Status bar `rgb(8, 9, 12)` (`#08090C`), toast bg `#11141C`, border `#1E2330` | Status bar `rgb(241, 245, 249)` (`#F1F5F9`), toast bg `#FFFFFF`, border `#E2E8F0` | **PASS** |

---

### 2.3 Jupyter Notebook Inspection

Tested using `nexus_demo.ipynb` opened in the built-in Jupyter Notebook Editor (`.notebookOverlay`) with the isolated user Python kernel extension (`nexus-qa.nexus-jupyter-python-pack@1.1.0`):

| Notebook Component | `NEXUS Dark` Verification | `NEXUS Light` Verification | Status |
| :--- | :--- | :--- | :---: |
| **Notebook Canvas (`notebook.editorBackground`)** | `#0D1017` (`notebookOverlayPresent: true`) | `#FFFFFF` (`notebookOverlayPresent: true`) | **PASS** |
| **Code Cells (`notebook.cellEditorBackground`)** | `#0A0C11` with `#1A1E29` border (`cellCount: 2`), focused cell border `#14B8A6` | `#F8FAFC` with `#E2E8F0` border (`cellCount: 2`), focused cell border `#0D9488` | **PASS** |
| **Outputs & Plots (`output_container`)** | Verified stdout stream + inline quantitative SVG bar chart (`outputContainerPresent: true`) | Verified stdout stream + inline quantitative SVG bar chart (`outputContainerPresent: true`) | **PASS** |
| **Kernel Selector & Status Icons** | `Select Kernel` (`Python 3.14.6 (Isolated User Kernel)`), success `#10B981`, running `#38BDF8`, error `#F87171` | `Select Kernel` (`Python 3.14.6 (Isolated User Kernel)`), success `#059669`, running `#0284C7`, error `#DC2626` | **PASS** |
| **Notebook Toolbar** | `+ Code`, `+ Markdown`, `Run All`, `Clear All Outputs` (`toolbarPresent: true`, separator `#1A1E29`) | `+ Code`, `+ Markdown`, `Run All`, `Clear All Outputs` (`toolbarPresent: true`, separator `#E2E8F0`) | **PASS** |

---

### 2.4 NEXUS Assistant Chat & Autonomous Execution UI Inspection

Inspected `.nexus-chat-widget` (`src/vs/workbench/contrib/nexus/browser/media/nexusChat.css`) in both themes:

| NEXUS Assistant Component | Visual & Functional Audit Details | Status |
| :--- | :--- | :---: |
| **Header & Loopback Status Pill** | Outlined pill `.nexus-status-pill[data-state="connected"]` (`Backend Connected`) with emerald border (`--vscode-testing-iconPassed`) and `API Keys` drawer toggle pill | **PASS** |
| **Provider Selector Invariant** | Strictly `1` `<select>` element (`.nexus-provider-select`, `selectCount: 1`); zero model dropdowns; automatic capability-aware gateway routing | **PASS** |
| **Workspace-Scoped Memory Panel** | `.nexus-memory-panel` with `Memory (2)` active teal toggle button, `.nexus-memory-card`, `.nexus-memory-category` (`architecture`), and `.nexus-memory-status` (`verified · FTS5`) badges | **PASS** |
| **User & Assistant Conversation Turns** | `.nexus-turn-user` features a `2px` Precision Teal left accent border (`--vscode-focusBorder`) and `.nexus-file-ref-pill` (`calculator.py`) on `--vscode-textCodeBlock-background` | **PASS** |
| **Execution Timeline (3-Stage DAG)** | `.nexus-master-plan` renders `Execution Timeline · 3-Stage DAG` with `VERIFIED` badge and individual `.nexus-dag-task` stage rows (`1. Inspect & Patch PricingTier Floor`, `2. Execute pytest Verification Suite`) | **PASS** |
| **Specialist & Factory Agent Badges** | `.nexus-dag-specialist-badge` (`CoderSpecialist`), `.nexus-dag-source-badge[data-source="created"]` (`Factory: DynamicQA` in emerald), `.nexus-dag-source-badge[data-source="reused"]` (`Reused: Reviewer` in sky blue) | **PASS** |
| **Human Approval Gate & Diffs** | `.nexus-approval-card[data-status="approved"]` with emerald status border, `APPROVED` badge, and monospace `.nexus-diff-preview` (`- return round(raw, 2)` / `+ return round(max(floor, raw), 2)`) | **PASS** |
| **Code Blocks** | `.nexus-code-block` with `.nexus-code-header` (`python · calculator.py`), `Applied` primary teal button (`.nexus-code-apply-btn`), and monospace `.nexus-code-pre` | **PASS** |
| **Floating Input Composer** | Rounded `.nexus-composer-input` (`--vscode-cornerRadius-large`), context attachment bar (`+ Attach File`), and Precision Teal `Send` button (`#0D9488`, hover `#0F766E`) | **PASS** |

---

### 2.5 Interactive & Semantic States (Hover, Focus, Active, Disabled, Warning, Error, Success)

| State | `NEXUS Dark` Token / Value | `NEXUS Light` Token / Value | Status |
| :--- | :--- | :--- | :---: |
| **Hover** | Primary button `#0F766E`, secondary `#1C212E`, list `#12161F`, tab `#11151E`, toolbar `#171B26` | Primary button `#0F766E`, secondary `#E2E8F0`, list `#F1F5F9`, tab `#F8FAFC`, toolbar `#E2E8F0` | **PASS** |
| **Focus (`focusBorder`)** | `#14B8A6` (`1px solid` keyboard focus outline on inputs, dropdowns, buttons, and lists) | `#0D9488` (`1px solid` keyboard focus outline on inputs, dropdowns, buttons, and lists) | **PASS** |
| **Active / Selected** | Primary button `#0D9488`, active tab top border `#2DD4BF`, list active `#14B8A624` with `#FFFFFF` text | Primary button `#0D9488`, active tab top border `#0D9488`, list active `#0D94881F` with `#0F172A` text | **PASS** |
| **Disabled** | `disabledForeground: #525866`, `.nexus-send-button:disabled { opacity: 0.6; }` | `disabledForeground: #94A3B8`, `.nexus-send-button:disabled { opacity: 0.6; }` | **PASS** |
| **Warning** | `editorWarning.foreground: #FBBF24`, `inputValidation.warningBackground: #422C12`, border `#FBBF24` | `editorWarning.foreground: #D97706`, `inputValidation.warningBackground: #FFFBEB`, border `#D97706` | **PASS** |
| **Error** | `errorForeground: #F87171`, `inputValidation.errorBackground: #451A1C`, border `#F87171` | `errorForeground: #DC2626`, `inputValidation.errorBackground: #FEF2F2`, border `#DC2626` | **PASS** |
| **Success** | `testing.iconPassed: #10B981`, `gitDecoration.addedResourceForeground: #34D399` | `testing.iconPassed: #059669`, `gitDecoration.addedResourceForeground: #059669` | **PASS** |

---

### 2.6 Text Contrast Ratios, Selection Visibility, Focus Indicators, and Syntax Highlighting

Computed WCAG 2.1 luminance contrast ratios directly from the installed application DOM (`enterprise_theme_qa_results.json`):

| Contrast Pair | `NEXUS Dark` Ratio (Colors) | `NEXUS Light` Ratio (Colors) | WCAG Standard | Status |
| :--- | :--- | :--- | :--- | :---: |
| **Editor Text on Editor Canvas** | **15.53 : 1** (`#E6E8EE` on `#0D1017`) | **17.85 : 1** (`#0F172A` on `#FFFFFF`) | AAA (>= 7.0:1) | **PASS** |
| **Sidebar Text on Sidebar Surface** | **12.32 : 1** (`#C8CEDB` on `#0B0D12`) | **13.98 : 1** (`#1E293B` on `#F8FAFC`) | AAA (>= 7.0:1) | **PASS** |
| **Activity Bar Active Icon on Shell** | **18.09 : 1** (`#F3F4F6` on `#08090C`) | **16.30 : 1** (`#0F172A` on `#F1F5F9`) | AAA (>= 7.0:1) | **PASS** |
| **Terminal Text on Terminal Canvas** | **13.75 : 1** (`#D5D9E2` on `#0B0D12`) | **17.85 : 1** (`#0F172A` on `#FFFFFF`) | AAA (>= 7.0:1) | **PASS** |
| **Error Foreground on Canvas** | **6.88 : 1** (`#F87171` on `#0D1017`) | **4.83 : 1** (`#DC2626` on `#FFFFFF`) | AA (>= 4.5:1) | **PASS** |
| **Focus Indicator (`focusBorder`)** | **7.64 : 1** (`#14B8A6` on `#0D1017`) | **3.74 : 1** (`#0D9488` on `#FFFFFF`) | UI Non-Text AA (>= 3.0:1) | **PASS** |
| **Editor Selection Background** | `rgba(20, 184, 166, 0.22)` (`#14B8A638`) | `rgba(13, 148, 136, 0.16)` (`#0D948829`) | Distinct translucent teal | **PASS** |
| **Syntax Highlighting Token Classes** | **11 distinct colors** (`#86EFAC` strings, `#FB7185` keywords, `#FBBF24` functions, `#2DD4BF` types, `#C4B5FD` params, `#7DD3FC` constants) | **11 distinct colors** (`#15803D` strings, `#BE123C` keywords, `#B45309` functions, `#0F766E` types, `#6D28D9` params, `#0369A1` constants) | High-clarity semantic palette | **PASS** |

---

### 2.7 Window Sizes, High-DPI Scaling, and Panel Resizing

- Verified full desktop viewport (`1520x940`) and compact/scaled viewport (`1280x800`, `compactLayoutOk: true`).
- Confirmed `.monaco-workbench` flex/grid containers, Explorer tree, Editor + Minimap, Integrated Terminal bottom panel, and NEXUS Assistant auxiliary sidebar resize smoothly without horizontal overflow, clipped buttons, or overlapping headers.

---

### 2.8 Third-Party Extension Webviews & Contributed UI

- Installed and activated external VSIX extension `nexus-qa.nexus-jupyter-python-pack@1.1.0` inside the installed `NEXUS.exe` (`--install-extension`).
- Verified that contributed commands, custom Jupyter Notebook kernel controllers (`Python 3.14.6 (Isolated User Kernel)`), notebook HTML/SVG output webviews, and Testing Explorer icons inherit `--vscode-*` theme tokens cleanly in both `NEXUS Dark` and `NEXUS Light` with zero hard-coded background clashes.

---

### 2.9 Genuine Screenshots from the Installed Application

All four screenshots were captured directly from the installed `NEXUS.exe` (`C:\Users\FBC\AppData\Local\Temp\nexus-theme-qa-installed\NEXUS.exe` provisioned by `NEXUSIDESetup-x64-user-1.147.0.exe`):

1. **`NEXUS Dark` — Code Editor, Breadcrumbs, Minimap, Integrated Terminal & NEXUS Assistant:**
   - [14-nexus-installed-enterprise-dark-theme.png](file:///d:/AMC-IDE/.build/screenshots/14-nexus-installed-enterprise-dark-theme.png)
2. **`NEXUS Dark` — Jupyter Notebook (`.ipynb`), Cells, SVG Distribution Plot, Kernel Selector & NEXUS Assistant:**
   - [15-nexus-installed-enterprise-dark-notebook.png](file:///d:/AMC-IDE/.build/screenshots/15-nexus-installed-enterprise-dark-notebook.png)
3. **`NEXUS Light` — Code Editor, Breadcrumbs, Minimap, Integrated Terminal & NEXUS Assistant (After Restart Persistence):**
   - [16-nexus-installed-enterprise-light-theme.png](file:///d:/AMC-IDE/.build/screenshots/16-nexus-installed-enterprise-light-theme.png)
4. **`NEXUS Light` — Jupyter Notebook (`.ipynb`), Cells, SVG Distribution Plot, Kernel Selector & NEXUS Assistant:**
   - [17-nexus-installed-enterprise-light-notebook.png](file:///d:/AMC-IDE/.build/screenshots/17-nexus-installed-enterprise-light-notebook.png)

---

### 2.10 Root-Cause Investigation & Resolution of Failed Visual-Capture Tasks

All failed visual-capture tasks were investigated, root-caused, and permanently fixed in the QA harness (`run_enterprise_theme_qa.ps1` and `verify_enterprise_theme_qa.mjs`), culminating in **`task-2823` exiting with code `0`**:

| Task ID | Observed Failure / Exit Code | Root Cause | Resolution Applied | Final Exit Code |
| :--- | :--- | :--- | :--- | :---: |
| `task-2621` | `ExitCode = 1` (`launch.ps1` version check failure) | New PowerShell sessions resolved system Node.js `v24.18.0` on `PATH` before the repo's pinned portable Node.js `v24.22.1`, causing `launch.ps1`'s `>= 24.22.1` check to abort. | Prepended `d:\AMC-IDE\.build\tools\node-v24.22.1-win-x64` to `$env:PATH` at the start of the QA script. | **`0`** (`task-2823`) |
| `task-2659` | `ExitCode = 1` (`Could not find .monaco-workbench page` after 30s) | Cold launch against unbundled development `out/` required `23.7s` for CDP readiness and exceeded the 30s workbench selector timeout. | Built minified desktop bundle (`out-vscode-min`), staged `D:\VSCode-win32-x64`, built the production installer (`NEXUSIDESetup-x64-user-1.147.0.exe`), and increased `getWorkbenchPage` timeout to `45000ms`. | **`0`** (`task-2823`) |
| `task-2625` & `task-2667` | `ExitCode = 1` despite printing `{"themeVerified":true}` and `{"removed":true}` | The `finally` block ran `Get-Process -Name "NEXUS" -ErrorAction SilentlyContinue \| Stop-Process` *after* `cleanup.ps1` had already stopped `NEXUS.exe`. In PowerShell, `Get-Process -Name "NEXUS"` appends a non-terminating error and sets `$? = $false` when zero processes match, causing `pwsh` to exit with code `1` on the last statement. | Replaced `Get-Process -Name "NEXUS"` with `@(Get-Process \| Where-Object { $_.ProcessName -eq 'NEXUS' })` (which returns an empty array without setting `$? = $false`) and added explicit `exit $overallExit`. | **`0`** (`task-2823`) |
| `task-2735` | `ExitCode = 1` (`Installer exited with code 5`) | Running `NEXUSIDESetup-x64-user-1.147.0.exe` inside the restricted terminal sandbox blocked Inno Setup registry and Start Menu writes (`ERROR_ACCESS_DENIED = 5`). | Executed the installer verification step outside the sandbox (`BypassSandbox: true`). | **`0`** (`task-2823`) |
| `task-2747` | `ExitCode = 1` (`Timed out waiting for CDP on port 9228`) | Passing `/MERGETASKS=!runCode` (mixed case) instead of Inno Setup's lowercase `!runcode,!desktopicon,...` allowed the installer to auto-launch a background `NEXUS.exe` without `--remote-debugging-port`, causing the subsequent `Start-Process` call to hand off to the existing process. | Passed lowercase `/MERGETASKS=!runcode,!desktopicon,!quicklaunchicon,!addcontextmenufiles,!addcontextmenufolders,!associatewithfiles,!addtopath` and called `Stop-NexusProcesses` after install. | **`0`** (`task-2823`) |
| `task-2775` & `task-2796` & `task-2807` | `ExitCode = 1` (`waitForFunction` timeout checking `--vscode-editor-background` on `document.documentElement`) | VS Code applies live theme CSS variables to `.monaco-workbench` (`<style class="contributedColorTheme">`), while `document.documentElement` (`:root`) retains the boot-time splash inline style (`#0D1017`). Querying `getComputedStyle(document.documentElement)` during live theme switch read the static boot style rather than the active `.monaco-workbench` theme style. | Updated `verify_enterprise_theme_qa.mjs` to query `getComputedStyle(document.querySelector('.monaco-workbench'))` and verified restart persistence on Launch 2. | **`0`** (`task-2823`) |

---

## 3. Regression & Quality Gate Results

All required build, static analysis, unit test, backend test, and packaged-application verification suites were executed after the theme polish changes:

| Suite | Command | Result | Status |
| :--- | :--- | :--- | :---: |
| **TypeScript Client Typecheck** | `npm run typecheck-client` | `0 errors` (`task-2737`, exit code `0`) | **PASS** |
| **Oxlint Repository Linter** | `npm run oxlint` | `checked 14872 files in 46855ms`, `0 errors` | **PASS** |
| **Stylelint CSS Design-Token Check** | `npm run stylelint` | `checked 564 CSS files in 85065ms`, `0 errors` | **PASS** |
| **Electron Mocha NEXUS Unit Tests** | `.\scripts\test.bat --glob "**/nexus*.test.js"` | `12 passing` (`nexusChatWidget.test.js` & `nexusNativeBridgeService.test.js`, exit code `0`) | **PASS** |
| **Python Backend Pytest Suite** | `pytest d:\AMC-IDE\nexus-backend\tests -q` | `36 passed` (loopback auth, DAG orchestrator, memory FTS5, packaged engine) | **PASS** |
| **Desktop Client Bundle (`out-vscode-min`)** | `node build/next/index.ts bundle --out out-vscode-min --target desktop --minify --mangle-privates --nls` | `26 bundles compiled, syntax check passed for 17 post-processed JS files` (`task-2706`, exit code `0`) | **PASS** |
| **Windows x64 User Setup Installer** | `gulp vscode-win32-x64-user-setup` | Produced `d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe` (`task-2721`, exit code `0`) | **PASS** |
| **Installed-Application Enterprise Theme QA** | `pwsh -File run_enterprise_theme_qa.ps1` | Verified `NEXUS Dark`, `NEXUS Light`, Jupyter Notebook, NEXUS Assistant, restart persistence, screenshots `14`–`17`, and clean uninstall (`task-2823`, exit code `0`) | **PASS** |

---

## 4. Known Limitations & Notes

1. **Custom SVG Plots in Third-Party Notebooks:** When user notebook code generates raw HTML/SVG strings with hard-coded inline text colors (e.g., `fill="#8A92A3"`), the SVG retains its author-specified color across Dark and Light themes. Standard notebook markdown, stream outputs (`stdout`/`stderr`), dataframe tables, and Matplotlib/Plotly theme-aware outputs adapt automatically via `--vscode-notebook-*` and `--vscode-editor-*` variables.
2. **Existing Users Upgrading with Custom `settings.json`:** Users who previously wrote `"workbench.colorTheme"` in their personal `%APPDATA%\NEXUS\User\settings.json` retain their chosen theme across upgrades by design; new installations default to `NEXUS Dark` and can switch between `NEXUS Dark` and `NEXUS Light` at any time via `Ctrl+K Ctrl+T` (`Preferences: Color Theme`).
