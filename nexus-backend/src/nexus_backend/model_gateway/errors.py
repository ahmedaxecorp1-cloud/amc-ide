"""Typed error taxonomy for the Model Gateway and official provider adapters."""

from __future__ import annotations

from ..security.redactor import default_redactor


class GatewayError(Exception):
	"""Base typed exception mapped cleanly to NEXUS UI diagnostics."""

	def __init__(
		self,
		message: str,
		*,
		code: str,
		status_code: int = 500,
		retryable: bool = False,
		retry_after_sec: float | None = None,
	) -> None:
		safe_msg = default_redactor.redact(message)
		super().__init__(safe_msg)
		self.message = safe_msg
		self.code = code
		self.status_code = status_code
		self.retryable = retryable
		self.retry_after_sec = retry_after_sec


class ProviderNotConnectedError(GatewayError):
	def __init__(self, provider_id: str) -> None:
		super().__init__(
			f"Provider '{provider_id}' has no configured API key. Add a valid key in NEXUS Provider Settings.",
			code="PROVIDER_NOT_CONNECTED",
			status_code=400,
			retryable=False,
		)


class AuthenticationError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "") -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"{provider_id} rejected the supplied API key{suffix}. Verify or replace the credential in Provider Settings.",
			code="AUTH_INVALID",
			status_code=401,
			retryable=False,
		)


class QuotaExhaustedError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "") -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"{provider_id} billing quota or credits are exhausted{suffix}.",
			code="QUOTA_EXHAUSTED",
			status_code=402,
			retryable=False,
		)


class RateLimitError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "", retry_after_sec: float | None = None) -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"{provider_id} rate limit reached{suffix}.",
			code="RATE_LIMITED",
			status_code=429,
			retryable=True,
			retry_after_sec=retry_after_sec,
		)


class ProviderOverloadedError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "", retry_after_sec: float | None = None) -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"{provider_id} API temporarily overloaded or unavailable{suffix}.",
			code="PROVIDER_OVERLOADED",
			status_code=503,
			retryable=True,
			retry_after_sec=retry_after_sec,
		)


class ContextOverflowError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "") -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"{provider_id} context length exceeded{suffix}.",
			code="CONTEXT_OVERFLOW",
			status_code=400,
			retryable=False,
		)


class InvalidRequestError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "") -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"{provider_id} rejected request parameters{suffix}.",
			code="INVALID_REQUEST",
			status_code=400,
			retryable=False,
		)


class NoEligibleModelError(GatewayError):
	def __init__(self, provider_id: str, reason: str) -> None:
		super().__init__(
			f"No eligible discovered model on '{provider_id}' satisfies task requirements: {reason}",
			code="NO_ELIGIBLE_MODEL",
			status_code=422,
			retryable=False,
		)


class UpstreamTransportError(GatewayError):
	def __init__(self, provider_id: str, detail: str = "") -> None:
		suffix = f": {detail}" if detail else ""
		super().__init__(
			f"Network or timeout communicating with {provider_id}{suffix}.",
			code="UPSTREAM_TRANSPORT",
			status_code=502,
			retryable=True,
		)
