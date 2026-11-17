"""Scoped, permission-checked Filesystem Tools with diff preview, surgical patching, and checkpointing."""

from __future__ import annotations

import difflib
import fnmatch
import os
import re
from pathlib import Path
from typing import Any

from ..security.policy import WorkspacePermissionGuard
from ..security.redactor import default_redactor
from .git_worktree import GitWorktreeCoordinator, _IGNORED_DIRS
from .schemas import PatchConflictError, ToolPermissionDeniedError


class ScopedFilesystemTools:
	"""Executes filesystem operations strictly within an authorized workspace root and specialist globs."""

	def __init__(self, git_coordinator: GitWorktreeCoordinator | None = None) -> None:
		self.git_coordinator = git_coordinator or GitWorktreeCoordinator()

	def _resolve_and_authorize(
		self,
		workspace_root: Path,
		rel_or_abs_path: str,
		*,
		for_write: bool,
		allowed_globs: list[str],
	) -> tuple[Path, str]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		allowed, reason, _ = guard.check_path(rel_or_abs_path, for_write=for_write)
		if not allowed:
			raise ToolPermissionDeniedError(
				reason or f"Access denied for path '{rel_or_abs_path}'."
			)

		glob_ok, glob_reason = guard.check_glob_scope(rel_or_abs_path, allowed_globs)
		if not glob_ok:
			raise ToolPermissionDeniedError(
				glob_reason or f"Path '{rel_or_abs_path}' is outside specialist allowed globs."
			)

		candidate = Path(rel_or_abs_path.strip())
		full_path = (resolved_root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
		rel_posix = full_path.relative_to(resolved_root).as_posix()
		return full_path, rel_posix

	def read_file(
		self,
		workspace_root: Path,
		path: str,
		*,
		allowed_read_globs: list[str] | None = None,
		start_line: int | None = None,
		end_line: int | None = None,
	) -> dict[str, Any]:
		full_path, rel_posix = self._resolve_and_authorize(
			workspace_root,
			path,
			for_write=False,
			allowed_globs=allowed_read_globs if allowed_read_globs is not None else ["**/*"],
		)
		if not full_path.exists() or not full_path.is_file():
			raise FileNotFoundError(f"File '{rel_posix}' does not exist in workspace.")

		text = full_path.read_text(encoding="utf-8", errors="replace")
		lines = text.splitlines()
		total_lines = len(lines)

		s_idx = max(0, (start_line - 1)) if start_line and start_line >= 1 else 0
		e_idx = min(total_lines, end_line) if end_line and end_line >= 1 else total_lines
		selected = "\n".join(lines[s_idx:e_idx])
		safe_content = default_redactor.redact(selected)

		return {
			"path": rel_posix,
			"content": safe_content,
			"line_count": total_lines,
			"start_line": s_idx + 1 if total_lines > 0 else 0,
			"end_line": e_idx,
		}

	def list_directory(
		self,
		workspace_root: Path,
		path: str = ".",
		*,
		allowed_read_globs: list[str] | None = None,
		recursive: bool = False,
		max_entries: int = 200,
	) -> dict[str, Any]:
		resolved_root = workspace_root.resolve()
		if path in ("", "."):
			target_dir = resolved_root
			rel_dir_str = "."
		else:
			target_dir, rel_dir_str = self._resolve_and_authorize(
				resolved_root,
				path,
				for_write=False,
				allowed_globs=allowed_read_globs if allowed_read_globs is not None else ["**/*"],
			)

		if not target_dir.exists() or not target_dir.is_dir():
			raise FileNotFoundError(f"Directory '{rel_dir_str}' does not exist in workspace.")

		entries: list[dict[str, Any]] = []
		guard = WorkspacePermissionGuard(resolved_root)

		if not recursive:
			for child in sorted(target_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
				if child.name in _IGNORED_DIRS or child.is_symlink():
					continue
				rel_child = child.resolve().relative_to(resolved_root).as_posix()
				ok, _, _ = guard.check_path(rel_child, for_write=False)
				if not ok:
					continue
				entries.append(
					{
						"path": rel_child,
						"type": "directory" if child.is_dir() else "file",
						"size": child.stat().st_size if child.is_file() else 0,
					}
				)
				if len(entries) >= max_entries:
					break
		else:
			for dirpath, dirnames, filenames in os.walk(target_dir):
				dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS)
				for fname in sorted(filenames):
					fpath = Path(dirpath) / fname
					if fpath.is_symlink():
						continue
					rel_child = fpath.resolve().relative_to(resolved_root).as_posix()
					ok, _, _ = guard.check_path(rel_child, for_write=False)
					if not ok:
						continue
					entries.append(
						{
							"path": rel_child,
							"type": "file",
							"size": fpath.stat().st_size,
						}
					)
					if len(entries) >= max_entries:
						break
				if len(entries) >= max_entries:
					break

		return {
			"directory": rel_dir_str,
			"entries": entries,
		}

	def search_workspace(
		self,
		workspace_root: Path,
		query: str,
		*,
		file_glob: str = "**/*",
		is_regex: bool = False,
		max_results: int = 50,
	) -> dict[str, Any]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		pattern = re.compile(query, re.IGNORECASE) if is_regex else re.compile(re.escape(query), re.IGNORECASE)
		matches: list[dict[str, Any]] = []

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
				if file_glob not in ("**/*", "*"):
					norm_glob = file_glob.replace("\\", "/")
					if not (
						fnmatch.fnmatch(rel_posix, norm_glob)
						or (norm_glob.startswith("**/") and fnmatch.fnmatch(rel_posix, norm_glob[3:]))
					):
						continue
				try:
					text = fpath.read_text(encoding="utf-8", errors="ignore")
				except OSError:
					continue
				for line_no, line in enumerate(text.splitlines(), start=1):
					if pattern.search(line):
						matches.append(
							{
								"path": rel_posix,
								"line": line_no,
								"snippet": default_redactor.redact(line.strip()[:240]),
							}
						)
						if len(matches) >= max_results:
							return {"query": query, "matches": matches}
		return {"query": query, "matches": matches}

	def preview_diff(
		self,
		workspace_root: Path,
		path: str,
		*,
		proposed_content: str | None = None,
		target: str | None = None,
		replacement: str | None = None,
		allowed_read_globs: list[str] | None = None,
	) -> dict[str, Any]:
		full_path, rel_posix = self._resolve_and_authorize(
			workspace_root,
			path,
			for_write=False,
			allowed_globs=allowed_read_globs if allowed_read_globs is not None else ["**/*"],
		)
		old_content = (
			full_path.read_text(encoding="utf-8", errors="replace")
			if full_path.exists() and full_path.is_file()
			else ""
		)
		if proposed_content is not None:
			new_content = proposed_content
		elif target is not None and replacement is not None:
			if target not in old_content:
				raise PatchConflictError(
					f"Target block not found in '{rel_posix}'; cannot preview patch."
				)
			new_content = old_content.replace(target, replacement, 1)
		else:
			new_content = old_content

		diff_text = "".join(
			difflib.unified_diff(
				old_content.splitlines(keepends=True),
				new_content.splitlines(keepends=True),
				fromfile=f"a/{rel_posix}",
				tofile=f"b/{rel_posix}",
			)
		)
		return {
			"path": rel_posix,
			"diff": default_redactor.redact(diff_text),
		}

	async def create_file(
		self,
		workspace_root: Path,
		path: str,
		content: str,
		*,
		allowed_write_globs: list[str],
		overwrite: bool = False,
		run_id: str = "manual",
	) -> dict[str, Any]:
		full_path, rel_posix = self._resolve_and_authorize(
			workspace_root,
			path,
			for_write=True,
			allowed_globs=allowed_write_globs,
		)
		if full_path.exists() and not overwrite:
			raise PatchConflictError(
				f"File '{rel_posix}' already exists and overwrite=False; refusing to overwrite existing file."
			)

		checkpoint_ref = await self.git_coordinator.capture_checkpoint(
			workspace_root,
			run_id=run_id,
			label=f"pre-create-{rel_posix}",
			target_paths=[rel_posix],
		)
		old_lines = (
			full_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
			if full_path.exists()
			else []
		)
		full_path.parent.mkdir(parents=True, exist_ok=True)
		full_path.write_text(content, encoding="utf-8")

		diff_text = "".join(
			difflib.unified_diff(
				old_lines,
				content.splitlines(keepends=True),
				fromfile=f"a/{rel_posix}",
				tofile=f"b/{rel_posix}",
			)
		)
		return {
			"path": rel_posix,
			"diff": default_redactor.redact(diff_text),
			"checkpoint_ref": checkpoint_ref,
			"modified_files": [rel_posix],
		}

	async def apply_patch(
		self,
		workspace_root: Path,
		path: str,
		target: str,
		replacement: str,
		*,
		allowed_write_globs: list[str],
		run_id: str = "manual",
	) -> dict[str, Any]:
		"""Apply a validated target->replacement patch, preserving all unrelated lines in the file."""
		full_path, rel_posix = self._resolve_and_authorize(
			workspace_root,
			path,
			for_write=True,
			allowed_globs=allowed_write_globs,
		)
		if not full_path.exists() or not full_path.is_file():
			raise FileNotFoundError(f"Target file '{rel_posix}' does not exist for apply_patch.")

		original = full_path.read_text(encoding="utf-8", errors="replace")
		if not target:
			raise PatchConflictError(f"Empty patch target for '{rel_posix}' is invalid.")
		occurrences = original.count(target)
		if occurrences == 0:
			raise PatchConflictError(
				f"Patch target block not found in '{rel_posix}'. Refusing to apply invalid patch."
			)
		if occurrences > 1:
			raise PatchConflictError(
				f"Patch target block is ambiguous ({occurrences} matches) in '{rel_posix}'."
			)

		checkpoint_ref = await self.git_coordinator.capture_checkpoint(
			workspace_root,
			run_id=run_id,
			label=f"pre-patch-{rel_posix}",
			target_paths=[rel_posix],
		)

		updated = original.replace(target, replacement, 1)
		full_path.write_text(updated, encoding="utf-8")

		diff_text = "".join(
			difflib.unified_diff(
				original.splitlines(keepends=True),
				updated.splitlines(keepends=True),
				fromfile=f"a/{rel_posix}",
				tofile=f"b/{rel_posix}",
			)
		)
		return {
			"path": rel_posix,
			"diff": default_redactor.redact(diff_text),
			"checkpoint_ref": checkpoint_ref,
			"modified_files": [rel_posix],
		}
