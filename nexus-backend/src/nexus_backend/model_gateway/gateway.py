"""Central Model Gateway coordinating credentials, discovery, routing, retries, streaming, and cancellation."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from ..config import BackendConfig
from ..security.auth import CredentialVault
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager
from .adapters import AnthropicAdapter, GeminiAdapter, OpenAIAdapter, ProviderAdapter
from .capability_registry import CapabilityRegistry
from .errors import GatewayError, InvalidRequestError, ProviderNotConnectedError
from .rate_limiter import RateLimitTracker
from .router import ModelRouter
from .schemas import (
	GatewayChatRequest,
	ModelDescriptor,
	ProviderConnectionStatus,
	ProviderId,
	SessionUsageSummary,
	StreamEvent,
	UsageMetrics,
)


class ModelGateway:
	"""Single backend coordinator honoring strict provider isolation and secret redaction."""

	def __init__(
		self,
		*,
		config: BackendConfig,
		db: DatabaseManager,
		vault: CredentialVault,
		adapters: dict[ProviderId, ProviderAdapter] | None = None,
	) -> None:
		self.config = config
		self.db = db
		self.vault = vault
		self.capability_registry = CapabilityRegistry()
		self.rate_limiter = RateLimitTracker()
		self.router = ModelRouter(self.rate_limiter)

		if adapters is not None:
			self.adapters = adapters
		else:
			self.adapters = {
				"openai": OpenAIAdapter(
					base_url=config.provider_base_urls["openai"],
					capability_registry=self.capability_registry,
					rate_limiter=self.rate_limiter,
					timeout_sec=config.request_timeout_sec,
					connect_timeout_sec=config.connect_timeout_sec,
				),
				"anthropic": AnthropicAdapter(
					base_url=config.provider_base_urls["anthropic"],
					capability_registry=self.capability_registry,
					rate_limiter=self.rate_limiter,
					timeout_sec=config.request_timeout_sec,
					connect_timeout_sec=config.connect_timeout_sec,
				),
				"gemini": GeminiAdapter(
					base_url=config.provider_base_urls["gemini"],
					capability_registry=self.capability_registry,
					rate_limiter=self.rate_limiter,
					timeout_sec=config.request_timeout_sec,
					connect_timeout_sec=config.connect_timeout_sec,
				),
			}

		from pathlib import Path as _Path
		from ..master_agent.master_agent import MasterAgent

		self.master_agent = MasterAgent(
			db=self.db,
			router=self.router,
			vault=self.vault,
			adapters=self.adapters,
			default_workspace_root=_Path.cwd(),
		)

		self._active_tasks: dict[str, asyncio.Task[Any]] = {}

	def _adapter(self, provider_id: ProviderId) -> ProviderAdapter:
		return self.adapters[provider_id]

	async def connect_provider(
		self,
		provider_id: ProviderId,
		api_key: str,
		*,
		validate_live: bool = True,
	) -> ProviderConnectionStatus:
		"""Register credential in RAM vault and optionally validate + discover live models."""
		masked_hint = self.vault.set_key(provider_id, api_key)
		now_ms = int(time.time() * 1000)

		if not validate_live:
			await self.db.upsert_provider_state(
				provider_id,
				connected=True,
				validated=False,
				masked_hint=masked_hint,
				last_error=None,
			)
			return await self.get_provider_status(provider_id)

		try:
			models = await self._adapter(provider_id).discover_models(api_key.strip())
			await self.db.replace_discovered_models(provider_id, models)
			await self.db.upsert_provider_state(
				provider_id,
				connected=True,
				validated=True,
				masked_hint=masked_hint,
				last_validated_at=now_ms,
				last_error=None,
			)
		except GatewayError as exc:
			await self.db.upsert_provider_state(
				provider_id,
				connected=False,
				validated=False,
				masked_hint=masked_hint,
				last_validated_at=now_ms,
				last_error=exc.message,
			)
			self.vault.clear_key(provider_id)
		return await self.get_provider_status(provider_id)

	async def hydrate_provider(self, provider_id: ProviderId, api_key: str) -> ProviderConnectionStatus:
		"""Load DPAPI-persisted key pushed by Electron Main without failing startup if offline."""
		masked_hint = self.vault.set_key(provider_id, api_key)
		existing_models = await self.db.get_provider_descriptors(provider_id)
		if existing_models:
			await self.db.upsert_provider_state(
				provider_id,
				connected=True,
				validated=True,
				masked_hint=masked_hint,
				last_error=None,
			)
			return await self.get_provider_status(provider_id)

		try:
			models = await self._adapter(provider_id).discover_models(api_key.strip())
			await self.db.replace_discovered_models(provider_id, models)
			await self.db.upsert_provider_state(
				provider_id,
				connected=True,
				validated=True,
				masked_hint=masked_hint,
				last_validated_at=int(time.time() * 1000),
				last_error=None,
			)
		except GatewayError as exc:
			# Keep key loaded for interactive validation retry unless explicitly invalid auth.
			if exc.code == "AUTH_INVALID":
				self.vault.clear_key(provider_id)
				connected = False
			else:
				connected = True
			await self.db.upsert_provider_state(
				provider_id,
				connected=connected,
				validated=False,
				masked_hint=masked_hint,
				last_validated_at=int(time.time() * 1000),
				last_error=exc.message,
			)
		return await self.get_provider_status(provider_id)

	async def validate_provider(self, provider_id: ProviderId) -> ProviderConnectionStatus:
		api_key = self.vault.get_key(provider_id)
		if not api_key:
			await self.db.upsert_provider_state(
				provider_id,
				connected=False,
				validated=False,
				masked_hint=None,
				last_error="No API key connected for this provider.",
			)
			return await self.get_provider_status(provider_id)

		now_ms = int(time.time() * 1000)
		masked_hint = (await self.get_provider_status(provider_id)).masked_hint
		try:
			models = await self._adapter(provider_id).discover_models(api_key)
			await self.db.replace_discovered_models(provider_id, models)
			await self.db.upsert_provider_state(
				provider_id,
				connected=True,
				validated=True,
				masked_hint=masked_hint,
				last_validated_at=now_ms,
				last_error=None,
			)
		except GatewayError as exc:
			await self.db.upsert_provider_state(
				provider_id,
				connected=exc.code != "AUTH_INVALID",
				validated=False,
				masked_hint=masked_hint,
				last_validated_at=now_ms,
				last_error=exc.message,
			)
			if exc.code == "AUTH_INVALID":
				self.vault.clear_key(provider_id)
		return await self.get_provider_status(provider_id)

	async def disconnect_provider(self, provider_id: ProviderId) -> ProviderConnectionStatus:
		self.vault.clear_key(provider_id)
		await self.db.clear_provider(provider_id)
		return await self.get_provider_status(provider_id)

	async def get_provider_status(self, provider_id: ProviderId) -> ProviderConnectionStatus:
		for st in await self.db.get_all_provider_statuses():
			if st.provider_id == provider_id:
				return st
		return ProviderConnectionStatus(provider_id=provider_id)

	async def get_all_statuses(self) -> list[ProviderConnectionStatus]:
		return await self.db.get_all_provider_statuses()

	async def get_usage_summary(self, session_id: str | None = None) -> SessionUsageSummary:
		return await self.db.get_usage_summary(session_id)

	async def cancel_stream(self, request_id: str) -> bool:
		task = self._active_tasks.get(request_id)
		if task is not None and not task.done():
			task.cancel()
			return True
		return False

	async def stream_chat(self, request: GatewayChatRequest) -> AsyncIterator[StreamEvent]:
		"""Stream inference events with automatic same-provider model selection and cancellation."""
		current_task = asyncio.current_task()
		if current_task is not None:
			self._active_tasks[request.request_id] = current_task

		await self.db.ensure_session(
			request.session_id,
			request.provider_id,
			title=request.prompt.splitlines()[0][:80] if request.prompt else None,
		)
		user_turn_id = f"user_{uuid.uuid4().hex[:12]}"
		assistant_turn_id = f"asst_{uuid.uuid4().hex[:12]}"
		await self.db.save_turn(
			turn_id=user_turn_id,
			session_id=request.session_id,
			role="user",
			provider_id=request.provider_id,
			model_id=None,
			content=request.prompt,
			context_paths=request.context_paths,
			status="completed",
		)

		trace_steps: list[dict[str, str]] = []
		collected_text: list[str] = []
		collected_thinking: list[str] = []
		collected_tool_calls: list[dict[str, Any]] = []
		collected_structured: str | None = None
		collected_opaque: dict[str, Any] = {}
		final_usage: UsageMetrics | None = None
		selected_model: ModelDescriptor | None = None

		try:
			api_key = self.vault.get_key(request.provider_id)
			if not api_key:
				raise ProviderNotConnectedError(request.provider_id)

			candidates = await self.db.get_provider_descriptors(request.provider_id)
			if not candidates:
				candidates = await self._adapter(request.provider_id).discover_models(api_key)
				await self.db.replace_discovered_models(request.provider_id, candidates)

			from ..master_agent.planner import InvalidPlanError
			from ..orchestrator.dag import BudgetExceededError

			try:
				effective_ws = request.workspace_root or (
					str(self.master_agent.default_workspace_root)
					if self.master_agent.default_workspace_root
					else None
				)
				plan = await self.master_agent.build_and_persist_plan(
					session_id=request.session_id,
					provider_id=request.provider_id,
					prompt=request.prompt,
					workspace_root=effective_ws,
					context_paths=request.context_paths,
				)
			except (InvalidPlanError, BudgetExceededError) as exc:
				raise InvalidRequestError(request.provider_id, str(exc)) from exc

			plan_step = {
				"id": "master-planning",
				"label": "Master Agent Analysis & DAG Planning",
				"status": "completed",
				"detail": (
					f"Intent '{plan.analysis.intent}' ({plan.analysis.complexity_tier}) -> "
					f"{len(plan.tasks)} task(s) across {len(plan.parallel_layers)} parallel wave(s)."
				),
			}
			trace_steps.append(plan_step)
			yield StreamEvent(
				type="trace_step",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				step_id=plan_step["id"],
				step_label=plan_step["label"],
				step_status="completed",
				step_detail=plan_step["detail"],
			)
			yield StreamEvent(
				type="master_plan",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				master_plan=self.master_agent.to_ui_plan_summary(plan),
			)

			report = await self.master_agent.execute_plan(plan, candidates=candidates)
			for t_node in report.tasks:
				if t_node.status == "awaiting_approval":
					await self.master_agent.tool_engine.approval_manager.request_approval(
						run_id=plan.run_id,
						task_id=t_node.task_id,
						session_id=request.session_id,
						specialist_id=t_node.agent_id or f"builtin_{t_node.specialist_role}_v1_0_0",
						specialist_display_name=t_node.agent_display_name or t_node.specialist_role,
						tool_id="run_terminal" if t_node.tool_permissions.allow_terminal else "propose_edit",
						requested_action=t_node.approval_reason or t_node.result_summary or t_node.title,
						target_resources=t_node.tool_permissions.write_globs or ["workspace"],
						exact_command_or_change=request.prompt[:300],
						risk_level="critical" if plan.analysis.requires_approval else "high",
						expected_impact=f"Executes gated task '{t_node.task_id}' ({t_node.title}).",
					)
			run_approvals = await self.master_agent.tool_engine.approval_manager.list_approvals(
				run_id=plan.run_id
			)
			dag_status = "completed" if report.verification.passed else "blocked"
			dag_step = {
				"id": "dag-orchestration",
				"label": "Task DAG & Specialist Routing",
				"status": dag_status,
				"detail": report.verification.summary,
			}
			trace_steps.append(dag_step)
			yield StreamEvent(
				type="trace_step",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				model_id=report.primary_model_id,
				step_id=dag_step["id"],
				step_label=dag_step["label"],
				step_status=dag_status,  # type: ignore[arg-type]
				step_detail=dag_step["detail"],
			)
			ui_plan_final = self.master_agent.to_ui_plan_summary(
				plan,
				report.tasks,
				report.verification,
				pending_approvals=[a.model_dump() for a in run_approvals],
			)
			yield StreamEvent(
				type="master_plan",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				model_id=report.primary_model_id,
				master_plan=ui_plan_final,
			)

			if report.verification.status == "paused_approval_gate":
				collected_text.append(report.markdown_report)
				yield StreamEvent(
					type="text_delta",
					request_id=request.request_id,
					session_id=request.session_id,
					provider_id=request.provider_id,
					model_id=report.primary_model_id,
					delta=report.markdown_report,
				)
				await self.db.save_turn(
					turn_id=assistant_turn_id,
					session_id=request.session_id,
					role="assistant",
					provider_id=request.provider_id,
					model_id=report.primary_model_id,
					content="".join(collected_text),
					master_plan=ui_plan_final,
					context_paths=request.context_paths,
					status="blocked",
					trace=trace_steps,
				)
				yield StreamEvent(
					type="done",
					request_id=request.request_id,
					session_id=request.session_id,
					provider_id=request.provider_id,
					model_id=report.primary_model_id,
				)
				return

			excluded: set[str] = set()
			attempts = 0
			emitted_content = False

			while True:
				attempts += 1
				decision = self.router.select_model(
					provider_id=request.provider_id,
					candidates=candidates,
					requirements=request.requirements,
					exclude_model_ids=excluded,
				)
				selected_model = decision.model

				route_step = {
					"id": "model-routing",
					"label": "Automatic Model Selection",
					"status": "completed",
					"detail": decision.reason,
				}
				trace_steps = [plan_step, dag_step, route_step]
				yield StreamEvent(
					type="routing",
					request_id=request.request_id,
					session_id=request.session_id,
					provider_id=request.provider_id,
					model_id=selected_model.model_id,
					step_detail=decision.reason,
				)
				yield StreamEvent(
					type="trace_step",
					request_id=request.request_id,
					session_id=request.session_id,
					provider_id=request.provider_id,
					model_id=selected_model.model_id,
					step_id=route_step["id"],
					step_label=route_step["label"],
					step_status="completed",
					step_detail=route_step["detail"],
				)

				try:
					async for chunk in self._adapter(request.provider_id).stream_completion(
						api_key,
						request,
						selected_model,
					):
						if chunk.kind == "text_delta" and chunk.text:
							emitted_content = True
							collected_text.append(chunk.text)
							yield StreamEvent(
								type="text_delta",
								request_id=request.request_id,
								session_id=request.session_id,
								provider_id=request.provider_id,
								model_id=selected_model.model_id,
								delta=chunk.text,
							)
						elif chunk.kind == "thinking_delta" and chunk.text:
							emitted_content = True
							collected_thinking.append(chunk.text)
							yield StreamEvent(
								type="thinking_delta",
								request_id=request.request_id,
								session_id=request.session_id,
								provider_id=request.provider_id,
								model_id=selected_model.model_id,
								delta=chunk.text,
							)
						elif chunk.kind == "tool_call" and chunk.tool_call:
							emitted_content = True
							collected_tool_calls.append(chunk.tool_call.model_dump())
							yield StreamEvent(
								type="tool_call",
								request_id=request.request_id,
								session_id=request.session_id,
								provider_id=request.provider_id,
								model_id=selected_model.model_id,
								tool_call=chunk.tool_call,
							)
						elif chunk.kind == "structured_output" and chunk.structured_output_json:
							collected_structured = chunk.structured_output_json
							yield StreamEvent(
								type="structured_output",
								request_id=request.request_id,
								session_id=request.session_id,
								provider_id=request.provider_id,
								model_id=selected_model.model_id,
								structured_output_json=chunk.structured_output_json,
							)
						elif chunk.kind == "opaque_state" and chunk.opaque_state:
							collected_opaque.update(chunk.opaque_state)
						elif chunk.kind == "usage" and chunk.usage:
							final_usage = chunk.usage
					break
				except GatewayError as exc:
					# Retry/fallback strictly inside selected_provider only before partial content streamed.
					if not exc.retryable or emitted_content or attempts > self.config.max_retries:
						raise
					excluded.add(selected_model.model_id)
					delay = min(exc.retry_after_sec or (0.3 * attempts), 2.0)
					try:
						self.router.select_model(
							provider_id=request.provider_id,
							candidates=candidates,
							requirements=request.requirements,
							exclude_model_ids=excluded,
						)
					except GatewayError:
						# No secondary model available; retry same model after bounded delay.
						excluded.discard(selected_model.model_id)
						await asyncio.sleep(delay)

			if final_usage is not None:
				await self.db.record_usage(
					session_id=request.session_id,
					turn_id=assistant_turn_id,
					provider_id=request.provider_id,
					usage=final_usage,
				)
				usage_step = {
					"id": "usage-accounting",
					"label": "Token & Cost Accounting",
					"status": "completed",
					"detail": (
						f"{final_usage.input_tokens} in / {final_usage.output_tokens} out"
						+ (
							f" (~${final_usage.estimated_cost_usd:.6f})"
							if final_usage.estimated_cost_usd is not None
							else " (pricing unknown)"
						)
					),
				}
				trace_steps.append(usage_step)
				yield StreamEvent(
					type="trace_step",
					request_id=request.request_id,
					session_id=request.session_id,
					provider_id=request.provider_id,
					model_id=selected_model.model_id if selected_model else None,
					step_id=usage_step["id"],
					step_label=usage_step["label"],
					step_status="completed",
					step_detail=usage_step["detail"],
				)
				yield StreamEvent(
					type="usage",
					request_id=request.request_id,
					session_id=request.session_id,
					provider_id=request.provider_id,
					model_id=selected_model.model_id if selected_model else None,
					usage=final_usage,
				)

			await self.db.save_turn(
				turn_id=assistant_turn_id,
				session_id=request.session_id,
				role="assistant",
				provider_id=request.provider_id,
				model_id=selected_model.model_id if selected_model else None,
				content="".join(collected_text),
				thinking_summary="".join(collected_thinking) or None,
				tool_calls=collected_tool_calls or None,
				structured_output_json=collected_structured,
				opaque_state=collected_opaque or None,
				master_plan=ui_plan_final,
				context_paths=request.context_paths,
				usage=final_usage.model_dump() if final_usage else None,
				status="completed",
				trace=trace_steps,
			)
			yield StreamEvent(
				type="done",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				model_id=selected_model.model_id if selected_model else None,
			)

		except asyncio.CancelledError:
			cancel_step = {
				"id": "stream-canceled",
				"label": "Stream Execution",
				"status": "canceled",
				"detail": "Request canceled by user.",
			}
			trace_steps.append(cancel_step)
			await self.db.save_turn(
				turn_id=assistant_turn_id,
				session_id=request.session_id,
				role="assistant",
				provider_id=request.provider_id,
				model_id=selected_model.model_id if selected_model else None,
				content="".join(collected_text),
				thinking_summary="".join(collected_thinking) or None,
				status="canceled",
				trace=trace_steps,
			)
			yield StreamEvent(
				type="canceled",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				model_id=selected_model.model_id if selected_model else None,
				step_id=cancel_step["id"],
				step_label=cancel_step["label"],
				step_status="canceled",
				step_detail=cancel_step["detail"],
			)
		except GatewayError as exc:
			fail_step = {
				"id": "gateway-error",
				"label": "Model Gateway Dispatch",
				"status": "failed",
				"detail": default_redactor.redact(exc.message),
			}
			trace_steps.append(fail_step)
			await self.db.save_turn(
				turn_id=assistant_turn_id,
				session_id=request.session_id,
				role="diagnostic",
				provider_id=request.provider_id,
				model_id=selected_model.model_id if selected_model else None,
				content=default_redactor.redact(exc.message),
				status="failed",
				trace=trace_steps,
			)
			yield StreamEvent(
				type="error",
				request_id=request.request_id,
				session_id=request.session_id,
				provider_id=request.provider_id,
				model_id=selected_model.model_id if selected_model else None,
				error_code=exc.code,
				error_message=default_redactor.redact(exc.message),
				retryable=exc.retryable,
			)
		finally:
			self._active_tasks.pop(request.request_id, None)
