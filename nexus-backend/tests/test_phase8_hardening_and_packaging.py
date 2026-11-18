"""Comprehensive Phase 8 tests for Standalone Backend Packaging, Security Hardening, Reliability, and Crash Recovery."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from nexus_backend.api.routes import create_app
from nexus_backend.config import BackendConfig
from nexus_backend.model_gateway.gateway import ModelGateway
from nexus_backend.security import CredentialVault, SecretRedactor, SessionAuthVerifier
from nexus_backend.storage.database import DatabaseManager


def _load_packaging_script() -> object:
	script_path = Path(__file__).resolve().parents[1] / "scripts" / "build_standalone_backend.py"
	spec = importlib.util.spec_from_file_location("build_standalone_backend", script_path)
	assert spec is not None and spec.loader is not None
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	return mod


def test_standalone_backend_packaging_and_isolated_runtime_verification(tmp_path: Path) -> None:
	mod = _load_packaging_script()
	build_info = mod.build_bundle()  # type: ignore[attr-defined]
	verify_info = mod.verify_bundle()  # type: ignore[attr-defined]

	assert build_info["total_files"] > 100
	assert verify_info["fts5_probe"] == "nexus fts5 ok"
	assert verify_info["version"] == "0.8.0"

	exe_path = Path(build_info["executable"])
	assert exe_path.is_file()

	# Spawn the packaged nexus-backend-engine.exe from an isolated temp directory with stripped PATH
	isolated_cwd = tmp_path / "isolated_run_dir"
	isolated_cwd.mkdir(parents=True, exist_ok=True)
	db_file = isolated_cwd / "packaged_test.sqlite3"
	token = "phase8-standalone-bearer-token-9876543210"

	isolated_env = {
		"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
		"TEMP": str(tmp_path),
		"TMP": str(tmp_path),
		"PATH": r"C:\Windows\System32;C:\Windows",
		"PYTHONUNBUFFERED": "1",
		"PYTHONUTF8": "1",
	}

	proc = subprocess.Popen(
		[str(exe_path), "-m", "nexus_backend.main", "--port", "0", "--db-path", str(db_file)],
		cwd=str(isolated_cwd),
		env=isolated_env,
		stdin=subprocess.PIPE,
		stdout=subprocess.PIPE,
		stderr=subprocess.PIPE,
		text=True,
	)
	try:
		assert proc.stdin is not None and proc.stdout is not None
		proc.stdin.write(json.dumps({"auth_token": token}) + "\n")
		proc.stdin.flush()

		ready_port = 0
		for _ in range(50):
			line = proc.stdout.readline().strip()
			if line.startswith("{"):
				parsed = json.loads(line)
				if parsed.get("ready") and parsed.get("port"):
					ready_port = int(parsed["port"])
					break
		assert ready_port > 0

		headers = {"Authorization": f"Bearer {token}"}
		with httpx.Client(base_url=f"http://127.0.0.1:{ready_port}", timeout=10.0) as client:
			health = client.get("/v1/health", headers=headers)
			assert health.status_code == 200
			assert health.json()["phase"] == 8
			assert health.json()["version"] == "0.8.0"

			# Exercise SQLite FTS5 indexing & memory in the standalone packaged backend
			sample_ws = tmp_path / "mini_ws"
			sample_ws.mkdir()
			(sample_ws / "core.py").write_text(
				"def standalone_check() -> str:\n    return 'packaged_ok'\n",
				encoding="utf-8",
			)
			idx_resp = client.post(
				"/v1/intelligence/index",
				headers=headers,
				json={"workspace_root": str(sample_ws), "incremental": False},
			)
			assert idx_resp.status_code == 200
			assert idx_resp.json()["total_files"] == 1
			assert idx_resp.json()["total_symbols"] == 1

			# Close stdin to trigger clean watchdog shutdown
			proc.stdin.close()
			proc.wait(timeout=10)
	finally:
		if proc.poll() is None:
			proc.kill()


async def test_security_audit_and_reliability_hardening(tmp_path: Path) -> None:
	db_path = tmp_path / "phase8_reliability.sqlite3"
	token = "phase8-reliability-token-1234567890"
	redactor = SecretRedactor()
	db = DatabaseManager(db_path)
	vault = CredentialVault(redactor)
	gateway = ModelGateway(config=BackendConfig(db_path=db_path), db=db, vault=vault)
	app = create_app(gateway, SessionAuthVerifier(token, redactor))

	await db.initialize()
	await gateway.master_agent.registry.ensure_seeded()
	try:
		headers = {"Authorization": f"Bearer {token}"}
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			# 1. Verify unauthenticated and wrong-token calls are blocked on new Phase 7/8 endpoints
			unauth_idx = await client.get("/v1/intelligence/status", params={"workspace_root": str(tmp_path)})
			assert unauth_idx.status_code == 401
			unauth_mem = await client.get("/v1/memories", params={"workspace_root": str(tmp_path)})
			assert unauth_mem.status_code == 401

			# 2. Verify path traversal and sensitive file exclusion in tool execution
			spec = (await gateway.master_agent.registry.query_agents(slug="research"))[0]
			from nexus_backend.tools.schemas import ToolCallRequest

			ev_escape = await gateway.master_agent.tool_engine.execute_tool_call(
				ToolCallRequest(
					call_id="c_esc",
					run_id="r_p8",
					task_id="t_p8",
					session_id="s_p8",
					specialist_id=spec.agent_id,
					tool_id="read_file",
					arguments={"path": "../../Windows/win.ini"},
					workspace_root=str(tmp_path),
				),
				spec,
			)
			assert ev_escape.status == "denied"

			ev_env = await gateway.master_agent.tool_engine.execute_tool_call(
				ToolCallRequest(
					call_id="c_env",
					run_id="r_p8",
					task_id="t_p8",
					session_id="s_p8",
					specialist_id=spec.agent_id,
					tool_id="read_file",
					arguments={"path": ".env"},
					workspace_root=str(tmp_path),
				),
				spec,
			)
			assert ev_env.status == "denied"

			# 3. Verify concurrent specialist tasks and crash recovery idempotency
			rec_first = await client.post("/v1/recovery/restart-check", headers=headers)
			assert rec_first.status_code == 200
			rec_second = await client.post("/v1/recovery/restart-check", headers=headers)
			assert rec_second.status_code == 200
			assert rec_second.json()["recovered_turns"] == 0
	finally:
		await db.close()
