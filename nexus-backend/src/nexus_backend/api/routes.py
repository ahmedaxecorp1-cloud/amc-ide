"""Authenticated FastAPI routes exposed exclusively over local 127.0.0.1."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..agent_registry.contracts import AgentValidationError, DuplicateAgentError
from ..agent_registry.schemas import (
	AgentLifecycleState,
	AgentSpecification,
	AgentStatus,
	SpecialistCapabilityRequirements,
	SpecialistRole,
	ToolPermissionScope,
)
from ..master_agent.planner import InvalidPlanError
from ..master_agent.schemas import ConsolidatedExecutionReport, MasterExecutionPlan
from ..model_gateway.errors import GatewayError
from ..model_gateway.gateway import ModelGateway
from ..model_gateway.schemas import (
	ConnectProviderRequest,
	GatewayChatRequest,
	ProviderConnectionStatus,
	ProviderId,
)
from ..orchestrator.dag import BudgetExceededError
from ..security.approval_manager import ApprovalDecision, ApprovalRequest, ApprovalStatus
from ..security.auth import SessionAuthVerifier
from ..security.policy import ExecutionBudget
from ..tools.schemas import ToolCallRequest, ToolDefinition, ToolExecutionEvidence
from ..intelligence.retriever import run_intelligence_benchmark
from ..intelligence.schemas import (
	CreateMemoryRequest,
	FileChangeEvent,
	HybridRetrievalResult,
	IndexBenchmarkMetrics,
	MemoryCategory,
	MemoryRecord,
	UpdateMemoryRequest,
	WorkspaceIndexStatus,
)


class MasterPlanRequest(BaseModel):
	"""Payload accepted by POST /v1/master/plan and POST /v1/master/execute."""

	session_id: str
	provider_id: ProviderId
	prompt: str
	workspace_root: str | None = None
	context_paths: list[str] = Field(default_factory=list)
	budget: ExecutionBudget | None = None
	task_tool_actions: dict[str, list[dict[str, Any]]] | None = None


class ResolveApprovalRequest(BaseModel):
	"""Payload accepted by POST /v1/approvals/{approval_id}/resolve."""

	decision: ApprovalDecision
	reason: str | None = None


class ExecuteToolApiRequest(BaseModel):
	"""Payload accepted by POST /v1/tools/execute."""

	call: ToolCallRequest
	specialist_slug: str = "backend"
	specialist_version: str | None = None


class UpsertSessionRequest(BaseModel):
	"""Payload accepted by POST /v1/sessions."""

	session_id: str
	active_provider: ProviderId = "openai"
	title: str | None = None


class TriggerIndexRequest(BaseModel):
	"""Payload accepted by POST /v1/intelligence/index."""

	workspace_root: str
	incremental: bool = True
	extra_exclusions: list[str] = Field(default_factory=list)


class FileEventsIndexRequest(BaseModel):
	"""Payload accepted by POST /v1/intelligence/index/events."""

	workspace_root: str
	events: list[FileChangeEvent] = Field(default_factory=list)


class HybridRetrieveApiRequest(BaseModel):
	"""Payload accepted by POST /v1/intelligence/retrieve."""

	workspace_root: str
	query: str
	explicit_paths: list[str] = Field(default_factory=list)
	max_tokens_budget: int = 1600
	max_chunks: int = 8
	auto_index: bool = True


class BenchmarkApiRequest(BaseModel):
	"""Payload accepted by POST /v1/intelligence/benchmark."""

	workspace_root: str
	sample_query: str = "architecture symbols and dependencies"
	max_tokens_budget: int = 1200


class CreateSpecialistRequest(BaseModel):
	"""Payload accepted by POST /v1/specialists/create."""

	role: SpecialistRole = "custom_specialist"
	domain_tags: list[str] = Field(default_factory=list)
	task_title: str
	task_objective: str
	required_capabilities: SpecialistCapabilityRequirements = Field(
		default_factory=SpecialistCapabilityRequirements
	)
	parent_permissions: ToolPermissionScope | None = None
	lifecycle: AgentLifecycleState = "permanent"
	custom_slug: str | None = None
	session_id: str = "system"
	run_id: str | None = None
	provider_id: ProviderId = "openai"


class UpdateAgentStatusRequest(BaseModel):
	"""Payload accepted by POST /v1/specialists/{slug}/{version}/status."""

	status: AgentStatus
	session_id: str = "system"


class BumpSpecialistVersionRequest(BaseModel):
	"""Payload accepted by POST /v1/specialists/{slug}/versions."""

	updated_spec: AgentSpecification
	bump: Literal["patch", "minor", "major"] = "minor"
	deprecate_previous: bool = True
	session_id: str = "system"


def create_app(gateway: ModelGateway, auth_verifier: SessionAuthVerifier) -> FastAPI:
	"""Construct the bearer-authenticated FastAPI application."""

	@asynccontextmanager
	async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
		await gateway.db.initialize()
		await gateway.master_agent.registry.ensure_seeded()
		try:
			yield
		finally:
			await gateway.db.close()

	app = FastAPI(
		title="NEXUS IDE Model Gateway, Master Agent & Dynamic Agent Factory",
		version=__version__,
		lifespan=lifespan,
	)
	auth_dep = [Depends(auth_verifier)]

	@app.get("/v1/health", dependencies=auth_dep)
	async def get_health() -> dict[str, object]:
		statuses = await gateway.get_all_statuses()
		usage = await gateway.get_usage_summary()
		return {
			"phase": 7,
			"status": "connected",
			"version": __version__,
			"providers": [s.model_dump() for s in statuses],
			"session_usage": usage.model_dump(),
		}

	@app.get("/v1/providers", dependencies=auth_dep)
	async def list_providers() -> list[ProviderConnectionStatus]:
		return await gateway.get_all_statuses()

	@app.post("/v1/providers/{provider_id}/connect", dependencies=auth_dep)
	async def connect_provider(
		provider_id: ProviderId,
		body: ConnectProviderRequest,
	) -> ProviderConnectionStatus:
		return await gateway.connect_provider(
			provider_id,
			body.api_key,
			validate_live=body.validate_live,
		)

	@app.post("/v1/providers/{provider_id}/hydrate", dependencies=auth_dep)
	async def hydrate_provider(
		provider_id: ProviderId,
		body: ConnectProviderRequest,
	) -> ProviderConnectionStatus:
		return await gateway.hydrate_provider(provider_id, body.api_key)

	@app.post("/v1/providers/{provider_id}/validate", dependencies=auth_dep)
	async def validate_provider(provider_id: ProviderId) -> ProviderConnectionStatus:
		return await gateway.validate_provider(provider_id)

	@app.post("/v1/providers/{provider_id}/disconnect", dependencies=auth_dep)
	async def disconnect_provider(provider_id: ProviderId) -> ProviderConnectionStatus:
		return await gateway.disconnect_provider(provider_id)

	@app.get("/v1/specialists", dependencies=auth_dep)
	async def list_specialists(
		slug: str | None = None,
		status: AgentStatus | None = None,
		role: SpecialistRole | None = None,
		lifecycle: AgentLifecycleState | None = None,
		domain_tag: str | None = None,
	) -> list[AgentSpecification]:
		return await gateway.master_agent.registry.query_agents(
			slug=slug,
			status=status,
			role=role,
			lifecycle=lifecycle,
			domain_tag=domain_tag,
		)

	@app.post("/v1/specialists/create", dependencies=auth_dep)
	async def create_specialist(body: CreateSpecialistRequest) -> AgentSpecification:
		try:
			api_key = gateway.vault.get_key(body.provider_id)
			models = await gateway.db.get_provider_descriptors(body.provider_id)
			return await gateway.master_agent.factory.create_specialist_for_requirement(
				role=body.role,
				required_capabilities=body.required_capabilities,
				domain_tags=body.domain_tags,
				task_title=body.task_title,
				task_objective=body.task_objective,
				parent_permissions=body.parent_permissions,
				session_id=body.session_id,
				run_id=body.run_id,
				provider_id=body.provider_id,
				api_key=api_key,
				provider_models=models if models else None,
				lifecycle=body.lifecycle,
				custom_slug=body.custom_slug,
			)
		except (AgentValidationError, DuplicateAgentError, ValueError) as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.post("/v1/specialists/{slug}/versions", dependencies=auth_dep)
	async def bump_specialist_version(
		slug: str,
		body: BumpSpecialistVersionRequest,
	) -> AgentSpecification:
		try:
			return await gateway.master_agent.registry.register_new_version(
				slug,
				body.updated_spec,
				bump=body.bump,
				deprecate_previous=body.deprecate_previous,
				session_id=body.session_id,
			)
		except (AgentValidationError, DuplicateAgentError, ValueError) as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.post("/v1/specialists/{slug}/{version}/status", dependencies=auth_dep)
	async def update_specialist_status(
		slug: str,
		version: str,
		body: UpdateAgentStatusRequest,
	) -> AgentSpecification:
		try:
			return await gateway.master_agent.registry.set_agent_status(
				slug,
				version,
				body.status,
				session_id=body.session_id,
			)
		except ValueError as exc:
			raise HTTPException(status_code=404, detail=str(exc)) from exc

	@app.get("/v1/specialists/validation-history", dependencies=auth_dep)
	async def get_specialist_validation_history(slug: str | None = None) -> list[dict[str, Any]]:
		return await gateway.master_agent.registry.get_validation_history(slug)

	@app.post("/v1/master/plan", dependencies=auth_dep)
	async def create_master_plan(body: MasterPlanRequest) -> MasterExecutionPlan:
		try:
			return await gateway.master_agent.build_and_persist_plan(
				session_id=body.session_id,
				provider_id=body.provider_id,
				prompt=body.prompt,
				workspace_root=body.workspace_root,
				context_paths=body.context_paths,
				budget=body.budget,
				task_tool_actions=body.task_tool_actions,
			)
		except (InvalidPlanError, BudgetExceededError) as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.post("/v1/master/execute", dependencies=auth_dep)
	async def execute_master_plan(body: MasterPlanRequest) -> ConsolidatedExecutionReport:
		try:
			plan = await gateway.master_agent.build_and_persist_plan(
				session_id=body.session_id,
				provider_id=body.provider_id,
				prompt=body.prompt,
				workspace_root=body.workspace_root,
				context_paths=body.context_paths,
				budget=body.budget,
				task_tool_actions=body.task_tool_actions,
			)
			candidates = await gateway.db.get_provider_descriptors(body.provider_id)
			if not candidates:
				api_key = gateway.vault.get_key(body.provider_id)
				if api_key:
					candidates = await gateway._adapter(body.provider_id).discover_models(api_key)
					await gateway.db.replace_discovered_models(body.provider_id, candidates)
			return await gateway.master_agent.execute_plan(plan, candidates=candidates)
		except (InvalidPlanError, BudgetExceededError, GatewayError) as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.get("/v1/tools", dependencies=auth_dep)
	async def list_tools() -> list[ToolDefinition]:
		return gateway.master_agent.tool_engine.registry.list_tools()

	@app.post("/v1/tools/execute", dependencies=auth_dep)
	async def execute_tool(body: ExecuteToolApiRequest) -> ToolExecutionEvidence:
		agents = await gateway.master_agent.registry.query_agents(slug=body.specialist_slug)
		if body.specialist_version:
			spec = next((a for a in agents if a.version == body.specialist_version), None)
		else:
			spec = next((a for a in agents if a.status == "active"), agents[0] if agents else None)
		if spec is None:
			raise HTTPException(
				status_code=404,
				detail=f"Specialist '{body.specialist_slug}' not found in AgentRegistry.",
			)
		return await gateway.master_agent.tool_engine.execute_tool_call(body.call, spec)

	@app.get("/v1/tools/executions", dependencies=auth_dep)
	async def list_tool_executions(
		run_id: str | None = None,
		task_id: str | None = None,
		session_id: str | None = None,
	) -> list[dict[str, Any]]:
		return await gateway.db.get_tool_execution_records(
			run_id=run_id,
			task_id=task_id,
			session_id=session_id,
		)

	@app.get("/v1/approvals", dependencies=auth_dep)
	async def list_approvals(
		session_id: str | None = None,
		run_id: str | None = None,
		status: ApprovalStatus | None = None,
	) -> list[ApprovalRequest]:
		return await gateway.master_agent.tool_engine.approval_manager.list_approvals(
			session_id=session_id,
			run_id=run_id,
			status=status,
		)

	@app.post("/v1/approvals/{approval_id}/resolve", dependencies=auth_dep)
	async def resolve_approval(
		approval_id: str,
		body: ResolveApprovalRequest,
	) -> ApprovalRequest:
		try:
			return await gateway.master_agent.tool_engine.approval_manager.resolve_approval(
				approval_id,
				decision=body.decision,
				reason=body.reason,
			)
		except ValueError as exc:
			code = 409 if "already resolved" in str(exc) else 404
			raise HTTPException(status_code=code, detail=str(exc)) from exc

	@app.get("/v1/sessions", dependencies=auth_dep)
	async def list_sessions() -> list[dict[str, Any]]:
		return await gateway.db.list_sessions()

	@app.post("/v1/sessions", dependencies=auth_dep)
	async def upsert_session(body: UpsertSessionRequest) -> dict[str, Any]:
		return await gateway.db.ensure_session(
			body.session_id,
			body.active_provider,
			title=body.title,
		)

	@app.get("/v1/sessions/search", dependencies=auth_dep)
	async def search_sessions(q: str = "", session_id: str | None = None) -> list[dict[str, Any]]:
		return await gateway.db.search_turns(q, session_id=session_id)

	@app.post("/v1/recovery/restart-check", dependencies=auth_dep)
	async def trigger_restart_recovery() -> dict[str, int]:
		return await gateway.db.recover_interrupted_executions()

	@app.post("/v1/intelligence/index", dependencies=auth_dep)
	async def index_workspace_endpoint(body: TriggerIndexRequest) -> WorkspaceIndexStatus:
		try:
			return await gateway.master_agent.indexer.index_workspace(
				body.workspace_root,
				incremental=body.incremental,
				extra_exclusions=body.extra_exclusions,
			)
		except ValueError as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.post("/v1/intelligence/index/events", dependencies=auth_dep)
	async def apply_index_file_events(body: FileEventsIndexRequest) -> WorkspaceIndexStatus:
		try:
			return await gateway.master_agent.indexer.apply_file_events(
				body.workspace_root,
				body.events,
			)
		except ValueError as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.post("/v1/intelligence/index/cancel", dependencies=auth_dep)
	async def cancel_workspace_indexing(workspace_root: str) -> dict[str, Any]:
		canceled = gateway.master_agent.indexer.cancel_indexing(workspace_root)
		return {"workspace_root": workspace_root, "canceled": canceled}

	@app.get("/v1/intelligence/status", dependencies=auth_dep)
	async def get_workspace_index_status(workspace_root: str) -> WorkspaceIndexStatus:
		return await gateway.master_agent.indexer.get_status(workspace_root)

	@app.post("/v1/intelligence/retrieve", dependencies=auth_dep)
	async def retrieve_hybrid_context(body: HybridRetrieveApiRequest) -> HybridRetrievalResult:
		return await gateway.master_agent.hybrid_retriever.retrieve(
			body.workspace_root,
			body.query,
			explicit_paths=body.explicit_paths,
			max_tokens_budget=body.max_tokens_budget,
			max_chunks=body.max_chunks,
			auto_index=body.auto_index,
		)

	@app.post("/v1/intelligence/benchmark", dependencies=auth_dep)
	async def benchmark_intelligence(body: BenchmarkApiRequest) -> IndexBenchmarkMetrics:
		return await run_intelligence_benchmark(
			gateway.db,
			body.workspace_root,
			sample_query=body.sample_query,
			max_tokens_budget=body.max_tokens_budget,
		)

	@app.get("/v1/memories", dependencies=auth_dep)
	async def list_project_memories(
		workspace_root: str,
		category: MemoryCategory | None = None,
		include_stale: bool = True,
	) -> list[MemoryRecord]:
		return await gateway.master_agent.memory_manager.list_memories(
			workspace_root,
			category=category,
			include_stale=include_stale,
		)

	@app.post("/v1/memories", dependencies=auth_dep)
	async def create_project_memory(body: CreateMemoryRequest) -> MemoryRecord:
		try:
			return await gateway.master_agent.memory_manager.create_or_update_memory(body)
		except ValueError as exc:
			raise HTTPException(status_code=400, detail=str(exc)) from exc

	@app.patch("/v1/memories/{memory_id}", dependencies=auth_dep)
	async def update_project_memory(
		memory_id: str,
		body: UpdateMemoryRequest,
		workspace_root: str | None = None,
	) -> MemoryRecord:
		try:
			return await gateway.master_agent.memory_manager.update_memory(
				memory_id,
				body,
				workspace_root=workspace_root,
			)
		except ValueError as exc:
			code = 404 if "not found" in str(exc).lower() else 400
			raise HTTPException(status_code=code, detail=str(exc)) from exc

	@app.delete("/v1/memories/{memory_id}", dependencies=auth_dep)
	async def delete_project_memory(
		memory_id: str,
		workspace_root: str | None = None,
	) -> dict[str, Any]:
		deleted = await gateway.master_agent.memory_manager.delete_memory(
			memory_id,
			workspace_root=workspace_root,
		)
		if not deleted:
			raise HTTPException(status_code=404, detail=f"Memory '{memory_id}' not found.")
		return {"deleted": True, "memory_id": memory_id}

	@app.post("/v1/memories/validate", dependencies=auth_dep)
	async def validate_project_memories(workspace_root: str) -> dict[str, Any]:
		invalidated = await gateway.master_agent.memory_manager.validate_workspace_memories(
			workspace_root
		)
		return {"workspace_root": workspace_root, "stale_memories_invalidated": invalidated}

	@app.get("/v1/master/runs/{run_id}", dependencies=auth_dep)
	async def get_master_run(run_id: str) -> dict[str, Any]:
		saved = await gateway.db.get_orchestration_run(run_id)
		if saved is None:
			raise HTTPException(status_code=404, detail=f"Orchestration run '{run_id}' not found.")
		return saved

	@app.post("/v1/master/runs/{run_id}/resume", dependencies=auth_dep)
	async def resume_master_run(run_id: str) -> dict[str, Any]:
		saved = await gateway.db.get_orchestration_run(run_id)
		if saved is None:
			raise HTTPException(status_code=404, detail=f"Orchestration run '{run_id}' not found.")
		provider_id: ProviderId = saved["provider_id"]
		candidates = await gateway.db.get_provider_descriptors(provider_id)
		nodes = await gateway.master_agent.orchestrator.resume_run(run_id, candidates=candidates)
		return {
			"run_id": run_id,
			"resumed": True,
			"tasks": [n.model_dump() for n in nodes],
		}

	@app.get("/v1/security/audit", dependencies=auth_dep)
	async def list_audit_events(session_id: str | None = None) -> list[dict[str, Any]]:
		return await gateway.db.get_audit_events(session_id)

	@app.get("/v1/sessions/{session_id}", dependencies=auth_dep)
	async def get_session(session_id: str) -> dict[str, object]:
		turns = await gateway.db.get_session_turns(session_id)
		usage = await gateway.get_usage_summary(session_id)
		return {
			"session_id": session_id,
			"turns": turns,
			"usage": usage.model_dump(),
		}

	@app.delete("/v1/sessions/{session_id}", dependencies=auth_dep)
	async def clear_session(session_id: str) -> dict[str, object]:
		await gateway.db.clear_session(session_id)
		return {"cleared": True, "session_id": session_id}

	@app.post("/v1/chat/stream", dependencies=auth_dep)
	async def stream_chat(body: GatewayChatRequest) -> StreamingResponse:
		async def ndjson_generator() -> AsyncIterator[bytes]:
			async for event in gateway.stream_chat(body):
				yield (event.model_dump_json() + "\n").encode("utf-8")

		return StreamingResponse(ndjson_generator(), media_type="application/x-ndjson")

	@app.post("/v1/chat/cancel/{request_id}", dependencies=auth_dep)
	async def cancel_chat(request_id: str) -> dict[str, object]:
		canceled = await gateway.cancel_stream(request_id)
		return {"request_id": request_id, "canceled": canceled}

	return app
