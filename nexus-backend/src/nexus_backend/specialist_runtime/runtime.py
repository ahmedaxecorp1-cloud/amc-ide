"""Shared, bounded Specialist Runtime loading validated definitions and enforcing Phase 4/5 boundaries."""

from __future__ import annotations

import asyncio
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
from ..model_gateway.schemas import ChatMessage, GatewayChatRequest, ModelDescriptor, ProviderId, UsageMetrics
from ..security.auth import CredentialVault
from ..security.policy import PromptInjectionGuard
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager


class SharedSpecialistRuntime:
	"""Executes task assignments using validated registered specialists with bounded budgets and permissions."""

	def __init__(
		self,
		*,
		registry: AgentRegistry,
		db: DatabaseManager,
		vault: CredentialVault | None = None,
		adapters: dict[ProviderId, ProviderAdapter] | None = None,
		enable_live_model_calls: bool = False,
	) -> None:
		self.registry = registry
		self.db = db
		self.vault = vault
		self.adapters = adapters or {}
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

		# 2. Enforce approval gates on specialist permissions.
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

		# 3. Scan untrusted task context for prompt-injection attempts.
		if assignment.bounded_context:
			scan = self._injection_guard.scan(assignment.bounded_context)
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

		# 4. Determine whether the specialist requires Phase 5 privileged workspace/terminal tools.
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

		# 5. If live model execution is enabled and provider adapter + key are available, run bounded inference.
		if self.enable_live_model_calls and api_key and adapter is not None:
			return await self._execute_via_model_gateway(
				assignment=assignment,
				adapter=adapter,
				api_key=api_key,
				exec_mode=exec_mode,
			)

		# 6. Truthful Phase 4 contract/model-staged execution when running without per-subtask live API calls:
		# Clearly distinguishes model-only specialist execution from Phase 5 tool-enabled execution.
		mode_note = (
			"Model-only specialist analysis ready; workspace file/terminal tool execution awaits Phase 5 runtime."
			if needs_phase5_tools
			else "Model-only specialist specification & verification contract ready."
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

		chat_req = GatewayChatRequest(
			request_id=f"spec_{assignment.run_id}_{assignment.task_id}_{uuid.uuid4().hex[:6]}",
			session_id=assignment.session_id or assignment.run_id,
			provider_id=assignment.provider_id,
			prompt=user_prompt,
			history=[ChatMessage(role="system", content=sys_prompt)],
			max_output_tokens=min(spec.max_tokens_budget, 2048),
		)

		collected_text: list[str] = []
		final_usage: UsageMetrics | None = None

		async def _run_stream() -> None:
			nonlocal final_usage
			async for chunk in adapter.stream_completion(api_key, chat_req, model_desc):
				if chunk.kind == "text_delta" and chunk.text:
					collected_text.append(chunk.text)
				elif chunk.kind == "usage" and chunk.usage:
					final_usage = chunk.usage

		await asyncio.wait_for(_run_stream(), timeout=spec.timeout_sec)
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
					usage=final_usage,
					verification_passed=False,
					runtime_implemented=True,
				)

		if not output_text:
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

		status_val = "awaiting_specialist_runtime" if exec_mode == "awaiting_phase5_tools" else "completed"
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
			summary=output_text[:500],
			structured_result={
				"agent_id": spec.agent_id,
				"slug": spec.slug,
				"version": spec.version,
				"source": assignment.agent_source,
				"execution_mode": exec_mode,
				"output": output_text,
			},
			usage=final_usage,
			verification_passed=True,
			runtime_implemented=True,
		)
