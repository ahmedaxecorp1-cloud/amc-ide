# NEXUS IDE — Phase 8 Release Quality Checklist, SBOM & Artifact Manifest

**Release Version:** `1.147.0` (Backend Engine `0.8.0`, Phase 8)  
**Release Date:** 2026-11-18  
**Platform:** Windows 10 / 11 x64 (`win32-x64`)

---

## 1. Release Artifact Manifest & SHA-256 Checksums

| Artifact | Path | Size | SHA-256 Checksum | Signing Status |
|---|---|---|---|---|
| **Windows x64 User Installer (`.exe`)** | `d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe` | `444.31 MB` | `22D1A527FD00D0C0325644F11246B487CC8E96465E8BA27D1F9A3EE09C923C58` | Unsigned (No Authenticode cert in build env) |
| **Staged Windows x64 Desktop Executable** | `D:\VSCode-win32-x64\NEXUS.exe` | `181.25 MB` | `C5940F4E5B4DDFBFC07B8022E866E4F33697DE0D20D37744A47BA1C1F27228C3` | Unsigned |
| **Bundled Standalone Python Backend Engine** | `d:\AMC-IDE\.build\nexus-backend-dist\nexus-backend-engine.exe` | `0.10 MB` (`151.4 MB` total dist) | `03168C01B7B7491423350E82C26FEE71F35B43694D1319D3C668BDA6903A0C38` | Unsigned |
| **Bundled SQLite3 + FTS5 Native Library** | `d:\AMC-IDE\.build\nexus-backend-dist\DLLs\sqlite3.dll` | `1.84 MB` | Bundled inside `nexus-backend-dist` | Official Python 3.14.6 Windows x64 build |

---

## 2. Release Quality Gate Checklist

- [x] **Pre-Phase-8 Git Checkpoint Created:** `refs/nexus/checkpoints/phase-8-pre-modifications` (`5eb67533673b9ef4722d68c383167d1b3e164030`).
- [x] **Standalone Python Backend Distribution (`nexus-backend-dist`):**
  - [x] Self-contained CPython `3.14.6` Windows x64 runtime (`nexus-backend-engine.exe`, `python314.dll`, `DLLs\sqlite3.dll` with FTS5).
  - [x] Locked `python314._pth` isolation file ignoring host `PYTHONPATH`, `PYTHONHOME`, Windows Registry Python keys, and `%APPDATA%\Python` user site-packages.
  - [x] Verified standalone boot, ephemeral loopback port binding (`127.0.0.1`), `stdin` bearer token authentication, SQLite WAL + FTS5 query execution, and automatic exit on `stdin` close with `PATH` stripped to `C:\Windows\System32;C:\Windows`.
- [x] **Electron Main Process Supervision (`NexusBackendSupervisor`):**
  - [x] Resolves `join(appRoot, 'nexus-backend-dist', 'nexus-backend-engine.exe')` automatically in packaged builds.
  - [x] Clears `PYTHONPATH`, `PYTHONHOME`, and `ELECTRON_RUN_AS_NODE` when spawning the standalone engine.
  - [x] Gracefully falls back working directory to `%APPDATA%\NEXUS\nexus` when developer `nexus-backend` sources are absent.
- [x] **Windows Installer (`NEXUSIDESetup-x64-user-1.147.0.exe`):**
  - [x] Built via Inno Setup `6.4.1` (`build/win32/code.iss` + `build/gulpfile.vscode.win32.ts`).
  - [x] Silent clean installation (`/VERYSILENT`) verified (`ExitCode = 0`, `65.6s`).
  - [x] First launch of installed `NEXUS.exe` verified without developer Python/Node on `PATH` (`2.09s` cold startup to CDP ready).
  - [x] Warm restart of installed `NEXUS.exe` verified (`549ms` to CDP ready), restoring persisted conversation turns and project memories.
  - [x] In-place upgrade over existing installation verified (`ExitCode = 0`), preserving `%APPDATA%\NEXUS\nexus\nexus.sqlite3`.
  - [x] Silent uninstallation (`unins000.exe /VERYSILENT`) verified (`ExitCode = 0`, `6.15s`), removing application and backend binaries while retaining user data.
- [x] **Full Phase 1–8 Regression Verification:**
  - [x] Backend pytest suite: **`36 passed in 44.09s`** (`tests/test_security_and_vault.py`, `test_provider_adapters_and_routing.py`, `test_gateway_http_stream_and_cancellation.py`, `test_phase3_master_agent_and_dag.py`, `test_phase4_agent_factory.py`, `test_phase5_execution_engine.py`, `test_phase7_intelligence_and_memory.py`, `test_phase8_hardening_and_packaging.py`).
  - [x] Electron Mocha unit test suite: **`12 passing (2s)`** (`.\scripts\test.bat --glob "**/nexus*.test.js"`).
  - [x] TypeScript full client typecheck: **`0 errors`** (`npm run typecheck-client`).
  - [x] Architecture layer check: **`0 errors`** (`npm run valid-layers-check`).
  - [x] Oxlint & Stylelint: **`0 errors`** (`npm run oxlint`, `npm run stylelint`).

---

## 3. Software Bill of Materials (SBOM Summary)

### Desktop Host & Renderer (`D:\VSCode-win32-x64`)
- **Electron Runtime:** `43.8.9` (Chromium + Node.js `24.x` + V8, Windows x64)
- **Workbench Core:** Code-OSS `1.147.0` (`out-vscode-min` esbuild desktop bundle)
- **Installer Engine:** Inno Setup `6.4.1` (`inno_updater.exe` + `LZMA2` compression)

### Standalone Python Backend Distribution (`resources\app\nexus-backend-dist`)
- **Python Runtime:** CPython `3.14.6` (`win32-x64`, isolated via `python314._pth`)
- **Database Engine:** SQLite `3.x` (`DLLs\sqlite3.dll` with `ENABLE_FTS5` and WAL mode)
- **Core Python Packages (`Lib\site-packages`):**
  - `nexus-backend == 0.8.0`
  - `fastapi == 0.135.3`
  - `starlette == 1.0.0`
  - `uvicorn == 0.44.0`
  - `pydantic == 2.13.0` (`pydantic_core == 2.46.0`)
  - `sqlalchemy == 2.0.49` (`greenlet == 3.3.2`)
  - `aiosqlite == 0.22.1`
  - `httpx == 0.28.1` (`httpcore == 1.0.9`, `anyio == 4.13.0`, `certifi`)
  - `keyring == 25.7.0` (`pywin32-ctypes == 0.2.3`)
