"""Agent Registry and Phase 4 Dynamic Agent Factory integration contracts."""

from .contracts import (
	AgentBlueprintCatalog,
	ISpecialistExecutor,
	Phase3ContractSpecialistExecutor,
	validate_agent_specification,
)
from .schemas import (
	AgentLifecycleState,
	AgentSpecification,
	AgentStatus,
	AgentValidationResult,
	SpecialistCapabilityRequirements,
	SpecialistRole,
	TaskAssignmentInput,
	TaskExecutionOutput,
	ToolPermissionScope,
)

__all__ = [
	"AgentBlueprintCatalog",
	"AgentLifecycleState",
	"AgentSpecification",
	"AgentStatus",
	"AgentValidationResult",
	"ISpecialistExecutor",
	"Phase3ContractSpecialistExecutor",
	"SpecialistCapabilityRequirements",
	"SpecialistRole",
	"TaskAssignmentInput",
	"TaskExecutionOutput",
	"ToolPermissionScope",
	"validate_agent_specification",
]
