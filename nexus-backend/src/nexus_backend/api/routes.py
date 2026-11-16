"""Authenticated FastAPI routes exposed exclusively over local 127.0.0.1."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..agent_registry.schemas import AgentSpecification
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
from ..security.auth import SessionAuthVerifier
from ..security.policy import ExecutionBudget


class MasterPlanRequest(BaseModel):
	"""Payload accepted by POST /v1/master/plan and POST /v1/master/execute."""

	session_id: str
	provider_id: ProviderId
	prompt: str
	workspace_root: str | None = None
	context_paths: list[str] = Field(default_factory=list)
	budget: ExecutionBudget | None = None


def create_app(gateway: ModelGateway, auth_verifier: SessionAuthVerifier) -> FastAPI:
	"""Construct the bearer-authenticated FastAPI application."""

	@asynccontextmanager
	async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
		await gateway.db.initialize()
		try:
			yield
		finally:
			await gateway.db.close()

	app = FastAPI(title="NEXUS IDE Model Gateway & Master Agent", version=__version__, lifespan=lifespan)
	auth_dep = [Depends(auth_verifier)]

	@app.get("/v1/health", dependencies=auth_dep)
	async def get_health() -> dict[str, object]:
		statuses = await gateway.get_all_statuses()
		usage = await gateway.get_usage_summary()
		return {
			"phase": 3,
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
	async def list_specialists() -> list[AgentSpecification]:
		return gateway.master_agent.catalog.list_specialists()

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
