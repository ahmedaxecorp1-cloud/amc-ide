"""Typed Tool Registry with input/output schema validation, risk classification, and capability metadata."""

from __future__ import annotations

from typing import Any

from .schemas import ToolDefinition, ToolSchemaValidationError


class ToolRegistry:
	"""Central registry of permission-controlled NEXUS IDE Phase 5 tools."""

	def __init__(self) -> None:
		self._tools: dict[str, ToolDefinition] = self._build_default_tools()

	def get_tool(self, tool_id: str) -> ToolDefinition:
		if tool_id not in self._tools:
			raise KeyError(f"Unknown tool_id '{tool_id}' in ToolRegistry.")
		return self._tools[tool_id]

	def list_tools(self) -> list[ToolDefinition]:
		return list(self._tools.values())

	def list_tool_ids(self) -> frozenset[str]:
		return frozenset(self._tools.keys())

	def validate_arguments(self, tool_id: str, arguments: Any) -> dict[str, Any]:
		"""Validate tool call arguments against the tool's declared JSON Schema."""
		tool = self.get_tool(tool_id)
		if not isinstance(arguments, dict):
			raise ToolSchemaValidationError(
				f"Arguments for tool '{tool_id}' must be a JSON object, got {type(arguments).__name__}."
			)

		schema = tool.input_schema
		required = schema.get("required", [])
		properties: dict[str, dict[str, Any]] = schema.get("properties", {})
		allow_additional = schema.get("additionalProperties", False)

		for req_key in required:
			if req_key not in arguments or arguments[req_key] is None:
				raise ToolSchemaValidationError(
					f"Missing required argument '{req_key}' for tool '{tool_id}'."
				)

		if not allow_additional and properties:
			unknown_keys = [k for k in arguments if k not in properties]
			if unknown_keys:
				raise ToolSchemaValidationError(
					f"Unknown argument(s) {unknown_keys} for tool '{tool_id}'."
				)

		for key, val in arguments.items():
			if val is None or key not in properties:
				continue
			prop_schema = properties[key]
			expected_type = prop_schema.get("type")
			if expected_type == "string" and not isinstance(val, str):
				raise ToolSchemaValidationError(
					f"Argument '{key}' for tool '{tool_id}' must be a string."
				)
			elif expected_type == "integer" and (isinstance(val, bool) or not isinstance(val, int)):
				raise ToolSchemaValidationError(
					f"Argument '{key}' for tool '{tool_id}' must be an integer."
				)
			elif expected_type == "number" and (isinstance(val, bool) or not isinstance(val, (int, float))):
				raise ToolSchemaValidationError(
					f"Argument '{key}' for tool '{tool_id}' must be a number."
				)
			elif expected_type == "boolean" and not isinstance(val, bool):
				raise ToolSchemaValidationError(
					f"Argument '{key}' for tool '{tool_id}' must be a boolean."
				)
			elif expected_type == "array" and not isinstance(val, list):
				raise ToolSchemaValidationError(
					f"Argument '{key}' for tool '{tool_id}' must be an array."
				)

		return dict(arguments)

	def _build_default_tools(self) -> dict[str, ToolDefinition]:
		defs = [
			ToolDefinition(
				tool_id="read_file",
				version="1.0.0",
				display_name="Read Workspace File",
				description="Read lines from a file inside the authorized workspace.",
				input_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"start_line": {"type": "integer"},
						"end_line": {"type": "integer"},
					},
					"required": ["path"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"content": {"type": "string"},
						"line_count": {"type": "integer"},
					},
					"required": ["path", "content"],
				},
				required_capabilities=["filesystem_read"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="list_directory",
				version="1.0.0",
				display_name="List Workspace Directory",
				description="List files and subdirectories within the authorized workspace.",
				input_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"recursive": {"type": "boolean"},
						"max_entries": {"type": "integer"},
					},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"entries": {"type": "array"}},
					"required": ["entries"],
				},
				required_capabilities=["filesystem_read"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="search_workspace",
				version="1.0.0",
				display_name="Search Files & Text",
				description="Search files and text patterns within the authorized workspace.",
				input_schema={
					"type": "object",
					"properties": {
						"query": {"type": "string"},
						"file_glob": {"type": "string"},
						"is_regex": {"type": "boolean"},
						"max_results": {"type": "integer"},
					},
					"required": ["query"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"matches": {"type": "array"}},
					"required": ["matches"],
				},
				required_capabilities=["filesystem_read"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=20.0,
			),
			ToolDefinition(
				tool_id="create_file",
				version="1.0.0",
				display_name="Create Workspace File",
				description="Create a new file within authorized write globs without overwriting dirty user work.",
				input_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"content": {"type": "string"},
						"overwrite": {"type": "boolean"},
					},
					"required": ["path", "content"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"diff": {"type": "string"},
						"checkpoint_ref": {"type": "string"},
					},
					"required": ["path"],
				},
				required_capabilities=["filesystem_write"],
				workspace_scope="write_scoped",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=20.0,
			),
			ToolDefinition(
				tool_id="apply_patch",
				version="1.0.0",
				display_name="Apply Validated Patch",
				description="Apply a surgical target-to-replacement patch to a workspace file while preserving unrelated user edits.",
				input_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"target": {"type": "string"},
						"replacement": {"type": "string"},
					},
					"required": ["path", "target", "replacement"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"diff": {"type": "string"},
						"checkpoint_ref": {"type": "string"},
					},
					"required": ["path", "diff"],
				},
				required_capabilities=["filesystem_write"],
				workspace_scope="write_scoped",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=20.0,
			),
			ToolDefinition(
				tool_id="propose_edit",
				version="1.0.0",
				display_name="Propose or Apply Scoped File Edit",
				description="Create a new file or apply a validated surgical patch within specialist write globs.",
				input_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"target": {"type": "string"},
						"replacement": {"type": "string"},
						"content": {"type": "string"},
						"overwrite": {"type": "boolean"},
					},
					"required": ["path"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"diff": {"type": "string"},
						"checkpoint_ref": {"type": "string"},
					},
					"required": ["path"],
				},
				required_capabilities=["filesystem_write"],
				workspace_scope="write_scoped",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=20.0,
			),
			ToolDefinition(
				tool_id="preview_diff",
				version="1.0.0",
				display_name="Preview Unified Diff",
				description="Preview the unified diff of a proposed file change without mutating disk.",
				input_schema={
					"type": "object",
					"properties": {
						"path": {"type": "string"},
						"target": {"type": "string"},
						"replacement": {"type": "string"},
						"proposed_content": {"type": "string"},
					},
					"required": ["path"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"path": {"type": "string"}, "diff": {"type": "string"}},
					"required": ["path", "diff"],
				},
				required_capabilities=["filesystem_read"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="restore_checkpoint",
				version="1.0.0",
				display_name="Restore Verified Checkpoint",
				description="Restore one or more files from a verified Git/snapshot checkpoint.",
				input_schema={
					"type": "object",
					"properties": {
						"checkpoint_ref": {"type": "string"},
						"paths": {"type": "array"},
					},
					"required": ["checkpoint_ref"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"restored_files": {"type": "array"}},
					"required": ["restored_files"],
				},
				required_capabilities=["filesystem_write"],
				workspace_scope="write_scoped",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=20.0,
			),
			ToolDefinition(
				tool_id="run_terminal",
				version="1.0.0",
				display_name="Execute Scoped Terminal Command",
				description="Execute an approved command in the workspace with timeout and process-tree cleanup.",
				input_schema={
					"type": "object",
					"properties": {
						"command": {"type": "string"},
						"cwd": {"type": "string"},
						"timeout_sec": {"type": "number"},
					},
					"required": ["command"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"exit_code": {"type": "integer"},
						"stdout": {"type": "string"},
						"stderr": {"type": "string"},
					},
					"required": ["exit_code", "stdout", "stderr"],
				},
				required_capabilities=["terminal_exec"],
				workspace_scope="terminal_scoped",
				risk_level="high",
				requires_approval_by_default=True,
				timeout_sec=45.0,
			),
			ToolDefinition(
				tool_id="git_status",
				version="1.0.0",
				display_name="Inspect Git Status",
				description="Inspect current branch, modified, staged, and untracked files.",
				input_schema={
					"type": "object",
					"properties": {},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"branch": {"type": "string"},
						"modified": {"type": "array"},
						"untracked": {"type": "array"},
					},
					"required": ["branch"],
				},
				required_capabilities=["git_read"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="git_diff",
				version="1.0.0",
				display_name="Inspect Git Diff",
				description="Inspect unified Git diff for workspace changes.",
				input_schema={
					"type": "object",
					"properties": {
						"base_ref": {"type": "string"},
						"paths": {"type": "array"},
					},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"diff": {"type": "string"}},
					"required": ["diff"],
				},
				required_capabilities=["git_read"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="git_worktree_create",
				version="1.0.0",
				display_name="Create Isolated Git Worktree",
				description="Create an isolated temporary Git worktree for a specialist task.",
				input_schema={
					"type": "object",
					"properties": {
						"task_id": {"type": "string"},
					},
					"required": ["task_id"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"worktree_path": {"type": "string"},
						"branch_name": {"type": "string"},
					},
					"required": ["worktree_path", "branch_name"],
				},
				required_capabilities=["git_worktree"],
				workspace_scope="worktree_isolated",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=30.0,
			),
			ToolDefinition(
				tool_id="git_worktree_merge",
				version="1.0.0",
				display_name="Integrate Verified Worktree Changes",
				description="Detect conflicts and integrate verified changes from an isolated worktree into the main workspace.",
				input_schema={
					"type": "object",
					"properties": {
						"worktree_path": {"type": "string"},
						"cleanup_after": {"type": "boolean"},
					},
					"required": ["worktree_path"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"integrated_files": {"type": "array"},
						"diff": {"type": "string"},
						"checkpoint_ref": {"type": "string"},
					},
					"required": ["integrated_files"],
				},
				required_capabilities=["git_worktree"],
				workspace_scope="worktree_isolated",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=30.0,
			),
			ToolDefinition(
				tool_id="git_worktree_cleanup",
				version="1.0.0",
				display_name="Clean Up Temporary Worktree",
				description="Remove a temporary specialist Git worktree and its task branch safely.",
				input_schema={
					"type": "object",
					"properties": {
						"worktree_path": {"type": "string"},
					},
					"required": ["worktree_path"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"removed": {"type": "boolean"}},
					"required": ["removed"],
				},
				required_capabilities=["git_worktree"],
				workspace_scope="worktree_isolated",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=20.0,
			),
			ToolDefinition(
				tool_id="search_symbols",
				version="1.0.0",
				display_name="Search Code Symbols",
				description="Search classes, functions, interfaces, and methods across the workspace.",
				input_schema={
					"type": "object",
					"properties": {
						"query": {"type": "string"},
						"file_glob": {"type": "string"},
						"max_results": {"type": "integer"},
					},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"symbols": {"type": "array"}},
					"required": ["symbols"],
				},
				required_capabilities=["code_intelligence"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="find_definitions_references",
				version="1.0.0",
				display_name="Find Definitions & References",
				description="Find symbol definitions and call/import references across the workspace.",
				input_schema={
					"type": "object",
					"properties": {
						"symbol": {"type": "string"},
						"max_results": {"type": "integer"},
					},
					"required": ["symbol"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"definitions": {"type": "array"},
						"references": {"type": "array"},
					},
					"required": ["definitions", "references"],
				},
				required_capabilities=["code_intelligence"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="get_diagnostics",
				version="1.0.0",
				display_name="Inspect Diagnostics",
				description="Inspect syntax, compile, and IDE language diagnostics for workspace files.",
				input_schema={
					"type": "object",
					"properties": {
						"paths": {"type": "array"},
					},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"diagnostics": {"type": "array"}},
					"required": ["diagnostics"],
				},
				required_capabilities=["code_intelligence"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="discover_tests",
				version="1.0.0",
				display_name="Discover Automated Tests",
				description="Discover unit and integration test files and test cases in the workspace.",
				input_schema={
					"type": "object",
					"properties": {},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"framework": {"type": "string"},
						"test_files": {"type": "array"},
						"test_cases": {"type": "array"},
					},
					"required": ["framework", "test_files"],
				},
				required_capabilities=["testing"],
				workspace_scope="read_only",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=15.0,
			),
			ToolDefinition(
				tool_id="run_tests",
				version="1.0.0",
				display_name="Run Unit & Integration Tests",
				description="Execute real unit/integration tests and capture verified exit codes and failure tracebacks.",
				input_schema={
					"type": "object",
					"properties": {
						"targets": {"type": "array"},
						"framework": {"type": "string"},
						"timeout_sec": {"type": "number"},
					},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"passed": {"type": "boolean"},
						"exit_code": {"type": "integer"},
						"passed_count": {"type": "integer"},
						"failed_count": {"type": "integer"},
					},
					"required": ["passed", "exit_code"],
				},
				required_capabilities=["testing"],
				workspace_scope="terminal_scoped",
				risk_level="medium",
				requires_approval_by_default=False,
				timeout_sec=60.0,
			),
			ToolDefinition(
				tool_id="run_typecheck_lint",
				version="1.0.0",
				display_name="Run Typecheck & Lint",
				description="Execute syntax, typecheck, and lint verification on workspace files.",
				input_schema={
					"type": "object",
					"properties": {
						"targets": {"type": "array"},
					},
					"required": [],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"passed": {"type": "boolean"},
						"diagnostics": {"type": "array"},
					},
					"required": ["passed"],
				},
				required_capabilities=["testing"],
				workspace_scope="terminal_scoped",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=45.0,
			),
			ToolDefinition(
				tool_id="run_playwright_test",
				version="1.0.0",
				display_name="Run Authorized Playwright Browser Test",
				description="Execute an explicitly authorized Playwright browser verification test.",
				input_schema={
					"type": "object",
					"properties": {
						"test_file": {"type": "string"},
						"timeout_sec": {"type": "number"},
					},
					"required": ["test_file"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {
						"passed": {"type": "boolean"},
						"exit_code": {"type": "integer"},
					},
					"required": ["passed", "exit_code"],
				},
				required_capabilities=["browser_testing"],
				workspace_scope="browser_scoped",
				risk_level="high",
				requires_approval_by_default=True,
				timeout_sec=90.0,
			),
			ToolDefinition(
				tool_id="generate_image",
				version="1.0.0",
				display_name="Generate Visual Asset",
				description="Generate an image asset using an eligible image-generation model.",
				input_schema={
					"type": "object",
					"properties": {
						"prompt": {"type": "string"},
						"output_path": {"type": "string"},
					},
					"required": ["prompt", "output_path"],
					"additionalProperties": False,
				},
				output_schema={
					"type": "object",
					"properties": {"output_path": {"type": "string"}},
					"required": ["output_path"],
				},
				required_capabilities=["image_generation"],
				workspace_scope="write_scoped",
				risk_level="low",
				requires_approval_by_default=False,
				timeout_sec=45.0,
			),
		]
		return {d.tool_id: d for d in defs}
