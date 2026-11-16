"""Production-grade Dynamic Agent Factory generating, validating, and registering data-driven specialists."""

from __future__ import annotations

import json
import re
from typing import Any

from ..agent_registry.contracts import DEFAULT_ALLOWED_TOOLS, AgentBlueprintCatalog
from ..agent_registry.registry import AgentRegistry
from ..agent_registry.schemas import (
	AgentLifecycleState,
	AgentProvenance,
	AgentSpecification,
	ResolvedSpecialistDecision,
	SpecialistCapabilityRequirements,
	SpecialistRole,
	ToolPermissionScope,
)
from ..model_gateway.adapters.base import ProviderAdapter
from ..model_gateway.router import ModelRouter
from ..model_gateway.schemas import (
	GatewayChatRequest,
	ModelDescriptor,
	ModelRequirements,
	ProviderId,
	StructuredOutputSpec,
)
from ..security.policy import PromptInjectionGuard


def _sanitize_slug(raw: str) -> str:
	cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
	if len(cleaned) < 2:
		cleaned = "specialist_custom"
	return cleaned[:60]


class DynamicAgentFactory:
	"""Autonomously matches existing registered specialists or synthesizes validated new definitions."""

	def __init__(
		self,
		*,
		registry: AgentRegistry,
		router: ModelRouter | None = None,
		adapters: dict[ProviderId, ProviderAdapter] | None = None,
		catalog: AgentBlueprintCatalog | None = None,
	) -> None:
		self.registry = registry
		self.router = router
		self.adapters = adapters or {}
		self.catalog = catalog or AgentBlueprintCatalog()
		self._injection_guard = PromptInjectionGuard()

	async def resolve_or_create_specialist(
		self,
		*,
		role: SpecialistRole,
		required_capabilities: SpecialistCapabilityRequirements,
		domain_tags: list[str] | None = None,
		task_title: str = "",
		task_objective: str = "",
		parent_permissions: ToolPermissionScope | None = None,
		session_id: str = "system",
		run_id: str | None = None,
		provider_id: ProviderId = "openai",
		api_key: str | None = None,
		provider_models: list[ModelDescriptor] | None = None,
		lifecycle: AgentLifecycleState = "permanent",
	) -> ResolvedSpecialistDecision:
		"""Search registry for an eligible active specialist; dynamically synthesize & register if none matches."""
		matched = await self.registry.find_matching_specialist(
			role=role,
			required_capabilities=required_capabilities,
			required_domain_tags=domain_tags,
			increment_reuse=True,
		)
		if matched is not None:
			return ResolvedSpecialistDecision(
				spec=matched,
				source="reused",
				match_score=1.0,
				reason=(
					f"Reused active registered specialist '{matched.slug}' v{matched.version} "
					f"(lifecycle={matched.lifecycle}, reuse_count={matched.reuse_count})."
				),
			)

		created = await self.create_specialist_for_requirement(
			role=role,
			required_capabilities=required_capabilities,
			domain_tags=domain_tags or [],
			task_title=task_title,
			task_objective=task_objective,
			parent_permissions=parent_permissions,
			session_id=session_id,
			run_id=run_id,
			provider_id=provider_id,
			api_key=api_key,
			provider_models=provider_models,
			lifecycle=lifecycle,
		)
		return ResolvedSpecialistDecision(
			spec=created,
			source="created",
			match_score=1.0,
			reason=(
				f"Dynamically created and registered specialist '{created.slug}' v{created.version} "
				f"(lifecycle={created.lifecycle}, provenance={created.provenance})."
			),
		)

	async def create_specialist_for_requirement(
		self,
		*,
		role: SpecialistRole,
		required_capabilities: SpecialistCapabilityRequirements,
		domain_tags: list[str],
		task_title: str,
		task_objective: str,
		parent_permissions: ToolPermissionScope | None = None,
		session_id: str = "system",
		run_id: str | None = None,
		provider_id: ProviderId = "openai",
		api_key: str | None = None,
		provider_models: list[ModelDescriptor] | None = None,
		lifecycle: AgentLifecycleState = "permanent",
		custom_slug: str | None = None,
	) -> AgentSpecification:
		"""Synthesize a data-driven, least-privilege specialist specification, validate it, and register it."""
		inj_check = self._injection_guard.scan(f"{task_title} {task_objective} {' '.join(domain_tags)}")
		if inj_check.detected:
			raise ValueError(
				f"Refusing to synthesize specialist from untrusted/injected task requirement: {', '.join(inj_check.reasons)}"
			)

		base_role: SpecialistRole = role if role != "custom_specialist" else "backend"
		base_spec = self.catalog.get_specialist(base_role)
		effective_parent_perms = parent_permissions or base_spec.tool_permissions

		normalized_tags = [_sanitize_slug(t) for t in domain_tags if _sanitize_slug(t)]
		tag_suffix = "_".join(normalized_tags[:2]) if normalized_tags else "specialized"
		slug = _sanitize_slug(custom_slug or f"{role}_{tag_suffix}")

		# Check if an active or existing version of this slug already exists; if so, reuse or version bump
		existing_versions = await self.registry.query_agents(slug=slug)
		for existing in existing_versions:
			if existing.status == "active":
				return await self.registry.increment_reuse_count(existing.slug, existing.version)

		provenance: AgentProvenance = "dynamic_synthesized"
		draft = await self._try_gateway_spec_generation(
			provider_id=provider_id,
			api_key=api_key,
			provider_models=provider_models,
			role=role,
			domain_tags=normalized_tags,
			task_title=task_title,
			task_objective=task_objective,
		)
		if draft is not None:
			provenance = "dynamic_model_gateway"
			display_name = str(draft.get("display_name") or f"{base_spec.display_name} ({', '.join(normalized_tags)})")
			description = str(draft.get("description") or f"Specialized {base_spec.display_name} for {', '.join(normalized_tags)}.")
			system_prompt = str(
				draft.get("system_prompt_template")
				or (
					f"You are the NEXUS {display_name} specialist. {description} "
					"Operate strictly within your assigned workspace scope and least-privilege tool permissions."
				)
			)
			raw_criteria = draft.get("validation_criteria")
			criteria = (
				[str(c) for c in raw_criteria if isinstance(c, str)]
				if isinstance(raw_criteria, list) and raw_criteria
				else list(base_spec.validation_criteria)
			)
		else:
			tag_label = ", ".join(t.replace("_", " ").title() for t in normalized_tags) or "Custom Domain"
			display_name = f"{base_spec.display_name} ({tag_label})"
			description = (
				f"Data-driven {base_spec.display_name} specialist tailored for {tag_label} requirements: "
				f"{task_title or base_spec.description}"
			)
			system_prompt = (
				f"You are the NEXUS {display_name} specialist. {description} "
				"Follow repository conventions, preserve security boundaries, and validate all outputs against acceptance criteria."
			)
			criteria = list(base_spec.validation_criteria) + [
				f"Verify domain requirements for {', '.join(normalized_tags or [role])}"
			]

		# Enforce strict privilege attenuation: child permissions cannot exceed parent_permissions.
		attenuated_tools = [
			t for t in effective_parent_perms.allowed_tools if t in DEFAULT_ALLOWED_TOOLS
		]
		attenuated_perms = ToolPermissionScope(
			allowed_tools=attenuated_tools,
			read_globs=list(effective_parent_perms.read_globs),
			write_globs=list(effective_parent_perms.write_globs),
			allow_terminal=effective_parent_perms.allow_terminal,
			allow_network=effective_parent_perms.allow_network,
			requires_explicit_approval=effective_parent_perms.requires_explicit_approval,
		)

		combined_tags = list(dict.fromkeys([*base_spec.domain_tags, *normalized_tags]))
		version = "1.0.0"
		if existing_versions:
			# Previous versions were deprecated/retired; mint next version
			version = f"1.{len(existing_versions)}.0"
		ver_tag = version.replace(".", "_")

		spec = AgentSpecification(
			agent_id=f"dyn_{slug}_v{ver_tag}",
			slug=slug,
			version=version,
			role=role,
			display_name=display_name[:140],
			description=description[:400],
			domain_tags=combined_tags,
			system_prompt_template=system_prompt,
			task_boundaries=list(base_spec.task_boundaries),
			lifecycle=lifecycle,
			status="active",
			provenance=provenance,
			created_by_run_id=run_id,
			capability_requirements=required_capabilities,
			tool_permissions=attenuated_perms,
			input_schema=dict(base_spec.input_schema),
			output_schema=dict(base_spec.output_schema),
			validation_criteria=criteria,
			max_turns=base_spec.max_turns,
			timeout_sec=base_spec.timeout_sec,
			max_tokens_budget=base_spec.max_tokens_budget,
			max_cost_usd_budget=base_spec.max_cost_usd_budget,
			max_retries=base_spec.max_retries,
			runtime_implemented=True,
			execution_mode="model_only_phase4",
		)
		spec.content_hash = spec.compute_content_hash()

		return await self.registry.register_agent(
			spec,
			session_id=session_id,
			run_id=run_id,
			provider_models=provider_models,
			parent_permissions=effective_parent_perms,
		)

	async def _try_gateway_spec_generation(
		self,
		*,
		provider_id: ProviderId,
		api_key: str | None,
		provider_models: list[ModelDescriptor] | None,
		role: SpecialistRole,
		domain_tags: list[str],
		task_title: str,
		task_objective: str,
	) -> dict[str, Any] | None:
		if not api_key or not provider_models or not self.router or provider_id not in self.adapters:
			return None

		try:
			decision = self.router.select_model(
				provider_id=provider_id,
				candidates=provider_models,
				requirements=ModelRequirements(
					require_structured_output=True,
					task_complexity="simple",
					cost_priority="high",
				),
			)
			schema = {
				"type": "object",
				"properties": {
					"display_name": {"type": "string"},
					"description": {"type": "string"},
					"system_prompt_template": {"type": "string"},
					"validation_criteria": {"type": "array", "items": {"type": "string"}},
				},
				"required": ["display_name", "description", "system_prompt_template"],
			}
			req = GatewayChatRequest(
				request_id="req_factory_spec",
				session_id="factory_spec",
				provider_id=provider_id,
				prompt=(
					f"Synthesize a provider-independent specialist definition for role='{role}', "
					f"domains={domain_tags}, task='{task_title}: {task_objective}'. "
					"Never mention vendor or model names."
				),
				structured_output=StructuredOutputSpec(
					name="specialist_spec_draft",
					json_schema=schema,
					strict=True,
				),
				max_output_tokens=1024,
			)
			adapter = self.adapters[provider_id]
			collected: list[str] = []
			async for chunk in adapter.stream_completion(api_key, req, decision.model):
				if chunk.kind == "structured_output" and chunk.structured_output_json:
					parsed = json.loads(chunk.structured_output_json)
					if isinstance(parsed, dict) and "display_name" in parsed:
						return parsed
				elif chunk.kind == "text_delta" and chunk.text:
					collected.append(chunk.text)

			joined = "".join(collected).strip()
			if joined.startswith("{"):
				parsed = json.loads(joined)
				if isinstance(parsed, dict) and "display_name" in parsed:
					return parsed
		except Exception:
			return None
		return None
