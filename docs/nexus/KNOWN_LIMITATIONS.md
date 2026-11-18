# NEXUS IDE — Known Limitations & Future Roadmap

**Date:** 2026-11-18  
**Version:** `1.147.0` (Backend Engine `0.8.0`, Phase 8)

---

## 1. Windows Packaging & Code Signing Limitations

1. **Unsigned Windows Binaries & Installer (No Authenticode Certificate):**
   - Because no commercial EV/OV code-signing certificate was provisioned in the build environment, `NEXUSIDESetup-x64-user-1.147.0.exe`, `NEXUS.exe`, `inno_updater.exe`, and `nexus-backend-engine.exe` are unsigned.
   - **Impact:** Windows SmartScreen displays an *"Unknown Publisher"* prompt when launching the downloaded installer for the first time.
   - **Mitigation:** SHA-256 checksums for all release artifacts are published in `docs/nexus/RELEASE_CHECKLIST.md`, and `build/gulpfile.vscode.win32.ts` preserves the `--sign` ESRP hook (`build/azure-pipelines/common/sign-win32.ts`) for CI signing when a certificate is supplied.
2. **Windows x64 Target Only (`win32-x64`):**
   - Phase 8 packages and verifies the 64-bit Windows (`win32-x64`) user installer and standalone CPython 3.14 x64 runtime (`nexus-backend-dist`). Windows ARM64, macOS, and Linux installers are not built in this release.
3. **Unpacked `node_modules` Layout in Staged Build:**
   - The staged Windows package (`D:\VSCode-win32-x64`) ships production Node.js dependencies under `resources\app\node_modules` alongside the bundled `out-vscode-min` desktop client and `nexus-backend-dist` rather than packing `node_modules.asar`. Both `bootstrap-node.ts` and `bootstrap-esm.ts` natively support this layout without runtime overhead.

---

## 2. AI Provider & Model Execution Limitations

1. **User-Supplied Official API Keys Required for Live Cloud Inference:**
   - NEXUS IDE supports strictly the three official cloud providers (**OpenAI**, **Anthropic**, and **Google Gemini**) via user-supplied API keys stored in Windows DPAPI (`safeStorage` / Windows Credential Locker). No bundled cloud API keys or local LLM weights are included in the installer.
2. **Mocked vs. Live Upstream Verification in Automated E2E Tests:**
   - Automated pytest and Playwright CDP E2E verification suites (`test_phase8_hardening_and_packaging.py`, `verify_phase8_e2e.mjs`) validate the real FastAPI Model Gateway, real SQLite FTS5 indexing, real `WorkspacePathGuard` filesystem/patch/terminal execution, and real Inno Setup installation against a deterministic local loopback mock provider (`mock_upstream_providers.py`) so tests run offline and deterministically without incurring live cloud API billing.

---

## 3. Code Intelligence & Indexing Limitations

1. **AST Symbol Extraction Language Coverage:**
   - Full structural symbol extraction (classes, functions, interfaces, methods, imports, and references) is implemented for **Python** (via `ast`) and **TypeScript / JavaScript** (`code_intel.py`).
   - Other workspace text languages (Rust, Go, C++, Markdown, JSON, YAML, SQL, etc.) are indexed via incremental SHA-256 chunking and **SQLite FTS5 (`bm25`)** keyword/file-path search, without claiming full semantic AST analysis.
2. **Maximum Indexed File Size Guard:**
   - Individual files larger than `1 MiB` (`1,048,576` bytes) or binary files containing NUL bytes are automatically skipped by `WorkspaceIndexer` to keep incremental indexing responsive (`<200ms` for single-file updates) and prevent SQLite database bloat.
