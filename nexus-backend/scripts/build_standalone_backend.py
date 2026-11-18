"""Builds a self-contained, relocatable Windows x64 Python runtime + FastAPI backend bundle."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE_PYTHON_DIR = Path(sys.base_prefix)
REPO_ROOT = Path(__file__).resolve().parents[2]
VENV_SITE_PACKAGES = REPO_ROOT / ".build" / "nexus-venv" / "Lib" / "site-packages"
BACKEND_SRC_PKG = REPO_ROOT / "nexus-backend" / "src" / "nexus_backend"
OUTPUT_DIST_DIR = REPO_ROOT / ".build" / "nexus-backend-dist"

EXCLUDED_STDLIB_DIRS = frozenset(
	{
		"site-packages",
		"test",
		"tests",
		"tkinter",
		"idlelib",
		"turtledemo",
		"ensurepip",
		"pydoc_data",
		"venv",
		"__pycache__",
	}
)

EXCLUDED_DLL_PREFIXES = (
	"_tkinter",
	"tcl",
	"tk",
	"_test",
	"_ctypes_test",
)

EXCLUDED_SITE_PACKAGES_PREFIXES = (
	"pytest",
	"_pytest",
	"pluggy",
	"iniconfig",
	"pygments",
	"Pygments",
	"pip",
	"setuptools",
	"wheel",
	"nexus_backend",
	"__pycache__",
)


def _ignore_copy(dirpath: str, names: list[str]) -> set[str]:
	ignored: set[str] = set()
	for n in names:
		if n == "__pycache__" or n.endswith((".pyc", ".pyo", ".pdb")):
			ignored.add(n)
	return ignored


def build_bundle(output_dir: Path = OUTPUT_DIST_DIR, *, clean: bool = False) -> dict[str, object]:
	t0 = time.perf_counter()
	exe_file = output_dir / "nexus-backend-engine.exe"
	sp_out = output_dir / "Lib" / "site-packages"
	if not clean and exe_file.is_file() and sp_out.is_dir():
		target_pkg = sp_out / "nexus_backend"
		if target_pkg.exists():
			shutil.rmtree(target_pkg)
		shutil.copytree(BACKEND_SRC_PKG, target_pkg, ignore=_ignore_copy)
		total_files = sum(1 for _ in output_dir.rglob("*") if _.is_file())
		total_bytes = sum(_.stat().st_size for _ in output_dir.rglob("*") if _.is_file())
		return {
			"output_dir": output_dir.as_posix(),
			"executable": exe_file.as_posix(),
			"total_files": total_files,
			"total_size_mb": round(total_bytes / (1024 * 1024), 2),
			"build_duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
		}

	if output_dir.exists():
		shutil.rmtree(output_dir)
	output_dir.mkdir(parents=True, exist_ok=True)

	# 1. Copy core CPython executables and runtime DLLs
	core_files = [
		"python.exe",
		"python3.dll",
		"python314.dll",
		"vcruntime140.dll",
		"vcruntime140_1.dll",
		"LICENSE.txt",
	]
	for fname in core_files:
		src_file = BASE_PYTHON_DIR / fname
		if src_file.is_file():
			shutil.copy2(src_file, output_dir / fname)

	# Also provide nexus-backend-engine.exe as primary supervised executable
	shutil.copy2(BASE_PYTHON_DIR / "python.exe", output_dir / "nexus-backend-engine.exe")

	# 2. Write isolated ._pth files so CPython ignores host PYTHONPATH/PYTHONHOME/Registry/User-Site
	pth_content = ".\nDLLs\nLib\nLib/site-packages\nimport site\n"
	(output_dir / "python314._pth").write_text(pth_content, encoding="utf-8")

	# 3. Copy native extension modules & SQLite3/OpenSSL DLLs
	dll_out = output_dir / "DLLs"
	dll_out.mkdir(parents=True, exist_ok=True)
	for item in (BASE_PYTHON_DIR / "DLLs").iterdir():
		if not item.is_file():
			continue
		if any(item.name.startswith(pfx) for pfx in EXCLUDED_DLL_PREFIXES):
			continue
		if item.suffix.lower() in (".pyd", ".dll", ".cat"):
			shutil.copy2(item, dll_out / item.name)

	# 4. Copy pruned standard library Lib/
	lib_src = BASE_PYTHON_DIR / "Lib"
	lib_out = output_dir / "Lib"
	lib_out.mkdir(parents=True, exist_ok=True)
	for item in lib_src.iterdir():
		if item.name in EXCLUDED_STDLIB_DIRS or item.name.endswith((".pyc", ".pyo")):
			continue
		if item.is_dir():
			shutil.copytree(item, lib_out / item.name, ignore=_ignore_copy)
		elif item.is_file():
			shutil.copy2(item, lib_out / item.name)

	# 5. Copy production site-packages
	sp_out = lib_out / "site-packages"
	sp_out.mkdir(parents=True, exist_ok=True)
	for item in VENV_SITE_PACKAGES.iterdir():
		if any(item.name.startswith(pfx) for pfx in EXCLUDED_SITE_PACKAGES_PREFIXES):
			continue
		if item.name.endswith((".pth", ".egg-link")):
			continue
		if item.is_dir():
			shutil.copytree(item, sp_out / item.name, ignore=_ignore_copy)
		elif item.is_file():
			shutil.copy2(item, sp_out / item.name)

	# 6. Copy nexus_backend package into Lib/site-packages/nexus_backend
	shutil.copytree(BACKEND_SRC_PKG, sp_out / "nexus_backend", ignore=_ignore_copy)

	# 7. Remove any direct_url.json or INSTALLER files in .dist-info that might reference local build paths
	for dist_info in sp_out.glob("*.dist-info"):
		for meta_file in ("direct_url.json", "RECORD"):
			p = dist_info / meta_file
			if p.is_file():
				p.unlink()

	total_files = sum(1 for _ in output_dir.rglob("*") if _.is_file())
	total_bytes = sum(_.stat().st_size for _ in output_dir.rglob("*") if _.is_file())
	elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

	summary = {
		"output_dir": output_dir.as_posix(),
		"executable": (output_dir / "nexus-backend-engine.exe").as_posix(),
		"total_files": total_files,
		"total_size_mb": round(total_bytes / (1024 * 1024), 2),
		"build_duration_ms": elapsed_ms,
	}
	return summary


def verify_bundle(output_dir: Path = OUTPUT_DIST_DIR) -> dict[str, object]:
	exe = output_dir / "nexus-backend-engine.exe"
	if not exe.is_file():
		raise RuntimeError(f"Bundled executable missing: {exe}")

	# Verify with stripped environment (no PATH to system Python, no PYTHONPATH, no PYTHONHOME)
	isolated_env = {
		"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
		"TEMP": os.environ.get("TEMP", r"C:\Windows\Temp"),
		"TMP": os.environ.get("TMP", r"C:\Windows\Temp"),
		"PATH": r"C:\Windows\System32;C:\Windows",
		"PYTHONUNBUFFERED": "1",
		"PYTHONUTF8": "1",
	}

	probe_code = (
		"import sys, sqlite3, ssl, fastapi, uvicorn, pydantic, sqlalchemy, aiosqlite, httpx, nexus_backend; "
		"conn = sqlite3.connect(':memory:'); "
		"conn.execute('CREATE VIRTUAL TABLE t USING fts5(c)'); "
		"conn.execute('INSERT INTO t(c) VALUES (\"nexus fts5 ok\")'); "
		"row = conn.execute('SELECT c FROM t WHERE t MATCH \"nexus\"').fetchone()[0]; "
		"print( '__VERIFY_JSON__=' + __import__('json').dumps({"
		"'executable': sys.executable, 'prefix': sys.prefix, 'version': nexus_backend.__version__, "
		"'sqlite_version': sqlite3.sqlite_version, 'fts5_probe': row, 'sys_path': sys.path"
		"}))"
	)

	proc = subprocess.run(
		[str(exe), "-c", probe_code],
		cwd=str(output_dir),
		env=isolated_env,
		capture_output=True,
		text=True,
		timeout=15,
		check=True,
	)
	for line in proc.stdout.splitlines():
		if line.startswith("__VERIFY_JSON__="):
			data = json.loads(line.split("=", 1)[1])
			# Ensure no external site-packages leaked into sys.path
			for p in data["sys_path"]:
				if "AppData" in p or "Program Files" in p or ".build\\nexus-venv" in p:
					raise RuntimeError(f"Non-isolated path leaked into bundled sys.path: {p}")
			return data
	raise RuntimeError(f"Verification banner not found in stdout: {proc.stdout}\n{proc.stderr}")


if __name__ == "__main__":
	build_info = build_bundle()
	verify_info = verify_bundle()
	print(json.dumps({"build": build_info, "verify": verify_info}, indent=2))
