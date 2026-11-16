"""Async SQLAlchemy engine setup (SQLite WAL mode) and repository operations."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from sqlalchemy import delete, event, select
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
from .models import Base, ChatSessionRow, ChatTurnRow, DiscoveredModelRow, ProviderStateRow, UsageRecordRow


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
			await self._seed_provider_rows(conn)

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

	async def ensure_session(self, session_id: str, active_provider: ProviderId) -> None:
		now_ms = int(time.time() * 1000)
		async with self.session_factory() as session:
			row = await session.get(ChatSessionRow, session_id)
			if row is None:
				session.add(
					ChatSessionRow(
						session_id=session_id,
						active_provider=active_provider,
						created_at=now_ms,
						updated_at=now_ms,
					)
				)
			else:
				row.active_provider = active_provider
				row.updated_at = now_ms
			await session.commit()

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
			return [
				{
					"turn_id": r.turn_id,
					"role": r.role,
					"provider_id": r.provider_id,
					"model_id": r.model_id,
					"content": r.content,
					"thinking_summary": r.thinking_summary,
					"tool_calls": json.loads(r.tool_calls_json) if r.tool_calls_json else [],
					"structured_output_json": r.structured_output_json,
					"status": r.status,
					"trace": json.loads(r.trace_json) if r.trace_json else [],
					"created_at": r.created_at,
				}
				for r in rows
			]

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
			await session.execute(delete(UsageRecordRow).where(UsageRecordRow.session_id == session_id))
			await session.execute(delete(ChatTurnRow).where(ChatTurnRow.session_id == session_id))
			await session.execute(delete(ChatSessionRow).where(ChatSessionRow.session_id == session_id))
			await session.commit()
