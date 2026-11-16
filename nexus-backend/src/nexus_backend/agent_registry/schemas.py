"""Typed Pydantic v2 contracts for Specialist Agents and Phase 4 Dynamic Agent Factory readiness."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SpecialistRole = Literal[
	"software_architect",
	"frontend",
	"backend",
	"database",
	"ui_ux",
	"research",
	"image_generation",
	"qa",
	"testing",
	"debugging",
	"security",
	"devops",
	"documentation",
	"code_review",
]

AgentLifecycleState = Literal["builtin", "permanent", "temporary"]
AgentStatus = Literal["draft", "active", "deprecated", "retired"]


class SpecialistCapabilityRequirements(BaseModel):
	"""Provider-neutral model capabilities required by a specialist role."""

	reasoning_tier: Literal["none", "low", "medium", "high"] = "medium"
	requires_tools: bool = False
	requires_structured_output: bool = False
	requires_vision: bool = False
	requires_image_generation: bool = False
	requires_coding: bool = True
	min_context_window: int = 32_000
	latency_priority: Literal["low", "balanced", "high"] = "balanced"
	cost_priority: Literal["low", "balanced", "high"] = "balanced"


class ToolPermissionScope(BaseModel):
	"""Explicit least-privilege tool, filesystem, and approval scope for a specialist."""

	allowed_tools: list[str] = Field(default_factory=list)
	read_globs: list[str] = Field(default_factory=lambda: ["**/*"])
	write_globs: list[str] = Field(default_factory=list)
	allow_terminal: bool = False
	allow_network: bool = False
	requires_explicit_approval: bool = False


class AgentSpecification(BaseModel):
	"""Provider-independent specialist definition contract prepared for Phase 4 Dynamic Agent Factory."""

	agent_id: str
	slug: str
	version: str = "1.0.0"
	role: SpecialistRole
	display_name: str
	description: str
	system_prompt_template: str
	lifecycle: AgentLifecycleState = "builtin"
	status: AgentStatus = "active"
	capability_requirements: SpecialistCapabilityRequirements = Field(
		default_factory=SpecialistCapabilityRequirements
	)
	tool_permissions: ToolPermissionScope = Field(default_factory=ToolPermissionScope)
	input_schema: dict[str, Any] = Field(
		default_factory=lambda: {
			"type": "object",
			"properties": {"objective": {"type": "string"}, "context": {"type": "string"}},
			"required": ["objective"],
		}
	)
	output_schema: dict[str, Any] = Field(
		default_factory=lambda: {
			"type": "object",
			"properties": {"summary": {"type": "string"}, "artifacts": {"type": "array"}},
			"required": ["summary"],
		}
	)
	validation_criteria: list[str] = Field(default_factory=list)
	max_turns: int = 8
	timeout_sec: float = 60.0
	max_tokens_budget: int = 16_384
	max_retries: int = 1
	runtime_implemented: bool = False


class AgentValidationResult(BaseModel):
	"""Outcome of the 5-stage specialist specification validation pipeline."""

	valid: bool
	errors: list[str] = Field(default_factory=list)
	eligible_model_ids: list[str] = Field(default_factory=list)


class TaskAssignmentInput(BaseModel):
	"""Structured task assignment prepared by the Master Agent for a specialist."""

	run_id: str
	task_id: str
	title: str
	objective: str
	specialist_spec: AgentSpecification
	provider_id: Literal["openai", "anthropic", "gemini"]
	selected_model_id: str
	routing_reason: str
	dependency_summaries: dict[str, str] = Field(default_factory=dict)
	bounded_context: str = ""
	acceptance_criteria: list[str] = Field(default_factory=list)


class TaskExecutionOutput(BaseModel):
	"""Result returned by a specialist executor (or Phase 3 contract stub / test mock)."""

	task_id: str
	specialist_slug: str
	role: SpecialistRole
	selected_model_id: str
	status: Literal[
		"completed",
		"awaiting_specialist_runtime",
		"awaiting_approval",
		"failed",
		"canceled",
	]
	summary: str
	artifacts: list[str] = Field(default_factory=list)
	verification_passed: bool = False
	runtime_implemented: bool = False
	is_mock_execution: bool = False
	error_message: str | None = None
