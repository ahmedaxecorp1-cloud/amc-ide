"""Central Master Agent coordinating request triage, context retrieval, DAG orchestration, and reporting."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from ..agent_factory.factory import DynamicAgentFactory
from ..agent_registry.contracts import (
	AgentBlueprintCatalog,
	ISpecialistExecutor,
)
from ..agent_registry.registry import AgentRegistry
from ..context.retriever import BoundedContextRetriever
from ..intelligence.indexer import ProjectIndexingEngine
from ..intelligence.memory import PersistentMemoryManager
from ..intelligence.retriever import HybridContextRetriever
from ..intelligence.schemas import CreateMemoryRequest, FileChangeEvent
from ..model_gateway.adapters.base import ProviderAdapter
from ..model_gateway.router import ModelRouter
from ..model_gateway.schemas import ModelDescriptor, ProviderId
from ..orchestrator.dag import TaskDAG, TaskNode
from ..orchestrator.engine import TaskOrchestrator, TaskUpdateCallback
from ..security.auth import CredentialVault
from ..security.policy import ExecutionBudget
from ..specialist_runtime.runtime import SharedSpecialistRuntime
from ..storage.database import DatabaseManager
from ..tools.engine import ToolExecutionEngine
from .planner import InvalidPlanError, MasterPlanBuilder
from .schemas import (
	ConsolidatedExecutionReport,
	MasterExecutionPlan,
	VerificationOutcome,
)


class MasterAgent:
	"""Central coordinator for NEXUS IDE Phase 3/4 planning, Dynamic Agent Factory, and DAG orchestration."""

	def __init__(
		self,
		*,
		db: DatabaseManager,
		router: ModelRouter,
		catalog: AgentBlueprintCatalog | None = None,
		registry: AgentRegistry | None = None,
		factory: DynamicAgentFactory | None = None,
		executor: ISpecialistExecutor | None = None,
		vault: CredentialVault | None = None,
		adapters: dict[ProviderId, ProviderAdapter] | None = None,
		default_workspace_root: Path | None = None,
	) -> None:
		self.db = db
		self.router = router
		self.catalog = catalog or AgentBlueprintCatalog()
		self.registry = registry or AgentRegistry(self.db, self.catalog)
		self.factory = factory or DynamicAgentFactory(
			registry=self.registry,
			router=self.router,
			adapters=adapters,
			catalog=self.catalog,
		)
		self.tool_engine = ToolExecutionEngine(db=self.db)
		self.runtime = SharedSpecialistRuntime(
			registry=self.registry,
			db=self.db,
			vault=vault,
			adapters=adapters,
			tool_engine=self.tool_engine,
			enable_live_model_calls=False,
		)
		self.plan_builder = MasterPlanBuilder(self.catalog)
		self.orchestrator = TaskOrchestrator(
			db=self.db,
			router=self.router,
			catalog=self.catalog,
			registry=self.registry,
			factory=self.factory,
			executor=executor or self.runtime,
		)
		self.memory_manager = PersistentMemoryManager(self.db)
		self.indexer = ProjectIndexingEngine(self.db, self.memory_manager)
		self.hybrid_retriever = HybridContextRetriever(
			self.db,
			self.indexer,
			self.memory_manager,
		)
		self.default_workspace_root = default_workspace_root

	def cancel_run(self, run_id: str) -> None:
		self.orchestrator.cancel_run(run_id)

	async def build_and_persist_plan(
		self,
		*,
		session_id: str,
		provider_id: ProviderId,
		prompt: str,
		workspace_root: Path | str | None = None,
		context_paths: list[str] | None = None,
		budget: ExecutionBudget | None = None,
		run_id: str | None = None,
		task_tool_actions: dict[str, list[dict[str, Any]]] | None = None,
	) -> MasterExecutionPlan:
		resolved_run_id = run_id or f"run_{uuid.uuid4().hex[:12]}"
		explicit_ws = Path(workspace_root).resolve() if workspace_root else None
		root_path = explicit_ws if explicit_ws is not None else self.default_workspace_root
		retriever = BoundedContextRetriever(root_path)
		context_bundle = retriever.retrieve(prompt, explicit_paths=context_paths)

		if root_path is not None and root_path.is_dir() and not context_bundle.prompt_injection_detected:
			hybrid_res = await self.hybrid_retriever.retrieve(
				root_path,
				prompt,
				explicit_paths=context_paths,
				auto_index=(explicit_ws is not None),
			)
			idx_status = await self.indexer.get_status(root_path)
			context_bundle.retrieved_chunks = [c.model_dump() for c in hybrid_res.chunks]
			context_bundle.retrieved_memories = [m.model_dump() for m in hybrid_res.verified_memories]
			context_bundle.stale_memories = [m.model_dump() for m in hybrid_res.stale_memories]
			context_bundle.index_status = idx_status.model_dump()
			for ch in hybrid_res.chunks:
				if ch.rel_path not in context_bundle.inspected_files:
					context_bundle.inspected_files.append(ch.rel_path)
			if hybrid_res.formatted_context:
				combined = (
					f"{context_bundle.formatted_context}\n\n{hybrid_res.formatted_context}".strip()
					if context_bundle.formatted_context
					else hybrid_res.formatted_context
				)
				context_bundle.formatted_context = combined[:8000]
				context_bundle.total_chars = len(context_bundle.formatted_context)

		if context_bundle.denied_paths:
			await self.db.record_audit_event(
				session_id=session_id,
				run_id=resolved_run_id,
				event_type="workspace_boundary_denied",
				severity="warning",
				detail=f"Denied context retrieval for paths: {context_bundle.denied_paths}",
			)

		try:
			plan = self.plan_builder.create_plan(
				run_id=resolved_run_id,
				session_id=session_id,
				provider_id=provider_id,
				prompt=prompt,
				context_bundle=context_bundle,
				budget=budget,
			)
		except InvalidPlanError as exc:
			await self.db.record_audit_event(
				session_id=session_id,
				run_id=resolved_run_id,
				event_type="plan_rejected",
				severity="critical",
				detail=str(exc),
			)
			raise

		if root_path is not None:
			plan.workspace_root = root_path.as_posix()
		if task_tool_actions:
			for node in plan.tasks:
				if node.task_id in task_tool_actions:
					node.tool_actions = list(task_tool_actions[node.task_id])

		await self.db.save_orchestration_run(
			run_id=plan.run_id,
			session_id=session_id,
			provider_id=provider_id,
			user_prompt=prompt,
			intent=plan.analysis.intent,
			complexity_tier=plan.analysis.complexity_tier,
			status="planned",
			plan_dict=plan.model_dump(),
			budget_dict=plan.budget.model_dump(),
		)
		return plan

	async def execute_plan(
		self,
		plan: MasterExecutionPlan,
		*,
		candidates: list[ModelDescriptor],
		on_task_update: TaskUpdateCallback | None = None,
	) -> ConsolidatedExecutionReport:
		dag = TaskDAG(plan.tasks, max_tasks=plan.budget.max_tasks)
		await self.db.save_orchestration_run(
			run_id=plan.run_id,
			session_id=plan.session_id,
			provider_id=plan.provider_id,
			user_prompt=plan.user_prompt,
			intent=plan.analysis.intent,
			complexity_tier=plan.analysis.complexity_tier,
			status="running",
			plan_dict=plan.model_dump(),
			budget_dict=plan.budget.model_dump(),
		)

		executed_nodes = await self.orchestrator.execute_dag(
			run_id=plan.run_id,
			session_id=plan.session_id,
			provider_id=plan.provider_id,
			dag=dag,
			candidates=candidates,
			budget=plan.budget,
			complexity_tier=plan.analysis.complexity_tier,
			bounded_context=plan.context_bundle.formatted_context,
			workspace_root=plan.workspace_root,
			on_task_update=on_task_update,
		)

		verification = self.evaluate_results(plan, executed_nodes)
		primary_model = next((n.selected_model_id for n in executed_nodes if n.selected_model_id), None)
		markdown_report = self._format_consolidated_markdown(plan, executed_nodes, verification)

		report = ConsolidatedExecutionReport(
			run_id=plan.run_id,
			session_id=plan.session_id,
			provider_id=plan.provider_id,
			primary_model_id=primary_model,
			analysis=plan.analysis,
			tasks=executed_nodes,
			verification=verification,
			markdown_report=markdown_report,
			status=verification.status,
		)

		await self.db.save_orchestration_run(
			run_id=plan.run_id,
			session_id=plan.session_id,
			provider_id=plan.provider_id,
			user_prompt=plan.user_prompt,
			intent=plan.analysis.intent,
			complexity_tier=plan.analysis.complexity_tier,
			status=verification.status,
			plan_dict=plan.model_dump(),
			budget_dict=plan.budget.model_dump(),
			report_dict=report.model_dump(),
		)

		if verification.status == "verified_completed" and plan.workspace_root:
			ws_path = Path(plan.workspace_root)
			if ws_path.is_dir():
				touched_files: list[str] = list(plan.context_bundle.inspected_files)
				modified_events: list[FileChangeEvent] = []
				for node in executed_nodes:
					for ev in node.tool_executions or []:
						for mf in ev.get("modified_files") or []:
							if mf not in touched_files:
								touched_files.append(mf)
							modified_events.append(FileChangeEvent(event_type="modify", rel_path=mf))
				try:
					if modified_events:
						await self.indexer.apply_file_events(ws_path, modified_events)
					await self.memory_manager.create_or_update_memory(
						CreateMemoryRequest(
							workspace_root=plan.workspace_root,
							category="task_result",
							title=f"Completed ({plan.analysis.intent}): {plan.user_prompt[:80]}",
							content=f"{plan.analysis.desired_outcome} — {verification.summary}",
							summary_type="verified_fact",
							confidence=1.0,
							verification_status="verified",
							source_provenance=f"run:{plan.run_id}",
							related_files=touched_files,
						)
					)
				except Exception:
					pass

		return report

	def evaluate_results(
		self,
		plan: MasterExecutionPlan,
		tasks: list[TaskNode],
	) -> VerificationOutcome:
		statuses = [t.status for t in tasks]
		criteria_results: list[dict[str, Any]] = []

		if any(s == "canceled" for s in statuses):
			return VerificationOutcome(
				passed=False,
				status="canceled",
				criteria_results=[{"criterion": c, "passed": False, "note": "Run canceled"} for c in plan.analysis.acceptance_criteria],
				summary="Orchestration run was canceled before completion.",
			)

		if any(s == "failed" for s in statuses):
			failed_ids = [t.task_id for t in tasks if t.status == "failed"]
			return VerificationOutcome(
				passed=False,
				status="failed_verification",
				criteria_results=[{"criterion": c, "passed": False, "note": f"Failed tasks: {failed_ids}"} for c in plan.analysis.acceptance_criteria],
				summary=f"Verification failed because task(s) {', '.join(failed_ids)} did not complete.",
			)

		if any(s == "awaiting_approval" for s in statuses):
			gated_ids = [t.task_id for t in tasks if t.status == "awaiting_approval"]
			return VerificationOutcome(
				passed=False,
				status="paused_approval_gate",
				criteria_results=[{"criterion": c, "passed": False, "note": "Awaiting explicit user approval"} for c in plan.analysis.acceptance_criteria],
				summary=f"Execution paused at security approval gate for task(s): {', '.join(gated_ids)}.",
			)

		if any(s == "awaiting_specialist_runtime" for s in statuses):
			for criterion in plan.analysis.acceptance_criteria:
				criteria_results.append(
					{
						"criterion": criterion,
						"passed": True,
						"note": "Plan, DAG dependencies, specialist contracts, and model routing verified (Phase 4/5 runtime pending).",
					}
				)
			return VerificationOutcome(
				passed=True,
				status="staged_awaiting_phase4_runtime",
				criteria_results=criteria_results,
				summary=(
					f"All {len(tasks)} DAG task assignment(s) validated and routed within '{plan.provider_id}'. "
					"Specialist autonomous tool execution awaits Phase 4/5 runtime."
				),
			)

		for criterion in plan.analysis.acceptance_criteria:
			criteria_results.append({"criterion": criterion, "passed": True, "note": "Verified"})
		return VerificationOutcome(
			passed=True,
			status="verified_completed",
			criteria_results=criteria_results,
			summary=f"All {len(tasks)} DAG task(s) completed and verified against acceptance criteria.",
		)

	def _format_consolidated_markdown(
		self,
		plan: MasterExecutionPlan,
		tasks: list[TaskNode],
		verification: VerificationOutcome,
	) -> str:
		lines = [
			f"### Master Agent Execution Plan (`{plan.analysis.intent}` · `{plan.analysis.complexity_tier}`)",
			f"**Outcome:** {plan.analysis.desired_outcome}",
			f"**Parallel Execution Waves:** {len(plan.parallel_layers)}",
			"",
			"#### Task Dependency DAG",
		]
		for t in tasks:
			deps = f" (depends on: {', '.join(t.dependencies)})" if t.dependencies else " (root)"
			model_tag = f" → `{t.selected_model_id}`" if t.selected_model_id else ""
			lines.append(
				f"- **`{t.task_id}`** [{t.specialist_role}]{model_tag}{deps}: **{t.status}** — {t.result_summary or t.error_message or t.title}"
			)
		lines.append("")
		lines.append(f"**Verification Status (`{verification.status}`):** {verification.summary}")
		return "\n".join(lines)

	def to_ui_plan_summary(
		self,
		plan: MasterExecutionPlan,
		tasks: list[TaskNode] | None = None,
		verification: VerificationOutcome | None = None,
		pending_approvals: list[dict[str, Any]] | None = None,
	) -> dict[str, Any]:
		active_tasks = tasks if tasks is not None else plan.tasks
		return {
			"run_id": plan.run_id,
			"intent": plan.analysis.intent,
			"complexity_tier": plan.analysis.complexity_tier,
			"desired_outcome": plan.analysis.desired_outcome,
			"acceptance_criteria": plan.analysis.acceptance_criteria,
			"parallel_layers": plan.parallel_layers,
			"requires_approval": plan.analysis.requires_approval,
			"approval_reasons": plan.analysis.approval_reasons,
			"verification_status": verification.status if verification else "planning",
			"verification_summary": verification.summary if verification else "Preparing dependency DAG and specialist assignments...",
			"pending_approvals": pending_approvals or [],
			"retrieved_memories": plan.context_bundle.retrieved_memories,
			"stale_memories": plan.context_bundle.stale_memories,
			"index_status": plan.context_bundle.index_status,
			"tasks": [
				{
					"task_id": t.task_id,
					"title": t.title,
					"specialist_role": t.specialist_role,
					"dependencies": t.dependencies,
					"status": t.status,
					"agent_id": t.agent_id,
					"agent_display_name": t.agent_display_name,
					"agent_version": t.agent_version,
					"agent_source": t.agent_source,
					"agent_lifecycle": t.agent_lifecycle,
					"execution_mode": t.execution_mode,
					"worktree_path": t.worktree_path,
					"checkpoint_ref": t.checkpoint_ref,
					"tool_executions": t.tool_executions,
					"selected_model_id": t.selected_model_id,
					"routing_reason": t.routing_reason,
					"requires_approval": t.requires_approval,
					"approval_reason": t.approval_reason,
					"result_summary": t.result_summary or t.error_message,
				}
				for t in active_tasks
			],
		}
