"""Phase 5 Autonomous Execution Engine: Typed Tool Registry, Filesystem, Terminal, Git Worktree, Code Intelligence, and Testing."""

from .code_intelligence import CodeIntelligenceEngine
from .engine import ToolExecutionEngine, compute_effective_allowed_tools
from .filesystem import ScopedFilesystemTools
from .git_worktree import ConflictReport, GitWorktreeCoordinator, WorktreeLease
from .registry import ToolRegistry
from .schemas import (
	PatchConflictError,
	TestExecutionSummary,
	ToolCallRequest,
	ToolDefinition,
	ToolExecutionEvidence,
	ToolExecutionStatus,
	ToolPermissionDeniedError,
	ToolRiskLevel,
	ToolSchemaValidationError,
	ToolWorkspaceScope,
)
from .terminal import CommandClassification, CommandSafetyClassifier, ScopedTerminalExecutor, kill_process_tree
from .testing_runner import TestingAndDebuggingRunner

__all__ = [
	"CodeIntelligenceEngine",
	"CommandClassification",
	"CommandSafetyClassifier",
	"ConflictReport",
	"GitWorktreeCoordinator",
	"PatchConflictError",
	"ScopedFilesystemTools",
	"ScopedTerminalExecutor",
	"TestExecutionSummary",
	"TestingAndDebuggingRunner",
	"ToolCallRequest",
	"ToolDefinition",
	"ToolExecutionEngine",
	"ToolExecutionEvidence",
	"ToolExecutionStatus",
	"ToolPermissionDeniedError",
	"ToolRegistry",
	"ToolRiskLevel",
	"ToolSchemaValidationError",
	"ToolWorkspaceScope",
	"WorktreeLease",
	"compute_effective_allowed_tools",
	"kill_process_tree",
]
