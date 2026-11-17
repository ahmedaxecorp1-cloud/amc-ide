"""Specialist blueprint catalog, 6-stage validator, and truthful Phase 3/4 execution contracts."""

from __future__ import annotations

import re
from typing import Protocol

from ..model_gateway.schemas import ModelDescriptor
from ..security.policy import PromptInjectionGuard, WorkspacePermissionGuard
from .schemas import (
	AgentSpecification,
	AgentValidationResult,
	SpecialistCapabilityRequirements,
	SpecialistRole,
	TaskAssignmentInput,
	TaskExecutionOutput,
	ToolPermissionScope,
)

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
_HARDCODED_VENDOR_PATTERNS = (
	re.compile(r"\bgpt-\d", re.IGNORECASE),
	re.compile(r"\bo[134]-", re.IGNORECASE),
	re.compile(r"\bclaude-", re.IGNORECASE),
	re.compile(r"\bgemini-", re.IGNORECASE),
	re.compile(r"\bopenai\b", re.IGNORECASE),
	re.compile(r"\banthropic\b", re.IGNORECASE),
)

_EXECUTABLE_CODE_PATTERNS = (
	re.compile(r"\bimport\s+(?:os|sys|subprocess|socket|shutil|ctypes)\b"),
	re.compile(r"\b(?:__import__|exec|eval|compile)\s*\("),
	re.compile(r"\b(?:os\.system|subprocess\.Popen|subprocess\.run)\s*\("),
)

DEFAULT_ALLOWED_TOOLS: frozenset[str] = frozenset(
	{
		"read_file",
		"search_workspace",
		"list_directory",
		"get_diagnostics",
		"propose_edit",
		"create_file",
		"apply_patch",
		"preview_diff",
		"restore_checkpoint",
		"run_tests",
		"discover_tests",
		"run_typecheck_lint",
		"run_playwright_test",
		"run_terminal",
		"git_status",
		"git_diff",
		"git_worktree_create",
		"git_worktree_merge",
		"git_worktree_cleanup",
		"search_symbols",
		"find_definitions_references",
		"generate_image",
	}
)

PRIVILEGED_MUTATION_TOOLS: frozenset[str] = frozenset(
	{
		"propose_edit",
		"create_file",
		"apply_patch",
		"restore_checkpoint",
		"run_tests",
		"run_playwright_test",
		"run_terminal",
		"git_worktree_create",
		"git_worktree_merge",
	}
)


class AgentValidationError(ValueError):
	"""Raised when a specialist specification fails governance validation."""


class DuplicateAgentError(ValueError):
	"""Raised when registering a conflicting specification for an existing (slug, version)."""


class ISpecialistExecutor(Protocol):
	"""Execution contract implemented by SharedSpecialistRuntime, contract bridge, and test mocks."""

	async def execute_task(self, assignment: TaskAssignmentInput) -> TaskExecutionOutput:
		"""Execute or stage a task assignment."""


class Phase3ContractSpecialistExecutor:
	"""Truthful contract executor preparing validated task assignments when running without live model execution."""

	async def execute_task(self, assignment: TaskAssignmentInput) -> TaskExecutionOutput:
		spec = assignment.specialist_spec
		return TaskExecutionOutput(
			task_id=assignment.task_id,
			agent_id=spec.agent_id,
			specialist_slug=spec.slug,
			agent_version=spec.version,
			agent_source=assignment.agent_source,
			role=spec.role,
			selected_model_id=assignment.selected_model_id,
			status="awaiting_specialist_runtime",
			execution_mode="contract_staging",
			summary=(
				f"Prepared task '{assignment.title}' for {assignment.agent_source} specialist "
				f"'{spec.display_name}' v{spec.version} (routed to {assignment.provider_id}/{assignment.selected_model_id}). "
				"Autonomous workspace tool execution awaits Phase 5 runtime activation."
			),
			artifacts=[],
			verification_passed=True,
			runtime_implemented=False,
			is_mock_execution=False,
		)


def validate_agent_specification(
	spec: AgentSpecification,
	*,
	allowed_session_tools: frozenset[str] = DEFAULT_ALLOWED_TOOLS,
	provider_models: list[ModelDescriptor] | None = None,
	parent_permissions: ToolPermissionScope | None = None,
) -> AgentValidationResult:
	"""Validate a specialist specification across 6 security and governance gates."""
	errors: list[str] = []

	# Gate 1: Structural & SemVer checks
	if not spec.slug or not re.fullmatch(r"[a-z0-9_]{2,64}", spec.slug):
		errors.append(
			f"Invalid specialist slug '{spec.slug}': must be 2..64 lowercase alphanumeric/underscore chars."
		)
	if not _SEMVER_RE.fullmatch(spec.version):
		errors.append(f"Invalid SemVer version '{spec.version}'.")
	if spec.input_schema.get("type") != "object" or spec.output_schema.get("type") != "object":
		errors.append("Specialist input_schema and output_schema must have root type 'object'.")
	if (
		spec.timeout_sec <= 0
		or spec.max_turns <= 0
		or spec.max_tokens_budget <= 0
		or spec.max_cost_usd_budget <= 0
	):
		errors.append(
			"Execution budgets (timeout_sec, max_turns, max_tokens_budget, max_cost_usd_budget) must be positive."
		)

	# Gate 2: Provider-Independence check
	combined_text = (
		f"{spec.slug} {spec.display_name} {spec.description} "
		f"{spec.system_prompt_template} {' '.join(spec.task_boundaries)}"
	)
	for pattern in _HARDCODED_VENDOR_PATTERNS:
		if pattern.search(combined_text):
			errors.append(
				f"Specialist '{spec.slug}' violates provider-independence by referencing vendor/model pattern '{pattern.pattern}'."
			)
			break

	# Gate 3: No Executable Code Generation check
	for code_pat in _EXECUTABLE_CODE_PATTERNS:
		if code_pat.search(combined_text):
			errors.append(
				f"Specialist '{spec.slug}' contains forbidden executable code pattern '{code_pat.pattern}'."
			)
			break

	# Gate 4: Privilege Attenuation & Workspace Boundary check
	unknown_tools = [t for t in spec.tool_permissions.allowed_tools if t not in allowed_session_tools]
	if unknown_tools:
		errors.append(f"Specialist requests unauthorized tools outside session policy: {unknown_tools}.")

	if parent_permissions is not None:
		parent_tools = set(parent_permissions.allowed_tools)
		escalated_tools = [t for t in spec.tool_permissions.allowed_tools if t not in parent_tools]
		if escalated_tools:
			errors.append(
				f"Privilege escalation blocked: specialist requests tools {escalated_tools} not granted to parent scope."
			)
		if spec.tool_permissions.allow_terminal and not parent_permissions.allow_terminal:
			errors.append("Privilege escalation blocked: specialist enables terminal access denied by parent scope.")
		if spec.tool_permissions.allow_network and not parent_permissions.allow_network:
			errors.append("Privilege escalation blocked: specialist enables network access denied by parent scope.")

	if (spec.tool_permissions.allow_terminal or "run_terminal" in spec.tool_permissions.allowed_tools) and not spec.tool_permissions.requires_explicit_approval:
		errors.append("Specialists with terminal access must set requires_explicit_approval=True.")

	if spec.tool_permissions.allow_network and not spec.tool_permissions.requires_explicit_approval:
		errors.append("Specialists with network access must set requires_explicit_approval=True.")

	perm_guard = WorkspacePermissionGuard(None)
	for glob in spec.tool_permissions.read_globs + spec.tool_permissions.write_globs:
		if ".." in glob or glob.startswith("/") or glob.startswith("\\"):
			errors.append(f"Specialist filesystem glob '{glob}' attempts path traversal outside workspace.")
			continue
		allowed, reason, _ = perm_guard.check_path(glob, for_write=True)
		if not allowed and reason and "sensitive" in reason.lower():
			errors.append(reason)

	# Gate 5: Prompt Safety & Injection check
	inj_scan = PromptInjectionGuard().scan(combined_text)
	if inj_scan.detected:
		errors.append(
			f"Specialist specification failed PromptInjectionGuard: {', '.join(inj_scan.reasons)}."
		)

	# Gate 6: Active-Provider Feasibility check (when provider models are supplied)
	eligible_ids: list[str] = []
	if provider_models is not None:
		reqs = spec.capability_requirements
		for m in provider_models:
			if reqs.requires_image_generation and m.supports_image_generation is not True:
				continue
			if reqs.requires_tools and m.supports_tools is False:
				continue
			if reqs.requires_structured_output and m.supports_structured_output is False:
				continue
			if reqs.requires_vision and m.supports_vision is False:
				continue
			if reqs.reasoning_tier == "high" and m.supports_reasoning is False:
				continue
			if m.context_window is not None and m.context_window < reqs.min_context_window:
				continue
			eligible_ids.append(m.model_id)
		if not eligible_ids:
			errors.append(
				f"No discovered model in the selected provider satisfies capability requirements for '{spec.slug}'."
			)

	content_hash = spec.compute_content_hash()
	return AgentValidationResult(
		valid=len(errors) == 0,
		errors=errors,
		eligible_model_ids=eligible_ids,
		content_hash=content_hash,
	)


class AgentBlueprintCatalog:
	"""Registry of canonical provider-independent specialist blueprints."""

	def __init__(self) -> None:
		self._specs: dict[SpecialistRole, AgentSpecification] = self._build_builtin_catalog()

	def get_specialist(self, role: SpecialistRole) -> AgentSpecification:
		return self._specs[role]

	def list_specialists(self) -> list[AgentSpecification]:
		return list(self._specs.values())

	def _build_builtin_catalog(self) -> dict[SpecialistRole, AgentSpecification]:
		defs: list[
			tuple[
				SpecialistRole,
				str,
				str,
				list[str],
				SpecialistCapabilityRequirements,
				ToolPermissionScope,
				list[str],
			]
		] = [
			(
				"software_architect",
				"Software Architect",
				"Designs modular system boundaries, interfaces, dependency graphs, and migration plans.",
				["architecture", "design", "dag", "interfaces"],
				SpecialistCapabilityRequirements(reasoning_tier="high", requires_tools=True, requires_structured_output=True, requires_coding=True, min_context_window=64_000),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "list_directory", "get_diagnostics"], write_globs=["docs/**"]),
				["Interfaces and module boundaries documented", "Zero circular dependencies introduced"],
			),
			(
				"backend",
				"Backend Engineer",
				"Implements and refactors server-side APIs, data models, async services, and business logic.",
				["python", "fastapi", "api", "async", "server"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True, min_context_window=64_000),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "list_directory", "propose_edit", "get_diagnostics"], write_globs=["**/*.py", "**/*.ts"]),
				["Type checks pass", "API contracts validated"],
			),
			(
				"frontend",
				"Frontend Engineer",
				"Builds TypeScript workbench components, accessible DOM views, and responsive stylesheets.",
				["typescript", "ui", "dom", "css", "workbench"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True, min_context_window=64_000),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "list_directory", "propose_edit", "get_diagnostics"], write_globs=["src/**/*.ts", "src/**/*.css"]),
				["Layering check passes", "Stylelint and ARIA attributes verified"],
			),
			(
				"database",
				"Database Specialist",
				"Designs relational schemas, indexes, migrations, and async query optimizations.",
				["sqlite", "sql", "sqlalchemy", "schema", "database"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "propose_edit"], write_globs=["**/storage/**", "**/models*.py", "**/*.sql"]),
				["Schema constraints and foreign keys verified"],
			),
			(
				"ui_ux",
				"UI/UX Designer",
				"Audits visual hierarchy, keyboard navigation, theme token compliance, and interaction ergonomics.",
				["ux", "accessibility", "theme", "styling"],
				SpecialistCapabilityRequirements(reasoning_tier="low", requires_vision=False, requires_coding=True, cost_priority="high"),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace"], write_globs=["**/*.css"]),
				["All colors use approved theme tokens"],
			),
			(
				"research",
				"Codebase Researcher",
				"Investigates symbols, call graphs, configuration files, and architecture conventions.",
				["search", "investigation", "context", "analysis"],
				SpecialistCapabilityRequirements(reasoning_tier="low", requires_tools=True, requires_coding=False, latency_priority="high", cost_priority="high"),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "list_directory", "git_status", "git_diff"], write_globs=[]),
				["Relevant file paths and line references cited"],
			),
			(
				"image_generation",
				"Image Generation Specialist",
				"Generates visual assets and icons using verified image-capable models.",
				["image", "icon", "illustration", "media"],
				SpecialistCapabilityRequirements(reasoning_tier="none", requires_image_generation=True, requires_coding=False, min_context_window=4_000),
				ToolPermissionScope(allowed_tools=["generate_image"], write_globs=["resources/**"]),
				["Generated image dimensions and format verified"],
			),
			(
				"qa",
				"Quality Assurance Lead",
				"Evaluates end-to-end acceptance criteria, edge cases, and regression coverage.",
				["qa", "verification", "acceptance", "regression"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "get_diagnostics", "run_tests"], write_globs=[]),
				["All acceptance criteria verified against outputs"],
			),
			(
				"testing",
				"Test Automation Engineer",
				"Authors unit, integration, and end-to-end test suites with deterministic assertions.",
				["pytest", "mocha", "playwright", "testing", "unit_tests"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "propose_edit", "run_tests"], write_globs=["**/test/**", "**/tests/**"]),
				["Tests execute deterministically and pass"],
			),
			(
				"debugging",
				"Debugging Specialist",
				"Isolates root causes of exceptions, race conditions, test failures, and build errors.",
				["debugging", "root_cause", "crash", "fix"],
				SpecialistCapabilityRequirements(reasoning_tier="high", requires_tools=True, requires_coding=True, min_context_window=64_000),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "get_diagnostics", "propose_edit", "run_tests"], write_globs=["**/*.py", "**/*.ts"]),
				["Root cause identified and regression test added"],
			),
			(
				"security",
				"Security Auditor",
				"Reviews trust boundaries, credential handling, IPC validation, and prompt-injection defenses.",
				["security", "audit", "redaction", "sandbox", "permissions"],
				SpecialistCapabilityRequirements(reasoning_tier="high", requires_tools=True, requires_coding=True),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "get_diagnostics"], write_globs=[]),
				["Zero credential leaks or unvalidated inputs"],
			),
			(
				"devops",
				"DevOps & Build Engineer",
				"Manages build scripts, CI pipelines, packaging configurations, and runtime supervision.",
				["build", "ci", "packaging", "devops", "scripts"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "propose_edit", "run_terminal"], write_globs=["build/**", "scripts/**", "**/pyproject.toml"], allow_terminal=True, requires_explicit_approval=True),
				["Build and packaging scripts exit cleanly"],
			),
			(
				"documentation",
				"Technical Writer",
				"Produces accurate architectural reports, API documentation, and developer guides.",
				["docs", "markdown", "documentation", "report"],
				SpecialistCapabilityRequirements(reasoning_tier="low", requires_tools=True, requires_coding=False, cost_priority="high"),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "propose_edit"], write_globs=["docs/**", "**/*.md"]),
				["Documentation matches verified implementation state"],
			),
			(
				"code_review",
				"Code Reviewer",
				"Inspects diffs for correctness, style compliance, disposable lifecycle safety, and regressions.",
				["review", "diff", "lint", "quality"],
				SpecialistCapabilityRequirements(reasoning_tier="medium", requires_tools=True, requires_coding=True),
				ToolPermissionScope(allowed_tools=["read_file", "search_workspace", "git_diff", "get_diagnostics"], write_globs=[]),
				["Zero lint, layering, or resource leak defects"],
			),
		]

		catalog: dict[SpecialistRole, AgentSpecification] = {}
		for role, name, desc, tags, reqs, perms, criteria in defs:
			spec = AgentSpecification(
				agent_id=f"builtin_{role}_v1_0_0",
				slug=role,
				version="1.0.0",
				role=role,
				display_name=name,
				description=desc,
				domain_tags=tags,
				system_prompt_template=(
					f"You are the NEXUS {name} specialist. {desc} "
					"Operate strictly within your assigned workspace scope and tool permissions."
				),
				lifecycle="builtin",
				status="active",
				provenance="builtin_catalog",
				capability_requirements=reqs,
				tool_permissions=perms,
				validation_criteria=criteria,
				runtime_implemented=False,
				execution_mode="model_only_phase4",
			)
			spec.content_hash = spec.compute_content_hash()
			catalog[role] = spec
		return catalog
