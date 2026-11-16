"""Official Google Gemini v1beta API adapter with header-only key transmission."""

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

_GEMINI_TYPE_MAP: dict[str, str] = {
	"object": "OBJECT",
	"array": "ARRAY",
	"string": "STRING",
	"number": "NUMBER",
	"integer": "INTEGER",
	"boolean": "BOOLEAN",
}


def sanitize_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
	"""Convert standard JSON Schema into Gemini-compatible OpenAPI schema subset."""
	if not isinstance(schema, dict):
		return {"type": "STRING"}

	nullable = False
	working = dict(schema)
	parent_description = working.get("description")

	union = working.get("anyOf") or working.get("oneOf")
	if isinstance(union, list) and union:
		chosen: dict[str, Any] | None = None
		for branch in union:
			if not isinstance(branch, dict):
				continue
			btype = branch.get("type")
			if btype == "null":
				nullable = True
			elif chosen is None:
				chosen = branch
		working = dict(chosen or union[0])
	elif isinstance(working.get("allOf"), list) and working["allOf"]:
		first = working["allOf"][0]
		if isinstance(first, dict):
			working = dict(first)

	if parent_description and "description" not in working:
		working["description"] = parent_description

	raw_type = working.get("type")
	if isinstance(raw_type, list):
		non_null = [t for t in raw_type if t != "null"]
		if "null" in raw_type:
			nullable = True
		raw_type = non_null[0] if non_null else "string"

	type_str = str(raw_type or ("object" if "properties" in working else "string")).lower()
	out: dict[str, Any] = {
		"type": _GEMINI_TYPE_MAP.get(type_str, "STRING"),
	}
	if nullable:
		out["nullable"] = True
	if working.get("description"):
		out["description"] = str(working["description"])
	if isinstance(working.get("enum"), list):
		out["enum"] = [str(v) for v in working["enum"]]

	if out["type"] == "OBJECT":
		props = working.get("properties")
		if isinstance(props, dict):
			out["properties"] = {k: sanitize_gemini_schema(v) for k, v in props.items() if isinstance(v, dict)}
		if isinstance(working.get("required"), list):
			out["required"] = [str(r) for r in working["required"]]
	elif out["type"] == "ARRAY" and isinstance(working.get("items"), dict):
		out["items"] = sanitize_gemini_schema(working["items"])

	return out


def _map_gemini_error(status_code: int, message: str, code: str | None, retry_after: float | None) -> Exception:
	lower_msg = message.lower()
	lower_code = (code or "").lower()
	if status_code in (401, 403) or "api_key_invalid" in lower_msg or "unauthenticated" in lower_code:
		return AuthenticationError("Google Gemini", message)
	if "quota" in lower_msg and "billing" in lower_msg:
		return QuotaExhaustedError("Google Gemini", message)
	if status_code == 429 or "resource_exhausted" in lower_code:
		return RateLimitError("Google Gemini", message, retry_after_sec=retry_after)
	if status_code in (500, 502, 503, 504) or "unavailable" in lower_code:
		return ProviderOverloadedError("Google Gemini", message, retry_after_sec=retry_after)
	if "exceeds the maximum number of tokens" in lower_msg:
		return ContextOverflowError("Google Gemini", message)
	return InvalidRequestError("Google Gemini", message)


class GeminiAdapter(ProviderAdapter):
	"""Official Google Gemini API integration transmitting keys strictly via x-goog-api-key header."""

	provider_id = "gemini"

	def _headers(self, api_key: str) -> dict[str, str]:
		return {
			"x-goog-api-key": api_key,
			"Content-Type": "application/json",
		}

	async def discover_models(self, api_key: str) -> list[ModelDescriptor]:
		headers = {"x-goog-api-key": api_key}
		models: list[ModelDescriptor] = []
		page_token: str | None = None

		try:
			async with self.create_client() as client:
				for _ in range(10):
					params: dict[str, Any] = {"pageSize": 100}
					if page_token:
						params["pageToken"] = page_token
					resp = await client.get("/v1beta/models", headers=headers, params=params)
					if resp.status_code >= 400:
						msg, code, retry_delay = extract_error_fields(resp.content)
						retry_after = retry_delay or parse_retry_after_seconds(resp.headers.get("retry-after"))
						raise _map_gemini_error(resp.status_code, msg, code, retry_after)

					payload = resp.json()
					raw_models = payload.get("models", []) if isinstance(payload, dict) else []
					for item in raw_models:
						if not isinstance(item, dict):
							continue
						raw_name = str(item.get("name") or "").strip()
						model_id = raw_name.removeprefix("models/")
						if not model_id:
							continue
						methods = [str(m) for m in (item.get("supportedGenerationMethods") or [])]
						models.append(
							self.capability_registry.enrich_model(
								provider_id="gemini",
								model_id=model_id,
								display_name=str(item.get("displayName") or model_id),
								live_context_window=item.get("inputTokenLimit"),
								live_max_output_tokens=item.get("outputTokenLimit"),
								live_supports_reasoning=item.get("thinking"),
								supported_generation_methods=methods,
							)
						)
					next_token = payload.get("nextPageToken") if isinstance(payload, dict) else None
					if not next_token:
						break
					page_token = str(next_token)
		except httpx.HTTPError as exc:
			raise UpstreamTransportError("Google Gemini", str(exc)) from exc

		return models

	def _build_generate_payload(self, request: GatewayChatRequest, model: ModelDescriptor) -> dict[str, Any]:
		system_texts: list[str] = []
		contents: list[dict[str, Any]] = []

		for msg in request.history:
			if msg.role == "system":
				if msg.content:
					system_texts.append(msg.content)
			elif msg.role == "user":
				contents.append({"role": "user", "parts": [{"text": msg.content}]})
			elif msg.role == "assistant":
				parts: list[dict[str, Any]] = []
				if msg.content:
					parts.append({"text": msg.content})
				for tc in msg.tool_calls:
					try:
						args_obj = json.loads(tc.arguments_json or "{}")
					except json.JSONDecodeError:
						args_obj = {}
					fc_part: dict[str, Any] = {
						"functionCall": {
							"name": tc.name,
							"args": args_obj,
						}
					}
					if tc.opaque_thought_signature:
						fc_part["thoughtSignature"] = tc.opaque_thought_signature
					parts.append(fc_part)
				if parts:
					contents.append({"role": "model", "parts": parts})
			elif msg.role == "tool" and msg.tool_name:
				contents.append(
					{
						"role": "user",
						"parts": [
							{
								"functionResponse": {
									"name": msg.tool_name,
									"response": {"content": msg.content},
								}
							}
						],
					}
				)

		contents.append({"role": "user", "parts": [{"text": request.prompt}]})

		generation_config: dict[str, Any] = {
			"maxOutputTokens": min(request.max_output_tokens, model.max_output_tokens or request.max_output_tokens),
		}
		if request.requirements.require_reasoning and model.supports_reasoning:
			generation_config["thinkingConfig"] = {"includeThoughts": True}

		if request.structured_output is not None:
			generation_config["responseMimeType"] = "application/json"
			generation_config["responseSchema"] = sanitize_gemini_schema(request.structured_output.json_schema)

		payload: dict[str, Any] = {
			"contents": contents,
			"generationConfig": generation_config,
		}
		if system_texts:
			payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_texts)}]}
		if request.tools:
			payload["tools"] = [
				{
					"functionDeclarations": [
						{
							"name": t.name,
							"description": t.description or "No description provided.",
							"parameters": sanitize_gemini_schema(t.parameters),
						}
						for t in request.tools
					]
				}
			]
		return payload

	async def stream_completion(
		self,
		api_key: str,
		request: GatewayChatRequest,
		model: ModelDescriptor,
	) -> AsyncIterator[AdapterStreamChunk]:
		headers = self._headers(api_key)
		payload = self._build_generate_payload(request, model)
		model_slug = model.model_id.removeprefix("models/")
		endpoint = f"/v1beta/models/{model_slug}:streamGenerateContent"
		started_ns = time.monotonic_ns()
		accumulated_text: list[str] = []
		last_usage_meta: dict[str, Any] = {}
		call_index = 0

		try:
			async with self.create_client() as client:
				async with client.stream(
					"POST",
					endpoint,
					params={"alt": "sse"},
					headers=headers,
					json=payload,
				) as resp:
					if resp.status_code >= 400:
						body = await resp.aread()
						msg, code, retry_delay = extract_error_fields(body)
						retry_after = retry_delay or parse_retry_after_seconds(resp.headers.get("retry-after"))
						err = _map_gemini_error(resp.status_code, msg, code, retry_after)
						if isinstance(err, RateLimitError) and retry_after is not None:
							self.rate_limiter.record_cooldown("gemini", model.model_id, retry_after)
						raise err

					async for _event_name, chunk_data in iter_sse_events(resp):
						if isinstance(chunk_data.get("error"), dict):
							err_obj = chunk_data["error"]
							raise _map_gemini_error(
								int(err_obj.get("code") or 400),
								str(err_obj.get("message") or "Gemini stream error"),
								str(err_obj.get("status") or ""),
								None,
							)

						if isinstance(chunk_data.get("usageMetadata"), dict):
							last_usage_meta = chunk_data["usageMetadata"]

						candidates = chunk_data.get("candidates")
						if not isinstance(candidates, list) or not candidates:
							continue
						content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
						parts = content.get("parts") if isinstance(content, dict) else None
						if not isinstance(parts, list):
							continue

						for part in parts:
							if not isinstance(part, dict):
								continue
							if isinstance(part.get("functionCall"), dict):
								call_index += 1
								fc = part["functionCall"]
								args_json = json.dumps(fc.get("args") or {})
								sig = part.get("thoughtSignature")
								yield AdapterStreamChunk(
									kind="tool_call",
									tool_call=ToolCall(
										call_id=f"gemini_call_{call_index}",
										name=str(fc.get("name") or ""),
										arguments_json=args_json,
										opaque_thought_signature=str(sig) if sig else None,
									),
								)
							elif "text" in part and part["text"]:
								text_val = str(part["text"])
								if part.get("thought") is True:
									yield AdapterStreamChunk(kind="thinking_delta", text=text_val)
								else:
									accumulated_text.append(text_val)
									yield AdapterStreamChunk(kind="text_delta", text=text_val)
		except httpx.HTTPError as exc:
			raise UpstreamTransportError("Google Gemini", str(exc)) from exc

		if request.structured_output is not None and accumulated_text:
			joined = "".join(accumulated_text).strip()
			try:
				json.loads(joined)
				yield AdapterStreamChunk(kind="structured_output", structured_output_json=joined)
			except json.JSONDecodeError:
				pass

		latency_ms = int((time.monotonic_ns() - started_ns) / 1_000_000)
		in_tokens = int(last_usage_meta.get("promptTokenCount") or 0)
		out_tokens = int(last_usage_meta.get("candidatesTokenCount") or 0)
		thought_tokens = int(last_usage_meta.get("thoughtsTokenCount") or 0)
		cached_tokens = int(last_usage_meta.get("cachedContentTokenCount") or 0)
		total_tokens = int(last_usage_meta.get("totalTokenCount") or (in_tokens + out_tokens + thought_tokens))
		self.rate_limiter.record_gemini_usage(total_tokens)

		usage = self.capability_registry.compute_usage_cost(
			model,
			input_tokens=in_tokens,
			output_tokens=out_tokens + thought_tokens,
			cached_input_tokens=cached_tokens,
			reasoning_tokens=thought_tokens,
			total_tokens=total_tokens,
			latency_ms=latency_ms,
		)
		yield AdapterStreamChunk(kind="usage", usage=usage)
