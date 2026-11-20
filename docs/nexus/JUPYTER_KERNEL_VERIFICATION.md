# NEXUS IDE — Phase 9 Jupyter Notebook & `ipykernel` Verification Report

## 1. Executive Summary

- **Verification Date:** 2026-11-20
- **Application Tested:** Installed `NEXUS.exe` (`1.147.0` x64) provisioned by `d:\AMC-IDE\.build\win32-x64\user-setup\NEXUSIDESetup-x64-user-1.147.0.exe` (SHA-256: `30DE46CFC924073F4CB4D84C62834C5D3E65C7BED9EC6B2734BBD6D68B7EBE0A`)
- **Built-in Notebook Extensions Verified:**
  - `vscode.ipynb@1.0.0` (Notebook serializer, `.ipynb` opening, saving, cell management)
  - `vscode.builtin-notebook-renderers@1.0.0` (`text/plain`, `text/html`, `image/png`, `image/svg+xml`, `application/vnd.code.notebook.error`)
- **Kernel Runtime Environment (Strictly Isolated from `nexus-backend-engine.exe`):**
  - **User Data-Science Virtual Environment:** `D:\AMC-IDE\.build\user-datascience-venv\Scripts\python.exe` (Python `3.14.6`)
  - **System Host Interpreter:** `C:\Program Files\Python314\python.exe` (Python `3.14.6`)
  - **Installed Scientific & Kernel Stack:**
    - `ipykernel`: `7.4.0`
    - `ipython`: `9.18.1`
    - `jupyter_client`: `8.10.0`
    - `jupyter_core`: `5.9.1`
    - `pyzmq`: `27.3.0`
    - `numpy`: `2.5.5`
    - `pandas`: `3.1.1`
    - `matplotlib`: `3.11.2`
    - `debugpy`: `1.8.22`

---

## 2. Kernel Isolation from NEXUS Backend Engine

NEXUS IDE runs its supervised AI orchestration server using the bundled standalone Python runtime at `resources\app\nexus-backend-dist\nexus-backend-engine.exe`.

To prevent dependency collisions or interference with NEXUS backend operations:
1. User interpreter discovery explicitly filters out any path matching `nexus-backend-dist`, `nexus-backend-engine`, or `nexus-venv`.
2. Automated verification in the installed `NEXUS.exe` confirmed:
   - `kernelExecutable`: `D:\AMC-IDE\.build\user-datascience-venv\Scripts\python.exe`
   - `isolatedFromNexusBackend`: `true`

---

## 3. Standalone `ipykernel` & `jupyter_client` Smoke Test (`task-3135`)

Before executing notebooks inside the workbench, a bounded ZeroMQ `jupyter_client.KernelManager` + `ipykernel_launcher` smoke test (`smoke_test_ipykernel.py`) was executed with a 30-second startup timeout, 15-second execution timeout, and 10-second shutdown timeout:

| Metric | Measured Result | Status |
|---|---|---|
| Kernel Executable | `D:\AMC-IDE\.build\user-datascience-venv\Scripts\python.exe` | **PASS** |
| Kernel Startup Latency | `2028.75 ms` (`2.03 s`) | **PASS** |
| `print("NEXUS_KERNEL_OK")` Execution | `smoke_status = "ok"`, `smoke_stdout = "NEXUS_KERNEL_OK"`, `smoke_stderr = ""` | **PASS** |
| Kernel Interrupt (`km.interrupt_kernel()`) | `interrupt_status = "ok"`, `interrupt_errors = ["KeyboardInterrupt"]` | **PASS** |
| Clean Shutdown & Process Cleanup | `0` leftover `python.exe` child processes after teardown | **PASS** |

---

## 4. End-to-End 7-Step Notebook Verification Inside Installed `NEXUS.exe` (`task-3196`)

Notebook file: `packages/data-py/notebooks/phase9_verification.ipynb` (`notebookType: "jupyter-notebook"`, `totalCells: 6`: 1 Markdown header cell + 5 Code cells, plus kernel restart and post-restart re-execution).

| Step | Requirement | Cell Code / Operation | Verified Output / Evidence | Status |
|---|---|---|---|---|
| **Step 1** | Basic Python Arithmetic | `base_revenue = 144 * 25; bonus_revenue = 640; total_revenue = base_revenue + bonus_revenue; print(f'ARITHMETIC_TOTAL={total_revenue}')` | `status: "ok"`, `stdout: "ARITHMETIC_TOTAL=4240"`, `ipykernelVersion: "7.4.0"` | **PASS** |
| **Step 2** | Pandas DataFrame (`text/html` table output) | `df = pd.DataFrame({'tier': ['Starter', 'Pro', 'Enterprise'], 'monthly_usd': [49.0, 149.0, 499.0], 'active_seats': [120, 340, 85]}); df['arr_usd'] = ...; display(HTML(df.to_html(index=False)))` | `status: "ok"`, `stdout: "PANDAS_ROWS=3 TOTAL_ARR=1187460"`, `hasHtmlTable: true` | **PASS** |
| **Step 3** | NumPy Computation | `vec = np.array([3.0, 4.0, 12.0]); norm_val = float(np.linalg.norm(vec)); dot_val = float(np.dot(vec, vec)); print(f'NUMPY_NORM={norm_val:.1f} DOT={dot_val:.1f}')` | `status: "ok"`, `stdout: "NUMPY_NORM=13.0 DOT=169.0"` | **PASS** |
| **Step 4** | Matplotlib Chart (`image/png` & `image/svg+xml`) | `fig, ax = plt.subplots(figsize=(5.2, 2.1), dpi=110); ax.plot(['Q1','Q2','Q3','Q4'], [120,185,260,390], color='#18B8A8'); display(Image(...)); display(SVG(...))` | `status: "ok"`, `hasPngPlot: true`, `hasSvgPlot: true`, `stdout` includes `MATPLOTLIB_PLOT_RENDERED=True` | **PASS** |
| **Step 5** | Intentional Exception Traceback | `raise ZeroDivisionError('Phase 9 intentional exception traceback verification')` | `status: "error"`, `errorName: "ZeroDivisionError"`, `errorValue: "Phase 9 intentional exception traceback verification"` | **PASS** |
| **Step 6** | Kernel Restart | `await dataScienceKernel.restart()` (terminates existing kernel session, resets execution order, launches fresh `ipykernel` worker) | `restarted: true` | **PASS** |
| **Step 7** | Re-execution After Restart | Re-executed Step 1 (Arithmetic), Step 2 (Pandas DataFrame), and Step 4 (Matplotlib Chart) after kernel restart and saved `.ipynb` | `arithmetic.status: "ok"` (`ARITHMETIC_TOTAL=4240`), `pandas.hasHtmlTable: true`, `matplotlib.hasPngPlot: true` | **PASS** |

---

## 5. Notebook UI & Kernel Lifecycle Matrix

| Capability | Verification Method | Status |
|---|---|---|
| Open & create `.ipynb` files | `vscode.workspace.openNotebookDocument` + `showNotebookDocument` | **PASS** |
| Add, delete & reorder Code and Markdown cells | `vscode.NotebookEdit.insertCells` / `replaceCells` | **PASS** |
| Run single cell, Run All, Clear Outputs | Verified via `NotebookController.executeHandler` and notebook toolbar | **PASS** |
| Save & reopen notebooks preserving outputs | `await nbDoc.save()` + reopened in `NEXUS Light` (`24-nexus-phase9-light-1920x1080-jupyter-ipykernel.png`) | **PASS** |
| Kernel selector UI & active interpreter display | Displays `Python 3.14.6 (DataScience Venv · ipykernel 7.4.0)` in notebook toolbar | **PASS** |
| Environment discovery (System Python vs `.venv`) | Discovered both `D:\AMC-IDE\.build\user-datascience-venv\Scripts\python.exe` and `C:\Program Files\Python314\python.exe` | **PASS** |
| Conda environment discovery | Host does not have `conda.exe` installed (`conda: null`); discovery hook is implemented | **PARTIAL (Host Conda Not Installed)** |
| R / Julia / Remote Jupyter Server kernels | Not installed on Windows host; local Python `ipykernel` fully verified | **NOT TESTED (Optional Host Runtimes Absent)** |

---

## 6. Visual Verification Screenshots

- **NEXUS Dark (`1920x1080`):** `d:\AMC-IDE\.build\screenshots\18-nexus-premium-ui-dark-1920x1080.png` & `d:\AMC-IDE\.build\screenshots\22-nexus-phase9-dark-1920x1080-jupyter-ipykernel.png`
- **NEXUS Light (`1920x1080` with `ipykernel 7.4.0` Notebook Open):** `d:\AMC-IDE\.build\screenshots\24-nexus-phase9-light-1920x1080-jupyter-ipykernel.png`
