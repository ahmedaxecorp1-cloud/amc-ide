"""Mocked HTTP/SSE adapter tests covering OpenAI, Anthropic Claude, and Google Gemini."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from nexus_backend.model_gateway.adapters.anthropic_adapter import AnthropicAdapter
from nexus_backend.model_gateway.adapters.gemini_adapter import GeminiAdapter, sanitize_gemini_schema
from nexus_backend.model_gateway.adapters.openai_adapter import OpenAIAdapter
from nexus_backend.model_gateway.capability_registry import CapabilityRegistry
from nexus_backend.model_gateway.errors import (
	AuthenticationError,
	ContextOverflowError,
	ProviderOverloadedError,
	QuotaExhaustedError,
	RateLimitError,
)
from nexus_backend.model_gateway.rate_limiter import RateLimitTracker
from nexus_backend.model_gateway.schemas import (
	ChatMessage,
	GatewayChatRequest,
	ModelRequirements,
	StructuredOutputSpec,
	ToolCall,
	ToolDefinition,
)


def _sse_bytes(events: list[tuple[str | None, dict[str, Any] | str]]) -> bytes:
	chunks: list[str] = []
	for event_name, payload in events:
		if event_name:
			chunks.append(f"event: {event_name}\n")
		if isinstance(payload, str):
			chunks.append(f"data: {payload}\n\n")
		else:
			chunks.append(f"data: {json.dumps(payload)}\n\n")
	return "".join(chunks).encode("utf-8")


async def test_openai_adapter_discovery_streaming_tools_and_errors() -> None:
	captured_requests: list[tuple[str, str, dict[str, str], dict[str, Any] | None]] = []

	def handler(request: httpx.Request) -> httpx.Response:
		body = json.loads(request.content.decode("utf-8")) if request.content else None
		captured_requests.append((request.method, str(request.url), dict(request.headers), body))

		if request.url.path == "/v1/models":
			if request.headers.get("authorization") != "Bearer sk-openai-good-123456":
				return httpx.Response(
					401,
					json={"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}},
				)
			return httpx.Response(
				200,
				json={
					"data": [
						{"id": "gpt-5-mini"},
						{"id": "custom-unverified-model"},
					]
				},
			)

		if request.url.path == "/v1/responses":
			if body and body.get("input", [{}])[-1].get("content") == "trigger_quota":
				return httpx.Response(
					429,
					json={"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}},
				)
			if body and body.get("input", [{}])[-1].get("content") == "trigger_rate":
				return httpx.Response(
					429,
					headers={"retry-after": "3"},
					json={"error": {"message": "Rate limit exceeded", "code": "rate_limit_exceeded"}},
				)
			if body and body.get("input", [{}])[-1].get("content") == "trigger_context":
				return httpx.Response(
					400,
					json={"error": {"message": "maximum context length exceeded", "code": "context_length_exceeded"}},
				)

			sse = _sse_bytes(
				[
					(None, {"type": "response.reasoning_summary_text.delta", "delta": "Checking symbols..."}),
					(None, {"type": "response.output_text.delta", "delta": '{"answer":'}),
					(None, {"type": "response.output_text.delta", "delta": '"ok"}'}),
					(
						None,
						{
							"type": "response.output_item.added",
							"item": {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "read_file", "arguments": ""},
						},
					),
					(None, {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "delta": '{"path":'}),
					(None, {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "delta": '"a.ts"}'}),
					(
						None,
						{
							"type": "response.output_item.done",
							"item": {
								"type": "function_call",
								"id": "fc_1",
								"call_id": "call_1",
								"name": "read_file",
								"arguments": '{"path":"a.ts"}',
							},
						},
					),
					(
						None,
						{
							"type": "response.output_item.done",
							"item": {"type": "reasoning", "id": "rs_1", "encrypted_content": "opaque_blob_1"},
						},
					),
					(
						None,
						{
							"type": "response.completed",
							"response": {
								"usage": {
									"input_tokens": 1000,
									"output_tokens": 500,
									"total_tokens": 1500,
									"input_tokens_details": {"cached_tokens": 200},
									"output_tokens_details": {"reasoning_tokens": 100},
								}
							},
						},
					),
				]
			)
			return httpx.Response(
				200,
				headers={
					"content-type": "text/event-stream",
					"x-ratelimit-remaining-requests": "99",
					"x-ratelimit-limit-requests": "100",
				},
				content=sse,
			)

		return httpx.Response(404)

	registry = CapabilityRegistry()
	rate_limiter = RateLimitTracker()
	adapter = OpenAIAdapter(
		base_url="https://api.openai.com",
		capability_registry=registry,
		rate_limiter=rate_limiter,
		transport=httpx.MockTransport(handler),
	)

	with pytest.raises(AuthenticationError):
		await adapter.discover_models("sk-openai-bad-key")

	models = await adapter.discover_models("sk-openai-good-123456")
	assert len(models) == 2
	gpt5 = next(m for m in models if m.model_id == "gpt-5-mini")
	custom = next(m for m in models if m.model_id == "custom-unverified-model")
	assert gpt5.metadata_provenance == "verified_overlay"
	assert gpt5.supports_tools is True
	assert custom.metadata_provenance == "unknown"
	assert custom.supports_tools is None

	req = GatewayChatRequest(
		request_id="req-oai-1",
		session_id="sess-oai",
		provider_id="openai",
		prompt="Inspect file",
		tools=[ToolDefinition(name="read_file", parameters={"type": "object", "properties": {"path": {"type": "string"}}})],
		structured_output=StructuredOutputSpec(json_schema={"type": "object", "properties": {"answer": {"type": "string"}}}),
		requirements=ModelRequirements(require_tools=True, require_reasoning=True, reasoning_effort="high"),
	)
	chunks = [c async for c in adapter.stream_completion("sk-openai-good-123456", req, gpt5)]

	kinds = [c.kind for c in chunks]
	assert "thinking_delta" in kinds
	assert "text_delta" in kinds
	assert "tool_call" in kinds
	assert "opaque_state" in kinds
	assert "structured_output" in kinds
	assert "usage" in kinds

	tool_chunk = next(c for c in chunks if c.kind == "tool_call")
	assert tool_chunk.tool_call is not None
	assert tool_chunk.tool_call.name == "read_file"
	assert json.loads(tool_chunk.tool_call.arguments_json) == {"path": "a.ts"}

	usage_chunk = next(c for c in chunks if c.kind == "usage")
	assert usage_chunk.usage is not None
	assert usage_chunk.usage.cost_provenance == "verified_pricing"
	assert usage_chunk.usage.estimated_cost_usd is not None
	assert usage_chunk.usage.reasoning_tokens == 100

	sent_body = captured_requests[-1][3]
	assert sent_body is not None
	assert sent_body["store"] is False
	assert sent_body["reasoning"] == {"effort": "high"}
	assert sent_body["include"] == ["reasoning.encrypted_content"]
	assert rate_limiter.get_snapshot("openai", "gpt-5-mini").remaining_requests == 99  # type: ignore[union-attr]

	# Unknown pricing keeps cost null & provenance unknown.
	unknown_chunks = [c async for c in adapter.stream_completion("sk-openai-good-123456", req, custom)]
	unknown_usage = next(c for c in unknown_chunks if c.kind == "usage").usage
	assert unknown_usage is not None
	assert unknown_usage.estimated_cost_usd is None
	assert unknown_usage.cost_provenance == "unknown"

	with pytest.raises(QuotaExhaustedError):
		_ = [c async for c in adapter.stream_completion("sk-openai-good-123456", req.model_copy(update={"prompt": "trigger_quota"}), gpt5)]

	with pytest.raises(RateLimitError) as rate_err:
		_ = [c async for c in adapter.stream_completion("sk-openai-good-123456", req.model_copy(update={"prompt": "trigger_rate"}), gpt5)]
	assert rate_err.value.retry_after_sec == pytest.approx(3.0)
	assert rate_limiter.is_in_cooldown("openai", "gpt-5-mini") is True

	with pytest.raises(ContextOverflowError):
		_ = [c async for c in adapter.stream_completion("sk-openai-good-123456", req.model_copy(update={"prompt": "trigger_context"}), gpt5)]


async def test_anthropic_adapter_discovery_streaming_signature_and_529() -> None:
	captured_headers: list[dict[str, str]] = []
	captured_bodies: list[dict[str, Any]] = []

	def handler(request: httpx.Request) -> httpx.Response:
		captured_headers.append(dict(request.headers))
		if request.content:
			captured_bodies.append(json.loads(request.content.decode("utf-8")))

		if request.url.path == "/v1/models":
			if request.url.params.get("after_id") == "cursor_1":
				return httpx.Response(
					200,
					json={
						"data": [
							{
								"id": "claude-haiku-4-5-20251001",
								"display_name": "Claude Haiku 4.5",
								"max_input_tokens": 200_000,
								"max_output_tokens": 64_000,
							}
						],
						"has_more": False,
					},
				)
			return httpx.Response(
				200,
				json={
					"data": [
						{
							"id": "claude-sonnet-4-5-20250929",
							"display_name": "Claude Sonnet 4.5",
							"max_input_tokens": 200_000,
							"max_output_tokens": 64_000,
						}
					],
					"has_more": True,
					"last_id": "cursor_1",
				},
			)

		if request.url.path == "/v1/messages":
			req_json = json.loads(request.content.decode("utf-8"))
			if req_json["messages"][-1]["content"][0]["text"] == "overload":
				return httpx.Response(
					529,
					headers={"retry-after": "2"},
					json={"error": {"type": "overloaded_error", "message": "Overloaded"}},
				)

			sse = _sse_bytes(
				[
					(
						"message_start",
						{
							"type": "message_start",
							"message": {
								"usage": {
									"input_tokens": 500,
									"cache_creation_input_tokens": 50,
									"cache_read_input_tokens": 100,
								}
							},
						},
					),
					("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}}),
					("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Step 1 "}}),
					("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig_abc123"}}),
					("content_block_stop", {"type": "content_block_stop", "index": 0}),
					("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
					("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": '{"status":"done"}'}}),
					("content_block_stop", {"type": "content_block_stop", "index": 1}),
					("content_block_start", {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "search"}}),
					("content_block_delta", {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"q":"nexus"}'}}),
					("content_block_stop", {"type": "content_block_stop", "index": 2}),
					("message_delta", {"type": "message_delta", "usage": {"output_tokens": 120}}),
					("message_stop", {"type": "message_stop"}),
				]
			)
			return httpx.Response(200, content=sse)

		return httpx.Response(404)

	adapter = AnthropicAdapter(
		base_url="https://api.anthropic.com",
		capability_registry=CapabilityRegistry(),
		rate_limiter=RateLimitTracker(),
		transport=httpx.MockTransport(handler),
	)

	models = await adapter.discover_models("sk-ant-test-123456")
	assert len(models) == 2
	assert captured_headers[0]["x-api-key"] == "sk-ant-test-123456"
	assert captured_headers[0]["anthropic-version"] == "2023-06-01"
	sonnet = models[0]
	assert sonnet.metadata_provenance == "live_api"

	req = GatewayChatRequest(
		request_id="req-ant-1",
		session_id="sess-ant",
		provider_id="anthropic",
		prompt="Run check",
		history=[
			ChatMessage(role="system", content="You are NEXUS."),
			ChatMessage(
				role="assistant",
				content="Prior thought",
				opaque_state={
					"anthropic_thinking_blocks": [
						{"type": "thinking", "thinking": "old", "signature": "sig_prev"}
					]
				},
			),
		],
		tools=[ToolDefinition(name="search", parameters={"type": "object", "properties": {"q": {"type": "string"}}})],
		structured_output=StructuredOutputSpec(json_schema={"type": "object", "properties": {"status": {"type": "string"}}}),
		requirements=ModelRequirements(require_reasoning=True),
	)

	chunks = [c async for c in adapter.stream_completion("sk-ant-test-123456", req, sonnet)]
	opaque = next(c for c in chunks if c.kind == "opaque_state")
	assert opaque.opaque_state["anthropic_thinking_blocks"][0]["signature"] == "sig_abc123"
	tool = next(c for c in chunks if c.kind == "tool_call")
	assert tool.tool_call is not None and tool.tool_call.call_id == "toolu_1"
	struct = next(c for c in chunks if c.kind == "structured_output")
	assert json.loads(struct.structured_output_json or "{}") == {"status": "done"}
	usage = next(c for c in chunks if c.kind == "usage").usage
	assert usage is not None and usage.input_tokens == 650 and usage.output_tokens == 120
	assert captured_bodies[-1]["thinking"] == {"type": "enabled", "budget_tokens": 2048}

	with pytest.raises(ProviderOverloadedError):
		_ = [
			c
			async for c in adapter.stream_completion(
				"sk-ant-test-123456",
				req.model_copy(update={"prompt": "overload"}),
				sonnet,
			)
		]


async def test_gemini_adapter_header_only_auth_schema_sanitization_and_retryinfo() -> None:
	seen_urls: list[str] = []
	seen_headers: list[dict[str, str]] = []
	seen_payloads: list[dict[str, Any]] = []

	sanitized = sanitize_gemini_schema(
		{
			"type": "object",
			"additionalProperties": False,
			"properties": {
				"name": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "target"},
				"items": {"type": "array", "items": {"type": "integer"}},
			},
			"required": ["name"],
		}
	)
	assert sanitized["type"] == "OBJECT"
	assert "additionalProperties" not in sanitized
	assert sanitized["properties"]["name"] == {"type": "STRING", "nullable": True, "description": "target"}
	assert sanitized["properties"]["items"]["items"] == {"type": "INTEGER"}

	def handler(request: httpx.Request) -> httpx.Response:
		seen_urls.append(str(request.url))
		seen_headers.append(dict(request.headers))
		if request.content:
			seen_payloads.append(json.loads(request.content.decode("utf-8")))

		if request.url.path == "/v1beta/models":
			assert "key" not in request.url.params
			assert request.headers.get("x-goog-api-key") == "AIzaFakeGeminiHeaderOnly123456"
			return httpx.Response(
				200,
				json={
					"models": [
						{
							"name": "models/gemini-2.5-flash",
							"displayName": "Gemini 2.5 Flash",
							"inputTokenLimit": 1_048_576,
							"outputTokenLimit": 65_536,
							"thinking": True,
							"supportedGenerationMethods": ["generateContent", "countTokens"],
						},
						{
							"name": "models/text-embedding-004",
							"displayName": "Embedding",
							"supportedGenerationMethods": ["embedContent"],
						},
					]
				},
			)

		if request.url.path == "/v1beta/models/gemini-2.5-flash:streamGenerateContent":
			assert "key" not in request.url.params
			req_json = json.loads(request.content.decode("utf-8"))
			last_text = req_json["contents"][-1]["parts"][0]["text"]
			if last_text == "trigger_retryinfo":
				return httpx.Response(
					429,
					json={
						"error": {
							"code": 429,
							"status": "RESOURCE_EXHAUSTED",
							"message": "Quota exceeded",
							"details": [
								{
									"@type": "type.googleapis.com/google.rpc.RetryInfo",
									"retryDelay": "2.5s",
								}
							],
						}
					},
				)

			sse = _sse_bytes(
				[
					(
						None,
						{
							"candidates": [
								{
									"content": {
										"parts": [
											{"text": "Analyzing schema...", "thought": True},
											{"text": '{"ok":true}'},
											{
												"functionCall": {"name": "list_dir", "args": {"dir": "src"}},
												"thoughtSignature": "gem_sig_xyz",
											},
										]
									}
								}
							],
							"usageMetadata": {
								"promptTokenCount": 300,
								"candidatesTokenCount": 40,
								"thoughtsTokenCount": 20,
								"cachedContentTokenCount": 50,
								"totalTokenCount": 360,
							},
						},
					)
				]
			)
			return httpx.Response(200, content=sse)

		return httpx.Response(404)

	rate_limiter = RateLimitTracker()
	adapter = GeminiAdapter(
		base_url="https://generativelanguage.googleapis.com",
		capability_registry=CapabilityRegistry(),
		rate_limiter=rate_limiter,
		transport=httpx.MockTransport(handler),
	)

	models = await adapter.discover_models("AIzaFakeGeminiHeaderOnly123456")
	assert len(models) == 2
	flash = models[0]
	assert flash.model_id == "gemini-2.5-flash"
	assert flash.supports_reasoning is True

	req = GatewayChatRequest(
		request_id="req-gem-1",
		session_id="sess-gem",
		provider_id="gemini",
		prompt="Inspect src",
		history=[
			ChatMessage(
				role="assistant",
				content="",
				tool_calls=[
					ToolCall(
						call_id="c1",
						name="prev_tool",
						arguments_json='{"x":1}',
						opaque_thought_signature="sig_turn_0",
					)
				],
			)
		],
		tools=[
			ToolDefinition(
				name="list_dir",
				parameters={"anyOf": [{"type": "object", "properties": {"dir": {"type": "string"}}}, {"type": "null"}]},
			)
		],
		structured_output=StructuredOutputSpec(json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}}),
	)

	chunks = [c async for c in adapter.stream_completion("AIzaFakeGeminiHeaderOnly123456", req, flash)]
	for url in seen_urls:
		assert "key=" not in url
		assert "AIza" not in url

	assert seen_payloads[-1]["contents"][0]["parts"][0]["thoughtSignature"] == "sig_turn_0"
	assert seen_payloads[-1]["generationConfig"]["responseMimeType"] == "application/json"

	tool = next(c for c in chunks if c.kind == "tool_call").tool_call
	assert tool is not None and tool.opaque_thought_signature == "gem_sig_xyz"
	usage = next(c for c in chunks if c.kind == "usage").usage
	assert usage is not None and usage.reasoning_tokens == 20 and usage.output_tokens == 60

	with pytest.raises(RateLimitError) as retry_exc:
		_ = [
			c
			async for c in adapter.stream_completion(
				"AIzaFakeGeminiHeaderOnly123456",
				req.model_copy(update={"prompt": "trigger_retryinfo"}),
				flash,
			)
		]
	assert retry_exc.value.retry_after_sec == pytest.approx(2.5)
