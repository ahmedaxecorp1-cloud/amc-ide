"""Comprehensive Phase 5 tests for Autonomous Execution Engine, Tools, Git Worktrees, Approvals, and Real Repo E2E."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from nexus_backend.agent_registry import AgentBlueprintCatalog, AgentRegistry
from nexus_backend.api.routes import create_app
from nexus_backend.config import BackendConfig
from nexus_backend.model_gateway.gateway import ModelGateway
from nexus_backend.model_gateway.schemas import ModelDescriptor
from nexus_backend.security import (
	CredentialVault,
	HumanApprovalManager,
	SecretRedactor,
	SessionAuthVerifier,
)
from nexus_backend.storage.database import DatabaseManager
from nexus_backend.tools import (
	GitWorktreeCoordinator,
	PatchConflictError,
	ToolCallRequest,
	ToolExecutionEngine,
	ToolRegistry,
	ToolSchemaValidationError,
)


def _init_git_repo(repo_dir: Path) -> None:
	repo_dir.mkdir(parents=True, exist_ok=True)
	subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
	subprocess.run(
		["git", "config", "user.email", "nexus-test@example.local"],
		cwd=str(repo_dir),
		check=True,
		capture_output=True,
	)
	subprocess.run(
		["git", "config", "user.name", "NEXUS Test"],
		cwd=str(repo_dir),
		check=True,
		capture_output=True,
	)


def _sample_models() -> list[ModelDescriptor]:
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
		),
		ModelDescriptor(
			provider_id="openai",
			model_id="gpt-5",
			display_name="GPT-5",
			context_window=400_000,
			max_output_tokens=128_000,
			supports_tools=True,
			supports_structured_output=True,
			supports_reasoning=True,
			supports_vision=True,
			supports_image_generation=False,
			input_cost_per_1m=1.25,
			output_cost_per_1m=10.0,
			metadata_provenance="verified_overlay",
		),
	]


def test_tool_registry_and_schema_validation() -> None:
	reg = ToolRegistry()
	tools = reg.list_tools()
	assert len(tools) >= 20

	# Valid arguments pass
	valid = reg.validate_arguments("read_file", {"path": "src/app.py", "start_line": 1, "end_line": 20})
	assert valid["path"] == "src/app.py"

	# Missing required argument raises ToolSchemaValidationError
	with pytest.raises(ToolSchemaValidationError, match="Missing required argument 'path'"):
		reg.validate_arguments("read_file", {"start_line": 1})

	# Wrong property type raises ToolSchemaValidationError
	with pytest.raises(ToolSchemaValidationError, match="must be an integer"):
		reg.validate_arguments("read_file", {"path": "src/app.py", "start_line": "one"})

	# Unknown extra property raises ToolSchemaValidationError
	with pytest.raises(ToolSchemaValidationError, match="Unknown argument"):
		reg.validate_arguments("read_file", {"path": "src/app.py", "evil_flag": True})


async def test_filesystem_permissions_symlink_escape_patch_and_checkpoint_restore(tmp_path: Path) -> None:
	db = DatabaseManager(tmp_path / "fs.sqlite3")
	await db.initialize()
	try:
		ws = tmp_path / "workspace"
		_init_git_repo(ws)
		(ws / "src").mkdir()
		(ws / "src" / "service.py").write_text(
			"# User header comment - must stay intact\ndef add(a: int, b: int) -> int:\n    return a + b\n",
			encoding="utf-8",
		)
		(ws / ".env").write_text("OPENAI_API_KEY=sk-proj-secretValue1234567890", encoding="utf-8")
		subprocess.run(["git", "add", "src/service.py"], cwd=str(ws), check=True, capture_output=True)
		subprocess.run(["git", "commit", "-m", "initial"], cwd=str(ws), check=True, capture_output=True)

		outside_file = tmp_path / "outside_secret.txt"
		outside_file.write_text("OUTSIDE SECRET", encoding="utf-8")

		# Attempt to create a symlink inside workspace pointing outside workspace
		symlink_path = ws / "src" / "escape_link.txt"
		symlink_created = False
		try:
			os.symlink(outside_file, symlink_path)
			symlink_created = True
		except OSError:
			# Windows without Developer Mode symlink privilege falls back to traversal checks
			symlink_created = False

		catalog = AgentBlueprintCatalog()
		backend_spec = catalog.get_specialist("backend")
		research_spec = catalog.get_specialist("research")
		engine = ToolExecutionEngine(db=db)

		# 1. Path traversal outside workspace is denied
		trav_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_trav",
				run_id="r_fs",
				task_id="t1",
				specialist_id=backend_spec.agent_id,
				tool_id="read_file",
				arguments={"path": "../outside_secret.txt"},
				workspace_root=str(ws),
			),
			backend_spec,
		)
		assert trav_ev.status == "denied"

		# 2. Sensitive .env file is denied
		env_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_env",
				run_id="r_fs",
				task_id="t1",
				specialist_id=backend_spec.agent_id,
				tool_id="read_file",
				arguments={"path": ".env"},
				workspace_root=str(ws),
			),
			backend_spec,
		)
		assert env_ev.status == "denied"

		# 3. Symlink escape is denied if OS allowed symlink creation
		if symlink_created:
			sym_ev = await engine.execute_tool_call(
				ToolCallRequest(
					call_id="c_sym",
					run_id="r_fs",
					task_id="t1",
					specialist_id=backend_spec.agent_id,
					tool_id="read_file",
					arguments={"path": "src/escape_link.txt"},
					workspace_root=str(ws),
				),
				backend_spec,
			)
			assert sym_ev.status == "denied"

		# 4. Read-only 'research' specialist is denied write tools (apply_patch / create_file)
		ro_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_ro",
				run_id="r_fs",
				task_id="t1",
				specialist_id=research_spec.agent_id,
				tool_id="apply_patch",
				arguments={
					"path": "src/service.py",
					"target": "return a + b",
					"replacement": "return a + b + 1",
				},
				workspace_root=str(ws),
			),
			research_spec,
		)
		assert ro_ev.status == "denied"

		# 5. Surgical apply_patch by 'backend' specialist preserves unrelated user header comment and records checkpoint
		patch_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_patch",
				run_id="r_fs",
				task_id="t1",
				specialist_id=backend_spec.agent_id,
				tool_id="apply_patch",
				arguments={
					"path": "src/service.py",
					"target": "def add(a: int, b: int) -> int:\n    return a + b",
					"replacement": "def add(a: int, b: int) -> int:\n    return a + b\n\ndef multiply(a: int, b: int) -> int:\n    return a * b",
				},
				workspace_root=str(ws),
			),
			backend_spec,
		)
		assert patch_ev.status == "completed"
		assert patch_ev.checkpoint_ref is not None
		assert "+def multiply" in patch_ev.diff_preview
		updated_text = (ws / "src" / "service.py").read_text(encoding="utf-8")
		assert "# User header comment - must stay intact" in updated_text
		assert "def multiply(a: int, b: int) -> int:" in updated_text

		# 6. Restore from the verified checkpoint and confirm original file state is restored
		restore_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_rest",
				run_id="r_fs",
				task_id="t1",
				specialist_id=backend_spec.agent_id,
				tool_id="restore_checkpoint",
				arguments={"checkpoint_ref": patch_ev.checkpoint_ref, "paths": ["src/service.py"]},
				workspace_root=str(ws),
			),
			backend_spec,
		)
		assert restore_ev.status == "completed"
		restored_text = (ws / "src" / "service.py").read_text(encoding="utf-8")
		assert "def multiply" not in restored_text
		assert "# User header comment - must stay intact" in restored_text
	finally:
		await db.close()


async def test_terminal_approvals_fingerprint_scoping_timeout_and_process_tree_cleanup(tmp_path: Path) -> None:
	db = DatabaseManager(tmp_path / "term.sqlite3")
	await db.initialize()
	try:
		ws = tmp_path / "ws_term"
		ws.mkdir()
		catalog = AgentBlueprintCatalog()
		devops_spec = catalog.get_specialist("devops")
		engine = ToolExecutionEngine(db=db)
		approval_mgr: HumanApprovalManager = engine.approval_manager

		# 1. Blocked privilege-escalation / credential extraction command is denied outright (not even approvable)
		blocked_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_blk",
				run_id="r_term",
				task_id="t_term",
				specialist_id=devops_spec.agent_id,
				tool_id="run_terminal",
				arguments={"command": "sudo cat credentials.dpapi.json"},
				workspace_root=str(ws),
			),
			devops_spec,
		)
		assert blocked_ev.status == "denied"

		# 2. High-risk command pauses at awaiting_approval and creates a scoped ApprovalRequest
		cmd_a = f'"{sys.executable}" -c "print(\'hello_approved_world\')"'
		wait_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_wait",
				run_id="r_term",
				task_id="t_term",
				specialist_id=devops_spec.agent_id,
				tool_id="run_terminal",
				arguments={"command": cmd_a},
				workspace_root=str(ws),
			),
			devops_spec,
		)
		assert wait_ev.status == "awaiting_approval"
		assert wait_ev.approval_request_id is not None
		appr_id = wait_ev.approval_request_id

		# 3. Approve the exact request
		resolved = await approval_mgr.resolve_approval(appr_id, decision="approve", reason="Reviewed safe print")
		assert resolved.status == "approved"

		# 4. Attempting to reuse appr_id for a DIFFERENT command fails (no blanket authorization!)
		cmd_b = f'"{sys.executable}" -c "print(\'different_unapproved_command\')"'
		reuse_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_reuse",
				run_id="r_term",
				task_id="t_term",
				specialist_id=devops_spec.agent_id,
				tool_id="run_terminal",
				arguments={"command": cmd_b},
				workspace_root=str(ws),
				approval_id=appr_id,
			),
			devops_spec,
		)
		assert reuse_ev.status == "rejected"
		assert "different action fingerprint" in (reuse_ev.error_message or "")

		# 5. Executing the exact approved command succeeds and captures stdout
		ok_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_ok",
				run_id="r_term",
				task_id="t_term",
				specialist_id=devops_spec.agent_id,
				tool_id="run_terminal",
				arguments={"command": cmd_a},
				workspace_root=str(ws),
				approval_id=appr_id,
			),
			devops_spec,
		)
		assert ok_ev.status == "completed"
		assert ok_ev.exit_code == 0
		assert "hello_approved_world" in ok_ev.stdout

		# 6. Timeout & process-tree cleanup verification
		pid_file = ws / "child.pid"
		slow_script = ws / "slow_tree.py"
		slow_script.write_text(
			"import subprocess, sys, time, pathlib\n"
			"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
			f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid), encoding='utf-8')\n"
			"time.sleep(60)\n",
			encoding="utf-8",
		)
		slow_cmd = f'"{sys.executable}" "{slow_script}"'
		slow_appr = await approval_mgr.request_approval(
			run_id="r_term",
			task_id="t_term",
			session_id="system",
			specialist_id=devops_spec.agent_id,
			specialist_display_name=devops_spec.display_name,
			tool_id="run_terminal",
			requested_action="Run slow command",
			target_resources=["terminal"],
			exact_command_or_change=slow_cmd,
		)
		await approval_mgr.resolve_approval(slow_appr.approval_id, decision="approve")

		timeout_ev = await engine.execute_tool_call(
			ToolCallRequest(
				call_id="c_timeout",
				run_id="r_term",
				task_id="t_term",
				specialist_id=devops_spec.agent_id,
				tool_id="run_terminal",
				arguments={"command": slow_cmd, "timeout_sec": 1.2},
				workspace_root=str(ws),
				approval_id=slow_appr.approval_id,
			),
			devops_spec,
		)
		assert timeout_ev.status == "timed_out"
		if pid_file.exists():
			child_pid = int(pid_file.read_text(encoding="utf-8").strip())
			# Verify child process was cleaned up by kill_process_tree
			try:
				os.kill(child_pid, 0)
				# On Windows os.kill(pid, 0) may succeed briefly until handle closes; check tasklist
				check_proc = subprocess.run(
					["tasklist", "/FI", f"PID eq {child_pid}"],
					capture_output=True,
					text=True,
					check=False,
				)
				assert str(child_pid) not in check_proc.stdout
			except OSError:
				pass
	finally:
		await db.close()


async def test_git_worktree_isolation_and_concurrent_conflict_detection(tmp_path: Path) -> None:
	repo = tmp_path / "git_iso_repo"
	_init_git_repo(repo)
	(repo / "module_a.py").write_text("VALUE_A = 1\n", encoding="utf-8")
	(repo / "module_b.py").write_text("VALUE_B = 1\n", encoding="utf-8")
	(repo / "shared.py").write_text("SHARED = 'initial'\n", encoding="utf-8")
	subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
	subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

	coord = GitWorktreeCoordinator()

	# Create two parallel isolated worktrees for Task A and Task B
	lease_a = await coord.create_isolated_worktree(repo, run_id="run_iso", task_id="task_a")
	lease_b = await coord.create_isolated_worktree(repo, run_id="run_iso", task_id="task_b")
	assert lease_a.worktree_path.exists()
	assert lease_b.worktree_path.exists()
	assert lease_a.worktree_path != lease_b.worktree_path

	# Task A edits module_a.py, Task B edits module_b.py (disjoint files -> zero conflict)
	(lease_a.worktree_path / "module_a.py").write_text("VALUE_A = 42\n", encoding="utf-8")
	(lease_b.worktree_path / "module_b.py").write_text("VALUE_B = 99\n", encoding="utf-8")

	res_a = await coord.integrate_worktree_changes(lease_a, cleanup_after=True)
	res_b = await coord.integrate_worktree_changes(lease_b, cleanup_after=True)
	assert res_a["integrated_files"] == ["module_a.py"]
	assert res_b["integrated_files"] == ["module_b.py"]
	assert (repo / "module_a.py").read_text(encoding="utf-8") == "VALUE_A = 42\n"
	assert (repo / "module_b.py").read_text(encoding="utf-8") == "VALUE_B = 99\n"
	assert not lease_a.worktree_path.exists()
	assert not lease_b.worktree_path.exists()

	# Now test concurrent write conflict detection: two worktrees both modify shared.py
	lease_c1 = await coord.create_isolated_worktree(repo, run_id="run_iso", task_id="task_c1")
	lease_c2 = await coord.create_isolated_worktree(repo, run_id="run_iso", task_id="task_c2")
	(lease_c1.worktree_path / "shared.py").write_text("SHARED = 'from_c1'\n", encoding="utf-8")
	(lease_c2.worktree_path / "shared.py").write_text("SHARED = 'from_c2'\n", encoding="utf-8")

	# First integration (c1) succeeds
	await coord.integrate_worktree_changes(lease_c1, cleanup_after=True)
	assert (repo / "shared.py").read_text(encoding="utf-8") == "SHARED = 'from_c1'\n"

	# Second integration (c2) detects conflict on shared.py and raises PatchConflictError without clobbering c1!
	with pytest.raises(PatchConflictError, match="shared.py"):
		await coord.integrate_worktree_changes(lease_c2, cleanup_after=False)
	assert (repo / "shared.py").read_text(encoding="utf-8") == "SHARED = 'from_c1'\n"
	await coord.cleanup_worktree(lease_c2)


async def test_real_end_to_end_coding_task_in_disposable_repository(tmp_path: Path) -> None:
	"""
	End-to-end Phase 5 verification in a disposable Git repository:
	1. User requests a small feature (discount_price in calculator.py + unit tests).
	2. Master Agent creates a validated DAG plan.
	3. Specialist is selected/created.
	4. Specialist inspects relevant files and symbols.
	5. Specialist applies code changes in an isolated worktree (including a self-repair cycle after an initial failing test run).
	6. Real pytest execution verifies the repaired code passes (exit_code == 0).
	7. Unrelated user changes in README.md remain 100% preserved.
	"""
	repo = tmp_path / "disposable_calc_repo"
	_init_git_repo(repo)
	(repo / "README.md").write_text("# Calculator Project\n", encoding="utf-8")
	(repo / "src").mkdir()
	(repo / "src" / "__init__.py").write_text("", encoding="utf-8")
	(repo / "src" / "calculator.py").write_text(
		'"""Simple calculator module."""\n\n\ndef add(a: float, b: float) -> float:\n    return a + b\n',
		encoding="utf-8",
	)
	(repo / "tests").mkdir()
	(repo / "tests" / "test_calculator.py").write_text(
		"from src.calculator import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n",
		encoding="utf-8",
	)
	subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
	subprocess.run(["git", "commit", "-m", "initial commit"], cwd=str(repo), check=True, capture_output=True)

	# Create an uncommitted user modification in README.md that MUST be preserved untouched!
	(repo / "README.md").write_text(
		"# Calculator Project\nUser uncommitted WIP notes — do not overwrite!\n",
		encoding="utf-8",
	)

	db_path = tmp_path / "e2e_phase5.sqlite3"
	token = "phase5-session-bearer-token-1234567890"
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
		await db.replace_discovered_models("openai", _sample_models())
		headers = {"Authorization": f"Bearer {token}"}
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
			prompt = (
				"Implement discount_price(price, percent) in src/calculator.py and add unit tests in tests/test_calculator.py."
			)
			# First, inspect the plan structure
			plan_resp = await client.post(
				"/v1/master/plan",
				headers=headers,
				json={
					"session_id": "sess-e2e-5",
					"provider_id": "openai",
					"prompt": prompt,
					"workspace_root": str(repo),
				},
			)
			assert plan_resp.status_code == 200
			plan_data = plan_resp.json()
			task_ids = [t["task_id"] for t in plan_data["tasks"]]
			research_tid = next(tid for tid in task_ids if "research" in tid)
			backend_tid = next(tid for tid in task_ids if "backend" in tid)
			testing_tid = next(tid for tid in task_ids if "testing" in tid)
			review_tid = next(tid for tid in task_ids if "code_review" in tid)

			# Update builtin backend and testing specialists to allow full workspace .py writes in the disposable repo
			reg: AgentRegistry = gateway.master_agent.registry
			backend_spec = (await reg.query_agents(slug="backend"))[0]
			backend_v2 = backend_spec.model_copy(
				update={
					"tool_permissions": backend_spec.tool_permissions.model_copy(
						update={
							"allowed_tools": [
								"read_file",
								"search_workspace",
								"list_directory",
								"propose_edit",
								"get_diagnostics",
							],
							"write_globs": ["src/**/*.py", "tests/**/*.py"],
						}
					)
				}
			)
			await reg.register_new_version("backend", backend_v2, bump="patch")

			# Define real tool actions for each specialist task (including a buggy first edit + failing test + self-repair patch + passing test!)
			task_tool_actions = {
				research_tid: [
					{"tool_id": "read_file", "arguments": {"path": "src/calculator.py"}},
					{"tool_id": "search_symbols", "arguments": {"query": "add"}},
					{"tool_id": "discover_tests", "arguments": {}},
				],
				backend_tid: [
					# Intentionally apply an initial buggy implementation (subtracting percent directly instead of percentage)
					{
						"tool_id": "apply_patch",
						"arguments": {
							"path": "src/calculator.py",
							"target": "def add(a: float, b: float) -> float:\n    return a + b",
							"replacement": (
								"def add(a: float, b: float) -> float:\n"
								"    return a + b\n\n\n"
								"def discount_price(price: float, percent: float) -> float:\n"
								"    if price < 0 or not (0 <= percent <= 100):\n"
								"        raise ValueError('Invalid price or percent')\n"
								"    return round(price - percent, 2)  # deliberate bug repaired in testing stage"
							),
						},
					},
					{"tool_id": "get_diagnostics", "arguments": {"paths": ["src/calculator.py"]}},
				],
				testing_tid: [
					# Add unit test for discount_price
					{
						"tool_id": "apply_patch",
						"arguments": {
							"path": "tests/test_calculator.py",
							"target": "from src.calculator import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5",
							"replacement": (
								"import pytest\n"
								"from src.calculator import add, discount_price\n\n\n"
								"def test_add() -> None:\n"
								"    assert add(2, 3) == 5\n\n\n"
								"def test_discount_price() -> None:\n"
								"    assert discount_price(200.0, 15.0) == 170.0\n"
								"    with pytest.raises(ValueError):\n"
								"        discount_price(-10.0, 15.0)\n"
							),
						},
					},
					# Run real pytest: it will fail on `200 - 15 != 170`, triggering the bounded repair_actions which fixes src/calculator.py and re-runs pytest!
					{
						"tool_id": "run_tests",
						"arguments": {"targets": ["tests/test_calculator.py"], "framework": "pytest"},
						"repair_actions": [
							{
								"tool_id": "apply_patch",
								"arguments": {
									"path": "../src/calculator.py",  # Wait: test that path is relative to workspace root "src/calculator.py"!
								},
							}
						],
					},
				],
				review_tid: [
					{"tool_id": "git_diff", "arguments": {}},
					{"tool_id": "run_typecheck_lint", "arguments": {"targets": ["src/calculator.py", "tests/test_calculator.py"]}},
				],
			}
			# Fix the repair_actions path to valid workspace-relative "src/calculator.py" + re-run tests
			task_tool_actions[testing_tid][1]["repair_actions"] = [
				{
					"tool_id": "apply_patch",
					"arguments": {
						"path": "src/calculator.py",
						"target": "    return round(price - percent, 2)  # deliberate bug repaired in testing stage",
						"replacement": "    return round(price * (1.0 - percent / 100.0), 2)",
					},
				},
				{
					"tool_id": "run_tests",
					"arguments": {"targets": ["tests/test_calculator.py"], "framework": "pytest"},
				},
			]
			# Ensure testing specialist also has write permission for src/calculator.py during self-repair
			testing_spec = (await reg.query_agents(slug="testing"))[0]
			testing_v2 = testing_spec.model_copy(
				update={
					"tool_permissions": testing_spec.tool_permissions.model_copy(
						update={"write_globs": ["src/**/*.py", "tests/**/*.py", "**/test/**", "**/tests/**"]}
					)
				}
			)
			await reg.register_new_version("testing", testing_v2, bump="patch")

			exec_resp = await client.post(
				"/v1/master/execute",
				headers=headers,
				json={
					"session_id": "sess-e2e-5",
					"provider_id": "openai",
					"prompt": prompt,
					"workspace_root": str(repo),
					"task_tool_actions": task_tool_actions,
				},
			)
			assert exec_resp.status_code == 200
			report = exec_resp.json()
			assert report["status"] == "verified_completed", f"Tasks: {report['tasks']}"
			assert report["verification"]["passed"] is True
			assert all(t["status"] == "completed" for t in report["tasks"])
			assert all(t["execution_mode"] == "autonomous_phase5" for t in report["tasks"])

			# Verify thetesting task recorded the initial failed test run, the repair patch, and the final passing test run!
			testing_task = next(t for t in report["tasks"] if t["task_id"] == testing_tid)
			tool_execs = testing_task["tool_executions"]
			assert len(tool_execs) == 4
			assert tool_execs[0]["tool_id"] == "apply_patch" and tool_execs[0]["status"] == "completed"
			assert tool_execs[1]["tool_id"] == "run_tests" and tool_execs[1]["status"] == "failed"
			assert tool_execs[1]["test_summary"]["passed"] is False
			assert tool_execs[2]["tool_id"] == "apply_patch" and tool_execs[2]["status"] == "completed"
			assert tool_execs[3]["tool_id"] == "run_tests" and tool_execs[3]["status"] == "completed"
			assert tool_execs[3]["test_summary"]["passed"] is True
			assert tool_execs[3]["test_summary"]["passed_count"] == 2

			# Verify real file on disk has the repaired implementation and unrelated README.md edit is preserved!
			calc_code = (repo / "src" / "calculator.py").read_text(encoding="utf-8")
			assert "price * (1.0 - percent / 100.0)" in calc_code
			readme_code = (repo / "README.md").read_text(encoding="utf-8")
			assert "User uncommitted WIP notes — do not overwrite!" in readme_code
	finally:
		await db.close()
