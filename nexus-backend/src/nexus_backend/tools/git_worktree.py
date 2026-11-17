"""Safe Git inspection, shadow-index checkpointing, and per-task Git worktree isolation."""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..security.policy import WorkspacePermissionGuard
from .schemas import PatchConflictError, ToolPermissionDeniedError

_IGNORED_DIRS = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "out", ".build"})


def _sha256_bytes(data: bytes) -> str:
	return hashlib.sha256(data).hexdigest()


@dataclass
class WorktreeLease:
	"""Represents an isolated temporary Git worktree allocated for a single specialist task."""

	lease_id: str
	run_id: str
	task_id: str
	repo_root: Path
	worktree_path: Path
	branch_name: str
	base_commit_oid: str
	baseline_repo_hashes: dict[str, str] = field(default_factory=dict)
	initial_worktree_hashes: dict[str, str] = field(default_factory=dict)


@dataclass
class ConflictReport:
	"""Conflict check result before integrating worktree changes into the main workspace."""

	has_conflicts: bool
	conflicting_files: list[str]
	modified_in_worktree: list[str]
	deleted_in_worktree: list[str]
	reason: str = ""


class GitWorktreeCoordinator:
	"""Coordinates Git status/diff, shadow checkpoints, and isolated specialist worktrees."""

	def __init__(self) -> None:
		self._repo_locks: dict[str, asyncio.Lock] = {}
		self._snapshots: dict[str, dict[str, bytes | None]] = {}
		self._active_leases: dict[str, WorktreeLease] = {}

	def _lock_for(self, repo_root: Path) -> asyncio.Lock:
		key = repo_root.resolve().as_posix().lower()
		if key not in self._repo_locks:
			self._repo_locks[key] = asyncio.Lock()
		return self._repo_locks[key]

	@staticmethod
	def _run_git(
		cwd: Path,
		args: list[str],
		*,
		extra_env: dict[str, str] | None = None,
		timeout_sec: float = 20.0,
	) -> subprocess.CompletedProcess[str]:
		env = dict(os.environ)
		env["GIT_TERMINAL_PROMPT"] = "0"
		if extra_env:
			env.update(extra_env)
		return subprocess.run(
			["git", *args],
			cwd=str(cwd),
			env=env,
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=timeout_sec,
			check=False,
		)

	def is_git_repo(self, workspace_root: Path) -> bool:
		res = self._run_git(workspace_root, ["rev-parse", "--is-inside-work-tree"])
		return res.returncode == 0 and res.stdout.strip() == "true"

	def snapshot_workspace_hashes(self, root: Path) -> dict[str, str]:
		"""Compute SHA-256 content hashes for all non-ignored files in root."""
		hashes: dict[str, str] = {}
		resolved_root = root.resolve()
		for dirpath, dirnames, filenames in os.walk(resolved_root):
			dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
			rel_dir = Path(dirpath).resolve().relative_to(resolved_root)
			for fname in filenames:
				fpath = Path(dirpath) / fname
				if fpath.is_symlink():
					continue
				rel_posix = (rel_dir / fname).as_posix() if rel_dir.as_posix() != "." else fname
				try:
					hashes[rel_posix] = _sha256_bytes(fpath.read_bytes())
				except OSError:
					continue
		return hashes

	async def git_status(self, workspace_root: Path) -> dict[str, Any]:
		if not self.is_git_repo(workspace_root):
			return {
				"is_git_repo": False,
				"branch": "none",
				"clean": True,
				"staged": [],
				"modified": [],
				"untracked": [],
			}

		branch_res = await asyncio.to_thread(
			self._run_git, workspace_root, ["rev-parse", "--abbrev-ref", "HEAD"]
		)
		branch = branch_res.stdout.strip() if branch_res.returncode == 0 else "HEAD"

		status_res = await asyncio.to_thread(
			self._run_git, workspace_root, ["status", "--porcelain=v1", "-unormal", "--", "."]
		)
		staged: list[str] = []
		modified: list[str] = []
		untracked: list[str] = []

		for line in status_res.stdout.splitlines():
			if len(line) < 4:
				continue
			xy = line[:2]
			path_str = line[3:].strip().strip('"')
			if xy == "??":
				untracked.append(path_str)
			else:
				if xy[0] not in (" ", "?"):
					staged.append(path_str)
				if xy[1] not in (" ", "?"):
					modified.append(path_str)

		return {
			"is_git_repo": True,
			"branch": branch,
			"clean": len(staged) == 0 and len(modified) == 0 and len(untracked) == 0,
			"staged": staged,
			"modified": modified,
			"untracked": untracked,
		}

	async def git_diff(
		self,
		workspace_root: Path,
		*,
		base_ref: str | None = None,
		paths: list[str] | None = None,
	) -> str:
		if not self.is_git_repo(workspace_root):
			return ""
		args = ["diff"]
		if base_ref:
			args.append(base_ref)
		if paths:
			args.append("--")
			args.extend(paths)
		res = await asyncio.to_thread(self._run_git, workspace_root, args)
		return res.stdout if res.returncode == 0 else ""

	async def capture_checkpoint(
		self,
		workspace_root: Path,
		*,
		run_id: str,
		label: str,
		target_paths: list[str] | None = None,
	) -> str:
		"""Capture a non-destructive shadow Git checkpoint (plus in-memory snapshot) without touching HEAD or user index."""
		resolved_root = workspace_root.resolve()
		safe_run = "".join(c if c.isalnum() or c in "-_" else "_" for c in run_id)
		cp_id = uuid.uuid4().hex[:10]
		ref_name = f"refs/nexus/checkpoints/{safe_run}/{cp_id}"

		# Always store an exact byte snapshot of target files (or workspace) so restoration is 100% lossless
		snapshot_map: dict[str, bytes | None] = {}
		if target_paths:
			for rel in target_paths:
				p = (resolved_root / rel).resolve()
				snapshot_map[rel] = p.read_bytes() if p.exists() and p.is_file() else None
		else:
			for dirpath, dirnames, filenames in os.walk(resolved_root):
				dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
				rel_dir = Path(dirpath).resolve().relative_to(resolved_root)
				for fname in filenames:
					fpath = Path(dirpath) / fname
					if fpath.is_symlink():
						continue
					rel_posix = (rel_dir / fname).as_posix() if rel_dir.as_posix() != "." else fname
					try:
						snapshot_map[rel_posix] = fpath.read_bytes()
					except OSError:
						continue
		self._snapshots[ref_name] = snapshot_map

		if not self.is_git_repo(resolved_root):
			return ref_name

		async with self._lock_for(resolved_root):
			def _capture_git_shadow() -> str:
				with tempfile.TemporaryDirectory(prefix="nexus_idx_") as tmp_dir:
					temp_index = Path(tmp_dir) / "shadow.index"
					real_index = resolved_root / ".git" / "index"
					if real_index.exists():
						shutil.copy2(real_index, temp_index)
					env = {"GIT_INDEX_FILE": str(temp_index)}
					self._run_git(resolved_root, ["add", "-A"], extra_env=env)
					tree_res = self._run_git(resolved_root, ["write-tree"], extra_env=env)
					if tree_res.returncode != 0:
						return ref_name
					tree_oid = tree_res.stdout.strip()
					head_res = self._run_git(resolved_root, ["rev-parse", "--verify", "HEAD"])
					commit_args = ["commit-tree", tree_oid, "-m", f"NEXUS checkpoint: {label}"]
					if head_res.returncode == 0 and head_res.stdout.strip():
						commit_args[2:2] = ["-p", head_res.stdout.strip()]
					commit_res = self._run_git(resolved_root, commit_args, extra_env=env)
					if commit_res.returncode == 0 and commit_res.stdout.strip():
						commit_oid = commit_res.stdout.strip()
						self._run_git(resolved_root, ["update-ref", ref_name, commit_oid])
				return ref_name

			return await asyncio.to_thread(_capture_git_shadow)

	async def restore_checkpoint(
		self,
		workspace_root: Path,
		checkpoint_ref: str,
		*,
		paths: list[str] | None = None,
	) -> list[str]:
		"""Restore files from a verified checkpoint ref without clobbering unrelated paths."""
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		restored: list[str] = []

		if checkpoint_ref in self._snapshots:
			snap = self._snapshots[checkpoint_ref]
			keys_to_restore = paths if paths else list(snap.keys())
			for rel in keys_to_restore:
				allowed, reason, _ = guard.check_path(rel, for_write=True)
				if not allowed:
					raise ToolPermissionDeniedError(reason or f"Denied restoring path '{rel}'.")
				target_file = (resolved_root / rel).resolve()
				if rel in snap:
					data = snap[rel]
					if data is None:
						if target_file.exists():
							target_file.unlink()
							restored.append(rel)
					else:
						target_file.parent.mkdir(parents=True, exist_ok=True)
						target_file.write_bytes(data)
						restored.append(rel)
			return restored

		if not self.is_git_repo(resolved_root):
			raise ValueError(f"Unknown checkpoint reference '{checkpoint_ref}'.")

		async with self._lock_for(resolved_root):
			verify = await asyncio.to_thread(
				self._run_git, resolved_root, ["rev-parse", "--verify", checkpoint_ref]
			)
			if verify.returncode != 0:
				raise ValueError(f"Checkpoint ref '{checkpoint_ref}' does not exist in Git repository.")
			checkout_args = ["checkout", checkpoint_ref, "--"]
			if paths:
				for p in paths:
					allowed, reason, _ = guard.check_path(p, for_write=True)
					if not allowed:
						raise ToolPermissionDeniedError(reason or f"Denied restoring path '{p}'.")
				checkout_args.extend(paths)
			else:
				checkout_args.append(".")
			res = await asyncio.to_thread(self._run_git, resolved_root, checkout_args)
			if res.returncode != 0:
				raise RuntimeError(f"Failed to restore Git checkpoint '{checkpoint_ref}': {res.stderr.strip()}")
			return paths or ["."]

	async def create_isolated_worktree(
		self,
		workspace_root: Path,
		*,
		run_id: str,
		task_id: str,
	) -> WorktreeLease:
		"""Create an isolated Git worktree for a specialist task, preserving all main-repo files and branches."""
		resolved_root = workspace_root.resolve()
		if not self.is_git_repo(resolved_root):
			raise ValueError(f"Workspace '{resolved_root.as_posix()}' is not a Git repository.")

		safe_run = "".join(c if c.isalnum() or c in "-_" else "_" for c in run_id)
		safe_task = "".join(c if c.isalnum() or c in "-_" else "_" for c in task_id)
		lease_id = f"{safe_run}_{safe_task}_{uuid.uuid4().hex[:6]}"
		branch_name = f"nexus/task/{safe_run}/{safe_task}-{uuid.uuid4().hex[:4]}"
		worktrees_dir = resolved_root.parent / f"{resolved_root.name}.nexus-worktrees"
		worktree_path = (worktrees_dir / lease_id).resolve()

		async with self._lock_for(resolved_root):
			def _create() -> WorktreeLease:
				worktrees_dir.mkdir(parents=True, exist_ok=True)
				head_res = self._run_git(resolved_root, ["rev-parse", "HEAD"])
				if head_res.returncode != 0:
					raise RuntimeError(f"Cannot create worktree on repository without HEAD commit: {head_res.stderr}")
				base_oid = head_res.stdout.strip()
				baseline_hashes = self.snapshot_workspace_hashes(resolved_root)

				add_res = self._run_git(
					resolved_root,
					["worktree", "add", "-b", branch_name, str(worktree_path), "HEAD"],
				)
				if add_res.returncode != 0:
					raise RuntimeError(f"git worktree add failed: {add_res.stderr.strip()}")

				wt_hashes = self.snapshot_workspace_hashes(worktree_path)
				return WorktreeLease(
					lease_id=lease_id,
					run_id=run_id,
					task_id=task_id,
					repo_root=resolved_root,
					worktree_path=worktree_path,
					branch_name=branch_name,
					base_commit_oid=base_oid,
					baseline_repo_hashes=baseline_hashes,
					initial_worktree_hashes=wt_hashes,
				)

			lease = await asyncio.to_thread(_create)
			self._active_leases[worktree_path.as_posix()] = lease
			return lease

	def get_lease(self, worktree_path: Path | str) -> WorktreeLease | None:
		key = Path(worktree_path).resolve().as_posix()
		return self._active_leases.get(key)

	def detect_conflicts(self, lease: WorktreeLease) -> ConflictReport:
		"""Detect whether files modified in the isolated worktree conflict with concurrent main-workspace changes or dirty user edits."""
		current_wt_hashes = self.snapshot_workspace_hashes(lease.worktree_path)
		current_main_hashes = self.snapshot_workspace_hashes(lease.repo_root)

		modified_in_wt: list[str] = []
		deleted_in_wt: list[str] = []

		for path_rel, wt_hash in current_wt_hashes.items():
			init_hash = lease.initial_worktree_hashes.get(path_rel)
			if init_hash != wt_hash:
				modified_in_wt.append(path_rel)

		for path_rel in lease.initial_worktree_hashes:
			if path_rel not in current_wt_hashes:
				deleted_in_wt.append(path_rel)

		conflicting: list[str] = []
		for path_rel in modified_in_wt + deleted_in_wt:
			init_wt_hash = lease.initial_worktree_hashes.get(path_rel)
			base_main_hash = lease.baseline_repo_hashes.get(path_rel)
			curr_main_hash = current_main_hashes.get(path_rel)

			# Conflict Case 1: Main workspace had uncommitted dirty user modifications in this file before the worktree was even created
			if base_main_hash != init_wt_hash:
				conflicting.append(path_rel)
				continue

			# Conflict Case 2: Main workspace was modified concurrently (by the user or another parallel worktree) since baseline
			if curr_main_hash != base_main_hash:
				conflicting.append(path_rel)

		reason = (
			f"Conflicting modifications detected on file(s): {', '.join(conflicting)}."
			if conflicting
			else ""
		)
		return ConflictReport(
			has_conflicts=len(conflicting) > 0,
			conflicting_files=conflicting,
			modified_in_worktree=modified_in_wt,
			deleted_in_worktree=deleted_in_wt,
			reason=reason,
		)

	async def integrate_worktree_changes(
		self,
		lease: WorktreeLease,
		*,
		cleanup_after: bool = True,
	) -> dict[str, Any]:
		"""Verify zero conflicts, capture a pre-integration checkpoint, and apply worktree changes into repo_root."""
		report = self.detect_conflicts(lease)
		if report.has_conflicts:
			raise PatchConflictError(report.reason)

		changed_targets = report.modified_in_worktree + report.deleted_in_worktree
		checkpoint_ref = await self.capture_checkpoint(
			lease.repo_root,
			run_id=lease.run_id,
			label=f"pre-worktree-merge-{lease.task_id}",
			target_paths=changed_targets if changed_targets else None,
		)

		diffs: list[str] = []
		integrated_files: list[str] = []

		for rel in report.modified_in_worktree:
			wt_file = lease.worktree_path / rel
			main_file = lease.repo_root / rel
			old_lines = (
				main_file.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
				if main_file.exists()
				else []
			)
			new_text = wt_file.read_text(encoding="utf-8", errors="replace")
			new_lines = new_text.splitlines(keepends=True)
			diff_str = "".join(
				difflib.unified_diff(
					old_lines,
					new_lines,
					fromfile=f"a/{rel}",
					tofile=f"b/{rel}",
				)
			)
			if diff_str:
				diffs.append(diff_str)
			main_file.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(wt_file, main_file)
			integrated_files.append(rel)

		for rel in report.deleted_in_worktree:
			main_file = lease.repo_root / rel
			if main_file.exists():
				main_file.unlink()
				integrated_files.append(rel)

		if cleanup_after:
			await self.cleanup_worktree(lease)

		return {
			"integrated_files": integrated_files,
			"diff": "\n".join(diffs),
			"checkpoint_ref": checkpoint_ref,
		}

	async def cleanup_worktree(self, lease_or_path: WorktreeLease | Path | str) -> bool:
		if isinstance(lease_or_path, WorktreeLease):
			lease = lease_or_path
		else:
			found = self.get_lease(lease_or_path)
			if found is None:
				wt_p = Path(lease_or_path).resolve()
				if wt_p.exists():
					shutil.rmtree(wt_p, ignore_errors=True)
				return True
			lease = found

		async with self._lock_for(lease.repo_root):
			def _remove() -> bool:
				self._run_git(
					lease.repo_root,
					["worktree", "remove", "--force", str(lease.worktree_path)],
				)
				if lease.worktree_path.exists():
					shutil.rmtree(lease.worktree_path, ignore_errors=True)
				self._run_git(lease.repo_root, ["worktree", "prune"])
				if lease.branch_name.startswith("nexus/task/"):
					self._run_git(lease.repo_root, ["branch", "-D", lease.branch_name])
				parent_dir = lease.worktree_path.parent
				if parent_dir.exists() and parent_dir.name.endswith(".nexus-worktrees"):
					try:
						if not any(parent_dir.iterdir()):
							parent_dir.rmdir()
					except OSError:
						pass
				return True

			removed = await asyncio.to_thread(_remove)
			self._active_leases.pop(lease.worktree_path.as_posix(), None)
			return removed
