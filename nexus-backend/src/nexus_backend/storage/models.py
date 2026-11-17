"""SQLAlchemy ORM models storing non-secret NEXUS provider, model, session, and usage state."""

from __future__ import annotations

import time
from typing import Optional

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now_ms() -> int:
	return int(time.time() * 1000)


class Base(AsyncAttrs, DeclarativeBase):
	"""Base class for all NEXUS SQLite ORM models."""


class ProviderStateRow(Base):
	"""Tracks non-secret provider connection state (raw API keys are never persisted here)."""

	__tablename__ = "provider_states"

	provider_id: Mapped[str] = mapped_column(String(32), primary_key=True)
	connected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
	validated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
	masked_hint: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
	last_validated_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
	last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	rate_limit_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class DiscoveredModelRow(Base):
	"""Stores discovered provider models and verified capability/pricing metadata."""

	__tablename__ = "discovered_models"
	__table_args__ = (UniqueConstraint("provider_id", "model_id", name="uq_provider_model"),)

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	provider_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
	model_id: Mapped[str] = mapped_column(String(128), nullable=False)
	display_name: Mapped[str] = mapped_column(String(160), nullable=False)
	context_window: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
	max_output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
	supports_streaming: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
	supports_tools: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
	supports_structured_output: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
	supports_reasoning: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
	supports_vision: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
	supports_image_generation: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
	input_cost_per_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
	output_cost_per_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
	cached_input_cost_per_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
	metadata_provenance: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
	discovered_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class ChatSessionRow(Base):
	"""Persisted chat session metadata."""

	__tablename__ = "chat_sessions"

	session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	title: Mapped[str] = mapped_column(String(200), default="New Conversation", nullable=False)
	active_provider: Mapped[str] = mapped_column(String(32), default="openai", nullable=False)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)
	updated_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class ChatTurnRow(Base):
	"""Persisted conversation turns with auto-routed model metadata and opaque continuation state."""

	__tablename__ = "chat_turns"

	turn_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	session_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("chat_sessions.session_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	role: Mapped[str] = mapped_column(String(24), nullable=False)
	provider_id: Mapped[str] = mapped_column(String(32), nullable=False)
	model_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
	content: Mapped[str] = mapped_column(Text, default="", nullable=False)
	thinking_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	tool_calls_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	structured_output_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	opaque_state_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	master_plan_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	context_paths_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	usage_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	status: Mapped[str] = mapped_column(String(24), default="completed", nullable=False)
	trace_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class UsageRecordRow(Base):
	"""Token usage and estimated API cost records per inference request."""

	__tablename__ = "usage_records"

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	session_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("chat_sessions.session_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	turn_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	provider_id: Mapped[str] = mapped_column(String(32), nullable=False)
	model_id: Mapped[str] = mapped_column(String(128), nullable=False)
	input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	estimated_cost_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
	cost_provenance: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
	latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class OrchestrationRunRow(Base):
	"""Persisted Master Agent orchestration run state and structured plan."""

	__tablename__ = "orchestration_runs"

	run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	provider_id: Mapped[str] = mapped_column(String(32), nullable=False)
	user_prompt: Mapped[str] = mapped_column(Text, nullable=False)
	intent: Mapped[str] = mapped_column(String(48), nullable=False)
	complexity_tier: Mapped[str] = mapped_column(String(32), nullable=False)
	status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
	plan_json: Mapped[str] = mapped_column(Text, nullable=False)
	report_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	budget_json: Mapped[str] = mapped_column(Text, nullable=False)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)
	updated_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class OrchestrationTaskRow(Base):
	"""Persisted DAG task lifecycle node within an orchestration run."""

	__tablename__ = "orchestration_tasks"
	__table_args__ = (UniqueConstraint("run_id", "task_id", name="uq_run_task_id"),)

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	run_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("orchestration_runs.run_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	task_id: Mapped[str] = mapped_column(String(64), nullable=False)
	title: Mapped[str] = mapped_column(String(200), nullable=False)
	specialist_role: Mapped[str] = mapped_column(String(48), nullable=False)
	status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
	dependencies_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
	selected_model_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
	routing_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	result_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	agent_id: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
	agent_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
	agent_source: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
	agent_lifecycle: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
	execution_mode: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
	worktree_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
	checkpoint_ref: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
	tool_executions_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	started_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
	completed_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class RegisteredAgentRow(Base):
	"""Persisted versioned immutable specialist definition in the SQLite Agent Registry."""

	__tablename__ = "registered_agents"
	__table_args__ = (UniqueConstraint("slug", "version", name="uq_agent_slug_version"),)

	agent_id: Mapped[str] = mapped_column(String(96), primary_key=True)
	slug: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	version: Mapped[str] = mapped_column(String(32), nullable=False)
	role: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
	display_name: Mapped[str] = mapped_column(String(160), nullable=False)
	description: Mapped[str] = mapped_column(Text, nullable=False)
	domain_tags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
	lifecycle: Mapped[str] = mapped_column(String(24), default="builtin", nullable=False)
	status: Mapped[str] = mapped_column(String(24), default="active", index=True, nullable=False)
	provenance: Mapped[str] = mapped_column(String(48), default="builtin_catalog", nullable=False)
	content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
	spec_json: Mapped[str] = mapped_column(Text, nullable=False)
	created_by_run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
	reuse_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)
	updated_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class AgentValidationLogRow(Base):
	"""Persisted validation history entry for every specialist registration attempt."""

	__tablename__ = "agent_validation_logs"

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	agent_id: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
	slug: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	version: Mapped[str] = mapped_column(String(32), nullable=False)
	valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
	errors_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
	provenance: Mapped[str] = mapped_column(String(48), nullable=False)
	run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class AuditEventRow(Base):
	"""Persisted security and policy audit log event."""

	__tablename__ = "security_audit_events"

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	run_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
	event_type: Mapped[str] = mapped_column(String(64), nullable=False)
	severity: Mapped[str] = mapped_column(String(24), default="info", nullable=False)
	detail: Mapped[str] = mapped_column(Text, nullable=False)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class ToolExecutionRecordRow(Base):
	"""Persisted structured tool execution evidence record for Phase 5 autonomous operations."""

	__tablename__ = "tool_execution_records"

	execution_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	call_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	run_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	task_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	specialist_id: Mapped[str] = mapped_column(String(96), nullable=False)
	tool_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	tool_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
	status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
	risk_level: Mapped[str] = mapped_column(String(24), default="low", nullable=False)
	approval_request_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
	evidence_json: Mapped[str] = mapped_column(Text, nullable=False)
	duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class ApprovalRequestRow(Base):
	"""Persisted human approval request scoped to an exact tool/command/patch fingerprint."""

	__tablename__ = "approval_requests"

	approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	run_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	task_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	specialist_id: Mapped[str] = mapped_column(String(96), nullable=False)
	specialist_display_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
	tool_id: Mapped[str] = mapped_column(String(64), nullable=False)
	requested_action: Mapped[str] = mapped_column(Text, nullable=False)
	target_resources_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
	exact_command_or_change: Mapped[str] = mapped_column(Text, default="", nullable=False)
	risk_level: Mapped[str] = mapped_column(String(24), default="high", nullable=False)
	expected_impact: Mapped[str] = mapped_column(Text, default="", nullable=False)
	action_fingerprint: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	status: Mapped[str] = mapped_column(String(24), default="pending", index=True, nullable=False)
	decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)
	resolved_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class IndexedWorkspaceRow(Base):
	"""Persisted metadata and index versioning for each indexed workspace folder."""

	__tablename__ = "indexed_workspaces"

	workspace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	workspace_root: Mapped[str] = mapped_column(String(512), unique=True, index=True, nullable=False)
	index_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
	status: Mapped[str] = mapped_column(String(24), default="idle", nullable=False)
	total_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	total_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	total_symbols: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	git_head_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
	last_indexed_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
	last_duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class IndexedFileRow(Base):
	"""Persisted file metadata and SHA-256 content hash for incremental workspace indexing."""

	__tablename__ = "indexed_files"
	__table_args__ = (UniqueConstraint("workspace_id", "rel_path", name="uq_ws_file_path"),)

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	workspace_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("indexed_workspaces.workspace_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	rel_path: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
	content_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	mtime_ns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	language: Mapped[str] = mapped_column(String(32), default="other", nullable=False)
	language_support_level: Mapped[str] = mapped_column(String(48), default="text_chunk_only", nullable=False)
	indexed_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)


class IndexedChunkRow(Base):
	"""Persisted bounded source code chunks mirrored into SQLite FTS5 for hybrid retrieval."""

	__tablename__ = "indexed_chunks"

	chunk_id: Mapped[str] = mapped_column(String(96), primary_key=True)
	workspace_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("indexed_workspaces.workspace_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	rel_path: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
	chunk_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	start_line: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
	end_line: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
	symbol_context: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
	content: Mapped[str] = mapped_column(Text, nullable=False)
	token_estimate: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
	content_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class IndexedSymbolRow(Base):
	"""Persisted symbol definitions (classes, functions, methods, interfaces, types) per file."""

	__tablename__ = "indexed_symbols"

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	workspace_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("indexed_workspaces.workspace_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	rel_path: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
	name: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
	qualified_name: Mapped[str] = mapped_column(String(256), index=True, nullable=False)
	kind: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
	line: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
	end_line: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
	signature: Mapped[str] = mapped_column(Text, nullable=False)
	docstring: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class IndexedDependencyRow(Base):
	"""Persisted file-level import and dependency edges for dependency-aware context retrieval."""

	__tablename__ = "indexed_dependencies"

	id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
	workspace_id: Mapped[str] = mapped_column(
		String(64),
		ForeignKey("indexed_workspaces.workspace_id", ondelete="CASCADE"),
		index=True,
		nullable=False,
	)
	source_path: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
	imported_module: Mapped[str] = mapped_column(String(256), nullable=False)
	resolved_target_path: Mapped[Optional[str]] = mapped_column(String(512), index=True, nullable=True)
	import_kind: Mapped[str] = mapped_column(String(32), default="import", nullable=False)


class ProjectMemoryRow(Base):
	"""Scoped, provenance-tracked persistent project memory record with file-hash invalidation."""

	__tablename__ = "project_memories"

	memory_id: Mapped[str] = mapped_column(String(64), primary_key=True)
	workspace_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
	workspace_root: Mapped[str] = mapped_column(String(512), nullable=False)
	category: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
	title: Mapped[str] = mapped_column(String(256), nullable=False)
	content: Mapped[str] = mapped_column(Text, nullable=False)
	summary_type: Mapped[str] = mapped_column(String(32), default="verified_fact", nullable=False)
	confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
	verification_status: Mapped[str] = mapped_column(String(24), default="verified", index=True, nullable=False)
	source_provenance: Mapped[str] = mapped_column(String(128), nullable=False)
	related_files_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
	source_file_hashes_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
	invalidation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
	expires_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
	created_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)
	updated_at: Mapped[int] = mapped_column(Integer, default=_now_ms, nullable=False)
