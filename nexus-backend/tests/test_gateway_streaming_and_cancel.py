"""Tests for ModelRouter isolation, intra-provider retries, live streaming, and cancellation."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from nexus_backend.api.routes import create_app
from nexus_backend.config import BackendConfig
from nexus_backend.model_gateway.adapters.base import AdapterStreamChunk, ProviderAdapter
from nexus_backend.model_gateway.capability_registry import CapabilityRegistry
from nexus_backend.model_gateway.errors import NoEligibleModelError, RateLimitError
from nexus_backend.model_gateway.gateway import ModelGateway
from nexus_backend.model_gateway.rate_limiter import RateLimitTracker
from nexus_backend.model_gateway.router import ModelRouter
from nexus_backend.model_gateway.schemas import (
	GatewayChatRequest,
	ModelDescriptor,
	ModelRequirements,
	ProviderId,
	UsageMetrics,
)
from nexus_backend.security.auth import CredentialVault, SessionAuthVerifier
from nexus_backend.security.redactor import SecretRedactor
from nexus_backend.storage.database import DatabaseManager


class _FakeAdapter(ProviderAdapter):
	def __init__(
		self,
		provider_id: ProviderId,
		models: list[ModelDescriptor],
		*,
		fail_first_model: bool = False,
		slow_stream: bool = False,
	) -> None:
		super().__init__(
			base_url="http://127.0.0.1:1",
			capability_registry=CapabilityRegistry(),
			rate_limiter=RateLimitTracker(),
		)
		self.provider_id = provider_id
		self._models = models
		self._fail_first_model = fail_first_model
		self._slow_stream = slow_stream
		self.attempted_models: list[str] = []

	async def discover_models(self, api_key: str) -> list[ModelDescriptor]:
		return list(self._models)

	async def stream_completion(
		self,
		api_key: str,
		request: GatewayChatRequest,
		model: ModelDescriptor,
	) -> AsyncIterator[AdapterStreamChunk]:
		self.attempted_models.append(model.model_id)
		if self._fail_first_model and len(self.attempted_models) == 1:
			raise RateLimitError(self.provider_id, "429 busy", retry_after_sec=0.05)

		if self._slow_stream:
			yield AdapterStreamChunk(kind="text_delta", text="partial ")
			await asyncio.sleep(5.0)
			yield AdapterStreamChunk(kind="text_delta", text="never")
			return

		yield AdapterStreamChunk(kind="thinking_delta", text="Planning...")
		yield AdapterStreamChunk(kind="text_delta", text=f"[{self.provider_id}:{model.model_id}] ")
		yield AdapterStreamChunk(kind="text_delta", text=f"Echo: {request.prompt}")
		yield AdapterStreamChunk(
			kind="usage",
			usage=UsageMetrics(
				model_id=model.model_id,
				input_tokens=100,
				output_tokens=25,
				total_tokens=125,
				estimated_cost_usd=0.0005,
				cost_provenance="verified_pricing",
				latency_ms=10,
			),
		)


def _model(
	provider_id: ProviderId,
	model_id: str,
	*,
	supports_tools: bool = True,
	supports_reasoning: bool = True,
	methods: list[str] | None = None,
) -> ModelDescriptor:
	return ModelDescriptor(
		provider_id=provider_id,
		model_id=model_id,
		display_name=model_id,
		context_window=200_000,
		max_output_tokens=32_000,
		supports_tools=supports_tools,
		supports_structured_output=True,
		supports_reasoning=supports_reasoning,
		supports_vision=True,
		metadata_provenance="verified_overlay",
		supported_generation_methods=methods or [],
	)


def test_router_never_crosses_provider_boundary_or_picks_non_chat() -> None:
	limiter = RateLimitTracker()
	router = ModelRouter(limiter)
	candidates = [
		_model("openai", "text-embedding-3-large"),
		_model("anthropic", "claude-sonnet-4-5-20250929"),
		_model("gemini", "imagen-3.0-generate-002", methods=["predict"]),
	]

	with pytest.raises(NoEligibleModelError):
		router.select_model(
			provider_id="openai",
			candidates=candidates,
			requirements=ModelRequirements(),
		)

	with pytest.raises(NoEligibleModelError):
		router.select_model(
			provider_id="gemini",
			candidates=candidates,
			requirements=ModelRequirements(),
		)

	decision = router.select_model(
		provider_id="anthropic",
		candidates=candidates,
		requirements=ModelRequirements(require_tools=True, require_reasoning=True),
	)
	assert decision.model.provider_id == "anthropic"
	assert decision.model.model_id == "claude-sonnet-4-5-20250929"


async def test_gateway_intra_provider_retry_and_live_provider_switch(tmp_path: Path) -> None:
	db_path = tmp_path / "gateway.sqlite3"
	db = DatabaseManager(db_path)
	vault = CredentialVault(SecretRedactor())
	config = BackendConfig(db_path=db_path)

	oai_adapter = _FakeAdapter(
		"openai",
		[
			_model("openai", "gpt-5-mini"),
			_model("openai", "gpt-4.1-mini"),
		],
		fail_first_model=True,
	)
	ant_adapter = _FakeAdapter(
		"anthropic",
		[_model("anthropic", "claude-sonnet-4-5-20250929")],
	)
	gem_adapter = _FakeAdapter(
		"gemini",
		[_model("gemini", "gemini-2.5-flash", methods=["generateContent"])],
	)

	gateway = ModelGateway(
		config=config,
		db=db,
		vault=vault,
		adapters={"openai": oai_adapter, "anthropic": ant_adapter, "gemini": gem_adapter},
	)

	await db.initialize()
	try:
		await gateway.connect_provider("openai", "sk-openai-fake-key-123456")
		await gateway.connect_provider("anthropic", "sk-ant-fake-key-123456")

		# First provider request hits 429 on first OpenAI candidate and falls back WITHIN OpenAI only.
		events_oai = [
			ev
			async for ev in gateway.stream_chat(
				GatewayChatRequest(
					request_id="req-1",
					session_id="sess-live",
					provider_id="openai",
					prompt="Hello OpenAI",
				)
			)
		]
		assert len(oai_adapter.attempted_models) == 2
		assert len(ant_adapter.attempted_models) == 0
		assert any(e.type == "text_delta" and e.delta == "Echo: Hello OpenAI" for e in events_oai)
		assert events_oai[-1].type == "done"

		# Switch immediately to Anthropic without restarting gateway.
		events_ant = [
			ev
			async for ev in gateway.stream_chat(
				GatewayChatRequest(
					request_id="req-2",
					session_id="sess-live",
					provider_id="anthropic",
					prompt="Hello Claude",
				)
			)
		]
		assert len(ant_adapter.attempted_models) == 1
		assert any(e.provider_id == "anthropic" and e.type == "done" for e in events_ant)

		summary = await gateway.get_usage_summary("sess-live")
		assert summary.total_requests == 2
		assert summary.total_tokens == 250
	finally:
		await db.close()


async def test_gateway_http_stream_and_cancellation(tmp_path: Path) -> None:
	db_path = tmp_path / "cancel.sqlite3"
	token = "cancel-test-session-token-1234567890"
	redactor = SecretRedactor()
	db = DatabaseManager(db_path)
	vault = CredentialVault(redactor)
	config = BackendConfig(db_path=db_path)

	slow_openai = _FakeAdapter("openai", [_model("openai", "gpt-5-mini")], slow_stream=True)
	gateway = ModelGateway(
		config=config,
		db=db,
		vault=vault,
		adapters={
			"openai": slow_openai,
			"anthropic": _FakeAdapter("anthropic", []),
			"gemini": _FakeAdapter("gemini", []),
		},
	)
	verifier = SessionAuthVerifier(token, redactor)
	app = create_app(gateway, verifier)

	await db.initialize()
	try:
		await gateway.connect_provider("openai", "sk-openai-cancel-key-123456")
		headers = {"Authorization": f"Bearer {token}"}
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			received_events: list[dict[str, object]] = []

			async def read_stream() -> None:
				async with client.stream(
					"POST",
					"/v1/chat/stream",
					headers=headers,
					json={
						"request_id": "req-cancel-1",
						"session_id": "sess-cancel",
						"provider_id": "openai",
						"prompt": "Slow work",
					},
				) as resp:
					assert resp.status_code == 200
					async for line in resp.aiter_lines():
						if line.strip():
							received_events.append(json.loads(line))

			stream_task = asyncio.create_task(read_stream())

			# Wait until the backend registers active task and emits partial text.
			for _ in range(50):
				if any(e.get("type") == "text_delta" for e in received_events):
					break
				await asyncio.sleep(0.02)

			cancel_resp = await client.post("/v1/chat/cancel/req-cancel-1", headers=headers)
			assert cancel_resp.status_code == 200
			assert cancel_resp.json()["canceled"] is True

			await asyncio.wait_for(stream_task, timeout=3.0)

			event_types = [e.get("type") for e in received_events]
			assert "routing" in event_types
			assert "text_delta" in event_types
			assert "canceled" in event_types
			assert "done" not in event_types

			turns = await db.get_session_turns("sess-cancel")
			assert any(t["role"] == "assistant" and t["status"] == "canceled" for t in turns)
	finally:
		await db.close()
