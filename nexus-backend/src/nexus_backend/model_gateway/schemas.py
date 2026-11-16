"""Typed Pydantic v2 schemas for the NEXUS Model Gateway and HTTP/NDJSON API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderId = Literal["openai", "anthropic", "gemini"]
MetadataProvenance = Literal["live_api", "verified_overlay", "unknown"]
CostProvenance = Literal["verified_pricing", "unknown"]


class ToolDefinition(BaseModel):
	"""Provider-neutral function tool contract."""

	name: str
	description: str = ""
	parameters: dict[str, Any] = Field(default_factory=dict)
	strict: bool = False


class ToolCall(BaseModel):
	"""Normalized function invocation emitted by any provider adapter."""

	call_id: str
	name: str
	arguments_json: str = "{}"
	opaque_thought_signature: str | None = None


class StructuredOutputSpec(BaseModel):
	"""Strict JSON schema constraint for structured model output."""

	name: str = "nexus_structured_response"
	json_schema: dict[str, Any]
	strict: bool = True


class ChatMessage(BaseModel):
	"""Provider-neutral conversation turn passed to adapters."""

	role: Literal["system", "user", "assistant", "tool"]
	content: str = ""
	tool_calls: list[ToolCall] = Field(default_factory=list)
	tool_call_id: str | None = None
	tool_name: str | None = None
	opaque_state: dict[str, Any] | None = None


class ModelSummary(BaseModel):
	"""Sanitized model summary returned to Electron renderer UI."""

	model_id: str
	display_name: str
	context_window: int | None = None
	supports_tools: bool | None = None
	supports_structured_output: bool | None = None
	supports_reasoning: bool | None = None
	supports_vision: bool | None = None
	metadata_provenance: MetadataProvenance = "unknown"


class ModelDescriptor(ModelSummary):
	"""Internal gateway descriptor combining live discovery with capability/pricing metadata."""

	provider_id: ProviderId
	max_output_tokens: int | None = None
	supports_streaming: bool = True
	supports_image_generation: bool | None = None
	input_cost_per_1m: float | None = None
	output_cost_per_1m: float | None = None
	cached_input_cost_per_1m: float | None = None
	supported_generation_methods: list[str] = Field(default_factory=list)


class ModelRequirements(BaseModel):
	"""Capabilities and priorities required by a task when the router selects an eligible model."""

	require_streaming: bool = True
	require_tools: bool = False
	require_structured_output: bool = False
	require_reasoning: bool = False
	require_vision: bool = False
	require_image_generation: bool = False
	require_coding: bool = False
	estimated_input_tokens: int = 1024
	reasoning_effort: Literal["low", "medium", "high"] = "medium"
	task_complexity: Literal["simple", "moderate", "complex", "critical"] = "moderate"
	latency_priority: Literal["low", "balanced", "high"] = "balanced"
	cost_priority: Literal["low", "balanced", "high"] = "balanced"


class RateLimitSnapshot(BaseModel):
	"""Rate-limit state parsed from provider headers or estimated locally."""

	provider_id: ProviderId
	model_id: str | None = None
	remaining_requests: int | None = None
	limit_requests: int | None = None
	remaining_tokens: int | None = None
	limit_tokens: int | None = None
	reset_at_ms: int | None = None
	cooldown_until_ms: int | None = None


class UsageMetrics(BaseModel):
	"""Token and estimated USD cost accounting for one completion call."""

	model_id: str
	input_tokens: int = 0
	output_tokens: int = 0
	cached_input_tokens: int = 0
	reasoning_tokens: int = 0
	total_tokens: int = 0
	estimated_cost_usd: float | None = None
	cost_provenance: CostProvenance = "unknown"
	latency_ms: int = 0


class SessionUsageSummary(BaseModel):
	"""Cumulative token and estimated cost totals across a session."""

	total_requests: int = 0
	total_input_tokens: int = 0
	total_output_tokens: int = 0
	total_tokens: int = 0
	total_estimated_cost_usd: float = 0.0
	has_unpriced_calls: bool = False


class ProviderConnectionStatus(BaseModel):
	"""Public status for one provider exposed to desktop IPC/UI (zero secrets)."""

	provider_id: ProviderId
	connected: bool = False
	validated: bool = False
	masked_hint: str | None = None
	discovered_model_count: int = 0
	models: list[ModelSummary] = Field(default_factory=list)
	last_validated_at: int | None = None
	last_error: str | None = None


class SelectedModelDecision(BaseModel):
	"""Routing decision emitted by ModelRouter."""

	model: ModelDescriptor
	reason: str


class GatewayChatRequest(BaseModel):
	"""Payload accepted by POST /v1/chat/stream."""

	request_id: str
	session_id: str
	provider_id: ProviderId
	prompt: str
	history: list[ChatMessage] = Field(default_factory=list)
	tools: list[ToolDefinition] = Field(default_factory=list)
	structured_output: StructuredOutputSpec | None = None
	requirements: ModelRequirements = Field(default_factory=ModelRequirements)
	max_output_tokens: int = 4096
	workspace_root: str | None = None
	context_paths: list[str] = Field(default_factory=list)


class ConnectProviderRequest(BaseModel):
	"""Payload accepted by POST /v1/providers/{provider_id}/connect and /hydrate."""

	api_key: str
	validate_live: bool = True


class StreamEvent(BaseModel):
	"""Normalized NDJSON event streamed from FastAPI to Electron Main IPC."""

	type: Literal[
		"routing",
		"master_plan",
		"task_update",
		"trace_step",
		"thinking_delta",
		"text_delta",
		"tool_call",
		"structured_output",
		"usage",
		"done",
		"canceled",
		"error",
	]
	request_id: str
	session_id: str
	provider_id: ProviderId
	model_id: str | None = None
	delta: str | None = None
	step_id: str | None = None
	step_label: str | None = None
	step_status: Literal["completed", "running", "blocked", "pending", "failed", "canceled"] | None = None
	step_detail: str | None = None
	tool_call: ToolCall | None = None
	structured_output_json: str | None = None
	usage: UsageMetrics | None = None
	master_plan: dict[str, Any] | None = None
	task_update: dict[str, Any] | None = None
	error_code: str | None = None
	error_message: str | None = None
	retryable: bool = False
	opaque_state: dict[str, Any] | None = None
