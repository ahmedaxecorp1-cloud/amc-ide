"""Bearer token verification and process-local memory vault for provider credentials."""

from __future__ import annotations

import hmac
import threading
from typing import Literal

from fastapi import Header, HTTPException, status

from .redactor import SecretRedactor, default_redactor, mask_key_hint

ProviderId = Literal["openai", "anthropic", "gemini"]


class SessionAuthVerifier:
	"""Enforces constant-time Bearer token matching against Electron-injected session secret."""

	def __init__(self, expected_token: str, redactor: SecretRedactor = default_redactor) -> None:
		cleaned = expected_token.strip()
		if len(cleaned) < 16:
			raise ValueError("Backend session auth token must be at least 16 characters.")
		self._expected_token = cleaned
		redactor.register_secret(cleaned)

	async def __call__(self, authorization: str | None = Header(default=None)) -> None:
		if not authorization or not authorization.startswith("Bearer "):
			raise HTTPException(
				status_code=status.HTTP_401_UNAUTHORIZED,
				detail="Missing or malformed Authorization header.",
			)
		supplied = authorization.removeprefix("Bearer ").strip()
		if not hmac.compare_digest(supplied.encode("utf-8"), self._expected_token.encode("utf-8")):
			raise HTTPException(
				status_code=status.HTTP_401_UNAUTHORIZED,
				detail="Invalid local session token.",
			)


class CredentialVault:
	"""In-memory-only holder of validated provider API keys inside the Python sidecar."""

	def __init__(self, redactor: SecretRedactor = default_redactor) -> None:
		self._lock = threading.RLock()
		self._keys: dict[ProviderId, str] = {}
		self._redactor = redactor

	def set_key(self, provider_id: ProviderId, api_key: str) -> str:
		cleaned = api_key.strip()
		if not cleaned:
			raise ValueError("API key cannot be empty.")
		self._redactor.register_secret(cleaned)
		with self._lock:
			self._keys[provider_id] = cleaned
		return mask_key_hint(cleaned)

	def get_key(self, provider_id: ProviderId) -> str | None:
		with self._lock:
			return self._keys.get(provider_id)

	def has_key(self, provider_id: ProviderId) -> bool:
		with self._lock:
			return provider_id in self._keys

	def clear_key(self, provider_id: ProviderId) -> None:
		with self._lock:
			self._keys.pop(provider_id, None)

	def configured_providers(self) -> list[ProviderId]:
		with self._lock:
			return list(self._keys.keys())
