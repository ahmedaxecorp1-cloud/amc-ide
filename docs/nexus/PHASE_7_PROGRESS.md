# NEXUS IDE — PHASE 7: PROJECT INTELLIGENCE & PERSISTENT MEMORY

**Date:** 2026-11-18  
**Status:** Completed & Verified  
**Version:** `0.7.0` (`phase: 7`)  
**Pre-Modification Checkpoint:** `refs/nexus/checkpoints/phase-7-pre-modifications` (`d7ccb557bb25c501f303ac90bae29e22d7a9120e`)

---

## 1. Phase 1–6 Gap Analysis & Reuse Strategy

Before implementing Phase 7, we audited the existing Phase 1–6 codebase and reused all working infrastructure:

| Subsystem | Existing Phase 1–6 Infrastructure (Reused) | Phase 7 Gap Addressed |
| :--- | :--- | :--- |
| **Context Retrieval** | `BoundedContextRetriever` ([retriever.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/context/retriever.py)) enforced `WorkspacePermissionGuard`, `PromptInjectionGuard`, `<untrusted_workspace_context>` wrapping, and `SecretRedactor`. | Lacked persistent incremental file indexing, SHA-256 hash tracking, SQLite FTS5 full-text chunk search, symbol/dependency-aware ranking, and persistent project memory integration. |
| **Code Intelligence** | `CodeIntelligenceEngine` ([code_intelligence.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/tools/code_intelligence.py)) provided on-demand Python AST and TypeScript regex symbol search, definitions/references, and diagnostics. | Walked the filesystem on every request without persisting symbol or import tables; lacked import/dependency resolution across files (`indexed_dependencies`). |
| **SQLite Persistence** | `DatabaseManager` ([database.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/storage/database.py)) provided async SQLAlchemy + SQLite WAL mode with controlled schema migrations (`_run_controlled_migrations`) on a host SQLite build verified with `FTS5`. | Added `indexed_workspaces`, `indexed_files`, `indexed_chunks`, `indexed_chunks_fts` (`USING fts5`), `indexed_symbols`, `indexed_dependencies`, and `project_memories`. |
| **Master Agent & UI** | `MasterAgent` ([master_agent.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/master_agent/master_agent.py)) and `NexusChatWidget` ([nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts)) coordinated planning, DAG execution, and unified chat. | Integrated pre-planning hybrid retrieval + freshness validation, post-execution verified memory persistence, and native UI controls for index status, reindexing, stale-memory warnings, and memory inspection/deletion. |

---

## 2. Indexing Architecture

Implemented in [indexer.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/intelligence/indexer.py) (`ProjectIndexingEngine`) and [schemas.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/intelligence/schemas.py):

- **Multi-Workspace Isolation:** Every workspace folder is keyed by a deterministic identifier `workspace_id = "ws_" + sha256(canonical_posix_path)[:28]` (`compute_workspace_id()`), supporting multiple independent workspaces in the same SQLite database without collision.
- **Discovery, `.gitignore` & Exclusion Rules:**
  - Walks the workspace while pruning `_DEFAULT_EXCLUDED_DIRS` (`.git`, `node_modules`, `out`, `out-build`, `out-vscode`, `.build`, `.venv`, `__pycache__`, `.pytest_cache`, `dist`, `build`, `coverage`), `.gitignore` glob patterns (`_load_gitignore_patterns()`), and user-supplied `extra_exclusions`.
  - Rejects symlinks, path traversal (`..`), and sensitive credential files (`.env`, `.ssh`, `.aws`, `.npmrc`, `credentials.dpapi.json`) via `WorkspacePermissionGuard`.
  - Filters binary files (`\x00` byte detection + `_BINARY_OR_GENERATED_EXTENSIONS`) and generated/minified artifacts (`*.min.js`, `*.bundle.js`, lockfiles, and lines exceeding `2,500` chars).
- **Incremental Content-Hash Updates & File Events:**
  - Computes `sha256(raw_bytes)` for each eligible file and compares against `IndexedFileRow.content_hash`. Unchanged files are skipped in `O(1)` (`files_unchanged`), avoiding redundant AST parsing or FTS5 writes.
  - Supports granular file events (`POST /v1/intelligence/index/events` -> `apply_file_events()`) for `create`, `modify`, `rename`, and `delete` operations, updating only the affected file's rows across `indexed_files`, `indexed_chunks`, `indexed_chunks_fts`, `indexed_symbols`, and `indexed_dependencies`.
- **Git-Aware Tracking, Background Indexing & Cancellation:**
  - Captures `git rev-parse HEAD` (`git_head_sha`) on `IndexedWorkspaceRow`, supports background indexing tasks (`start_background_index()`), and supports cooperative cancellation (`POST /v1/intelligence/index/cancel` -> `cancel_indexing()`).
  - Performs automatic index version checking (`CURRENT_INDEX_VERSION = 1`) and startup recovery (`recover_interrupted_executions()` resets any interrupted `indexing` status to `idle`).

---

## 3. Code Intelligence & Language Support Honesty

Implemented in [code_intel.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/intelligence/code_intel.py) (`WorkspaceCodeIntelligence`):

- **Supported Languages & Honest Provenance (`classify_language()`):**
  - **Python (`.py` -> `language_support_level = "full_ast"`):** Full `ast.parse` extraction of classes, methods, async/sync functions, parameter signatures, line spans (`lineno`..`end_lineno`), docstrings, and `import` / `from ... import` dependency edges resolved to workspace-relative `.py` or `/__init__.py` targets.
  - **TypeScript / JavaScript (`.ts`, `.tsx`, `.js`, `.mjs` -> `language_support_level = "structural_symbols_and_imports"`):** Extracts exported/internal classes, interfaces, type aliases, enums, functions, constants, and class methods, and resolves relative ES `import`/`export ... from` and CommonJS `require(...)` specifiers (including TypeScript `.js` -> `.ts`/`.tsx` module resolution) into `FileDependencyEdge` records.
  - **Other Text Files (`.md`, `.json`, `.css`, `.html`, `.toml`, `.yaml` -> `language_support_level = "text_chunk_only"`):** Indexed into line-bounded FTS5 text chunks without claiming semantic AST understanding of unsupported languages.

---

## 4. Hybrid Retrieval Strategy

Implemented in [retriever.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/intelligence/retriever.py) (`HybridContextRetriever`):

1. **Multi-Stage Candidate Gathering & Ranking:**
   - **Tier 1 — Explicit File Attachments & Path Mentions (`score = 100.0`, `provenance = "explicit_attachment"`):** Prioritizes chunks from user-attached `context_paths` and explicit file paths mentioned in the prompt.
   - **Tier 2 — Symbol-Aware Retrieval (`score = 85.0`, `provenance = "symbol_match:<qualified_name>"`):** Matches query identifiers against `indexed_symbols` (`name` and `qualified_name`) and retrieves the exact code chunks spanning those symbol definitions.
   - **Tier 3 — SQLite FTS5 BM25 Keyword Search (`score = 72.0+`, `provenance = "fts5_bm25"`):** Queries the `indexed_chunks_fts` virtual table using `bm25(indexed_chunks_fts)` ranking across `rel_path`, `symbol_context`, and `content`, boosting chunks that also match symbol or attachment signals.
   - **Tier 4 — Dependency-Aware Context Expansion (`score = 50.0`, `provenance = "dependency_expansion"`):** Queries `indexed_dependencies` for direct upstream imports and downstream dependents of matched files, pulling header chunks of neighbor modules within budget.
2. **Deduplication & Token-Budget Assembly:**
   - Deduplicates candidate chunks by `(rel_path, start_line, end_line)` and enforces `max_tokens_budget` (reserving up to one-third of the budget for verified project memories and filling the remainder with highest-ranked code chunks).
3. **Evaluation of Optional Semantic Embeddings:**
   - SQLite FTS5 BM25 combined with AST symbol matching and import-graph expansion achieved deterministic sub-300ms retrieval without external dependencies. Per the Phase 7 specification, no external vector database was introduced and zero repository content is ever transmitted to external embedding endpoints.

---

## 5. Persistent Project Memory Schema & Lifecycle

Implemented in [memory.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/intelligence/memory.py) (`PersistentMemoryManager`) and `project_memories` (`ProjectMemoryRow`):

- **Structured Categories:** Supports `architecture`, `technical_decision`, `coding_convention`, `implementation_history`, `verified_test_outcome`, `known_issue`, `task_result`, `user_preference`, and `specialist_knowledge`.
- **Fact vs. Model Summary Separation:** Records carry `summary_type` (`verified_fact` | `model_summary` | `user_preference`) and `verification_status` (`verified` | `unverified` | `stale` | `invalidated`). If a `model_summary` is submitted with `verification_status="verified"`, `PersistentMemoryManager` automatically downgrades it to `"unverified"` so unverified model hypotheses are never stored as verified facts.
- **Source File Hash Binding & Automatic Stale Invalidation:**
  - On memory creation/update, `_compute_file_hashes()` records the SHA-256 digest of every referenced workspace file in `source_file_hashes_json`.
  - Whenever `validate_workspace_memories()` or incremental indexing (`index_workspace` / `apply_file_events`) detects that any referenced file on disk was modified, renamed, or deleted (or when `expires_at` passes), the memory is automatically marked `verification_status = "stale"` with an explicit `invalidation_reason` (e.g., `"Referenced source file 'src/billing.py' modified since memory was recorded."`).
  - Stale memories are excluded from `verified_memories` and surfaced separately as `[STALE_MEMORY_WARNING ... — DO NOT treat as current truth]`.

---

## 6. Security and Privacy Controls

- **Untrusted Context & Memory Delimiters:** All retrieved code chunks and project memories are wrapped via `PromptInjectionGuard.wrap_untrusted_context()` inside `<untrusted_workspace_context source="..." trust="untrusted">` tags and cannot override system instructions, tool permissions, or human approval gates.
- **Prompt-Injection Rejection on Memory Creation:** `PersistentMemoryManager.create_or_update_memory()` scans titles and contents with `PromptInjectionGuard` and raises `ValueError` (HTTP `400`) if instruction-override or secret-exfiltration patterns are detected.
- **Secret Redaction & Sensitive Path Exclusion:** All indexed chunks, symbol signatures, docstrings, and memories pass through `SecretRedactor.redact()`, and `WorkspacePermissionGuard` blocks `.env`, `.ssh`, `.aws`, `.npmrc`, `credentials.dpapi.json`, and symlinks escaping the workspace.
- **Strict Workspace Isolation:** Every query on `indexed_files`, `indexed_chunks`, `indexed_symbols`, `indexed_dependencies`, and `project_memories` filters by `workspace_id`, preventing cross-workspace memory leakage.

---

## 7. Measured Performance Benchmarks

Measured via `run_intelligence_benchmark()` ([retriever.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/intelligence/retriever.py)) against the live `d:\AMC-IDE\nexus-backend` repository (`66` source files, `474` chunks, `469` symbols) and against the 120-file synthetic repository in `test_large_repository_indexing_and_measurable_benchmarks`:

| Metric | Measured Result (`d:\AMC-IDE\nexus-backend`) | Notes |
| :--- | :--- | :--- |
| **Indexed Scope** | `66` files · `474` chunks · `469` symbols | Excludes `.venv`, `__pycache__`, `.pytest_cache`, and binary/generated files |
| **Initial Full Index Latency** | **`5,242.48 ms`** | Full SHA-256 hashing, Python AST + TS parsing, and SQLite FTS5 population |
| **Incremental No-Op Index Latency** | **`273.28 ms`** (**`19.2x` faster**) | Skips all `66` unchanged files via SHA-256 content hash comparison |
| **Incremental Single-File Event Latency** | **`25.29 ms`** (**`207x` faster**) | Updates single modified file in `indexed_files`, `indexed_chunks_fts`, `indexed_symbols`, and validates memories |
| **Hybrid Retrieval Latency** | **`269.59 ms`** | Combined FTS5 BM25 + symbol lookup + dependency expansion + memory validation |
| **Python Heap Memory Delta (`tracemalloc`)** | **`956.68 KB`** (`~0.93 MB`) | Bounded memory footprint during indexing and retrieval |
| **SQLite Database Size (WAL + FTS5)** | **`3,735,552 bytes`** (`3.56 MB`) | Includes all tables and `indexed_chunks_fts` inverted index |
| **Context Token Efficiency** | **`1,165` tokens assembled vs `185,066` raw repo tokens** | **`99.37%` token reduction** (`token_reduction_ratio = 0.9937`) within `1,200`-token budget |

---

## 8. Master Agent & Native NEXUS Chat Integration

- **Master Agent Integration ([master_agent.py](file:///d:/AMC-IDE/nexus-backend/src/nexus_backend/master_agent/master_agent.py)):**
  - Before planning (`build_and_persist_plan`), `MasterAgent` runs `HybridContextRetriever.retrieve()` to populate `context_bundle.retrieved_chunks`, `retrieved_memories`, `stale_memories`, and `index_status`.
  - After a run completes with `verification.status == "verified_completed"` (`execute_plan`), `MasterAgent` incrementally updates modified files via `indexer.apply_file_events()` and persists a verified `task_result` memory in `project_memories` bound to the SHA-256 hashes of the touched workspace files.
- **NEXUS Chat UI Integration ([nexusChatWidget.ts](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/nexusChatWidget.ts), [nexusChat.css](file:///d:/AMC-IDE/src/vs/workbench/contrib/nexus/browser/media/nexusChat.css)):**
  - Adds the **Project Intelligence & Memory Bar** (`.nexus-intel-bar`) displaying `.nexus-index-status-badge` (`Index Ready · N files · M symbols`), `Reindex` button (`button.nexus-reindex-btn`), and `Memory (K)` drawer toggle button (`button.nexus-memory-toggle-btn`).
  - Adds the collapsible **Project Memory Inspection Panel** (`.nexus-memory-panel`) listing workspace memories with category/verification status badges, stale-memory warning banners (`.nexus-stale-memory-warning`), clickable file reference pills (`.nexus-file-ref-pill`), and per-memory `Delete` (`button.nexus-memory-delete-btn`) controls, while keeping **strictly 1 `<select>` control** in the entire NEXUS Chat widget.

---

## 9. Test Evidence & Verification Matrix

| Verification Suite | Command | Result |
| :--- | :--- | :--- |
| **Python Backend Test Suite (Phases 2–7)** | `d:\AMC-IDE\.build\nexus-venv\Scripts\pytest.exe -v` | **`34 passed in 33.15s`** ([test_phase7_intelligence_and_memory.py](file:///d:/AMC-IDE/nexus-backend/tests/test_phase7_intelligence_and_memory.py) `5` comprehensive suites + `29` Phase 2–6 regression tests) |
| **NEXUS Oxlint Check** | `npm run oxlint src/vs/platform/nexus src/vs/workbench/contrib/nexus` | **`0 errors`** (`checked 17 files in 4024ms`) |
| **Incremental Client Build (`build-fast`)** | `npm run build-fast -- --client-only` | **`0 errors`** (`8 input paths changed, finished in 488ms`) |
| **Stylesheet & Design-Token Lint (`stylelint`)** | `npm run stylelint` | **`0 errors`** on `nexusChat.css` (`checked 564 CSS files`) |
| **TypeScript Client Typecheck** | `npm run typecheck-client` | **`0 errors`** (`tsc --project ./src/tsconfig.json --noEmit --skipLibCheck`) |
| **Architecture Layer Check** | `npm run valid-layers-check` | **`0 errors`** (`layersChecker.ts` & `layersTypeCheck.ts`) |
| **Electron Mocha Unit Tests** | `.\scripts\test.bat --grep "Nexus"` | **`10 passing (11s)`** (`NexusService` `6`, `NexusChatWidget` `4`) |
| **Live `NEXUS.exe` Playwright E2E** | `run_phase7_e2e.ps1` (`verify_phase7_e2e.mjs`) | **Passed (`phase: 7`, `selectCount: 1`, `indexStatusVerified: true`, `memoryPersistedAndInspected: true`, `memoryDeletedCleanly: true`, `LINGERING_NEXUS=0`, `LINGERING_BACKEND_PYTHON=0`)** |

- **Live E2E Screenshot Evidence:** [10-nexus-phase7-intelligence-and-memory.png](file:///d:/AMC-IDE/.build/screenshots/10-nexus-phase7-intelligence-and-memory.png)

---

## 10. Known Limitations & Phase 8 Readiness

- **Known Limitations:**
  - Deep cross-file type inference for languages outside Python (`full_ast`) and TypeScript/JavaScript (`structural_symbols_and_imports`) is intentionally scoped to text chunking (`text_chunk_only`) unless bridged via active Code-OSS LSP extensions.
  - Automated E2E and backend tests use deterministic/loopback-mocked AI provider responses when live external API keys are not configured, while all filesystem indexing, AST parsing, SQLite FTS5 queries, file-hash invalidation, and `pytest` executions are 100% real.
- **Phase 8 Readiness:**
  - Phases 1–7 are complete, verified, and regression-tested end-to-end. The repository is ready for **Phase 8: Security Hardening, Testing, Packaging, Updates, and Documentation** upon user instruction.
