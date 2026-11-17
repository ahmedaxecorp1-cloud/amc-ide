# NEXUS IDE — PHASE 6: UNIFIED CHAT & AUTONOMOUS AGENT EXPERIENCE

**Date:** 2026-11-17  
**Status:** Completed & Verified  
**Version:** `0.6.0` (`phase: 6`)  
**Pre-Modification Checkpoint:** `refs/nexus/checkpoints/phase-6-pre-modifications` (`d87e3b6b7463f39e208370076c2404117addd406`)

---

## 1. Unified Chat Architecture

Phase 6 completes the native NEXUS unified conversation and autonomous execution experience inside the Code-OSS workbench without introducing external UI frameworks, secondary chat surfaces, or manual model/agent selection dropdowns.

### Core Architectural Components
- **Backend Session & Recovery Engine ([database.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/database.py), [models.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/models.py), [routes.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/api/routes.py)):**
  - Extended `chat_sessions` (`title`) and `chat_turns` (`master_plan_json`, `context_paths_json`, `usage_json`) with idempotent `ALTER TABLE` migrations in `_run_controlled_migrations()`.
  - Added REST endpoints:
    - `GET /v1/sessions` — lists persistent conversation sessions ordered by `updated_at DESC` with turn counts and active provider metadata.
    - `POST /v1/sessions` — creates or updates a named session.
    - `GET /v1/sessions/search?q=<query>&session_id=<optional>` — full-text conversation turn search across one or all sessions.
    - `POST /v1/recovery/restart-check` — idempotent startup recovery transitioning any interrupted `running` turns/tasks from prior runs to `canceled`/`failed` without replaying non-idempotent tool calls.
- **Renderer Client Service ([nexusService.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusService.ts), [nexusTypes.ts](file:///d:/AMC-IDE/src/vs/platform/nexus/common/nexusTypes.ts)):**
  - Multi-session management (`getSessions()`, `getActiveSessionId()`, `createNewSession()`, `switchSession()`) backed by `IStorageService` (`nexus.sessions.v6`, `nexus.activeSessionId.v6`) with monotonic update timestamps.
  - Context attachment management (`getContextAttachments()`, `attachContext()`, `removeContextAttachment()`) enforcing workspace-relative boundaries and blocking secret paths (`.env`, `credentials.dpapi.json`, `..`).
  - Turn retry/regeneration (`retryTurn()`), real-time search filtering (`setSearchQuery()`, `getSearchQuery()`), and workbench file/code integration events (`onDidRequestOpenFile`, `onDidRequestApplyCode`).
- **Unified Native Chat Widget ([nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts), [nexusChat.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/media/nexusChat.css)):**
  - Single primary NEXUS Chat surface in the right-hand Auxiliary Bar with **strictly 1 `<select>` control** (the AI provider selector for `OpenAI`, `Anthropic Claude`, and `Google Gemini`).
  - Accessible tablist Session Switcher (`.nexus-session-switcher` with `button.nexus-session-pill` and `+ New` `.nexus-new-session-btn`) and real-time search filter (`input.nexus-search-input`).
  - Safe DOM-constructed Markdown and fenced code block renderer (`renderSafeMarkdownContent`) supporting headings, bullet lists, inline code, clickable file reference pills (`.nexus-file-ref-pill`), and code blocks (`.nexus-code-block`) with **Copy** (`.nexus-code-copy-btn`) and **Apply** (`.nexus-code-apply-btn`) actions.

---

## 2. Autonomous Execution Timeline UI

The unified timeline inside each assistant turn integrates Phase 3 Master Agent planning, Phase 4 Dynamic Agent Factory provenance, and Phase 5 Autonomous Execution Engine evidence into a cohesive, expandable hierarchy:

1. **Request Analysis & Master Plan Header (`.nexus-master-plan`):**
   - Displays classified intent, complexity tier, verification status badge, desired outcome, and an expandable `details.nexus-plan-analysis-details` section listing explicit acceptance criteria.
2. **Task DAG & Specialist Provenance (`.nexus-dag-task-list`):**
   - Displays each task node (`task_id`, title, execution status), specialist display name and semantic version (`v1.0.0`), **Created** vs **Reused** provenance badge (`Created · permanent` / `Reused · builtin`), automatically routed model badge (`gpt-5-mini`, `claude-sonnet-4-5`, `gemini-2.5-flash`), execution mode (`autonomous_phase5`), Git checkpoint reference badge, and DAG dependency lineage.
3. **Tool Calls, Diffs, Modified Files & Test Results (`.nexus-task-tools`):**
   - Renders each tool execution (`toolId`, status, summary), clickable `.nexus-file-ref-pill` buttons for all `modifiedFiles`, structured test runner badges (`.nexus-test-summary-badge` showing `PASSED`/`FAILED` counts and exit code), expandable `details.nexus-diff-details` unified diff previews, and expandable `details.nexus-terminal-details` stdout/stderr logs.
4. **Reasoning, Usage & Collapsible Execution Trace:**
   - Displays expandable `details.nexus-thinking-details`, per-turn token/cost accounting footer (`.nexus-usage-footer`), and `NexusTraceWidget` step-by-step routing and orchestration telemetry.

---

## 3. Approval Workflow UX

The action-scoped Human Approval Gate UI (`.nexus-approval-card`) and backend `ApprovalManager` ([approval_manager.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/security/approval_manager.py)) enforce strict safety guarantees:

- **Complete Action Transparency:** Every approval card displays the risk level badge (`HIGH` / `CRITICAL`), current status (`pending` / `approved` / `rejected` / `canceled`), responsible specialist identity and tool ID, target files/resources, expected impact, and exact command or diff preview (`pre.nexus-approval-code`).
- **Approve, Reject & Cancel Controls:** Interactive action buttons resolve pending gates via `POST /v1/approvals/{approval_id}/resolve` and immediately update the turn state in both SQLite and renderer storage.
- **No Duplicate Approvals (HTTP 409 Conflict):** `ApprovalManager.resolve_approval()` verifies `row.status == "pending"` before mutating state. Any duplicate resolution attempt raises `ValueError("Approval ... is already resolved...")`, mapped to HTTP `409 Conflict` in `routes.py`.
- **Action-Scoped SHA-256 Fingerprints:** Approvals are bound to `sha256(tool_id + canonical_json(arguments) + workspace_root)` and cannot be reused across different commands, files, or runs.

---

## 4. Context & Editor Integration

- **Workspace File Attachments (`.nexus-context-bar`):** Users can attach workspace-relative files via `input.nexus-context-input` and `+ Attach File` (`.nexus-attach-btn`). Attached files render as interactive `.nexus-context-chip` pills in the composer and `.nexus-turn-context-chips` on user turns.
- **Boundary & Secret Protection:** Both `NexusClientServiceBase.attachContext()` and backend `BoundedContextRetriever.collect_context()` reject path traversal (`..`), absolute paths outside the workspace root, and sensitive credential files (`.env`, `credentials.dpapi.json`), while enforcing strict per-file and total character budgets.
- **Interactive File References & Code Block Actions:** Inline backtick file references (e.g. `` `src/service.py:42` ``) and modified file badges render as clickable `.nexus-file-ref-pill` buttons emitting `onDidRequestOpenFile`. Code blocks provide one-click **Copy** and **Apply** (`onDidRequestApplyCode`) controls.

---

## 5. Persistence & Recovery Guarantees

- **Multi-Session Persistence:** Conversation sessions, turns, Master Agent plans, context attachments, and usage metrics persist in SQLite (`chat_sessions`, `chat_turns`) on the backend and `IStorageService` (`nexus.sessions.v6`, `nexus.activeSessionId.v6`) in the workbench.
- **Safe Interrupted Execution Recovery:** On startup (`DatabaseManager.initialize()`, `POST /v1/recovery/restart-check`, and `NexusClientServiceBase.restorePersistedSessions()`), any turn or DAG task left in `running` state by an unexpected application exit is deterministically transitioned to `canceled`/`failed` with the explicit notice:
  > `[Interrupted by application restart — non-idempotent tool calls were not replayed.]`
- **Virtualized History Windowing & Stable Streaming Scroll:** Conversations exceeding `20` turns automatically window to the most recent `20` turns with an accessible `.nexus-history-window-btn` (`"Showing recent 20 of N turns — Load earlier turns"`), and streaming deltas preserve user scroll position when inspecting earlier turns.

---

## 6. Security & Accessibility Review

- **Electron Sandbox & Trusted Types Compliance:** All Phase 6 UI rendering uses Code-OSS DOM helpers (`$`, `append`, `clearNode`, `textContent`) with **zero `innerHTML` usage**, preserving strict CSP and Trusted Types policies.
- **Zero Raw Credentials in Renderer or SQLite:** API keys are immediately wiped from `<input type="password">` upon submission, encrypted via OS `safeStorage` (DPAPI), and redacted from all logs and error surfaces via `redactNexusSecrets()`.
- **Accessibility & Theme Tokens:** Session tabs use `role="tablist"` / `role="tab"` with `aria-selected`, the stream log uses `role="log"` with `aria-live="polite"`, all inputs/buttons carry explicit `aria-label` or `title` attributes, and all CSS rules in `nexusChat.css` use approved `--vscode-*` design tokens (`0` errors in `npm run stylelint`).

---

## 7. Verification Evidence & Test Results

| Verification Suite | Command | Result |
| :--- | :--- | :--- |
| **Python Backend Test Suite (Phases 2–6)** | `d:\AMC-IDE\.build\nexus-venv\Scripts\pytest.exe -v` | **29 passed in 26.20s** (`test_phase6_unified_chat.py`, `test_phase5_execution_engine.py`, `test_phase4_agent_factory.py`, `test_phase3_master_agent.py`, `test_gateway_streaming_and_cancel.py`, `test_adapters_mocked.py`, `test_security_and_storage.py`) |
| **Repository Linter (`oxlint`)** | `npm run oxlint` | **0 errors** (`checked 14871 files in 34589ms`) |
| **Client Build (`build-fast`)** | `npm run build-fast -- --client-only` | **0 errors** (`Found 11679 files`, incremental `33ms`) |
| **CSS & Design Token Linter (`stylelint`)** | `npm run stylelint` | **0 errors** on `nexusChat.css` (`checked 564 CSS files`) |
| **TypeScript Typecheck (`typecheck-client`)** | `npm run typecheck-client` | **0 errors** (`tsc --project ./src/tsconfig.json --noEmit --skipLibCheck`) |
| **Layer Architecture Check** | `npm run valid-layers-check` | **0 errors** (`layersChecker.ts` & `layersTypeCheck.ts`) |
| **Electron Mocha Unit Tests** | `.\scripts\test.bat --grep "Nexus"` | **9 passing (1s)** (`NexusService` & `NexusChatWidget`) |
| **Live `NEXUS.exe` Playwright E2E** | `run_phase6_e2e.ps1` (`verify_phase6_e2e.mjs`) | **Passed (`selectCount: 1`, `contextAttached: true`, `codeBlockCopyAndApplyVerified: true`, `multiSessionSwitchVerified: true`, `humanApprovalGateResolved: true`, `LINGERING_NEXUS=0`, `LINGERING_BACKEND_PYTHON=0`)** |

- **Live E2E Screenshot Evidence:** [09-nexus-phase6-unified-chat-experience.png](file:///d:/AMC-IDE/.build/screenshots/09-nexus-phase6-unified-chat-experience.png)

---

## 8. Remaining Risks & Phase 7 Readiness

- **Remaining Risks:**
  - Large multi-agent runs with hundreds of tool executions per turn can increase SQLite JSON payload sizes in `chat_turns.master_plan_json`; Phase 7 hardening can add optional archival compaction for historical turns older than 30 days.
- **Phase 7 Readiness:**
  - Phases 1–6 are complete, verified, and regression-tested end-to-end across the native TypeScript workbench and supervised Python FastAPI backend. The repository is ready for **Phase 7** upon user instruction.
