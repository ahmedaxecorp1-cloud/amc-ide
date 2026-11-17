"""Scoped, provenance-tracked persistent project memory with automatic file-hash invalidation."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

from sqlalchemy import delete, select

from ..security.policy import PromptInjectionGuard, WorkspacePermissionGuard
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager
from ..storage.models import ProjectMemoryRow
from .schemas import (
	CreateMemoryRequest,
	MemoryCategory,
	MemoryRecord,
	MemorySummaryType,
	MemoryVerificationStatus,
	UpdateMemoryRequest,
	compute_workspace_id,
)


def _now_ms() -> int:
	return int(time.time() * 1000)


class PersistentMemoryManager:
	"""Manages workspace-isolated project memories with provenance, secret scrubbing, and staleness invalidation."""

	def __init__(self, db: DatabaseManager) -> None:
		self.db = db
		self.injection_guard = PromptInjectionGuard()

	def _compute_file_hashes(
		self,
		workspace_root: Path,
		related_files: list[str],
	) -> tuple[list[str], dict[str, str]]:
		guard = WorkspacePermissionGuard(workspace_root)
		valid_files: list[str] = []
		file_hashes: dict[str, str] = {}

		for rel in related_files:
			cleaned = rel.strip().replace("\\", "/").lstrip("./")
			if not cleaned:
				continue
			ok, _, _ = guard.check_path(cleaned, for_write=False)
			if not ok:
				continue
			full_path = (workspace_root / cleaned).resolve()
			if full_path.is_file() and not full_path.is_symlink():
				try:
					data = full_path.read_bytes()
					file_hashes[cleaned] = hashlib.sha256(data).hexdigest()
					if cleaned not in valid_files:
						valid_files.append(cleaned)
				except OSError:
					pass
			else:
				if cleaned not in valid_files:
					valid_files.append(cleaned)

		return valid_files, file_hashes

	async def create_or_update_memory(
		self,
		request: CreateMemoryRequest,
	) -> MemoryRecord:
		root_path = Path(request.workspace_root).resolve()
		workspace_id = compute_workspace_id(root_path)
		norm_root = root_path.as_posix()

		# Scan for prompt injection in title/content; never persist adversarial override instructions
		scan_title = self.injection_guard.scan(request.title)
		scan_content = self.injection_guard.scan(request.content)
		if scan_title.detected or scan_content.detected:
			reasons = list(dict.fromkeys(scan_title.reasons + scan_content.reasons))
			raise ValueError(
				f"Refusing to persist memory containing prompt-injection or secret-exfiltration patterns: {reasons}"
			)

		clean_title = default_redactor.redact(request.title.strip())[:256]
		clean_content = default_redactor.redact(request.content.strip())
		if not clean_title or not clean_content:
			raise ValueError("Memory title and content must be non-empty.")

		valid_files, file_hashes = self._compute_file_hashes(root_path, request.related_files)
		now_ms = _now_ms()

		# Separate verified facts from model-generated summaries
		effective_status: MemoryVerificationStatus = request.verification_status
		if request.summary_type == "model_summary" and effective_status == "verified":
			effective_status = "unverified"

		async with self.db.session_factory() as session:
			# Deduplicate by (workspace_id, category, title)
			existing = (
				await session.execute(
					select(ProjectMemoryRow).where(
						ProjectMemoryRow.workspace_id == workspace_id,
						ProjectMemoryRow.category == request.category,
						ProjectMemoryRow.title == clean_title,
					)
				)
			).scalar_one_or_none()

			if existing is not None:
				existing.content = clean_content
				existing.summary_type = request.summary_type
				existing.confidence = request.confidence
				existing.verification_status = effective_status
				existing.source_provenance = request.source_provenance
				existing.related_files_json = json.dumps(valid_files)
				existing.source_file_hashes_json = json.dumps(file_hashes)
				existing.invalidation_reason = None
				existing.expires_at = request.expires_at
				existing.updated_at = now_ms
				await session.commit()
				return self._row_to_record(existing)

			memory_id = f"mem_{uuid.uuid4().hex[:16]}"
			row = ProjectMemoryRow(
				memory_id=memory_id,
				workspace_id=workspace_id,
				workspace_root=norm_root,
				category=request.category,
				title=clean_title,
				content=clean_content,
				summary_type=request.summary_type,
				confidence=request.confidence,
				verification_status=effective_status,
				source_provenance=request.source_provenance,
				related_files_json=json.dumps(valid_files),
				source_file_hashes_json=json.dumps(file_hashes),
				invalidation_reason=None,
				expires_at=request.expires_at,
				created_at=now_ms,
				updated_at=now_ms,
			)
			session.add(row)
			await session.commit()
			return self._row_to_record(row)

	async def validate_workspace_memories(
		self,
		workspace_root: Path | str,
	) -> int:
		"""Check all active memories against current disk file hashes and mark changed/expired ones stale."""
		root_path = Path(workspace_root).resolve()
		workspace_id = compute_workspace_id(root_path)
		now_ms = _now_ms()
		invalidated_count = 0

		async with self.db.session_factory() as session:
			rows = (
				await session.execute(
					select(ProjectMemoryRow).where(
						ProjectMemoryRow.workspace_id == workspace_id,
						ProjectMemoryRow.verification_status.in_(("verified", "unverified")),
					)
				)
			).scalars().all()

			for row in rows:
				if row.expires_at is not None and row.expires_at <= now_ms:
					row.verification_status = "stale"
					row.invalidation_reason = "Memory retention TTL expired."
					row.updated_at = now_ms
					invalidated_count += 1
					continue

				try:
					recorded_hashes: dict[str, str] = json.loads(row.source_file_hashes_json or "{}")
				except json.JSONDecodeError:
					recorded_hashes = {}

				for rel_path, expected_sha in recorded_hashes.items():
					fp = (root_path / rel_path).resolve()
					if not fp.is_file():
						row.verification_status = "stale"
						row.invalidation_reason = f"Referenced source file '{rel_path}' was deleted or moved."
						row.updated_at = now_ms
						invalidated_count += 1
						break
					try:
						current_sha = hashlib.sha256(fp.read_bytes()).hexdigest()
					except OSError:
						current_sha = ""
					if current_sha != expected_sha:
						row.verification_status = "stale"
						row.invalidation_reason = (
							f"Referenced source file '{rel_path}' modified since memory was recorded."
						)
						row.updated_at = now_ms
						invalidated_count += 1
						break

			if invalidated_count > 0:
				await session.commit()

		return invalidated_count

	async def invalidate_memories_for_paths(
		self,
		workspace_root: Path | str,
		changed_rel_paths: set[str],
		reason_prefix: str = "Source file modified",
	) -> int:
		"""Immediately mark memories referencing any of `changed_rel_paths` as stale."""
		if not changed_rel_paths:
			return 0
		root_path = Path(workspace_root).resolve()
		workspace_id = compute_workspace_id(root_path)
		now_ms = _now_ms()
		invalidated = 0

		async with self.db.session_factory() as session:
			rows = (
				await session.execute(
					select(ProjectMemoryRow).where(
						ProjectMemoryRow.workspace_id == workspace_id,
						ProjectMemoryRow.verification_status.in_(("verified", "unverified")),
					)
				)
			).scalars().all()

			for row in rows:
				try:
					related = set(json.loads(row.related_files_json or "[]"))
				except json.JSONDecodeError:
					related = set()
				overlap = sorted(related.intersection(changed_rel_paths))
				if overlap:
					row.verification_status = "stale"
					row.invalidation_reason = f"{reason_prefix}: {', '.join(overlap)}"
					row.updated_at = now_ms
					invalidated += 1

			if invalidated > 0:
				await session.commit()

		return invalidated

	async def list_memories(
		self,
		workspace_root: Path | str,
		*,
		category: MemoryCategory | None = None,
		include_stale: bool = True,
	) -> list[MemoryRecord]:
		workspace_id = compute_workspace_id(workspace_root)
		async with self.db.session_factory() as session:
			stmt = select(ProjectMemoryRow).where(ProjectMemoryRow.workspace_id == workspace_id)
			if category is not None:
				stmt = stmt.where(ProjectMemoryRow.category == category)
			if not include_stale:
				stmt = stmt.where(ProjectMemoryRow.verification_status.in_(("verified", "unverified")))
			stmt = stmt.order_by(ProjectMemoryRow.updated_at.desc())
			rows = (await session.execute(stmt)).scalars().all()
			return [self._row_to_record(r) for r in rows]

	async def update_memory(
		self,
		memory_id: str,
		update: UpdateMemoryRequest,
		workspace_root: Path | str | None = None,
	) -> MemoryRecord:
		now_ms = _now_ms()
		async with self.db.session_factory() as session:
			stmt = select(ProjectMemoryRow).where(ProjectMemoryRow.memory_id == memory_id)
			if workspace_root is not None:
				stmt = stmt.where(ProjectMemoryRow.workspace_id == compute_workspace_id(workspace_root))
			row = (await session.execute(stmt)).scalar_one_or_none()
			if row is None:
				raise ValueError(f"Memory '{memory_id}' not found.")

			if update.title is not None:
				scan_t = self.injection_guard.scan(update.title)
				if scan_t.detected:
					raise ValueError("Rejected prompt-injection pattern in memory title.")
				row.title = default_redactor.redact(update.title.strip())[:256]
			if update.content is not None:
				scan_c = self.injection_guard.scan(update.content)
				if scan_c.detected:
					raise ValueError("Rejected prompt-injection pattern in memory content.")
				row.content = default_redactor.redact(update.content.strip())
			if update.verification_status is not None:
				row.verification_status = update.verification_status
			if update.invalidation_reason is not None:
				row.invalidation_reason = update.invalidation_reason
			if update.related_files is not None:
				valid_files, file_hashes = self._compute_file_hashes(
					Path(row.workspace_root), update.related_files
				)
				row.related_files_json = json.dumps(valid_files)
				row.source_file_hashes_json = json.dumps(file_hashes)

			row.updated_at = now_ms
			await session.commit()
			return self._row_to_record(row)

	async def delete_memory(
		self,
		memory_id: str,
		workspace_root: Path | str | None = None,
	) -> bool:
		async with self.db.session_factory() as session:
			stmt = select(ProjectMemoryRow).where(ProjectMemoryRow.memory_id == memory_id)
			if workspace_root is not None:
				stmt = stmt.where(ProjectMemoryRow.workspace_id == compute_workspace_id(workspace_root))
			row = (await session.execute(stmt)).scalar_one_or_none()
			if row is None:
				return False
			await session.delete(row)
			await session.commit()
			return True

	async def apply_retention_policy(
		self,
		workspace_root: Path | str,
		*,
		max_memories: int = 100,
		prune_invalidated: bool = True,
	) -> int:
		workspace_id = compute_workspace_id(workspace_root)
		pruned = 0
		async with self.db.session_factory() as session:
			if prune_invalidated:
				res = await session.execute(
					delete(ProjectMemoryRow).where(
						ProjectMemoryRow.workspace_id == workspace_id,
						ProjectMemoryRow.verification_status == "invalidated",
					)
				)
				pruned += int(res.rowcount or 0)

			rows = (
				await session.execute(
					select(ProjectMemoryRow)
					.where(ProjectMemoryRow.workspace_id == workspace_id)
					.order_by(ProjectMemoryRow.updated_at.desc())
				)
			).scalars().all()

			if len(rows) > max_memories:
				for old_row in rows[max_memories:]:
					await session.delete(old_row)
					pruned += 1

			if pruned > 0:
				await session.commit()
		return pruned

	@staticmethod
	def _row_to_record(row: ProjectMemoryRow) -> MemoryRecord:
		try:
			rel_files = json.loads(row.related_files_json or "[]")
		except json.JSONDecodeError:
			rel_files = []
		try:
			hashes = json.loads(row.source_file_hashes_json or "{}")
		except json.JSONDecodeError:
			hashes = {}

		return MemoryRecord(
			memory_id=row.memory_id,
			workspace_id=row.workspace_id,
			workspace_root=row.workspace_root,
			category=row.category,  # type: ignore[arg-type]
			title=row.title,
			content=row.content,
			summary_type=row.summary_type,  # type: ignore[arg-type]
			confidence=row.confidence,
			verification_status=row.verification_status,  # type: ignore[arg-type]
			source_provenance=row.source_provenance,
			related_files=rel_files,
			source_file_hashes=hashes,
			invalidation_reason=row.invalidation_reason,
			expires_at=row.expires_at,
			created_at=row.created_at,
			updated_at=row.updated_at,
		)
