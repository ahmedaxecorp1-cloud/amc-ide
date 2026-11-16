# NEXUS IDE — Phase 0: Repository, Technical Feasibility, Security & Architecture Audit

> **Phase Gate Status:** Phase 0 Audit Only — Ready for Review & Approval
> **Target Repository:** `d:\AMC-IDE` (`code-oss-dev` `1.147.0` @ commit `b317ae95a36`)
> **Audit Date:** 2026-11-14
> **Epistemic Legend:** Every factual claim and architectural proposal in this report is tagged with `[VERIFIED]` (directly observed in repository files, non-destructive host/test commands, or official vendor API documentation), `[ASSUMPTION]` (unverified premise requiring stakeholder confirmation before dependent implementation), or `[RECOMMENDATION]` (proposed NEXUS IDE engineering decision aligned with [AGENTS.md](../../AGENTS.md)).

---

## 1. Executive Summary

Transformative adaptation of the Microsoft VS Code (Code-OSS `1.147.0`) repository at `d:\AMC-IDE` into **NEXUS IDE** is **technically feasible (`GO` for Phase 1 upon explicit user approval)** without forking or replacing the native Electron/TypeScript workbench `[VERIFIED]`. Code-OSS already provides battle-tested, MIT-licensed desktop primitives—including sandboxed Electron renderers, `validatedIpcMain` + `MessagePort` IPC channels, DPAPI-backed `ISecretStorageService`, `IBulkEditService` / `MultiDiffEditor`, ConPTY-backed terminal infrastructure with command detection and sandboxing, tree-sitter/LSP diagnostics, MCP client plumbing, and Git worktree/checkpoint patterns—that NEXUS can directly reuse `[VERIFIED]`.

At the same time, inspecting `src/vs/platform/agentHost/`, `src/vs/workbench/contrib/chat/`, and `extensions/copilot/` confirms that upstream VS Code's existing agent infrastructure is structurally unsuited as NEXUS's core brain `[VERIFIED]`. Upstream `AgentService` follows a `"Represent, don't orchestrate"` philosophy tailored to vendor-bound CLIs/SDKs (`@github/copilot-sdk`, `@anthropic-ai/claude-agent-sdk`, `@openai/codex`), ships proprietary Microsoft/GitHub Copilot service URLs in `product.json`, lacks first-class Google Gemini Agent Host integration, and provides neither a provider-independent Dynamic Agent Factory nor a central Master Agent dependency-DAG orchestrator `[VERIFIED]`.

Accordingly, this audit recommends a **Hybrid Native Workbench + Supervised Local Python 3.12+ FastAPI Backend + SQLite** architecture (`[RECOMMENDATION]`): preserve Code-OSS's native Electron workbench and Extension Host intact, add thin native TypeScript workbench/platform contributions (`src/vs/platform/nexus/` and `src/vs/workbench/contrib/nexus/`) for unified chat UX, diff application, OS credential storage, and IDE tool bridging, and isolate the Model Gateway, Master Agent DAG orchestrator, Dynamic Agent Factory, project intelligence index, and policy/audit engine inside a locally supervised Python 3.12+ FastAPI process communicating over an authenticated Windows Named Pipe (or loopback bearer channel) bound to a Win32 Job Object `[RECOMMENDATION]`.

Before Phase 1 compilation can execute on this host (`win32` `x64`), three concrete prerequisites must be addressed `[VERIFIED]`:
1. Host Node.js is `v24.18.0`, whereas `.nvmrc` and `build/npm/preinstall.ts` enforce `>=24.22.1 <25.0.0`—upgrading Node.js to `24.22.1+` is required prior to running `pnpm install`.
2. This is a clean repository checkout with neither `node_modules/` nor `out/` built yet, requiring authorized initial `pnpm install` (downloading pinned `pnpm@12.16.0` and Electron `43.8.9`) and native addon compilation via the already-installed Visual Studio Build Tools 2026 (`MSVC 14.51.36231`) and Windows SDK `10.0.26100.0`.
3. Product branding (`product.json`, Win32 AppIds, icons, and proprietary Copilot/Microsoft endpoints) must be replaced with independent NEXUS branding before distribution.

---

## 2. Repository Findings

### 2.1 Git State, Working Tree & Build Cleanliness

- **Branch & Commit:** On branch `main`, tracking `origin/main` (`https://github.com/microsoft/vscode.git`), clean with respect to upstream at HEAD `b317ae95a36` (`sessions: register the editor window's sessions services (infra, unused) (#348160)`) `[VERIFIED]`.
- **Working Tree Delta:** Exactly one tracked file is modified locally: `AGENTS.md` (161 lines defining the NEXUS IDE mission, product contract, phase gates, and security rules). No files were modified, staged, or deleted during Phase 0 prior to creating `docs/nexus/PHASE_0_AUDIT.md` `[VERIFIED]`.
- **Build Artifact State:** `node_modules/` (`False`), `out/` (`False`), and `docs/` (`False`) do not exist yet in `d:\AMC-IDE`. No pre-built Electron binary exists under `.build/electron/` `[VERIFIED]`.

### 2.2 Version Pins & Workspace Configuration

| Property | Verified Value | Source File |
| :--- | :--- | :--- |
| Repository Name & Version | `code-oss-dev` `1.147.0` (`type: "module"`) | `package.json` `[VERIFIED]` |
| Required Node.js Version | `24.22.1` (enforced same major `24`, `>=24.22.1`) | `.nvmrc`, `build/npm/preinstall.ts`, `remote/package.json` `[VERIFIED]` |
| Package Manager Pin | `pnpm@12.16.0` (`pmOnFail: download`) | `package.json`, `build/package.json`, `remote/package.json`, `pnpm-workspace.yaml` `[VERIFIED]` |
| Electron Native Target | `43.8.9` (`buildFromSource: true`, `msBuildId: "16012121"`) | `package.json` (`nativeBuild`) `[VERIFIED]` |
| TypeScript & Compiler Tooling | `typescript@npm:@typescript/typescript6@^6.0.2`, `@typescript/native@7.1.0-dev.20261105.1` | `package.json` `[VERIFIED]` |
| Linting & Security Static Checks | `oxlint@1.90.0`, `oxlint-tsgolint@7.0.2005`, `eslint.config.js`, `tsec@0.2.7` | `package.json` `[VERIFIED]` |
| Preinstalled Agent/Provider Packages | `@anthropic-ai/sdk@^0.82.0`, `@anthropic-ai/claude-agent-sdk@0.3.304`, `@openai/codex@0.163.0`, `@github/copilot-sdk@1.0.33-preview.0`, `@modelcontextprotocol/sdk@^1.29.0`, `zod@^4.4.3` | `package.json` `[VERIFIED]` |
| Native Build Hook Architecture | `.pnpmfile.mjs` -> `createNativeBuildHooks()` sets `npm_config_*` `extraEnv` across pnpm install roots | `.pnpmfile.mjs`, `build/npm/pnpm/nativeBuildEnv.ts` `[VERIFIED]` |

### 2.3 Source Layering & Repository Conventions

Code-OSS enforces a strict compile-time dependency and environment hierarchy under `src/vs/` `[VERIFIED]`:

- **Core Architectural Layers:** `src/vs/base/` (cross-platform utilities, IPC, sandbox preload) -> `src/vs/platform/` (DI services, configuration, storage, secrets, terminal, sandbox, agentHost) -> `src/vs/editor/` (Monaco text editor, bulk edit, language feature registries) -> `src/vs/workbench/` (browser UI, services, feature `contrib/`, extension host `api/`) `[VERIFIED]`.
- **Desktop & Auxiliary Layers:** `src/vs/code/` hosts Electron Main (`electron-main/`) and workbench HTML/bootstrap (`electron-browser/`); `src/vs/sessions/` sits alongside `src/vs/workbench/` (permitted to import from `workbench`, never vice versa) `[VERIFIED]`.
- **Environment Target Sub-directories:** Within every module, code splits into `common/` (runtime-agnostic), `browser/` (DOM without Node), `worker/` (WebWorker), `node/` (Node.js without Electron UI), `electron-browser/` (sandboxed renderer with `preload.ts` bridge), `electron-main/` (Electron main process), and `electron-utility/` (Electron `UtilityProcess`) `[VERIFIED]`.
- **Automated Layer Guard (`build/checker/layersChecker.ts`):** Enforces via `@typescript/native` AST checking (`pnpm run valid-layers-check`) that `NATIVE_TYPES` (`NativeParsedArgs`, `INativeEnvironmentService`, `INativeHostService`, `IMainProcessService`, etc.) cannot be imported inside `common/`, `browser/`, `worker/`, or `preload*.ts`, and raw Electron `ipcMain` cannot be imported in `electron-main/` or `electron-utility/` (must use `validatedIpcMain`) `[VERIFIED]`.
- **Coding Standards (`.github/copilot-instructions.md`):** Tab indentation; constructor-based Dependency Injection (`createDecorator<T>()`, `IInstantiationService`, non-service parameters before `@IService` parameters); strict `IDisposable` registration (`DisposableStore`, `MutableDisposable`, `DisposableMap`); `vs/nls` `localize()` for all user-visible strings; no `any`/`unknown` without justification; single-line Markdown paragraphs without hard line-wrapping `[VERIFIED]`.

### 2.4 Licensing & Branding Findings

- **Open-Source License:** Root `LICENSE.txt` and `extensions/copilot/LICENSE.txt` are **MIT License** (`Copyright (c) Microsoft Corporation`) `[VERIFIED]`.
- **Proprietary Branding & Upstream Service Coupling in `product.json`:** Current `product.json` embeds Code-OSS / Microsoft branding and proprietary Microsoft/GitHub endpoints that conflict with `AGENTS.md` §3 (`nameShort: "Code - OSS"`, `applicationName: "code-oss"`, `dataFolderName: ".vscode-oss"`, `win32DirName: "Microsoft Code OSS"`, `win32AppUserModelId: "Microsoft.CodeOSS"`, `win32x64AppId` / `win32x64UserAppId` GUIDs, `urlProtocol: "code-oss"`, `defaultChatAgent` wired to `GitHub.copilot` / `https://api.github.com/copilot_internal/*`, `voiceWsUrl: "wss://falcon-caas.mai.microsoft.com/voice-code/api/v1/realtime/voice"`, and Windows/macOS/Linux icons in `resources/`) `[VERIFIED]`.
- **Branding Implication:** NEXUS IDE must mint independent product identifiers, UUIDs, protocol schemes, iconography, and data directories (`product.json` + `resources/`), and detach Microsoft/Copilot default-chat entitlement endpoints `[RECOMMENDATION]`.

---

## 3. Existing Reusable Infrastructure

### 3.1 Code-OSS Subsystem Reuse Inventory

| Subsystem | Inspected Source Paths & Key Symbols | Reuse Verdict for NEXUS IDE |
| :--- | :--- | :--- |
| Electron Main & Window Lifecycle | `src/main.ts`, `src/vs/code/electron-main/main.ts`, `src/vs/code/electron-main/app.ts` (`CodeApplication`), `src/vs/platform/windows/electron-main/windows.ts` (`IWindowsMainService`, `defaultBrowserWindowOptions`), `src/vs/platform/windows/electron-main/windowImpl.ts` (`BaseWindow`), `src/vs/platform/lifecycle/electron-main/lifecycleMainService.ts` (`ILifecycleMainService`) `[VERIFIED]` | **Reuse directly.** Hook NEXUS Python sidecar startup/teardown into `CodeApplication` / `ILifecycleMainService` shutdown lifecycle `[RECOMMENDATION]`. |
| Electron Process Isolation & Utility Processes | `src/vs/platform/utilityProcess/electron-main/utilityProcess.ts` (`UtilityProcess`) `[VERIFIED]` | **Reuse pattern.** Keep Node extension host and PTY host in Electron `UtilityProcess`; pair with dedicated supervisor for Python backend `[RECOMMENDATION]`. |
| Sandboxed IPC & MessagePort Transport | `src/vs/base/parts/sandbox/electron-browser/preload.ts` (`validateIPC` requiring `vscode:` prefix), `src/vs/base/parts/ipc/electron-main/ipcMain.ts` (`validatedIpcMain`), `src/vs/base/parts/ipc/common/ipc.ts` (`IChannel`, `IServerChannel`, `ProxyChannel`), `src/vs/base/parts/ipc/electron-browser/ipc.mp.ts` (`acquirePort`) `[VERIFIED]` | **Reuse directly.** Route all NEXUS renderer-to-main/backend requests through `validatedIpcMain`, `ProxyChannel`, or `MessagePort` using `vscode:nexus*` channel names `[RECOMMENDATION]`. |
| Workbench Contributions, Panes & UI Chrome | `src/vs/workbench/common/contributions.ts` (`registerWorkbenchContribution2`, `WorkbenchPhase`), `src/vs/workbench/browser/parts/views/viewPane.ts` (`ViewPane`), `src/vs/workbench/browser/parts/auxiliarybar/`, `src/vs/workbench/services/views/common/viewsService.ts` (`IViewsService`), `src/vs/workbench/services/statusbar/browser/statusbar.ts` (`IStatusbarService`), `src/vs/platform/quickinput/`, `src/vs/platform/notification/`, `src/vs/platform/configuration/` `[VERIFIED]` | **Reuse directly.** Host the primary NEXUS AI Chat inside a native `ViewPane` (defaulted in the Auxiliary Bar) with statusbar & quick-input integration `[RECOMMENDATION]`. |
| Extension Host | `src/vs/workbench/services/extensions/electron-browser/localProcessExtensionHost.ts` (`NativeLocalProcessExtensionHost`), `src/vs/workbench/api/` `[VERIFIED]` | **Preserve unmodified.** Existing VS Code extensions and language servers continue running undisturbed in their isolated `UtilityProcess` `[RECOMMENDATION]`. |
| File Editing, Workspace & Diff Review | `src/vs/platform/files/common/files.ts` (`IFileService`), `src/vs/workbench/services/textfile/common/textfiles.ts` (`ITextFileService`), `src/vs/workbench/services/workingCopy/common/workingCopyService.ts` (`IWorkingCopyService`), `src/vs/editor/browser/services/bulkEditService.ts` (`IBulkEditService`, `ResourceTextEdit`, `ResourceFileEdit`), `src/vs/workbench/contrib/multiDiffEditor/`, `@parcel/watcher`, `@vscode/ripgrep-universal` `[VERIFIED]` | **Reuse directly.** Apply validated agent edits via `IBulkEditService` (preserving editor undo/dirty-buffer coherence) and review multi-file changes with `MultiDiffEditor` `[RECOMMENDATION]`. |
| Language Services & AST Tooling | `src/vs/editor/common/services/languageFeatures.ts` (`ILanguageFeaturesService`), `src/vs/platform/markers/common/markers.ts` (`IMarkerService`), `src/vs/workbench/services/treeSitter/`, `extensions/typescript-language-features/`, `extensions/json-language-features/`, `extensions/html-language-features/`, `extensions/css-language-features/`, `extensions/markdown-language-features/` `[VERIFIED]` | **Reuse directly via IDE tool bridge.** Expose live LSP diagnostics (`IMarkerService`), definitions/references (`ILanguageFeaturesService`), and tree-sitter CST parsing to NEXUS specialists `[RECOMMENDATION]`. |
| Terminal Execution & Command Safety | `src/vs/workbench/contrib/terminal/browser/terminal.ts` (`ITerminalService`), `src/vs/platform/terminal/node/ptyHostMain.ts`, `src/vs/platform/terminal/node/terminalProcess.ts` (`node-pty`), `src/vs/platform/terminal/common/capabilities/commandDetectionCapability.ts`, `src/vs/platform/terminal/common/autoApprove/` (`autoApproveParseSafety.ts`, `powershellAutoApproveRules.ts`, `cmdDelayedExpansion.ts`, `gitAutoApproveRules.ts`), `src/vs/platform/sandbox/common/terminalSandboxEngine.ts` `[VERIFIED]` | **Reuse directly.** Reuse PTY host, command-exit detection, PowerShell/cmd parse-safety guards, and sandbox rules for NEXUS terminal tools `[RECOMMENDATION]`. |
| Secrets & OS Keychain Encryption | `src/vs/platform/encryption/electron-main/encryptionMainService.ts` (`EncryptionMainService`, Electron `safeStorage`, `KnownStorageProvider.dplib`), `src/vs/platform/secrets/common/secrets.ts` (`ISecretStorageService`, `BaseSecretStorageService`) `[VERIFIED]` | **Reuse directly.** Store OpenAI/Anthropic/Gemini API keys strictly via `ISecretStorageService` encrypted with Windows DPAPI `[RECOMMENDATION]`. |
| Chat, Confirmation & Agent Host | `src/vs/workbench/contrib/chat/` (`IChatService`, `ILanguageModelToolsService`, `ILanguageModelToolsConfirmationService`, `browser/chatEditing/`), `src/vs/platform/agentHost/` (`AgentService`, `AgentHostCheckpointService`, `AgentHostGitService`, `IAgentHostWorktreeIsolation`), `src/vs/sessions/` `[VERIFIED]` | **Selective reuse; do not wrap AgentHost.** Reuse confirmation UX (`ILanguageModelToolsConfirmationService`) and port the `GIT_INDEX_FILE` checkpoint & `git worktree` isolation patterns; replace AgentHost's CLI harness model `[RECOMMENDATION]`. |
| Provider Wire Converters (MIT Reference) | `extensions/copilot/src/extension/byok/vscode-node/` (`openAIProvider.ts`, `anthropicProvider.ts`, `geminiNativeProvider.ts`), `extensions/copilot/src/extension/byok/common/` (`anthropicMessageConverter.ts`, `geminiMessageConverter.ts`, `geminiFunctionDeclarationConverter.ts`) `[VERIFIED]` | **Reference for edge cases.** Reuse tested Gemini JSON-Schema sanitization (`toGeminiFunction`) and Anthropic/OpenAI message mapping patterns inside Python gateway `[RECOMMENDATION]`. |
| MCP Integration | `src/vs/platform/mcp/`, `src/vs/workbench/contrib/mcp/` (`IMcpService`, `IMcpSandboxService`, `mcpElicitationService.ts`), `@modelcontextprotocol/sdk@^1.29.0` `[VERIFIED]` | **Reuse in Phase 5.** Leverage Code-OSS MCP server lifecycle, sandbox gating, and elicitation UI with NEXUS policy enforcement `[RECOMMENDATION]`. |
| Git & SCM Integration | `src/vs/workbench/contrib/scm/`, `extensions/git/`, `src/vs/platform/agentHost/node/agentHostCheckpointService.ts`, `src/vs/platform/agentHost/node/shared/worktreeIsolation.ts` `[VERIFIED]` | **Reuse & adapt.** Use native Git extension for user SCM and adopt shadow-index checkpointing + per-task worktrees for multi-agent isolation `[RECOMMENDATION]`. |

### 3.2 Why Upstream `AgentHost` Cannot Serve as NEXUS Core

Inspecting `src/vs/platform/agentHost/AGENTS.md`, `claude/claudeAgent.ts`, and `codex/codexAgent.ts` reveals four structural mismatches with `AGENTS.md` §3–§6 `[VERIFIED]`:

1. **Vendor-CLI Coupling:** `AgentHost` is built around `"Represent, don't orchestrate"` (`src/vs/platform/agentHost/AGENTS.md` line 37), delegating planning, tool loops, and state directly to `@github/copilot-sdk`, `@anthropic-ai/claude-agent-sdk`, and `@openai/codex` binaries. It cannot enforce a unified Master Agent DAG across providers `[VERIFIED]`.
2. **Missing Google Gemini Agent Harness:** `src/vs/platform/agentHost/node/` contains `claude/`, `codex/`, and `copilot/` harnesses only; Google Gemini exists solely as a passive BYOK chat endpoint in `extensions/copilot/src/extension/byok/vscode-node/geminiNativeProvider.ts` `[VERIFIED]`.
3. **No Dynamic Agent Factory or Provider-Independent Registry:** Upstream harnesses tie subagent mechanics to provider-specific runtimes rather than a single validated `AgentDefinition` schema with capability-based dynamic model routing `[VERIFIED]`.
4. **Copilot Entitlement Coupling:** `product.json` (`defaultChatAgent`) and several chat registration points assume GitHub Copilot accounts/CAPI endpoints unless cleanly decoupled `[VERIFIED]`.

---

## 4. OpenAI Integration Feasibility

All findings below reflect official OpenAI Platform documentation (`platform.openai.com`) `[VERIFIED]`. Consumer ChatGPT subscriptions (Plus, Pro, Team) do **not** provide API credits, API keys, or programmatic access (`[VERIFIED]` / `AGENTS.md` §7).

| Capability Area | Official OpenAI Specification & Verified Constraints | NEXUS Adapter Implications (`[RECOMMENDATION]`) |
| :--- | :--- | :--- |
| Authentication | Standard HTTP Bearer token (`Authorization: Bearer <OPENAI_API_KEY>`); optional `OpenAI-Organization` and `OpenAI-Project` headers; official Python SDK `openai` (`AsyncOpenAI`) `[VERIFIED]`. | Authenticate exclusively via user-supplied API key stored in `ISecretStorageService`; validate with lightweight `GET /v1/models` probe `[RECOMMENDATION]`. |
| Primary Inference Endpoints | **Responses API** (`POST /v1/responses`) is the primary agentic endpoint superseding Chat Completions for multi-turn tools, reasoning, and built-in capabilities; **Images API** (`POST /v1/images/generations`) or Responses `image_generation` tool handles image generation `[VERIFIED]`. | Use `POST /v1/responses` as primary inference transport; route Image Generation specialist exclusively through dedicated image endpoint/tool `[RECOMMENDATION]`. |
| Model Discovery | `GET https://api.openai.com/v1/models` returns `{ id, object, created, owned_by }`. **Verified limitation:** `/v1/models` does NOT return `context_window`, `max_output_tokens`, pricing, vision, reasoning, or tool-calling flags `[VERIFIED]`. | Poll `GET /v1/models` dynamically to verify live account availability; intersect with a versioned Gateway capability/pricing overlay and explicitly tag unlisted models' metadata as `unknown` `[RECOMMENDATION]`. |
| Streaming Responses | Strict typed Server-Sent Events (`stream=True`) emitting granular events (`response.created`, `response.output_item.added`, `response.output_text.delta`, `response.reasoning_summary_text.delta`, `response.function_call_arguments.delta`, `response.completed`, `response.failed`, `error`) `[VERIFIED]`. | Normalize SSE chunks directly into NEXUS `StreamEvent`s (`text_delta`, `thinking_summary_delta`, `tool_call_delta`, `usage_final`) with `AbortController` / httpx cancellation `[RECOMMENDATION]`. |
| Tool / Function Calling | Custom JSON Schema tools (`strict: true` supported), `parallel_tool_calls`, `tool_choice` (`auto`, `required`, `none`, or specific function), and `tool_search` deferral on supported frontier models `[VERIFIED]`. | Pass NEXUS-approved tool definitions strictly via typed JSON Schema (`strict: true` where schema satisfies strict subset) and execute loops locally under Master Agent policy `[RECOMMENDATION]`. |
| Structured Outputs | CFG-enforced JSON Schema adherence via `text.format: { type: "json_schema", name, schema, strict: true }` `[VERIFIED]`. | Require strict JSON Schema outputs for Master Agent DAG plans, Specialist handoff `TaskArtifact`s, and Agent Factory definitions, validated with Pydantic v2 `[RECOMMENDATION]`. |
| Reasoning Capabilities | Reasoning-capable models (e.g., GPT-5/GPT-6 and o-series families) accept `reasoning: { effort: "low" \| "medium" \| "high" }` and optional reasoning summaries; supports stateless encrypted reasoning state (`store: false` with `include: ["reasoning.encrypted_content"]`) or `previous_response_id` `[VERIFIED]`. | Prefer `store: false` + encrypted reasoning item round-tripping for local privacy/ZDR friendliness; map subtask complexity tier to `reasoning.effort` only on capability-verified models `[RECOMMENDATION]`. |
| Token Usage & Cost Tracking | Response `usage` object reports `input_tokens`, `input_tokens_details.cached_tokens`, `output_tokens`, `output_tokens_details.reasoning_tokens` (billed as output tokens), and `total_tokens`. API does not return USD cost `[VERIFIED]`. | Track exact token breakdowns in SQLite `usage_records`; compute estimated USD from versioned pricing table or mark `cost_usd = null` (`unknown`) if pricing entry is absent `[RECOMMENDATION]`. |
| Rate Limits & Backoff | Enforced per org/project across RPM, RPD, TPM, TPD, and IPM; returned in headers (`x-ratelimit-limit-requests`, `x-ratelimit-remaining-requests`, `x-ratelimit-reset-requests`, `x-ratelimit-limit-tokens`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-tokens`, `x-ratelimit-*-project-tokens`) plus `Retry-After` on HTTP `429` `[VERIFIED]`. | Parse `x-ratelimit-*` headers on every response into Gateway token-bucket telemetry so the router proactively avoids throttled models `[RECOMMENDATION]`. |

---

## 5. Claude Integration Feasibility

All findings below reflect official Anthropic documentation (`docs.anthropic.com` / `platform.claude.com`) and the installed `@anthropic-ai/sdk@^0.82.0` patterns in `extensions/copilot/src/extension/byok/vscode-node/anthropicProvider.ts` `[VERIFIED]`. Consumer Claude.ai Pro/Max subscriptions do **not** provide API access `[VERIFIED]`.

| Capability Area | Official Anthropic Specification & Verified Constraints | NEXUS Adapter Implications (`[RECOMMENDATION]`) |
| :--- | :--- | :--- |
| Authentication | `x-api-key: <ANTHROPIC_API_KEY>`, mandatory `anthropic-version` header (e.g., `2026-10-21`), optional `anthropic-workspace-id` / `anthropic-beta` headers; official Python SDK `anthropic` (`AsyncAnthropic`) `[VERIFIED]`. | Store `x-api-key` in DPAPI-backed `ISecretStorageService`; validate via `GET /v1/models` `[RECOMMENDATION]`. |
| Primary Inference Endpoints | **Messages API** (`POST https://api.anthropic.com/v1/messages`) and pre-flight token counting (`POST /v1/messages/count_tokens`) `[VERIFIED]`. | Use `POST /v1/messages` for all turns and optional `/v1/messages/count_tokens` before dispatching large context bundles `[RECOMMENDATION]`. |
| Model Discovery | Paginated `GET https://api.anthropic.com/v1/models` returns `{ data: [{ id, type, display_name, created_at, max_input_tokens?, max_output_tokens? }], has_more, first_id, last_id }` `[VERIFIED]`. | Discover live org-enabled models dynamically; enrich with versioned capability metadata (thinking mode, vision, pricing), marking unknown attributes `unknown` `[RECOMMENDATION]`. |
| Streaming Responses | Typed SSE stream (`message_start`, `content_block_start`, `content_block_delta` with `text_delta` / `input_json_delta` / `thinking_delta` / `signature_delta`, `content_block_stop`, `message_delta`, `message_stop`, `ping`, `error`) `[VERIFIED]`. | Accumulate incremental `input_json_delta` tool arguments and preserve both `thinking_delta` text and `signature_delta` signatures on assistant turn blocks `[RECOMMENDATION]`. |
| Tool / Function Calling | `tools: [{ name, description, input_schema }]` + `tool_choice` (`auto`, `any`, `tool`, `none`); model emits `tool_use` blocks and caller replies with `tool_result` blocks (`is_error`). **Constraint:** Forced `tool_choice` (`any` or named `tool`) is incompatible with enabled thinking; sampling controls (`temperature`, `top_p`, `top_k`) are deprecated/restricted on newer Claude models or when thinking is active `[VERIFIED]`. | Enforce parameter compatibility inside `AnthropicAdapter` before dispatch (automatically omit incompatible sampling overrides and avoid forced `tool_choice` when thinking is enabled) `[RECOMMENDATION]`. |
| Structured Outputs | Schema-constrained responses via `output_config.format` plus JSON-Schema-constrained `tool_use` inputs `[VERIFIED]`. | Use `output_config.format` (or strict single-tool fallback for legacy models) validated by Pydantic v2 `[RECOMMENDATION]`. |
| Reasoning Capabilities | Manual Extended Thinking (`thinking: { type: "enabled", budget_tokens: N }` where `N >= 1024` and `< max_tokens`) and Adaptive Thinking / effort levels on newer Claude families; thinking tokens consume `max_tokens`. **Critical invariant:** `thinking` and `redacted_thinking` blocks (with cryptographic `signature`) must be echoed back unmodified during multi-turn tool execution `[VERIFIED]`. | Persist full raw provider `ContentBlock` structures (`thinking` + `signature` + `redacted_thinking`) in session turn history and strip them only across provider boundaries `[RECOMMENDATION]`. |
| Image Generation Support | Anthropic Claude offers vision/PDF **input** but **no native image-generation model** `[VERIFIED]`. | If the user selects Anthropic and requests an Image Generation task, the Master Agent must fail fast with `CAPABILITY_UNSUPPORTED` rather than silently calling OpenAI/Gemini `[RECOMMENDATION]`. |
| Token Usage & Rate Limits | `usage` includes `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, and `cache_read_input_tokens` (explicit `cache_control: { type: "ephemeral" }`). Headers expose `anthropic-ratelimit-requests-{limit,remaining,reset}`, `anthropic-ratelimit-input-tokens-{limit,remaining,reset}`, `anthropic-ratelimit-output-tokens-{limit,remaining,reset}`, and `retry-after`; returns `429` (rate limit) and `529` (`overloaded_error`) `[VERIFIED]`. | Enable prompt-cache breakpoints on stable system prompts/tool schemas to cut cost and ITPM consumption; treat `529` identically to transient `429` with jittered backoff `[RECOMMENDATION]`. |

---

## 6. Gemini Integration Feasibility

All findings below reflect official Google Gemini API documentation (`ai.google.dev`) and the installed `@google/genai` integration in `extensions/copilot/src/extension/byok/vscode-node/geminiNativeProvider.ts` and `common/geminiFunctionDeclarationConverter.ts` `[VERIFIED]`. Consumer Gemini Advanced / Google One AI Premium subscriptions do **not** include Developer API quota `[VERIFIED]`.

| Capability Area | Official Google Gemini Specification & Verified Constraints | NEXUS Adapter Implications (`[RECOMMENDATION]`) |
| :--- | :--- | :--- |
| Authentication | Developer API key via `x-goog-api-key: <GEMINI_API_KEY>` HTTP header (prefer header over `?key=` query param to prevent URL/proxy log leakage); official unified Python SDK `google-genai`. **Billing privacy distinction:** Free Tier usage may be used for product improvement by Google whereas Paid Tier billing enforces stricter data privacy `[VERIFIED]`. Vertex AI (Google Cloud OAuth 2.0 / ADC) is an optional enterprise path. | Default to Gemini Developer API key in `ISecretStorageService` via `x-goog-api-key` header; surface a clear privacy notice in Provider Settings distinguishing Free vs Paid AI Studio billing tiers; defer Vertex AI ADC to Phase 2+ enterprise expansion `[RECOMMENDATION]`. |
| Primary Inference Endpoints | `POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`, `:streamGenerateContent?alt=sse`, and `:countTokens` `[VERIFIED]`. | Use `google-genai` async client over HTTPS SSE for generation, streaming, and pre-flight token counting `[RECOMMENDATION]`. |
| Model Discovery | `GET /v1beta/models` exposes the richest native metadata among all three providers: `name`, `baseModelId`, `version`, `displayName`, `description`, `inputTokenLimit`, `outputTokenLimit`, `supportedGenerationMethods` (e.g. `generateContent`, `predict`, image generation methods), and `thinking` metadata `[VERIFIED]`. | Hydrate `inputTokenLimit`, `outputTokenLimit`, and `supportedGenerationMethods` directly from live discovery; supplement only pricing/specialized flags via Gateway overlay `[RECOMMENDATION]`. |
| Streaming Responses | SSE chunks of `GenerateContentResponse` containing `candidates[].content.parts[]` (text, `thought: true` reasoning parts, `functionCall`, `thoughtSignature`) and `usageMetadata` `[VERIFIED]`. | Separate `thought=True` parts from user-visible text parts into NEXUS `thinking_delta` trace events `[RECOMMENDATION]`. |
| Tool / Function Calling | `tools: [{ functionDeclarations }]` + `toolConfig.functionCallingConfig` (`AUTO`, `ANY`, `NONE`, `allowedFunctionNames`). **Critical constraints:** (1) Gemini rejects certain full JSON Schema constructs unless normalized (verified in `geminiFunctionDeclarationConverter.ts`); (2) thinking models emit `thoughtSignature` on `functionCall` parts which **must** be preserved verbatim in the subsequent multi-turn `functionResponse` history `[VERIFIED]`. | Port `toGeminiFunction` schema normalizer (`anyOf`/`oneOf`/`allOf` flattening, `$schema`/`additionalProperties` cleanup) and store opaque `thoughtSignature` tokens verbatim on tool-call turn records `[RECOMMENDATION]`. |
| Structured Outputs | `generationConfig: { responseMimeType: "application/json", responseSchema: ... }` with native Pydantic support in `google-genai` `[VERIFIED]`. | Use native `responseSchema` for structured orchestration outputs; verify schema compatibility when combined with `tools` `[RECOMMENDATION]`. |
| Reasoning Capabilities | `generationConfig.thinkingConfig`: `includeThoughts: true` plus `thinkingBudget` (token count) or `thinkingLevel` (`"LOW"`, `"MEDIUM"`, `"HIGH"`) depending on model family `[VERIFIED]`. | Map Gateway reasoning tier to `thinkingLevel` or `thinkingBudget` per discovered model capability metadata `[RECOMMENDATION]`. |
| Image Generation Support | Official Gemini / Imagen models discovered via `/v1beta/models` support native image output / generation `[VERIFIED]`. | Expose Image Generation capability dynamically only when live `/v1beta/models` returns an eligible image-capable model for the user's API key `[RECOMMENDATION]`. |
| Token Usage & Rate Limits | `usageMetadata` returns `promptTokenCount`, `candidatesTokenCount`, `thoughtsTokenCount`, `cachedContentTokenCount`, and `totalTokenCount`. Rate limits span RPM, TPM, RPD (`429 RESOURCE_EXHAUSTED` with `RetryInfo`, `503 UNAVAILABLE`). Unlike OpenAI/Anthropic, `200 OK` responses do not reliably carry remaining-quota HTTP headers `[VERIFIED]`. | Maintain local sliding-window RPM/TPM estimators in `GeminiAdapter` updated from `usageMetadata`, and honor `RetryInfo` delays on `429`/`503` `[RECOMMENDATION]`. |

---

## 7. Proposed Architecture

### 7.1 Backend Integration Comparison

| Evaluation Criterion | Option A: Pure TypeScript in Electron `UtilityProcess` | Option B: Native TypeScript Workbench + Local Python 3.12+ FastAPI + SQLite (`[RECOMMENDATION]`) | Option C: Distributed Services (Docker / Redis / PostgreSQL) |
| :--- | :--- | :--- | :--- |
| Alignment with `AGENTS.md` §4 | Partial (rejects proposed Python/FastAPI/Pydantic/SQLAlchemy stack) | **Full alignment** (`AGENTS.md` §4 explicitly proposes Python 3.12+, FastAPI, Pydantic, SQLAlchemy, SQLite) | Over-engineered (violates §4 rule against premature Redis/PostgreSQL) |
| Schema & Structured Output Ergonomics | Good (`zod`), weaker Python AI SDK parity | **Excellent** (Pydantic v2 native schemas shared across FastAPI, SQLAlchemy DTOs, and OpenAI/Anthropic/Gemini Python SDKs) | Good, but duplicated operational complexity |
| Failure & Memory Isolation | Good (`UtilityProcess`), shares V8 heap limits with Node tooling | **Strongest** (separate OS process with Win32 Job Object lifecycle binding; Python memory/crash cannot destabilize Code-OSS UI) | High isolation, high operational fragility on desktop |
| Windows Desktop Setup & Packaging | Simplest (Node only, `@vscode/sqlite3` already in repo) | Moderate (local `.venv` in dev; embeddable Python runtime bundled in Phase 8 InnoSetup) | Poor (requires Docker/daemon management on end-user Windows PCs) |
| Code-OSS Workbench Preservation | Preserved | **Preserved 100%** (workbench stays pure TypeScript; zero `workbench.html` CSP relaxation) | Preserved |
| Security Boundary Clarity | Good | **Very Clean** (Electron Main owns DPAPI secrets & OS boundaries; Python sidecar runs unprivileged workspace orchestration over authenticated Named Pipe) | Complex network/container ACLs |

**Architectural Decision (`[RECOMMENDATION]`):** Select **Option B — Hybrid Native Code-OSS TypeScript Workbench + Supervised Local Python 3.12+ FastAPI AI Backend + SQLite (WAL + FTS5)**. Electron's `workbench.html` CSP (`connect-src 'self' https: ws:`) forbids arbitrary cleartext `http://127.0.0.1` fetches from the renderer `[VERIFIED]`; therefore, the renderer communicates **only** with Electron Main / Host Bridge over `validatedIpcMain` / `MessagePort`, and Electron Main (or an Electron `UtilityProcess` bridge) proxies typed REST/WebSocket frames over an authenticated **Windows Named Pipe** (`\\.\pipe\nexus-engine-<user-hash>-<instance-id>`) with owner-only ACLs (or `127.0.0.1:0` loopback with a 256-bit `stdin`-injected Bearer secret as POSIX/cross-platform fallback) `[RECOMMENDATION]`.

### 7.2 High-Level System Architecture

```mermaid
flowchart TB
    subgraph Renderer["Electron Sandboxed Renderer (sandbox=true, contextIsolation=true)"]
        ChatUI["NEXUS Unified Chat ViewPane"]
        TraceUI["Execution Trace and DAG Inspector"]
        ApprovalUI["Approval Gate and MultiDiff Review"]
        IDETools["IDE Tool Executor (IBulkEditService, IMarkerService, ITerminalService)"]
    end

    subgraph Main["Electron Main Process (src/vs/platform/nexus/electron-main)"]
        ValidIPC["validatedIpcMain / ProxyChannel"]
        Secrets["ISecretStorageService (Windows DPAPI)"]
        Supervisor["Python Sidecar Supervisor (Win32 Job Object)"]
    end

    subgraph Backend["Python 3.12+ FastAPI Backend (nexus-backend/)"]
        API["Versioned FastAPI /v1 REST + WebSocket"]
        Master["Master Agent and DAG Orchestrator"]
        Factory["Dynamic Agent Factory and Registry"]
        Gateway["Unified Model Gateway"]
        Intel["Project Indexer and Memory"]
        Policy["Policy Engine, Redactor and Audit Log"]
        DB["SQLite (WAL + FTS5) via SQLAlchemy 2.0 Async"]
    end

    subgraph Providers["Official Provider APIs (HTTPS)"]
        OAI["OpenAI Responses API"]
        ANT["Anthropic Messages API"]
        GEM["Google Gemini v1beta API"]
    end

    ChatUI --> ValidIPC
    TraceUI --> ValidIPC
    ApprovalUI --> ValidIPC
    IDETools --> ValidIPC
    ValidIPC --> Supervisor
    Secrets -->|"Ephemeral session key sync"| Supervisor
    Supervisor -->|"Named Pipe + 256-bit stdin token"| API
    API --> Master
    Master --> Factory
    Master --> Gateway
    Master --> Intel
    Master --> Policy
    API -->|"Reverse RPC tool requests"| Supervisor
    Master --> DB
    Factory --> DB
    Intel --> DB
    Policy --> DB
    Gateway --> OAI
    Gateway --> ANT
    Gateway --> GEM
```

### 7.3 Proposed Directory Strategy

```text
d:\AMC-IDE\
├── docs\nexus\
│   ├── PHASE_0_AUDIT.md                     # This Phase 0 audit report
│   └── PROGRESS.md                          # Version-controlled phase & test tracker (Phase 1)
├── src\vs\platform\nexus\                   # Platform DI contracts & Electron Main sidecar supervision
│   ├── common\                              # Pure interfaces, DTOs, protocol versioning (zero NATIVE_TYPES)
│   ├── browser\                             # Renderer channel proxies
│   └── electron-main\                       # Sidecar supervisor, DPAPI key bridge, Win32 Job Object wrapper
├── src\vs\workbench\contrib\nexus\          # Native workbench UI & IDE tool bridge
│   ├── browser\                             # Unified Chat ViewPane, Provider selector, Trace tree, Approval UI
│   ├── common\                              # Workbench nexus state & tool contracts
│   └── test\                                # Unit & integration tests (Mocha TDD)
└── nexus-backend\                           # Isolated Python 3.12+ package (Phase 2+)
    ├── pyproject.toml
    └── src\nexus_backend\
        ├── api\                             # Versioned FastAPI routes (/v1/...) & WebSocket event stream
        ├── master_agent\                    # Intent triage, complexity estimator, DAG planner, verifier
        ├── orchestrator\                    # Parallel TaskGroup scheduler, Git worktree coordinator
        ├── agent_factory\                   # Validation gates, AgentRegistry, versioning & performance metrics
        ├── model_gateway\                   # OpenAI, Anthropic, Gemini adapters, capability router, rate limiter
        ├── intelligence\                    # Bounded context retriever, symbol/git indexer, invalidated memory
        ├── tools\                           # Typed tool registry, IDE RPC client, controlled execution wrappers
        ├── security\                        # Policy engine, secret redactor, hash-chained audit logger
        └── storage\                         # SQLAlchemy 2.0 async models & SQLite WAL/FTS5 migrations
```

---

## 8. Master Agent Design

The **Master Agent** (`nexus_backend/master_agent/`) acts as the single authoritative coordinator for every user request `[RECOMMENDATION]`. Specialists are strictly scoped task executors that cannot alter the user objective, selected provider, or security policy (`AGENTS.md` §5) `[VERIFIED]`.

```mermaid
flowchart TD
    Req["1. User Request + Selected Provider"] --> Triage["2. Intent and Ambiguity Triage"]
    Triage -->|"Needs clarification"| AskUser["Emit Clarification Prompt and Pause"]
    Triage -->|"Clear intent"| Context["3. Bounded Project Context Retrieval"]
    Context --> Complexity["4. Complexity, Risk and Budget Estimation"]
    Complexity -->|"Tier 0 direct answer"| Direct["Single-pass Synthesis"]
    Complexity -->|"Tier 1-3 execution"| Decompose["5. Subtask Decomposition and DAG Generation"]
    Decompose --> ValidateDAG{"Valid DAG and Disjoint Write Scopes?"}
    ValidateDAG -->|"Cycle or conflict"| Replan["Revise Decomposition / Serialize Edges"]
    Replan --> ValidateDAG
    ValidateDAG -->|"Valid"| Match["6. Specialist Selection + 7. Dynamic Factory if Needed"]
    Match --> Route["8. Gateway Capability Model Routing (Selected Provider Only)"]
    Route --> GateCheck{"Approval Gate Triggered?"}
    GateCheck -->|"Yes"| WaitApprove["Request Explicit User Approval"]
    WaitApprove -->|"Approved"| Exec
    WaitApprove -->|"Denied"| Cancel["Abort / Adjust Plan Truthfully"]
    GateCheck -->|"No"| Exec["9. Parallel Execution in Isolated Git Worktrees"]
    Exec --> Handoff["10. Typed TaskArtifact Handoff to Dependent Nodes"]
    Handoff --> Verify["11. Pre-Merge Checkpoint, Diff Review, Lint/Type/Tests"]
    Verify -->|"Verification fails"| Recover{"12. Failure Recovery Policy"}
    Recover -->|"Retryable / Self-fix within budget"| Exec
    Recover -->|"Budget exhausted / Fatal"| ReportFail["Rollback to Checkpoint and Report Failure"]
    Verify -->|"All gates passed"| Integrate["Merge Worktrees and Deliver Truthful Summary"]
```

### 8.1 Core Pipeline Contracts

1. **Request Understanding & Ambiguity Triage:** Classifies task intent (`qa_explain`, `code_change`, `debug_fix`, `refactor`, `research`, `image_gen`, `devops_exec`) and detects underspecified destructive requests before allocating write worktrees.
2. **Complexity, Risk & Token/Latency Budgeting:** Assigns a complexity tier (`Tier 0`: direct answer without specialist DAG; `Tier 1`: single specialist; `Tier 2`: multi-specialist DAG; `Tier 3`: security-sensitive or multi-module refactor requiring approval gates and mandatory verification) with hard bounds on `max_llm_calls`, `max_tokens`, `max_wall_time_sec`, and `max_retries`.
3. **Bounded Project Context Retrieval:** Pulls only relevant symbol definitions, dependency imports, active diagnostics (`IMarkerService`), Git diff summary, and invalidated memory fragments within a strict token budget rather than stuffing entire files or directories into prompts (`AGENTS.md` §11).
4. **Task Decomposition & DAG Validation:** Emits a Pydantic-validated `TaskDAG` of `SubtaskSpec` nodes (`task_id`, `objective`, `required_capabilities`, `read_scope_globs`, `write_scope_globs`, `allowed_tools`, `dependencies`, `verification_commands`, `approval_gates`, `timeout_sec`, `retry_budget`). Validates acyclicity via Kahn's topological sort and inspects `write_scope_globs` across concurrent DAG branches—any overlapping write paths automatically insert a serializing dependency edge or assign separate Git worktrees.
5. **Specialist Matching & Dynamic Creation:** Scores active specialists in `AgentRegistry` by domain capability match, tool overlap, and historical pass rate; invokes `DynamicAgentFactory` only when existing specialists lack a required domain profile.
6. **Provider-Honoring Model Routing:** Calls `ModelGateway.select_model(provider=session.provider, requirements=specialist.capability_requirements, complexity=task.complexity)`—never changing the user's chosen provider (`AGENTS.md` §7).
7. **Parallel Execution & Isolated Worktrees:** Runs ready DAG nodes concurrently via `asyncio.TaskGroup` capped by provider concurrency/TPM semaphores. Concurrent mutating nodes execute inside isolated temporary Git worktrees (`git worktree add` + `nexus/task/<run-id>/<node-id>` branch, adapting `src/vs/platform/agentHost/node/shared/worktreeIsolation.ts` patterns) `[RECOMMENDATION]`.
8. **Typed Handoffs & Hub-and-Spoke Communication:** Downstream tasks receive validated `TaskArtifact` summaries (changed paths, symbol signatures, test output hashes, error traces) rather than bloated raw histories. All specialist escalations route through the Master Agent.
9. **Integration, Verification & Failure Recovery:** Captures a pre-integration Git checkpoint, applies non-conflicting worktree patches cleanly via `IBulkEditService`/Git merge, runs declared verification commands (`oxlint`, `tsc`, unit tests), optionally triggers a `Code Review` / `Security` specialist audit, and handles failures deterministically:
   - *Transient HTTP `429`/`5xx`/timeout:* Exponential backoff + intra-provider model fallback inside Gateway.
   - *Tool/Test assertion failure:* Bounded self-repair cycle (`Debugging` / `Testing` specialist) inside the isolated worktree with error evidence.
   - *Unrecoverable conflict, approval denial, or budget exhaustion:* Abort downstream dependent nodes, preserve user working changes, and roll back isolated worktree mutations cleanly while surfacing exact diagnostics in the expandable trace.

---

## 9. Dynamic Agent Factory Design

Specialists are **capability profiles**, never provider-bound or model-hardcoded wrappers (`AGENTS.md` §6) `[VERIFIED]`.

### 9.1 Canonical `AgentDefinition` Schema

- **Identity & Versioning:** `agent_id` (UUID), `slug` (immutable lowercase key), `version` (SemVer string), `content_hash` (SHA-256 of canonical JSON), `lifecycle` (`builtin` | `permanent` | `temporary`), `status` (`draft` | `active` | `deprecated` | `retired`).
- **Role & Capability Requirements:** `role`, `description`, `system_prompt_template`, and provider-neutral `capability_requirements` (`reasoning_tier`: `none | low | medium | high`, `modalities`: `[text, vision_input, image_generation]`, `requires_tool_calling`, `requires_structured_output`, `min_context_window`, `latency_priority`).
- **Least-Privilege Scope & Policies:** `allowed_tools` (allowlist of typed tool names), `filesystem_policy` (`read_globs`, `write_globs`, `deny_sensitive_paths: true`), `network_policy` (`none | docs_only | approved_domains`), `approval_overrides` (may only *tighten*—never loosen—session security policy).
- **Typed I/O & Execution Budgets:** JSON Schema `input_schema` & `output_schema`, `validation_criteria` (required exit checks), `max_turns`, `timeout_sec`, `max_tokens_per_run`, `max_retries`.

### 9.2 Initial Planned Specialist Role Blueprints (Unimplemented)

Per `AGENTS.md` §6, **none of these specialists exist or work in Phase 0**; they represent planned Phase 4 blueprints `[RECOMMENDATION]`: `Software Architect`, `Frontend`, `Backend`, `Database`, `UI/UX`, `Research`, `Image Generation` (strictly requires verified image-generation model capability on the active provider), `QA`, `Testing`, `Debugging`, `Security`, `DevOps`, `Documentation`, and `Code Review`.

### 9.3 Five-Stage Validation & Lifecycle Governance

Every permanent or dynamically synthesized temporary specialist passes five deterministic gates in `AgentValidator` before entry into `AgentRegistry` (`agents`, `agent_versions`, `agent_runs` SQLite tables) `[RECOMMENDATION]`:

1. **Structural Schema Validation:** Pydantic v2 validation of `AgentDefinition`, JSON Schema validity of `input_schema`/`output_schema`, and tool allowlist integrity.
2. **Provider-Independence Gate:** Rejects any definition embedding vendor names, hardcoded model IDs (e.g., `gpt-*`, `claude-*`, `gemini-*`), or vendor-specific API flags.
3. **Privilege Attenuation Gate:** Verifies `agent.allowed_tools ⊆ session.policy.allowed_tools`, `agent.write_globs ⊆ subtask.write_scope_globs`, and rejects any attempt to bypass mandatory approval gates or access outside workspace.
4. **Prompt Safety Gate:** Ensures untrusted repository text, logs, or external web payloads are never interpolated raw into the specialist's privileged `system_prompt_template` (must arrive strictly as tagged user/context data).
5. **Active-Provider Feasibility Gate:** Queries `ModelGateway` for the user's currently selected provider to verify at least one eligible, non-exhausted model satisfies `capability_requirements` (e.g., surfacing an explicit unsupported-capability diagnostic if `Image Generation` is requested while `Anthropic` is selected).

Temporary specialists created for niche tasks default to `run_scoped` retention (auto-expired after run completion) and are eligible for promotion to `permanent` versioned `v1.0.0` specialists only after verified pass-rate evidence (`agent_runs` tracking `pass_rate`, `avg_tokens`, `avg_latency_ms`, `retry_rate`, and `diff_acceptance_rate`) plus user confirmation `[RECOMMENDATION]`.

---

## 10. Model Gateway Design

The **Model Gateway** (`nexus_backend/model_gateway/`) decouples all agents from vendor SDKs while honoring the user's selected provider (`OpenAI`, `Anthropic`, or `Google Gemini`) `[RECOMMENDATION]`.

```mermaid
classDiagram
    class IModelGateway {
        +connect(provider, credential) ConnectionStatus
        +disconnect(provider) void
        +discoverModels(provider, forceRefresh) List~ModelDescriptor~
        +selectModel(provider, requirements, complexity, estTokens) ModelDescriptor
        +streamCompletion(request, cancelToken) AsyncIterator~StreamEvent~
        +generateImage(request, cancelToken) ImageResult
    }
    class IProviderAdapter {
        <<interface>>
        +providerId: ProviderId
        +validateCredentials(secret) AuthResult
        +listModels() List~RawModelInfo~
        +stream(normalizedReq, cancelToken) AsyncIterator~StreamEvent~
        +parseRateLimits(headers, error) RateLimitState
    }
    class OpenAIAdapter {
        +endpoint: "api.openai.com/v1/responses"
        +preservesEncryptedReasoning: true
    }
    class AnthropicAdapter {
        +endpoint: "api.anthropic.com/v1/messages"
        +preservesThinkingSignatures: true
    }
    class GeminiAdapter {
        +endpoint: "generativelanguage.googleapis.com/v1beta"
        +preservesThoughtSignatures: true
    }
    class CapabilityRegistry {
        +mergeLiveWithOverlay(liveModels) List~ModelDescriptor~
    }
    class ModelRouter {
        +scoreCandidates(candidates, reqs, telemetry) RankedModel
    }

    IModelGateway --> IProviderAdapter : isolates per provider
    IProviderAdapter <|.. OpenAIAdapter
    IProviderAdapter <|.. AnthropicAdapter
    IProviderAdapter <|.. GeminiAdapter
    IModelGateway --> CapabilityRegistry
    IModelGateway --> ModelRouter
```

### 10.1 Dynamic Discovery, Honest Metadata & Routing Algorithm

- **Discovery & Provenance:** Each adapter periodically queries its live official `/models` endpoint (short-TTL cache, force-refreshable from settings). Every field in `ModelDescriptor` carries provenance (`live_api`, `verified_overlay`, or `unknown`). Never synthesize missing context limits, image generation support, or pricing as verified facts `[RECOMMENDATION]`.
- **Two-Stage Automatic Model Selection (`ModelRouter`):**
  1. **Hard Eligibility Filter (Zero Cross-Provider Fallback):** Restrict pool strictly to `model.provider == session.selected_provider` and `model.status == AVAILABLE` (not tripped by circuit breaker), then filter out any model failing required capabilities (`tools`, `structured_outputs`, `vision_input`, `image_generation`, `min_context_window >= estimated_input_tokens * 1.25`, `reasoning_tier`). If zero models remain, return a structured `NO_ELIGIBLE_MODEL` error to the Master Agent (`AGENTS.md` §7: never silently switch providers).
  2. **Multi-Objective Scoring:** Rank eligible candidates using a weighted utility function balancing:
     - *Capability Fit:* Prefer the lightest tier meeting `required_reasoning_tier` (avoids burning frontier reasoning budgets on `Tier 1` lint/documentation tasks).
     - *Context & Output Headroom:* Margin between `max_input_tokens` and `estimated_input_tokens`.
     - *Rate-Limit & Latency Health:* Real-time remaining RPM/TPM headroom from `x-ratelimit-*` / `anthropic-ratelimit-*` headers or Gemini local sliding-window estimator + rolling EWMA TTFT/error rate.
     - *Relative Cost Tier:* Prefer lower cost tier among equally qualified candidates.

### 10.2 Normalized Streaming, Reasoning Continuation & Error Taxonomy

- **Normalized `StreamEvent` Union:** `MessageStart`, `ThinkingDelta`, `TextDelta`, `ToolCallStart`, `ToolCallArgsDelta`, `ToolCallReady`, `OpaqueStateToken` (captures OpenAI encrypted reasoning items, Anthropic `thinking` cryptographic `signature`s, and Gemini `thoughtSignature`s so multi-turn tool loops preserve provider invariants), `UsageSummary`, and `TerminalError`.
- **Unified Error Classification & Retry Policy:**
  - `AUTH_INVALID` (`401`/`403`) & `QUOTA_EXHAUSTED` (billing depletion): **Fail fast** (zero retries), surface actionable provider status to UI.
  - `RATE_LIMITED` (`429`) & `PROVIDER_OVERLOADED` (`503`/`529`): Honor `Retry-After` / Gemini `RetryInfo`, jittered exponential backoff up to retry cap, and optionally fail over **only to another eligible model within the same selected provider** if the first model remains throttled.
  - `CONTEXT_OVERFLOW` (`400` token limit): Trigger Master Agent bounded context compaction and retry once.
  - `INVALID_TOOL_ARGS` / `SCHEMA_MISMATCH`: Feed Pydantic validation error back to model for bounded self-correction (`max <= 2`).

---

## 11. Security Architecture

### 11.1 Hardened Trust Boundaries

| Boundary | Existing Code-OSS Safeguard (`[VERIFIED]`) | NEXUS Security Control (`[RECOMMENDATION]`) |
| :--- | :--- | :--- |
| Renderer Window | `sandbox: true`, `enableDeprecatedPaste`, `workbench.html` CSP (`default-src 'none'`, `connect-src 'self' https: ws:`, `require-trusted-types-for 'script'`) `[VERIFIED]` | Keep `nodeIntegration: false`, `contextIsolation: true`, `sandbox: true`. Zero secrets in renderer memory; all NEXUS UI DOM rendering uses Trusted Types / `DOMPurify` or safe DOM builders `[RECOMMENDATION]`. |
| Renderer ↔ Main IPC | `preload.ts` restricts channels to `vscode:*`; `validatedIpcMain` checks channel prefix, URL host `=== VSCODE_AUTHORITY`, and `sender?.parent === null` `[VERIFIED]` | Register strictly typed `vscode:nexus*` channels via `ProxyChannel` / `validatedIpcMain`; reject arbitrary URL/shell passthrough `[RECOMMENDATION]`. |
| Main ↔ Python Backend | N/A (new boundary) | Spawn Python child inside a **Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`)** so backend cannot outlive crashes; generate a 256-bit ephemeral secret passed once over `stdin` (never argv/env); listen on an owner-ACL **Windows Named Pipe** (`\\.\pipe\nexus-engine-<hash>-<id>`) or `127.0.0.1:0` requiring `Authorization: Bearer <ephemeral-token>` `[RECOMMENDATION]`. |
| Credential Storage | `EncryptionMainService` uses Electron `safeStorage` backed by Windows DPAPI (`KnownStorageProvider.dplib`) wrapped by `ISecretStorageService` `[VERIFIED]` | Store OpenAI, Anthropic, and Gemini API keys exclusively in `ISecretStorageService`. Never write keys to `settings.json`, SQLite, `.env`, Git, or diagnostic logs. Wrap all stdout/stderr/HTTP/trace emitters in `SecretRedactor` `[RECOMMENDATION]`. |
| Filesystem & Workspace | `IFileService` workspace providers; Windows junctions/symlinks & UNC paths (`src/vs/base/node/unc.ts`) `[VERIFIED]` | Resolve canonical `realpath` before every agent read/write; block writes outside authorized workspace roots and block traversal across Windows reparse points/junctions and unapproved UNC shares `[RECOMMENDATION]`. |
| Terminal & MCP | `src/vs/platform/terminal/common/autoApprove/` & `src/vs/platform/sandbox/common/terminalSandboxEngine.ts` & `IMcpSandboxService` `[VERIFIED]` | Deterministic command classifier blocks destructive/network-exfiltration/shell-injection patterns unless explicitly approved; disable auto-execution of untrusted workspace `.mcp.json` servers until user grants server + tool trust `[RECOMMENDATION]`. |

### 11.2 Prompt-Injection Defenses & Recoverable Checkpoints

- **Untrusted Data Isolation:** All repository files, Git commit messages, terminal stdout/stderr, web search pages, and MCP tool payloads are labeled with structural trust metadata (`trust_level: untrusted`) and wrapped in strict data delimiters; models cannot invoke privileged operations or alter policy rules purely from untrusted text (`AGENTS.md` §8) `[RECOMMENDATION]`.
- **Deterministic Policy Engine Outside the Model Loop:** Before executing any tool call requested by an LLM, `PermissionPolicyEngine` evaluates `(agent_id, tool_name, canonical_args, workspace_state)` in deterministic Python/TypeScript code—completely independent of model prompt text `[RECOMMENDATION]`.
- **Shadow Git Checkpoints:** Adapting `src/vs/platform/agentHost/node/agentHostCheckpointService.ts` `[VERIFIED]`, NEXUS captures pre-mutation working-tree snapshots using a temporary `GIT_INDEX_FILE` (`git write-tree` + `git commit-tree` stored under `refs/nexus/checkpoints/<session>/<seq>`) without altering the user's working branch, `HEAD`, or staged Git index `[RECOMMENDATION]`.
- **Tamper-Evident Audit Log:** SQLite `audit_events` table logs every provider call, tool invocation, approval decision, checkpoint, and policy denial with monotonic sequence numbers, redacted argument digests, and SHA-256 hash chaining (`prev_hash || payload`) `[RECOMMENDATION]`.

### 11.3 Mandatory Explicit User Approval Matrix (`AGENTS.md` §9)

| Action Category | Trigger Condition Detected by `PermissionPolicyEngine` | Pre-Execution Safeguard |
| :--- | :--- | :--- |
| Destructive / Irreversible Actions | `rm -rf`, bulk file deletions, `git reset --hard`, `git push --force`, `git clean -fd`, branch deletion | Modal confirmation displaying exact paths/refs + mandatory Git checkpoint `[RECOMMENDATION]` |
| Workspace-Execution Configs (RCE Surface) | Writes to `.git/hooks/*`, `.git/config`, `.vscode/tasks.json`, `.vscode/launch.json`, `.vscode/settings.json`, `.mcp.json`, `.env*` | Explicit diff approval + Git checkpoint before write `[RECOMMENDATION]` |
| Production DB & Deployment / Releases | Migrations/DDL on non-local DB URIs, deploy CLIs, `npm/pypi/cargo publish`, `gh release create`, Git tag push | Explicit approval + redacted dry-run plan preview `[RECOMMENDATION]` |
| Operations Outside Workspace | Any read/write/command targeting paths outside authorized workspace roots or UNC paths | Explicit path approval; denied by default `[RECOMMENDATION]` |
| Credential Access or Modification | Reading `.ssh`, `.aws`, `.npmrc`, OS keystores, or rotating/modifying stored provider API keys | Explicit approval; raw secret values never exposed to model context `[RECOMMENDATION]` |
| Sensitive External Transfers | Outbound `curl`/HTTP POST/upload of workspace code or non-provider network tools | Explicit URL + payload summary approval `[RECOMMENDATION]` |
| High-Risk Overwrites of Dirty User Work | Automated edits touching files with unsaved/uncommitted user changes when merge confidence is ambiguous | Diff preview (`MultiDiffEditor`) + Git checkpoint `[RECOMMENDATION]` |

---

## 12. Build Requirements

### 12.1 Host Toolchain Readiness vs. Code-OSS Requirements

| Prerequisite | Code-OSS / NEXUS Requirement | Host Verified State (`d:\AMC-IDE`) | Readiness Status |
| :--- | :--- | :--- | :--- |
| Operating System | Windows 10/11 x64 (`win32`) `[VERIFIED]` | Windows `win32` `x64` (`[VERIFIED]`) | Ready |
| Node.js | `>=24.22.1` (`major === 24` in `.nvmrc` & `build/npm/preinstall.ts`) `[VERIFIED]` | `v24.18.0` at `C:\Program Files\nodejs\node.exe` `[VERIFIED]` | **Action Required (Upgrade to `24.22.1+`)** |
| Package Manager | `pnpm@12.16.0` (auto-bootstrapped via `pmOnFail: download`) `[VERIFIED]` | `npm 11.16.0`, global `pnpm 11.13.1` (`C:\Users\FBC\AppData\Roaming\npm\pnpm.cmd`) `[VERIFIED]` | Ready (auto-downloads `12.16.0` when online) |
| C/C++ Build Toolchain | Visual Studio 2019/2022/2026 C++ toolset (`hasSupportedVisualStudioVersion()`) `[VERIFIED]` | Visual Studio Build Tools 2026 `18.7.3` (`C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools`, `MSVC 14.51.36231` `cl.exe` Hostx64/x64) `[VERIFIED]` | Ready |
| Windows SDK | Windows 10/11 SDK for native C++ headers `[VERIFIED]` | `10.0.26100.0` (`C:\Program Files (x86)\Windows Kits\10\Include\10.0.26100.0`) `[VERIFIED]` | Ready |
| Python | `3.12+` (NEXUS backend) + Python for `node-gyp` `[VERIFIED]` | `Python 3.14.6` (`AMD64`), `SQLite 3.50.4` (`FTS5: OK`), `OpenSSL 3.5.7`, `pip 26.1.2`, `venv` `[VERIFIED]` | Ready (monitor Python `3.14` wheel availability for Phase 2 packages) |
| Git | Git CLI (`getVersion.ts`, worktrees, checkpoints) `[VERIFIED]` | `git version 2.54.0.windows.1` `[VERIFIED]` | Ready |
| Optional Native Packaging Tools | `7z` (for archive tasks), `cargo`/`rustc` (only if building Rust `cli/`) `[VERIFIED]` | Not installed on `PATH` (`where.exe` confirmed absent) `[VERIFIED]` | Optional (not required for workbench dev/tests) |

### 12.2 Native Addons, Build, Test & Packaging Commands

- **Native C++ Addons Compiled for Electron `43.8.9` (`pnpm-workspace.yaml` `allowBuilds`):** `node-pty@1.2.0-beta.18`, `@vscode/sqlite3@5.1.12-vscode`, `@parcel/watcher@2.5.6`, `@vscode/spdlog@0.15.8`, `@vscode/native-watchdog@1.4.6`, `@vscode/policy-watcher@1.7.0`, `@vscode/windows-mutex@0.5.3`, `@vscode/windows-process-tree@0.8.0`, `@vscode/windows-registry@1.3.0`, `@vscode/fs-copyfile@2.0.0`, `native-keymap@3.3.9`, `native-is-elevated@0.9.0`, `windows-foreground-love@0.6.1`, `kerberos@2.1.1`, `keytar@7.9.0` `[VERIFIED]`.
- **Verified Build & Validation Commands (`package.json`, `.github/copilot-instructions.md`, `build/gulpfile.vscode.win32.ts`):**
  - Dependency install & Electron download: `pnpm install` (runs `preinstall.ts` + `postinstall.ts` across root, `build/`, `remote/`) and `pnpm run electron` `[VERIFIED]`.
  - Fast incremental client build: `pnpm run build-fast --client-only` (or `pnpm run build-fast` for client + extensions + copilot) `[VERIFIED]`.
  - Full typecheck, layer validation, hygiene & lint: `pnpm run typecheck-client`, `pnpm run valid-layers-check`, `pnpm run oxlint <files>`, `pnpm run precommit` `[VERIFIED]`.
  - Launching dev workbench on Windows: `scripts\code.bat` `[VERIFIED]`.
  - Running unit/integration tests: `scripts\test.bat --grep "<selector>"` (Electron unit tests), `pnpm run test-node`, `pnpm run test-build-scripts`, `scripts\test-integration.bat` `[VERIFIED]`.
  - Windows Installer Packaging: `pnpm run gulp vscode-win32-x64-user-setup` / `vscode-win32-x64-system-setup` via InnoSetup (`innosetup@^6.4.1` `ISCC.exe`, `rcedit@^1.1.0`, `build/win32/code.iss`, `build/gulpfile.vscode.win32.ts`) `[VERIFIED]`.

---

## 13. Technical Risks

| Risk ID | Risk Description | Likelihood | Impact | Concrete Mitigation Strategy |
| :--- | :--- | :--- | :--- | :--- |
| `R-01` | Host Node `v24.18.0` fails `build/npm/preinstall.ts` `.nvmrc` check (`24.22.1`), and Python `3.14.6` may require C++ builds if any Phase 2 wheel lacks `cp314` prebuilds | High | Medium | Upgrade Node.js to `24.22.1+` before Phase 1 `pnpm install`; verify binary wheels or install MSVC-backed build dependencies inside isolated `nexus-backend\.venv` `[RECOMMENDATION]`. |
| `R-02` | Full Code-OSS compilation & typechecking is CPU/RAM intensive (`--max-old-space-size=8192` in `package.json`) | High | Medium | Use `pnpm run build-fast --client-only` during inner dev loops and scope `oxlint` and unit tests with `--grep` `[VERIFIED]`. |
| `R-03` | `workbench.html` CSP (`connect-src 'self' https: ws:`) blocks direct renderer `http://127.0.0.1` requests to FastAPI | High | High | Never issue direct HTTP calls from renderer; route all renderer↔backend traffic via Electron Main IPC / Named Pipe / WebSocket proxy `[VERIFIED]`. |
| `R-04` | OpenAI `/v1/models` and Anthropic `/v1/models` omit key capability/pricing metadata | High | Medium | Combine dynamic live discovery with versioned capability metadata tables and label unverified model properties `unknown` honestly `[VERIFIED]`. |
| `R-05` | Multi-turn tool calls fail if provider reasoning tokens/signatures (`thinking.signature`, `thoughtSignature`, encrypted reasoning items) are dropped | High | High | Persist opaque provider continuation tokens verbatim per message turn in SQLite and replay them untouched within the active provider session `[VERIFIED]`. |
| `R-06` | Windows `EBUSY`/`EPERM` file-handle locks during concurrent Git worktree cleanup or SQLite access | Medium | High | Use SQLite WAL mode with `busy_timeout`, serialize per-worktree teardown via `SequencerByKey`-style locks, and schedule deferred orphan cleanup on restart `[RECOMMENDATION]`. |
| `R-07` | Indirect prompt injection via `.vscode/tasks.json`, `.git/hooks`, or `.mcp.json` leads to local RCE | Medium | Critical | Enforce code-level `PermissionPolicyEngine` + mandatory user approval gate for all executable workspace configs `[RECOMMENDATION]`. |
| `R-08` | Residual Microsoft/Copilot trademarks, AppIds, or telemetry endpoints ship in NEXUS builds | Medium | High | Audit `product.json`, `resources/`, and telemetry configs in Phase 1 with automated branding verification checks `[RECOMMENDATION]`. |
| `R-09` | Orphaned Python backend process keeps workspace locks open after hard Electron exit | Medium | Medium | Bind Python child process to a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) + `stdin` EOF watchdog exit `[RECOMMENDATION]`. |

---

## 14. Implementation Dependencies

### 14.1 Phase Gate Sequence (`AGENTS.md` §13)

```mermaid
flowchart LR
    P0["Phase 0: Audit"] --> P1["Phase 1: Desktop Branding and Chat Shell"]
    P1 --> P2["Phase 2: Python Sidecar, DPAPI Secrets and Model Gateway"]
    P2 --> P3["Phase 3: Master Agent DAG and Context Triage"]
    P3 --> P4["Phase 4: Dynamic Agent Factory and Registry"]
    P4 --> P5["Phase 5: Worktrees, Checkpoints, Terminal and MCP Tools"]
    P5 --> P6["Phase 6: End-to-End Unified Chat and Trace UX"]
    P6 --> P7["Phase 7: Project Indexing and Invalidated Memory"]
    P7 --> P8["Phase 8: Hardening, Packaging and Release"]
```

### 14.2 Minimal Python Backend Dependencies (Deferred to Phase 2+)

No new npm packages or Python packages are required during Phase 0 or Phase 1 `[RECOMMENDATION]`. Starting in Phase 2, `nexus-backend/` will require a tightly constrained stack inside an isolated `.venv` (zero Redis, zero PostgreSQL, zero Docker) `[RECOMMENDATION]`:
- **Runtime:** `fastapi`, `uvicorn[standard]`, `pydantic` (v2), `sqlalchemy[asyncio]`, `aiosqlite`, `httpx` (with HTTP/2 & streaming support).
- **Official Provider SDKs:** `openai`, `anthropic`, `google-genai`.
- **Dev/Test Tooling:** `pytest`, `pytest-asyncio`, `ruff`, `mypy`.

---

## 15. Detailed Phase 1 Plan

> **Scope Gate:** Execute Phase 1 **only after** user review and explicit approval of this Phase 0 audit and the unresolved questions in Section 17. Phase 1 focuses exclusively on **Desktop Foundation, Independent Branding, Native Workbench Integration, and Initial Chat UI** (`AGENTS.md` §13) with truthful unconfigured backend state (no mocked LLM completions).

1. **WP1.1 — Toolchain Readiness & Baseline Verification:**
   - Upon user authorization, upgrade host Node.js to `24.22.1+`, run `pnpm install` (root, `build`, `remote`) and `pnpm run electron`, execute `pnpm run build-fast --client-only`, and verify baseline Code-OSS launches cleanly via `scripts\code.bat`.
2. **WP1.2 — Initialize NEXUS Progress Log:**
   - Create `docs/nexus/PROGRESS.md` per `AGENTS.md` §14 tracking Phase 0 completion, Phase 1 work packages, decisions, and executed verifications.
3. **WP1.3 — Independent NEXUS Branding & Endpoint Neutralization:**
   - Update `product.json` with independent NEXUS identifiers (`nameShort: "NEXUS"`, `nameLong: "NEXUS IDE"`, `applicationName: "nexus"`, `dataFolderName: ".nexus-ide"`, `sharedDataFolderName: ".nexus-ide-shared"`, `win32MutexName: "nexuside"`, `win32DirName: "NEXUS IDE"`, `win32AppUserModelId: "Nexus.IDE"`, newly generated Win32 `x64`/`arm64` system & user AppId GUIDs, `urlProtocol: "nexus"`), remove/disable unauthorized Microsoft Copilot `defaultChatAgent` / `voiceWsUrl` hooks, and replace icon assets under `resources/win32/` (and cross-platform icon placeholders) without breaking core MIT workbench services.
4. **WP1.4 — Native NEXUS Platform & Workbench Service Skeletons:**
   - Create `src/vs/platform/nexus/common/` (`INexusService`, `NexusProviderId = 'openai' | 'anthropic' | 'gemini'`, `NexusTaskState`, `NexusTraceNode`, typed IPC channel descriptors) and `src/vs/workbench/contrib/nexus/browser/` (`nexus.contribution.ts` via `registerWorkbenchContribution2`, `nexusViewPane.ts` extending `ViewPane`, `nexusProviderPicker.ts`, `nexusTraceWidget.ts`), adhering strictly to `layersChecker.ts`, `DisposableStore`, tab indentation, and `vs/nls` localization.
5. **WP1.5 — Unified Primary NEXUS Chat UI Shell:**
   - Register the NEXUS ViewContainer/ViewPane in the Workbench Auxiliary Bar (plus command palette & statusbar indicator) displaying:
     - Provider selector (`OpenAI`, `Anthropic Claude`, `Google Gemini`) with zero manual model/agent pickers required on the primary bar (`AGENTS.md` §3).
     - Developer prompt input box with keyboard shortcuts and cancel button stub.
     - Status banner explicitly distinguishing states (`Unconfigured`, `Pending`, `Running`, `Blocked`, `Failed`, `Canceled`, `Verified`) and **truthfully informing the user** in Phase 1 that Provider Gateway & Master Agent orchestration will be connected in Phases 2–3 (no simulated replies).
     - Expandable trace tree component ready for planning, specialist assignment, model routing, tool call, and verification nodes.
6. **WP1.6 — Phase 1 Verification & Acceptance Criteria:**
   - **Acceptance Criteria:** (a) Independent NEXUS branding appears in window title, `product.json`, and user-data directory without Microsoft Copilot entitlement prompts; (b) Native editor, explorer, terminal, SCM, and extension host operate normally; (c) NEXUS unified chat ViewPane opens cleanly, switches selected provider state cleanly, toggles the expandable trace, and truthfully reports backend/provider unconfigured state; (d) `pnpm run build-fast --client-only`, `pnpm run typecheck-client`, `pnpm run valid-layers-check`, `pnpm run oxlint` on new/changed files, and new NEXUS Mocha unit tests under `src/vs/workbench/contrib/nexus/test/` all pass with zero failures.

---

## 16. Verification Results

### 16.1 Non-Destructive Checks Executed During Phase 0

| Check | Exact Command / Action | Exit Code | Verified Result |
| :--- | :--- | :--- | :--- |
| Git Status & Commit Log | `git -C d:\AMC-IDE status`, `git branch -vv`, `git log -n 5 --oneline` | `0` | On `main` (`origin/main`) at `b317ae95a36`; only `AGENTS.md` modified in working tree `[VERIFIED]` |
| Build & Output State | `Test-Path d:\AMC-IDE\node_modules`, `Test-Path d:\AMC-IDE\out` | `0` | Both `False` (clean unbuilt checkout) `[VERIFIED]` |
| Node / npm / pnpm Check | `node -e "console.log('Node:', process.version, 'Arch:', process.arch, 'Platform:', process.platform)"`, `npm -v`, global pnpm `package.json` read | `0` | Node `v24.18.0` (`x64`, `win32`), `npm 11.16.0`, global `pnpm 11.13.1` `[VERIFIED]` |
| C/C++ & Windows SDK Check | `vswhere.exe -products * -format json`, `cl.exe` search, Windows Kits Include check | `0` | Visual Studio Build Tools 2026 `18.7.3` (`MSVC 14.51.36231`), Windows SDK `10.0.26100.0` `[VERIFIED]` |
| Python & SQLite Check | `python -c "import sys, sqlite3, ssl, venv, asyncio, ctypes; ..."`, `CREATE VIRTUAL TABLE t USING fts5(content)`, `python -m pip list` | `0` | `Python 3.14.6` (`AMD64`), `SQLite 3.50.4` (`FTS5: OK`), `OpenSSL 3.5.7`, `pip 26.1.2` `[VERIFIED]` |
| Optional Tools Check | `where.exe 7z cargo rustc` | `0` (info) | `7z`, `cargo`, and `rustc` not found on `PATH` `[VERIFIED]` |
| Standalone Build Tests | `node --test d:\AMC-IDE\build\lib\electronVersion.test.ts d:\AMC-IDE\build\lib\test\pnpm.test.ts d:\AMC-IDE\build\lib\test\nodeGypHeaders.test.ts d:\AMC-IDE\build\agent-sdk\test\versionSync.test.ts` | `0` | **6 suites, 15 tests: 14 passed, 0 failed, 1 skipped** (POSIX `chmod` runtime refresh test skipped on `win32`; duration `1649.4ms`) `[VERIFIED]` |

### 16.2 Checks Intentionally Not Executed in Phase 0

- `pnpm install`, `pnpm run build-fast`, `pnpm run typecheck-client`, `pnpm run valid-layers-check`, `scripts\code.bat`, and `scripts\test.bat`: **Not executed** because dependencies (`node_modules/`) are absent, host Node is `v24.18.0` (`< 24.22.1`), and installing dependencies or modifying the environment is explicitly prohibited during Phase 0 `[VERIFIED]`.
- Live HTTP validation against OpenAI, Anthropic, and Google Gemini endpoints: **Not executed** because no provider SDK/gateway code has been implemented and no user API keys are configured in Phase 0 `[VERIFIED]`.

---

## 17. Unresolved Questions

1. **Master Build Specification Document:** `AGENTS.md` §2 instructs reading "`AGENTS.md` and the project's master build specification." Should we treat `AGENTS.md` plus the phase prompt series as the complete specification, or is there an external master specification file you want placed under `docs/nexus/` before Phase 1?
2. **Node.js `24.22.1+` Upgrade & `pnpm install` Authorization:** Before Phase 1 starts, do you approve upgrading the host Node.js installation from `v24.18.0` to `>=24.22.1` (recommended) or setting `VSCODE_SKIP_NODE_VERSION_CHECK=1`, and running `pnpm install` across root, `build/`, and `remote/`?
3. **Upstream Copilot & `sessions` UI Disposition:** Should upstream `GitHub.copilot` / `Chat` / `Agents Window` UI entrypoints be hidden or disabled by default in NEXUS workbench settings so the user sees **one unified NEXUS AI chat** (`AGENTS.md` §3), while preserving the underlying extension host and reusable workbench services?
4. **Phase 2 Provider Authentication Scope:** Confirm that Phase 2 should implement official direct developer API keys first (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` stored in Windows DPAPI via `ISecretStorageService`), deferring enterprise cloud wrappers (Azure OpenAI, AWS Bedrock, Google Vertex AI OAuth/ADC) to a subsequent milestone.
5. **Python Virtual Environment & Phase 8 Bundling:** Confirm using an isolated `.venv` inside `nexus-backend/` powered by host `Python 3.14.6` during Phases 2–7, and bundling a self-contained embeddable Python distribution inside the Phase 8 Windows InnoSetup installer.
6. **NEXUS Branding Identifiers & Assets:** Confirm proposed Phase 1 branding defaults (`NEXUS IDE`, executable/command `nexus`, user data dir `.nexus-ide`, URI protocol `nexus://`) and indicate whether custom `.ico`/`.svg` brand artwork will be supplied or should be generated during Phase 1.
