"""Permission-controlled Phase 5 ToolExecutionEngine coordinating validation, approvals, and execution."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from ..agent_registry.schemas import AgentSpecification
from ..security.approval_manager import HumanApprovalManager
from ..security.policy import ApprovalGateClassifier, PromptInjectionGuard, WorkspacePermissionGuard
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager
from .code_intelligence import CodeIntelligenceEngine
from .filesystem import ScopedFilesystemTools
from .git_worktree import GitWorktreeCoordinator
from .registry import ToolRegistry
from .schemas import (
	PatchConflictError,
	ToolCallRequest,
	ToolExecutionEvidence,
	ToolPermissionDeniedError,
	ToolRiskLevel,
	ToolSchemaValidationError,
)
from .terminal import CommandSafetyClassifier, ScopedTerminalExecutor
from .testing_runner import TestingAndDebuggingRunner

_EXPANDED_TOOL_EQUIVALENTS: dict[str, frozenset[str]] = {
	"propose_edit": frozenset(
		{
			"propose_edit",
			"create_file",
			"apply_patch",
			"preview_diff",
			"restore_checkpoint",
			"git_worktree_create",
			"git_worktree_merge",
			"git_worktree_cleanup",
		}
	),
	"read_file": frozenset({"read_file", "preview_diff"}),
	"search_workspace": frozenset(
		{"search_workspace", "search_symbols", "find_definitions_references", "discover_tests"}
	),
	"get_diagnostics": frozenset({"get_diagnostics", "run_typecheck_lint"}),
	"run_tests": frozenset({"run_tests", "discover_tests", "run_typecheck_lint"}),
}


def compute_effective_allowed_tools(declared_tools: list[str]) -> set[str]:
	"""Expand high-level specialist tool permissions to their concrete Phase 5 tool IDs."""
	effective: set[str] = set()
	for tool_name in declared_tools:
		effective.add(tool_name)
		if tool_name in _EXPANDED_TOOL_EQUIVALENTS:
			effective.update(_EXPANDED_TOOL_EQUIVALENTS[tool_name])
	return effective


class ToolExecutionEngine:
	"""Central execution engine enforcing schemas, workspace isolation, approvals, and audit trails."""

	def __init__(
		self,
		*,
		db: DatabaseManager,
		registry: ToolRegistry | None = None,
		approval_manager: HumanApprovalManager | None = None,
		git_coordinator: GitWorktreeCoordinator | None = None,
	) -> None:
		self.db = db
		self.registry = registry or ToolRegistry()
		self.approval_manager = approval_manager or HumanApprovalManager(db)
		self.git_coordinator = git_coordinator or GitWorktreeCoordinator()
		self.filesystem = ScopedFilesystemTools(self.git_coordinator)
		self.terminal = ScopedTerminalExecutor()
		self.code_intel = CodeIntelligenceEngine()
		self.testing_runner = TestingAndDebuggingRunner(
			terminal=self.terminal,
			code_intel=self.code_intel,
		)
		self._injection_guard = PromptInjectionGuard()
		self._approval_classifier = ApprovalGateClassifier()
		self._cmd_classifier = CommandSafetyClassifier()
		self._active_cancel_events: dict[str, asyncio.Event] = {}

	def cancel_call(self, call_id: str) -> bool:
		ev = self._active_cancel_events.get(call_id)
		if ev is not None:
			ev.set()
			return True
		return False

	@staticmethod
	def _redact_args(args: dict[str, Any]) -> dict[str, Any]:
		try:
			raw = json.dumps(args)
			return json.loads(default_redactor.redact(raw))
		except Exception:
			return {}

	async def execute_tool_call(
		self,
		call: ToolCallRequest,
		specialist_spec: AgentSpecification,
	) -> ToolExecutionEvidence:
		started_ms = int(time.time() * 1000)
		exec_id = f"texec_{uuid.uuid4().hex[:12]}"
		redacted_args = self._redact_args(call.arguments)

		# 1. Lookup tool definition in ToolRegistry
		try:
			tool_def = self.registry.get_tool(call.tool_id)
		except KeyError as exc:
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					arguments_redacted=redacted_args,
					workspace_root=call.workspace_root,
					worktree_path=call.worktree_path,
					status="denied",
					risk_level="high",
					summary=str(exc),
					error_message=str(exc),
					started_at_ms=started_ms,
				)
			)

		# 2. Validate tool arguments against JSON Schema
		try:
			validated_args = self.registry.validate_arguments(call.tool_id, call.arguments)
		except ToolSchemaValidationError as exc:
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=call.workspace_root,
					worktree_path=call.worktree_path,
					status="failed",
					risk_level=tool_def.risk_level,
					summary=f"Tool argument validation failed: {exc}",
					error_message=str(exc),
					started_at_ms=started_ms,
				)
			)

		# 3. Enforce specialist tool permission allowlist
		effective_allowed = compute_effective_allowed_tools(
			specialist_spec.tool_permissions.allowed_tools
		)
		if call.tool_id not in effective_allowed:
			msg = (
				f"Specialist '{specialist_spec.slug}' (role={specialist_spec.role}) is not permitted "
				f"to invoke tool '{call.tool_id}'. Allowed: {sorted(effective_allowed)}."
			)
			await self.db.record_audit_event(
				session_id=call.session_id,
				run_id=call.run_id,
				event_type="tool_permission_denied",
				severity="warning",
				detail=msg,
			)
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=call.workspace_root,
					worktree_path=call.worktree_path,
					status="denied",
					risk_level=tool_def.risk_level,
					summary=msg,
					error_message=msg,
					started_at_ms=started_ms,
				)
			)

		# 4. Prompt-injection scan on tool arguments
		serialized_args = json.dumps(validated_args)
		inj_scan = self._injection_guard.scan(serialized_args)
		if inj_scan.detected:
			msg = (
				f"Blocked by PromptInjectionGuard in tool '{call.tool_id}' arguments: "
				f"{', '.join(inj_scan.reasons)}."
			)
			await self.db.record_audit_event(
				session_id=call.session_id,
				run_id=call.run_id,
				event_type="tool_injection_blocked",
				severity="critical",
				detail=msg,
			)
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=call.workspace_root,
					worktree_path=call.worktree_path,
					status="denied",
					risk_level="critical",
					summary=msg,
					error_message=msg,
					started_at_ms=started_ms,
				)
			)

		# 5. Validate workspace root existence
		if not call.workspace_root or not str(call.workspace_root).strip():
			msg = "Workspace root is required for Phase 5 tool execution."
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root="",
					status="denied",
					risk_level=tool_def.risk_level,
					summary=msg,
					error_message=msg,
					started_at_ms=started_ms,
				)
			)

		main_root = Path(call.workspace_root).resolve()
		effective_root = Path(call.worktree_path).resolve() if call.worktree_path else main_root
		if not effective_root.exists() or not effective_root.is_dir():
			msg = f"Target workspace directory '{effective_root.as_posix()}' does not exist."
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=main_root.as_posix(),
					worktree_path=call.worktree_path,
					status="failed",
					risk_level=tool_def.risk_level,
					summary=msg,
					error_message=msg,
					started_at_ms=started_ms,
				)
			)

		# 6. Pre-execution path, command, and approval gate evaluation
		needs_approval, approval_risk, approval_reason, target_resources, exact_change_str, denied_reason = (
			self._evaluate_tool_security(
				call=call,
				tool_def_requires_approval=tool_def.requires_approval_by_default,
				tool_def_risk=tool_def.risk_level,
				validated_args=validated_args,
				effective_root=effective_root,
				specialist_spec=specialist_spec,
			)
		)

		if denied_reason is not None:
			await self.db.record_audit_event(
				session_id=call.session_id,
				run_id=call.run_id,
				event_type="workspace_boundary_denied",
				severity="critical",
				detail=denied_reason,
			)
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=main_root.as_posix(),
					worktree_path=call.worktree_path,
					status="denied",
					risk_level=approval_risk,
					summary=denied_reason,
					error_message=denied_reason,
					started_at_ms=started_ms,
				)
			)

		if needs_approval:
			verified, appr_status, appr_note = await self.approval_manager.verify_exact_approval(
				approval_id=call.approval_id,
				run_id=call.run_id,
				task_id=call.task_id,
				tool_id=call.tool_id,
				target_resources=target_resources,
				exact_command_or_change=exact_change_str,
			)
			if not verified:
				if appr_status in ("rejected", "canceled"):
					return await self._finalize_evidence(
						ToolExecutionEvidence(
							execution_id=exec_id,
							call_id=call.call_id,
							run_id=call.run_id,
							task_id=call.task_id,
							session_id=call.session_id,
							specialist_id=specialist_spec.agent_id,
							tool_id=call.tool_id,
							tool_version=tool_def.version,
							arguments_redacted=redacted_args,
							workspace_root=main_root.as_posix(),
							worktree_path=call.worktree_path,
							status="rejected" if appr_status == "rejected" else "canceled",
							risk_level=approval_risk,
							approval_request_id=call.approval_id,
							summary=appr_note,
							error_message=appr_note,
							started_at_ms=started_ms,
						)
					)

				req = await self.approval_manager.request_approval(
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					specialist_display_name=call.specialist_display_name or specialist_spec.display_name,
					tool_id=call.tool_id,
					requested_action=approval_reason,
					target_resources=target_resources,
					exact_command_or_change=exact_change_str,
					risk_level=approval_risk,
					expected_impact=(
						f"Executes '{call.tool_id}' on {', '.join(target_resources) or 'workspace'} "
						f"(risk={approval_risk})."
					),
				)
				return await self._finalize_evidence(
					ToolExecutionEvidence(
						execution_id=exec_id,
						call_id=call.call_id,
						run_id=call.run_id,
						task_id=call.task_id,
						session_id=call.session_id,
						specialist_id=specialist_spec.agent_id,
						tool_id=call.tool_id,
						tool_version=tool_def.version,
						arguments_redacted=redacted_args,
						workspace_root=main_root.as_posix(),
						worktree_path=call.worktree_path,
						status="awaiting_approval",
						risk_level=approval_risk,
						approval_request_id=req.approval_id,
						summary=f"Paused awaiting explicit human approval ({req.approval_id}): {approval_reason}",
						output_data={"approval_request": req.model_dump()},
						started_at_ms=started_ms,
					)
				)

		# 7. Dispatch authorized tool implementation
		cancel_event = asyncio.Event()
		self._active_cancel_events[call.call_id] = cancel_event
		try:
			evidence = await asyncio.wait_for(
				self._dispatch_authorized_tool(
					exec_id=exec_id,
					call=call,
					tool_version=tool_def.version,
					risk_level=approval_risk,
					validated_args=validated_args,
					redacted_args=redacted_args,
					main_root=main_root,
					effective_root=effective_root,
					specialist_spec=specialist_spec,
					cancel_event=cancel_event,
					started_ms=started_ms,
				),
				timeout=tool_def.timeout_sec,
			)
			return await self._finalize_evidence(evidence)
		except TimeoutError:
			cancel_event.set()
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=main_root.as_posix(),
					worktree_path=call.worktree_path,
					status="timed_out",
					risk_level=approval_risk,
					summary=f"Tool '{call.tool_id}' timed out after {tool_def.timeout_sec}s.",
					error_message=f"Timed out after {tool_def.timeout_sec}s.",
					started_at_ms=started_ms,
				)
			)
		except asyncio.CancelledError:
			cancel_event.set()
			await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=main_root.as_posix(),
					worktree_path=call.worktree_path,
					status="canceled",
					risk_level=approval_risk,
					summary=f"Tool '{call.tool_id}' canceled.",
					started_at_ms=started_ms,
				)
			)
			raise
		except ToolPermissionDeniedError as exc:
			await self.db.record_audit_event(
				session_id=call.session_id,
				run_id=call.run_id,
				event_type="tool_permission_denied",
				severity="warning",
				detail=str(exc),
			)
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=main_root.as_posix(),
					worktree_path=call.worktree_path,
					status="denied",
					risk_level=approval_risk,
					summary=str(exc),
					error_message=str(exc),
					started_at_ms=started_ms,
				)
			)
		except (PatchConflictError, FileNotFoundError, ValueError, RuntimeError) as exc:
			return await self._finalize_evidence(
				ToolExecutionEvidence(
					execution_id=exec_id,
					call_id=call.call_id,
					run_id=call.run_id,
					task_id=call.task_id,
					session_id=call.session_id,
					specialist_id=specialist_spec.agent_id,
					tool_id=call.tool_id,
					tool_version=tool_def.version,
					arguments_redacted=redacted_args,
					workspace_root=main_root.as_posix(),
					worktree_path=call.worktree_path,
					status="failed",
					risk_level=approval_risk,
					summary=f"Tool '{call.tool_id}' failed: {exc}",
					error_message=str(exc),
					started_at_ms=started_ms,
				)
			)
		finally:
			self._active_cancel_events.pop(call.call_id, None)

	def _evaluate_tool_security(
		self,
		*,
		call: ToolCallRequest,
		tool_def_requires_approval: bool,
		tool_def_risk: ToolRiskLevel,
		validated_args: dict[str, Any],
		effective_root: Path,
		specialist_spec: AgentSpecification,
	) -> tuple[bool, ToolRiskLevel, str, list[str], str, str | None]:
		"""Return (needs_approval, risk_level, approval_reason, target_resources, exact_change_str, denied_reason)."""
		guard = WorkspacePermissionGuard(effective_root)
		for_write = call.tool_id in (
			"create_file",
			"apply_patch",
			"propose_edit",
			"restore_checkpoint",
			"generate_image",
		)

		target_resources: list[str] = []
		for path_key in ("path", "cwd", "output_path", "test_file"):
			if path_key in validated_args and validated_args[path_key]:
				p_str = str(validated_args[path_key])
				target_resources.append(p_str)
				allowed, reason, req_appr = guard.check_path(p_str, for_write=for_write)
				if not allowed:
					if req_appr and reason and "executable workspace configuration" in reason.lower():
						return (
							True,
							"critical",
							reason,
							target_resources,
							json.dumps(validated_args, sort_keys=True),
							None,
						)
					return (False, "critical", "", target_resources, "", reason)

		if call.tool_id == "run_terminal":
			cmd = str(validated_args["command"])
			cls_res = self._cmd_classifier.classify(cmd)
			if not cls_res.allowed:
				return (False, "critical", "", [cmd], cmd, cls_res.reason)
			if cls_res.requires_approval or specialist_spec.tool_permissions.requires_explicit_approval:
				return (
					True,
					cls_res.risk_level,
					cls_res.reason,
					target_resources or ["terminal"],
					cmd,
					None,
				)
			return (False, cls_res.risk_level, "", target_resources or ["terminal"], cmd, None)

		if call.tool_id == "run_playwright_test":
			tf = str(validated_args["test_file"])
			return (
				True,
				"high",
				f"Executing Playwright browser verification test '{tf}' requires explicit authorization.",
				[tf],
				f"run_playwright_test:{tf}",
				None,
			)

		if tool_def_requires_approval or specialist_spec.tool_permissions.requires_explicit_approval:
			return (
				True,
				tool_def_risk,
				f"Specialist '{specialist_spec.display_name}' or tool '{call.tool_id}' requires explicit approval.",
				target_resources,
				json.dumps(validated_args, sort_keys=True),
				None,
			)

		return (
			False,
			tool_def_risk,
			"",
			target_resources,
			json.dumps(validated_args, sort_keys=True),
			None,
		)

	async def _dispatch_authorized_tool(
		self,
		*,
		exec_id: str,
		call: ToolCallRequest,
		tool_version: str,
		risk_level: ToolRiskLevel,
		validated_args: dict[str, Any],
		redacted_args: dict[str, Any],
		main_root: Path,
		effective_root: Path,
		specialist_spec: AgentSpecification,
		cancel_event: asyncio.Event,
		started_ms: int,
	) -> ToolExecutionEvidence:
		perms = specialist_spec.tool_permissions
		tid = call.tool_id

		if tid == "read_file":
			out = await asyncio.to_thread(
				self.filesystem.read_file,
				effective_root,
				validated_args["path"],
				allowed_read_globs=perms.read_globs,
				start_line=validated_args.get("start_line"),
				end_line=validated_args.get("end_line"),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Read '{out['path']}' ({out['line_count']} lines).",
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "list_directory":
			out = await asyncio.to_thread(
				self.filesystem.list_directory,
				effective_root,
				validated_args.get("path", "."),
				allowed_read_globs=perms.read_globs,
				recursive=bool(validated_args.get("recursive", False)),
				max_entries=int(validated_args.get("max_entries", 200)),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Listed '{out['directory']}' ({len(out['entries'])} entries).",
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "search_workspace":
			out = await asyncio.to_thread(
				self.filesystem.search_workspace,
				effective_root,
				validated_args["query"],
				file_glob=validated_args.get("file_glob", "**/*"),
				is_regex=bool(validated_args.get("is_regex", False)),
				max_results=int(validated_args.get("max_results", 50)),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Found {len(out['matches'])} match(es) for '{validated_args['query']}'.",
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "preview_diff":
			out = await asyncio.to_thread(
				self.filesystem.preview_diff,
				effective_root,
				validated_args["path"],
				proposed_content=validated_args.get("proposed_content"),
				target=validated_args.get("target"),
				replacement=validated_args.get("replacement"),
				allowed_read_globs=perms.read_globs,
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Previewed diff for '{out['path']}'.",
				output_data=out,
				diff_preview=out["diff"],
				started_at_ms=started_ms,
			)

		if tid == "create_file":
			out = await self.filesystem.create_file(
				effective_root,
				validated_args["path"],
				validated_args["content"],
				allowed_write_globs=perms.write_globs,
				overwrite=bool(validated_args.get("overwrite", False)),
				run_id=call.run_id,
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Created file '{out['path']}' (checkpoint: {out['checkpoint_ref']}).",
				output_data=out,
				diff_preview=out["diff"],
				modified_files=out["modified_files"],
				checkpoint_ref=out["checkpoint_ref"],
				started_at_ms=started_ms,
			)

		if tid == "apply_patch":
			out = await self.filesystem.apply_patch(
				effective_root,
				validated_args["path"],
				validated_args["target"],
				validated_args["replacement"],
				allowed_write_globs=perms.write_globs,
				run_id=call.run_id,
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Applied validated patch to '{out['path']}' (checkpoint: {out['checkpoint_ref']}).",
				output_data=out,
				diff_preview=out["diff"],
				modified_files=out["modified_files"],
				checkpoint_ref=out["checkpoint_ref"],
				started_at_ms=started_ms,
			)

		if tid == "propose_edit":
			if "target" in validated_args and validated_args.get("target") is not None:
				out = await self.filesystem.apply_patch(
					effective_root,
					validated_args["path"],
					str(validated_args["target"]),
					str(validated_args.get("replacement", "")),
					allowed_write_globs=perms.write_globs,
					run_id=call.run_id,
				)
				action_verb = "Patched"
			else:
				out = await self.filesystem.create_file(
					effective_root,
					validated_args["path"],
					str(validated_args.get("content", "")),
					allowed_write_globs=perms.write_globs,
					overwrite=bool(validated_args.get("overwrite", True)),
					run_id=call.run_id,
				)
				action_verb = "Wrote"
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"{action_verb} '{out['path']}' (checkpoint: {out['checkpoint_ref']}).",
				output_data=out,
				diff_preview=out["diff"],
				modified_files=out["modified_files"],
				checkpoint_ref=out["checkpoint_ref"],
				started_at_ms=started_ms,
			)

		if tid == "restore_checkpoint":
			restored = await self.git_coordinator.restore_checkpoint(
				effective_root,
				validated_args["checkpoint_ref"],
				paths=validated_args.get("paths"),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Restored {len(restored)} file(s) from checkpoint '{validated_args['checkpoint_ref']}'.",
				output_data={"restored_files": restored},
				modified_files=restored,
				checkpoint_ref=validated_args["checkpoint_ref"],
				started_at_ms=started_ms,
			)

		if tid == "run_terminal":
			t_sec = float(validated_args.get("timeout_sec") or 30.0)
			res = await self.terminal.execute_command(
				workspace_root=effective_root,
				command=validated_args["command"],
				cwd=validated_args.get("cwd"),
				timeout_sec=t_sec,
				cancel_event=cancel_event,
			)
			if res.get("timed_out"):
				status_val = "timed_out"
				summary_str = f"Terminal command timed out after {t_sec}s."
			elif res.get("canceled"):
				status_val = "canceled"
				summary_str = "Terminal command canceled and process tree terminated."
			elif res["exit_code"] == 0:
				status_val = "completed"
				summary_str = f"Command exited with code 0."
			else:
				status_val = "failed"
				summary_str = f"Command exited with non-zero code {res['exit_code']}."

			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status=status_val,  # type: ignore[arg-type]
				risk_level=risk_level,
				approval_request_id=call.approval_id,
				summary=summary_str,
				output_data=res,
				stdout=res["stdout"],
				stderr=res["stderr"],
				exit_code=res["exit_code"],
				error_message=res["stderr"] if status_val != "completed" else None,
				started_at_ms=started_ms,
			)

		if tid == "git_status":
			st = await self.git_coordinator.git_status(effective_root)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Git branch '{st['branch']}' (clean={st['clean']}, modified={len(st['modified'])}).",
				output_data=st,
				started_at_ms=started_ms,
			)

		if tid == "git_diff":
			diff_str = await self.git_coordinator.git_diff(
				effective_root,
				base_ref=validated_args.get("base_ref"),
				paths=validated_args.get("paths"),
			)
			safe_diff = default_redactor.redact(diff_str)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Captured Git diff ({len(safe_diff.splitlines())} lines).",
				output_data={"diff": safe_diff},
				diff_preview=safe_diff,
				started_at_ms=started_ms,
			)

		if tid == "git_worktree_create":
			lease = await self.git_coordinator.create_isolated_worktree(
				main_root,
				run_id=call.run_id,
				task_id=validated_args["task_id"],
			)
			out = {
				"lease_id": lease.lease_id,
				"worktree_path": lease.worktree_path.as_posix(),
				"branch_name": lease.branch_name,
			}
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=lease.worktree_path.as_posix(),
				status="completed",
				risk_level=risk_level,
				summary=f"Created isolated Git worktree on branch '{lease.branch_name}'.",
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "git_worktree_merge":
			lease = self.git_coordinator.get_lease(validated_args["worktree_path"])
			if lease is None:
				raise ValueError(f"Active worktree lease not found for '{validated_args['worktree_path']}'.")
			out = await self.git_coordinator.integrate_worktree_changes(
				lease,
				cleanup_after=bool(validated_args.get("cleanup_after", True)),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=validated_args["worktree_path"],
				status="completed",
				risk_level=risk_level,
				summary=f"Integrated {len(out['integrated_files'])} file(s) from isolated worktree.",
				output_data=out,
				diff_preview=out["diff"],
				modified_files=out["integrated_files"],
				checkpoint_ref=out["checkpoint_ref"],
				started_at_ms=started_ms,
			)

		if tid == "git_worktree_cleanup":
			removed = await self.git_coordinator.cleanup_worktree(validated_args["worktree_path"])
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=validated_args["worktree_path"],
				status="completed",
				risk_level=risk_level,
				summary=f"Cleaned up temporary worktree '{validated_args['worktree_path']}'.",
				output_data={"removed": removed},
				started_at_ms=started_ms,
			)

		if tid == "search_symbols":
			out = await asyncio.to_thread(
				self.code_intel.search_symbols,
				effective_root,
				query=validated_args.get("query", ""),
				file_glob=validated_args.get("file_glob", "**/*"),
				max_results=int(validated_args.get("max_results", 50)),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Discovered {len(out['symbols'])} symbol(s).",
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "find_definitions_references":
			out = await asyncio.to_thread(
				self.code_intel.find_definitions_references,
				effective_root,
				validated_args["symbol"],
				max_results=int(validated_args.get("max_results", 50)),
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=(
					f"Symbol '{validated_args['symbol']}': {len(out['definitions'])} definition(s), "
					f"{len(out['references'])} reference(s)."
				),
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "get_diagnostics":
			out = await asyncio.to_thread(
				self.code_intel.get_diagnostics,
				effective_root,
				paths=validated_args.get("paths"),
			)
			diags = out["diagnostics"]
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Diagnostics check completed ({len(diags)} issue(s)).",
				output_data=out,
				diagnostics=diags,
				started_at_ms=started_ms,
			)

		if tid == "discover_tests":
			out = await asyncio.to_thread(self.testing_runner.discover_tests, effective_root)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status="completed",
				risk_level=risk_level,
				summary=f"Discovered {len(out['test_files'])} test file(s) ({out['framework']}).",
				output_data=out,
				started_at_ms=started_ms,
			)

		if tid == "run_tests":
			test_sum, raw_exec = await self.testing_runner.run_tests(
				effective_root,
				targets=validated_args.get("targets"),
				framework=str(validated_args.get("framework") or "auto"),
				timeout_sec=float(validated_args.get("timeout_sec") or 60.0),
			)
			st_val = "completed" if test_sum.passed else "failed"
			sum_text = (
				f"Tests {'PASSED' if test_sum.passed else 'FAILED'} "
				f"({test_sum.passed_count} passed, {test_sum.failed_count} failed, exit={test_sum.exit_code})."
			)
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status=st_val,  # type: ignore[arg-type]
				risk_level=risk_level,
				summary=sum_text,
				output_data=test_sum.model_dump(),
				stdout=raw_exec["stdout"],
				stderr=raw_exec["stderr"],
				exit_code=test_sum.exit_code,
				test_summary=test_sum,
				error_message=test_sum.failure_diagnostics if not test_sum.passed else None,
				started_at_ms=started_ms,
			)

		if tid == "run_typecheck_lint":
			out = await self.testing_runner.run_typecheck_lint(
				effective_root,
				targets=validated_args.get("targets"),
			)
			st_val = "completed" if out["passed"] else "failed"
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status=st_val,  # type: ignore[arg-type]
				risk_level=risk_level,
				summary=f"Typecheck/lint {'passed' if out['passed'] else 'failed'} ({len(out['diagnostics'])} diagnostic(s)).",
				output_data=out,
				diagnostics=out["diagnostics"],
				exit_code=0 if out["passed"] else 1,
				started_at_ms=started_ms,
			)

		if tid == "run_playwright_test":
			test_sum, raw_exec = await self.testing_runner.run_playwright_test(
				effective_root,
				validated_args["test_file"],
				timeout_sec=float(validated_args.get("timeout_sec") or 90.0),
			)
			st_val = "completed" if test_sum.passed else "failed"
			return ToolExecutionEvidence(
				execution_id=exec_id,
				call_id=call.call_id,
				run_id=call.run_id,
				task_id=call.task_id,
				session_id=call.session_id,
				specialist_id=specialist_spec.agent_id,
				tool_id=tid,
				tool_version=tool_version,
				arguments_redacted=redacted_args,
				workspace_root=main_root.as_posix(),
				worktree_path=call.worktree_path,
				status=st_val,  # type: ignore[arg-type]
				risk_level=risk_level,
				approval_request_id=call.approval_id,
				summary=f"Playwright test '{validated_args['test_file']}' {'PASSED' if test_sum.passed else 'FAILED'}.",
				output_data=test_sum.model_dump(),
				stdout=raw_exec["stdout"],
				stderr=raw_exec["stderr"],
				exit_code=test_sum.exit_code,
				test_summary=test_sum,
				error_message=test_sum.failure_diagnostics if not test_sum.passed else None,
				started_at_ms=started_ms,
			)

		raise ValueError(f"Unsupported tool '{tid}'.")

	async def _finalize_evidence(self, evidence: ToolExecutionEvidence) -> ToolExecutionEvidence:
		now_ms = int(time.time() * 1000)
		evidence.completed_at_ms = now_ms
		evidence.duration_ms = max(0, now_ms - evidence.started_at_ms)
		evidence.summary = default_redactor.redact(evidence.summary)
		if evidence.error_message:
			evidence.error_message = default_redactor.redact(evidence.error_message)
		await self.db.save_tool_execution_record(evidence.model_dump())
		await self.db.record_audit_event(
			session_id=evidence.session_id,
			run_id=evidence.run_id,
			event_type=f"tool_exec_{evidence.status}",
			severity="info" if evidence.status == "completed" else "warning",
			detail=(
				f"Tool '{evidence.tool_id}' ({evidence.execution_id}) by '{evidence.specialist_id}' "
				f"-> {evidence.status}: {evidence.summary}"
			),
		)
		return evidence
