"""Tests for authentication guard, secret redaction, config loopback checks, and SQLite WAL storage."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from nexus_backend.config import BackendConfig, parse_loopback_provider_overrides
from nexus_backend.model_gateway.gateway import ModelGateway
from nexus_backend.model_gateway.schemas import ModelDescriptor, UsageMetrics
from nexus_backend.security.auth import CredentialVault, SessionAuthVerifier
from nexus_backend.security.redactor import RedactingLoggingFilter, SecretRedactor, mask_key_hint
from nexus_backend.storage.database import DatabaseManager
from nexus_backend.api.routes import create_app


def test_secret_redactor_and_logging_filter() -> None:
	redactor = SecretRedactor()
	fake_openai = "sk-proj-testvalue1234567890abcd"
	fake_anthropic = "sk-ant-api03-testvalue9876543210"
	fake_gemini = "AIzaSyTestFakeKey1234567890abcdef"
	fake_session = "session-token-secret-abcdef1234567890"
	redactor.register_secret(fake_session)

	assert mask_key_hint("short") == "••••••••"
	assert mask_key_hint(fake_openai) == "••••abcd"

	raw = (
		f"Authorization: Bearer {fake_session}; x-api-key={fake_anthropic}; "
		f"x-goog-api-key={fake_gemini}; url=https://example.test/?key={fake_gemini}&x=1; "
		f"openai={fake_openai}"
	)
	scrubbed = redactor.redact(raw)
	for secret in (fake_openai, fake_anthropic, fake_gemini, fake_session):
		assert secret not in scrubbed
	assert "[REDACTED]" in scrubbed

	record = logging.LogRecord(
		name="nexus.test",
		level=logging.INFO,
		pathname=__file__,
		lineno=1,
		msg="Upstream failure with key %s",
		args=(fake_openai,),
		exc_info=None,
	)
	log_filter = RedactingLoggingFilter(redactor)
	assert log_filter.filter(record) is True
	assert fake_openai not in str(record.msg)
	assert "[REDACTED]" in str(record.msg)


def test_loopback_override_validation() -> None:
	overrides = parse_loopback_provider_overrides(
		'{"openai": "http://127.0.0.1:4010/", "gemini": "http://localhost:4011"}'
	)
	assert overrides["openai"] == "http://127.0.0.1:4010"
	assert overrides["gemini"] == "http://localhost:4011"
	assert overrides["anthropic"] == "https://api.anthropic.com"

	with pytest.raises(ValueError, match="non-loopback"):
		parse_loopback_provider_overrides('{"openai": "https://evil.example.com"}')

	with pytest.raises(ValueError, match="non-loopback"):
		parse_loopback_provider_overrides('{"gemini": "https://127.0.0.1:4010"}')


async def test_sqlite_wal_storage_never_persists_raw_api_keys(tmp_path: Path) -> None:
	db_path = tmp_path / "nexus.sqlite3"
	db = DatabaseManager(db_path)
	await db.initialize()

	try:
		secret_key = "sk-proj-secret_should_never_hit_sqlite_123456"
		redactor = SecretRedactor()
		vault = CredentialVault(redactor)
		hint = vault.set_key("openai", secret_key)
		assert hint == "••••3456"

		# Even if a caller passes an error containing a secret, redactor scrubs before commit.
		await db.upsert_provider_state(
			"openai",
			connected=False,
			validated=False,
			masked_hint=hint,
			last_error=f"Rejected key {secret_key}",
		)

		async with db.engine.connect() as conn:
			mode = (await conn.execute(text("PRAGMA journal_mode"))).scalar_one()
			assert str(mode).lower() == "wal"

		desc = ModelDescriptor(
			provider_id="openai",
			model_id="gpt-5-mini",
			display_name="gpt-5-mini",
			context_window=400_000,
			max_output_tokens=128_000,
			supports_tools=True,
			supports_structured_output=True,
			supports_reasoning=True,
			supports_vision=True,
			input_cost_per_1m=0.25,
			output_cost_per_1m=2.0,
			metadata_provenance="verified_overlay",
		)
		await db.replace_discovered_models("openai", [desc])
		await db.ensure_session("sess-1", "openai")
		await db.save_turn(
			turn_id="turn-1",
			session_id="sess-1",
			role="assistant",
			provider_id="openai",
			model_id="gpt-5-mini",
			content="Answer ok",
		)
		await db.record_usage(
			session_id="sess-1",
			turn_id="turn-1",
			provider_id="openai",
			usage=UsageMetrics(
				model_id="gpt-5-mini",
				input_tokens=1000,
				output_tokens=500,
				total_tokens=1500,
				estimated_cost_usd=0.00125,
				cost_provenance="verified_pricing",
				latency_ms=42,
			),
		)

		statuses = await db.get_all_provider_statuses()
		openai_status = next(s for s in statuses if s.provider_id == "openai")
		assert openai_status.discovered_model_count == 1
		assert openai_status.last_error is not None
		assert secret_key not in openai_status.last_error

		summary = await db.get_usage_summary("sess-1")
		assert summary.total_requests == 1
		assert summary.total_tokens == 1500
		assert summary.total_estimated_cost_usd == pytest.approx(0.00125)
	finally:
		await db.close()

	raw_db_bytes = db_path.read_bytes()
	assert secret_key.encode("utf-8") not in raw_db_bytes


async def test_fastapi_routes_enforce_bearer_token(tmp_path: Path) -> None:
	token = "valid-session-bearer-token-0123456789"
	redactor = SecretRedactor()
	db = DatabaseManager(tmp_path / "auth.sqlite3")
	vault = CredentialVault(redactor)
	config = BackendConfig(db_path=tmp_path / "auth.sqlite3")
	gateway = ModelGateway(config=config, db=db, vault=vault)
	verifier = SessionAuthVerifier(token, redactor)
	app = create_app(gateway, verifier)

	await db.initialize()
	try:
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			unauth = await client.get("/v1/health")
			assert unauth.status_code == 401

			wrong = await client.get("/v1/health", headers={"Authorization": "Bearer wrong-token"})
			assert wrong.status_code == 401

			ok = await client.get("/v1/health", headers={"Authorization": f"Bearer {token}"})
			assert ok.status_code == 200
			body = ok.json()
			assert body["phase"] == 5
			assert body["status"] == "connected"
			assert len(body["providers"]) == 3
	finally:
		await db.close()
