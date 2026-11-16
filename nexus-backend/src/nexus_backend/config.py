"""Runtime configuration and loopback-restricted test overrides for NEXUS backend."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_PROVIDER_BASE_URLS: dict[str, str] = {
	"openai": "https://api.openai.com",
	"anthropic": "https://api.anthropic.com",
	"gemini": "https://generativelanguage.googleapis.com",
}


def parse_loopback_provider_overrides(raw_json: str | None) -> dict[str, str]:
	"""Parse optional test base URLs, permitting strictly loopback http URLs."""
	resolved = dict(DEFAULT_PROVIDER_BASE_URLS)
	if not raw_json or not raw_json.strip():
		return resolved

	parsed = json.loads(raw_json)
	if not isinstance(parsed, dict):
		raise ValueError("NEXUS_TEST_PROVIDER_BASE_URLS_JSON must be a JSON object.")

	for provider_id, url in parsed.items():
		if provider_id not in DEFAULT_PROVIDER_BASE_URLS:
			raise ValueError(f"Unknown provider override key: {provider_id!r}")
		if not isinstance(url, str):
			raise ValueError(f"Override URL for {provider_id!r} must be a string.")
		uri = urlparse(url.strip())
		if uri.scheme != "http" or uri.hostname not in {"127.0.0.1", "localhost"}:
			raise ValueError(
				f"Refusing non-loopback provider override for {provider_id!r}: {url!r}"
			)
		resolved[provider_id] = url.strip().rstrip("/")
	return resolved


@dataclass(slots=True)
class BackendConfig:
	"""Configuration for the supervised NEXUS FastAPI backend process."""

	db_path: Path
	host: str = "127.0.0.1"
	port: int = 0
	request_timeout_sec: float = 90.0
	connect_timeout_sec: float = 15.0
	max_retries: int = 2
	provider_base_urls: dict[str, str] = field(
		default_factory=lambda: parse_loopback_provider_overrides(
			os.environ.get("NEXUS_TEST_PROVIDER_BASE_URLS_JSON")
		)
	)
