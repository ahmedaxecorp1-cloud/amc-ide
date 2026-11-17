"""Typed Pydantic v2 contracts for the Phase 5 Tool Registry and Structured Execution Evidence."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field

ToolRiskLevel = Literal["low", "medium", "high", "critical"]
ToolWorkspaceScope = Literal[
	"read_only",
	"write_scoped",
	"worktree_isolated",
	"terminal_scoped",
	"browser_scoped",
]
ToolExecutionStatus = Literal[
	"completed",
	"failed",
	"denied",
	"awaiting_approval",
	"rejected",
	"timed_out",
	"canceled",
]


class ToolSchemaValidationError(ValueError):
	"""Raised when tool call arguments fail JSON Schema / type validation."""


class ToolPermissionDeniedError(PermissionError):
	"""Raised when a specialist or path violates tool permission or workspace scope policy."""


class PatchConflictError(ValueError):
	"""Raised when a proposed patch cannot be applied cleanly or would clobber unrelated user changes."""


class ToolDefinition(BaseModel):
	"""Typed descriptor for a permission-controlled NEXUS tool."""

	tool_id: str
	version: str = "1.0.0"
	display_name: str
	description: str
	input_schema: dict[str, Any]
	output_schema: dict[str, Any]
	required_capabilities: list[str] = Field(default_factory=list)
	workspace_scope: ToolWorkspaceScope = "read_only"
	risk_level: ToolRiskLevel = "low"
	requires_approval_by_default: bool = False
	timeout_sec: float = 30.0
	max_output_bytes: int = 65_536
	supports_cancellation: bool = True


class ToolCallRequest(BaseModel):
	"""Validated tool execution request submitted by a specialist or orchestrator."""

	call_id: str
	run_id: str
	task_id: str
	session_id: str = "system"
	specialist_id: str
	specialist_display_name: str = ""
	tool_id: str
	arguments: dict[str, Any] = Field(default_factory=dict)
	workspace_root: str
	worktree_path: str | None = None
	approval_id: str | None = None


class TestExecutionSummary(BaseModel):
	"""Verified outcome of a real test runner invocation."""

	framework: str = "pytest"
	command: str
	passed: bool
	exit_code: int
	passed_count: int = 0
	failed_count: int = 0
	skipped_count: int = 0
	failed_tests: list[str] = Field(default_factory=list)
	failure_diagnostics: str = ""


class ToolExecutionEvidence(BaseModel):
	"""Structured, secret-redacted evidence produced by a tool invocation."""

	execution_id: str
	call_id: str
	run_id: str
	task_id: str
	session_id: str = "system"
	specialist_id: str
	tool_id: str
	tool_version: str = "1.0.0"
	arguments_redacted: dict[str, Any] = Field(default_factory=dict)
	workspace_root: str = ""
	worktree_path: str | None = None
	status: ToolExecutionStatus
	risk_level: ToolRiskLevel = "low"
	approval_request_id: str | None = None
	summary: str
	output_data: dict[str, Any] = Field(default_factory=dict)
	stdout: str = ""
	stderr: str = ""
	exit_code: int | None = None
	diff_preview: str = ""
	modified_files: list[str] = Field(default_factory=list)
	checkpoint_ref: str | None = None
	diagnostics: list[dict[str, Any]] = Field(default_factory=list)
	test_summary: TestExecutionSummary | None = None
	error_message: str | None = None
	is_real_execution: bool = True
	duration_ms: int = 0
	started_at_ms: int = Field(default_factory=lambda: int(time.time() * 1000))
	completed_at_ms: int = Field(default_factory=lambda: int(time.time() * 1000))
