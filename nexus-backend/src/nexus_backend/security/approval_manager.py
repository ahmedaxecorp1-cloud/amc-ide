"""Action-scoped Human Approval System backed by SQLite and security audit logging."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..storage.models import ApprovalRequestRow
from .redactor import default_redactor

if TYPE_CHECKING:
	from ..storage.database import DatabaseManager

ApprovalDecision = Literal["approve", "reject", "cancel"]
ApprovalStatus = Literal["pending", "approved", "rejected", "canceled"]
ApprovalRiskLevel = Literal["low", "medium", "high", "critical"]


def compute_action_fingerprint(
	*,
	run_id: str,
	task_id: str,
	tool_id: str,
	target_resources: list[str],
	exact_command_or_change: str,
) -> str:
	"""Compute a deterministic SHA-256 fingerprint binding an approval to one exact action."""
	payload = {
		"run_id": run_id,
		"task_id": task_id,
		"tool_id": tool_id,
		"target_resources": sorted(target_resources),
		"exact_command_or_change": exact_command_or_change.strip(),
	}
	raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
	return hashlib.sha256(raw).hexdigest()


class ApprovalRequest(BaseModel):
	"""Structured human approval request displayed in native NEXUS Chat UI."""

	approval_id: str
	run_id: str
	task_id: str
	session_id: str
	specialist_id: str
	specialist_display_name: str
	tool_id: str
	requested_action: str
	target_resources: list[str] = Field(default_factory=list)
	exact_command_or_change: str = ""
	risk_level: ApprovalRiskLevel = "high"
	expected_impact: str = ""
	action_fingerprint: str = ""
	status: ApprovalStatus = "pending"
	decision_reason: str | None = None
	created_at_ms: int = Field(default_factory=lambda: int(time.time() * 1000))
	resolved_at_ms: int | None = None


class HumanApprovalManager:
	"""Manages creation, verification, and resolution of action-scoped human approval gates."""

	def __init__(self, db: DatabaseManager) -> None:
		self.db = db

	async def request_approval(
		self,
		*,
		run_id: str,
		task_id: str,
		session_id: str,
		specialist_id: str,
		specialist_display_name: str,
		tool_id: str,
		requested_action: str,
		target_resources: list[str],
		exact_command_or_change: str,
		risk_level: ApprovalRiskLevel = "high",
		expected_impact: str = "Modifies sensitive state or executes a privileged operation.",
	) -> ApprovalRequest:
		fingerprint = compute_action_fingerprint(
			run_id=run_id,
			task_id=task_id,
			tool_id=tool_id,
			target_resources=target_resources,
			exact_command_or_change=exact_command_or_change,
		)
		safe_cmd = default_redactor.redact(exact_command_or_change)
		safe_action = default_redactor.redact(requested_action)
		safe_impact = default_redactor.redact(expected_impact)
		now_ms = int(time.time() * 1000)

		async with self.db.session_factory() as session:
			existing = (
				await session.execute(
					select(ApprovalRequestRow).where(
						ApprovalRequestRow.action_fingerprint == fingerprint
					)
				)
			).scalar_one_or_none()
			if existing is not None:
				return self._row_to_model(existing)

			approval_id = f"appr_{uuid.uuid4().hex[:12]}"
			row = ApprovalRequestRow(
				approval_id=approval_id,
				run_id=run_id,
				task_id=task_id,
				session_id=session_id,
				specialist_id=specialist_id,
				specialist_display_name=specialist_display_name,
				tool_id=tool_id,
				requested_action=safe_action,
				target_resources_json=json.dumps(target_resources),
				exact_command_or_change=safe_cmd,
				risk_level=risk_level,
				expected_impact=safe_impact,
				action_fingerprint=fingerprint,
				status="pending",
				created_at=now_ms,
			)
			session.add(row)
			await session.commit()
			model = self._row_to_model(row)

		await self.db.record_audit_event(
			session_id=session_id,
			run_id=run_id,
			event_type="human_approval_requested",
			severity="warning",
			detail=(
				f"Approval '{model.approval_id}' requested for tool '{tool_id}' by "
				f"'{specialist_display_name}' (risk={risk_level}): {safe_action}"
			),
		)
		return model

	async def resolve_approval(
		self,
		approval_id: str,
		*,
		decision: ApprovalDecision,
		reason: str | None = None,
	) -> ApprovalRequest:
		now_ms = int(time.time() * 1000)
		new_status: ApprovalStatus = (
			"approved"
			if decision == "approve"
			else ("rejected" if decision == "reject" else "canceled")
		)
		safe_reason = default_redactor.redact(reason) if reason else None

		async with self.db.session_factory() as session:
			row = await session.get(ApprovalRequestRow, approval_id)
			if row is None:
				raise ValueError(f"Approval request '{approval_id}' not found.")
			if row.status != "pending":
				raise ValueError(
					f"Approval request '{approval_id}' is already resolved as '{row.status}'; duplicate approval resolution is forbidden."
				)
			row.status = new_status
			row.decision_reason = safe_reason
			row.resolved_at = now_ms
			await session.commit()
			model = self._row_to_model(row)

		await self.db.record_audit_event(
			session_id=model.session_id,
			run_id=model.run_id,
			event_type=f"human_approval_{new_status}",
			severity="info" if new_status == "approved" else "warning",
			detail=(
				f"Approval '{approval_id}' for tool '{model.tool_id}' resolved as '{new_status}'"
				+ (f" ({safe_reason})" if safe_reason else "")
			),
		)
		return model

	async def verify_exact_approval(
		self,
		*,
		approval_id: str | None,
		run_id: str,
		task_id: str,
		tool_id: str,
		target_resources: list[str],
		exact_command_or_change: str,
	) -> tuple[bool, ApprovalStatus, str]:
		"""Verify an approval is approved AND strictly matches the exact action fingerprint."""
		expected_fp = compute_action_fingerprint(
			run_id=run_id,
			task_id=task_id,
			tool_id=tool_id,
			target_resources=target_resources,
			exact_command_or_change=exact_command_or_change,
		)
		async with self.db.session_factory() as session:
			if approval_id:
				row = await session.get(ApprovalRequestRow, approval_id)
			else:
				row = (
					await session.execute(
						select(ApprovalRequestRow).where(
							ApprovalRequestRow.action_fingerprint == expected_fp
						)
					)
				).scalar_one_or_none()

			if row is None:
				return (False, "pending", "No approval record found for this action.")

			if row.action_fingerprint != expected_fp:
				return (
					False,
					"rejected",
					f"Approval '{row.approval_id}' is scoped to a different action fingerprint and cannot be reused as blanket authorization.",
				)

			status: ApprovalStatus = row.status  # type: ignore[assignment]
			if status == "approved":
				return (True, "approved", f"Verified exact approval '{row.approval_id}'.")
			return (
				False,
				status,
				f"Approval '{row.approval_id}' is currently '{status}'.",
			)

	async def list_approvals(
		self,
		*,
		session_id: str | None = None,
		run_id: str | None = None,
		status: ApprovalStatus | None = None,
	) -> list[ApprovalRequest]:
		async with self.db.session_factory() as session:
			stmt = select(ApprovalRequestRow).order_by(ApprovalRequestRow.created_at)
			if session_id:
				stmt = stmt.where(ApprovalRequestRow.session_id == session_id)
			if run_id:
				stmt = stmt.where(ApprovalRequestRow.run_id == run_id)
			if status:
				stmt = stmt.where(ApprovalRequestRow.status == status)
			rows = (await session.execute(stmt)).scalars().all()
			return [self._row_to_model(r) for r in rows]

	@staticmethod
	def _row_to_model(row: ApprovalRequestRow) -> ApprovalRequest:
		return ApprovalRequest(
			approval_id=row.approval_id,
			run_id=row.run_id,
			task_id=row.task_id,
			session_id=row.session_id,
			specialist_id=row.specialist_id,
			specialist_display_name=row.specialist_display_name,
			tool_id=row.tool_id,
			requested_action=row.requested_action,
			target_resources=json.loads(row.target_resources_json) if row.target_resources_json else [],
			exact_command_or_change=row.exact_command_or_change,
			risk_level=row.risk_level,  # type: ignore[arg-type]
			expected_impact=row.expected_impact,
			action_fingerprint=row.action_fingerprint,
			status=row.status,  # type: ignore[arg-type]
			decision_reason=row.decision_reason,
			created_at_ms=row.created_at,
			resolved_at_ms=row.resolved_at,
		)
