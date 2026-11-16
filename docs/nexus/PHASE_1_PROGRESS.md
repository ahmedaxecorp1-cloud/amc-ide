# NEXUS IDE — Phase 1 Progress & Architecture Report

## 1. Executive Summary

Phase 1 delivers the verified **NEXUS IDE** native Electron/TypeScript desktop foundation on top of Microsoft Code-OSS (`1.147.0`, base commit `b317ae95a36`, branch `main`) without replacing the native workbench or breaking upstream IDE subsystems (Explorer, Editor, Terminal, SCM, Extensions, Language Services). All work adhered strictly to Phase 1 boundaries: official AI provider API-key integration (Model Gateway), Python/FastAPI backend supervision, Master Agent DAG execution, and Dynamic Agent Factory implementation remain deferred to Phases 2–4, and zero fake completions or mock LLM outputs were introduced.

Every build, static analysis, layering, unit test, and live Playwright CDP desktop verification gate passed after the final edits, confirming an independently branded `.build\electron\NEXUS.exe` desktop shell running the custom `"NEXUS Dark"` theme and opening **NEXUS Assistant** as the primary AI interface with honest `Blocked — Phase 1 Desktop Foundation` execution traces.

---

## 2. Toolchain & Native Dependency Resolution

### 2.1 Workspace-Local Node.js & pnpm Pinning

The repository enforces `Node.js >= 24.21.1` (`.nvmrc` pinned at `24.22.1`) and `pnpm@12.16.0` (`package.json` `packageManager`), while the host machine carried `Node.js v24.18.0`. To resolve the mismatch without modifying host-global Node installations, an official Windows x64 archive was downloaded into the gitignored `.build\tools` directory, verified by SHA-256 digest (`d2046d28c2c3dcd211ac5145c0bf30e2047ef9dfb306693c8c6e2eccd8b95fa5`), extracted to `d:\AMC-IDE\.build\tools\node-v24.22.1-win-x64`, and used as the prefix for installing `pnpm@12.16.0`.

| Tool | Expected Version | Resolved Location | Verification Output |
| --- | --- | --- | --- |
| Node.js | `24.22.1` | `d:\AMC-IDE\.build\tools\node-v24.22.1-win-x64\node.exe` | `v24.22.1` (`SHASUMS256.txt` matched) |
| pnpm | `12.16.0` | `d:\AMC-IDE\.build\tools\node-v24.22.1-win-x64\pnpm.cmd` | `12.16.0` |
| Python + Pillow | `3.12+` | Host Python `3.14.6` (`Pillow 12.3.0`) | Used for `.ico` / `.png` asset generation |

### 2.2 MSVC Spectre-Mitigated Native Addon Resolution

Fourteen native Code-OSS dependencies (including `@vscode/deviceid`, `@vscode/spdlog`, `@vscode/sqlite3`, `node-pty`, `@vscode/policy-watcher`, and `native-keymap`) configure `<SpectreMitigation>Spectre</SpectreMitigation>` (`/Qspectre`) in their `binding.gyp` files. Initial `pnpm install` compilation failed at `@vscode/deviceid@0.1.5` with MSBuild `MSB8040` because Visual Studio Build Tools 2026 (`18.7.3`) lacked Spectre-mitigated VC++ libraries.

Per explicit architectural approval preserving MSVC `/Qspectre` security hardening across all native addons (rather than patching third-party build flags), the official Spectre components `Microsoft.VisualStudio.Component.VC.Runtimes.x86.x64.Spectre` and `Microsoft.VisualStudio.Component.VC.14.51.x86.x64.Spectre` were installed into `C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools` (verified at `...\VC\Tools\MSVC\14.51.36231\lib\spectre`). Following that installation, `pnpm install`, `pnpm run electron` (Electron `43.8.9`), and `pnpm run download-builtin-extensions` all exited cleanly with code `0` across all 56 workspace projects.

---

## 3. Unmodified Code-OSS Baseline Verification

Before making any NEXUS branding or source modifications, unmodified Code-OSS was compiled and verified live on desktop:

- `pnpm run build-fast` completed with exit code `0` (`copilot 89.2s`, `extensions 95.2s`, `client 112.1s`, `2412` resource files copied). Note that full clean `out\` rebuilds required running outside the Windows sandbox after two transient concurrent `mkdir` `EPERM` failures inside the sandbox filesystem virtualizer, whereas subsequent small incremental builds succeeded inside the sandbox.
- `.build\electron\Code - OSS.exe` launched in an isolated temporary profile via `.agents\skills\launch\scripts\launch.ps1` (`pid: 10844`, CDP ready in `2604ms` on port `63642`) and was captured via `@playwright/cli` at `d:\AMC-IDE\.build\screenshots\01-unmodified-code-oss.png`.
- Visual inspection of `01-unmodified-code-oss.png` confirmed unmodified `Code - OSS Dev` rendering cleanly with its default `"Welcome to VS Code — Sign in to use GitHub Copilot"` modal, establishing the baseline removed in Milestone 5/7.

---

## 4. Non-Destructive Pre-Modification Git Checkpoint

To protect pre-existing user changes (`M AGENTS.md` and `?? docs/nexus/PHASE_0_AUDIT.md`) without mutating `HEAD`, the active `main` branch, or the working tree index, a temporary index copy (`.git\nexus-phase1-baseline.index`) was used to construct an immutable Git checkpoint ref prior to product changes:

- **Checkpoint Ref:** `refs/nexus/checkpoints/phase-1-pre-modifications`
- **Commit SHA:** `2d528200819920dead52cf0d6fc0c4eb0dd1e35d`
- **Captured Files:** `AGENTS.md` and `docs/nexus/PHASE_0_AUDIT.md` parented on base commit `b317ae95a36`
- **Preservation Check:** Both `AGENTS.md` and `docs/nexus/PHASE_0_AUDIT.md` remain completely intact in their pre-Phase-1 state.

---

## 5. Branding, `"NEXUS Dark"` Default Theme & Upstream Copilot Neutralization

### 5.1 Application Identity & Custom Iconography

Independent NEXUS desktop identifiers were configured in [product.json](file:///d:/AMC-IDE/product.json) (`nameShort: "NEXUS"`, `nameLong: "NEXUS IDE"`, `applicationName: "nexus-ide"`, `dataFolderName: ".nexus-ide"`, `sharedDataFolderName: ".nexus-ide-shared"`, `urlProtocol: "nexus"`, unique `win32*AppId`, `win32AppUserModelId: "Nexus.IDE"`, `darwinBundleIdentifier: "dev.nexus.ide"`, and `linuxDesktopName: "dev.nexus.IDE"`). Upstream Microsoft voice WebSocket endpoints (`voiceWsUrl`) and `trustedExtensionAuthAccess` grants were removed, `builtInExtensionsEnabledWithAutoUpdates` was cleared to `[]`, and `.agents\skills\launch\scripts\cleanup\cleanup.ps1` was updated to recognize `NEXUS.exe` alongside `Code - OSS.exe`.

Custom geometric NEXUS artwork (obsidian `#0B0E14` frame, electric cyan `#0284C7` / `#38BDF8` hexagon and interconnected 4-node `N` orchestration motif) was generated and applied across both web and native resources via [generate_nexus_icons.py](file:///d:/AMC-IDE/.build/tools/generate_nexus_icons.py):

- [code-icon.svg](file:///d:/AMC-IDE/src/vs/workbench/browser/media/code-icon.svg) (Titlebar / Workbench icon)
- [letterpress-dark.svg](file:///d:/AMC-IDE/src/vs/workbench/browser/parts/editor/media/letterpress-dark.svg), [letterpress-light.svg](file:///d:/AMC-IDE/src/vs/workbench/browser/parts/editor/media/letterpress-light.svg), [letterpress-hcDark.svg](file:///d:/AMC-IDE/src/vs/workbench/browser/parts/editor/media/letterpress-hcDark.svg), and [letterpress-hcLight.svg](file:///d:/AMC-IDE/src/vs/workbench/browser/parts/editor/media/letterpress-hcLight.svg)
- `resources/win32/code.ico` (`16x16` through `256x256`), `resources/win32/code_70x70.png`, `resources/win32/code_150x150.png`, and `resources/linux/code.png` (`512x512`), followed by re-running `pnpm run electron` to produce the stamped binary `d:\AMC-IDE\.build\electron\NEXUS.exe`.

### 5.2 `"NEXUS Dark"` Theme & Startup Palette Consistency

A new dark-first color theme [nexus-dark.json](file:///d:/AMC-IDE/extensions/theme-defaults/themes/nexus-dark.json) (inheriting full TextMate and semantic scopes from `dark_modern.json`) was registered in [package.json](file:///d:/AMC-IDE/extensions/theme-defaults/package.json), [package.nls.json](file:///d:/AMC-IDE/extensions/theme-defaults/package.nls.json), and `product.json` (`onboardingThemes`), and promoted as the default dark workbench theme via `ThemeSettingDefaults.COLOR_THEME_DARK = 'NEXUS Dark'` and updated `COLOR_THEME_DARK_INITIAL_COLORS` in [workbenchThemeService.ts](file:///d:/AMC-IDE/src/vs/workbench/services/themes/common/workbenchThemeService.ts):

| Surface Token | Hex Value | Visual Role |
| --- | --- | --- |
| Titlebar, Activity Bar, Sidebar, Panel, Status Bar, Tabs Track | `#0B0E14` | Primary dark workspace chrome |
| Editor Canvas & Active Tab Background | `#0F131C` | Deep-contrast code surface |
| Widgets, Inputs, Dropdowns, Quick Input, Preformat Blocks | `#141A26` | Elevated interactive card surface |
| Hairline Structural Borders | `#1E2636` | Subtle panel & control boundaries |
| Primary & Secondary Foreground Typography | `#E6EDF3` / `#8B9BB4` | High-legibility contrast hierarchy |
| Primary Interactive & Focus Accents | `#0284C7` / `#38BDF8` | Active tabs, buttons, badges, focus rings |

### 5.3 Inert `defaultChatAgent` Compatibility Discovery

Removing `"defaultChatAgent"` entirely from `product.json` caused an immediate startup/test-loader crash in upstream [onboardingVariationA.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/welcomeOnboarding/browser/onboardingVariationA.ts#L81-L82), which evaluates `assertDefined(product.defaultChatAgent, 'Onboarding requires a default chat agent product configuration.')` at top-level ES module import time (with additional unconditional accesses in [defaultAccount.ts](file:///d:/AMC-IDE/src/vs/workbench/services/accounts/browser/defaultAccount.ts#L158) and `extensionGalleryService.ts`). To eliminate all GitHub/Copilot/Microsoft network URLs without rewriting upstream Code-OSS subsystems outside Phase 1 scope, `product.json` provides an inert zero-URL structural `defaultChatAgent` (`extensionId: "nexus.disabled.completions"`, `chatExtensionId: "nexus.disabled.chat"`, all endpoint URLs set to `""`), while default configuration overrides (`chat.disableAIFeatures: true`, `chat.commandCenter.enabled: false`, `workbench.welcomePage.experimentalOnboarding: false`) and `ChatEntitlementContextKeys.Setup.hidden` neutralize upstream Copilot onboarding modals cleanly without editing the protected `chat.contribution.ts` file.

---

## 6. Native TypeScript Platform Architecture & Electron Security

The modular NEXUS platform service layer (`src/vs/platform/nexus/`) establishes a clean browser/main process boundary conforming to `build/checker/layersChecker.ts`:

- [nexusTypes.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusTypes.ts): Defines strict provider contracts limited exclusively to three official providers (`'openai'` → `OpenAI`, `'anthropic'` → `Anthropic Claude`, `'gemini'` → `Google Gemini`), backend health states (`'unconfigured_phase_1' | 'starting' | 'connected' | 'degraded' | 'error'`), and structured execution trace contracts (`INexusExecutionTraceStep`, `INexusTurn`, `INexusPhase1EvaluationResult`). Zero hardcoded models or consumer auth bypasses exist; UI metadata states `Master Agent selects model automatically (Phase 2/3)`.
- [nexusIpc.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusIpc.ts): Defines `NEXUS_IPC_CHANNEL = 'nexusBridge'`, `INexusMainBridgeService`, `NexusMainChannel` (performing runtime payload type guards on provider IDs and prompt lengths and rejecting invalid commands/arguments), and `NexusChannelClient` using purely `IServerChannel` / `IChannel` abstractions without importing any restricted `NATIVE_TYPES`.
- [nexusService.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusService.ts): Defines `INexusService` and `NexusClientServiceBase`, managing `StorageScope.PROFILE`-persisted active provider selection, health refreshes, session turns, empty-prompt rejection, and disposal-safe event emission.
- [nexusMainService.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusMainService.ts): Main-process `INexusMainService` implementation wired into [app.ts](file:///d:/AMC-IDE/src/vs/code/electron-main/app.ts) `initServices` and `initChannels`, returning truthful Phase 1 standby health (`backendSupervisorConfigured: false`, `configuredProviders: []`, `electronSecurityPreserved: true`) and a four-stage diagnostic trace (`Validated Electron IPC Bridge` → `completed`, `Selected Provider Context` → `completed`, `Python/FastAPI Backend & Model Gateway` → `blocked`, `Master Agent Automatic Model Routing` → `pending`).
- [nativeNexusService.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-browser/nativeNexusService.ts): Registered in [workbench.desktop.main.ts](file:///d:/AMC-IDE/src/vs/workbench/workbench.desktop.main.ts) as `InstantiationType.Delayed` using `IMainProcessService.getChannel(NEXUS_IPC_CHANNEL)`. Preserves upstream Electron `sandbox: true`, `contextIsolation: true`, `nodeIntegration: false`, Trusted Types DOM policies (zero `innerHTML`), and `validatedIpcMain`.

---

## 7. Primary NEXUS Unified Chat Workbench Contribution

Implemented in `src/vs/workbench/contrib/nexus/` and imported in [workbench.common.main.ts](file:///d:/AMC-IDE/src/vs/workbench/workbench.common.main.ts):

- [nexusIcons.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusIcons.ts) & [nexusContextKeys.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusContextKeys.ts): Registers Codicon theme icons (`nexusViewIcon`, `nexusSendIcon`, `nexusClearIcon`, `nexusTraceIcon`), view container/view identifiers (`workbench.view.nexus`, `workbench.panel.nexus.chat`), and reactive context keys (`nexus.activeProvider`, `nexus.backendState`, `nexus.hasTurns`).
- [nexus.contribution.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexus.contribution.ts): Registers `workbench.view.nexus` as the `{ isDefault: true }` Auxiliary Bar container, hosts `NexusChatViewPane`, binds `ChatEntitlementContextKeys.Setup.hidden = true`, auto-opens `NEXUS Assistant` cleanly on initial profile launch (`nexus.phase1.initialViewOpened`), maintains a live right-aligned Status Bar indicator (`NEXUS: <Provider> (Phase 1)`), and registers Command Palette / View Title actions (`nexus.focusChat`, `nexus.selectProvider`, `nexus.clearSession`). Resource localization is registered under `"vs/workbench/contrib/nexus"` in [i18n.resources.json](file:///d:/AMC-IDE/build/lib/i18n.resources.json).
- [nexusChatViewPane.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatViewPane.ts), [nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts), [nexusTraceWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusTraceWidget.ts), and [nexusChat.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/media/nexusChat.css): Pure Trusted-Types-safe DOM construction and design-token-compliant styling delivering an accessible 3-provider dropdown, empty readiness card, `Enter`/button submission, clear-session controls, truthful `Blocked — Phase 1 Desktop Foundation` diagnostic cards, and an accessible collapsible (`aria-expanded`) 4-stage execution trace widget.

---

## 8. Orchestration Framework Evaluation: LangGraph vs. Custom Python 3.12+ Asyncio/Pydantic DAG Engine

The Phase 1 roadmap explicitly requires evaluating **LangGraph** against a **custom Python 3.12+ orchestration engine** before locking in Phase 2/3 backend commitments. Recall NEXUS IDE's core architectural requirements from [PHASE_0_AUDIT.md](file:///d:/AMC-IDE/docs/nexus/PHASE_0_AUDIT.md): (1) a central **Master Agent** performing request decomposition into a **dynamic Dependency DAG** with conditional re-planning and failure recovery; (2) a **Dynamic Agent Factory** creating temporary or persistent provider-independent specialists at runtime with explicit tool/file/terminal permission scopes and model-capability routing across OpenAI, Anthropic, and Google official APIs; (3) durable **SQLite + SQLAlchemy** state persistence paired with Git checkpoints; and (4) strict minimal dependencies inside a locally supervised FastAPI daemon.

### 8.1 Comparative Architecture Matrix

| Evaluation Dimension | LangGraph (`langgraph` + `langchain-core`) | Custom Python 3.12+ Asyncio / Pydantic v2 + SQLAlchemy Engine |
| --- | --- | --- |
| **Dynamic Runtime DAG Mutation** | Designed primarily around statically compiled `StateGraph` topologies (`compile()`). Runtime creation of arbitrary new nodes and dynamic DAG re-wiring per user prompt requires workarounds (`Send()` fan-out maps over fixed node functions) rather than first-class arbitrary DAG edges synthesized by the Master Agent. | **Native fit.** A DAG is data (`Pydantic` `TaskNode` + `Edge` adjacency lists validated cleanly via `graphlib.TopologicalSorter` or custom cycle detector). Ready nodes execute concurrently via `asyncio.TaskGroup`; Master Agent can append/split/reroute nodes mid-run cleanly without graph recompilation. |
| **Dynamic Agent Factory Compatibility** | Strongly favors pre-defined node callables or LangChain `Runnable` / `BaseChatModel` wrappers. Dynamically synthesizing versioned specialist definitions (`AgentSpec`), capability tags, tool allowlists, and ephemeral per-task agents requires translating custom specs into LangGraph closures on every invocation. | **First-class citizen.** Specialists are declarative Pydantic schemas (`AgentDefinition`, `ToolPermissionSet`, `ModelEligibility`) resolved from SQLite at dispatch time and instantiated as lightweight async worker coroutines consuming unified Model Gateway streams directly. |
| **Multi-Provider Fidelity (`OpenAI`, `Anthropic`, `Gemini`)** | Relies heavily on `langchain-openai`, `langchain-anthropic`, `langchain-google-genai` adapters to extract uniform messages, tool schemas, and reasoning blocks — introducing adapter translation bugs whenever providers ship new structured-output, reasoning-effort, or prompt-caching features. | **Direct official SDKs.** Our Phase 2 `ModelGateway` calls official `openai`, `anthropic`, and `google-genai` async SDKs directly behind thin provider-specific adapters, exposing exact token/cost metadata, native tool calling, structured JSON schemas, and zero wrapper impedance mismatch. |
| **State Durability & Checkpoint Storage** | Ships custom `SqliteSaver` checkpointer storing opaque serialized `msgpack`/JSON graph superstep blobs; querying individual task statuses, token spend per specialist, or permission audit logs requires duplicating relational tables outside the checkpointer anyway. | **Single clean SQLite schema.** FastAPI + SQLAlchemy (`aiosqlite` / `sqlite3` WAL) stores normalized `sessions`, `dag_runs`, `dag_tasks`, `agent_definitions`, `tool_audit_logs`, and `git_checkpoints` in one inspectable local database with foreign-key integrity and deterministic crash recovery. |
| **Real-Time Trace Streaming to NEXUS UI** | Streams internal LangGraph channel events (`astream_events`), requiring filtering/normalization of noisy framework lifecycle metadata before sending clean UX steps to TypeScript. | Emits typed Pydantic discriminated events (`TaskScheduled`, `ProviderRouted`, `ToolApprovalRequested`, `TraceStepUpdated`, `TokenDelta`) directly over loopback SSE/WebSocket to NEXUS Chat's trace widget with zero translation layer. |
| **Dependency Footprint & Supply-Chain Risk** | Pulls `langchain-core`, `langgraph`, `langgraph-checkpoint`, `langsmith` telemetry hooks, plus multiple transitive Pydantic/HTTP wrappers (`~25–40+` extra packages) and frequent minor-version API churn. | Zero framework lock-in: `fastapi`, `uvicorn`, `pydantic>=2.x`, `sqlalchemy`, `aiosqlite`, `httpx`, `openai`, `anthropic`, `google-genai`. Every line of scheduler, retry, circuit-breaker, and permission gating logic is self-contained, auditable, and unit-testable with `pytest-asyncio`. |
| **Pre-built Time-Travel / Ecosystem Helpers** | Provides built-in interrupt/resume primitives (`interrupt()`) and ecosystem examples out of the box for fixed chat agent loops. | Human-in-the-loop approval gates (`terminal`, `mcp`, destructive `fs_write`) require ~150 lines of clean async `asyncio.Event` / DB-backed pause state — trivial to implement cleanly and directly integrated with Electron OS approval prompts. |

### 8.2 Engineering Verdict & Phase 2/3 Recommendation

**Recommendation: Build a custom Python 3.12+ Asyncio / Pydantic / SQLAlchemy DAG Orchestration Engine directly inside the NEXUS FastAPI backend, rather than adopting LangGraph.** While LangGraph excels for teams prototyping fixed cyclic agent workflows inside the LangChain ecosystem, NEXUS IDE's core differentiators — runtime Master Agent DAG synthesis/re-planning, provider-independent Dynamic Agent Factory registry stored in SQLite, capability-based routing directly over official OpenAI/Anthropic/Gemini APIs without wrapper lag, fine-grained permission gates, and direct TypeScript UI trace events — align far better with an explicit in-house engine (~600–900 lines across `gateway/`, `dag/`, `factory/`, and `storage/`). Avoiding `langchain-core` / `langgraph` keeps our FastAPI sidecar lightweight, strictly deterministic, free of third-party telemetry hooks (`langsmith`), and straightforward to audit for prompt-injection and tool-permission boundaries in Phase 2 and Phase 3.

---

## 9. Verification Results Matrix

All verification commands below ran **after final edits** to source files and resources, with observed outputs and exit codes recorded verbatim:

| Check | Command | Execution Context | Result | Details |
| --- | --- | --- | --- | --- |
| Full Clean Fast Build | `pnpm run build-fast` | Host (`BypassSandbox: true` after 2 transient sandbox `EPERM` `mkdir` retries on clean `out\`) | Exit `0` | `copilot 35410ms`, `extensions 18931ms`, `client 80654ms` (`2413` resource files) |
| TypeScript Client Typecheck | `pnpm run typecheck-client` | Sandbox (`BypassSandbox: false`) | Exit `0` | `tsc --project ./src/tsconfig.json --noEmit --skipLibCheck` — `0` errors |
| Architecture Layer Check | `pnpm run valid-layers-check` | Sandbox (`BypassSandbox: false`) | Exit `0` | `layersChecker.ts && layersTypeCheck.ts` — `0` layering violations |
| NEXUS Linter | `pnpm run oxlint src/vs/platform/nexus src/vs/workbench/contrib/nexus` | Sandbox (`BypassSandbox: false`) | Exit `0` | `13` files checked (`0` errors, `0` warnings) |
| Stylesheet & Token Lint | `pnpm run stylelint` | Sandbox (`BypassSandbox: false`) | Exit `0` | `564` CSS files checked, `0` errors/warnings in `nexusChat.css` |
| NEXUS Electron Mocha Suite | `scripts\test.bat --grep "Nexus"` | Host (`BypassSandbox: true`; Chromium crashes `0x80000003` in Low-Integrity sandbox) | Exit `0` | `7 passing (1s)`: `NexusService` (`4`), `NexusChatWidget` (`3`); zero leaked disposables |
| Build Infrastructure Node Tests | `node --test build\lib\electronVersion.test.ts build\lib\test\pnpm.test.ts build\lib\test\nodeGypHeaders.test.ts build\agent-sdk\test\versionSync.test.ts` | Sandbox (`BypassSandbox: false`) | Exit `0` | `6` suites, `15` tests: `14 passed`, `1 POSIX skipped`, `0 failed` |
| Live `NEXUS.exe` CDP & Visual E2E | `launch.ps1` + `@playwright/cli` (`verify_nexus_ui.js`) + `cleanup.ps1` | Host (`BypassSandbox: true`) | Exit `0` | CDP ready `2491ms`; console errors `0`; `onboardingModalCount: 0`; 3 providers verified; Status Bar updated `OpenAI -> Anthropic Claude`; 4-stage `Blocked` trace expanded; `LINGERING_NEXUS=0` |

### 9.1 Captured Visual Artifacts & Honest Screenshot Observations

1. **Unmodified Baseline (`d:\AMC-IDE\.build\screenshots\01-unmodified-code-oss.png`):** Verified upstream `Code - OSS Dev` dark default theme and the intrusive `"Welcome to VS Code — Sign in to use GitHub Copilot"` modal before any changes.
2. **NEXUS Default Workbench (`d:\AMC-IDE\.build\screenshots\02-nexus-workbench-default.png`):** Verified `NEXUS IDE Dev` window title, top-left custom NEXUS logo, `"NEXUS Dark"` (`#0B0E14` / `#0F131C` / `#141A26`) surface palette, active Workspace Explorer, zero Copilot sign-in modals, right-hand Auxiliary Bar defaulting cleanly to **NEXUS Assistant** (`OpenAI`, `Phase 1 · Standby`, readiness card), and right-aligned status bar item `NEXUS: OpenAI (Phase 1)`.
3. **NEXUS Provider Switch & Truthful Execution Trace (`d:\AMC-IDE\.build\screenshots\03-nexus-chat-diagnostic-trace.png`):** Verified switching provider to `Anthropic Claude`, updating Status Bar live to `NEXUS: Anthropic Claude (Phase 1)`, submitting `"Verify Phase 1 desktop foundation and inspect execution trace"`, rendering the truthful `Blocked — Phase 1 Desktop Foundation` card with clear controls, and expanding the collapsible `Execution Trace (4 Stages)` showing `Validated Electron IPC Bridge (Completed)`, `Selected Provider Context (Completed)`, `Python/FastAPI Backend & Model Gateway (Blocked)`, and `Master Agent Automatic Model Routing (Pending)`.

*Observed Minor Upstream Chrome Notes (transparently recorded from screenshot inspection):* While Copilot prompts and welcome modals are fully suppressed by default, an inactive upstream `Chat` tab still appears next to the active `NEXUS` tab in the Auxiliary Bar header and a legacy walkthrough tab titled `Walkthrough: Setup VS Code` (`Get started with VS Code`) appears on brand-new empty profiles from unmodified upstream `welcomeGettingStarted` content. Neither blocks Phase 1 functionality or violates the preservation rule for upstream `chat.contribution.ts`; cleaning up legacy walkthrough copy and hiding the secondary Auxiliary Bar tab can be addressed cleanly in Phase 2 when finalizing workspace onboarding.

---

## 10. Preserved Files & Phase 2 Readiness Gate

- **User Files Preserved Untouched:** `AGENTS.md` (user modifications intact) and `docs/nexus/PHASE_0_AUDIT.md` (unmodified) were preserved cleanly and checkpointed in `refs/nexus/checkpoints/phase-1-pre-modifications`.
- **Protected File Untouched:** `src/vs/workbench/contrib/chat/browser/chat.contribution.ts` was never read or edited.
- **Phase 2 Readiness:** Phase 1 desktop foundation, NEXUS branding, `"NEXUS Dark"` theme, validated `nexusBridge` IPC channel, and primary NEXUS Chat workbench UI are complete and verified. **Phase 2 has not started** and awaits approval to proceed with the supervised Python 3.12+/FastAPI backend, OS credential vaulting (`IEncryptionMainService` / DPAPI), and official OpenAI, Anthropic Claude, and Google Gemini Model Gateway adapters.
