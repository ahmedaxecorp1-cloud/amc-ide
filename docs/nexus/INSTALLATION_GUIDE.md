# NEXUS IDE — Windows Installation, First-Run, Upgrade & Uninstall Guide

**Version:** `1.147.0` (Backend Engine `0.8.0`, Phase 8)  
**Target Operating System:** Windows 10 (Version 1809+) / Windows 11 (x64)

---

## 1. System Requirements

- **OS:** Windows 10 (64-bit) or Windows 11 (64-bit).
- **CPU:** x86_64 processor (4+ cores recommended).
- **RAM:** Minimum 4 GB RAM (8 GB+ recommended for large repository indexing).
- **Disk Space:** ~550 MB free disk space for the installed application and bundled Python 3.14 FastAPI + SQLite FTS5 runtime.
- **External Dependencies Required:** **None.** NEXUS IDE bundles its own Electron runtime (`NEXUS.exe`), Node.js native modules, and self-contained Python 3.14 backend engine (`nexus-backend-engine.exe` + `sqlite3.dll` with FTS5). You do **not** need Python, Node.js, pnpm, or Visual Studio Build Tools installed on your machine.

---

## 2. Artifact Locations

1. **Windows User Installer (`.exe`):**
   - Path: `d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe`
   - Type: Inno Setup 6.4.1 User Installer (no Administrator elevation required).
2. **Staged Standalone Windows Application Folder:**
   - Path: `d:\VSCode-win32-x64\NEXUS.exe`
   - Bundled Backend Engine: `d:\VSCode-win32-x64\resources\app\nexus-backend-dist\nexus-backend-engine.exe`
3. **Standalone Relocatable Backend Distribution:**
   - Path: `d:\AMC-IDE\.build\nexus-backend-dist\nexus-backend-engine.exe`

---

## 3. Installing NEXUS IDE

### Interactive Installation (Standard GUI)

1. Double-click `NEXUSIDESetup-x64-user-1.147.0.exe`.
2. *(Unsigned Build Note)* If Windows SmartScreen displays *"Windows protected your PC"*, click **More info** -> **Run anyway**.
3. Review the MIT License agreement and click **Next**.
4. Choose the destination folder (defaults to `%LOCALAPPDATA%\Programs\NEXUS IDE`).
5. Select optional tasks:
   - Create a desktop icon
   - Add `"Open with NEXUS IDE"` to Windows Explorer file/directory context menus
   - Register NEXUS IDE as an editor for supported file types
   - Add `bin\nexus-ide.cmd` to your user `PATH`
6. Click **Install** and then **Finish** to launch **NEXUS IDE**.

### Silent / Automated CLI Installation

To install NEXUS IDE silently without UI prompts:

```powershell
.\NEXUSIDESetup-x64-user-1.147.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS=!runcode /DIR="C:\Users\<Username>\AppData\Local\Programs\NEXUS IDE"
```

---

## 4. First-Run Onboarding & Connecting Official AI Providers

1. When **NEXUS IDE** launches, the **NEXUS Assistant** unified chat panel opens in the right auxiliary sidebar.
2. Verify the top status pill displays **`Backend Connected`** (confirming `NEXUS.exe` automatically started the bundled `nexus-backend-engine.exe` over authenticated loopback).
3. Click the **API Keys** button in the top-right header of the NEXUS Assistant panel.
4. Enter an official API key for one or more of the three supported providers:
   - **OpenAI:** Official `OPENAI_API_KEY` (`sk-...`)
   - **Anthropic:** Official `ANTHROPIC_API_KEY` (`sk-ant-...`)
   - **Google Gemini:** Official `GEMINI_API_KEY` / `GOOGLE_API_KEY` (`AIza...`)
5. Click **Connect**. Your API key is immediately wiped from the input field, encrypted via Windows DPAPI (`safeStorage` / Windows Credential Locker), and validated against the official provider's live model catalog.
6. Select your active **Provider** from the single Provider dropdown (`OpenAI`, `Anthropic`, or `Google Gemini`). NEXUS IDE's Model Gateway automatically selects the best eligible model from your connected account for each Master Agent or specialist task.

---

## 5. Using Autonomous Coding, Project Intelligence & Memory

- **Workspace Indexing:** Open any project folder (**File -> Open Folder...**). Click **Reindex** in the NEXUS Intelligence bar to incrementally index workspace files, AST symbols (`TypeScript`/`JavaScript`/`Python`), and FTS5 chunks.
- **Attaching Context:** Use the `+ Attach File` bar above the composer to attach specific workspace files to your prompt.
- **Autonomous Execution & Human Approval:** Ask NEXUS Assistant to inspect, implement, refactor, or test code. High-risk or destructive operations (such as terminal commands or overwriting protected files) pause cleanly at an interactive **Human Approval Card** showing the exact command/diff, risk level, and responsible specialist agent with **Approve**, **Reject**, and **Cancel** buttons.
- **Persistent Project Memory:** Click **`Memory (N)`** in the Intelligence bar to inspect, filter, or delete learned project conventions, architecture notes, and task outcomes, or review stale-memory warnings when referenced files change on disk.

---

## 6. Upgrading NEXUS IDE

- Run the newer `NEXUSIDESetup-x64-user-<version>.exe` installer directly over your existing installation.
- The installer automatically replaces the application binaries under `%LOCALAPPDATA%\Programs\NEXUS IDE` while **preserving**:
  - Your encrypted API keys in Windows Credential Locker / DPAPI (`safeStorage`)
  - Your conversation history and workbench settings in `%APPDATA%\NEXUS`
  - Your SQLite FTS5 project index, registered Dynamic Agent Factory specialists, and persistent memories in `%APPDATA%\NEXUS\nexus\nexus.db`
- Automatic SQLite schema migrations (`schema_migrations` table in `DatabaseManager`) run transparently on first startup after upgrade.

---

## 7. Uninstalling NEXUS IDE

### Interactive Uninstall
Open **Windows Settings -> Apps -> Installed apps**, locate **NEXUS IDE (User)**, and click **Uninstall** (or run `%LOCALAPPDATA%\Programs\NEXUS IDE\unins000.exe`).

### Silent CLI Uninstall
```powershell
& "$env:LOCALAPPDATA\Programs\NEXUS IDE\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

### Data Deleted vs. Data Retained on Uninstall
- **Deleted Immediately by Uninstaller:**
  - All application binaries (`NEXUS.exe`, DLLs, `.pak` resources)
  - The bundled Python backend distribution (`resources\app\nexus-backend-dist\`)
  - Built-in extensions (`resources\app\extensions\`) and CLI launchers (`bin\nexus-ide.cmd`)
  - Start Menu, Desktop shortcuts, and Windows Explorer file associations / context menu registry keys
- **Retained by Default (User Data Protection):**
  - User settings, conversation sessions, and SQLite project memory database at `%APPDATA%\NEXUS\`
  - Installed user extensions at `%USERPROFILE%\.nexus-ide\extensions\`
  - Stored API keys in Windows Credential Manager (`nexus-ide-backend:*`)
  - *To perform a complete factory wipe after uninstalling, delete `%APPDATA%\NEXUS` and `%USERPROFILE%\.nexus-ide`.*
