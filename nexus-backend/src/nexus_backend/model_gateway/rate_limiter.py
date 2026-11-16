"""Provider rate-limit telemetry tracking from headers, retry delays, and sliding windows."""

from __future__ import annotations

import re
import threading
import time
from collections import deque

from .schemas import ProviderId, RateLimitSnapshot

_RESET_DURATION_RE = re.compile(r"(?:(?P<m>\d+)m)?(?:(?P<s>[\d.]+)s)?(?:(?P<ms>\d+)ms)?")


def parse_retry_after_seconds(raw_value: str | None) -> float | None:
	"""Parse numeric Retry-After or Google RetryInfo delay strings like '1.5s'."""
	if not raw_value:
		return None
	cleaned = raw_value.strip().lower()
	try:
		return max(0.0, float(cleaned))
	except ValueError:
		pass
	if cleaned.endswith("s"):
		try:
			return max(0.0, float(cleaned[:-1]))
		except ValueError:
			pass
	match = _RESET_DURATION_RE.fullmatch(cleaned)
	if match and any(match.groupdict().values()):
		minutes = float(match.group("m") or 0)
		seconds = float(match.group("s") or 0)
		millis = float(match.group("ms") or 0)
		return max(0.0, minutes * 60.0 + seconds + millis / 1000.0)
	return None


def _parse_int(raw: str | None) -> int | None:
	if not raw:
		return None
	try:
		return int(raw.strip())
	except ValueError:
		return None


class RateLimitTracker:
	"""Tracks remaining quota and cooldown windows per provider/model without leaking credentials."""

	def __init__(self) -> None:
		self._lock = threading.RLock()
		self._snapshots: dict[tuple[ProviderId, str], RateLimitSnapshot] = {}
		self._gemini_window: deque[tuple[int, int]] = deque()

	def update_from_headers(
		self,
		provider_id: ProviderId,
		model_id: str,
		headers: dict[str, str],
	) -> RateLimitSnapshot:
		lowered = {k.lower(): v for k, v in headers.items()}
		now_ms = int(time.time() * 1000)

		if provider_id == "openai":
			rem_req = _parse_int(lowered.get("x-ratelimit-remaining-requests"))
			lim_req = _parse_int(lowered.get("x-ratelimit-limit-requests"))
			rem_tok = _parse_int(lowered.get("x-ratelimit-remaining-tokens"))
			lim_tok = _parse_int(lowered.get("x-ratelimit-limit-tokens"))
			reset_sec = parse_retry_after_seconds(lowered.get("x-ratelimit-reset-requests"))
		elif provider_id == "anthropic":
			rem_req = _parse_int(lowered.get("anthropic-ratelimit-requests-remaining"))
			lim_req = _parse_int(lowered.get("anthropic-ratelimit-requests-limit"))
			rem_tok = _parse_int(lowered.get("anthropic-ratelimit-input-tokens-remaining"))
			lim_tok = _parse_int(lowered.get("anthropic-ratelimit-input-tokens-limit"))
			reset_sec = parse_retry_after_seconds(lowered.get("retry-after"))
		else:
			rem_req = None
			lim_req = None
			rem_tok = None
			lim_tok = None
			reset_sec = parse_retry_after_seconds(lowered.get("retry-after"))

		retry_after = parse_retry_after_seconds(lowered.get("retry-after"))
		cooldown_ms = int(now_ms + retry_after * 1000) if retry_after is not None else None
		reset_ms = int(now_ms + reset_sec * 1000) if reset_sec is not None else None

		snap = RateLimitSnapshot(
			provider_id=provider_id,
			model_id=model_id,
			remaining_requests=rem_req,
			limit_requests=lim_req,
			remaining_tokens=rem_tok,
			limit_tokens=lim_tok,
			reset_at_ms=reset_ms,
			cooldown_until_ms=cooldown_ms,
		)
		with self._lock:
			prev = self._snapshots.get((provider_id, model_id))
			if prev and cooldown_ms is None:
				snap.cooldown_until_ms = prev.cooldown_until_ms
			self._snapshots[(provider_id, model_id)] = snap
		return snap

	def record_cooldown(self, provider_id: ProviderId, model_id: str, delay_sec: float) -> None:
		now_ms = int(time.time() * 1000)
		until_ms = int(now_ms + max(0.5, delay_sec) * 1000)
		with self._lock:
			snap = self._snapshots.get(
				(provider_id, model_id),
				RateLimitSnapshot(provider_id=provider_id, model_id=model_id),
			)
			snap.cooldown_until_ms = until_ms
			self._snapshots[(provider_id, model_id)] = snap

	def record_gemini_usage(self, total_tokens: int) -> None:
		now_ms = int(time.time() * 1000)
		cutoff = now_ms - 60_000
		with self._lock:
			self._gemini_window.append((now_ms, max(0, total_tokens)))
			while self._gemini_window and self._gemini_window[0][0] < cutoff:
				self._gemini_window.popleft()

	def get_snapshot(self, provider_id: ProviderId, model_id: str) -> RateLimitSnapshot | None:
		with self._lock:
			return self._snapshots.get((provider_id, model_id))

	def is_in_cooldown(self, provider_id: ProviderId, model_id: str) -> bool:
		now_ms = int(time.time() * 1000)
		with self._lock:
			snap = self._snapshots.get((provider_id, model_id))
			return bool(snap and snap.cooldown_until_ms and snap.cooldown_until_ms > now_ms)
