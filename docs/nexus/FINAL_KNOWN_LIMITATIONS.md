# NEXUS IDE — Final Known Limitations & Honest Disclosure Report

## 1. Host-Dependent & Optional Environment Limitations

In accordance with Section 19 (Integrity Rules), the following optional capabilities depend on external host software or hardware not provisioned on the current Windows build/test machine and are honestly classified below:

| Capability | Status | Root Cause / Technical Explanation | Mitigation / User Action |
|---|---|---|---|
| **Conda Environment Kernel Discovery** | **PARTIAL** | `conda.exe` is not installed on the Windows host (`conda: null`). System Python (`C:\Program Files\Python314\python.exe`) and `.venv` virtual environments (`D:\AMC-IDE\.build\user-datascience-venv`) are discovered and verified. | Install Miniconda/Anaconda and add `conda.exe` to `PATH` or select the Conda environment's `python.exe` interpreter directly. |
| **Non-Python Jupyter Kernels (R, Julia) & Remote Jupyter Servers** | **NOT TESTED** | Only Python (`ipykernel 7.4.0`) is installed on the test machine; R (`IRkernel`), Julia (`IJulia`), and external remote JupyterHub servers are not provisioned. | Install the target language kernel specification into `%APPDATA%\jupyter\kernels` or connect to a remote Jupyter URI via an Open VSX Jupyter extension. |
| **Docker Daemon & Live Dev Containers Execution** | **PARTIAL** | Dockerfile syntax highlighting, document symbols (`6` instructions), and formatting are verified (`PASS`), but Docker Desktop (`docker.exe`) is not installed on the test host (`docker: null`). | Install Docker Desktop for Windows to build/run containers from integrated tasks or Dev Containers. |
| **Native C/C++ Compiler Toolchain (`gcc` / `clang` / `cl.exe`)** | **PARTIAL** | C/C++ syntax, document symbols (`computeFastNorm`), and formatting are verified (`PASS`), but no native C/C++ compiler (`gcc`, `clang`, or MSVC `cl.exe`) is in the host `PATH`. | Install LLVM/Clang, MinGW-w64, or Visual Studio Build Tools for native C/C++ compilation and GDB/LLDB debugging. |
| **WSL & Remote SSH Live Target Connections** | **PARTIAL** | `C:\WINDOWS\system32\wsl.exe` and `vscode.tunnel-forwarding` are present, but no WSL Linux distribution or remote SSH test server is provisioned on the isolated test host. | Run `wsl --install` or configure an SSH host in `~/.ssh/config`. |

---

## 2. Packaging & Distribution Limitations

| Item | Status | Explanation |
|---|---|---|
| **Windows Authenticode Code Signing** | **UNSIGNED (Local Build)** | `NEXUSIDESetup-x64-user-1.147.0.exe` is compiled locally via Inno Setup `6.4.1` without an EV/OV Authenticode code-signing certificate. Windows SmartScreen may show an "Unknown Publisher" prompt when downloaded on external machines. |
| **Live External Cloud LLM Calls in Automated CI** | **MOCKED IN CI / LIVE READY IN PROD** | Automated E2E tests use `mock_upstream_providers.py` over loopback (`127.0.0.1`) so CI runs deterministically without exposing live billing keys. Production builds connect directly to `https://api.openai.com`, `https://api.anthropic.com`, and `https://generativelanguage.googleapis.com` when user API keys are entered via the `API Keys` modal. |
| **Proprietary Microsoft Marketplace Extensions** | **BY DESIGN** | NEXUS IDE uses the legally redistributable Open VSX Registry (`https://open-vsx.org/vscode/gallery`). Proprietary closed-source Microsoft extensions licensed strictly for official Microsoft Visual Studio Code binaries (such as proprietary Pylance or Remote-WSL closed blobs) must be replaced by their open-source Open VSX equivalents (e.g., `basedpyright`, `pyright`, `jedi`, `debugpy`, `ipykernel`) or installed from `.vsix` where permitted by their license. |
