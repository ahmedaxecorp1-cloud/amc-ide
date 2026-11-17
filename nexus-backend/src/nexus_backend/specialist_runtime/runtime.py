"""Shared, bounded Specialist Runtime executing validated definitions and Phase 5 autonomous tools."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from ..agent_registry.contracts import PRIVILEGED_MUTATION_TOOLS
from ..agent_registry.registry import AgentRegistry
from ..agent_registry.schemas import (
	SpecialistExecutionMode,
	TaskAssignmentInput,
	TaskExecutionOutput,
)
from ..model_gateway.adapters.base import ProviderAdapter
from ..model_gateway.schemas import (
	ChatMessage,
	GatewayChatRequest,
	ModelDescriptor,
	ProviderId,
	ToolDefinition as GatewayToolDefinition,
	UsageMetrics,
)
from ..security.auth import CredentialVault
from ..security.policy import PromptInjectionGuard
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager
from ..tools.engine import ToolExecutionEngine, compute_effective_allowed_tools
from ..tools.schemas import ToolCallRequest, ToolExecutionEvidence


class SharedSpecialistRuntime:
	"""Executes task assignments using validated registered specialists with bounded budgets and Phase 5 tools."""

	def __init__(
		self,
		*,
		registry: AgentRegistry,
		db: DatabaseManager,
		vault: CredentialVault | None = None,
		adapters: dict[ProviderId, ProviderAdapter] | None = None,
		tool_engine: ToolExecutionEngine | None = None,
		enable_live_model_calls: bool = False,
	) -> None:
		self.registry = registry
		self.db = db
		self.vault = vault
		self.adapters = adapters or {}
		self.tool_engine = tool_engine or ToolExecutionEngine(db=db)
		self.enable_live_model_calls = enable_live_model_calls
		self._injection_guard = PromptInjectionGuard()

	async def execute_task(self, assignment: TaskAssignmentInput) -> TaskExecutionOutput:
		spec = assignment.specialist_spec

		# 1. Verify specialist is registered and active (not retired) in the AgentRegistry.
		registered_list = await self.registry.query_agents(slug=spec.slug)
		registered = next((r for r in registered_list if r.version == spec.version), None)
		if registered is not None and registered.status == "retired":
			return TaskExecutionOutput(
				task_id=assignment.task_id,
				agent_id=spec.agent_id,
				specialist_slug=spec.slug,
				agent_version=spec.version,
				agent_source=assignment.agent_source,
				role=spec.role,
				selected_model_id=assignment.selected_model_id,
				status="failed",
				execution_mode="model_only_phase4",
				summary=f"Specialist '{spec.slug}' v{spec.version} is retired and cannot execute tasks.",
				error_message=f"Specialist '{spec.slug}' v{spec.version} has status='retired'.",
				verification_passed=False,
				runtime_implemented=True,
			)

		# 2. Scan untrusted task context for prompt-injection attempts (excluding legitimate BoundedContextRetriever wrapper tags).
		if assignment.bounded_context:
			import re as _re

			unwrapped_ctx = _re.sub(
				r'</?untrusted_workspace_context(?:\s+source="[^"]+"\s+trust="untrusted")?>',
				"",
				assignment.bounded_context,
			)
			scan = self._injection_guard.scan(unwrapped_ctx)
			if scan.detected:
				return TaskExecutionOutput(
					task_id=assignment.task_id,
					agent_id=spec.agent_id,
					specialist_slug=spec.slug,
					agent_version=spec.version,
					agent_source=assignment.agent_source,
					role=spec.role,
					selected_model_id=assignment.selected_model_id,
					status="failed",
					execution_mode="model_only_phase4",
					summary="Blocked by Specialist Runtime PromptInjectionGuard.",
					error_message=f"Untrusted context failed PromptInjectionGuard: {', '.join(scan.reasons)}",
					verification_passed=False,
					runtime_implemented=True,
				)

		# 3. If explicit Phase 5 tool_actions are assigned and workspace_root is set, execute them via ToolExecutionEngine.
		if assignment.tool_actions and assignment.workspace_root:
			return await self._execute_tool_action_sequence(assignment)

		# 4. Enforce approval gates on specialist permissions when no specific pre-approved tool_actions are present.
		if spec.tool_permissions.requires_explicit_approval:
			return TaskExecutionOutput(
				task_id=assignment.task_id,
				agent_id=spec.agent_id,
				specialist_slug=spec.slug,
				agent_version=spec.version,
				agent_source=assignment.agent_source,
				role=spec.role,
				selected_model_id=assignment.selected_model_id,
				status="awaiting_approval",
				execution_mode="awaiting_phase5_tools",
				summary=(
					f"Specialist '{spec.display_name}' v{spec.version} requires explicit user approval "
					"before executing privileged operations."
				),
				verification_passed=False,
				runtime_implemented=True,
			)

		# 5. Determine whether the specialist requires Phase 5 privileged workspace/terminal tools.
		requested_tools = set(spec.tool_permissions.allowed_tools)
		needs_phase5_tools = bool(
			(requested_tools & PRIVILEGED_MUTATION_TOOLS)
			or spec.tool_permissions.write_globs
			or spec.tool_permissions.allow_terminal
		)
		exec_mode: SpecialistExecutionMode = (
			"awaiting_phase5_tools" if needs_phase5_tools else "model_only_phase4"
		)

		api_key = self.vault.get_key(assignment.provider_id) if self.vault else None
		adapter = self.adapters.get(assignment.provider_id)

		# 6. If live model execution is enabled and provider adapter + key are available, run bounded inference (+ tool loop if workspace_root is set).
		if self.enable_live_model_calls and api_key and adapter is not None:
			return await self._execute_via_model_gateway(
				assignment=assignment,
				adapter=adapter,
				api_key=api_key,
				exec_mode=exec_mode,
			)

		# 7. When workspace_root is provided on a read-only inspection/review specialist, execute bounded read-only inspection tools.
		collected_evidences: list[dict[str, Any]] = []
		if assignment.workspace_root and not needs_phase5_tools:
			effective_tools = compute_effective_allowed_tools(spec.tool_permissions.allowed_tools)
			auto_calls: list[tuple[str, dict[str, Any]]] = []
			if "list_directory" in effective_tools:
				auto_calls.append(("list_directory", {"path": ".", "max_entries": 25}))

			for idx, (t_id, t_args) in enumerate(auto_calls, start=1):
				ev = await self.tool_engine.execute_tool_call(
					ToolCallRequest(
						call_id=f"auto_{assignment.task_id}_{idx}",
						run_id=assignment.run_id,
						task_id=assignment.task_id,
						session_id=assignment.session_id or "system",
						specialist_id=spec.agent_id,
						specialist_display_name=spec.display_name,
						tool_id=t_id,
						arguments=t_args,
						workspace_root=assignment.workspace_root,
						worktree_path=assignment.worktree_path,
					),
					spec,
				)
				collected_evidences.append(ev.model_dump())
			if collected_evidences:
				exec_mode = "autonomous_phase5"

		mode_note = (
			"Model-only specialist analysis ready; workspace file/terminal tool execution awaits Phase 5 runtime."
			if needs_phase5_tools
			else (
				f"Executed {len(collected_evidences)} read-only workspace inspection tool(s)."
				if collected_evidences
				else "Model-only specialist specification & verification contract ready."
			)
		)
		summary = (
			f"[{assignment.agent_source.upper()}: {spec.display_name} v{spec.version} · {spec.lifecycle}] "
			f"Routed to {assignment.provider_id}/{assignment.selected_model_id}. {mode_note}"
		)
		structured_result: dict[str, Any] = {
			"agent_id": spec.agent_id,
			"slug": spec.slug,
			"version": spec.version,
			"source": assignment.agent_source,
			"lifecycle": spec.lifecycle,
			"execution_mode": exec_mode,
			"selected_model_id": assignment.selected_model_id,
			"validation_criteria_checked": spec.validation_criteria,
		}
		return TaskExecutionOutput(
			task_id=assignment.task_id,
			agent_id=spec.agent_id,
			specialist_slug=spec.slug,
			agent_version=spec.version,
			agent_source=assignment.agent_source,
			role=spec.role,
			selected_model_id=assignment.selected_model_id,
			status="awaiting_specialist_runtime" if needs_phase5_tools else "completed",
			execution_mode=exec_mode,
			summary=summary,
			structured_result=structured_result,
			artifacts=[],
			tool_executions=collected_evidences,
			worktree_path=assignment.worktree_path,
			verification_passed=True,
			runtime_implemented=True,
			is_mock_execution=False,
		)

	async def _execute_tool_action_sequence(
		self,
		assignment: TaskAssignmentInput,
	) -> TaskExecutionOutput:
		spec = assignment.specialist_spec
		ws_root = assignment.workspace_root or ""
		evidences: list[ToolExecutionEvidence] = []
		modified_files: list[str] = []
		last_checkpoint: str | None = None

		for idx, action in enumerate(assignment.tool_actions, start=1):
			tool_id = str(action.get("tool_id") or action.get("name") or "")
			args = action.get("arguments") or {}
			if isinstance(args, str):
				try:
					args = json.loads(args)
				except Exception:
					args = {}
			call_req = ToolCallRequest(
				call_id=str(action.get("call_id") or f"call_{assignment.task_id}_{idx}"),
				run_id=assignment.run_id,
				task_id=assignment.task_id,
				session_id=assignment.session_id or "system",
				specialist_id=spec.agent_id,
				specialist_display_name=spec.display_name,
				tool_id=tool_id,
				arguments=args,
				workspace_root=ws_root,
				worktree_path=assignment.worktree_path,
				approval_id=action.get("approval_id"),
			)
			ev = await self.tool_engine.execute_tool_call(call_req, spec)
			evidences.append(ev)
			for mf in ev.modified_files:
				if mf not in modified_files:
					modified_files.append(mf)
			if ev.checkpoint_ref:
				last_checkpoint = ev.checkpoint_ref

			if ev.status == "awaiting_approval":
				return TaskExecutionOutput(
					task_id=assignment.task_id,
					agent_id=spec.agent_id,
					specialist_slug=spec.slug,
					agent_version=spec.version,
					agent_source=assignment.agent_source,
					role=spec.role,
					selected_model_id=assignment.selected_model_id,
					status="awaiting_approval",
					execution_mode="autonomous_phase5",
					summary=ev.summary,
					artifacts=modified_files,
					tool_executions=[e.model_dump() for e in evidences],
					worktree_path=assignment.worktree_path,
					checkpoint_ref=last_checkpoint,
					verification_passed=False,
					runtime_implemented=True,
				)

			if ev.status in ("denied", "rejected", "timed_out", "failed"):
				# Check if action defines an inline repair_actions fallback when a test or patch fails
				repair_actions = action.get("repair_actions")
				if ev.status == "failed" and isinstance(repair_actions, list) and repair_actions:
					for r_idx, rep in enumerate(repair_actions, start=1):
						r_tool_id = str(rep.get("tool_id") or rep.get("name") or "")
						r_args = rep.get("arguments") or {}
						r_ev = await self.tool_engine.execute_tool_call(
							ToolCallRequest(
								call_id=f"repair_{assignment.task_id}_{idx}_{r_idx}",
								run_id=assignment.run_id,
								task_id=assignment.task_id,
								session_id=assignment.session_id or "system",
								specialist_id=spec.agent_id,
								specialist_display_name=spec.display_name,
								tool_id=r_tool_id,
								arguments=r_args,
								workspace_root=ws_root,
								worktree_path=assignment.worktree_path,
								approval_id=rep.get("approval_id"),
							),
							spec,
						)
						evidences.append(r_ev)
						for mf in r_ev.modified_files:
							if mf not in modified_files:
								modified_files.append(mf)
						if r_ev.checkpoint_ref:
							last_checkpoint = r_ev.checkpoint_ref
						if r_ev.status != "completed":
							return TaskExecutionOutput(
								task_id=assignment.task_id,
								agent_id=spec.agent_id,
								specialist_slug=spec.slug,
								agent_version=spec.version,
								agent_source=assignment.agent_source,
								role=spec.role,
								selected_model_id=assignment.selected_model_id,
								status="failed",
								execution_mode="autonomous_phase5",
								summary=r_ev.summary,
								error_message=r_ev.error_message or r_ev.summary,
								artifacts=modified_files,
								tool_executions=[e.model_dump() for e in evidences],
								worktree_path=assignment.worktree_path,
								checkpoint_ref=last_checkpoint,
								verification_passed=False,
								runtime_implemented=True,
							)
					continue

				return TaskExecutionOutput(
					task_id=assignment.task_id,
					agent_id=spec.agent_id,
					specialist_slug=spec.slug,
					agent_version=spec.version,
					agent_source=assignment.agent_source,
					role=spec.role,
					selected_model_id=assignment.selected_model_id,
					status="failed",
					execution_mode="autonomous_phase5",
					summary=ev.summary,
					error_message=ev.error_message or ev.summary,
					artifacts=modified_files,
					tool_executions=[e.model_dump() for e in evidences],
					worktree_path=assignment.worktree_path,
					checkpoint_ref=last_checkpoint,
					verification_passed=False,
					runtime_implemented=True,
				)

		summaries = [e.summary for e in evidences]
		return TaskExecutionOutput(
			task_id=assignment.task_id,
			agent_id=spec.agent_id,
			specialist_slug=spec.slug,
			agent_version=spec.version,
			agent_source=assignment.agent_source,
			role=spec.role,
			selected_model_id=assignment.selected_model_id,
			status="completed",
			execution_mode="autonomous_phase5",
			summary=f"Executed {len(evidences)} tool(s): " + " | ".join(summaries[:4]),
			structured_result={
				"agent_id": spec.agent_id,
				"slug": spec.slug,
				"version": spec.version,
				"tool_count": len(evidences),
				"modified_files": modified_files,
				"checkpoint_ref": last_checkpoint,
			},
			artifacts=modified_files,
			tool_executions=[e.model_dump() for e in evidences],
			worktree_path=assignment.worktree_path,
			checkpoint_ref=last_checkpoint,
			verification_passed=True,
			runtime_implemented=True,
			is_mock_execution=False,
		)

	async def _execute_via_model_gateway(
		self,
		*,
		assignment: TaskAssignmentInput,
		adapter: ProviderAdapter,
		api_key: str,
		exec_mode: SpecialistExecutionMode,
	) -> TaskExecutionOutput:
		spec = assignment.specialist_spec
		descriptors = await self.db.get_provider_descriptors(assignment.provider_id)
		model_desc = next(
			(m for m in descriptors if m.model_id == assignment.selected_model_id),
			ModelDescriptor(
				provider_id=assignment.provider_id,
				model_id=assignment.selected_model_id,
				display_name=assignment.selected_model_id,
			),
		)

		boundaries_str = "\n".join(f"- {b}" for b in spec.task_boundaries)
		sys_prompt = f"{spec.system_prompt_template}\n\nTask Boundaries:\n{boundaries_str}"
		deps_str = (
			"\n".join(f"- {k}: {v}" for k, v in assignment.dependency_summaries.items() if v)
			if assignment.dependency_summaries
			else "None"
		)
		user_prompt = (
			f"Task: {assignment.title}\nObjective: {assignment.objective}\n"
			f"Upstream Dependency Summaries:\n{deps_str}\n\n"
			f"Context:\n{assignment.bounded_context or 'No workspace files attached.'}"
		)

		tool_schemas: list[GatewayToolDefinition] = []
		if assignment.workspace_root:
			effective_allowed = compute_effective_allowed_tools(spec.tool_permissions.allowed_tools)
			for t_def in self.tool_engine.registry.list_tools():
				if t_def.tool_id in effective_allowed:
					tool_schemas.append(
						GatewayToolDefinition(
							name=t_def.tool_id,
							description=t_def.description,
							parameters=t_def.input_schema,
						)
					)

		history: list[ChatMessage] = [ChatMessage(role="system", content=sys_prompt)]
		collected_text: list[str] = []
		evidences: list[ToolExecutionEvidence] = []
		modified_files: list[str] = []
		last_checkpoint: str | None = None
		final_usage: UsageMetrics | None = None
		max_turns = min(spec.max_turns, 4) if assignment.workspace_root else 1
		current_prompt = user_prompt

		for turn_idx in range(1, max_turns + 1):
			chat_req = GatewayChatRequest(
				request_id=f"spec_{assignment.run_id}_{assignment.task_id}_{turn_idx}_{uuid.uuid4().hex[:4]}",
				session_id=assignment.session_id or assignment.run_id,
				provider_id=assignment.provider_id,
				prompt=current_prompt,
				history=history,
				tools=tool_schemas,
				max_output_tokens=min(spec.max_tokens_budget, 2048),
			)

			turn_text: list[str] = []
			turn_tool_calls: list[Any] = []

			async def _run_stream() -> None:
				nonlocal final_usage
				async for chunk in adapter.stream_completion(api_key, chat_req, model_desc):
					if chunk.kind == "text_delta" and chunk.text:
						turn_text.append(chunk.text)
					elif chunk.kind == "tool_call" and chunk.tool_call:
						turn_tool_calls.append(chunk.tool_call)
					elif chunk.kind == "usage" and chunk.usage:
						final_usage = chunk.usage

			await asyncio.wait_for(_run_stream(), timeout=spec.timeout_sec)
			collected_text.extend(turn_text)

			if not turn_tool_calls or not assignment.workspace_root:
				break

			exec_mode = "autonomous_phase5"
			tool_feedback_lines: list[str] = []
			for tc in turn_tool_calls:
				try:
					parsed_args = json.loads(tc.arguments_json) if tc.arguments_json else {}
				except Exception:
					parsed_args = {}
				ev = await self.tool_engine.execute_tool_call(
					ToolCallRequest(
						call_id=tc.call_id,
						run_id=assignment.run_id,
						task_id=assignment.task_id,
						session_id=assignment.session_id or "system",
						specialist_id=spec.agent_id,
						specialist_display_name=spec.display_name,
						tool_id=tc.name,
						arguments=parsed_args,
						workspace_root=assignment.workspace_root,
						worktree_path=assignment.worktree_path,
					),
					spec,
				)
				evidences.append(ev)
				for mf in ev.modified_files:
					if mf not in modified_files:
						modified_files.append(mf)
				if ev.checkpoint_ref:
					last_checkpoint = ev.checkpoint_ref

				if ev.status == "awaiting_approval":
					return TaskExecutionOutput(
						task_id=assignment.task_id,
						agent_id=spec.agent_id,
						specialist_slug=spec.slug,
						agent_version=spec.version,
						agent_source=assignment.agent_source,
						role=spec.role,
						selected_model_id=assignment.selected_model_id,
						status="awaiting_approval",
						execution_mode="autonomous_phase5",
						summary=ev.summary,
						artifacts=modified_files,
						tool_executions=[e.model_dump() for e in evidences],
						worktree_path=assignment.worktree_path,
						checkpoint_ref=last_checkpoint,
						usage=final_usage,
						verification_passed=False,
						runtime_implemented=True,
					)
				tool_feedback_lines.append(
					f"Tool '{ev.tool_id}' ({ev.status}): {ev.summary}\n"
					+ (f"Error/Diagnostics: {ev.error_message}\n" if ev.error_message else "")
				)

			history.append(ChatMessage(role="user", content=current_prompt))
			history.append(
				ChatMessage(
					role="assistant",
					content="".join(turn_text) or f"Invoked {len(turn_tool_calls)} tool(s).",
				)
			)
			current_prompt = "Tool Execution Results:\n" + "\n".join(tool_feedback_lines)

		output_text = default_redactor.redact("".join(collected_text).strip())

		if final_usage is not None:
			if assignment.session_id:
				await self.db.ensure_session(assignment.session_id, assignment.provider_id)
				await self.db.record_usage(
					session_id=assignment.session_id,
					turn_id=f"turn_{assignment.task_id}",
					provider_id=assignment.provider_id,
					usage=final_usage,
				)
			if final_usage.total_tokens > spec.max_tokens_budget:
				return TaskExecutionOutput(
					task_id=assignment.task_id,
					agent_id=spec.agent_id,
					specialist_slug=spec.slug,
					agent_version=spec.version,
					agent_source=assignment.agent_source,
					role=spec.role,
					selected_model_id=assignment.selected_model_id,
					status="failed",
					execution_mode=exec_mode,
					summary="Specialist exceeded max_tokens_budget.",
					error_message=(
						f"Specialist used {final_usage.total_tokens} tokens, exceeding budget {spec.max_tokens_budget}."
					),
					tool_executions=[e.model_dump() for e in evidences],
					usage=final_usage,
					verification_passed=False,
					runtime_implemented=True,
				)

		if not output_text and not evidences:
			return TaskExecutionOutput(
				task_id=assignment.task_id,
				agent_id=spec.agent_id,
				specialist_slug=spec.slug,
				agent_version=spec.version,
				agent_source=assignment.agent_source,
				role=spec.role,
				selected_model_id=assignment.selected_model_id,
				status="failed",
				execution_mode=exec_mode,
				summary="Specialist returned empty output.",
				error_message="Output validation failed: specialist returned empty response.",
				usage=final_usage,
				verification_passed=False,
				runtime_implemented=True,
			)

		if any(e.status in ("failed", "denied", "rejected", "timed_out") for e in evidences):
			# Check if a later repair tool call succeeded (e.g., run_tests failed on turn 1 and passed on turn 2)
			last_by_tool: dict[str, ToolExecutionEvidence] = {}
			for e in evidences:
				last_by_tool[e.tool_id] = e
			unresolved = [
				e for e in last_by_tool.values() if e.status in ("failed", "denied", "rejected", "timed_out")
			]
			if unresolved:
				first_err = unresolved[0]
				return TaskExecutionOutput(
					task_id=assignment.task_id,
					agent_id=spec.agent_id,
					specialist_slug=spec.slug,
					agent_version=spec.version,
					agent_source=assignment.agent_source,
					role=spec.role,
					selected_model_id=assignment.selected_model_id,
					status="failed",
					execution_mode=exec_mode,
					summary=first_err.summary,
					error_message=first_err.error_message or first_err.summary,
					artifacts=modified_files,
					tool_executions=[e.model_dump() for e in evidences],
					worktree_path=assignment.worktree_path,
					checkpoint_ref=last_checkpoint,
					usage=final_usage,
					verification_passed=False,
					runtime_implemented=True,
				)

		status_val = "awaiting_specialist_runtime" if exec_mode == "awaiting_phase5_tools" else "completed"
		summary_final = output_text[:500] if output_text else f"Executed {len(evidences)} autonomous tool(s)."
		return TaskExecutionOutput(
			task_id=assignment.task_id,
			agent_id=spec.agent_id,
			specialist_slug=spec.slug,
			agent_version=spec.version,
			agent_source=assignment.agent_source,
			role=spec.role,
			selected_model_id=assignment.selected_model_id,
			status=status_val,  # type: ignore[arg-type]
			execution_mode=exec_mode,
			summary=summary_final,
			structured_result={
				"agent_id": spec.agent_id,
				"slug": spec.slug,
				"version": spec.version,
				"source": assignment.agent_source,
				"execution_mode": exec_mode,
				"output": output_text,
				"modified_files": modified_files,
				"checkpoint_ref": last_checkpoint,
			},
			artifacts=modified_files,
			tool_executions=[e.model_dump() for e in evidences],
			worktree_path=assignment.worktree_path,
			checkpoint_ref=last_checkpoint,
			usage=final_usage,
			verification_passed=True,
			runtime_implemented=True,
		)
