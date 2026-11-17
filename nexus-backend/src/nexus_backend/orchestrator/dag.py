"""Task DAG schema, cycle detection, write-scope conflict analysis, and topological scheduling."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..agent_registry.schemas import (
	SpecialistCapabilityRequirements,
	SpecialistRole,
	ToolPermissionScope,
)

TaskStatus = Literal[
	"pending",
	"ready",
	"running",
	"awaiting_approval",
	"awaiting_specialist_runtime",
	"completed",
	"failed",
	"blocked",
	"canceled",
]


class DAGValidationError(ValueError):
	"""Raised when a proposed task plan is empty, references missing nodes, or contains a dependency cycle."""


class InvalidTaskTransitionError(ValueError):
	"""Raised when a task node attempts an illegal non-idempotent lifecycle state transition."""


class BudgetExceededError(RuntimeError):
	"""Raised when an orchestration plan or execution exceeds configured token, cost, task, or time budgets."""


class TaskNode(BaseModel):
	"""Single subtask node within a Master Agent dependency DAG."""

	task_id: str
	title: str
	objective: str
	specialist_role: SpecialistRole
	domain_tags: list[str] = Field(default_factory=list)
	dependencies: list[str] = Field(default_factory=list)
	required_capabilities: SpecialistCapabilityRequirements = Field(
		default_factory=SpecialistCapabilityRequirements
	)
	tool_permissions: ToolPermissionScope = Field(default_factory=ToolPermissionScope)
	acceptance_criteria: list[str] = Field(default_factory=list)
	requires_approval: bool = False
	approval_reason: str | None = None
	timeout_sec: float = 45.0
	max_retries: int = 1
	retry_count: int = 0
	status: TaskStatus = "pending"
	agent_id: str | None = None
	agent_display_name: str | None = None
	agent_version: str | None = None
	agent_source: Literal["reused", "created"] | None = None
	agent_lifecycle: str | None = None
	execution_mode: str | None = None
	worktree_path: str | None = None
	checkpoint_ref: str | None = None
	tool_actions: list[dict[str, Any]] = Field(default_factory=list)
	tool_executions: list[dict[str, Any]] = Field(default_factory=list)
	selected_model_id: str | None = None
	routing_reason: str | None = None
	result_summary: str | None = None
	error_message: str | None = None
	started_at_ms: int | None = None
	completed_at_ms: int | None = None


class TaskDAG:
	"""Validated directed acyclic graph of TaskNode items supporting parallel layer computation."""

	def __init__(self, tasks: list[TaskNode], *, max_tasks: int = 12) -> None:
		if not tasks:
			raise DAGValidationError("Task DAG must contain at least one task.")
		if len(tasks) > max_tasks:
			raise BudgetExceededError(
				f"Task DAG contains {len(tasks)} tasks, exceeding budget max_tasks={max_tasks}."
			)

		self._nodes: dict[str, TaskNode] = {}
		for node in tasks:
			tid = node.task_id.strip()
			if not tid:
				raise DAGValidationError("Task ID cannot be empty.")
			if tid in self._nodes:
				raise DAGValidationError(f"Duplicate task_id '{tid}' in Task DAG.")
			self._nodes[tid] = node

		self._validate_dependencies_and_cycles()
		self._serialize_overlapping_write_scopes()

	@property
	def nodes(self) -> list[TaskNode]:
		return list(self._nodes.values())

	def get_node(self, task_id: str) -> TaskNode:
		return self._nodes[task_id]

	def _validate_dependencies_and_cycles(self) -> None:
		for tid, node in self._nodes.items():
			seen: list[str] = []
			for dep in node.dependencies:
				if dep == tid:
					raise DAGValidationError(f"Task '{tid}' cannot depend on itself ({tid} -> {tid}).")
				if dep not in self._nodes:
					raise DAGValidationError(
						f"Task '{tid}' depends on unknown task_id '{dep}'."
					)
				if dep not in seen:
					seen.append(dep)
			node.dependencies = seen

		# Deterministic DFS cycle detection with exact cycle path extraction.
		state: dict[str, int] = {tid: 0 for tid in self._nodes}  # 0=unvisited, 1=visiting, 2=visited
		parent_stack: list[str] = []

		def dfs(current: str) -> None:
			state[current] = 1
			parent_stack.append(current)
			for dep in self._nodes[current].dependencies:
				if state[dep] == 1:
					cycle_start = parent_stack.index(dep)
					cycle_chain = parent_stack[cycle_start:] + [dep]
					raise DAGValidationError(
						f"Dependency cycle detected in Task DAG: {' -> '.join(cycle_chain)}"
					)
				if state[dep] == 0:
					dfs(dep)
			parent_stack.pop()
			state[current] = 2

		for tid in self._nodes:
			if state[tid] == 0:
				dfs(tid)

	def _serialize_overlapping_write_scopes(self) -> None:
		"""Ensure concurrent tasks with overlapping write globs are serialized deterministically."""
		ordered_ids = list(self._nodes.keys())
		for i, first_id in enumerate(ordered_ids):
			first_globs = set(self._nodes[first_id].tool_permissions.write_globs)
			if not first_globs:
				continue
			for second_id in ordered_ids[i + 1 :]:
				second_globs = set(self._nodes[second_id].tool_permissions.write_globs)
				if not second_globs:
					continue
				if first_globs & second_globs or "**/*" in first_globs or "**/*" in second_globs:
					if not self._is_ancestor(first_id, second_id) and not self._is_ancestor(second_id, first_id):
						self._nodes[second_id].dependencies.append(first_id)

	def _is_ancestor(self, ancestor_id: str, node_id: str) -> bool:
		visited: set[str] = set()
		stack = list(self._nodes[node_id].dependencies)
		while stack:
			curr = stack.pop()
			if curr == ancestor_id:
				return True
			if curr not in visited:
				visited.add(curr)
				stack.extend(self._nodes[curr].dependencies)
		return False

	def topological_order(self) -> list[TaskNode]:
		in_degree: dict[str, int] = {tid: len(n.dependencies) for tid, n in self._nodes.items()}
		dependents: dict[str, list[str]] = {tid: [] for tid in self._nodes}
		for tid, node in self._nodes.items():
			for dep in node.dependencies:
				dependents[dep].append(tid)

		ready = [tid for tid, deg in in_degree.items() if deg == 0]
		ordered: list[TaskNode] = []
		while ready:
			curr = ready.pop(0)
			ordered.append(self._nodes[curr])
			for nxt in dependents[curr]:
				in_degree[nxt] -= 1
				if in_degree[nxt] == 0:
					ready.append(nxt)

		if len(ordered) != len(self._nodes):
			raise DAGValidationError("Dependency cycle prevented topological sort.")
		return ordered

	def get_parallel_layers(self) -> list[list[TaskNode]]:
		"""Group tasks into parallelizable execution waves where all dependencies are in prior waves."""
		completed: set[str] = set()
		remaining = set(self._nodes.keys())
		layers: list[list[TaskNode]] = []

		while remaining:
			wave_ids = [
				tid
				for tid in remaining
				if all(dep in completed for dep in self._nodes[tid].dependencies)
			]
			if not wave_ids:
				raise DAGValidationError("Unable to make progress scheduling DAG layers.")
			layers.append([self._nodes[tid] for tid in wave_ids])
			completed.update(wave_ids)
			remaining.difference_update(wave_ids)

		return layers
