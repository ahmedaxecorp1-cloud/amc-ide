"""Shared HTTP/SSE transport primitives for NEXUS official provider adapters."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from ..capability_registry import CapabilityRegistry
from ..rate_limiter import RateLimitTracker
from ..schemas import (
	GatewayChatRequest,
	ModelDescriptor,
	ProviderId,
	ToolCall,
	UsageMetrics,
)


@dataclass(slots=True)
class AdapterStreamChunk:
	"""Single normalized chunk emitted by a provider adapter stream."""

	kind: Literal["text_delta", "thinking_delta", "tool_call", "structured_output", "usage", "opaque_state"]
	text: str | None = None
	tool_call: ToolCall | None = None
	structured_output_json: str | None = None
	usage: UsageMetrics | None = None
	opaque_state: dict[str, Any] = field(default_factory=dict)


async def iter_sse_events(response: httpx.Response) -> AsyncIterator[tuple[str | None, dict[str, Any]]]:
	"""Parse standard UTF-8 Server-Sent Events into (event_name, parsed_json_dict) tuples."""
	event_name: str | None = None
	data_lines: list[str] = []

	async for raw_line in response.aiter_lines():
		line = raw_line.rstrip("\r")
		if line == "":
			if data_lines:
				payload_str = "\n".join(data_lines).strip()
				data_lines.clear()
				current_event = event_name
				event_name = None
				if payload_str and payload_str != "[DONE]":
					try:
						parsed = json.loads(payload_str)
					except json.JSONDecodeError:
						continue
					if isinstance(parsed, dict):
						yield (current_event, parsed)
			else:
				event_name = None
			continue

		if line.startswith(":"):
			continue
		if line.startswith("event:"):
			event_name = line[6:].strip() or None
		elif line.startswith("data:"):
			data_lines.append(line[5:].lstrip())

	if data_lines:
		payload_str = "\n".join(data_lines).strip()
		if payload_str and payload_str != "[DONE]":
			try:
				parsed = json.loads(payload_str)
			except json.JSONDecodeError:
				return
			if isinstance(parsed, dict):
				yield (event_name, parsed)


def extract_error_fields(raw_body: bytes) -> tuple[str, str | None, float | None]:
	"""Extract human error message, vendor error code, and optional retryDelay seconds."""
	text = raw_body.decode("utf-8", errors="replace").strip()
	if not text:
		return ("Empty error response from upstream provider.", None, None)

	try:
		payload = json.loads(text)
	except json.JSONDecodeError:
		return (text[:400], None, None)

	if not isinstance(payload, dict):
		return (text[:400], None, None)

	error_obj = payload.get("error")
	if isinstance(error_obj, dict):
		msg = str(error_obj.get("message") or text[:400])
		code = error_obj.get("code") or error_obj.get("type") or error_obj.get("status")
		retry_delay: float | None = None
		details = error_obj.get("details")
		if isinstance(details, list):
			for entry in details:
				if isinstance(entry, dict) and str(entry.get("@type", "")).endswith("RetryInfo"):
					raw_delay = entry.get("retryDelay")
					if isinstance(raw_delay, str) and raw_delay.endswith("s"):
						try:
							retry_delay = float(raw_delay[:-1])
						except ValueError:
							pass
		return (msg, str(code) if code is not None else None, retry_delay)

	return (str(payload.get("message") or text[:400]), None, None)


class ProviderAdapter(ABC):
	"""Base contract implemented independently by OpenAI, Anthropic, and Gemini adapters."""

	provider_id: ProviderId

	def __init__(
		self,
		*,
		base_url: str,
		capability_registry: CapabilityRegistry,
		rate_limiter: RateLimitTracker,
		timeout_sec: float = 90.0,
		connect_timeout_sec: float = 15.0,
		transport: httpx.AsyncBaseTransport | None = None,
	) -> None:
		self.base_url = base_url.rstrip("/")
		self.capability_registry = capability_registry
		self.rate_limiter = rate_limiter
		self.timeout = httpx.Timeout(timeout_sec, connect=connect_timeout_sec)
		self._transport = transport

	def create_client(self) -> httpx.AsyncClient:
		return httpx.AsyncClient(
			base_url=self.base_url,
			timeout=self.timeout,
			transport=self._transport,
		)

	@abstractmethod
	async def discover_models(self, api_key: str) -> list[ModelDescriptor]:
		"""Validate API key against official models endpoint and return discovered models."""

	@abstractmethod
	async def stream_completion(
		self,
		api_key: str,
		request: GatewayChatRequest,
		model: ModelDescriptor,
	) -> AsyncIterator[AdapterStreamChunk]:
		"""Execute streaming inference and yield normalized AdapterStreamChunk objects."""
		raise NotImplementedError
