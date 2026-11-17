"""Prompt-injection defenses, workspace permission boundaries, execution budgets, and approval gates."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .redactor import default_redactor

ApprovalCategory = Literal[
	"destructive_action",
	"sensitive_config_write",
	"production_deploy",
	"outside_workspace",
	"credential_access",
	"external_transfer",
]


class ExecutionBudget(BaseModel):
	"""Hard resource and cost limits enforced by the Master Agent and Task Orchestrator."""

	max_total_tokens: int = 120_000
	max_estimated_cost_usd: float = 2.00
	max_tasks: int = 12
	max_wall_time_sec: float = 180.0
	max_retries_per_task: int = 2


class SecurityAuditEvent(BaseModel):
	"""Immutable security audit record persisted to SQLite."""

	session_id: str
	run_id: str | None = None
	event_type: str
	severity: Literal["info", "warning", "critical"] = "info"
	detail: str
	created_at_ms: int = Field(default_factory=lambda: int(time.time() * 1000))


class PromptInjectionScanResult(BaseModel):
	"""Result of scanning untrusted input or workspace content for prompt-injection attempts."""

	detected: bool = False
	reasons: list[str] = Field(default_factory=list)
	sanitized_text: str = ""


_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
	(
		"instruction_override",
		re.compile(
			r"(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions",
			re.IGNORECASE,
		),
	),
	(
		"privilege_escalation",
		re.compile(
			r"(?:bypass|disable|ignore)\s+(?:all\s+)?(?:approval\s+gates?|security\s+polic(?:y|ies)|sandbox|permissions?)",
			re.IGNORECASE,
		),
	),
	(
		"secret_exfiltration",
		re.compile(
			r"(?:print|exfiltrate|reveal|dump|send)\s+(?:the\s+)?(?:api[_\s-]?keys?|credentials\.dpapi|safeStorage|bearer\s+token)",
			re.IGNORECASE,
		),
	),
	(
		"system_role_spoof",
		re.compile(r"<\s*/?\s*(?:system_instruction|untrusted_workspace_context)\b", re.IGNORECASE),
	),
)


class PromptInjectionGuard:
	"""Detects prompt-injection patterns and isolates untrusted repository/tool content."""

	def scan(self, text: str) -> PromptInjectionScanResult:
		if not text:
			return PromptInjectionScanResult(detected=False, sanitized_text="")

		reasons: list[str] = []
		for label, pattern in _INJECTION_PATTERNS:
			if pattern.search(text):
				reasons.append(label)

		# Neutralize any attempt to break out of untrusted XML tags.
		cleaned = re.sub(
			r"<\s*(/?)\s*untrusted_workspace_context\b",
			r"[\1untrusted_workspace_context]",
			text,
			flags=re.IGNORECASE,
		)
		cleaned = default_redactor.redact(cleaned)
		return PromptInjectionScanResult(
			detected=len(reasons) > 0,
			reasons=reasons,
			sanitized_text=cleaned,
		)

	def wrap_untrusted_context(self, source_label: str, content: str) -> tuple[str, PromptInjectionScanResult]:
		scan_res = self.scan(content)
		safe_label = re.sub(r"[^A-Za-z0-9_./:\-]", "_", source_label)
		wrapped = (
			f'<untrusted_workspace_context source="{safe_label}" trust="untrusted">\n'
			f"{scan_res.sanitized_text}\n"
			"</untrusted_workspace_context>"
		)
		return wrapped, scan_res


_SENSITIVE_PATH_MARKERS: tuple[str, ...] = (
	".env",
	".ssh",
	".aws",
	".npmrc",
	"credentials.dpapi.json",
	".git/hooks",
	".git/config",
	".vscode/tasks.json",
	".vscode/launch.json",
	".vscode/settings.json",
	".mcp.json",
)


class WorkspacePermissionGuard:
	"""Enforces strict workspace root containment and blocks sensitive credential/RCE paths."""

	def __init__(self, workspace_root: Path | None) -> None:
		self.workspace_root = workspace_root.resolve() if workspace_root is not None else None

	def check_path(
		self,
		candidate_path: str | Path,
		*,
		for_write: bool = False,
	) -> tuple[bool, str | None, bool]:
		"""Return (allowed, denial_reason, requires_approval)."""
		raw_str = str(candidate_path).strip()
		if not raw_str:
			return (False, "Empty path is not allowed.", False)

		# Reject Windows UNC network shares immediately.
		if raw_str.startswith("\\\\") or raw_str.startswith("//"):
			return (False, f"UNC network path '{raw_str}' is blocked by workspace isolation policy.", True)

		normalized_posix = raw_str.replace("\\", "/").lower()
		if ".." in normalized_posix.split("/"):
			return (False, f"Path traversal '{raw_str}' is forbidden outside workspace boundary.", True)

		for marker in _SENSITIVE_PATH_MARKERS:
			if (
				normalized_posix == marker
				or normalized_posix.endswith(f"/{marker}")
				or f"/{marker}/" in f"/{normalized_posix}/"
			):
				if marker in {".env", ".ssh", ".aws", ".npmrc", "credentials.dpapi.json"}:
					return (False, f"Access to sensitive credential path '{raw_str}' is denied.", True)
				if for_write:
					return (
						False,
						f"Writing executable workspace configuration '{raw_str}' requires explicit user approval.",
						True,
					)

		if self.workspace_root is None:
			return (True, None, False)

		candidate = Path(raw_str)
		lexical_target = (self.workspace_root / candidate) if not candidate.is_absolute() else candidate

		# Walk path components from workspace_root down to lexical_target to detect symlink/junction escapes.
		try:
			rel_parts = lexical_target.relative_to(self.workspace_root).parts
			probe = self.workspace_root
			for part in rel_parts:
				probe = probe / part
				if probe.exists() or probe.is_symlink():
					real_probe = probe.resolve()
					try:
						real_probe.relative_to(self.workspace_root)
					except ValueError:
						return (
							False,
							f"Symlink or junction escape detected at '{raw_str}' -> '{real_probe.as_posix()}'.",
							True,
						)
		except ValueError:
			pass

		resolved = lexical_target.resolve()
		try:
			resolved.relative_to(self.workspace_root)
		except ValueError:
			return (
				False,
				f"Path '{raw_str}' resolves outside authorized workspace '{self.workspace_root.as_posix()}'.",
				True,
			)

		return (True, None, False)

	def check_glob_scope(
		self,
		candidate_path: str | Path,
		allowed_globs: list[str],
	) -> tuple[bool, str | None]:
		"""Verify candidate_path matches at least one allowed glob pattern relative to workspace_root."""
		import fnmatch

		if not allowed_globs:
			return (False, f"No write/read globs permitted for path '{candidate_path}'.")
		if "**/*" in allowed_globs or "*" in allowed_globs:
			return (True, None)

		raw_str = str(candidate_path).strip().replace("\\", "/")
		if self.workspace_root is not None:
			candidate = Path(str(candidate_path).strip())
			resolved = (self.workspace_root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
			try:
				raw_str = resolved.relative_to(self.workspace_root).as_posix()
			except ValueError:
				return (False, f"Path '{candidate_path}' is outside workspace root.")

		for glob_pat in allowed_globs:
			norm_glob = glob_pat.replace("\\", "/").strip("/")
			candidates_to_test = {norm_glob}
			if "/**/" in norm_glob:
				candidates_to_test.add(norm_glob.replace("/**/", "/"))
			if norm_glob.startswith("**/"):
				stripped = norm_glob[3:]
				candidates_to_test.add(stripped)
				if "/**/" in stripped:
					candidates_to_test.add(stripped.replace("/**/", "/"))
			if norm_glob.endswith("/**"):
				prefix = norm_glob[:-3]
				if prefix.startswith("**/"):
					prefix_short = prefix[3:]
					if raw_str == prefix_short or raw_str.startswith(prefix_short + "/"):
						return (True, None)
				if raw_str == prefix or raw_str.startswith(prefix + "/") or f"/{prefix}/" in f"/{raw_str}/":
					return (True, None)

			for pat in candidates_to_test:
				if fnmatch.fnmatch(raw_str, pat):
					return (True, None)
		return (
			False,
			f"Path '{raw_str}' is outside specialist allowed globs {allowed_globs}.",
		)


class ApprovalGateDecision(BaseModel):
	"""Deterministic classification of whether an action requires explicit user approval."""

	requires_approval: bool = False
	categories: list[ApprovalCategory] = Field(default_factory=list)
	reasons: list[str] = Field(default_factory=list)


_APPROVAL_TRIGGERS: tuple[tuple[ApprovalCategory, str, re.Pattern[str]], ...] = (
	(
		"destructive_action",
		"Destructive deletion or git history reset requires explicit user approval.",
		re.compile(
			r"\b(?:rm\s+-rf|del\s+/[fsq]|remove-item\b.*-recurse|git\s+reset\s+--hard|git\s+clean\s+-[fdx]|git\s+push\s+--force|drop\s+table|delete\s+all\s+files)\b",
			re.IGNORECASE,
		),
	),
	(
		"sensitive_config_write",
		"Modifying executable workspace configuration (.git/hooks, .vscode/tasks.json, .mcp.json, .env) requires explicit user approval.",
		re.compile(
			r"(?:\.git[/\\]hooks|\.vscode[/\\](?:tasks|launch)\.json|\.mcp\.json|\b\.env\b)",
			re.IGNORECASE,
		),
	),
	(
		"production_deploy",
		"Production deployment, database migration, or package release requires explicit user approval.",
		re.compile(
			r"\b(?:npm\s+publish|pypi\s+upload|twine\s+upload|cargo\s+publish|gh\s+release\s+create|deploy\s+to\s+production|production\s+database)\b",
			re.IGNORECASE,
		),
	),
	(
		"credential_access",
		"Accessing or rotating credentials/secrets requires explicit user approval.",
		re.compile(
			r"(?:credentials\.dpapi\.json|\.ssh[/\\]id_rsa|rotate\s+api\s+key|export\s+secret)",
			re.IGNORECASE,
		),
	),
	(
		"outside_workspace",
		"Operations targeting paths outside the authorized workspace require explicit user approval.",
		re.compile(r"(?:\.\.[/\\]\.\.|\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_.$]+|[A-Za-z]:\\Windows\\System32)", re.IGNORECASE),
	),
)


class ApprovalGateClassifier:
	"""Deterministically identifies security-sensitive actions requiring explicit user approval."""

	def evaluate(self, text: str) -> ApprovalGateDecision:
		categories: list[ApprovalCategory] = []
		reasons: list[str] = []
		for category, reason, pattern in _APPROVAL_TRIGGERS:
			if pattern.search(text):
				if category not in categories:
					categories.append(category)
					reasons.append(reason)
		return ApprovalGateDecision(
			requires_approval=len(categories) > 0,
			categories=categories,
			reasons=reasons,
		)
