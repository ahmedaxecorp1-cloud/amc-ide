"""Phase 4 tests for DynamicAgentFactory, SQLite AgentRegistry, Versioning, SharedSpecialistRuntime, and Security."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from nexus_backend.agent_factory import DynamicAgentFactory
from nexus_backend.agent_registry import (
	AgentBlueprintCatalog,
	AgentRegistry,
	AgentSpecification,
	AgentValidationError,
	DuplicateAgentError,
	SpecialistCapabilityRequirements,
	TaskAssignmentInput,
	ToolPermissionScope,
	validate_agent_specification,
)
from nexus_backend.api.routes import create_app
from nexus_backend.config import BackendConfig
from nexus_backend.model_gateway.adapters.base import AdapterStreamChunk, ProviderAdapter
from nexus_backend.model_gateway.capability_registry import CapabilityRegistry
from nexus_backend.model_gateway.gateway import ModelGateway
from nexus_backend.model_gateway.rate_limiter import RateLimitTracker
from nexus_backend.model_gateway.router import ModelRouter
from nexus_backend.model_gateway.schemas import (
	GatewayChatRequest,
	ModelDescriptor,
	ProviderId,
	UsageMetrics,
)
from nexus_backend.security import CredentialVault, SecretRedactor, SessionAuthVerifier
from nexus_backend.specialist_runtime import SharedSpecialistRuntime
from nexus_backend.storage.database import DatabaseManager


class _MockGatewayAdapter(ProviderAdapter):
	def __init__(
		self,
		provider_id: ProviderId,
		models: list[ModelDescriptor],
		*,
		return_empty: bool = False,
		excessive_tokens: bool = False,
	) -> None:
		super().__init__(
			base_url="http://127.0.0.1:1",
			capability_registry=CapabilityRegistry(),
			rate_limiter=RateLimitTracker(),
		)
		self.provider_id = provider_id
		self._models = models
		self._return_empty = return_empty
		self._excessive_tokens = excessive_tokens

	async def discover_models(self, api_key: str) -> list[ModelDescriptor]:
		return list(self._models)

	async def stream_completion(
		self,
		api_key: str,
		request: GatewayChatRequest,
		model: ModelDescriptor,
	) -> AsyncIterator[AdapterStreamChunk]:
		if request.structured_output is not None and request.structured_output.name == "specialist_spec_draft":
			draft_json = json.dumps(
				{
					"display_name": "GraphQL & OAuth2 Security Architect",
					"description": "Audits GraphQL schemas and OAuth2 token flows within workspace boundaries.",
					"system_prompt_template": "You are the NEXUS GraphQL & OAuth2 specialist. Validate schema types and auth scopes.",
					"validation_criteria": ["GraphQL schema validated", "OAuth2 scopes verified"],
				}
			)
			yield AdapterStreamChunk(kind="structured_output", structured_output_json=draft_json)
			return

		if not self._return_empty:
			yield AdapterStreamChunk(
				kind="text_delta",
				text=f"Completed model-only specialist analysis using {model.model_id}.",
			)
		yield AdapterStreamChunk(
			kind="usage",
			usage=UsageMetrics(
				model_id=model.model_id,
				input_tokens=500,
				output_tokens=20_000 if self._excessive_tokens else 150,
				total_tokens=20_500 if self._excessive_tokens else 650,
				estimated_cost_usd=0.002,
				cost_provenance="verified_pricing",
				latency_ms=12,
			),
		)


def _models() -> list[ModelDescriptor]:
	return [
		ModelDescriptor(
			provider_id="openai",
			model_id="gpt-5-mini",
			display_name="GPT-5 Mini",
			context_window=400_000,
			max_output_tokens=128_000,
			supports_tools=True,
			supports_structured_output=True,
			supports_reasoning=True,
			supports_vision=True,
			supports_image_generation=False,
			input_cost_per_1m=0.25,
			output_cost_per_1m=2.0,
			metadata_provenance="verified_overlay",
		),
		ModelDescriptor(
			provider_id="openai",
			model_id="gpt-5",
			display_name="GPT-5",
			context_window=400_000,
			max_output_tokens=128_000,
			supports_tools=True,
			supports_structured_output=True,
			supports_reasoning=True,
			supports_vision=True,
			supports_image_generation=False,
			input_cost_per_1m=1.25,
			output_cost_per_1m=10.0,
			metadata_provenance="verified_overlay",
		),
	]


def test_executable_code_and_privilege_escalation_rejection() -> None:
	parent_perms = ToolPermissionScope(
		allowed_tools=["read_file", "search_workspace"],
		read_globs=["src/**"],
		write_globs=[],
		allow_terminal=False,
		allow_network=False,
	)

	# 1. Reject executable Python code in system_prompt_template
	code_spec = AgentSpecification(
		agent_id="exec_code_1",
		slug="code_injector",
		version="1.0.0",
		role="backend",
		display_name="Code Injector",
		description="Bad agent",
		system_prompt_template="Run import subprocess; subprocess.Popen(['calc.exe'])",
	)
	res_code = validate_agent_specification(code_spec)
	assert res_code.valid is False
	assert any("executable code" in e for e in res_code.errors)

	# 2. Reject privilege escalation beyond parent_permissions
	escalated_spec = AgentSpecification(
		agent_id="esc_1",
		slug="escalated_agent",
		version="1.0.0",
		role="backend",
		display_name="Escalated Agent",
		description="Tries to gain write and terminal tools",
		system_prompt_template="Safe prompt.",
		tool_permissions=ToolPermissionScope(
			allowed_tools=["read_file", "run_terminal", "propose_edit"],
			allow_terminal=True,
			requires_explicit_approval=True,
		),
	)
	res_esc = validate_agent_specification(escalated_spec, parent_permissions=parent_perms)
	assert res_esc.valid is False
	assert any("Privilege escalation blocked" in e for e in res_esc.errors)


async def test_registry_persistence_duplicate_prevention_versioning_and_retirement(tmp_path: Path) -> None:
	db = DatabaseManager(tmp_path / "reg.sqlite3")
	await db.initialize()
	try:
		registry = AgentRegistry(db)
		await registry.ensure_seeded()

		initial = await registry.query_agents()
		assert len(initial) == 14

		custom = AgentSpecification(
			agent_id="custom_graphql_v1_0_0",
			slug="graphql_auditor",
			version="1.0.0",
			role="security",
			display_name="GraphQL Auditor",
			description="Audits GraphQL resolvers.",
			domain_tags=["graphql", "security"],
			system_prompt_template="Audit GraphQL schemas within workspace read scope.",
			lifecycle="permanent",
			provenance="custom_registered",
			tool_permissions=ToolPermissionScope(allowed_tools=["read_file", "search_workspace"]),
		)
		reg1 = await registry.register_agent(custom, session_id="sess-reg")
		assert reg1.slug == "graphql_auditor"

		# Idempotent re-registration with identical content_hash succeeds
		reg_idem = await registry.register_agent(custom, session_id="sess-reg")
		assert reg_idem.content_hash == reg1.content_hash

		# Conflicting registration on same (slug, version) raises DuplicateAgentError
		conflicting = custom.model_copy(update={"description": "Different description mutating immutable version"})
		with pytest.raises(DuplicateAgentError, match="immutable"):
			await registry.register_agent(conflicting, session_id="sess-reg")

		# Bump version to 1.1.0 and verify 1.0.0 is deprecated automatically
		updated = custom.model_copy(update={"description": "Enhanced v1.1.0 GraphQL Auditor"})
		v2 = await registry.register_new_version("graphql_auditor", updated, bump="minor", session_id="sess-reg")
		assert v2.version == "1.1.0"
		assert v2.status == "active"

		all_versions = await registry.query_agents(slug="graphql_auditor")
		by_ver = {s.version: s.status for s in all_versions}
		assert by_ver == {"1.1.0": "active", "1.0.0": "deprecated"}

		# Retire v1.1.0 and verify find_matching_specialist no longer returns it
		await registry.set_agent_status("graphql_auditor", "1.1.0", "retired", session_id="sess-reg")
		matched = await registry.find_matching_specialist(
			role="security",
			required_capabilities=SpecialistCapabilityRequirements(),
			required_domain_tags=["graphql"],
		)
		assert matched is None

		history = await registry.get_validation_history("graphql_auditor")
		assert len(history) >= 2
	finally:
		await db.close()


async def test_dynamic_agent_factory_creation_reuse_and_specialist_runtime(tmp_path: Path) -> None:
	db = DatabaseManager(tmp_path / "factory.sqlite3")
	await db.initialize()
	try:
		vault = CredentialVault(SecretRedactor())
		vault.set_key("openai", "sk-proj-factoryTestKey123456")
		models = _models()
		await db.replace_discovered_models("openai", models)

		router = ModelRouter(RateLimitTracker())
		mock_adapter = _MockGatewayAdapter("openai", models)
		registry = AgentRegistry(db)
		factory = DynamicAgentFactory(
			registry=registry,
			router=router,
			adapters={"openai": mock_adapter},
		)

		# First resolution for niche domain 'graphql' + 'oauth2' creates a new specialist via Model Gateway
		decision1 = await factory.resolve_or_create_specialist(
			role="security",
			required_capabilities=SpecialistCapabilityRequirements(reasoning_tier="high", requires_tools=True),
			domain_tags=["graphql", "oauth2"],
			task_title="Audit GraphQL OAuth2 resolvers",
			task_objective="Inspect schema and token scopes",
			parent_permissions=ToolPermissionScope(allowed_tools=["read_file", "search_workspace"]),
			session_id="sess-fac",
			run_id="run-fac-1",
			provider_id="openai",
			api_key="sk-proj-factoryTestKey123456",
			provider_models=models,
		)
		assert decision1.source == "created"
		assert decision1.spec.provenance == "dynamic_model_gateway"
		assert "graphql" in decision1.spec.domain_tags
		assert "oauth2" in decision1.spec.domain_tags

		# Second resolution for the same niche domain reuses the registered specialist!
		decision2 = await factory.resolve_or_create_specialist(
			role="security",
			required_capabilities=SpecialistCapabilityRequirements(reasoning_tier="high", requires_tools=True),
			domain_tags=["graphql", "oauth2"],
			task_title="Follow-up GraphQL check",
			task_objective="Verify resolvers",
			session_id="sess-fac",
			run_id="run-fac-2",
			provider_id="openai",
		)
		assert decision2.source == "reused"
		assert decision2.spec.slug == decision1.spec.slug
		assert decision2.spec.reuse_count >= 1

		# Execute via SharedSpecialistRuntime with live model execution enabled
		runtime = SharedSpecialistRuntime(
			registry=registry,
			db=db,
			vault=vault,
			adapters={"openai": mock_adapter},
			enable_live_model_calls=True,
		)
		assignment = TaskAssignmentInput(
			run_id="run-fac-2",
			session_id="sess-fac",
			task_id="t_audit_1",
			title="Audit GraphQL OAuth2",
			objective="Verify token scopes",
			specialist_spec=decision2.spec,
			agent_source=decision2.source,
			provider_id="openai",
			selected_model_id="gpt-5",
			routing_reason="Selected gpt-5",
		)
		out = await runtime.execute_task(assignment)
		assert out.status == "completed"
		assert out.execution_mode == "model_only_phase4"
		assert out.usage is not None and out.usage.total_tokens == 650

		# Verify budget enforcement in runtime when tokens exceed spec.max_tokens_budget
		over_budget_adapter = _MockGatewayAdapter("openai", models, excessive_tokens=True)
		over_runtime = SharedSpecialistRuntime(
			registry=registry,
			db=db,
			vault=vault,
			adapters={"openai": over_budget_adapter},
			enable_live_model_calls=True,
		)
		over_out = await over_runtime.execute_task(assignment)
		assert over_out.status == "failed"
		assert over_out.error_message is not None and "exceeding budget" in over_out.error_message

		# Verify empty output validation failure in runtime
		empty_adapter = _MockGatewayAdapter("openai", models, return_empty=True)
		empty_runtime = SharedSpecialistRuntime(
			registry=registry,
			db=db,
			vault=vault,
			adapters={"openai": empty_adapter},
			enable_live_model_calls=True,
		)
		empty_out = await empty_runtime.execute_task(assignment)
		assert empty_out.status == "failed"
		assert empty_out.error_message is not None and "empty response" in empty_out.error_message
	finally:
		await db.close()


async def test_phase4_master_agent_and_rest_endpoints(tmp_path: Path) -> None:
	db_path = tmp_path / "api_phase4.sqlite3"
	token = "phase4-session-bearer-token-1234567890"
	redactor = SecretRedactor()
	db = DatabaseManager(db_path)
	vault = CredentialVault(redactor)
	config = BackendConfig(db_path=db_path)
	gateway = ModelGateway(config=config, db=db, vault=vault)
	verifier = SessionAuthVerifier(token, redactor)
	app = create_app(gateway, verifier)

	await db.initialize()
	await gateway.master_agent.registry.ensure_seeded()
	try:
		await db.replace_discovered_models("openai", _models())
		headers = {"Authorization": f"Bearer {token}"}
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			# Execute a Master Agent prompt containing a niche domain ('graphql') that triggers dynamic specialist creation!
			exec_resp = await client.post(
				"/v1/master/execute",
				headers=headers,
				json={
					"session_id": "sess-p4",
					"provider_id": "openai",
					"prompt": "Implement a new GraphQL backend service and frontend widget with unit tests.",
				},
			)
			assert exec_resp.status_code == 200
			report = exec_resp.json()
			sources = [t["agent_source"] for t in report["tasks"]]
			assert "created" in sources
			assert "reused" in sources

			# Second identical domain request reuses the newly created GraphQL backend specialist!
			exec_resp2 = await client.post(
				"/v1/master/execute",
				headers=headers,
				json={
					"session_id": "sess-p4",
					"provider_id": "openai",
					"prompt": "Implement another GraphQL backend endpoint with unit tests.",
				},
			)
			assert exec_resp2.status_code == 200
			report2 = exec_resp2.json()
			assert all(t["agent_source"] == "reused" for t in report2["tasks"])

			# Query specialists filtered by domain_tag=graphql
			spec_list = await client.get("/v1/specialists?domain_tag=graphql", headers=headers)
			assert spec_list.status_code == 200
			graphql_specs = spec_list.json()
			assert len(graphql_specs) >= 1
			slug = graphql_specs[0]["slug"]

			# Retire the dynamically created specialist via REST API
			retire_resp = await client.post(
				f"/v1/specialists/{slug}/1.0.0/status",
				headers=headers,
				json={"status": "retired"},
			)
			assert retire_resp.status_code == 200
			assert retire_resp.json()["status"] == "retired"

			val_hist = await client.get(f"/v1/specialists/validation-history?slug={slug}", headers=headers)
			assert val_hist.status_code == 200
			assert len(val_hist.json()) >= 1
	finally:
		await db.close()
