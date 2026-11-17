"""Minimal, permission-aware project context retrieval without premature full-repo indexing."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..security.policy import PromptInjectionGuard, WorkspacePermissionGuard
from ..security.redactor import default_redactor

_IGNORED_DIRS: frozenset[str] = frozenset(
	{
		".git",
		"node_modules",
		"out",
		"out-build",
		"out-vscode",
		".build",
		".venv",
		"__pycache__",
		".pytest_cache",
		"dist",
	}
)

_TEXT_EXTENSIONS: frozenset[str] = frozenset(
	{
		".py",
		".ts",
		".tsx",
		".js",
		".mjs",
		".json",
		".md",
		".css",
		".html",
		".toml",
		".yaml",
		".yml",
	}
)

_PATH_TOKEN_RE = re.compile(r"[A-Za-z0-9_./\\-]+\.[A-Za-z0-9]{1,8}")


class WorkspaceContextBundle(BaseModel):
	"""Bounded project context summary passed to the Master Agent planner."""

	workspace_root: str | None = None
	top_level_entries: list[str] = Field(default_factory=list)
	inspected_files: list[str] = Field(default_factory=list)
	denied_paths: list[str] = Field(default_factory=list)
	prompt_injection_detected: bool = False
	prompt_injection_reasons: list[str] = Field(default_factory=list)
	formatted_context: str = ""
	total_chars: int = 0
	retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
	retrieved_memories: list[dict[str, Any]] = Field(default_factory=list)
	stale_memories: list[dict[str, Any]] = Field(default_factory=list)
	index_status: dict[str, Any] | None = None


class BoundedContextRetriever:
	"""Retrieves strictly bounded, permission-checked workspace metadata and file snippets."""

	def __init__(
		self,
		workspace_root: Path | None = None,
		*,
		max_top_entries: int = 30,
		max_snippets: int = 4,
		max_chars_per_file: int = 1_500,
		max_total_chars: int = 6_000,
	) -> None:
		self.workspace_root = workspace_root.resolve() if workspace_root is not None else None
		self.max_top_entries = max_top_entries
		self.max_snippets = max_snippets
		self.max_chars_per_file = max_chars_per_file
		self.max_total_chars = max_total_chars
		self.permission_guard = WorkspacePermissionGuard(self.workspace_root)
		self.injection_guard = PromptInjectionGuard()

	def retrieve(
		self,
		prompt: str,
		explicit_paths: list[str] | None = None,
	) -> WorkspaceContextBundle:
		if self.workspace_root is None or not self.workspace_root.exists():
			return WorkspaceContextBundle(workspace_root=None)

		top_entries: list[str] = []
		try:
			for child in sorted(self.workspace_root.iterdir(), key=lambda p: p.name.lower()):
				if child.name in _IGNORED_DIRS:
					continue
				allowed, _, _ = self.permission_guard.check_path(child.name, for_write=False)
				if not allowed:
					continue
				suffix = "/" if child.is_dir() else ""
				top_entries.append(f"{child.name}{suffix}")
				if len(top_entries) >= self.max_top_entries:
					break
		except OSError:
			pass

		candidate_rel_paths: list[str] = []
		for p in explicit_paths or []:
			if p not in candidate_rel_paths:
				candidate_rel_paths.append(p)
		for match in _PATH_TOKEN_RE.findall(prompt):
			cleaned = match.strip("./\\")
			if cleaned and cleaned not in candidate_rel_paths:
				candidate_rel_paths.append(cleaned)

		inspected_files: list[str] = []
		denied_paths: list[str] = []
		injection_detected = False
		injection_reasons: list[str] = []
		sections: list[str] = []

		if top_entries:
			sections.append("Top-level workspace entries: " + ", ".join(top_entries))

		total_chars = sum(len(s) for s in sections)

		for rel_path in candidate_rel_paths:
			if len(inspected_files) >= self.max_snippets or total_chars >= self.max_total_chars:
				break
			allowed, _reason, _ = self.permission_guard.check_path(rel_path, for_write=False)
			if not allowed:
				denied_paths.append(rel_path)
				continue

			full_path = (self.workspace_root / rel_path).resolve()
			if not full_path.is_file() or full_path.suffix.lower() not in _TEXT_EXTENSIONS:
				continue
			if any(part in _IGNORED_DIRS for part in full_path.parts):
				continue

			try:
				raw_excerpt = full_path.read_text(encoding="utf-8", errors="replace")[: self.max_chars_per_file]
			except OSError:
				continue

			rel_display = full_path.relative_to(self.workspace_root).as_posix()
			wrapped, scan_res = self.injection_guard.wrap_untrusted_context(rel_display, raw_excerpt)
			if scan_res.detected:
				injection_detected = True
				for r in scan_res.reasons:
					if r not in injection_reasons:
						injection_reasons.append(r)

			remaining = self.max_total_chars - total_chars
			if remaining <= 0:
				break
			clipped = wrapped[:remaining]
			sections.append(clipped)
			total_chars += len(clipped)
			inspected_files.append(rel_display)

		formatted = default_redactor.redact("\n\n".join(sections))
		return WorkspaceContextBundle(
			workspace_root=self.workspace_root.as_posix(),
			top_level_entries=top_entries,
			inspected_files=inspected_files,
			denied_paths=denied_paths,
			prompt_injection_detected=injection_detected,
			prompt_injection_reasons=injection_reasons,
			formatted_context=formatted,
			total_chars=len(formatted),
		)
