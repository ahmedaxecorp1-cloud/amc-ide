"""Controlled Terminal Execution with command risk classification, timeouts, cancellation, and process-tree cleanup."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..security.policy import WorkspacePermissionGuard
from ..security.redactor import default_redactor
from .schemas import ToolPermissionDeniedError, ToolRiskLevel


@dataclass
class CommandClassification:
	"""Result of deterministic command safety classification."""

	allowed: bool
	requires_approval: bool
	risk_level: ToolRiskLevel
	reason: str


_BLOCKED_COMMAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
	(
		"Privilege escalation command (sudo/runas) is forbidden.",
		re.compile(r"(?:^|[;&|]\s*)(?:sudo|runas|su\s+-)\b", re.IGNORECASE),
	),
	(
		"Obfuscated PowerShell encoded command is forbidden.",
		re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b.*-(?:e|enc|encodedcommand)\b", re.IGNORECASE),
	),
	(
		"Direct credential vault or private key extraction command is forbidden.",
		re.compile(
			r"(?:credentials\.dpapi\.json|\.ssh[/\\]id_(?:rsa|ed25519)|\.aws[/\\]credentials|safeStorage)",
			re.IGNORECASE,
		),
	),
	(
		"Remote shell pipe execution (curl/wget | sh/iex) is forbidden.",
		re.compile(
			r"\b(?:curl|wget|Invoke-WebRequest|iwr)\b.*\|\s*(?:sh|bash|zsh|pwsh|powershell|iex|Invoke-Expression)\b",
			re.IGNORECASE,
		),
	),
)

_HIGH_RISK_APPROVAL_PATTERNS: tuple[tuple[ToolRiskLevel, str, re.Pattern[str]], ...] = (
	(
		"critical",
		"Destructive filesystem deletion requires explicit user approval.",
		re.compile(
			r"\b(?:rm\s+-[rRfF]+|del\s+/[fFsSqQ]|rmdir\s+/[sSqQ]|Remove-Item\b.*-Recurse|Format-Volume)\b",
			re.IGNORECASE,
		),
	),
	(
		"critical",
		"Destructive or remote-mutating Git operation requires explicit user approval.",
		re.compile(
			r"\bgit\s+(?:reset\s+--hard|clean\s+-[fdxFDX]+|push\b|branch\s+-[dD]\b|rebase\b|commit\s+--amend|checkout\s+--\s+\.)\b",
			re.IGNORECASE,
		),
	),
	(
		"critical",
		"External package publishing or production deployment requires explicit user approval.",
		re.compile(
			r"\b(?:npm\s+publish|pnpm\s+publish|twine\s+upload|cargo\s+publish|gh\s+release\s+create|kubectl\s+apply|terraform\s+apply)\b",
			re.IGNORECASE,
		),
	),
	(
		"high",
		"Outbound network data transfer command requires explicit user approval.",
		re.compile(
			r"\b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod)\b",
			re.IGNORECASE,
		),
	),
)

_SAFE_SCOPED_DEV_PREFIXES: tuple[re.Pattern[str], ...] = (
	re.compile(r"^(?:python|python3|py)\s+-m\s+(?:pytest|unittest|py_compile)\b", re.IGNORECASE),
	re.compile(r"^pytest\b", re.IGNORECASE),
	re.compile(r"^node\s+--test\b", re.IGNORECASE),
	re.compile(r"^git\s+(?:status|diff|log|rev-parse|branch\s+--list)\b", re.IGNORECASE),
	re.compile(r"^(?:ruff|mypy|oxlint|tsc)\b", re.IGNORECASE),
)


class CommandSafetyClassifier:
	"""Deterministically classifies terminal commands before execution."""

	def classify(self, command: str) -> CommandClassification:
		cleaned = command.strip()
		if not cleaned:
			return CommandClassification(
				allowed=False,
				requires_approval=False,
				risk_level="low",
				reason="Empty command cannot be executed.",
			)

		for reason, pattern in _BLOCKED_COMMAND_PATTERNS:
			if pattern.search(cleaned):
				return CommandClassification(
					allowed=False,
					requires_approval=False,
					risk_level="critical",
					reason=reason,
				)

		for risk, reason, pattern in _HIGH_RISK_APPROVAL_PATTERNS:
			if pattern.search(cleaned):
				return CommandClassification(
					allowed=True,
					requires_approval=True,
					risk_level=risk,
					reason=reason,
				)

		# Check if command contains shell chaining (&&, ||, ;, |, >) outside simple test invocations
		has_chaining = bool(re.search(r"(?:&&|\|\||;|\||`|\$\()", cleaned))
		if not has_chaining:
			for safe_pat in _SAFE_SCOPED_DEV_PREFIXES:
				if safe_pat.search(cleaned):
					return CommandClassification(
						allowed=True,
						requires_approval=False,
						risk_level="low",
						reason="Verified read-only or test/verification development command.",
					)
			# Also allow direct active-venv python -m pytest / unittest invocations
			norm_cmd = cleaned.replace("\\", "/").lower()
			if ("python" in norm_cmd or "pytest" in norm_cmd) and any(
				m in norm_cmd for m in ("-m pytest", "-m unittest", "-m py_compile")
			):
				return CommandClassification(
					allowed=True,
					requires_approval=False,
					risk_level="low",
					reason="Verified Python test/compile verification command.",
				)

		return CommandClassification(
			allowed=True,
			requires_approval=True,
			risk_level="high",
			reason="Arbitrary shell command requires explicit user approval before execution.",
		)


def kill_process_tree(pid: int) -> None:
	"""Terminate a process and all of its descendant child processes across Windows and POSIX."""
	if pid <= 0:
		return
	if sys.platform == "win32":
		try:
			subprocess.run(
				["taskkill", "/F", "/T", "/PID", str(pid)],
				capture_output=True,
				timeout=5.0,
				check=False,
			)
		except Exception:
			pass
	else:
		import signal

		try:
			os.killpg(os.getpgid(pid), signal.SIGKILL)
		except Exception:
			try:
				os.kill(pid, signal.SIGKILL)
			except Exception:
				pass


class ScopedTerminalExecutor:
	"""Executes approved commands inside an authorized workspace with timeout, cancellation, and tree cleanup."""

	def __init__(self) -> None:
		self.classifier = CommandSafetyClassifier()

	async def execute_command(
		self,
		*,
		workspace_root: Path,
		command: str,
		cwd: str | Path | None = None,
		timeout_sec: float = 30.0,
		cancel_event: asyncio.Event | None = None,
		max_output_bytes: int = 65_536,
	) -> dict[str, Any]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)

		if cwd is not None and str(cwd).strip() not in ("", "."):
			allowed, reason, _ = guard.check_path(cwd, for_write=False)
			if not allowed:
				raise ToolPermissionDeniedError(
					reason or f"Working directory '{cwd}' is outside authorized workspace."
				)
			cand_cwd = Path(str(cwd).strip())
			effective_cwd = (resolved_root / cand_cwd).resolve() if not cand_cwd.is_absolute() else cand_cwd.resolve()
		else:
			effective_cwd = resolved_root

		if not effective_cwd.exists() or not effective_cwd.is_dir():
			raise FileNotFoundError(f"Working directory '{effective_cwd.as_posix()}' does not exist.")

		classification = self.classifier.classify(command)
		if not classification.allowed:
			raise ToolPermissionDeniedError(classification.reason)

		creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
		start_new_session = sys.platform != "win32"

		proc_env = dict(os.environ)
		existing_py_path = proc_env.get("PYTHONPATH", "")
		proc_env["PYTHONPATH"] = (
			f"{effective_cwd}{os.pathsep}{existing_py_path}" if existing_py_path else str(effective_cwd)
		)

		proc = await asyncio.create_subprocess_shell(
			command,
			cwd=str(effective_cwd),
			env=proc_env,
			stdout=asyncio.subprocess.PIPE,
			stderr=asyncio.subprocess.PIPE,
			creationflags=creationflags,
			start_new_session=start_new_session,
		)

		stdout_chunks: list[bytes] = []
		stderr_chunks: list[bytes] = []
		stdout_len = 0
		stderr_len = 0

		async def _read_stream(stream: asyncio.StreamReader | None, is_err: bool) -> None:
			nonlocal stdout_len, stderr_len
			if stream is None:
				return
			while True:
				chunk = await stream.read(4096)
				if not chunk:
					break
				if is_err:
					if stderr_len < max_output_bytes:
						stderr_chunks.append(chunk[: max_output_bytes - stderr_len])
						stderr_len += len(chunk)
				else:
					if stdout_len < max_output_bytes:
						stdout_chunks.append(chunk[: max_output_bytes - stdout_len])
						stdout_len += len(chunk)

		async def _wait_proc() -> int:
			await asyncio.gather(
				_read_stream(proc.stdout, False),
				_read_stream(proc.stderr, True),
			)
			return await proc.wait()

		wait_task = asyncio.create_task(_wait_proc())
		timed_out = False
		canceled = False

		try:
			if cancel_event is not None:
				cancel_waiter = asyncio.create_task(cancel_event.wait())
				done, _ = await asyncio.wait(
					{wait_task, cancel_waiter},
					timeout=timeout_sec,
					return_when=asyncio.FIRST_COMPLETED,
				)
				cancel_waiter.cancel()
				if cancel_event.is_set() and not wait_task.done():
					canceled = True
					if proc.pid:
						await asyncio.to_thread(kill_process_tree, proc.pid)
					wait_task.cancel()
				elif not done:
					timed_out = True
					if proc.pid:
						await asyncio.to_thread(kill_process_tree, proc.pid)
					wait_task.cancel()
			else:
				await asyncio.wait_for(wait_task, timeout=timeout_sec)
		except TimeoutError:
			timed_out = True
			if proc.pid:
				await asyncio.to_thread(kill_process_tree, proc.pid)
			wait_task.cancel()
		except asyncio.CancelledError:
			canceled = True
			if proc.pid:
				await asyncio.to_thread(kill_process_tree, proc.pid)
			wait_task.cancel()
			raise
		finally:
			if proc.returncode is None and proc.pid:
				await asyncio.to_thread(kill_process_tree, proc.pid)

		exit_code = proc.returncode if proc.returncode is not None else (-1 if timed_out or canceled else 0)
		stdout_str = default_redactor.redact(b"".join(stdout_chunks).decode("utf-8", errors="replace"))
		stderr_str = default_redactor.redact(b"".join(stderr_chunks).decode("utf-8", errors="replace"))

		return {
			"exit_code": exit_code,
			"stdout": stdout_str,
			"stderr": stderr_str,
			"timed_out": timed_out,
			"canceled": canceled,
			"pid": proc.pid,
			"risk_level": classification.risk_level,
		}
