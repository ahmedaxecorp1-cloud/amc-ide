"""Automatic capability-based model selection locked strictly to the user-selected provider."""

from __future__ import annotations

from .errors import NoEligibleModelError
from .rate_limiter import RateLimitTracker
from .schemas import ModelDescriptor, ModelRequirements, ProviderId, SelectedModelDecision

# Excludes non-chat/embedding/TTS/moderation endpoints when routing text/agentic completions.
_EXCLUDED_SUBSTRINGS = (
	"embedding",
	"whisper",
	"tts",
	"dall-e",
	"moderation",
	"transcribe",
	"realtime",
	"babbage",
	"davinci",
	"imagen",
)


def is_text_chat_candidate(model: ModelDescriptor) -> bool:
	lower_id = model.model_id.lower()
	if any(marker in lower_id for marker in _EXCLUDED_SUBSTRINGS):
		return False
	if model.provider_id == "gemini" and model.supported_generation_methods:
		return "generateContent" in model.supported_generation_methods
	return True


class ModelRouter:
	"""Selects the best eligible model within the selected provider without manual picking."""

	def __init__(self, rate_limiter: RateLimitTracker) -> None:
		self._rate_limiter = rate_limiter

	def select_model(
		self,
		*,
		provider_id: ProviderId,
		candidates: list[ModelDescriptor],
		requirements: ModelRequirements,
		exclude_model_ids: set[str] | None = None,
	) -> SelectedModelDecision:
		excluded = exclude_model_ids or set()
		if requirements.require_image_generation:
			same_provider = [
				m
				for m in candidates
				if m.provider_id == provider_id
				and m.model_id not in excluded
				and m.supports_image_generation is True
			]
			if not same_provider:
				raise NoEligibleModelError(
					provider_id,
					"no discovered model in this provider has verified image generation capability",
				)
		else:
			same_provider = [
				m
				for m in candidates
				if m.provider_id == provider_id and m.model_id not in excluded and is_text_chat_candidate(m)
			]
			if not same_provider:
				raise NoEligibleModelError(provider_id, "no chat-capable models discovered yet")

		eligible: list[ModelDescriptor] = []
		for model in same_provider:
			if requirements.require_streaming and not model.supports_streaming:
				continue
			if requirements.require_tools and model.supports_tools is False:
				continue
			if requirements.require_structured_output and model.supports_structured_output is False:
				continue
			if requirements.require_reasoning and model.supports_reasoning is False:
				continue
			if requirements.require_vision and model.supports_vision is False:
				continue
			if requirements.require_image_generation and model.supports_image_generation is not True:
				continue
			if model.context_window is not None and model.context_window < int(requirements.estimated_input_tokens * 1.25):
				continue
			eligible.append(model)

		if not eligible:
			raise NoEligibleModelError(provider_id, "discovered models do not satisfy required capabilities")

		non_throttled = [m for m in eligible if not self._rate_limiter.is_in_cooldown(provider_id, m.model_id)]
		pool = non_throttled if non_throttled else eligible

		ranked = sorted(
			pool,
			key=lambda m: self._score_candidate(m, requirements),
			reverse=True,
		)
		chosen = ranked[0]
		provenance_note = (
			f"verified metadata ({chosen.metadata_provenance})"
			if chosen.metadata_provenance != "unknown"
			else "discovered live id (capabilities unknown)"
		)
		return SelectedModelDecision(
			model=chosen,
			reason=(
				f"Auto-selected {chosen.model_id} for {provider_id} "
				f"[complexity={requirements.task_complexity}, {provenance_note}]."
			),
		)

	def _score_candidate(self, model: ModelDescriptor, req: ModelRequirements) -> tuple[int, int, float, int]:
		verified_rank = (
			2
			if model.metadata_provenance == "live_api"
			else (1 if model.metadata_provenance == "verified_overlay" else 0)
		)
		tool_match = 1 if (req.require_tools and model.supports_tools is True) else 0
		reasoning_match = 1 if (req.require_reasoning and model.supports_reasoning is True) else 0
		structured_match = 1 if (req.require_structured_output and model.supports_structured_output is True) else 0

		lower_id = model.model_id.lower()
		is_fast_compact = any(tag in lower_id for tag in ("haiku", "mini", "nano", "lite", "flash"))
		is_frontier_heavy = any(
			tag in lower_id for tag in ("opus", "sonnet-4", "gpt-5", "o3", "gemini-2.5-pro", "gemini-3")
		) and not any(tag in lower_id for tag in ("mini", "nano", "lite"))

		tier_score = 0
		if any(tag in lower_id for tag in ("gpt-5", "claude-sonnet-4", "gemini-2.5-pro", "gemini-2.5-flash")):
			tier_score += 20
		elif any(tag in lower_id for tag in ("gpt-4.1", "gpt-4o", "claude-3-7-sonnet", "claude-opus-4", "o4-mini", "o3")):
			tier_score += 14
		elif is_fast_compact:
			tier_score += 8

		if req.task_complexity in ("complex", "critical") or req.reasoning_effort == "high":
			if is_frontier_heavy:
				tier_score += 18
			if model.supports_reasoning is True:
				tier_score += 8
		elif req.task_complexity == "simple" or req.latency_priority == "high" or req.cost_priority == "high":
			if is_fast_compact:
				tier_score += 16

		snap = self._rate_limiter.get_snapshot(model.provider_id, model.model_id)
		if snap and snap.remaining_requests is not None and snap.remaining_requests <= 2:
			tier_score -= 10

		cost_weight = 2.5 if req.cost_priority == "high" else (0.2 if req.task_complexity in ("complex", "critical") else 1.0)
		cost_score = -((model.input_cost_per_1m or 5.0) * cost_weight)
		ctx_score = min(model.context_window or 0, 2_000_000)
		return (
			verified_rank,
			tier_score + tool_match * 4 + reasoning_match * 4 + structured_match * 3,
			cost_score,
			ctx_score,
		)
