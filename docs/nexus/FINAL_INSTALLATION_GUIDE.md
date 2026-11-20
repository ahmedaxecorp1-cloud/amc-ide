# NEXUS IDE — Final Windows Installation & Operations Guide

## 1. System Requirements

- **Operating System:** Windows 10 (64-bit, version 1903 or later) or Windows 11 (64-bit)
- **Processor:** x86_64 (AMD64 / Intel 64), 4+ cores recommended
- **Memory (RAM):** 4 GB minimum (8 GB+ recommended for concurrent Jupyter `ipykernel` data science + autonomous AI execution)
- **Disk Space:** ~1.6 GB free disk space for installed application (`1,561.09 MB` installed footprint)
- **External Dependencies Required for Core IDE & AI Backend:** **None** (NEXUS IDE bundles its own Electron runtime, Node.js Extension Host, 94 built-in Code-OSS extensions, and standalone `nexus-backend-engine.exe` with Python 3.14.6 + SQLite FTS5).

---

## 2. Release Artifact & Checksum Verification

| Artifact | Path | Size | SHA-256 Checksum |
|---|---|---|---|
| **Windows x64 User Installer** | `d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe` | `465,907,911 bytes` (`444.32 MB`) | `30DE46CFC924073F4CB4D84C62834C5D3E65C7BED9EC6B2734BBD6D68B7EBE0A` |
| **Staged Portable Application** | `D:\VSCode-win32-x64\NEXUS.exe` | `1,561.09 MB` (total folder) | Verified staged distribution |
| **Bundled AI Backend Engine** | `D:\VSCode-win32-x64\resources\app\nexus-backend-dist\nexus-backend-engine.exe` | `106,208 bytes` (launcher binary) | `9A8A1C7C9F954E48AC5D248744B27D1A4C5B9E703497B33E370CA0637838E6B3` |

Verify the installer checksum in PowerShell before installing:
```powershell
Get-FileHash "d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe" -Algorithm SHA256
```

---

## 3. Installation Instructions

### 3.1 Interactive Installation
1. Double-click `NEXUSIDESetup-x64-user-1.147.0.exe`.
2. Accept the license agreement and select the target directory (default: `%LOCALAPPDATA%\Programs\NEXUS IDE`).
3. Optional tasks:
   - Create a desktop icon
   - Add "Open with NEXUS" to Windows Explorer file/folder context menus
   - Add `nexus-ide` CLI (`bin\nexus-ide.cmd`) to your user `PATH`
4. Click **Install**. No administrator elevation (UAC) is required for user-mode installation.

### 3.2 Silent / Enterprise Deployment
To deploy silently across enterprise workstations:
```powershell
Start-Process -FilePath "d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe" -ArgumentList @(
    '/VERYSILENT',
    '/SUPPRESSMSGBOXES',
    '/NORESTART',
    '/MERGETASKS=!runcode,desktopicon,addtopath'
) -Wait
```

---

## 4. Configuring AI Providers (OpenAI, Anthropic, Gemini)

1. Launch **NEXUS IDE** (`NEXUS.exe`). The supervised local backend (`nexus-backend-engine.exe`) starts automatically on `127.0.0.1` and displays a precision-teal **`Backend Connected`** pill in the NEXUS Assistant header.
2. In the **NEXUS Assistant** right sidebar (`Ctrl+Alt+B`), select your provider from the **Provider** dropdown (`OpenAI`, `Anthropic`, or `Gemini`).
3. Click the **`API Keys`** button in the assistant header (or run `NEXUS: Manage Provider API Keys` from the Command Palette `Ctrl+Shift+P`).
4. Paste your official API key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`). Keys are encrypted using Windows DPAPI via Electron `safeStorage` and validated immediately against the provider's official models endpoint.

---

## 5. Extension Marketplace & VSIX Installation

- **Open VSX Marketplace:** Press `Ctrl+Shift+X` to open the Extensions sidebar and search/install extensions directly from `https://open-vsx.org/vscode/gallery`.
- **Install from `.vsix` (UI):** In the Extensions sidebar (`Ctrl+Shift+X`), click the `...` menu -> **Install from VSIX...**.
- **Install from `.vsix` (CLI):**
  ```powershell
  & "$env:LOCALAPPDATA\Programs\NEXUS IDE\bin\nexus-ide.cmd" --install-extension path\to\extension.vsix
  ```

---

## 6. Setting Up Python & Jupyter Notebook Kernels

1. NEXUS IDE includes built-in support for `.ipynb` Jupyter Notebooks (`vscode.ipynb` and `vscode.builtin-notebook-renderers`).
2. To execute Python cells with `ipykernel`, `numpy`, `pandas`, and `matplotlib`, create or use a dedicated user Python virtual environment (for example `D:\AMC-IDE\.build\user-datascience-venv`):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install ipykernel jupyter_client numpy pandas matplotlib debugpy pytest
   ```
3. Open any `.ipynb` file in NEXUS IDE and select your Python kernel from the top-right kernel picker in the notebook toolbar.

---

## 7. In-Place Upgrade & Uninstallation

- **In-Place Upgrade:** Run a newer `NEXUSIDESetup-x64-user-*.exe` installer directly over an existing installation. Your user settings (`%APPDATA%\NEXUS\User\settings.json`), SQLite persistent project memory (`nexus.sqlite3`), and installed extensions (`%USERPROFILE%\.nexus-ide\extensions`) are automatically preserved.
- **Uninstallation:** Uninstall via Windows **Settings -> Installed Apps -> NEXUS IDE** or run `unins000.exe /VERYSILENT` in the installation folder. Application binaries are removed cleanly while preserving user workspace data and settings for safety.
