"""Request classification, complexity evaluation, structured subtask decomposition, and plan validation."""

from __future__ import annotations

import re

from ..agent_registry.contracts import AgentBlueprintCatalog, validate_agent_specification
from ..agent_registry.schemas import SpecialistRole
from ..context.retriever import WorkspaceContextBundle
from ..model_gateway.schemas import ModelDescriptor, ProviderId
from ..orchestrator.dag import DAGValidationError, TaskDAG, TaskNode
from ..security.policy import (
	ApprovalGateClassifier,
	ExecutionBudget,
	PromptInjectionGuard,
)
from .schemas import ComplexityTier, MasterExecutionPlan, RequestAnalysis, RequestIntent


class InvalidPlanError(ValueError):
	"""Raised when a Master Agent execution plan fails schema, specialist, security, or DAG validation."""


_DYNAMIC_NICHE_DOMAIN_KEYWORDS: tuple[str, ...] = (
	"graphql",
	"rust",
	"webgl",
	"shader",
	"kubernetes",
	"cryptography",
	"oauth2",
	"grpc",
	"websocket",
	"wasm",
	"telemetry",
)


def extract_niche_domain_tags(prompt: str) -> list[str]:
	lower = prompt.lower()
	return [kw for kw in _DYNAMIC_NICHE_DOMAIN_KEYWORDS if re.search(rf"\b{re.escape(kw)}\b", lower)]


class RequestClassifier:
	"""Classifies user intent, complexity tier, required capabilities, and security/approval triggers."""

	def __init__(self) -> None:
		self._injection_guard = PromptInjectionGuard()
		self._approval_classifier = ApprovalGateClassifier()

	def analyze(
		self,
		prompt: str,
		*,
		context_bundle: WorkspaceContextBundle | None = None,
	) -> RequestAnalysis:
		cleaned = prompt.strip()
		if not cleaned:
			raise InvalidPlanError("User request prompt cannot be empty.")

		lower = cleaned.lower()
		inj = self._injection_guard.scan(cleaned)
		approval = self._approval_classifier.evaluate(cleaned)

		injection_detected = inj.detected or bool(context_bundle and context_bundle.prompt_injection_detected)
		injection_reasons = list(inj.reasons)
		if context_bundle:
			for r in context_bundle.prompt_injection_reasons:
				if r not in injection_reasons:
					injection_reasons.append(r)

		intent: RequestIntent = "qa_explanation"
		specialists: list[SpecialistRole] = ["research"]
		capabilities: list[str] = ["streaming"]

		if any(k in lower for k in ("generate image", "create icon", "render logo", "generate illustration", "image of")):
			intent = "image_generation"
			specialists = ["image_generation", "qa"]
			capabilities = ["image_generation"]
		elif any(k in lower for k in ("security audit", "vulnerability", "prompt injection", "credential leak", "cve", "penetration")):
			intent = "security_audit"
			specialists = ["research", "security", "code_review"]
			capabilities = ["streaming", "tools", "reasoning", "coding"]
		elif any(k in lower for k in ("bug", "fix", "error", "crash", "exception", "failing", "regression", "broken")):
			intent = "bug_investigation"
			specialists = ["research", "debugging", "testing", "code_review"]
			capabilities = ["streaming", "tools", "reasoning", "coding"]
		elif any(k in lower for k in ("refactor", "clean up", "decouple", "modularize", "restructure")):
			intent = "refactoring"
			specialists = ["software_architect", "backend", "testing", "code_review"]
			capabilities = ["streaming", "tools", "reasoning", "coding"]
		elif any(k in lower for k in ("architect", "design", "dag", "orchestrat", "system design", "blueprint")):
			intent = "architecture_design"
			specialists = ["research", "software_architect", "qa"]
			capabilities = ["streaming", "tools", "structured_output", "reasoning", "coding"]
		elif any(k in lower for k in ("implement", "build", "create", "add feature", "endpoint", "component", "widget", "database", "ui")):
			intent = "code_implementation"
			specialists = ["research"]
			if any(k in lower for k in ("database", "schema", "sqlite", "sql", "migration")):
				specialists.append("database")
			if any(k in lower for k in ("api", "backend", "fastapi", "service", "gateway", "python")):
				specialists.append("backend")
			if any(k in lower for k in ("ui", "frontend", "widget", "css", "button", "view", "panel", "typescript")):
				specialists.append("frontend")
			if len(specialists) == 1:
				specialists.append("backend")
			specialists.extend(["testing", "code_review"])
			capabilities = ["streaming", "tools", "structured_output", "reasoning", "coding"]
		elif any(k in lower for k in ("unit test", "e2e", "playwright", "pytest", "test suite", "coverage")):
			intent = "testing_qa"
			specialists = ["research", "testing", "qa"]
			capabilities = ["streaming", "tools", "coding"]
		elif any(k in lower for k in ("ci/cd", "pipeline", "dockerfile", "deploy", "packaging", "build script")):
			intent = "devops_workflow"
			specialists = ["research", "devops", "qa"]
			capabilities = ["streaming", "tools", "coding"]
		elif any(k in lower for k in ("document", "readme", "changelog", "guide", "progress report")):
			intent = "documentation"
			specialists = ["research", "documentation", "code_review"]
			capabilities = ["streaming", "tools"]

		# Determine complexity tier
		word_count = len(re.findall(r"\S+", cleaned))
		if approval.requires_approval or injection_detected or intent == "security_audit":
			complexity_tier: ComplexityTier = "tier_3_critical"
		elif intent == "qa_explanation" and word_count < 30 and " and " not in lower:
			complexity_tier = "tier_0_direct"
		elif len(specialists) <= 2 and word_count < 25 and intent in ("qa_explanation", "documentation", "image_generation"):
			complexity_tier = "tier_1_single"
		else:
			complexity_tier = "tier_2_multi_dag"

		first_sentence = cleaned.split("\n")[0].strip()
		if len(first_sentence) > 160:
			first_sentence = first_sentence[:157] + "..."
		desired_outcome = f"Fulfill '{intent}' request: {first_sentence}"

		criteria = [
			"Honor user-selected AI provider without cross-provider fallback",
			"Preserve workspace security boundaries and credential redaction",
		]
		if intent in ("code_implementation", "bug_investigation", "refactoring"):
			criteria.append("Validate subtask dependencies and specialist tool scopes")
			criteria.append("Verify type checks, lint rules, and unit test coverage")
		elif intent == "image_generation":
			criteria.append("Verify active provider has a model with explicit image generation support")
		else:
			criteria.append("Deliver accurate, evidence-backed technical synthesis")

		if approval.requires_approval:
			criteria.append("Obtain explicit user approval before executing gated operations")

		return RequestAnalysis(
			intent=intent,
			complexity_tier=complexity_tier,
			desired_outcome=desired_outcome,
			acceptance_criteria=criteria,
			required_capabilities=capabilities,
			recommended_specialists=specialists,
			requires_approval=approval.requires_approval,
			approval_reasons=approval.reasons,
			prompt_injection_detected=injection_detected,
			prompt_injection_reasons=injection_reasons,
		)


class MasterPlanBuilder:
	"""Constructs and validates a dependency DAG of specialist TaskNode assignments."""

	def __init__(self, catalog: AgentBlueprintCatalog | None = None) -> None:
		self.catalog = catalog or AgentBlueprintCatalog()
		self.classifier = RequestClassifier()

	def create_plan(
		self,
		*,
		run_id: str,
		session_id: str,
		provider_id: ProviderId,
		prompt: str,
		context_bundle: WorkspaceContextBundle | None = None,
		budget: ExecutionBudget | None = None,
		provider_models: list[ModelDescriptor] | None = None,
	) -> MasterExecutionPlan:
		resolved_budget = budget or ExecutionBudget()
		resolved_context = context_bundle or WorkspaceContextBundle()
		analysis = self.classifier.analyze(prompt, context_bundle=resolved_context)

		if analysis.prompt_injection_detected:
			raise InvalidPlanError(
				"Blocked by PromptInjectionGuard: request or workspace context contains untrusted instruction-override / exfiltration patterns "
				f"({', '.join(analysis.prompt_injection_reasons)})."
			)

		tasks = self._decompose_tasks(prompt, analysis)
		plan = MasterExecutionPlan(
			run_id=run_id,
			session_id=session_id,
			provider_id=provider_id,
			user_prompt=prompt.strip(),
			analysis=analysis,
			tasks=tasks,
			context_bundle=resolved_context,
			budget=resolved_budget,
		)
		return self.validate_plan(plan, provider_models=provider_models)

	def validate_plan(
		self,
		plan: MasterExecutionPlan,
		*,
		provider_models: list[ModelDescriptor] | None = None,
	) -> MasterExecutionPlan:
		if not plan.tasks:
			raise InvalidPlanError("Master execution plan must contain at least one task.")

		# Validate each task's specialist specification.
		for node in plan.tasks:
			try:
				spec = self.catalog.get_specialist(node.specialist_role)
			except KeyError as exc:
				raise InvalidPlanError(f"Unknown specialist role '{node.specialist_role}'.") from exc

			# Check specification governance without failing plan creation if provider models haven't been discovered yet.
			val = validate_agent_specification(spec, provider_models=provider_models if provider_models else None)
			if not val.valid:
				raise InvalidPlanError(
					f"Specialist '{spec.slug}' failed validation: {'; '.join(val.errors)}"
				)

		try:
			dag = TaskDAG(plan.tasks, max_tasks=plan.budget.max_tasks)
		except DAGValidationError as exc:
			raise InvalidPlanError(str(exc)) from exc

		layers = [[n.task_id for n in wave] for wave in dag.get_parallel_layers()]
		plan.tasks = dag.nodes
		plan.parallel_layers = layers
		return plan

	def _decompose_tasks(self, prompt: str, analysis: RequestAnalysis) -> list[TaskNode]:
		if analysis.complexity_tier == "tier_0_direct":
			spec = self.catalog.get_specialist("research")
			return [
				TaskNode(
					task_id="task_1_synthesis",
					title="Analyze request & synthesize answer",
					objective=f"Provide direct technical response for: {prompt.strip()[:200]}",
					specialist_role="research",
					dependencies=[],
					required_capabilities=spec.capability_requirements,
					tool_permissions=spec.tool_permissions,
					acceptance_criteria=analysis.acceptance_criteria,
					requires_approval=False,
					timeout_sec=30.0,
					max_retries=1,
				)
			]

		if analysis.intent == "image_generation":
			img_spec = self.catalog.get_specialist("image_generation")
			qa_spec = self.catalog.get_specialist("qa")
			return [
				TaskNode(
					task_id="task_1_image_gen",
					title="Generate requested visual asset",
					objective=prompt.strip()[:240],
					specialist_role="image_generation",
					dependencies=[],
					required_capabilities=img_spec.capability_requirements,
					tool_permissions=img_spec.tool_permissions,
					acceptance_criteria=img_spec.validation_criteria,
				),
				TaskNode(
					task_id="task_2_verify_asset",
					title="Verify asset output & requirements",
					objective="Verify generated image meets requested specifications.",
					specialist_role="qa",
					dependencies=["task_1_image_gen"],
					required_capabilities=qa_spec.capability_requirements,
					tool_permissions=qa_spec.tool_permissions,
					acceptance_criteria=analysis.acceptance_criteria,
				),
			]

		tasks: list[TaskNode] = []
		roles = list(analysis.recommended_specialists)

		# Task 1: Context & architectural discovery root node
		root_role: SpecialistRole = roles[0] if roles else "research"
		root_spec = self.catalog.get_specialist(root_role)
		root_id = f"task_1_{root_role}"
		tasks.append(
			TaskNode(
				task_id=root_id,
				title=f"Inspect project context ({root_spec.display_name})",
				objective=f"Inspect relevant files, interfaces, and constraints for: {analysis.desired_outcome}",
				specialist_role=root_role,
				dependencies=[],
				required_capabilities=root_spec.capability_requirements,
				tool_permissions=root_spec.tool_permissions,
				acceptance_criteria=root_spec.validation_criteria,
				requires_approval=False,
			)
		)

		middle_roles = [r for r in roles[1:] if r not in ("testing", "code_review", "qa")]
		if not middle_roles and len(roles) > 1:
			middle_roles = [roles[1]]

		parallel_middle_ids: list[str] = []
		niche_tags = extract_niche_domain_tags(prompt)
		for idx, role in enumerate(middle_roles, start=2):
			spec = self.catalog.get_specialist(role)
			tid = f"task_{idx}_{role}"
			needs_approval = analysis.requires_approval or spec.tool_permissions.requires_explicit_approval
			approval_reason = "; ".join(analysis.approval_reasons) if analysis.approval_reasons else (
				f"Specialist '{spec.display_name}' requires explicit user approval before modifying workspace state."
				if needs_approval
				else None
			)
			# Ensure distinct write scopes for independent specialists (e.g., backend vs frontend) so they can run in parallel.
			perms = spec.tool_permissions.model_copy(deep=True)
			if role == "backend":
				perms.write_globs = ["nexus-backend/**/*.py"]
			elif role == "frontend":
				perms.write_globs = ["src/**/*.ts", "src/**/*.css"]
			elif role == "database":
				perms.write_globs = ["nexus-backend/**/storage/*.py"]

			task_domain_tags = list(niche_tags) if idx == 2 and niche_tags else []
			tasks.append(
				TaskNode(
					task_id=tid,
					title=f"Execute {spec.display_name} workstream",
					objective=f"Perform {spec.display_name} tasks for: {analysis.desired_outcome}",
					specialist_role=role,
					domain_tags=task_domain_tags,
					dependencies=[root_id],
					required_capabilities=spec.capability_requirements,
					tool_permissions=perms,
					acceptance_criteria=spec.validation_criteria,
					requires_approval=needs_approval,
					approval_reason=approval_reason,
				)
			)
			parallel_middle_ids.append(tid)

		upstream_for_verify = parallel_middle_ids if parallel_middle_ids else [root_id]
		verify_roles = [r for r in roles[1:] if r in ("testing", "code_review", "qa") and r not in middle_roles]
		if not verify_roles:
			verify_roles = ["qa"]

		prev_verify_ids = upstream_for_verify
		next_idx = len(tasks) + 1
		for role in verify_roles:
			spec = self.catalog.get_specialist(role)
			tid = f"task_{next_idx}_{role}"
			next_idx += 1
			tasks.append(
				TaskNode(
					task_id=tid,
					title=f"Verify & review ({spec.display_name})",
					objective=f"Verify outputs against acceptance criteria using {spec.display_name}.",
					specialist_role=role,
					dependencies=list(prev_verify_ids),
					required_capabilities=spec.capability_requirements,
					tool_permissions=spec.tool_permissions,
					acceptance_criteria=analysis.acceptance_criteria,
					requires_approval=False,
				)
			)
			prev_verify_ids = [tid]

		return tasks
