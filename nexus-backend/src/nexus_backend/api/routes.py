"""Authenticated FastAPI routes exposed exclusively over local 127.0.0.1."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse

from .. import __version__
from ..model_gateway.gateway import ModelGateway
from ..model_gateway.schemas import (
	ConnectProviderRequest,
	GatewayChatRequest,
	ProviderConnectionStatus,
	ProviderId,
)
from ..security.auth import SessionAuthVerifier


def create_app(gateway: ModelGateway, auth_verifier: SessionAuthVerifier) -> FastAPI:
	"""Construct the bearer-authenticated FastAPI application."""

	@asynccontextmanager
	async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
		await gateway.db.initialize()
		try:
			yield
		finally:
			await gateway.db.close()

	app = FastAPI(title="NEXUS IDE Model Gateway", version=__version__, lifespan=lifespan)
	auth_dep = [Depends(auth_verifier)]

	@app.get("/v1/health", dependencies=auth_dep)
	async def get_health() -> dict[str, object]:
		statuses = await gateway.get_all_statuses()
		usage = await gateway.get_usage_summary()
		return {
			"phase": 2,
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
