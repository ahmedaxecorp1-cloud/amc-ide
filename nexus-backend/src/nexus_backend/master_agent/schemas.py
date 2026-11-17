"""Typed Pydantic v2 schemas for Master Agent analysis, structured plans, and verification reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..agent_registry.schemas import SpecialistRole
from ..context.retriever import WorkspaceContextBundle
from ..model_gateway.schemas import ProviderId
from ..orchestrator.dag import TaskNode
from ..security.policy import ExecutionBudget

RequestIntent = Literal[
	"qa_explanation",
	"code_implementation",
	"bug_investigation",
	"refactoring",
	"architecture_design",
	"testing_qa",
	"security_audit",
	"documentation",
	"devops_workflow",
	"image_generation",
]

ComplexityTier = Literal[
	"tier_0_direct",
	"tier_1_single",
	"tier_2_multi_dag",
	"tier_3_critical",
]


class RequestAnalysis(BaseModel):
	"""Structured output of Master Agent natural-language request understanding and triage."""

	intent: RequestIntent
	complexity_tier: ComplexityTier
	desired_outcome: str
	acceptance_criteria: list[str] = Field(default_factory=list)
	required_capabilities: list[str] = Field(default_factory=list)
	recommended_specialists: list[SpecialistRole] = Field(default_factory=list)
	requires_approval: bool = False
	approval_reasons: list[str] = Field(default_factory=list)
	prompt_injection_detected: bool = False
	prompt_injection_reasons: list[str] = Field(default_factory=list)


class MasterExecutionPlan(BaseModel):
	"""Validated dependency DAG plan produced by the Master Agent before task dispatch."""

	run_id: str
	session_id: str
	provider_id: ProviderId
	user_prompt: str
	workspace_root: str | None = None
	analysis: RequestAnalysis
	tasks: list[TaskNode] = Field(default_factory=list)
	parallel_layers: list[list[str]] = Field(default_factory=list)
	context_bundle: WorkspaceContextBundle = Field(default_factory=WorkspaceContextBundle)
	budget: ExecutionBudget = Field(default_factory=ExecutionBudget)


class VerificationOutcome(BaseModel):
	"""Evaluation of DAG task outcomes against the request's acceptance criteria."""

	passed: bool
	status: Literal[
		"verified_completed",
		"staged_awaiting_phase4_runtime",
		"paused_approval_gate",
		"failed_verification",
		"canceled",
	]
	criteria_results: list[dict[str, Any]] = Field(default_factory=list)
	summary: str


class ConsolidatedExecutionReport(BaseModel):
	"""Final truthful report produced by the Master Agent after coordinating an execution run."""

	run_id: str
	session_id: str
	provider_id: ProviderId
	primary_model_id: str | None = None
	analysis: RequestAnalysis
	tasks: list[TaskNode] = Field(default_factory=list)
	verification: VerificationOutcome
	markdown_report: str
	status: str
