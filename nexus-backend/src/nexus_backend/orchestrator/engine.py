"""Stateful, idempotent, and resumable Task DAG execution engine."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from ..agent_factory.factory import DynamicAgentFactory
from ..agent_registry.contracts import AgentBlueprintCatalog, ISpecialistExecutor
from ..agent_registry.registry import AgentRegistry
from ..agent_registry.schemas import TaskAssignmentInput
from ..model_gateway.errors import GatewayError
from ..model_gateway.router import ModelRouter
from ..model_gateway.schemas import ModelDescriptor, ModelRequirements, ProviderId
from ..security.policy import ExecutionBudget
from ..specialist_runtime.runtime import SharedSpecialistRuntime
from ..storage.database import DatabaseManager
from .dag import BudgetExceededError, InvalidTaskTransitionError, TaskDAG, TaskNode, TaskStatus

ALLOWED_TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
	"pending": frozenset({"ready", "blocked", "canceled", "awaiting_approval"}),
	"ready": frozenset({"running", "awaiting_approval", "blocked", "canceled"}),
	"running": frozenset(
		{
			"completed",
			"awaiting_specialist_runtime",
			"awaiting_approval",
			"failed",
			"canceled",
			"ready",  # Retry transition
		}
	),
	"awaiting_approval": frozenset({"ready", "running", "blocked", "canceled"}),
	"awaiting_specialist_runtime": frozenset({"completed", "failed", "canceled"}),
	"completed": frozenset(),
	"failed": frozenset({"ready"}),  # Explicit recovery/retry only
	"blocked": frozenset({"ready", "canceled"}),
	"canceled": frozenset(),
}

# States that satisfy downstream dependency progression during Phase 3 planning/staging or test execution.
_PROGRESSION_SATISFIED_STATES: frozenset[TaskStatus] = frozenset(
	{"completed", "awaiting_specialist_runtime"}
)

_TERMINAL_FAILURE_STATES: frozenset[TaskStatus] = frozenset(
	{"failed", "blocked", "awaiting_approval", "canceled"}
)


def transition_task_status(node: TaskNode, target: TaskStatus) -> bool:
	"""Apply an idempotent state transition; raises InvalidTaskTransitionError if disallowed."""
	if node.status == target:
		return False
	allowed = ALLOWED_TASK_TRANSITIONS.get(node.status, frozenset())
	if target not in allowed:
		raise InvalidTaskTransitionError(
			f"Illegal task state transition for '{node.task_id}': {node.status!r} -> {target!r}."
		)
	now_ms = int(time.time() * 1000)
	node.status = target
	if target == "running" and node.started_at_ms is None:
		node.started_at_ms = now_ms
	elif target in ("completed", "awaiting_specialist_runtime", "failed", "blocked", "canceled"):
		node.completed_at_ms = now_ms
	return True


TaskUpdateCallback = Callable[[TaskNode], Awaitable[None] | None]


class TaskOrchestrator:
	"""Executes a validated TaskDAG with parallel wave scheduling, budgets, retries, and SQLite persistence."""

	def __init__(
		self,
		*,
		db: DatabaseManager,
		router: ModelRouter,
		catalog: AgentBlueprintCatalog | None = None,
		registry: AgentRegistry | None = None,
		factory: DynamicAgentFactory | None = None,
		executor: ISpecialistExecutor | None = None,
	) -> None:
		self.db = db
		self.router = router
		self.catalog = catalog or AgentBlueprintCatalog()
		self.registry = registry or AgentRegistry(db, self.catalog)
		self.factory = factory or DynamicAgentFactory(
			registry=self.registry,
			router=self.router,
			catalog=self.catalog,
		)
		self.executor = executor or SharedSpecialistRuntime(
			registry=self.registry,
			db=self.db,
		)
		self._canceled_runs: set[str] = set()

	def cancel_run(self, run_id: str) -> None:
		self._canceled_runs.add(run_id)

	def _build_model_requirements(
		self,
		node: TaskNode,
		complexity_tier: str,
		estimated_input_tokens: int,
	) -> ModelRequirements:
		caps = node.required_capabilities
		task_complexity: str = "moderate"
		if complexity_tier == "tier_0_direct" or caps.reasoning_tier in ("none", "low"):
			task_complexity = "simple"
		elif complexity_tier == "tier_3_critical":
			task_complexity = "critical"
		elif complexity_tier == "tier_2_multi_dag" or caps.reasoning_tier == "high":
			task_complexity = "complex"

		effort = "high" if caps.reasoning_tier == "high" else ("low" if caps.reasoning_tier in ("none", "low") else "medium")
		return ModelRequirements(
			require_streaming=True,
			require_tools=caps.requires_tools,
			require_structured_output=caps.requires_structured_output,
			require_reasoning=caps.reasoning_tier == "high",
			require_vision=caps.requires_vision,
			require_image_generation=caps.requires_image_generation,
			require_coding=caps.requires_coding,
			estimated_input_tokens=max(estimated_input_tokens, 512),
			reasoning_effort=effort,  # type: ignore[arg-type]
			task_complexity=task_complexity,  # type: ignore[arg-type]
			latency_priority=caps.latency_priority,
			cost_priority=caps.cost_priority,
		)

	async def _notify_and_persist(
		self,
		run_id: str,
		node: TaskNode,
		on_task_update: TaskUpdateCallback | None,
	) -> None:
		await self.db.upsert_orchestration_task(
			run_id=run_id,
			task_id=node.task_id,
			title=node.title,
			specialist_role=node.specialist_role,
			status=node.status,
			dependencies=node.dependencies,
			selected_model_id=node.selected_model_id,
			routing_reason=node.routing_reason,
			result_summary=node.result_summary,
			error_message=node.error_message,
			retry_count=node.retry_count,
			agent_id=node.agent_id,
			agent_version=node.agent_version,
			agent_source=node.agent_source,
			agent_lifecycle=node.agent_lifecycle,
			execution_mode=node.execution_mode,
			worktree_path=node.worktree_path,
			checkpoint_ref=node.checkpoint_ref,
			tool_executions=node.tool_executions,
			started_at=node.started_at_ms,
			completed_at=node.completed_at_ms,
		)
		if on_task_update is not None:
			res = on_task_update(node)
			if asyncio.iscoroutine(res):
				await res

	async def execute_dag(
		self,
		*,
		run_id: str,
		session_id: str,
		provider_id: ProviderId,
		dag: TaskDAG,
		candidates: list[ModelDescriptor],
		budget: ExecutionBudget,
		complexity_tier: str = "tier_2_multi_dag",
		bounded_context: str = "",
		workspace_root: str | None = None,
		on_task_update: TaskUpdateCallback | None = None,
	) -> list[TaskNode]:
		started_monotonic = time.monotonic()
		usage_before = await self.db.get_usage_summary(session_id)

		if await self.db.get_orchestration_run(run_id) is None:
			await self.db.save_orchestration_run(
				run_id=run_id,
				session_id=session_id,
				provider_id=provider_id,
				user_prompt="Direct DAG execution",
				intent="code_implementation",
				complexity_tier=complexity_tier,
				status="running",
				plan_dict={"tasks": [n.model_dump() for n in dag.nodes]},
				budget_dict=budget.model_dump(),
			)

		for node in dag.nodes:
			await self._notify_and_persist(run_id, node, None)

		while True:
			elapsed = time.monotonic() - started_monotonic
			if elapsed > budget.max_wall_time_sec:
				raise BudgetExceededError(
					f"Orchestration run '{run_id}' exceeded max_wall_time_sec={budget.max_wall_time_sec}s."
				)

			current_usage = await self.db.get_usage_summary(session_id)
			used_tokens = max(0, current_usage.total_tokens - usage_before.total_tokens)
			used_cost = max(0.0, current_usage.total_estimated_cost_usd - usage_before.total_estimated_cost_usd)
			if used_tokens > budget.max_total_tokens:
				raise BudgetExceededError(
					f"Orchestration run '{run_id}' exceeded max_total_tokens={budget.max_total_tokens}."
				)
			if used_cost > budget.max_estimated_cost_usd:
				raise BudgetExceededError(
					f"Orchestration run '{run_id}' exceeded max_estimated_cost_usd=${budget.max_estimated_cost_usd:.2f}."
				)

			if run_id in self._canceled_runs:
				for node in dag.nodes:
					if node.status in ("pending", "ready", "running", "blocked", "awaiting_approval"):
						if node.status != "canceled":
							node.status = "canceled"
							node.result_summary = "Canceled by user."
							await self._notify_and_persist(run_id, node, on_task_update)
				break

			# Propagate upstream failures/blocks to dependent pending tasks.
			progressed = False
			for node in dag.nodes:
				if node.status != "pending":
					continue
				dep_nodes = [dag.get_node(d) for d in node.dependencies]
				if any(d.status in _TERMINAL_FAILURE_STATES for d in dep_nodes):
					failed_deps = [d.task_id for d in dep_nodes if d.status in _TERMINAL_FAILURE_STATES]
					transition_task_status(node, "blocked")
					node.error_message = f"Blocked by upstream dependency state: {', '.join(failed_deps)}."
					await self._notify_and_persist(run_id, node, on_task_update)
					progressed = True
				elif all(d.status in _PROGRESSION_SATISFIED_STATES for d in dep_nodes):
					if node.requires_approval:
						transition_task_status(node, "awaiting_approval")
						node.result_summary = (
							node.approval_reason
							or "Explicit user approval required before executing security-sensitive task."
						)
						await self.db.record_audit_event(
							session_id=session_id,
							run_id=run_id,
							event_type="approval_gate_paused",
							severity="warning",
							detail=f"Task '{node.task_id}' paused at approval gate: {node.result_summary}",
						)
					else:
						transition_task_status(node, "ready")
					await self._notify_and_persist(run_id, node, on_task_update)
					progressed = True

			ready_nodes = [n for n in dag.nodes if n.status == "ready"]
			if ready_nodes:
				# Execute all independent ready tasks in parallel!
				await asyncio.gather(
					*(
						self._run_single_task(
							run_id=run_id,
							session_id=session_id,
							provider_id=provider_id,
							node=node,
							dag=dag,
							candidates=candidates,
							budget=budget,
							complexity_tier=complexity_tier,
							bounded_context=bounded_context,
							workspace_root=workspace_root,
							on_task_update=on_task_update,
						)
						for node in ready_nodes
					)
				)
				continue

			if not progressed:
				break

		return dag.nodes

	async def _run_single_task(
		self,
		*,
		run_id: str,
		session_id: str = "system",
		provider_id: ProviderId,
		node: TaskNode,
		dag: TaskDAG,
		candidates: list[ModelDescriptor],
		budget: ExecutionBudget,
		complexity_tier: str,
		bounded_context: str,
		workspace_root: str | None = None,
		on_task_update: TaskUpdateCallback | None,
	) -> None:
		try:
			resolved = await self.factory.resolve_or_create_specialist(
				role=node.specialist_role,
				required_capabilities=node.required_capabilities,
				domain_tags=node.domain_tags,
				task_title=node.title,
				task_objective=node.objective,
				parent_permissions=node.tool_permissions,
				session_id=session_id,
				run_id=run_id,
				provider_id=provider_id,
				provider_models=candidates if candidates else None,
			)
			spec = resolved.spec
			node.agent_id = spec.agent_id
			node.agent_display_name = spec.display_name
			node.agent_version = spec.version
			node.agent_source = resolved.source
			node.agent_lifecycle = spec.lifecycle
			node.execution_mode = spec.execution_mode
		except Exception as exc:
			transition_task_status(node, "running")
			transition_task_status(node, "failed")
			node.error_message = str(exc)
			await self._notify_and_persist(run_id, node, on_task_update)
			return

		reqs = self._build_model_requirements(
			node,
			complexity_tier,
			estimated_input_tokens=max(1024, len(bounded_context) // 4 + 512),
		)

		try:
			decision = self.router.select_model(
				provider_id=provider_id,
				candidates=candidates,
				requirements=reqs,
			)
			node.selected_model_id = decision.model.model_id
			node.routing_reason = decision.reason
		except GatewayError as exc:
			transition_task_status(node, "running")
			transition_task_status(node, "failed")
			node.error_message = exc.message
			await self._notify_and_persist(run_id, node, on_task_update)
			return

		max_attempts = 1 + min(node.max_retries, budget.max_retries_per_task)
		for attempt in range(1, max_attempts + 1):
			if run_id in self._canceled_runs:
				transition_task_status(node, "canceled")
				node.result_summary = "Canceled by user."
				await self._notify_and_persist(run_id, node, on_task_update)
				return

			transition_task_status(node, "running")
			await self._notify_and_persist(run_id, node, on_task_update)

			dep_summaries = {
				dep_id: (dag.get_node(dep_id).result_summary or "")
				for dep_id in node.dependencies
			}
			assignment = TaskAssignmentInput(
				run_id=run_id,
				session_id=session_id,
				task_id=node.task_id,
				title=node.title,
				objective=node.objective,
				specialist_spec=spec,
				agent_source=node.agent_source or "reused",
				provider_id=provider_id,
				selected_model_id=node.selected_model_id,
				routing_reason=node.routing_reason or "",
				dependency_summaries=dep_summaries,
				bounded_context=bounded_context,
				acceptance_criteria=node.acceptance_criteria,
				workspace_root=workspace_root,
				worktree_path=node.worktree_path,
				tool_actions=node.tool_actions,
			)

			try:
				output = await asyncio.wait_for(
					self.executor.execute_task(assignment),
					timeout=node.timeout_sec,
				)
				node.execution_mode = output.execution_mode
				node.tool_executions = output.tool_executions
				node.worktree_path = output.worktree_path or node.worktree_path
				node.checkpoint_ref = output.checkpoint_ref or node.checkpoint_ref
				if output.status == "failed":
					raise RuntimeError(output.error_message or output.summary or "Specialist task failed.")
				transition_task_status(node, output.status)
				node.result_summary = output.summary
				node.error_message = None
				await self._notify_and_persist(run_id, node, on_task_update)
				return
			except asyncio.CancelledError:
				transition_task_status(node, "canceled")
				node.result_summary = "Canceled during task execution."
				await self._notify_and_persist(run_id, node, on_task_update)
				raise
			except TimeoutError:
				node.retry_count = attempt
				if attempt < max_attempts:
					transition_task_status(node, "ready")
					await asyncio.sleep(0.05 * attempt)
					continue
				transition_task_status(node, "failed")
				node.error_message = f"Task '{node.task_id}' timed out after {node.timeout_sec}s."
				await self._notify_and_persist(run_id, node, on_task_update)
				return
			except Exception as exc:
				node.retry_count = attempt
				if attempt < max_attempts:
					transition_task_status(node, "ready")
					await asyncio.sleep(0.05 * attempt)
					continue
				transition_task_status(node, "failed")
				node.error_message = str(exc)
				await self._notify_and_persist(run_id, node, on_task_update)
				return

	async def resume_run(
		self,
		run_id: str,
		*,
		candidates: list[ModelDescriptor],
		reset_failed: bool = True,
		on_task_update: TaskUpdateCallback | None = None,
	) -> list[TaskNode]:
		"""Recover persisted run and task state from SQLite and resume incomplete tasks."""
		saved = await self.db.get_orchestration_run(run_id)
		if saved is None:
			raise ValueError(f"Orchestration run '{run_id}' not found in SQLite.")

		budget = ExecutionBudget.model_validate(saved["budget"])
		plan_dict = saved["plan"]
		raw_tasks = plan_dict.get("tasks", [])
		persisted_by_id = {t["task_id"]: t for t in saved["tasks"]}

		nodes: list[TaskNode] = []
		for raw_node in raw_tasks:
			node = TaskNode.model_validate(raw_node)
			state = persisted_by_id.get(node.task_id)
			if state is not None:
				status = state["status"]
				if status == "running":
					status = "pending"
				elif status in ("failed", "blocked", "awaiting_approval") and reset_failed:
					status = "pending"
					node.requires_approval = False
				node.status = status
				node.selected_model_id = state.get("selected_model_id")
				node.routing_reason = state.get("routing_reason")
				node.result_summary = state.get("result_summary")
				node.error_message = None if status == "pending" else state.get("error_message")
				node.retry_count = int(state.get("retry_count") or 0)
			nodes.append(node)

		dag = TaskDAG(nodes, max_tasks=budget.max_tasks)
		return await self.execute_dag(
			run_id=run_id,
			session_id=saved["session_id"],
			provider_id=saved["provider_id"],
			dag=dag,
			candidates=candidates,
			budget=budget,
			complexity_tier=saved["complexity_tier"],
			workspace_root=plan_dict.get("workspace_root"),
			on_task_update=on_task_update,
		)
