"""Async SQLAlchemy engine setup (SQLite WAL mode) and repository operations."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from sqlalchemy import delete, event, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from ..model_gateway.schemas import (
	ModelDescriptor,
	ModelSummary,
	ProviderConnectionStatus,
	ProviderId,
	SessionUsageSummary,
	UsageMetrics,
)
from ..security.redactor import default_redactor
from .models import (
	AgentValidationLogRow,
	ApprovalRequestRow,
	AuditEventRow,
	Base,
	ChatSessionRow,
	ChatTurnRow,
	DiscoveredModelRow,
	IndexedChunkRow,
	IndexedDependencyRow,
	IndexedFileRow,
	IndexedSymbolRow,
	IndexedWorkspaceRow,
	OrchestrationRunRow,
	OrchestrationTaskRow,
	ProjectMemoryRow,
	ProviderStateRow,
	RegisteredAgentRow,
	ToolExecutionRecordRow,
	UsageRecordRow,
)


def _configure_sqlite_connection(dbapi_connection: Any, _connection_record: Any) -> None:
	cursor = dbapi_connection.cursor()
	cursor.execute("PRAGMA journal_mode=WAL")
	cursor.execute("PRAGMA foreign_keys=ON")
	cursor.execute("PRAGMA busy_timeout=5000")
	cursor.close()


class DatabaseManager:
	"""Manages async SQLite persistence for provider metadata, turns, and token usage."""

	def __init__(self, db_path: Path) -> None:
		self.db_path = db_path
		self.db_path.parent.mkdir(parents=True, exist_ok=True)
		self.engine: AsyncEngine = create_async_engine(
			f"sqlite+aiosqlite:///{self.db_path.as_posix()}",
			echo=False,
		)
		event.listen(self.engine.sync_engine, "connect", _configure_sqlite_connection)
		self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
			self.engine,
			expire_on_commit=False,
		)

	async def initialize(self) -> None:
		async with self.engine.begin() as conn:
			await conn.run_sync(Base.metadata.create_all)
			await self._run_controlled_migrations(conn)
			await self._seed_provider_rows(conn)
		await self.recover_interrupted_executions()

	async def _run_controlled_migrations(self, conn: Any) -> None:
		"""Idempotent schema migration adding Phase 4–6 columns to existing tables if missing."""
		info_rows = (await conn.execute(text("PRAGMA table_info(orchestration_tasks)"))).all()
		existing_cols = {str(r[1]) for r in info_rows}
		phase4_cols = (
			("agent_id", "VARCHAR(96)"),
			("agent_version", "VARCHAR(32)"),
			("agent_source", "VARCHAR(24)"),
			("agent_lifecycle", "VARCHAR(24)"),
			("execution_mode", "VARCHAR(32)"),
			("worktree_path", "VARCHAR(256)"),
			("checkpoint_ref", "VARCHAR(160)"),
			("tool_executions_json", "TEXT"),
		)
		for col_name, col_type in phase4_cols:
			if col_name not in existing_cols:
				await conn.execute(
					text(f"ALTER TABLE orchestration_tasks ADD COLUMN {col_name} {col_type}")
				)

		sess_rows = (await conn.execute(text("PRAGMA table_info(chat_sessions)"))).all()
		sess_cols = {str(r[1]) for r in sess_rows}
		if "title" not in sess_cols:
			await conn.execute(
				text("ALTER TABLE chat_sessions ADD COLUMN title VARCHAR(200) DEFAULT 'New Conversation'")
			)

		turn_rows = (await conn.execute(text("PRAGMA table_info(chat_turns)"))).all()
		turn_cols = {str(r[1]) for r in turn_rows}
		for col_name in ("master_plan_json", "context_paths_json", "usage_json"):
			if col_name not in turn_cols:
				await conn.execute(
					text(f"ALTER TABLE chat_turns ADD COLUMN {col_name} TEXT")
				)

		await conn.execute(
			text(
				"CREATE VIRTUAL TABLE IF NOT EXISTS indexed_chunks_fts "
				"USING fts5(chunk_id UNINDEXED, workspace_id UNINDEXED, rel_path, symbol_context, content)"
			)
		)

	async def recover_interrupted_executions(self) -> dict[str, int]:
		"""Mark interrupted running turns/tasks as canceled/failed on startup without replaying non-idempotent tools."""
		recovered_turns = 0
		recovered_tasks = 0
		recovered_runs = 0
		now_ms = int(time.time() * 1000)

		async with self.session_factory() as session:
			running_turns = (
				await session.execute(select(ChatTurnRow).where(ChatTurnRow.status == "running"))
			).scalars().all()
			for t in running_turns:
				t.status = "canceled"
				suffix = "\n\n[Interrupted by application restart — non-idempotent tool calls were not replayed.]"
				if suffix not in (t.content or ""):
					t.content = (t.content or "") + suffix
				recovered_turns += 1

			running_tasks = (
				await session.execute(
					select(OrchestrationTaskRow).where(OrchestrationTaskRow.status == "running")
				)
			).scalars().all()
			for task in running_tasks:
				task.status = "failed"
				task.error_message = (
					"Interrupted by application restart; non-idempotent tool calls were not replayed."
				)
				task.completed_at = now_ms
				recovered_tasks += 1

			running_runs = (
				await session.execute(
					select(OrchestrationRunRow).where(OrchestrationRunRow.status == "running")
				)
			).scalars().all()
			for run in running_runs:
				run.status = "interrupted_restart"
				run.updated_at = now_ms
				recovered_runs += 1

			indexing_ws = (
				await session.execute(
					select(IndexedWorkspaceRow).where(IndexedWorkspaceRow.status == "indexing")
				)
			).scalars().all()
			for ws in indexing_ws:
				ws.status = "idle"

			await session.commit()

		return {
			"recovered_turns": recovered_turns,
			"recovered_tasks": recovered_tasks,
			"recovered_runs": recovered_runs,
		}

	async def _seed_provider_rows(self, conn: Any) -> None:
		for provider_id in ("openai", "anthropic", "gemini"):
			existing = await conn.execute(
				select(ProviderStateRow).where(ProviderStateRow.provider_id == provider_id)
			)
			if existing.first() is None:
				await conn.execute(
					ProviderStateRow.__table__.insert().values(
						provider_id=provider_id,
						connected=False,
						validated=False,
					)
				)

	async def close(self) -> None:
		await self.engine.dispose()

	async def upsert_provider_state(
		self,
		provider_id: ProviderId,
		*,
		connected: bool,
		validated: bool,
		masked_hint: str | None = None,
		last_validated_at: int | None = None,
		last_error: str | None = None,
	) -> None:
		safe_error = default_redactor.redact(last_error) if last_error else None
		async with self.session_factory() as session:
			row = await session.get(ProviderStateRow, provider_id)
			if row is None:
				row = ProviderStateRow(provider_id=provider_id)
				session.add(row)
			row.connected = connected
			row.validated = validated
			row.masked_hint = masked_hint
			row.last_validated_at = last_validated_at
			row.last_error = safe_error
			await session.commit()

	async def replace_discovered_models(
		self,
		provider_id: ProviderId,
		models: list[ModelDescriptor],
	) -> None:
		now_ms = int(time.time() * 1000)
		async with self.session_factory() as session:
			await session.execute(
				delete(DiscoveredModelRow).where(DiscoveredModelRow.provider_id == provider_id)
			)
			for model in models:
				session.add(
					DiscoveredModelRow(
						provider_id=provider_id,
						model_id=model.model_id,
						display_name=model.display_name,
						context_window=model.context_window,
						max_output_tokens=model.max_output_tokens,
						supports_streaming=model.supports_streaming,
						supports_tools=model.supports_tools,
						supports_structured_output=model.supports_structured_output,
						supports_reasoning=model.supports_reasoning,
						supports_vision=model.supports_vision,
						supports_image_generation=model.supports_image_generation,
						input_cost_per_1m=model.input_cost_per_1m,
						output_cost_per_1m=model.output_cost_per_1m,
						cached_input_cost_per_1m=model.cached_input_cost_per_1m,
						metadata_provenance=model.metadata_provenance,
						discovered_at=now_ms,
					)
				)
			await session.commit()

	async def clear_provider(self, provider_id: ProviderId) -> None:
		async with self.session_factory() as session:
			row = await session.get(ProviderStateRow, provider_id)
			if row is not None:
				row.connected = False
				row.validated = False
				row.masked_hint = None
				row.last_error = None
			await session.execute(
				delete(DiscoveredModelRow).where(DiscoveredModelRow.provider_id == provider_id)
			)
			await session.commit()

	async def get_provider_descriptors(self, provider_id: ProviderId) -> list[ModelDescriptor]:
		async with self.session_factory() as session:
			result = await session.execute(
				select(DiscoveredModelRow)
				.where(DiscoveredModelRow.provider_id == provider_id)
				.order_by(DiscoveredModelRow.id)
			)
			rows = result.scalars().all()
			return [
				ModelDescriptor(
					provider_id=provider_id,
					model_id=row.model_id,
					display_name=row.display_name,
					context_window=row.context_window,
					max_output_tokens=row.max_output_tokens,
					supports_streaming=row.supports_streaming,
					supports_tools=row.supports_tools,
					supports_structured_output=row.supports_structured_output,
					supports_reasoning=row.supports_reasoning,
					supports_vision=row.supports_vision,
					supports_image_generation=row.supports_image_generation,
					input_cost_per_1m=row.input_cost_per_1m,
					output_cost_per_1m=row.output_cost_per_1m,
					cached_input_cost_per_1m=row.cached_input_cost_per_1m,
					metadata_provenance=row.metadata_provenance,  # type: ignore[arg-type]
				)
				for row in rows
			]

	async def get_all_provider_statuses(self) -> list[ProviderConnectionStatus]:
		statuses: list[ProviderConnectionStatus] = []
		async with self.session_factory() as session:
			state_rows = (await session.execute(select(ProviderStateRow))).scalars().all()
			state_map = {row.provider_id: row for row in state_rows}
			model_rows = (
				await session.execute(select(DiscoveredModelRow).order_by(DiscoveredModelRow.id))
			).scalars().all()

		models_by_provider: dict[str, list[ModelSummary]] = {"openai": [], "anthropic": [], "gemini": []}
		for row in model_rows:
			bucket = models_by_provider.setdefault(row.provider_id, [])
			bucket.append(
				ModelSummary(
					model_id=row.model_id,
					display_name=row.display_name,
					context_window=row.context_window,
					supports_tools=row.supports_tools,
					supports_structured_output=row.supports_structured_output,
					supports_reasoning=row.supports_reasoning,
					supports_vision=row.supports_vision,
					metadata_provenance=row.metadata_provenance,  # type: ignore[arg-type]
				)
			)

		for pid in ("openai", "anthropic", "gemini"):
			state = state_map.get(pid)
			models = models_by_provider.get(pid, [])
			statuses.append(
				ProviderConnectionStatus(
					provider_id=pid,
					connected=bool(state.connected) if state else False,
					validated=bool(state.validated) if state else False,
					masked_hint=state.masked_hint if state else None,
					discovered_model_count=len(models),
					models=models,
					last_validated_at=state.last_validated_at if state else None,
					last_error=state.last_error if state else None,
				)
			)
		return statuses

	async def ensure_session(
		self,
		session_id: str,
		active_provider: ProviderId,
		*,
		title: str | None = None,
	) -> dict[str, Any]:
		now_ms = int(time.time() * 1000)
		safe_title = default_redactor.redact(title.strip()[:160]) if title and title.strip() else None
		async with self.session_factory() as session:
			row = await session.get(ChatSessionRow, session_id)
			if row is None:
				row = ChatSessionRow(
					session_id=session_id,
					title=safe_title or "New Conversation",
					active_provider=active_provider,
					created_at=now_ms,
					updated_at=now_ms,
				)
				session.add(row)
			else:
				row.active_provider = active_provider
				if safe_title and (row.title == "New Conversation" or title is not None):
					row.title = safe_title
				row.updated_at = now_ms
			await session.commit()
			return {
				"session_id": row.session_id,
				"title": row.title,
				"active_provider": row.active_provider,
				"created_at": row.created_at,
				"updated_at": row.updated_at,
			}

	async def list_sessions(self) -> list[dict[str, Any]]:
		async with self.session_factory() as session:
			rows = (
				await session.execute(
					select(ChatSessionRow).order_by(ChatSessionRow.updated_at.desc())
				)
			).scalars().all()
			out: list[dict[str, Any]] = []
			for r in rows:
				turn_rows = (
					await session.execute(
						select(ChatTurnRow.turn_id).where(ChatTurnRow.session_id == r.session_id)
					)
				).all()
				out.append(
					{
						"session_id": r.session_id,
						"title": r.title,
						"active_provider": r.active_provider,
						"turn_count": len(turn_rows),
						"created_at": r.created_at,
						"updated_at": r.updated_at,
					}
				)
			return out

	async def save_turn(
		self,
		*,
		turn_id: str,
		session_id: str,
		role: str,
		provider_id: ProviderId,
		model_id: str | None,
		content: str,
		thinking_summary: str | None = None,
		tool_calls: list[dict[str, Any]] | None = None,
		structured_output_json: str | None = None,
		opaque_state: dict[str, Any] | None = None,
		master_plan: dict[str, Any] | None = None,
		context_paths: list[str] | None = None,
		usage: dict[str, Any] | None = None,
		status: str = "completed",
		trace: list[dict[str, Any]] | None = None,
	) -> None:
		now_ms = int(time.time() * 1000)
		safe_content = default_redactor.redact(content)
		safe_thinking = default_redactor.redact(thinking_summary) if thinking_summary else None
		async with self.session_factory() as session:
			row = await session.get(ChatTurnRow, turn_id)
			if row is None:
				row = ChatTurnRow(turn_id=turn_id, session_id=session_id, created_at=now_ms)
				session.add(row)
			row.role = role
			row.provider_id = provider_id
			row.model_id = model_id
			row.content = safe_content
			row.thinking_summary = safe_thinking
			row.tool_calls_json = json.dumps(tool_calls) if tool_calls else None
			row.structured_output_json = structured_output_json
			row.opaque_state_json = json.dumps(opaque_state) if opaque_state else None
			if master_plan is not None:
				row.master_plan_json = default_redactor.redact(json.dumps(master_plan))
			if context_paths is not None:
				row.context_paths_json = json.dumps(context_paths)
			if usage is not None:
				row.usage_json = json.dumps(usage)
			row.status = status
			row.trace_json = json.dumps(trace) if trace else None
			await session.commit()

	async def record_usage(
		self,
		*,
		session_id: str,
		turn_id: str,
		provider_id: ProviderId,
		usage: UsageMetrics,
	) -> None:
		async with self.session_factory() as session:
			session.add(
				UsageRecordRow(
					session_id=session_id,
					turn_id=turn_id,
					provider_id=provider_id,
					model_id=usage.model_id,
					input_tokens=usage.input_tokens,
					output_tokens=usage.output_tokens,
					cached_input_tokens=usage.cached_input_tokens,
					reasoning_tokens=usage.reasoning_tokens,
					total_tokens=usage.total_tokens,
					estimated_cost_usd=usage.estimated_cost_usd,
					cost_provenance=usage.cost_provenance,
					latency_ms=usage.latency_ms,
				)
			)
			await session.commit()

	async def get_session_turns(self, session_id: str) -> list[dict[str, Any]]:
		async with self.session_factory() as session:
			rows = (
				await session.execute(
					select(ChatTurnRow)
					.where(ChatTurnRow.session_id == session_id)
					.order_by(ChatTurnRow.created_at)
				)
			).scalars().all()
			appr_rows = (
				await session.execute(
					select(ApprovalRequestRow)
					.where(ApprovalRequestRow.session_id == session_id)
					.order_by(ApprovalRequestRow.created_at)
				)
			).scalars().all()

		approvals_by_run: dict[str, list[dict[str, Any]]] = {}
		for a in appr_rows:
			approvals_by_run.setdefault(a.run_id, []).append(
				{
					"approval_id": a.approval_id,
					"run_id": a.run_id,
					"task_id": a.task_id,
					"session_id": a.session_id,
					"specialist_id": a.specialist_id,
					"specialist_display_name": a.specialist_display_name,
					"tool_id": a.tool_id,
					"requested_action": a.requested_action,
					"target_resources": json.loads(a.target_resources_json) if a.target_resources_json else [],
					"exact_command_or_change": a.exact_command_or_change,
					"risk_level": a.risk_level,
					"expected_impact": a.expected_impact,
					"status": a.status,
					"decision_reason": a.decision_reason,
				}
			)

		out: list[dict[str, Any]] = []
		for r in rows:
			master_plan = json.loads(r.master_plan_json) if r.master_plan_json else None
			if isinstance(master_plan, dict) and "run_id" in master_plan:
				run_id = str(master_plan["run_id"])
				if run_id in approvals_by_run:
					master_plan["pending_approvals"] = approvals_by_run[run_id]
			out.append(
				{
					"turn_id": r.turn_id,
					"role": r.role,
					"provider_id": r.provider_id,
					"model_id": r.model_id,
					"content": r.content,
					"thinking_summary": r.thinking_summary,
					"tool_calls": json.loads(r.tool_calls_json) if r.tool_calls_json else [],
					"structured_output_json": r.structured_output_json,
					"master_plan": master_plan,
					"context_paths": json.loads(r.context_paths_json) if r.context_paths_json else [],
					"usage": json.loads(r.usage_json) if r.usage_json else None,
					"status": r.status,
					"trace": json.loads(r.trace_json) if r.trace_json else [],
					"created_at": r.created_at,
				}
			)
		return out

	async def search_turns(
		self,
		query: str,
		*,
		session_id: str | None = None,
	) -> list[dict[str, Any]]:
		q_clean = query.strip().lower()
		if not q_clean:
			return []
		async with self.session_factory() as session:
			stmt = select(ChatTurnRow).order_by(ChatTurnRow.created_at.desc())
			if session_id:
				stmt = stmt.where(ChatTurnRow.session_id == session_id)
			rows = (await session.execute(stmt)).scalars().all()
			matches: list[dict[str, Any]] = []
			for r in rows:
				haystack = f"{r.content} {r.thinking_summary or ''} {r.master_plan_json or ''}".lower()
				if q_clean in haystack:
					matches.append(
						{
							"turn_id": r.turn_id,
							"session_id": r.session_id,
							"role": r.role,
							"provider_id": r.provider_id,
							"model_id": r.model_id,
							"content": r.content,
							"status": r.status,
							"created_at": r.created_at,
						}
					)
			return matches

	async def get_usage_summary(self, session_id: str | None = None) -> SessionUsageSummary:
		async with self.session_factory() as session:
			stmt = select(UsageRecordRow)
			if session_id:
				stmt = stmt.where(UsageRecordRow.session_id == session_id)
			rows = (await session.execute(stmt)).scalars().all()

		total_input = sum(r.input_tokens for r in rows)
		total_output = sum(r.output_tokens for r in rows)
		total_tokens = sum(r.total_tokens for r in rows)
		total_cost = 0.0
		has_unpriced = False
		for r in rows:
			if r.estimated_cost_usd is None:
				has_unpriced = True
			else:
				total_cost += r.estimated_cost_usd
		return SessionUsageSummary(
			total_requests=len(rows),
			total_input_tokens=total_input,
			total_output_tokens=total_output,
			total_tokens=total_tokens,
			total_estimated_cost_usd=round(total_cost, 6),
			has_unpriced_calls=has_unpriced,
		)

	async def clear_session(self, session_id: str) -> None:
		async with self.session_factory() as session:
			run_ids_result = await session.execute(
				select(OrchestrationRunRow.run_id).where(OrchestrationRunRow.session_id == session_id)
			)
			run_ids = [r[0] for r in run_ids_result.all()]
			if run_ids:
				await session.execute(
					delete(OrchestrationTaskRow).where(OrchestrationTaskRow.run_id.in_(run_ids))
				)
			await session.execute(delete(ToolExecutionRecordRow).where(ToolExecutionRecordRow.session_id == session_id))
			await session.execute(delete(ApprovalRequestRow).where(ApprovalRequestRow.session_id == session_id))
			await session.execute(delete(OrchestrationRunRow).where(OrchestrationRunRow.session_id == session_id))
			await session.execute(delete(AuditEventRow).where(AuditEventRow.session_id == session_id))
			await session.execute(delete(UsageRecordRow).where(UsageRecordRow.session_id == session_id))
			await session.execute(delete(ChatTurnRow).where(ChatTurnRow.session_id == session_id))
			await session.execute(delete(ChatSessionRow).where(ChatSessionRow.session_id == session_id))
			await session.commit()

	async def save_orchestration_run(
		self,
		*,
		run_id: str,
		session_id: str,
		provider_id: str,
		user_prompt: str,
		intent: str,
		complexity_tier: str,
		status: str,
		plan_dict: dict[str, Any],
		budget_dict: dict[str, Any],
		report_dict: dict[str, Any] | None = None,
	) -> None:
		now_ms = int(time.time() * 1000)
		safe_prompt = default_redactor.redact(user_prompt)
		safe_plan = default_redactor.redact(json.dumps(plan_dict))
		safe_budget = json.dumps(budget_dict)
		safe_report = default_redactor.redact(json.dumps(report_dict)) if report_dict is not None else None
		async with self.session_factory() as session:
			row = await session.get(OrchestrationRunRow, run_id)
			if row is None:
				row = OrchestrationRunRow(
					run_id=run_id,
					session_id=session_id,
					provider_id=provider_id,
					user_prompt=safe_prompt,
					intent=intent,
					complexity_tier=complexity_tier,
					status=status,
					plan_json=safe_plan,
					budget_json=safe_budget,
					report_json=safe_report,
					created_at=now_ms,
					updated_at=now_ms,
				)
				session.add(row)
			else:
				row.status = status
				row.plan_json = safe_plan
				row.budget_json = safe_budget
				if safe_report is not None:
					row.report_json = safe_report
				row.updated_at = now_ms
			await session.commit()

	async def upsert_orchestration_task(
		self,
		*,
		run_id: str,
		task_id: str,
		title: str,
		specialist_role: str,
		status: str,
		dependencies: list[str],
		selected_model_id: str | None = None,
		routing_reason: str | None = None,
		result_summary: str | None = None,
		error_message: str | None = None,
		retry_count: int = 0,
		agent_id: str | None = None,
		agent_version: str | None = None,
		agent_source: str | None = None,
		agent_lifecycle: str | None = None,
		execution_mode: str | None = None,
		worktree_path: str | None = None,
		checkpoint_ref: str | None = None,
		tool_executions: list[dict[str, Any]] | None = None,
		started_at: int | None = None,
		completed_at: int | None = None,
	) -> None:
		safe_summary = default_redactor.redact(result_summary) if result_summary else None
		safe_error = default_redactor.redact(error_message) if error_message else None
		async with self.session_factory() as session:
			existing = (
				await session.execute(
					select(OrchestrationTaskRow).where(
						OrchestrationTaskRow.run_id == run_id,
						OrchestrationTaskRow.task_id == task_id,
					)
				)
			).scalar_one_or_none()
			if existing is None:
				existing = OrchestrationTaskRow(
					run_id=run_id,
					task_id=task_id,
					title=title,
					specialist_role=specialist_role,
					status=status,
					dependencies_json=json.dumps(dependencies),
				)
				session.add(existing)
			existing.title = title
			existing.specialist_role = specialist_role
			existing.status = status
			existing.dependencies_json = json.dumps(dependencies)
			if selected_model_id is not None:
				existing.selected_model_id = selected_model_id
			if routing_reason is not None:
				existing.routing_reason = routing_reason
			if safe_summary is not None:
				existing.result_summary = safe_summary
			existing.error_message = safe_error
			existing.retry_count = retry_count
			if agent_id is not None:
				existing.agent_id = agent_id
			if agent_version is not None:
				existing.agent_version = agent_version
			if agent_source is not None:
				existing.agent_source = agent_source
			if agent_lifecycle is not None:
				existing.agent_lifecycle = agent_lifecycle
			if execution_mode is not None:
				existing.execution_mode = execution_mode
			if worktree_path is not None:
				existing.worktree_path = worktree_path
			if checkpoint_ref is not None:
				existing.checkpoint_ref = checkpoint_ref
			if tool_executions is not None:
				existing.tool_executions_json = default_redactor.redact(json.dumps(tool_executions))
			if started_at is not None:
				existing.started_at = started_at
			if completed_at is not None:
				existing.completed_at = completed_at
			await session.commit()

	async def get_orchestration_run(self, run_id: str) -> dict[str, Any] | None:
		async with self.session_factory() as session:
			run_row = await session.get(OrchestrationRunRow, run_id)
			if run_row is None:
				return None
			task_rows = (
				await session.execute(
					select(OrchestrationTaskRow)
					.where(OrchestrationTaskRow.run_id == run_id)
					.order_by(OrchestrationTaskRow.id)
				)
			).scalars().all()
			return {
				"run_id": run_row.run_id,
				"session_id": run_row.session_id,
				"provider_id": run_row.provider_id,
				"user_prompt": run_row.user_prompt,
				"intent": run_row.intent,
				"complexity_tier": run_row.complexity_tier,
				"status": run_row.status,
				"plan": json.loads(run_row.plan_json),
				"budget": json.loads(run_row.budget_json),
				"report": json.loads(run_row.report_json) if run_row.report_json else None,
				"created_at": run_row.created_at,
				"updated_at": run_row.updated_at,
				"tasks": [
					{
						"task_id": t.task_id,
						"title": t.title,
						"specialist_role": t.specialist_role,
						"status": t.status,
						"dependencies": json.loads(t.dependencies_json),
						"selected_model_id": t.selected_model_id,
						"routing_reason": t.routing_reason,
						"result_summary": t.result_summary,
						"error_message": t.error_message,
						"retry_count": t.retry_count,
						"agent_id": t.agent_id,
						"agent_version": t.agent_version,
						"agent_source": t.agent_source,
						"agent_lifecycle": t.agent_lifecycle,
						"execution_mode": t.execution_mode,
						"worktree_path": t.worktree_path,
						"checkpoint_ref": t.checkpoint_ref,
						"tool_executions": json.loads(t.tool_executions_json) if t.tool_executions_json else [],
						"started_at": t.started_at,
						"completed_at": t.completed_at,
					}
					for t in task_rows
				],
			}

	async def save_tool_execution_record(self, evidence_dict: dict[str, Any]) -> None:
		safe_json = default_redactor.redact(json.dumps(evidence_dict))
		async with self.session_factory() as session:
			exec_id = str(evidence_dict["execution_id"])
			row = await session.get(ToolExecutionRecordRow, exec_id)
			if row is None:
				row = ToolExecutionRecordRow(
					execution_id=exec_id,
					call_id=str(evidence_dict.get("call_id", exec_id)),
					run_id=str(evidence_dict.get("run_id", "")),
					task_id=str(evidence_dict.get("task_id", "")),
					session_id=str(evidence_dict.get("session_id", "system")),
					specialist_id=str(evidence_dict.get("specialist_id", "")),
					tool_id=str(evidence_dict.get("tool_id", "")),
					tool_version=str(evidence_dict.get("tool_version", "1.0.0")),
					status=str(evidence_dict.get("status", "completed")),
					risk_level=str(evidence_dict.get("risk_level", "low")),
					approval_request_id=evidence_dict.get("approval_request_id"),
					evidence_json=safe_json,
					duration_ms=int(evidence_dict.get("duration_ms", 0)),
				)
				session.add(row)
			else:
				row.status = str(evidence_dict.get("status", row.status))
				row.approval_request_id = evidence_dict.get("approval_request_id", row.approval_request_id)
				row.evidence_json = safe_json
				row.duration_ms = int(evidence_dict.get("duration_ms", row.duration_ms))
			await session.commit()

	async def get_tool_execution_records(
		self,
		*,
		run_id: str | None = None,
		task_id: str | None = None,
		session_id: str | None = None,
	) -> list[dict[str, Any]]:
		async with self.session_factory() as session:
			stmt = select(ToolExecutionRecordRow).order_by(ToolExecutionRecordRow.created_at)
			if run_id:
				stmt = stmt.where(ToolExecutionRecordRow.run_id == run_id)
			if task_id:
				stmt = stmt.where(ToolExecutionRecordRow.task_id == task_id)
			if session_id:
				stmt = stmt.where(ToolExecutionRecordRow.session_id == session_id)
			rows = (await session.execute(stmt)).scalars().all()
			return [json.loads(r.evidence_json) for r in rows]

	async def record_audit_event(
		self,
		*,
		session_id: str,
		event_type: str,
		detail: str,
		severity: str = "info",
		run_id: str | None = None,
	) -> None:
		safe_detail = default_redactor.redact(detail)
		async with self.session_factory() as session:
			session.add(
				AuditEventRow(
					session_id=session_id,
					run_id=run_id,
					event_type=event_type,
					severity=severity,
					detail=safe_detail,
				)
			)
			await session.commit()

	async def get_audit_events(self, session_id: str | None = None) -> list[dict[str, Any]]:
		async with self.session_factory() as session:
			stmt = select(AuditEventRow).order_by(AuditEventRow.id)
			if session_id:
				stmt = stmt.where(AuditEventRow.session_id == session_id)
			rows = (await session.execute(stmt)).scalars().all()
			return [
				{
					"id": r.id,
					"session_id": r.session_id,
					"run_id": r.run_id,
					"event_type": r.event_type,
					"severity": r.severity,
					"detail": r.detail,
					"created_at": r.created_at,
				}
				for r in rows
			]
