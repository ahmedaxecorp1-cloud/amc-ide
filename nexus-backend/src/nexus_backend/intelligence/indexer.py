"""Incremental Project Indexing Engine with .gitignore parsing, SHA-256 hashes, FTS5 sync, and cancellation."""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import os
import subprocess
import time
from pathlib import Path

from sqlalchemy import delete, func, select, text

from ..security.policy import WorkspacePermissionGuard
from ..storage.database import DatabaseManager
from ..storage.models import (
	IndexedChunkRow,
	IndexedDependencyRow,
	IndexedFileRow,
	IndexedSymbolRow,
	IndexedWorkspaceRow,
)
from .code_intel import WorkspaceCodeIntelligence, classify_language
from .memory import PersistentMemoryManager
from .schemas import FileChangeEvent, WorkspaceIndexStatus, compute_workspace_id

CURRENT_INDEX_VERSION = 1

_DEFAULT_EXCLUDED_DIRS: frozenset[str] = frozenset(
	{
		".git",
		"node_modules",
		"out",
		"out-build",
		"out-vscode",
		".build",
		".venv",
		"venv",
		"__pycache__",
		".pytest_cache",
		".mypy_cache",
		".ruff_cache",
		"dist",
		"build",
		"coverage",
		".next",
	}
)

_BINARY_OR_GENERATED_EXTENSIONS: frozenset[str] = frozenset(
	{
		".png",
		".jpg",
		".jpeg",
		".gif",
		".ico",
		".webp",
		".pdf",
		".zip",
		".tar",
		".gz",
		".7z",
		".exe",
		".dll",
		".so",
		".dylib",
		".pyd",
		".pyc",
		".pyo",
		".wasm",
		".woff",
		".woff2",
		".ttf",
		".eot",
		".mp3",
		".mp4",
		".sqlite",
		".sqlite3",
		".db",
		".lock",
		".map",
	}
)

_GENERATED_FILENAME_SUFFIXES: tuple[str, ...] = (
	".min.js",
	".min.css",
	".bundle.js",
	".generated.ts",
	".pb.py",
	"package-lock.json",
	"pnpm-lock.yaml",
	"yarn.lock",
)


def _now_ms() -> int:
	return int(time.time() * 1000)


class ProjectIndexingEngine:
	"""Incremental workspace indexer maintaining files, symbols, dependencies, and SQLite FTS5 chunks."""

	def __init__(
		self,
		db: DatabaseManager,
		memory_manager: PersistentMemoryManager | None = None,
		*,
		max_file_size_bytes: int = 512 * 1024,
		max_files_per_workspace: int = 5_000,
	) -> None:
		self.db = db
		self.memory_manager = memory_manager or PersistentMemoryManager(db)
		self.code_intel = WorkspaceCodeIntelligence()
		self.max_file_size_bytes = max_file_size_bytes
		self.max_files_per_workspace = max_files_per_workspace
		self._cancel_Flags: dict[str, asyncio.Event] = {}
		self._bg_tasks: dict[str, asyncio.Task[WorkspaceIndexStatus]] = {}
		self._workspace_locks: dict[str, asyncio.Lock] = {}

	def _lock_for(self, workspace_id: str) -> asyncio.Lock:
		if workspace_id not in self._workspace_locks:
			self._workspace_locks[workspace_id] = asyncio.Lock()
		return self._workspace_locks[workspace_id]

	def cancel_indexing(self, workspace_root: Path | str) -> bool:
		workspace_id = compute_workspace_id(workspace_root)
		ev = self._cancel_Flags.get(workspace_id)
		if ev is not None:
			ev.set()
			return True
		return False

	def start_background_index(
		self,
		workspace_root: Path | str,
		*,
		incremental: bool = True,
		extra_exclusions: list[str] | None = None,
	) -> asyncio.Task[WorkspaceIndexStatus]:
		workspace_id = compute_workspace_id(workspace_root)
		existing = self._bg_tasks.get(workspace_id)
		if existing is not None and not existing.done():
			return existing
		task = asyncio.create_task(
			self.index_workspace(
				workspace_root,
				incremental=incremental,
				extra_exclusions=extra_exclusions,
			)
		)
		self._bg_tasks[workspace_id] = task
		return task

	async def get_status(self, workspace_root: Path | str) -> WorkspaceIndexStatus:
		root_path = Path(workspace_root).resolve()
		workspace_id = compute_workspace_id(root_path)
		async with self.db.session_factory() as session:
			row = (
				await session.execute(
					select(IndexedWorkspaceRow).where(IndexedWorkspaceRow.workspace_id == workspace_id)
				)
			).scalar_one_or_none()
			if row is None:
				return WorkspaceIndexStatus(
					workspace_id=workspace_id,
					workspace_root=root_path.as_posix(),
					index_version=CURRENT_INDEX_VERSION,
					status="idle",
				)
			return WorkspaceIndexStatus(
				workspace_id=row.workspace_id,
				workspace_root=row.workspace_root,
				index_version=row.index_version,
				status=row.status,  # type: ignore[arg-type]
				total_files=row.total_files,
				total_chunks=row.total_chunks,
				total_symbols=row.total_symbols,
				git_head_sha=row.git_head_sha,
				last_indexed_at=row.last_indexed_at,
				last_duration_ms=row.last_duration_ms,
			)

	async def index_workspace(
		self,
		workspace_root: Path | str,
		*,
		incremental: bool = True,
		extra_exclusions: list[str] | None = None,
	) -> WorkspaceIndexStatus:
		root_path = Path(workspace_root).resolve()
		if not root_path.exists() or not root_path.is_dir():
			raise ValueError(f"Workspace directory does not exist: {root_path}")

		workspace_id = compute_workspace_id(root_path)
		norm_root = root_path.as_posix()
		cancel_event = asyncio.Event()
		self._cancel_Flags[workspace_id] = cancel_event

		async with self._lock_for(workspace_id):
			t0 = time.perf_counter()
			git_head = self._get_git_head_sha(root_path)

			async with self.db.session_factory() as session:
				ws_row = (
					await session.execute(
						select(IndexedWorkspaceRow).where(IndexedWorkspaceRow.workspace_id == workspace_id)
					)
				).scalar_one_or_none()
				if ws_row is None:
					ws_row = IndexedWorkspaceRow(
						workspace_id=workspace_id,
						workspace_root=norm_root,
						index_version=CURRENT_INDEX_VERSION,
						status="indexing",
						git_head_sha=git_head,
					)
					session.add(ws_row)
				else:
					if ws_row.index_version != CURRENT_INDEX_VERSION:
						incremental = False
						ws_row.index_version = CURRENT_INDEX_VERSION
					ws_row.status = "indexing"
					ws_row.git_head_sha = git_head
				await session.commit()

			try:
				discovered = self._discover_eligible_files(
					root_path,
					extra_exclusions=extra_exclusions,
					cancel_event=cancel_event,
				)
				known_rel_paths = set(discovered.keys())

				files_added = 0
				files_updated = 0
				files_removed = 0
				files_unchanged = 0
				changed_rel_paths: set[str] = set()

				async with self.db.session_factory() as session:
					if not incremental:
						await self._clear_workspace_index_rows(session, workspace_id)
						existing_map: dict[str, IndexedFileRow] = {}
					else:
						existing_rows = (
							await session.execute(
								select(IndexedFileRow).where(IndexedFileRow.workspace_id == workspace_id)
							)
						).scalars().all()
						existing_map = {r.rel_path: r for r in existing_rows}

					# 1. Remove deleted files
					for old_rel in list(existing_map.keys()):
						if old_rel not in discovered:
							await self._delete_file_artifacts(session, workspace_id, old_rel)
							files_removed += 1
							changed_rel_paths.add(old_rel)

					# 2. Process added / modified / unchanged files
					for rel_path, fpath in discovered.items():
						if cancel_event.is_set():
							ws_row_cancel = (
								await session.execute(
									select(IndexedWorkspaceRow).where(
										IndexedWorkspaceRow.workspace_id == workspace_id
									)
								)
							).scalar_one()
							ws_row_cancel.status = "canceled"
							await session.commit()
							return await self.get_status(root_path)

						try:
							stat = fpath.stat()
							raw_bytes = fpath.read_bytes()
						except OSError:
							continue

						if self._is_binary_bytes(raw_bytes):
							continue

						content_hash = hashlib.sha256(raw_bytes).hexdigest()
						prev_row = existing_map.get(rel_path)
						if incremental and prev_row is not None and prev_row.content_hash == content_hash:
							files_unchanged += 1
							continue

						source_text = raw_bytes.decode("utf-8", errors="replace")
						if self._is_minified_text(source_text):
							continue

						if prev_row is not None:
							await self._delete_file_artifacts(session, workspace_id, rel_path)
							files_updated += 1
						else:
							files_added += 1
						changed_rel_paths.add(rel_path)

						await self._insert_file_artifacts(
							session=session,
							workspace_id=workspace_id,
							workspace_root=root_path,
							rel_path=rel_path,
							source_text=source_text,
							content_hash=content_hash,
							size_bytes=stat.st_size,
							mtime_ns=stat.st_mtime_ns,
							known_rel_paths=known_rel_paths,
						)

					total_files = int(
						(
							await session.execute(
								select(func.count()).select_from(IndexedFileRow).where(
									IndexedFileRow.workspace_id == workspace_id
								)
							)
						).scalar_one()
					)
					total_chunks = int(
						(
							await session.execute(
								select(func.count()).select_from(IndexedChunkRow).where(
									IndexedChunkRow.workspace_id == workspace_id
								)
							)
						).scalar_one()
					)
					total_symbols = int(
						(
							await session.execute(
								select(func.count()).select_from(IndexedSymbolRow).where(
									IndexedSymbolRow.workspace_id == workspace_id
								)
							)
						).scalar_one()
					)

					duration_ms = int((time.perf_counter() - t0) * 1000)
					now_ms = _now_ms()
					ws_row_done = (
						await session.execute(
							select(IndexedWorkspaceRow).where(
								IndexedWorkspaceRow.workspace_id == workspace_id
							)
						)
					).scalar_one()
					ws_row_done.status = "completed"
					ws_row_done.total_files = total_files
					ws_row_done.total_chunks = total_chunks
					ws_row_done.total_symbols = total_symbols
					ws_row_done.git_head_sha = git_head
					ws_row_done.last_indexed_at = now_ms
					ws_row_done.last_duration_ms = duration_ms
					await session.commit()

				stale_invalidated = await self.memory_manager.validate_workspace_memories(root_path)
				if changed_rel_paths:
					stale_invalidated += await self.memory_manager.invalidate_memories_for_paths(
						root_path, changed_rel_paths
					)

				return WorkspaceIndexStatus(
					workspace_id=workspace_id,
					workspace_root=norm_root,
					index_version=CURRENT_INDEX_VERSION,
					status="completed",
					total_files=total_files,
					total_chunks=total_chunks,
					total_symbols=total_symbols,
					git_head_sha=git_head,
					last_indexed_at=now_ms,
					last_duration_ms=duration_ms,
					files_added=files_added,
					files_updated=files_updated,
					files_removed=files_removed,
					files_unchanged=files_unchanged,
					stale_memories_invalidated=stale_invalidated,
				)
			finally:
				self._cancel_Flags.pop(workspace_id, None)

	async def apply_file_events(
		self,
		workspace_root: Path | str,
		events: list[FileChangeEvent],
	) -> WorkspaceIndexStatus:
		"""Incrementally apply file create, modify, rename, and delete events without rescanning unchanged files."""
		root_path = Path(workspace_root).resolve()
		workspace_id = compute_workspace_id(root_path)
		guard = WorkspacePermissionGuard(root_path)
		gitignore_patterns = self._load_gitignore_patterns(root_path)

		files_added = 0
		files_updated = 0
		files_removed = 0
		changed_paths: set[str] = set()
		t0 = time.perf_counter()

		async with self._lock_for(workspace_id):
			async with self.db.session_factory() as session:
				ws_row = (
					await session.execute(
						select(IndexedWorkspaceRow).where(IndexedWorkspaceRow.workspace_id == workspace_id)
					)
				).scalar_one_or_none()
				if ws_row is None:
					ws_row = IndexedWorkspaceRow(
						workspace_id=workspace_id,
						workspace_root=root_path.as_posix(),
						index_version=CURRENT_INDEX_VERSION,
						status="indexing",
					)
					session.add(ws_row)
					await session.flush()

				for ev in events:
					rel = ev.rel_path.strip().replace("\\", "/").lstrip("./")
					if ev.event_type == "rename" and ev.previous_rel_path:
						prev_rel = ev.previous_rel_path.strip().replace("\\", "/").lstrip("./")
						await self._delete_file_artifacts(session, workspace_id, prev_rel)
						files_removed += 1
						changed_paths.add(prev_rel)

					if ev.event_type == "delete":
						await self._delete_file_artifacts(session, workspace_id, rel)
						files_removed += 1
						changed_paths.add(rel)
						continue

					# Create, modify, or new target of rename
					ok, _, _ = guard.check_path(rel, for_write=False)
					if not ok or self._is_ignored_path(rel, gitignore_patterns):
						continue
					fpath = (root_path / rel).resolve()
					if not fpath.is_file() or fpath.is_symlink():
						continue
					try:
						stat = fpath.stat()
						if stat.st_size > self.max_file_size_bytes:
							continue
						raw_bytes = fpath.read_bytes()
					except OSError:
						continue
					if self._is_binary_bytes(raw_bytes):
						continue

					source_text = raw_bytes.decode("utf-8", errors="replace")
					if self._is_minified_text(source_text):
						continue

					content_hash = hashlib.sha256(raw_bytes).hexdigest()
					existing = (
						await session.execute(
							select(IndexedFileRow).where(
								IndexedFileRow.workspace_id == workspace_id,
								IndexedFileRow.rel_path == rel,
							)
						)
					).scalar_one_or_none()

					if existing is not None:
						if existing.content_hash == content_hash:
							continue
						await self._delete_file_artifacts(session, workspace_id, rel)
						files_updated += 1
					else:
						files_added += 1

					changed_paths.add(rel)
					await self._insert_file_artifacts(
						session=session,
						workspace_id=workspace_id,
						workspace_root=root_path,
						rel_path=rel,
						source_text=source_text,
						content_hash=content_hash,
						size_bytes=stat.st_size,
						mtime_ns=stat.st_mtime_ns,
						known_rel_paths=None,
					)

				total_files = int(
					(
						await session.execute(
							select(func.count()).select_from(IndexedFileRow).where(
								IndexedFileRow.workspace_id == workspace_id
							)
						)
					).scalar_one()
				)
				total_chunks = int(
					(
						await session.execute(
							select(func.count()).select_from(IndexedChunkRow).where(
								IndexedChunkRow.workspace_id == workspace_id
							)
						)
					).scalar_one()
				)
				total_symbols = int(
					(
						await session.execute(
							select(func.count()).select_from(IndexedSymbolRow).where(
								IndexedSymbolRow.workspace_id == workspace_id
							)
						)
					).scalar_one()
				)

				duration_ms = int((time.perf_counter() - t0) * 1000)
				now_ms = _now_ms()
				ws_row.status = "completed"
				ws_row.total_files = total_files
				ws_row.total_chunks = total_chunks
				ws_row.total_symbols = total_symbols
				ws_row.last_indexed_at = now_ms
				ws_row.last_duration_ms = duration_ms
				await session.commit()

			stale_invalidated = await self.memory_manager.invalidate_memories_for_paths(
				root_path, changed_paths
			)
			stale_invalidated += await self.memory_manager.validate_workspace_memories(root_path)

			return WorkspaceIndexStatus(
				workspace_id=workspace_id,
				workspace_root=root_path.as_posix(),
				index_version=CURRENT_INDEX_VERSION,
				status="completed",
				total_files=total_files,
				total_chunks=total_chunks,
				total_symbols=total_symbols,
				git_head_sha=ws_row.git_head_sha,
				last_indexed_at=now_ms,
				last_duration_ms=duration_ms,
				files_added=files_added,
				files_updated=files_updated,
				files_removed=files_removed,
				files_unchanged=max(0, total_files - files_added - files_updated),
				stale_memories_invalidated=stale_invalidated,
			)

	async def _clear_workspace_index_rows(self, session: object, workspace_id: str) -> None:
		s = session  # type: ignore[assignment]
		await s.execute(delete(IndexedFileRow).where(IndexedFileRow.workspace_id == workspace_id))
		await s.execute(delete(IndexedChunkRow).where(IndexedChunkRow.workspace_id == workspace_id))
		await s.execute(delete(IndexedSymbolRow).where(IndexedSymbolRow.workspace_id == workspace_id))
		await s.execute(
			delete(IndexedDependencyRow).where(IndexedDependencyRow.workspace_id == workspace_id)
		)
		await s.execute(
			text("DELETE FROM indexed_chunks_fts WHERE workspace_id = :wid"),
			{"wid": workspace_id},
		)

	async def _delete_file_artifacts(
		self,
		session: object,
		workspace_id: str,
		rel_path: str,
	) -> None:
		s = session  # type: ignore[assignment]
		await s.execute(
			delete(IndexedFileRow).where(
				IndexedFileRow.workspace_id == workspace_id,
				IndexedFileRow.rel_path == rel_path,
			)
		)
		await s.execute(
			delete(IndexedChunkRow).where(
				IndexedChunkRow.workspace_id == workspace_id,
				IndexedChunkRow.rel_path == rel_path,
			)
		)
		await s.execute(
			delete(IndexedSymbolRow).where(
				IndexedSymbolRow.workspace_id == workspace_id,
				IndexedSymbolRow.rel_path == rel_path,
			)
		)
		await s.execute(
			delete(IndexedDependencyRow).where(
				IndexedDependencyRow.workspace_id == workspace_id,
				IndexedDependencyRow.source_path == rel_path,
			)
		)
		await s.execute(
			text("DELETE FROM indexed_chunks_fts WHERE workspace_id = :wid AND rel_path = :rp"),
			{"wid": workspace_id, "rp": rel_path},
		)

	async def _insert_file_artifacts(
		self,
		*,
		session: object,
		workspace_id: str,
		workspace_root: Path,
		rel_path: str,
		source_text: str,
		content_hash: str,
		size_bytes: int,
		mtime_ns: int,
		known_rel_paths: set[str] | None,
	) -> None:
		s = session  # type: ignore[assignment]
		language, support_level = classify_language(rel_path)
		s.add(
			IndexedFileRow(
				workspace_id=workspace_id,
				rel_path=rel_path,
				content_hash=content_hash,
				size_bytes=size_bytes,
				mtime_ns=mtime_ns,
				language=language,
				language_support_level=support_level,
				indexed_at=_now_ms(),
			)
		)

		symbols, deps, chunks = self.code_intel.analyze_file(
			workspace_root, rel_path, source_text, known_rel_paths
		)

		for sym in symbols:
			s.add(
				IndexedSymbolRow(
					workspace_id=workspace_id,
					rel_path=rel_path,
					name=sym.name,
					qualified_name=sym.qualified_name,
					kind=sym.kind,
					line=sym.line,
					end_line=sym.end_line,
					signature=sym.signature,
					docstring=sym.docstring,
				)
			)

		for dep in deps:
			s.add(
				IndexedDependencyRow(
					workspace_id=workspace_id,
					source_path=rel_path,
					imported_module=dep.imported_module,
					resolved_target_path=dep.resolved_target_path,
					import_kind=dep.import_kind,
				)
			)

		for ch in chunks:
			chunk_id = f"{workspace_id}:{rel_path}:{ch['chunk_index']}"
			s.add(
				IndexedChunkRow(
					chunk_id=chunk_id,
					workspace_id=workspace_id,
					rel_path=rel_path,
					chunk_index=ch["chunk_index"],
					start_line=ch["start_line"],
					end_line=ch["end_line"],
					symbol_context=ch["symbol_context"],
					content=ch["content"],
					token_estimate=ch["token_estimate"],
					content_hash=ch["content_hash"],
				)
			)
			await s.execute(
				text(
					"INSERT INTO indexed_chunks_fts(chunk_id, workspace_id, rel_path, symbol_context, content) "
					"VALUES (:cid, :wid, :rp, :sym, :cnt)"
				),
				{
					"cid": chunk_id,
					"wid": workspace_id,
					"rp": rel_path,
					"sym": ch["symbol_context"] or "",
					"cnt": ch["content"],
				},
			)

	def _discover_eligible_files(
		self,
		workspace_root: Path,
		*,
		extra_exclusions: list[str] | None = None,
		cancel_event: asyncio.Event | None = None,
	) -> dict[str, Path]:
		guard = WorkspacePermissionGuard(workspace_root)
		gitignore_patterns = self._load_gitignore_patterns(workspace_root)
		if extra_exclusions:
			gitignore_patterns.extend(p.strip() for p in extra_exclusions if p.strip())

		discovered: dict[str, Path] = {}
		for dirpath, dirnames, filenames in os.walk(workspace_root):
			if cancel_event is not None and cancel_event.is_set():
				break
			# Prune excluded directories in-place
			filtered_dirs: list[str] = []
			for d in sorted(dirnames):
				if d in _DEFAULT_EXCLUDED_DIRS:
					continue
				d_path = Path(dirpath) / d
				if d_path.is_symlink():
					continue
				try:
					rel_dir = d_path.resolve().relative_to(workspace_root).as_posix()
				except ValueError:
					continue
				if self._is_ignored_path(rel_dir, gitignore_patterns, is_dir=True):
					continue
				filtered_dirs.append(d)
			dirnames[:] = filtered_dirs

			for fname in sorted(filenames):
				if len(discovered) >= self.max_files_per_workspace:
					return discovered
				fpath = Path(dirpath) / fname
				if fpath.is_symlink():
					continue
				try:
					resolved = fpath.resolve()
					rel_posix = resolved.relative_to(workspace_root).as_posix()
				except ValueError:
					continue

				ok, _, _ = guard.check_path(rel_posix, for_write=False)
				if not ok:
					continue
				if self._is_ignored_path(rel_posix, gitignore_patterns, is_dir=False):
					continue
				try:
					st = resolved.stat()
				except OSError:
					continue
				if st.st_size <= 0 or st.st_size > self.max_file_size_bytes:
					continue

				discovered[rel_posix] = resolved

		return discovered

	def _load_gitignore_patterns(self, workspace_root: Path) -> list[str]:
		gitignore_file = workspace_root / ".gitignore"
		patterns: list[str] = []
		if not gitignore_file.is_file():
			return patterns
		try:
			for raw in gitignore_file.read_text(encoding="utf-8", errors="ignore").splitlines():
				line = raw.strip()
				if not line or line.startswith("#") or line.startswith("!"):
					continue
				patterns.append(line.replace("\\", "/"))
		except OSError:
			pass
		return patterns

	@staticmethod
	def _is_ignored_path(rel_posix: str, patterns: list[str], *, is_dir: bool = False) -> bool:
		lower_name = rel_posix.split("/")[-1].lower()
		if lower_name.startswith(".git"):
			return True
		ext = Path(lower_name).suffix.lower()
		if not is_dir:
			if ext in _BINARY_OR_GENERATED_EXTENSIONS:
				return True
			if any(lower_name.endswith(sfx) for sfx in _GENERATED_FILENAME_SUFFIXES):
				return True

		parts = rel_posix.split("/")
		for pat in patterns:
			clean_pat = pat.strip("/")
			if not clean_pat:
				continue
			if fnmatch.fnmatch(rel_posix, clean_pat) or fnmatch.fnmatch(lower_name, clean_pat):
				return True
			if any(fnmatch.fnmatch(seg, clean_pat) for seg in parts):
				return True
			if clean_pat.startswith("**/") and fnmatch.fnmatch(rel_posix, clean_pat[3:]):
				return True
		return False

	@staticmethod
	def _is_binary_bytes(raw_bytes: bytes) -> bool:
		sample = raw_bytes[:4096]
		return b"\x00" in sample

	@staticmethod
	def _is_minified_text(source_text: str) -> bool:
		for line in source_text.splitlines()[:10]:
			if len(line) > 2_500:
				return True
		return False

	@staticmethod
	def _get_git_head_sha(workspace_root: Path) -> str | None:
		try:
			proc = subprocess.run(
				["git", "rev-parse", "HEAD"],
				cwd=str(workspace_root),
				capture_output=True,
				text=True,
				timeout=3,
				check=False,
			)
			if proc.returncode == 0:
				return proc.stdout.strip()
		except Exception:
			pass
		return None
