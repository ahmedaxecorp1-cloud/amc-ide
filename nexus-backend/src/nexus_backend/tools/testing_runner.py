"""Testing, Typechecking, Linting, and Authorized Playwright Verification Runner."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

from ..security.policy import WorkspacePermissionGuard
from .code_intelligence import CodeIntelligenceEngine
from .git_worktree import _IGNORED_DIRS
from .schemas import TestExecutionSummary, ToolPermissionDeniedError
from .terminal import ScopedTerminalExecutor


class TestingAndDebuggingRunner:
	"""Discovers and executes real unit/integration tests, typechecks, and Playwright checks."""

	def __init__(
		self,
		*,
		terminal: ScopedTerminalExecutor | None = None,
		code_intel: CodeIntelligenceEngine | None = None,
	) -> None:
		self.terminal = terminal or ScopedTerminalExecutor()
		self.code_intel = code_intel or CodeIntelligenceEngine()

	def discover_tests(self, workspace_root: Path) -> dict[str, Any]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		py_test_files: list[str] = []
		js_test_files: list[str] = []
		test_cases: list[dict[str, Any]] = []

		for dirpath, dirnames, filenames in os.walk(resolved_root):
			dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS)
			for fname in sorted(filenames):
				fpath = Path(dirpath) / fname
				if fpath.is_symlink():
					continue
				rel_posix = fpath.resolve().relative_to(resolved_root).as_posix()
				ok, _, _ = guard.check_path(rel_posix, for_write=False)
				if not ok:
					continue

				if (fname.startswith("test_") and fname.endswith(".py")) or fname.endswith("_test.py"):
					py_test_files.append(rel_posix)
					for sym in self.code_intel._extract_python_symbols(fpath, rel_posix):
						if sym["name"].startswith("test_") or ".test_" in sym["name"]:
							test_cases.append(sym)
				elif fname.endswith((".test.ts", ".test.js", ".spec.ts", ".spec.js")):
					js_test_files.append(rel_posix)

		framework = "pytest" if py_test_files else ("node_test" if js_test_files else "pytest")
		return {
			"framework": framework,
			"test_files": py_test_files + js_test_files,
			"test_cases": test_cases,
		}

	async def run_tests(
		self,
		workspace_root: Path,
		*,
		targets: list[str] | None = None,
		framework: str = "auto",
		timeout_sec: float = 60.0,
	) -> tuple[TestExecutionSummary, dict[str, Any]]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)

		safe_targets: list[str] = []
		if targets:
			for t in targets:
				t_clean = str(t).strip()
				if not t_clean:
					continue
				allowed, reason, _ = guard.check_path(t_clean, for_write=False)
				if not allowed:
					raise ToolPermissionDeniedError(reason or f"Invalid test target '{t_clean}'.")
				safe_targets.append(f'"{t_clean}"')

		if framework == "auto":
			discovered = self.discover_tests(resolved_root)
			framework = str(discovered["framework"])

		if framework == "node_test":
			target_args = " ".join(safe_targets) if safe_targets else ""
			command = f"node --test {target_args}".strip()
		elif framework == "unittest":
			target_args = " ".join(safe_targets) if safe_targets else "discover"
			command = f'"{sys.executable}" -m unittest {target_args}'.strip()
		else:
			framework = "pytest"
			target_args = " ".join(safe_targets) if safe_targets else ""
			command = f'"{sys.executable}" -m pytest -q {target_args}'.strip()

		exec_res = await self.terminal.execute_command(
			workspace_root=resolved_root,
			command=command,
			timeout_sec=timeout_sec,
		)
		combined = f"{exec_res['stdout']}\n{exec_res['stderr']}".strip()
		exit_code = int(exec_res["exit_code"])
		passed = exit_code == 0 and not exec_res.get("timed_out", False) and not exec_res.get("canceled", False)

		passed_count = 0
		failed_count = 0
		skipped_count = 0

		m_pass = re.search(r"(\d+)\s+passed", combined)
		if m_pass:
			passed_count = int(m_pass.group(1))
		m_fail = re.search(r"(\d+)\s+(?:failed|error)", combined)
		if m_fail:
			failed_count = int(m_fail.group(1))
		m_skip = re.search(r"(\d+)\s+skipped", combined)
		if m_skip:
			skipped_count = int(m_skip.group(1))

		if passed and passed_count == 0:
			# Fallback for unittest "Ran N tests"
			m_ran = re.search(r"Ran\s+(\d+)\s+tests?", combined)
			if m_ran:
				passed_count = int(m_ran.group(1))

		failed_tests: list[str] = []
		for line in combined.splitlines():
			if line.startswith("FAILED "):
				failed_tests.append(line.split("FAILED ", 1)[1].split(" - ")[0].strip())

		summary = TestExecutionSummary(
			framework=framework,
			command=command,
			passed=passed,
			exit_code=exit_code,
			passed_count=passed_count,
			failed_count=failed_count if not passed and failed_count == 0 else failed_count,
			skipped_count=skipped_count,
			failed_tests=failed_tests,
			failure_diagnostics=combined[-2000:] if not passed else "",
		)
		return summary, exec_res

	async def run_typecheck_lint(
		self,
		workspace_root: Path,
		*,
		targets: list[str] | None = None,
	) -> dict[str, Any]:
		diag_res = self.code_intel.get_diagnostics(workspace_root, paths=targets)
		diagnostics = list(diag_res.get("diagnostics", []))
		passed = len(diagnostics) == 0
		return {
			"passed": passed,
			"diagnostics": diagnostics,
		}

	async def run_playwright_test(
		self,
		workspace_root: Path,
		test_file: str,
		*,
		timeout_sec: float = 90.0,
	) -> tuple[TestExecutionSummary, dict[str, Any]]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		allowed, reason, _ = guard.check_path(test_file, for_write=False)
		if not allowed:
			raise ToolPermissionDeniedError(reason or f"Denied Playwright test file '{test_file}'.")

		full_test = (resolved_root / test_file).resolve()
		if not full_test.exists():
			raise FileNotFoundError(f"Playwright test file '{test_file}' does not exist.")

		if test_file.endswith(".py"):
			command = f'"{sys.executable}" -m pytest -q "{test_file}"'
		else:
			command = f'node --test "{test_file}"'

		exec_res = await self.terminal.execute_command(
			workspace_root=resolved_root,
			command=command,
			timeout_sec=timeout_sec,
		)
		exit_code = int(exec_res["exit_code"])
		passed = exit_code == 0 and not exec_res.get("timed_out", False)
		combined = f"{exec_res['stdout']}\n{exec_res['stderr']}".strip()
		summary = TestExecutionSummary(
			framework="playwright",
			command=command,
			passed=passed,
			exit_code=exit_code,
			passed_count=1 if passed else 0,
			failed_count=0 if passed else 1,
			failed_tests=[] if passed else [test_file],
			failure_diagnostics=combined[-2000:] if not passed else "",
		)
		return summary, exec_res
