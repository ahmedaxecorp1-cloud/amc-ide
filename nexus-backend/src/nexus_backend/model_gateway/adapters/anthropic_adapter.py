"""Official Anthropic Claude Messages API & Models API adapter."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..errors import (
	AuthenticationError,
	ContextOverflowError,
	InvalidRequestError,
	ProviderOverloadedError,
	QuotaExhaustedError,
	RateLimitError,
	UpstreamTransportError,
)
from ..rate_limiter import parse_retry_after_seconds
from ..schemas import GatewayChatRequest, ModelDescriptor, ToolCall
from .base import AdapterStreamChunk, ProviderAdapter, extract_error_fields, iter_sse_events

ANTHROPIC_VERSION = "2023-06-01"


def _map_anthropic_error(status_code: int, message: str, code: str | None, retry_after: float | None) -> Exception:
	lower_msg = message.lower()
	lower_code = (code or "").lower()
	if status_code in (401, 403) or "authentication" in lower_code or "permission" in lower_code:
		return AuthenticationError("Anthropic Claude", message)
	if "credit" in lower_msg or "billing" in lower_msg:
		return QuotaExhaustedError("Anthropic Claude", message)
	if status_code == 429 or "rate_limit" in lower_code:
		return RateLimitError("Anthropic Claude", message, retry_after_sec=retry_after)
	if status_code in (500, 502, 503, 504, 529) or "overloaded" in lower_code:
		return ProviderOverloadedError("Anthropic Claude", message, retry_after_sec=retry_after)
	if "prompt is too long" in lower_msg or "context" in lower_msg and status_code == 400:
		return ContextOverflowError("Anthropic Claude", message)
	return InvalidRequestError("Anthropic Claude", message)


class AnthropicAdapter(ProviderAdapter):
	"""Official Anthropic integration using /v1/models and Messages API (/v1/messages)."""

	provider_id = "anthropic"

	def _headers(self, api_key: str) -> dict[str, str]:
		return {
			"x-api-key": api_key,
			"anthropic-version": ANTHROPIC_VERSION,
			"Content-Type": "application/json",
		}

	async def discover_models(self, api_key: str) -> list[ModelDescriptor]:
		headers = self._headers(api_key)
		models: list[ModelDescriptor] = []
		after_id: str | None = None

		try:
			async with self.create_client() as client:
				for _ in range(10):
					params: dict[str, Any] = {"limit": 100}
					if after_id:
						params["after_id"] = after_id
					resp = await client.get("/v1/models", headers=headers, params=params)
					if resp.status_code >= 400:
						msg, code, retry_delay = extract_error_fields(resp.content)
						retry_after = retry_delay or parse_retry_after_seconds(resp.headers.get("retry-after"))
						raise _map_anthropic_error(resp.status_code, msg, code, retry_after)

					payload = resp.json()
					items = payload.get("data", []) if isinstance(payload, dict) else []
					for item in items:
						if not isinstance(item, dict):
							continue
						model_id = str(item.get("id") or "").strip()
						if not model_id:
							continue
						models.append(
							self.capability_registry.enrich_model(
								provider_id="anthropic",
								model_id=model_id,
								display_name=str(item.get("display_name") or model_id),
								live_context_window=item.get("max_input_tokens"),
								live_max_output_tokens=item.get("max_output_tokens"),
							)
						)
					if not isinstance(payload, dict) or not payload.get("has_more"):
						break
					after_id = str(payload.get("last_id") or "")
					if not after_id:
						break
		except httpx.HTTPError as exc:
			raise UpstreamTransportError("Anthropic Claude", str(exc)) from exc

		return models

	def _build_messages_payload(self, request: GatewayChatRequest, model: ModelDescriptor) -> dict[str, Any]:
		system_parts: list[str] = []
		messages: list[dict[str, Any]] = []

		for msg in request.history:
			if msg.role == "system":
				if msg.content:
					system_parts.append(msg.content)
			elif msg.role == "user":
				messages.append({"role": "user", "content": [{"type": "text", "text": msg.content}]})
			elif msg.role == "assistant":
				blocks: list[dict[str, Any]] = []
				if msg.opaque_state and isinstance(msg.opaque_state.get("anthropic_thinking_blocks"), list):
					for blk in msg.opaque_state["anthropic_thinking_blocks"]:
						if isinstance(blk, dict):
							blocks.append(blk)
				if msg.content:
					blocks.append({"type": "text", "text": msg.content})
				for tc in msg.tool_calls:
					try:
						parsed_input = json.loads(tc.arguments_json or "{}")
					except json.JSONDecodeError:
						parsed_input = {}
					blocks.append(
						{
							"type": "tool_use",
							"id": tc.call_id,
							"name": tc.name,
							"input": parsed_input,
						}
					)
				if blocks:
					messages.append({"role": "assistant", "content": blocks})
			elif msg.role == "tool" and msg.tool_call_id:
				messages.append(
					{
						"role": "user",
						"content": [
							{
								"type": "tool_result",
								"tool_use_id": msg.tool_call_id,
								"content": msg.content,
							}
						],
					}
				)

		messages.append({"role": "user", "content": [{"type": "text", "text": request.prompt}]})

		max_tokens = min(request.max_output_tokens, model.max_output_tokens or request.max_output_tokens)
		payload: dict[str, Any] = {
			"model": model.model_id,
			"messages": messages,
			"max_tokens": max_tokens,
			"stream": True,
		}
		if system_parts:
			payload["system"] = "\n\n".join(system_parts)

		if request.tools:
			payload["tools"] = [
				{
					"name": t.name,
					"description": t.description,
					"input_schema": t.parameters or {"type": "object", "properties": {}},
				}
				for t in request.tools
			]

		# Extended thinking requires budget >= 1024, < max_tokens, and incompatible with forced tool_choice.
		if request.requirements.require_reasoning and model.supports_reasoning and max_tokens > 1024:
			budget = min(2048, max_tokens - 256)
			if budget >= 1024:
				payload["thinking"] = {"type": "enabled", "budget_tokens": budget}

		if request.structured_output is not None:
			payload["output_config"] = {
				"format": {
					"type": "json_schema",
					"schema": request.structured_output.json_schema,
				}
			}
		return payload

	async def stream_completion(
		self,
		api_key: str,
		request: GatewayChatRequest,
		model: ModelDescriptor,
	) -> AsyncIterator[AdapterStreamChunk]:
		headers = self._headers(api_key)
		payload = self._build_messages_payload(request, model)
		started_ns = time.monotonic_ns()
		blocks: dict[int, dict[str, Any]] = {}
		thinking_blocks: list[dict[str, Any]] = []
		accumulated_text: list[str] = []
		usage_counts = {
			"input_tokens": 0,
			"output_tokens": 0,
			"cache_creation_input_tokens": 0,
			"cache_read_input_tokens": 0,
		}

		try:
			async with self.create_client() as client:
				async with client.stream("POST", "/v1/messages", headers=headers, json=payload) as resp:
					self.rate_limiter.update_from_headers("anthropic", model.model_id, dict(resp.headers))
					if resp.status_code >= 400:
						body = await resp.aread()
						msg, code, retry_delay = extract_error_fields(body)
						retry_after = retry_delay or parse_retry_after_seconds(resp.headers.get("retry-after"))
						err = _map_anthropic_error(resp.status_code, msg, code, retry_after)
						if isinstance(err, (RateLimitError, ProviderOverloadedError)) and retry_after is not None:
							self.rate_limiter.record_cooldown("anthropic", model.model_id, retry_after)
						raise err

					async for event_name, event_data in iter_sse_events(resp):
						etype = str(event_data.get("type") or event_name or "")
						if etype == "message_start":
							msg_obj = event_data.get("message")
							if isinstance(msg_obj, dict) and isinstance(msg_obj.get("usage"), dict):
								u = msg_obj["usage"]
								usage_counts["input_tokens"] = int(u.get("input_tokens") or 0)
								usage_counts["cache_creation_input_tokens"] = int(u.get("cache_creation_input_tokens") or 0)
								usage_counts["cache_read_input_tokens"] = int(u.get("cache_read_input_tokens") or 0)
						elif etype == "content_block_start":
							idx = int(event_data.get("index") or 0)
							cb = event_data.get("content_block")
							if isinstance(cb, dict):
								cb_type = str(cb.get("type") or "text")
								blocks[idx] = {
									"type": cb_type,
									"id": str(cb.get("id") or ""),
									"name": str(cb.get("name") or ""),
									"text": str(cb.get("text") or ""),
									"thinking": str(cb.get("thinking") or ""),
									"signature": str(cb.get("signature") or ""),
									"partial_json": [],
								}
						elif etype == "content_block_delta":
							idx = int(event_data.get("index") or 0)
							delta = event_data.get("delta")
							if not isinstance(delta, dict):
								continue
							dtype = str(delta.get("type") or "")
							block = blocks.get(idx)
							if dtype == "text_delta":
								chunk = str(delta.get("text") or "")
								if chunk:
									accumulated_text.append(chunk)
									yield AdapterStreamChunk(kind="text_delta", text=chunk)
							elif dtype == "thinking_delta":
								chunk = str(delta.get("thinking") or "")
								if block is not None:
									block["thinking"] += chunk
								if chunk:
									yield AdapterStreamChunk(kind="thinking_delta", text=chunk)
							elif dtype == "signature_delta" and block is not None:
								block["signature"] += str(delta.get("signature") or "")
							elif dtype == "input_json_delta" and block is not None:
								block["partial_json"].append(str(delta.get("partial_json") or ""))
						elif etype == "content_block_stop":
							idx = int(event_data.get("index") or 0)
							block = blocks.pop(idx, None)
							if block is not None:
								if block["type"] == "tool_use":
									args_raw = "".join(block["partial_json"]).strip() or "{}"
									yield AdapterStreamChunk(
										kind="tool_call",
										tool_call=ToolCall(
											call_id=block["id"],
											name=block["name"],
											arguments_json=args_raw,
										),
									)
								elif block["type"] == "thinking":
									thinking_blocks.append(
										{
											"type": "thinking",
											"thinking": block["thinking"],
											"signature": block["signature"],
										}
									)
						elif etype == "message_delta":
							u = event_data.get("usage")
							if isinstance(u, dict) and u.get("output_tokens") is not None:
								usage_counts["output_tokens"] = int(u.get("output_tokens") or 0)
						elif etype == "error":
							err_obj = event_data.get("error") or {}
							msg = str(err_obj.get("message") if isinstance(err_obj, dict) else "Anthropic stream error")
							code = str(err_obj.get("type")) if isinstance(err_obj, dict) and err_obj.get("type") else None
							raise _map_anthropic_error(500 if code == "overloaded_error" else 400, msg, code, None)
						elif etype == "message_stop":
							if thinking_blocks:
								yield AdapterStreamChunk(
									kind="opaque_state",
									opaque_state={"anthropic_thinking_blocks": thinking_blocks},
								)
							if request.structured_output is not None and accumulated_text:
								joined = "".join(accumulated_text).strip()
								try:
									json.loads(joined)
									yield AdapterStreamChunk(kind="structured_output", structured_output_json=joined)
								except json.JSONDecodeError:
									pass
							latency_ms = int((time.monotonic_ns() - started_ns) / 1_000_000)
							total_in = (
								usage_counts["input_tokens"]
								+ usage_counts["cache_creation_input_tokens"]
								+ usage_counts["cache_read_input_tokens"]
							)
							usage = self.capability_registry.compute_usage_cost(
								model,
								input_tokens=total_in,
								output_tokens=usage_counts["output_tokens"],
								cached_input_tokens=usage_counts["cache_read_input_tokens"],
								reasoning_tokens=0,
								total_tokens=total_in + usage_counts["output_tokens"],
								latency_ms=latency_ms,
							)
							yield AdapterStreamChunk(kind="usage", usage=usage)
		except httpx.HTTPError as exc:
			raise UpstreamTransportError("Anthropic Claude", str(exc)) from exc
