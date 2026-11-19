# NEXUS IDE — Premium Rounded UI & Antigravity-Inspired Chat Refinement

**Date:** 2026-11-20  
**Application:** NEXUS IDE `1.147.0` (Windows x64 Desktop Application)  
**Visual Identity:**
- **`NEXUS Dark`** — *Obsidian Carbon (`#08090C` / `#0B0D12` / `#0D1017`) & Precision Teal (`#0D9488` / `#14B8A6` / `#2DD4BF`)*
- **`NEXUS Light`** — *Alabaster (`#F1F5F9` / `#F8FAFC` / `#FFFFFF`) & Precision Teal (`#0D9488` / `#0F766E`)*

---

## 1. Final Global UI Design Tokens

The native Code-OSS size registry (`src/vs/platform/theme/common/sizes/baseSizes.ts` and `src/vs/platform/theme/common/sizes/semanticSizes.ts`) was updated so every workbench and NEXUS Assistant component consumes a unified, disciplined corner-radius, border, spacing, and motion system:

| Token Category | CSS Custom Property / Registry ID | Previous Value | Refined Value | Primary Usage |
| :--- | :--- | :---: | :---: | :--- |
| **Extra-Small Radius** | `--vscode-cornerRadius-xSmall` (`cornerRadius.xSmall`) | `2px` | **`4px`** | Inline code spans (`.nexus-inline-code`), compact tags |
| **Small Radius** | `--vscode-cornerRadius-small` (`cornerRadius.small`) | `4px` | **`6px`** | Standard buttons (`.monaco-button`), inputs, tree/list rows (`.monaco-list-row`), breadcrumbs, approval & code-action buttons |
| **Medium Radius** | `--vscode-cornerRadius-medium` (`cornerRadius.medium`) | `6px` | **`10px`** | Provider selector (`.nexus-provider-select`), connected editor tab caps, DAG task cards (`.nexus-dag-task`), code blocks (`.nexus-code-block`), memory cards (`.nexus-memory-card`), titlebar Command Center, search/SCM/extension inputs |
| **Large Radius** | `--vscode-cornerRadius-large` (`cornerRadius.large`) | `8px` | **`14px`** | Floating workbench cards (`.part.sidebar`, `.part.editor`, `.part.panel`, `.part.auxiliarybar`, `.part.activitybar`), conversation turns (`.nexus-turn`), Master Agent DAG plan cards (`.nexus-master-plan`), Human Approval cards (`.nexus-approval-card`), Command Palette (`.quick-input-widget`), notifications, dialogs, hover widgets |
| **Extra-Large / Composer Radius** | `--vscode-cornerRadius-xLarge` (`cornerRadius.xLarge`) | `12px` | **`18px`** | Floating Chat Composer input (`.nexus-composer-input`), Welcome / Gateway Ready card (`.nexus-empty-state`) |
| **Pill / Circular Radius** | `--vscode-cornerRadius-circle` (`cornerRadius.circle`) | `9999px` | **`9999px`** | Connected-status indicator (`.nexus-status-pill`), `Send`/`Stop`/`Clear` buttons, session switcher pills, `+ New`, `+ Attach File`, inline file attachment chips (`.nexus-file-ref-pill`, `.nexus-context-chip`), specialist/factory badges |
| **Subtle Border Stroke** | `--vscode-strokeThickness` (`strokeThickness`) | `1px` | **`1px`** | All card boundaries, floating panel edges, input borders, and focus outlines |
| **8px-Based Spacing Scale** | `--vscode-spacing-size40` .. `--vscode-spacing-size320` | `4px` .. `32px` | **`4px` / `8px` / `12px` / `16px` / `24px` / `32px`** | Card padding (`12px 16px`), stream vertical rhythm (`10px`–`12px`), compact control gaps (`6px`–`8px`) |
| **Subtle Motion** | `transition` (`@media (prefers-reduced-motion: no-preference)`) | Instant / uncoordinated | **`150ms cubic-bezier(0.2, 0, 0, 1)`** | Hover, focus, active states on buttons, inputs, tabs, activity bar items, composer, and cards (`0ms` when `prefers-reduced-motion: reduce`) |

---

## 2. Modified Files

| File Path | Summary of Changes |
| :--- | :--- |
| [baseSizes.ts](file:///d:/AMC-IDE/src/vs/platform/theme/common/sizes/baseSizes.ts) | Updated native corner-radius ramp to `xSmall: 4px`, `small: 6px`, `medium: 10px`, `large: 14px`, `xLarge: 18px`, `circle: 9999px`. |
| [semanticSizes.ts](file:///d:/AMC-IDE/src/vs/platform/theme/common/sizes/semanticSizes.ts) | Expanded `cornerRadiusCustomization` maximum bound from `8` to `18` so panel corner-radius tokens inherit the `14px` large radius and allow up to `18px`. |
| [sizeRegistry.test.ts](file:///d:/AMC-IDE/src/vs/platform/theme/test/common/sizeRegistry.test.ts) | Updated unit test assertions to match the `14px` default `cornerRadius.large` and `0..18` panel radius schema bound. |
| [roundedCorners.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/modernUI/browser/media/roundedCorners.css) | Added `6px` (`--vscode-cornerRadius-small`) and `10px` (`--vscode-cornerRadius-medium`) refinements for buttons, breadcrumbs, titlebar Command Center, Quick Input box, Search/SCM/Extensions inputs, plus `150ms cubic-bezier(0.2, 0, 0, 1)` transitions and `@media (prefers-reduced-motion: reduce)` safeguards. |
| [nexusChat.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/media/nexusChat.css) | Redesigned the NEXUS Assistant visual presentation: `18px` floating chat composer (`.nexus-composer-input`), `14px` conversation turns (`.nexus-turn`), `14px` Master Agent Plan & Human Approval cards, `10px` DAG task cards / code blocks / memory cards / provider selector, `9999px` pill buttons & specialist badges, emerald/amber/coral status indicator dot on `.nexus-status-pill::before`, responsive flex-wrapping header (`NEXUS Assistant` never truncates), and `150ms` reduced-motion-safe transitions. |
| [nexus-dark.json](file:///d:/AMC-IDE/extensions/theme-defaults/themes/nexus-dark.json) | Complete Obsidian Carbon & Precision Teal surface, border, breadcrumb, minimap, validation, notebook, terminal, and syntax token palette. |
| [nexus-light.json](file:///d:/AMC-IDE/extensions/theme-defaults/themes/nexus-light.json) | Complete Alabaster & Precision Teal daylight surface, border, breadcrumb, minimap, validation, notebook, terminal, and syntax token palette. |

---

## 3. Before / After Visual Comparison

| UI Area | Before Refinement | After Premium Rounded UI Refinement |
| :--- | :--- | :--- |
| **Global Corner Radii** | `2px` / `4px` / `6px` / `8px` / `12px` | **`4px` / `6px` / `10px` / `14px` / `18px` / `9999px` (Pill)** |
| **Floating Workbench Panels** | `8px` corner radius on Activity Bar, Explorer, Editor, Terminal, and Auxiliary Bar | **`14px`** smooth card framing with crisp `1px` borders and `4px` inter-panel gutters |
| **NEXUS Assistant Header** | Title truncated to `"NEX..."` in narrow sidebar; plain text status pill; 2-line wrapping routing note | Full **`"NEXUS Assistant"`** title with flex-wrap protection; **`• Backend Connected`** capsule with live `6px` status dot; single-line ellipsized routing summary |
| **Conversation Turns & DAG** | `8px` turn containers and `4px` inner DAG rows | **`14px`** rounded turn cards (`.nexus-turn`), `2px` Precision Teal user-turn accent, **`14px`** Master Agent DAG card, **`10px`** stage cards, and **`9999px`** pill badges (`CoderSpecialist v1.0`, `Factory: DynamicQA`, `Reused: Reviewer`) |
| **Human Approval Gate** | `4px` square card and buttons | **`14px`** status-bordered approval card with `9999px` risk/status pills (`MEDIUM`, `pending`) and **`6px`** rounded `Approve` (Precision Teal), `Reject` (Coral outline), and `Cancel` buttons |
| **Code Blocks & File Chips** | `4px` code block and rectangular file chips | **`10px`** rounded `.nexus-code-block` with elevated header bar, **`6px`** `Copy`/`Apply` buttons, and **`9999px`** pill file attachments (`calculator.py`, `tests/test_calculator.py`) |
| **Chat Composer & Send Button** | `8px` textarea and rectangular `4px` send button; tall vertical footprint on `768px` screens | **`18px`** floating rounded composer (`.nexus-composer-input`), compact vertical padding that preserves `289px+` stream height on `1366x768` laptops, and **`9999px`** pill-shaped Precision Teal `Send` button |

---

## 4. Genuine NEXUS IDE Screenshots (Dark & Light · Desktop & Laptop)

All screenshots were captured directly from the packaged NEXUS IDE (`NEXUS.exe`) across `1920x1080` Desktop and `1366x768` Laptop viewports:

1. **`NEXUS Dark` — `1920x1080` Desktop (Expanded Assistant Panel · Code Editor · Integrated Terminal · 3-Stage DAG · Approval Gate · Code Block · Memory Panel · 18px Composer):**
   - [18-nexus-premium-ui-dark-1920x1080.png](file:///d:/AMC-IDE/.build/screenshots/18-nexus-premium-ui-dark-1920x1080.png)
2. **`NEXUS Dark` — `1366x768` Laptop (Terminal Closed · Jupyter Notebook `.ipynb` with Cells & SVG Plot · Compact Assistant Panel):**
   - [19-nexus-premium-ui-dark-1366x768-laptop.png](file:///d:/AMC-IDE/.build/screenshots/19-nexus-premium-ui-dark-1366x768-laptop.png)
3. **`NEXUS Light` — `1920x1080` Desktop (Expanded Assistant Panel · Code Editor · Integrated Terminal · 3-Stage DAG · Approval Gate · Code Block · Memory Panel · 18px Composer):**
   - [20-nexus-premium-ui-light-1920x1080.png](file:///d:/AMC-IDE/.build/screenshots/20-nexus-premium-ui-light-1920x1080.png)
4. **`NEXUS Light` — `1366x768` Laptop (Jupyter Notebook `.ipynb` · Integrated Terminal · Compact Assistant Panel):**
   - [21-nexus-premium-ui-light-1366x768-notebook.png](file:///d:/AMC-IDE/.build/screenshots/21-nexus-premium-ui-light-1366x768-notebook.png)

---

## 5. Multi-Viewport, Layout Integrity & High-DPI Verification

Automated DOM telemetry (`premium_ui_refinement_results.json`) verified zero clipped controls, zero horizontal overflow, working scroll containers, and exact computed radii across all tested scenarios:

| Scenario | Viewport / DPI | Assistant Width | Computed Radii (`Panel` / `Turn` / `DAG` / `Composer` / `Pill`) | Stream Scroll (`scrollHeight` / `clientHeight`) | Horizontal Overflow Count | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`NEXUS Dark` — Narrow Assistant** | `1920x1080 @ 1.0x` | `289px` | `14px` / `14px` / `10px` / `18px` / `9999px` | `1022px` / `439px` (`scrollable: true`) | **`0`** | **PASS** |
| **`NEXUS Dark` — Desktop Expanded** | `1920x1080 @ 1.0x` | `419px` | `14px` / `14px` / `10px` / `18px` / `9999px` | `768px` / `501px` (`scrollable: true`) | **`0`** | **PASS** |
| **`NEXUS Dark` — High-DPI Scaling** | `1920x1080 @ 1.5x` | `419px` | `14px` / `14px` / `10px` / `18px` / `9999px` | `768px` / `501px` (`scrollable: true`) | **`0`** | **PASS** |
| **`NEXUS Dark` — Laptop (Terminal Closed)** | `1366x768 @ 1.0x` | `329px` | `14px` / `14px` / `10px` / `18px` / `9999px` | `892px` / `289px` (`scrollable: true`) | **`0`** | **PASS** |
| **`NEXUS Light` — Desktop Expanded** | `1920x1080 @ 1.0x` | `419px` | `14px` / `14px` / `10px` / `18px` / `9999px` | `768px` / `501px` (`scrollable: true`) | **`0`** | **PASS** |
| **`NEXUS Light` — Laptop (Notebook & Terminal)** | `1366x768 @ 1.0x` | `329px` | `14px` / `14px` / `10px` / `18px` / `9999px` | `892px` / `289px` (`scrollable: true`) | **`0`** | **PASS** |

---

## 6. Accessibility & Functional Regression Results

### 6.1 Accessibility Verification
- **Text Contrast (WCAG 2.1 AAA):**
  - `NEXUS Dark`: Primary editor/chat text `#E6E8EE` on `#0D1017` = **`15.53 : 1`**; Sidebar text `#C8CEDB` on `#0B0D12` = **`12.32 : 1`**; Terminal text `#D5D9E2` on `#0B0D12` = **`13.75 : 1`**.
  - `NEXUS Light`: Primary editor/chat text `#0F172A` on `#FFFFFF` = **`17.85 : 1`**; Sidebar text `#1E293B` on `#F8FAFC` = **`13.98 : 1`**; Terminal text `#0F172A` on `#FFFFFF` = **`17.85 : 1`**.
- **Keyboard Focus Visibility:** Explicit `:focus-visible` `1px solid var(--vscode-focusBorder)` (`#14B8A6` in Dark, `#0D9488` in Light) on all buttons, inputs, provider select, session pills, trace toggles, and the `18px` chat composer.
- **Reduced Motion Compliance:** All `150ms cubic-bezier(0.2, 0, 0, 1)` transitions are wrapped in `@media (prefers-reduced-motion: no-preference)` and forced to `0ms` under `@media (prefers-reduced-motion: reduce)`.
- **ARIA Semantics:** Preserved `role="log" aria-live="polite"` on `.nexus-chat-stream`, `role="tablist"` / `role="tab"` on session switcher pills, and `aria-expanded` on collapsible drawers (`API Keys`, `Memory`, and `Execution Trace`).

### 6.2 Functional & Automated Regression Suites

| Verification Suite | Command | Result | Status |
| :--- | :--- | :--- | :---: |
| **Stylelint CSS & Design Token Validator** | `npm run stylelint` | `564 CSS files checked`, `0 errors` (`task-2918`, exit code `0`) | **PASS** |
| **TypeScript Client Typecheck** | `npm run typecheck-client` | `0 errors` (`task-2918`, exit code `0`) | **PASS** |
| **Oxlint Full Repository Linter** | `npm run oxlint` | `14,872 files checked`, `0 errors` | **PASS** |
| **Electron Mocha NEXUS Unit Tests** | `.\scripts\test.bat --glob "**/nexus*.test.js"` | `12 passing (3s)` (`NexusService` & `NexusChatWidget`, exit code `0`) | **PASS** |
| **Python Backend Pytest Suite** | `pytest d:\AMC-IDE\nexus-backend\tests -q` | `36 passed` (FastAPI gateway, DAG orchestrator, FTS5 memory, packaged backend) | **PASS** |
| **Desktop Client Bundle (`out-vscode-min`)** | `node build/next/index.ts bundle --out out-vscode-min --target desktop --minify --mangle-privates --nls` | `26 bundles compiled, syntax check passed for 17 post-processed JS files` (`task-2917`, exit code `0`) | **PASS** |
| **Multi-Viewport Packaged App Visual QA** | `pwsh -File run_premium_ui_refinement_qa.ps1` | Verified `1920x1080`, `1366x768`, `1.5x` High-DPI, `NEXUS Dark` & `NEXUS Light`, and captured screenshots `18`–`21` (`task-2982`, exit code `0`) | **PASS** |

---

## 7. Known Limitations

1. **Compact Density Mode (`modern-ui-compact`):** When a user explicitly switches `workbench.modernUIDensity` to `compact`, Code-OSS intentionally sets floating panel outer radii and inter-panel gaps to `0px` so panels join edge-to-edge; internal controls, buttons, pills, conversation turns (`14px`), and the chat composer (`18px`) retain their rounded radii.
2. **User-Customized `workbench.sizeCustomizations`:** Users can override `panels.cornerRadius` (`0`–`18px`) in `settings.json`; if unset, all floating panels default to `14px` (`cornerRadius.large`).
