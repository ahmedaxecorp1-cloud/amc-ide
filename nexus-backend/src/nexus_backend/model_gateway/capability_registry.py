"""Capability-aware model metadata enrichment and truthful cost computation."""

from __future__ import annotations

from dataclasses import dataclass

from .schemas import ModelDescriptor, ProviderId, UsageMetrics


@dataclass(frozen=True, slots=True)
class CapabilityOverlaySpec:
	"""Published reference attributes for known official model prefixes."""

	prefix: str
	provider_id: ProviderId
	context_window: int
	max_output_tokens: int
	supports_tools: bool
	supports_structured_output: bool
	supports_reasoning: bool
	supports_vision: bool
	supports_image_generation: bool
	input_cost_per_1m: float | None = None
	output_cost_per_1m: float | None = None
	cached_input_cost_per_1m: float | None = None


# Prefix catalog ordered cleanly; unmatched live models retain unknown/None attributes cleanly.
_CAPABILITY_OVERLAYS: tuple[CapabilityOverlaySpec, ...] = (
	# OpenAI
	CapabilityOverlaySpec("gpt-5-mini", "openai", 400_000, 128_000, True, True, True, True, False, 0.25, 2.00, 0.025),
	CapabilityOverlaySpec("gpt-5-nano", "openai", 400_000, 128_000, True, True, True, True, False, 0.05, 0.40, 0.005),
	CapabilityOverlaySpec("gpt-5", "openai", 400_000, 128_000, True, True, True, True, False, 1.25, 10.00, 0.125),
	CapabilityOverlaySpec("gpt-4.1-mini", "openai", 1_047_576, 32_768, True, True, False, True, False, 0.40, 1.60, 0.10),
	CapabilityOverlaySpec("gpt-4.1-nano", "openai", 1_047_576, 32_768, True, True, False, True, False, 0.10, 0.40, 0.025),
	CapabilityOverlaySpec("gpt-4.1", "openai", 1_047_576, 32_768, True, True, False, True, False, 2.00, 8.00, 0.50),
	CapabilityOverlaySpec("gpt-4o-mini", "openai", 128_000, 16_384, True, True, False, True, False, 0.15, 0.60, 0.075),
	CapabilityOverlaySpec("gpt-4o", "openai", 128_000, 16_384, True, True, False, True, False, 2.50, 10.00, 1.25),
	CapabilityOverlaySpec("o4-mini", "openai", 200_000, 100_000, True, True, True, True, False, 1.10, 4.40, 0.275),
	CapabilityOverlaySpec("o3-mini", "openai", 200_000, 100_000, True, True, True, False, False, 1.10, 4.40, 0.55),
	CapabilityOverlaySpec("o3", "openai", 200_000, 100_000, True, True, True, True, False, 2.00, 8.00, 0.50),
	# Anthropic Claude
	CapabilityOverlaySpec("claude-opus-4", "anthropic", 200_000, 32_000, True, True, True, True, False, 15.00, 75.00, 1.50),
	CapabilityOverlaySpec("claude-sonnet-4", "anthropic", 200_000, 64_000, True, True, True, True, False, 3.00, 15.00, 0.30),
	CapabilityOverlaySpec("claude-haiku-4", "anthropic", 200_000, 64_000, True, True, True, True, False, 1.00, 5.00, 0.10),
	CapabilityOverlaySpec("claude-3-7-sonnet", "anthropic", 200_000, 64_000, True, True, True, True, False, 3.00, 15.00, 0.30),
	CapabilityOverlaySpec("claude-3-5-sonnet", "anthropic", 200_000, 8_192, True, True, False, True, False, 3.00, 15.00, 0.30),
	CapabilityOverlaySpec("claude-3-5-haiku", "anthropic", 200_000, 8_192, True, False, False, True, False, 0.80, 4.00, 0.08),
	# Google Gemini
	CapabilityOverlaySpec("gemini-2.5-pro", "gemini", 1_048_576, 65_536, True, True, True, True, False, 1.25, 10.00, 0.3125),
	CapabilityOverlaySpec("gemini-2.5-flash-lite", "gemini", 1_048_576, 65_536, True, True, True, True, False, 0.10, 0.40, 0.025),
	CapabilityOverlaySpec("gemini-2.5-flash", "gemini", 1_048_576, 65_536, True, True, True, True, False, 0.30, 2.50, 0.075),
	CapabilityOverlaySpec("gemini-2.0-flash", "gemini", 1_048_576, 8_192, True, True, False, True, False, 0.10, 0.40, 0.025),
	CapabilityOverlaySpec("gemini-3", "gemini", 1_048_576, 65_536, True, True, True, True, False, None, None, None),
)


class CapabilityRegistry:
	"""Merges live discovered models with curated capability overlays without inventing missing data."""

	def match_overlay(self, provider_id: ProviderId, model_id: str) -> CapabilityOverlaySpec | None:
		normalized = model_id.strip().lower()
		if normalized.startswith("models/"):
			normalized = normalized.removeprefix("models/")
		best: CapabilityOverlaySpec | None = None
		for spec in _CAPABILITY_OVERLAYS:
			if spec.provider_id != provider_id:
				continue
			if normalized.startswith(spec.prefix):
				if best is None or len(spec.prefix) > len(best.prefix):
					best = spec
		return best

	def enrich_model(
		self,
		*,
		provider_id: ProviderId,
		model_id: str,
		display_name: str | None = None,
		live_context_window: int | None = None,
		live_max_output_tokens: int | None = None,
		live_supports_reasoning: bool | None = None,
		supported_generation_methods: list[str] | None = None,
	) -> ModelDescriptor:
		overlay = self.match_overlay(provider_id, model_id)
		methods = list(supported_generation_methods or [])
		has_live_metrics = live_context_window is not None or live_max_output_tokens is not None

		if overlay is not None:
			provenance = "live_api" if has_live_metrics else "verified_overlay"
			return ModelDescriptor(
				provider_id=provider_id,
				model_id=model_id,
				display_name=display_name or model_id,
				context_window=live_context_window if live_context_window is not None else overlay.context_window,
				max_output_tokens=live_max_output_tokens if live_max_output_tokens is not None else overlay.max_output_tokens,
				supports_streaming=True,
				supports_tools=overlay.supports_tools,
				supports_structured_output=overlay.supports_structured_output,
				supports_reasoning=live_supports_reasoning if live_supports_reasoning is not None else overlay.supports_reasoning,
				supports_vision=overlay.supports_vision,
				supports_image_generation=overlay.supports_image_generation,
				input_cost_per_1m=overlay.input_cost_per_1m,
				output_cost_per_1m=overlay.output_cost_per_1m,
				cached_input_cost_per_1m=overlay.cached_input_cost_per_1m,
				metadata_provenance=provenance,
				supported_generation_methods=methods,
			)

		# Unknown model: retain strictly what live discovery reported; mark unverified fields None.
		return ModelDescriptor(
			provider_id=provider_id,
			model_id=model_id,
			display_name=display_name or model_id,
			context_window=live_context_window,
			max_output_tokens=live_max_output_tokens,
			supports_streaming=True,
			supports_tools=None,
			supports_structured_output=None,
			supports_reasoning=live_supports_reasoning,
			supports_vision=None,
			supports_image_generation=("predict" in methods) if methods else None,
			metadata_provenance="live_api" if has_live_metrics else "unknown",
			supported_generation_methods=methods,
		)

	def compute_usage_cost(
		self,
		descriptor: ModelDescriptor,
		*,
		input_tokens: int,
		output_tokens: int,
		cached_input_tokens: int,
		reasoning_tokens: int,
		total_tokens: int,
		latency_ms: int,
	) -> UsageMetrics:
		resolved_total = total_tokens if total_tokens > 0 else (input_tokens + output_tokens)
		if descriptor.input_cost_per_1m is None or descriptor.output_cost_per_1m is None:
			return UsageMetrics(
				model_id=descriptor.model_id,
				input_tokens=input_tokens,
				output_tokens=output_tokens,
				cached_input_tokens=cached_input_tokens,
				reasoning_tokens=reasoning_tokens,
				total_tokens=resolved_total,
				estimated_cost_usd=None,
				cost_provenance="unknown",
				latency_ms=latency_ms,
			)

		uncached_input = max(0, input_tokens - cached_input_tokens)
		cached_rate = (
			descriptor.cached_input_cost_per_1m
			if descriptor.cached_input_cost_per_1m is not None
			else descriptor.input_cost_per_1m
		)
		estimated_usd = (
			(uncached_input / 1_000_000.0) * descriptor.input_cost_per_1m
			+ (cached_input_tokens / 1_000_000.0) * cached_rate
			+ (output_tokens / 1_000_000.0) * descriptor.output_cost_per_1m
		)
		return UsageMetrics(
			model_id=descriptor.model_id,
			input_tokens=input_tokens,
			output_tokens=output_tokens,
			cached_input_tokens=cached_input_tokens,
			reasoning_tokens=reasoning_tokens,
			total_tokens=resolved_total,
			estimated_cost_usd=round(estimated_usd, 8),
			cost_provenance="verified_pricing",
			latency_ms=latency_ms,
		)
