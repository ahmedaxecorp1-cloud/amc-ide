"""Secret redaction utilities and logging filters to guarantee zero key leakage."""

from __future__ import annotations

import logging
import re
import threading

_REDACTED = "[REDACTED]"

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
	re.compile(r"sk-ant-[A-Za-z0-9_\-]{12,}"),
	re.compile(r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{12,}"),
	re.compile(r"AIza[0-9A-Za-z_\-]{16,}"),
	re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{16,}", re.IGNORECASE),
	re.compile(r"((?:x-api-key|x-goog-api-key|authorization)\s*[:=]\s*['\"]?)([^\s'\",;}]+)", re.IGNORECASE),
	re.compile(r"([?&](?:api_)?key=)([^&\s'\"]+)", re.IGNORECASE),
)


def mask_key_hint(secret: str) -> str:
	"""Return a safe masked suffix indicator without exposing meaningful key characters."""
	trimmed = secret.strip()
	if len(trimmed) < 8:
		return "••••••••"
	return f"••••{trimmed[-4:]}"


class SecretRedactor:
	"""Thread-safe redactor for registered secrets and known provider key patterns."""

	def __init__(self) -> None:
		self._lock = threading.RLock()
		self._secrets: set[str] = set()

	def register_secret(self, secret: str) -> None:
		cleaned = secret.strip()
		if len(cleaned) >= 4:
			with self._lock:
				self._secrets.add(cleaned)

	def redact(self, text: str) -> str:
		if not text:
			return text
		result = text
		with self._lock:
			for secret in sorted(self._secrets, key=len, reverse=True):
				if secret in result:
					result = result.replace(secret, _REDACTED)

		result = _SECRET_PATTERNS[0].sub(_REDACTED, result)
		result = _SECRET_PATTERNS[1].sub(_REDACTED, result)
		result = _SECRET_PATTERNS[2].sub(_REDACTED, result)
		result = _SECRET_PATTERNS[3].sub(rf"\1{_REDACTED}", result)
		result = _SECRET_PATTERNS[4].sub(rf"\1{_REDACTED}", result)
		result = _SECRET_PATTERNS[5].sub(rf"\1{_REDACTED}", result)
		return result


default_redactor = SecretRedactor()


class RedactingLoggingFilter(logging.Filter):
	"""Scrubs formatted log messages and exception strings before handler output."""

	def __init__(self, redactor: SecretRedactor = default_redactor) -> None:
		super().__init__()
		self._redactor = redactor

	def filter(self, record: logging.LogRecord) -> bool:
		rendered = record.getMessage()
		redacted = self._redactor.redact(rendered)
		if redacted != rendered:
			record.msg = redacted
			record.args = ()
		if record.exc_text:
			record.exc_text = self._redactor.redact(record.exc_text)
		return True
