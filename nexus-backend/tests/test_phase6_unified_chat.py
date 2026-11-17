"""Comprehensive Phase 6 tests for Unified Chat Persistence, Session Switching, Search, Restart Recovery, and Approval Safety."""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx

from nexus_backend.api.routes import create_app
from nexus_backend.config import BackendConfig
from nexus_backend.model_gateway.gateway import ModelGateway
from nexus_backend.model_gateway.schemas import ModelDescriptor
from nexus_backend.security import CredentialVault, SecretRedactor, SessionAuthVerifier
from nexus_backend.storage.database import DatabaseManager


def _models() -> list[ModelDescriptor]:
	return [
		ModelDescriptor(
			provider_id="openai",
			model_id="gpt-5-mini",
			display_name="GPT-5 Mini",
			context_window=400_000,
			max_output_tokens=128_000,
			supports_tools=True,
			supports_structured_output=True,
			supports_reasoning=True,
			supports_vision=True,
			supports_image_generation=False,
			input_cost_per_1m=0.25,
			output_cost_per_1m=2.0,
			metadata_provenance="verified_overlay",
		)
	]


async def test_session_persistence_switching_search_and_restart_recovery(tmp_path: Path) -> None:
	db_path = tmp_path / "phase6_sessions.sqlite3"
	token = "phase6-session-bearer-token-1234567890"
	redactor = SecretRedactor()
	db = DatabaseManager(db_path)
	vault = CredentialVault(redactor)
	config = BackendConfig(db_path=db_path)
	gateway = ModelGateway(config=config, db=db, vault=vault)
	verifier = SessionAuthVerifier(token, redactor)
	app = create_app(gateway, verifier)

	await db.initialize()
	await gateway.master_agent.registry.ensure_seeded()
	try:
		headers = {"Authorization": f"Bearer {token}"}
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			# 1. Create two distinct sessions
			s1 = await client.post(
				"/v1/sessions",
				headers=headers,
				json={"session_id": "sess_alpha", "active_provider": "openai", "title": "Alpha Architecture"},
			)
			assert s1.status_code == 200
			assert s1.json()["title"] == "Alpha Architecture"

			s2 = await client.post(
				"/v1/sessions",
				headers=headers,
				json={"session_id": "sess_beta", "active_provider": "anthropic", "title": "Beta Debugging"},
			)
			assert s2.status_code == 200

			# Save turns in both sessions (including an interrupted 'running' turn in sess_beta)
			await db.save_turn(
				turn_id="t_alpha_1",
				session_id="sess_alpha",
				role="user",
				provider_id="openai",
				model_id=None,
				content="Inspect src/calculator.py for discount logic",
				context_paths=["src/calculator.py"],
				status="completed",
			)
			await db.save_turn(
				turn_id="t_alpha_2",
				session_id="sess_alpha",
				role="assistant",
				provider_id="openai",
				model_id="gpt-5-mini",
				content="Here is the implementation:\n```python\ndef discount(p): return p * 0.9\n```",
				master_plan={"run_id": "run_alpha_1", "intent": "code_implementation", "tasks": []},
				context_paths=["src/calculator.py"],
				usage={"model_id": "gpt-5-mini", "input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
				status="completed",
			)
			await db.save_turn(
				turn_id="t_beta_interrupted",
				session_id="sess_beta",
				role="assistant",
				provider_id="anthropic",
				model_id="claude-sonnet-4-5",
				content="Partial streaming output before crash...",
				status="running",
			)

			# 2. List sessions
			list_resp = await client.get("/v1/sessions", headers=headers)
			assert list_resp.status_code == 200
			sessions = list_resp.json()
			assert len(sessions) == 2
			alpha_meta = next(s for s in sessions if s["session_id"] == "sess_alpha")
			assert alpha_meta["turn_count"] == 2

			# 3. Search turns across sessions
			search_resp = await client.get("/v1/sessions/search?q=discount", headers=headers)
			assert search_resp.status_code == 200
			matches = search_resp.json()
			assert len(matches) >= 2

			# 4. Trigger restart recovery and verify interrupted turn is marked 'canceled' without replaying tools
			rec_resp = await client.post("/v1/recovery/restart-check", headers=headers)
			assert rec_resp.status_code == 200
			assert rec_resp.json()["recovered_turns"] == 1

			beta_session = await client.get("/v1/sessions/sess_beta", headers=headers)
			assert beta_session.status_code == 200
			beta_turns = beta_session.json()["turns"]
			assert beta_turns[0]["status"] == "canceled"
			assert "non-idempotent tool calls were not replayed" in beta_turns[0]["content"]

			# 5. Verify full turn metadata (context_paths, master_plan, usage) on sess_alpha reload
			alpha_session = await client.get("/v1/sessions/sess_alpha", headers=headers)
			alpha_turns = alpha_session.json()["turns"]
			assert alpha_turns[0]["context_paths"] == ["src/calculator.py"]
			assert alpha_turns[1]["master_plan"]["run_id"] == "run_alpha_1"
			assert alpha_turns[1]["usage"]["total_tokens"] == 150
	finally:
		await db.close()


async def test_duplicate_approval_rejection_and_disposable_repo_workflow_with_approval(tmp_path: Path) -> None:
	repo = tmp_path / "phase6_repo"
	repo.mkdir(parents=True, exist_ok=True)
	subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
	subprocess.run(["git", "config", "user.email", "nexus@example.local"], cwd=str(repo), check=True, capture_output=True)
	subprocess.run(["git", "config", "user.name", "NEXUS"], cwd=str(repo), check=True, capture_output=True)
	(repo / "app.py").write_text("def greet(name: str) -> str:\n    return f'Hello, {name}'\n", encoding="utf-8")
	(repo / "test_app.py").write_text(
		"from app import greet\n\ndef test_greet() -> None:\n    assert greet('NEXUS') == 'Hello, NEXUS!'\n",
		encoding="utf-8",
	)
	subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
	subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

	db_path = tmp_path / "phase6_wf.sqlite3"
	token = "phase6-wf-bearer-token-1234567890"
	redactor = SecretRedactor()
	db = DatabaseManager(db_path)
	vault = CredentialVault(redactor)
	config = BackendConfig(db_path=db_path)
	gateway = ModelGateway(config=config, db=db, vault=vault)
	verifier = SessionAuthVerifier(token, redactor)
	app = create_app(gateway, verifier)

	await db.initialize()
	await gateway.master_agent.registry.ensure_seeded()
	try:
		await db.replace_discovered_models("openai", _models())
		headers = {"Authorization": f"Bearer {token}"}
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			# 1. Request approval-gated operation and verify duplicate approval resolution is blocked (HTTP 409)
			appr = await gateway.master_agent.tool_engine.approval_manager.request_approval(
				run_id="run_p6_1",
				task_id="task_1",
				session_id="sess_p6",
				specialist_id="builtin_devops_v1_0_0",
				specialist_display_name="DevOps & Build Engineer",
				tool_id="run_terminal",
				requested_action="Run deployment verification",
				target_resources=["app.py"],
				exact_command_or_change="pytest -q",
				risk_level="high",
			)
			res1 = await client.post(
				f"/v1/approvals/{appr.approval_id}/resolve",
				headers=headers,
				json={"decision": "approve", "reason": "First approval"},
			)
			assert res1.status_code == 200
			assert res1.json()["status"] == "approved"

			# Duplicate approval attempt on already-resolved request returns HTTP 409
			res_dup = await client.post(
				f"/v1/approvals/{appr.approval_id}/resolve",
				headers=headers,
				json={"decision": "reject", "reason": "Duplicate attempt"},
			)
			assert res_dup.status_code == 409

			# 2. Execute coding fix in disposable repo with context attachment ['app.py', 'test_app.py']
			reg = gateway.master_agent.registry
			backend_spec = (await reg.query_agents(slug="backend"))[0]
			await reg.register_new_version(
				"backend",
				backend_spec.model_copy(
					update={
						"tool_permissions": backend_spec.tool_permissions.model_copy(
							update={"write_globs": ["*.py", "**/*.py"]}
						)
					}
				),
				bump="patch",
			)

			plan_resp = await client.post(
				"/v1/master/plan",
				headers=headers,
				json={
					"session_id": "sess_p6",
					"provider_id": "openai",
					"prompt": "Implement updated greet() in python backend app.py to include an exclamation mark and run unit tests in test_app.py.",
					"workspace_root": str(repo),
					"context_paths": ["app.py", "test_app.py"],
				},
			)
			assert plan_resp.status_code == 200
			plan_json = plan_resp.json()
			assert "app.py" in plan_json["context_bundle"]["inspected_files"]
			assert "test_app.py" in plan_json["context_bundle"]["inspected_files"]

			task_ids = [t["task_id"] for t in plan_json["tasks"]]
			backend_tid = next(tid for tid in task_ids if "backend" in tid)
			testing_tid = next(tid for tid in task_ids if "testing" in tid)

			exec_resp = await client.post(
				"/v1/master/execute",
				headers=headers,
				json={
					"session_id": "sess_p6",
					"provider_id": "openai",
					"prompt": "Implement updated greet() in python backend app.py to include an exclamation mark and run unit tests in test_app.py.",
					"workspace_root": str(repo),
					"context_paths": ["app.py", "test_app.py"],
					"task_tool_actions": {
						backend_tid: [
							{
								"tool_id": "apply_patch",
								"arguments": {
									"path": "app.py",
									"target": "return f'Hello, {name}'",
									"replacement": "return f'Hello, {name}!'",
								},
							}
						],
						testing_tid: [
							{
								"tool_id": "run_tests",
								"arguments": {"targets": ["test_app.py"], "framework": "pytest"},
							}
						],
					},
				},
			)
			assert exec_resp.status_code == 200
			report = exec_resp.json()
			assert report["status"] == "verified_completed"
			assert (repo / "app.py").read_text(encoding="utf-8") == "def greet(name: str) -> str:\n    return f'Hello, {name}!'\n"
	finally:
		await db.close()
