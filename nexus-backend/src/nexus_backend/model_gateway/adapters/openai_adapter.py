"""Official OpenAI Responses API & Models API adapter."""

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


def _map_openai_error(status_code: int, message: str, code: str | None, retry_after: float | None) -> Exception:
	lower_msg = message.lower()
	lower_code = (code or "").lower()
	if status_code in (401, 403) or "invalid_api_key" in lower_code:
		return AuthenticationError("OpenAI", message)
	if "insufficient_quota" in lower_code or "quota" in lower_msg and status_code == 429:
		return QuotaExhaustedError("OpenAI", message)
	if status_code == 429 or "rate_limit" in lower_code:
		return RateLimitError("OpenAI", message, retry_after_sec=retry_after)
	if status_code in (500, 502, 503, 504):
		return ProviderOverloadedError("OpenAI", message, retry_after_sec=retry_after)
	if "context_length" in lower_code or "maximum context length" in lower_msg:
		return ContextOverflowError("OpenAI", message)
	return InvalidRequestError("OpenAI", message)


class OpenAIAdapter(ProviderAdapter):
	"""Official OpenAI integration using /v1/models and Responses API (/v1/responses)."""

	provider_id = "openai"

	async def discover_models(self, api_key: str) -> list[ModelDescriptor]:
		headers = {"Authorization": f"Bearer {api_key}"}
		try:
			async with self.create_client() as client:
				resp = await client.get("/v1/models", headers=headers)
		except httpx.HTTPError as exc:
			raise UpstreamTransportError("OpenAI", str(exc)) from exc

		if resp.status_code >= 400:
			msg, code, retry_delay = extract_error_fields(resp.content)
			retry_after = retry_delay or parse_retry_after_seconds(resp.headers.get("retry-after"))
			raise _map_openai_error(resp.status_code, msg, code, retry_after)

		payload = resp.json()
		raw_items = payload.get("data", []) if isinstance(payload, dict) else []
		models: list[ModelDescriptor] = []
		for item in raw_items:
			if not isinstance(item, dict):
				continue
			model_id = str(item.get("id") or "").strip()
			if not model_id:
				continue
			models.append(
				self.capability_registry.enrich_model(
					provider_id="openai",
					model_id=model_id,
					display_name=model_id,
				)
			)
		return models

	def _build_responses_payload(self, request: GatewayChatRequest, model: ModelDescriptor) -> dict[str, Any]:
		input_items: list[dict[str, Any]] = []
		for msg in request.history:
			if msg.role == "system":
				input_items.append({"role": "system", "content": msg.content})
			elif msg.role == "user":
				input_items.append({"role": "user", "content": msg.content})
			elif msg.role == "assistant":
				if msg.opaque_state and isinstance(msg.opaque_state.get("openai_reasoning_items"), list):
					for item in msg.opaque_state["openai_reasoning_items"]:
						if isinstance(item, dict):
							input_items.append(item)
				if msg.content:
					input_items.append({"role": "assistant", "content": msg.content})
				for tc in msg.tool_calls:
					input_items.append(
						{
							"type": "function_call",
							"call_id": tc.call_id,
							"name": tc.name,
							"arguments": tc.arguments_json,
						}
					)
			elif msg.role == "tool" and msg.tool_call_id:
				input_items.append(
					{
						"type": "function_call_output",
						"call_id": msg.tool_call_id,
						"output": msg.content,
					}
				)

		input_items.append({"role": "user", "content": request.prompt})

		payload: dict[str, Any] = {
			"model": model.model_id,
			"input": input_items,
			"stream": True,
			"store": False,
			"max_output_tokens": min(request.max_output_tokens, model.max_output_tokens or request.max_output_tokens),
		}

		if model.supports_reasoning:
			payload["reasoning"] = {"effort": request.requirements.reasoning_effort}
			payload["include"] = ["reasoning.encrypted_content"]

		if request.tools:
			payload["tools"] = [
				{
					"type": "function",
					"name": t.name,
					"description": t.description,
					"parameters": t.parameters,
					"strict": t.strict,
				}
				for t in request.tools
			]

		if request.structured_output is not None:
			payload["text"] = {
				"format": {
					"type": "json_schema",
					"name": request.structured_output.name,
					"schema": request.structured_output.json_schema,
					"strict": request.structured_output.strict,
				}
			}
		return payload

	async def stream_completion(
		self,
		api_key: str,
		request: GatewayChatRequest,
		model: ModelDescriptor,
	) -> AsyncIterator[AdapterStreamChunk]:
		headers = {
			"Authorization": f"Bearer {api_key}",
			"Content-Type": "application/json",
		}
		payload = self._build_responses_payload(request, model)
		started_ns = time.monotonic_ns()
		pending_calls: dict[str, dict[str, str]] = {}
		reasoning_items: list[dict[str, Any]] = []
		accumulated_text: list[str] = []

		try:
			async with self.create_client() as client:
				async with client.stream("POST", "/v1/responses", headers=headers, json=payload) as resp:
					self.rate_limiter.update_from_headers("openai", model.model_id, dict(resp.headers))
					if resp.status_code >= 400:
						body = await resp.aread()
						msg, code, retry_delay = extract_error_fields(body)
						retry_after = retry_delay or parse_retry_after_seconds(resp.headers.get("retry-after"))
						err = _map_openai_error(resp.status_code, msg, code, retry_after)
						if isinstance(err, RateLimitError) and retry_after is not None:
							self.rate_limiter.record_cooldown("openai", model.model_id, retry_after)
						raise err

					async for event_name, event_data in iter_sse_events(resp):
						etype = str(event_data.get("type") or event_name or "")
						if etype == "response.output_text.delta":
							delta = str(event_data.get("delta") or "")
							if delta:
								accumulated_text.append(delta)
								yield AdapterStreamChunk(kind="text_delta", text=delta)
						elif etype == "response.reasoning_summary_text.delta":
							delta = str(event_data.get("delta") or "")
							if delta:
								yield AdapterStreamChunk(kind="thinking_delta", text=delta)
						elif etype == "response.output_item.added":
							item = event_data.get("item")
							if isinstance(item, dict) and item.get("type") == "function_call":
								item_id = str(item.get("id") or item.get("call_id") or "")
								pending_calls[item_id] = {
									"call_id": str(item.get("call_id") or item_id),
									"name": str(item.get("name") or ""),
									"arguments": str(item.get("arguments") or ""),
								}
						elif etype == "response.function_call_arguments.delta":
							item_id = str(event_data.get("item_id") or "")
							if item_id in pending_calls:
								pending_calls[item_id]["arguments"] += str(event_data.get("delta") or "")
						elif etype == "response.output_item.done":
							item = event_data.get("item")
							if isinstance(item, dict):
								if item.get("type") == "function_call":
									item_id = str(item.get("id") or item.get("call_id") or "")
									meta = pending_calls.pop(item_id, None)
									args_json = str(item.get("arguments") or (meta["arguments"] if meta else "{}"))
									yield AdapterStreamChunk(
										kind="tool_call",
										tool_call=ToolCall(
											call_id=str(item.get("call_id") or (meta["call_id"] if meta else item_id)),
											name=str(item.get("name") or (meta["name"] if meta else "")),
											arguments_json=args_json or "{}",
										),
									)
								elif item.get("type") == "reasoning" and "encrypted_content" in item:
									reasoning_items.append(item)
						elif etype == "response.failed":
							response_obj = event_data.get("response") or {}
							err_obj = response_obj.get("error") if isinstance(response_obj, dict) else {}
							msg = str(err_obj.get("message") if isinstance(err_obj, dict) else "OpenAI response failed")
							code = str(err_obj.get("code")) if isinstance(err_obj, dict) and err_obj.get("code") else None
							raise _map_openai_error(400, msg, code, None)
						elif etype == "error":
							msg = str(event_data.get("message") or "OpenAI stream error")
							code = str(event_data.get("code")) if event_data.get("code") else None
							raise _map_openai_error(400, msg, code, None)
						elif etype == "response.completed":
							if reasoning_items:
								yield AdapterStreamChunk(
									kind="opaque_state",
									opaque_state={"openai_reasoning_items": reasoning_items},
								)
							if request.structured_output is not None and accumulated_text:
								joined = "".join(accumulated_text).strip()
								try:
									json.loads(joined)
									yield AdapterStreamChunk(kind="structured_output", structured_output_json=joined)
								except json.JSONDecodeError:
									pass
							response_obj = event_data.get("response")
							usage_obj = response_obj.get("usage") if isinstance(response_obj, dict) else None
							latency_ms = int((time.monotonic_ns() - started_ns) / 1_000_000)
							usage = self._parse_usage(model, usage_obj, latency_ms)
							yield AdapterStreamChunk(kind="usage", usage=usage)
		except httpx.HTTPError as exc:
			raise UpstreamTransportError("OpenAI", str(exc)) from exc

	def _parse_usage(self, model: ModelDescriptor, usage_obj: Any, latency_ms: int):
		if not isinstance(usage_obj, dict):
			usage_obj = {}
		input_tokens = int(usage_obj.get("input_tokens") or 0)
		output_tokens = int(usage_obj.get("output_tokens") or 0)
		total_tokens = int(usage_obj.get("total_tokens") or (input_tokens + output_tokens))
		in_details = usage_obj.get("input_tokens_details")
		cached_tokens = int(in_details.get("cached_tokens") or 0) if isinstance(in_details, dict) else 0
		out_details = usage_obj.get("output_tokens_details")
		reasoning_tokens = int(out_details.get("reasoning_tokens") or 0) if isinstance(out_details, dict) else 0
		return self.capability_registry.compute_usage_cost(
			model,
			input_tokens=input_tokens,
			output_tokens=output_tokens,
			cached_input_tokens=cached_tokens,
			reasoning_tokens=reasoning_tokens,
			total_tokens=total_tokens,
			latency_ms=latency_ms,
		)
