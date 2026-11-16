# NEXUS IDE — PHASE 4 PROGRESS REPORT: DYNAMIC AGENT FACTORY, PERSISTENT REGISTRY & SHARED SPECIALIST RUNTIME

**Date:** 2026-11-17
**Repository Root:** `d:\AMC-IDE`
**Branch:** `main`
**Pre-Phase-4 Git Checkpoint Ref:** `refs/nexus/checkpoints/phase-4-pre-modifications` (`63a746fa825de1faab6bef55abf8c2a88de190c6`)
**Status:** Phase 4 Complete & Verified — Awaiting Phase 5 Authorization

---

## 1. Architecture Decisions

Phase 4 implements the **Dynamic Agent Factory** ([factory.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/agent_factory/factory.py)), **Persistent SQLite-Backed Agent Registry** ([registry.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/agent_registry/registry.py)), **6-Stage Governance Validator** ([contracts.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/agent_registry/contracts.py)), and **Shared Bounded Specialist Runtime** ([runtime.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/specialist_runtime/runtime.py)) on top of the verified Phase 1–3 NEXUS IDE foundation:

1. **Data-Driven Immutable Specifications (Zero Executable Code Generation):** Dynamically created specialists are strictly declarative Pydantic v2 / JSON specifications (`AgentSpecification`) stored in SQLite with a canonical SHA-256 `content_hash`. No Python modules or executable scripts are ever generated or `eval()`ed at runtime, and Gate 3 of `validate_agent_specification()` explicitly rejects any specification containing executable Python constructs (`import subprocess`, `exec(`, `eval(`, `os.system`, etc.).
2. **Reuse-First Resolution with Controlled Dynamic Synthesis:** Before creating any new specialist, `DynamicAgentFactory.resolve_or_create_specialist()` queries `AgentRegistry.find_matching_specialist()` for an `active` registered specialist satisfying the required role, capabilities, and domain tags. When a match exists, it is reused (`source="reused"`) and its `reuse_count` is incremented in SQLite. Only when a task requires niche domain capabilities not covered by active specialists (e.g., `["graphql", "oauth2"]`) does the factory synthesize, validate, and register a new versioned specialist (`source="created"`).
3. **Clear Separation Between Phase 4 Model-Only Execution and Phase 5 Privileged Tools:** `SharedSpecialistRuntime` distinguishes model-only specialist execution (`execution_mode="model_only_phase4"`, which completes for read-only/analytical roles or live Model Gateway inference) from tasks requiring workspace file mutation, terminal execution, or test runner invocation (`execution_mode="awaiting_phase5_tools"`, `status="awaiting_specialist_runtime"`). NEXUS never fabricates file edits, terminal output, or test results.

---

## 2. Dynamic Agent Factory Implementation (`nexus-backend/src/nexus_backend/agent_factory/`)

Implemented in [factory.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/agent_factory/factory.py):

- **Requirement Analysis & Registry Lookup:** Inspects the `TaskNode`'s `specialist_role`, `required_capabilities`, and extracted niche `domain_tags` (`extract_niche_domain_tags()` in [planner.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/master_agent/planner.py)), searching active registered specialists first.
- **Model Gateway Structured Specification Generation & Fallback:** When no active specialist matches and the selected provider is connected, `_try_gateway_spec_generation()` requests a JSON-Schema-constrained draft (`display_name`, `description`, `system_prompt_template`, `validation_criteria`) through the existing `ModelGateway` (`provenance="dynamic_model_gateway"`), falling back cleanly to deterministic domain-aware synthesis (`provenance="dynamic_synthesized"`) when offline.
- **Strict Privilege Attenuation:** During specialist creation, `tool_permissions` is intersected with `parent_permissions` (`allowed_tools ⊆ parent_permissions.allowed_tools`, `read_globs`, `write_globs`, `allow_terminal`, `allow_network`, `requires_explicit_approval`). A dynamically created specialist can never escalate privileges beyond the parent task scope.

---

## 3. Agent Definition Schema & SQLite Registry (`nexus-backend/src/nexus_backend/agent_registry/`)

### 3.1 Extended `AgentSpecification` Schema ([schemas.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/agent_registry/schemas.py))

Extends the Phase 3 contract with:
- Identity & Versioning: `agent_id`, `slug`, `version` (SemVer), `role` (`14` built-in roles + `custom_specialist`), `display_name`, `description`, `domain_tags`, `content_hash` (`compute_content_hash()`).
- Instructions & Boundaries: `system_prompt_template`, `task_boundaries`, `input_schema`, `output_schema`, `validation_criteria`.
- Capabilities & Permissions: `capability_requirements` (`SpecialistCapabilityRequirements`), `tool_permissions` (`ToolPermissionScope`).
- Budgets & Lifecycle: `max_turns`, `timeout_sec`, `max_tokens_budget`, `max_cost_usd_budget`, `max_retries`, `lifecycle` (`builtin` | `permanent` | `temporary`), `status` (`draft` | `active` | `deprecated` | `retired`), `provenance` (`builtin_catalog` | `dynamic_model_gateway` | `dynamic_synthesized` | `custom_registered`), `created_by_run_id`, `reuse_count`, `runtime_implemented`, `execution_mode`.

### 3.2 Persistent SQLite Registry & Controlled Schema Migration ([registry.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/agent_registry/registry.py), [models.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/models.py), [database.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/database.py))

- **Tables Added:**
  - `registered_agents` (`RegisteredAgentRow`): Stores versioned immutable `spec_json` blobs indexed by `(slug, version)` (`UniqueConstraint("slug", "version")`), `status`, `role`, `content_hash`, and `reuse_count`.
  - `agent_validation_logs` (`AgentValidationLogRow`): Records every validation attempt (`valid`, `errors_json`, `provenance`, `run_id`, `created_at`).
- **Controlled Schema Migration:** `DatabaseManager._run_controlled_migrations()` inspects `PRAGMA table_info(orchestration_tasks)` on startup and idempotently adds `agent_id`, `agent_version`, `agent_source`, `agent_lifecycle`, and `execution_mode` columns to existing Phase 3 databases.
- **Lifecycle Operations:**
  - `register_agent()`: Validates via 6-stage `validate_agent_specification()`, logs validation history and audit events, returns idempotently if `(slug, version)` already exists with an identical `content_hash`, and raises `DuplicateAgentError` if a conflicting specification targets an existing `(slug, version)`.
  - `register_new_version()`: Bumps SemVer (`patch`, `minor`, or `major`), registers the new version as `active`, and transitions previous active versions to `deprecated`.
  - `set_agent_status()`: Transitions versions between `draft`, `active`, `deprecated`, and `retired` with audit logging; retired agents are excluded from matching and rejected by `SharedSpecialistRuntime`.

---

## 4. Shared Bounded Specialist Runtime (`nexus-backend/src/nexus_backend/specialist_runtime/`)

Implemented in [runtime.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/specialist_runtime/runtime.py):

- Verifies the assigned specialist is not `retired` in `AgentRegistry`.
- Enforces `requires_explicit_approval` gates (`status="awaiting_approval"`) and scans `bounded_context` with `PromptInjectionGuard`.
- Classifies `execution_mode` into `"model_only_phase4"` (for read-only/analytical specialists) versus `"awaiting_phase5_tools"` (when `allowed_tools` includes `propose_edit`, `run_tests`, or `run_terminal`, or `write_globs` is non-empty).
- When `enable_live_model_calls=True` and the provider is connected, streams completion via the existing `ModelGateway` adapter under `asyncio.wait_for(..., timeout=spec.timeout_sec)`, records token/cost usage to SQLite, enforces `spec.max_tokens_budget`, and validates non-empty output against `validation_criteria`.

---

## 5. Master Agent & Native NEXUS Chat Integration

- **Backend Orchestration ([engine.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/orchestrator/engine.py), [master_agent.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/master_agent/master_agent.py), [routes.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/api/routes.py)):**
  - `TaskOrchestrator._run_single_task()` resolves or creates the specialist via `DynamicAgentFactory`, populates `agent_id`, `agent_display_name`, `agent_version`, `agent_source` (`"created"` | `"reused"`), `agent_lifecycle`, and `execution_mode` on each `TaskNode`, and dispatches execution through `SharedSpecialistRuntime`.
  - Added REST endpoints: `GET /v1/specialists` (with `slug`, `status`, `role`, `lifecycle`, `domain_tag` filters), `POST /v1/specialists/create`, `POST /v1/specialists/{slug}/versions`, `POST /v1/specialists/{slug}/{version}/status`, and `GET /v1/specialists/validation-history`.
- **Desktop UI ([nexusTypes.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusTypes.ts), [nexusBackendSupervisor.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/electron-main/nexusBackendSupervisor.ts), [nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts), [nexusChat.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/media/nexusChat.css)):**
  - Extends each `.nexus-dag-task` row in the **Master Agent Plan** card to display the specialist's display name and SemVer (`v1.0.0`), a color-coded **Created / Reused** lifecycle badge (`.nexus-dag-source-badge[data-source="created"|"reused"]`, e.g. `Created · permanent` vs `Reused · builtin`), the auto-selected model badge, and the execution mode badge (`model_only_phase4` vs `awaiting_phase5_tools`), while keeping the unified chat UI free of mandatory manual agent pickers.

---

## 6. Verification & Test Results

All Phase 1–4 verification suites passed after final edits:

| Verification Suite | Command | Execution Context | Result | Details |
| --- | --- | --- | --- | --- |
| Python Backend Unit, Adapter, Phase 3 & Phase 4 Suite | `& 'd:\AMC-IDE\.build\nexus-venv\Scripts\python.exe' -m pytest -v` | Host (`BypassSandbox: true`) | Exit `0` | `22 passed in 30.29s` ([test_phase4_agent_factory.py](file:///d:/AMC-IDE/nexus-backend/tests/test_phase4_agent_factory.py) `4` comprehensive suites + Phase 2 & 3 regression suites `18` tests) |
| NEXUS Oxlint Check | `pnpm run oxlint src/vs/platform/nexus src/vs/workbench/contrib/nexus` | Sandbox (`BypassSandbox: false`) | Exit `0` | `17` files checked in `8835ms` (`0` errors, `0` warnings) |
| Incremental Client Build | `pnpm run build-fast --client-only` | Sandbox (`BypassSandbox: false`) | Exit `0` | `8` input paths transpiled in `818ms` |
| TypeScript Client Typecheck | `pnpm run typecheck-client` | Sandbox (`BypassSandbox: false`) | Exit `0` | `tsc --project ./src/tsconfig.json --noEmit --skipLibCheck` — `0` errors |
| Architecture Layer Check | `pnpm run valid-layers-check` | Sandbox (`BypassSandbox: false`) | Exit `0` | `layersChecker.ts && layersTypeCheck.ts` — `0` violations |
| Stylesheet & Design-Token Lint | `pnpm run stylelint` | Sandbox (`BypassSandbox: false`) | Exit `0` | `564` CSS files checked, `0` issues in `nexusChat.css` |
| Electron Mocha Unit Tests | `.\scripts\test.bat --grep "Nexus"` | Host (`BypassSandbox: true`) | Exit `0` | `7 passing (1s)`, verifying `agentSource: 'created'`, `agentVersion: '1.0.0'`, and `.nexus-dag-source-badge` DOM rendering |
| Live `NEXUS.exe` Phase 4 Playwright E2E | `launch.ps1` + `verify_phase4_e2e.mjs` + `cleanup.ps1` (`run_phase4_e2e.ps1`) | Host (`BypassSandbox: true`) | Exit `0` | Verified dynamic creation (`Created · permanent`) on first GraphQL+OAuth2 prompt, verified reuse (`Reused · permanent`) on second GraphQL+OAuth2 prompt, verified `v1.0.0` & execution mode badges, captured screenshot [07-nexus-phase4-dynamic-agent-factory.png](file:///d:/AMC-IDE/.build/screenshots/07-nexus-phase4-dynamic-agent-factory.png); `LINGERING_NEXUS=0`, `LINGERING_BACKEND_PYTHON=0` |

---

## 7. Known Limitations & Phase 5 Readiness

- **Privileged Workspace Tool Execution Deferred to Phase 5:** While `SharedSpecialistRuntime` executes model-only specialist analysis (`model_only_phase4`) and validates permissions and output schemas, actual autonomous repository file editing (`IBulkEditService` / isolated Git worktrees), terminal command execution (`ITerminalService`), test execution, browser automation, and MCP tool invocation remain gated behind `awaiting_phase5_tools` for **Phase 5: Controlled Autonomous Execution**.
- **No Unverified Live External API Claims:** No live API credentials exist in the environment, so external production calls to OpenAI, Anthropic, and Google servers were not run and are not claimed as verified.
- **Phase 5 Readiness:** Phase 4 is complete and verified. **Phase 5 has not been started.**
