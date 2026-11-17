"""Typed Pydantic v2 schemas for Phase 7 Project Intelligence, Hybrid Retrieval, and Persistent Memory."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

IndexLifecycleStatus = Literal["idle", "indexing", "completed", "canceled", "error"]
FileChangeEventType = Literal["create", "modify", "rename", "delete"]
LanguageSupportLevel = Literal["full_ast", "structural_symbols_and_imports", "text_chunk_only"]

MemoryCategory = Literal[
	"architecture",
	"technical_decision",
	"coding_convention",
	"implementation_history",
	"verified_test_outcome",
	"known_issue",
	"task_result",
	"user_preference",
	"specialist_knowledge",
]

MemorySummaryType = Literal["verified_fact", "model_summary", "user_preference"]
MemoryVerificationStatus = Literal["verified", "unverified", "stale", "invalidated"]


def compute_workspace_id(workspace_root: Path | str) -> str:
	"""Return deterministic 32-char hex workspace identifier from canonical POSIX path."""
	resolved = Path(workspace_root).resolve().as_posix().lower()
	return f"ws_{hashlib.sha256(resolved.encode('utf-8')).hexdigest()[:28]}"


class FileChangeEvent(BaseModel):
	"""Incremental file create, modify, rename, or delete notification."""

	event_type: FileChangeEventType
	rel_path: str
	previous_rel_path: str | None = None


class WorkspaceIndexStatus(BaseModel):
	"""Current status and metrics for an indexed workspace folder."""

	workspace_id: str
	workspace_root: str
	index_version: int = 1
	status: IndexLifecycleStatus = "idle"
	total_files: int = 0
	total_chunks: int = 0
	total_symbols: int = 0
	git_head_sha: str | None = None
	last_indexed_at: int | None = None
	last_duration_ms: int = 0
	files_added: int = 0
	files_updated: int = 0
	files_removed: int = 0
	files_unchanged: int = 0
	stale_memories_invalidated: int = 0


class IndexedSymbolItem(BaseModel):
	"""Indexed code symbol (class, function, method, interface, type, enum, const)."""

	name: str
	qualified_name: str
	kind: str
	rel_path: str
	line: int
	end_line: int
	signature: str
	docstring: str | None = None


class FileDependencyEdge(BaseModel):
	"""Import/dependency relationship extracted from a source file."""

	source_path: str
	imported_module: str
	resolved_target_path: str | None = None
	import_kind: str = "import"


class RetrievedChunk(BaseModel):
	"""Ranked code or documentation chunk returned by HybridContextRetriever."""

	chunk_id: str
	rel_path: str
	start_line: int
	end_line: int
	symbol_context: str | None = None
	content: str
	token_estimate: int
	score: float
	provenance: str  # e.g. "explicit_attachment", "symbol_match", "fts5_bm25", "dependency_expansion"


class MemoryRecord(BaseModel):
	"""Structured, workspace-scoped persistent project memory item."""

	memory_id: str
	workspace_id: str
	workspace_root: str
	category: MemoryCategory
	title: str
	content: str
	summary_type: MemorySummaryType = "verified_fact"
	confidence: float = Field(default=1.0, ge=0.0, le=1.0)
	verification_status: MemoryVerificationStatus = "verified"
	source_provenance: str
	related_files: list[str] = Field(default_factory=list)
	source_file_hashes: dict[str, str] = Field(default_factory=dict)
	invalidation_reason: str | None = None
	expires_at: int | None = None
	created_at: int
	updated_at: int


class CreateMemoryRequest(BaseModel):
	"""Payload for creating or upserting a persistent project memory."""

	workspace_root: str
	category: MemoryCategory = "architecture"
	title: str
	content: str
	summary_type: MemorySummaryType = "verified_fact"
	confidence: float = Field(default=1.0, ge=0.0, le=1.0)
	verification_status: MemoryVerificationStatus = "verified"
	source_provenance: str = "user"
	related_files: list[str] = Field(default_factory=list)
	expires_at: int | None = None


class UpdateMemoryRequest(BaseModel):
	"""Payload for updating or invalidating an existing project memory."""

	title: str | None = None
	content: str | None = None
	verification_status: MemoryVerificationStatus | None = None
	invalidation_reason: str | None = None
	related_files: list[str] | None = None


class HybridRetrievalResult(BaseModel):
	"""Bounded, deduplicated, provenance-tagged retrieval bundle."""

	workspace_id: str
	workspace_root: str
	query: str
	chunks: list[RetrievedChunk] = Field(default_factory=list)
	symbols: list[IndexedSymbolItem] = Field(default_factory=list)
	dependencies: list[FileDependencyEdge] = Field(default_factory=list)
	verified_memories: list[MemoryRecord] = Field(default_factory=list)
	stale_memories: list[MemoryRecord] = Field(default_factory=list)
	total_tokens_estimated: int = 0
	retrieval_latency_ms: float = 0.0
	formatted_context: str = ""


class IndexBenchmarkMetrics(BaseModel):
	"""Measured performance benchmark results for indexing, retrieval, and memory footprint."""

	workspace_root: str
	file_count: int
	chunk_count: int
	symbol_count: int
	initial_index_ms: float
	incremental_noop_ms: float
	incremental_single_file_ms: float
	retrieval_latency_ms: float
	rss_memory_delta_kb: float
	sqlite_db_size_bytes: int
	raw_repo_tokens_estimate: int
	assembled_context_tokens: int
	token_reduction_ratio: float
	extra: dict[str, Any] = Field(default_factory=dict)
