# NEXUS IDE — PHASE 2 PROGRESS REPORT: SUPERVISED BACKEND & UNIFIED MODEL GATEWAY

**Date:** 2026-11-17
**Repository Root:** `d:\AMC-IDE`
**Branch:** `main`
**Pre-Phase-2 Git Checkpoint Ref:** `refs/nexus/checkpoints/phase-2-pre-modifications` (`8059c2956bb9961020c2c8796f2978acb210af63`)
**Status:** Phase 2 Complete & Verified — Awaiting Phase 3 Authorization

---

## 1. Executive Summary

Phase 2 of the NEXUS IDE transformation is complete and verified on top of the Phase 1 desktop foundation. We implemented a supervised local **Python 3.12+ / FastAPI** backend (`nexus-backend/`) using **Python `asyncio`**, **Pydantic v2**, **SQLAlchemy 2.0 async (`aiosqlite`)**, and **SQLite in WAL mode**, paired with an **Electron Main-process supervisor** ([nexusBackendSupervisor.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusBackendSupervisor.ts)) and **OS-level DPAPI (`safeStorage`) credential vault** ([nexusCredentialStore.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusCredentialStore.ts)). Per our Phase 1 architectural evaluation, we implemented a lightweight, deterministic custom `asyncio` / Pydantic Model Gateway without introducing `LangGraph` or `langchain-core`. We built official API-key-only provider adapters for **OpenAI (Responses API `/v1/responses` & `/v1/models`)**, **Anthropic Claude (Messages API `/v1/messages` & `/v1/models`)**, and **Google Gemini (Gemini `v1beta` API via `x-goog-api-key` header only)**, connected the native TypeScript **NEXUS Assistant** workbench UI ([nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts)) to the live backend over validated Electron IPC, added a collapsible **Provider API Keys** settings drawer ([nexusProviderSettingsWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusProviderSettingsWidget.ts)), and verified end-to-end streaming, automatic same-provider model selection, token/cost telemetry, live provider switching without IDE restart, mid-stream cancellation, and secret redaction across unit, mocked-adapter, Mocha, and live `NEXUS.exe` Playwright CDP tests.

---

## 2. Supervised Local Python/FastAPI Backend Architecture

The backend resides in `d:\AMC-IDE\nexus-backend` and runs inside an isolated Python virtual environment (`d:\AMC-IDE\.build\nexus-venv`, Python `3.14.6`) with `fastapi`, `uvicorn`, `pydantic`, `sqlalchemy[asyncio]`, `aiosqlite`, `greenlet`, `httpx`, `pytest`, and `pytest-asyncio`:

- [pyproject.toml](file:///d:/AMC-IDE/nexus-backend/pyproject.toml) & [config.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/config.py): Defines package metadata, runtime timeouts, official base URLs (`https://api.openai.com`, `https://api.anthropic.com`, `https://generativelanguage.googleapis.com`), and `parse_loopback_provider_overrides()` which restricts `NEXUS_TEST_PROVIDER_BASE_URLS_JSON` strictly to `http://127.0.0.1` and `http://localhost` for local E2E testing while rejecting any external or non-loopback override.
- [main.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/main.py) & [routes.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/api/routes.py): Reads a single-line JSON bootstrap payload (`{"auth_token": "..."}`) from `stdin` (avoiding process command-line arguments and environment variables), starts a daemon watchdog thread that exits cleanly if the parent Electron `stdin` pipe closes, binds Uvicorn exclusively to `127.0.0.1` on an ephemeral free port, emits a single readiness banner (`{"ready": true, "host": "127.0.0.1", "port": ...}`) on `stdout`, and serves Bearer-authenticated REST and `application/x-ndjson` streaming endpoints (`/v1/health`, `/v1/providers`, `/v1/providers/{id}/connect`, `/v1/providers/{id}/hydrate`, `/v1/providers/{id}/validate`, `/v1/providers/{id}/disconnect`, `/v1/sessions/{id}`, `/v1/chat/stream`, and `/v1/chat/cancel/{request_id}`).
- [models.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/models.py) & [database.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/database.py): Configures async SQLite with `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, and `PRAGMA busy_timeout=5000`. Persists `provider_states`, `discovered_models`, `chat_sessions`, `chat_turns`, and `usage_records` in `<userDataDir>/nexus/nexus.sqlite3`. By design, zero database columns store raw or encrypted API keys; all persisted error messages and turn contents pass through `SecretRedactor` before commit.

---

## 3. Unified Model Gateway & Official Provider Adapters

Implemented under `nexus-backend/src/nexus_backend/model_gateway/`:

1. **OpenAI Official Adapter ([openai_adapter.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/adapters/openai_adapter.py)):**
   - Authenticates strictly via `Authorization: Bearer <OPENAI_API_KEY>`.
   - Validates credentials and discovers models live via `GET /v1/models`.
   - Executes streaming inference via `POST /v1/responses` (`stream: true`, `store: false`), supporting `reasoning.effort`, `include: ["reasoning.encrypted_content"]` (preserving stateless reasoning blobs across tool turns), function calling (`response.output_item.added`, `response.function_call_arguments.delta`, `response.output_item.done`), strict JSON schema structured outputs (`text.format.type = "json_schema"`), usage extraction (`input_tokens`, `output_tokens`, `cached_tokens`, `reasoning_tokens`), rate-limit header capture (`x-ratelimit-*`), and vendor error mapping.
2. **Anthropic Claude Official Adapter ([anthropic_adapter.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/adapters/anthropic_adapter.py)):**
   - Authenticates strictly via `x-api-key: <ANTHROPIC_API_KEY>` and `anthropic-version: 2023-06-01`.
   - Validates credentials and discovers models live with cursor pagination (`after_id`) via `GET /v1/models`, capturing live `max_input_tokens` and `max_output_tokens`.
   - Executes streaming inference via `POST /v1/messages` (`stream: true`), supporting extended thinking (`thinking_delta` and `signature_delta` with verbatim `signature` preservation in `opaque_state` for multi-turn tool continuation), `tool_use` (`input_json_delta`), structured outputs (`output_config.format`), `anthropic-ratelimit-*` and `retry-after` headers, and explicit handling of HTTP `429` and HTTP `529` (`overloaded_error`).
3. **Google Gemini Official Adapter ([gemini_adapter.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/adapters/gemini_adapter.py)):**
   - Authenticates strictly via `x-goog-api-key: <GEMINI_API_KEY>` HTTP header on every request, never placing `key=` in URL query parameters.
   - Validates credentials and discovers models live via `GET /v1beta/models` (`pageToken` pagination), extracting `inputTokenLimit`, `outputTokenLimit`, `thinking`, and `supportedGenerationMethods`.
   - Includes `sanitize_gemini_schema()` to convert JSON Schema unions (`anyOf` / `oneOf` with `"null"`) into Gemini-compatible OpenAPI schema subsets (`nullable: true`) while preserving field descriptions and stripping unsupported keywords (`additionalProperties`).
   - Executes streaming inference via `POST /v1beta/models/{model}:streamGenerateContent?alt=sse`, preserving `thoughtSignature` on `functionCall` parts across turns, distinguishing `thought: true` reasoning parts from text deltas, parsing `usageMetadata` (`promptTokenCount`, `candidatesTokenCount`, `thoughtsTokenCount`, `cachedContentTokenCount`), and extracting `google.rpc.RetryInfo` `retryDelay` durations on `429 RESOURCE_EXHAUSTED`.
4. **Truthful Capability Registry, Rate Limiter & Provider-Isolated Router ([capability_registry.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/capability_registry.py), [rate_limiter.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/rate_limiter.py), [router.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/router.py), [gateway.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/model_gateway/gateway.py)):**
   - Enriches live-discovered models with curated capability/pricing overlays for known model families (`metadata_provenance = "live_api"` or `"verified_overlay"`) while keeping unknown newly discovered models honest (`metadata_provenance = "unknown"`, `estimated_cost_usd = None`, `cost_provenance = "unknown"`).
   - `ModelRouter` filters out non-chat models (embeddings, TTS, moderation, Whisper, Imagen) and selects the highest-ranked eligible model **strictly within the user's selected provider**, never falling back across provider boundaries.
   - `ModelGateway` performs bounded intra-provider retry/fallback when a model returns `429` or `503`/`529` before any partial output tokens are emitted, tracks active `asyncio.Task` streams by `request_id` for immediate cancellation, and supports switching active providers between turns without restarting the backend or IDE.

---

## 4. Desktop Workbench & Secure IPC Integration

Implemented across `src/vs/platform/nexus/` and `src/vs/workbench/contrib/nexus/`:

- **Credential Redaction & Contracts ([nexusRedaction.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusRedaction.ts), [nexusTypes.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusTypes.ts), [nexusIpc.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusIpc.ts)):** Defines typed Phase 2 contracts and runtime payload validators on `NexusMainChannel` (`getBackendHealth`, `connectProvider`, `validateProvider`, `disconnectProvider`, `startChatStream`, `cancelChatStream`, `clearBackendSession`, `onDidChangeBackendHealth`, `onDidStreamEvent`).
- **OS Credential Vault & Process Supervisor ([nexusCredentialStore.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusCredentialStore.ts), [nexusBackendSupervisor.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusBackendSupervisor.ts), [nexusMainService.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusMainService.ts)):** Encrypts validated API keys via `IEncryptionMainService` (Electron `safeStorage` / Windows DPAPI) into `<userDataDir>/nexus/credentials.dpapi.json`, hydrates stored credentials into the Python sidecar's in-memory `CredentialVault` on startup, streams NDJSON events to the renderer, and hooks `ILifecycleMainService.onWillShutdown` to terminate the Python child process cleanly when `NEXUS.exe` exits.
- **Renderer Service & UI ([nexusService.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusService.ts), [nexusProviderSettingsWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusProviderSettingsWidget.ts), [nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts), [nexusTraceWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusTraceWidget.ts), [nexus.contribution.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexus.contribution.ts), [nexusChat.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/media/nexusChat.css)):**
  - Keeps the primary UX clean with **only** the 3-provider selector (`OpenAI`, `Anthropic Claude`, `Google Gemini`) and zero mandatory model-picker or agent-picker controls.
  - Provides a collapsible **API Keys** settings panel with per-provider status badges (`Connected · N models · ••••last4`), Connect/Update, Validate, and Disconnect actions, immediate password `<input>` clearing upon submission, and a Gemini Free-tier vs. Paid billing privacy notice.
  - Renders live streaming `assistant` turns with the auto-selected model badge, collapsible Reasoning Summary, tool calls, structured JSON output, per-turn and cumulative session token/cost usage telemetry, collapsible Execution Trace stages (`Completed`, `Running`, `Canceled`, `Blocked`, `Failed`), an inline **Stop** button during active streaming, and a dynamic right-aligned Status Bar indicator (`NEXUS: <Provider> (<N> models)` / `(Key Required)` / `(Streaming)`).

---

## 5. Security Controls Verified

1. **Electron Boundaries Preserved:** `sandbox: true`, `contextIsolation: true`, `nodeIntegration: false`, restrictive CSP, and `validatedIpcMain` remain unmodified.
2. **Zero Raw Keys in Renderer, `IStorageService`, or SQLite:** Password inputs are wiped (`input.value = ''`) synchronously on click before awaiting IPC; `NexusClientServiceBase` never stores keys in memory or `IStorageService`; SQLite stores only `masked_hint` (`••••1234`); disk persistence uses Windows DPAPI (`IEncryptionMainService.encrypt`) in `<userDataDir>/nexus/credentials.dpapi.json`.
3. **Authenticated Local Loopback IPC:** The Python FastAPI server binds strictly to `127.0.0.1` and requires an ephemeral 256-bit Bearer token passed over `stdin` (`SessionAuthVerifier` constant-time `hmac.compare_digest` check, returning HTTP `401` to unauthenticated local callers).
4. **Header-Only Upstream Auth & Multi-Layer Redaction:** Gemini keys are sent exclusively via `x-goog-api-key` headers (verified `key=` absent from all request URLs). Both Python (`SecretRedactor` + `RedactingLoggingFilter`) and TypeScript (`redactNexusSecrets`) scrub registered tokens and known key patterns (`sk-...`, `sk-ant-...`, `AIza...`, `Bearer ...`, `x-api-key`, `x-goog-api-key`, `?key=`) from logs, errors, and database rows.

---

## 6. Verification Results Matrix

All verification commands below were executed against the completed Phase 2 implementation:

| Verification Check | Command | Execution Context | Result | Observed Details |
| --- | --- | --- | --- | --- |
| Python Backend Unit & Mocked Adapter Suite | `& 'd:\AMC-IDE\.build\nexus-venv\Scripts\python.exe' -m pytest -v` | Host (`BypassSandbox: true`; Windows `ProactorEventLoop` `_make_self_pipe` uses loopback TCP socketpair) | Exit `0` | `10 passed in 3.25s` (`test_adapters_mocked.py`, `test_gateway_streaming_and_cancel.py`, `test_security_and_storage.py`) |
| TypeScript Client Typecheck | `pnpm run typecheck-client` | Sandbox (`BypassSandbox: false`) | Exit `0` | `tsc --project ./src/tsconfig.json --noEmit --skipLibCheck` — `0` errors |
| Architecture Layer Check | `pnpm run valid-layers-check` | Sandbox (`BypassSandbox: false`) | Exit `0` | `layersChecker.ts && layersTypeCheck.ts` — `0` layering violations |
| NEXUS Linter | `pnpm run oxlint src/vs/platform/nexus src/vs/workbench/contrib/nexus` | Sandbox (`BypassSandbox: false`) | Exit `0` | `17` files checked (`0` errors, `0` warnings) |
| Stylesheet & Design-Token Lint | `pnpm run stylelint` | Sandbox (`BypassSandbox: false`) | Exit `0` | `564` CSS files checked, `0` errors/warnings in `nexusChat.css` |
| Full Fast Product Build | `pnpm run build-fast` | Host (`BypassSandbox: true` after 2 sandbox `EPERM` `mkdir` retries on `out\`) | Exit `0` | `extensions 43201ms`, `copilot 54587ms`, `client 134475ms` (`2413` resource files) |
| NEXUS Electron Mocha Suite | `.\scripts\test.bat --grep "Nexus"` | Host (`BypassSandbox: true`) | Exit `0` | `7 passing (2s)`: `NexusService` (`4`), `NexusChatWidget` (`3`); zero leaked disposables |
| Live `NEXUS.exe` Playwright E2E (Scenario A + Scenario B) | `launch.ps1` + `verify_phase2_e2e.mjs` + `cleanup.ps1` (`run_phase2_e2e.ps1`) | Host (`BypassSandbox: true`) | Exit `0` | Scenario A unmocked canary secret redaction verified (`0` leaks across DOM, `localStorage`, `code.log`, `nexus.sqlite3`); Scenario B loopback mock connected OpenAI/Anthropic/Gemini, verified DPAPI ciphertext on disk, streamed responses, verified live provider switch & mid-stream cancellation; `LINGERING_NEXUS=0`, `LINGERING_BACKEND_PYTHON=0` |

### 6.1 Visual E2E Artifacts

1. **Provider API Key Settings & Live Discovery (`d:\AMC-IDE\.build\screenshots\04-nexus-phase2-provider-settings.png`):** Shows `NEXUS.exe` connected to the supervised FastAPI backend (`Backend Connected`), with the collapsible **API Keys** drawer open and `OpenAI` (`Connected · 3 models · ••••3344`), `Anthropic Claude` (`Connected · 2 models · ••••7788`), and `Google Gemini` (`Connected · 1 models · ••••1122`, plus the Free vs. Paid privacy notice) validated and their password inputs wiped clean.
2. **Live Streaming, Automatic Model Selection, Provider Switching & Usage Accounting (`d:\AMC-IDE\.build\screenshots\05-nexus-phase2-streaming-and-usage.png`):** Shows an OpenAI turn automatically routed to `gpt-5-mini` with a collapsible `Reasoning Summary`, per-turn usage footer (`240 in · 60 out · 300 total tok · ~$0.000180`), and expanded 2-stage `Execution Trace`, followed by a live switch to `Anthropic Claude` (`claude-sonnet-4-5-20250929`, `180 in · 45 out · 225 total tok · ~$0.001215`), cumulative session usage in the composer footer (`Session: 525 tok`), and live Status Bar update (`NEXUS: Anthropic Claude (2 models)`).

---

## 7. Honest Limitations & Untested Live External Connectivity

- **No Live External Provider API Smoke Tests Executed:** In accordance with project rules, we checked the environment for authorized API credentials (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`) and confirmed none are present. Therefore, **live network calls against external production OpenAI, Anthropic, and Google servers were not executed and are not claimed as verified**. All protocol payloads, SSE event streams, headers, tool calls, structured outputs, rate-limit headers, and error taxonomies were verified against official API specifications using `httpx.MockTransport` unit tests and a local loopback FastAPI upstream mock server in the full `NEXUS.exe` E2E suite.
- **Phase 2 Scope Boundary:** Tool calls emitted by models are parsed, persisted, and rendered in the NEXUS Chat UI in Phase 2, but autonomous multi-step tool execution loops, workspace file/terminal/MCP tool dispatch, the central **Master Agent** DAG orchestrator, and the **Dynamic Agent Factory** are scheduled for Phase 3 and Phase 4.
- **Protected Files Untouched:** `src/vs/workbench/contrib/chat/browser/chat.contribution.ts` was never read or modified, and `AGENTS.md`, `docs/nexus/PHASE_0_AUDIT.md`, and `docs/nexus/PHASE_1_PROGRESS.md` were preserved intact.

---

## 8. Next Steps (Phase 3 Readiness)

Phase 2 is complete and verified. **Phase 3 has not been started.** Upon approval to proceed to Phase 3, implementation will focus on:

1. **Master Agent Orchestrator (`nexus-backend/src/nexus_backend/master_agent/`):** Request understanding, complexity analysis, workspace context retrieval, Dependency DAG generation (`graphlib` + `asyncio.TaskGroup`), parallel/sequential execution, result verification, and failure recovery.
2. **Dynamic Agent Factory (`nexus-backend/src/nexus_backend/agent_factory/`):** Provider-independent specialist definitions, runtime specialist synthesis, Pydantic schema validation, SQLite registry for permanent and temporary agents, capability-based model routing per specialist, and fine-grained tool permission scopes.
