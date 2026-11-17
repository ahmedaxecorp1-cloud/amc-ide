"""Hybrid SQLite FTS5 + Symbol + Dependency + Memory Context Retriever and Benchmark Suite."""

from __future__ import annotations

import re
import time
import tracemalloc
from pathlib import Path

from sqlalchemy import func, select, text

from ..security.policy import PromptInjectionGuard, WorkspacePermissionGuard
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager
from ..storage.models import (
	IndexedChunkRow,
	IndexedDependencyRow,
	IndexedSymbolRow,
)
from .indexer import ProjectIndexingEngine
from .memory import PersistentMemoryManager
from .schemas import (
	FileChangeEvent,
	FileDependencyEdge,
	HybridRetrievalResult,
	IndexBenchmarkMetrics,
	IndexedSymbolItem,
	RetrievedChunk,
	compute_workspace_id,
)

_STOPWORDS: frozenset[str] = frozenset(
	{
		"the",
		"and",
		"for",
		"with",
		"that",
		"this",
		"from",
		"into",
		"how",
		"what",
		"where",
		"when",
		"why",
		"can",
		"you",
		"please",
		"update",
		"add",
		"create",
		"implement",
		"fix",
		"run",
		"test",
		"tests",
		"file",
		"files",
		"project",
		"code",
	}
)

_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,63}")
_PATH_TOKEN_RE = re.compile(r"[A-Za-z0-9_./\\-]+\.[A-Za-z0-9]{1,8}")


class HybridContextRetriever:
	"""Retrieves, ranks, deduplicates, and assembles token-budgeted project context and memories."""

	def __init__(
		self,
		db: DatabaseManager,
		indexer: ProjectIndexingEngine | None = None,
		memory_manager: PersistentMemoryManager | None = None,
	) -> None:
		self.db = db
		self.memory_manager = memory_manager or PersistentMemoryManager(db)
		self.indexer = indexer or ProjectIndexingEngine(db, self.memory_manager)
		self.injection_guard = PromptInjectionGuard()

	async def retrieve(
		self,
		workspace_root: Path | str,
		query: str,
		*,
		explicit_paths: list[str] | None = None,
		max_tokens_budget: int = 1_600,
		max_chunks: int = 8,
		auto_index: bool = True,
	) -> HybridRetrievalResult:
		t0 = time.perf_counter()
		root_path = Path(workspace_root).resolve()
		workspace_id = compute_workspace_id(root_path)
		guard = WorkspacePermissionGuard(root_path)

		if auto_index and root_path.is_dir():
			status = await self.indexer.get_status(root_path)
			if status.status == "idle" or status.total_files == 0:
				await self.indexer.index_workspace(root_path, incremental=True)
			else:
				await self.memory_manager.validate_workspace_memories(root_path)

		keywords = self._extract_query_terms(query)
		path_mentions = self._extract_path_mentions(query, explicit_paths)

		candidate_chunks: dict[str, RetrievedChunk] = {}
		matched_symbols: list[IndexedSymbolItem] = []
		matched_deps: list[FileDependencyEdge] = []
		matched_files: set[str] = set()

		async with self.db.session_factory() as session:
			# 1. Explicit file attachments & path mentions (Highest rank: 100.0)
			for rel_cand in path_mentions:
				ok, _, _ = guard.check_path(rel_cand, for_write=False)
				if not ok:
					continue
				rows = (
					await session.execute(
						select(IndexedChunkRow)
						.where(
							IndexedChunkRow.workspace_id == workspace_id,
							IndexedChunkRow.rel_path == rel_cand,
						)
						.order_by(IndexedChunkRow.chunk_index.asc())
						.limit(2)
					)
				).scalars().all()
				for r in rows:
					matched_files.add(r.rel_path)
					candidate_chunks[r.chunk_id] = RetrievedChunk(
						chunk_id=r.chunk_id,
						rel_path=r.rel_path,
						start_line=r.start_line,
						end_line=r.end_line,
						symbol_context=r.symbol_context,
						content=r.content,
						token_estimate=r.token_estimate,
						score=100.0 - (r.chunk_index * 2.0),
						provenance="explicit_attachment",
					)

			# 2. Symbol-aware retrieval (High rank: 85.0)
			if keywords:
				sym_rows = (
					await session.execute(
						select(IndexedSymbolRow).where(IndexedSymbolRow.workspace_id == workspace_id)
					)
				).scalars().all()
				for sr in sym_rows:
					sym_lower = sr.name.lower()
					q_lower = sr.qualified_name.lower()
					if any(kw == sym_lower or kw in q_lower for kw in keywords):
						ok, _, _ = guard.check_path(sr.rel_path, for_write=False)
						if not ok:
							continue
						matched_symbols.append(
							IndexedSymbolItem(
								name=sr.name,
								qualified_name=sr.qualified_name,
								kind=sr.kind,
								rel_path=sr.rel_path,
								line=sr.line,
								end_line=sr.end_line,
								signature=sr.signature,
								docstring=sr.docstring,
							)
						)
						matched_files.add(sr.rel_path)
						# Pull the chunk covering this symbol
						ch_rows = (
							await session.execute(
								select(IndexedChunkRow).where(
									IndexedChunkRow.workspace_id == workspace_id,
									IndexedChunkRow.rel_path == sr.rel_path,
									IndexedChunkRow.start_line <= sr.line,
									IndexedChunkRow.end_line >= sr.line,
								)
							)
						).scalars().all()
						for cr in ch_rows:
							existing = candidate_chunks.get(cr.chunk_id)
							if existing is None or existing.score < 85.0:
								candidate_chunks[cr.chunk_id] = RetrievedChunk(
									chunk_id=cr.chunk_id,
									rel_path=cr.rel_path,
									start_line=cr.start_line,
									end_line=cr.end_line,
									symbol_context=cr.symbol_context,
									content=cr.content,
									token_estimate=cr.token_estimate,
									score=85.0,
									provenance=f"symbol_match:{sr.qualified_name}",
								)

			# 3. SQLite FTS5 BM25 keyword retrieval (Medium-High rank: 70.0 + bm25 boost)
			if keywords:
				fts_expr = " OR ".join(f'"{kw}"' for kw in keywords[:10])
				try:
					fts_rows = (
						await session.execute(
							text(
								"SELECT chunk_id, bm25(indexed_chunks_fts) AS rank_score "
								"FROM indexed_chunks_fts "
								"WHERE workspace_id = :wid AND indexed_chunks_fts MATCH :q "
								"ORDER BY rank_score ASC LIMIT 12"
							),
							{"wid": workspace_id, "q": fts_expr},
						)
					).all()
				except Exception:
					fts_rows = []

				for idx_pos, (cid, _bm25_raw) in enumerate(fts_rows):
					if cid in candidate_chunks:
						candidate_chunks[cid].score += 8.0
						continue
					cr = (
						await session.execute(
							select(IndexedChunkRow).where(IndexedChunkRow.chunk_id == str(cid))
						)
					).scalar_one_or_none()
					if cr is None:
						continue
					ok, _, _ = guard.check_path(cr.rel_path, for_write=False)
					if not ok:
						continue
					matched_files.add(cr.rel_path)
					candidate_chunks[cr.chunk_id] = RetrievedChunk(
						chunk_id=cr.chunk_id,
						rel_path=cr.rel_path,
						start_line=cr.start_line,
						end_line=cr.end_line,
						symbol_context=cr.symbol_context,
						content=cr.content,
						token_estimate=cr.token_estimate,
						score=max(40.0, 72.0 - idx_pos * 3.0),
						provenance="fts5_bm25",
					)

			# 4. Dependency-aware context expansion (Medium rank: 50.0)
			if matched_files:
				dep_rows = (
					await session.execute(
						select(IndexedDependencyRow).where(
							IndexedDependencyRow.workspace_id == workspace_id,
							(
								IndexedDependencyRow.source_path.in_(matched_files)
								| IndexedDependencyRow.resolved_target_path.in_(matched_files)
							),
						)
					)
				).scalars().all()

				neighbor_paths: set[str] = set()
				for dr in dep_rows:
					matched_deps.append(
						FileDependencyEdge(
							source_path=dr.source_path,
							imported_module=dr.imported_module,
							resolved_target_path=dr.resolved_target_path,
							import_kind=dr.import_kind,
						)
					)
					if dr.resolved_target_path and dr.resolved_target_path not in matched_files:
						neighbor_paths.add(dr.resolved_target_path)
					if dr.source_path not in matched_files:
						neighbor_paths.add(dr.source_path)

				for np in sorted(neighbor_paths)[:3]:
					ok, _, _ = guard.check_path(np, for_write=False)
					if not ok:
						continue
					first_chunk = (
						await session.execute(
							select(IndexedChunkRow)
							.where(
								IndexedChunkRow.workspace_id == workspace_id,
								IndexedChunkRow.rel_path == np,
								IndexedChunkRow.chunk_index == 0,
							)
						)
					).scalar_one_or_none()
					if first_chunk is not None and first_chunk.chunk_id not in candidate_chunks:
						candidate_chunks[first_chunk.chunk_id] = RetrievedChunk(
							chunk_id=first_chunk.chunk_id,
							rel_path=first_chunk.rel_path,
							start_line=first_chunk.start_line,
							end_line=first_chunk.end_line,
							symbol_context=first_chunk.symbol_context,
							content=first_chunk.content,
							token_estimate=first_chunk.token_estimate,
							score=50.0,
							provenance="dependency_expansion",
						)

			# 5. Fallback overview chunk if query is broad (e.g. architecture question) and no specific keyword hit
			if not candidate_chunks:
				top_chunks = (
					await session.execute(
						select(IndexedChunkRow)
						.where(
							IndexedChunkRow.workspace_id == workspace_id,
							IndexedChunkRow.chunk_index == 0,
						)
						.order_by(IndexedChunkRow.rel_path.asc())
						.limit(4)
					)
				).scalars().all()
				for idx_c, tc in enumerate(top_chunks):
					ok, _, _ = guard.check_path(tc.rel_path, for_write=False)
					if not ok:
						continue
					candidate_chunks[tc.chunk_id] = RetrievedChunk(
						chunk_id=tc.chunk_id,
						rel_path=tc.rel_path,
						start_line=tc.start_line,
						end_line=tc.end_line,
						symbol_context=tc.symbol_context,
						content=tc.content,
						token_estimate=tc.token_estimate,
						score=35.0 - idx_c,
						provenance="workspace_overview",
					)

		# 6. Retrieve scoped project memories (separating verified/active from stale)
		all_memories = await self.memory_manager.list_memories(root_path, include_stale=True)
		verified_memories = [
			m for m in all_memories if m.verification_status in ("verified", "unverified")
		]
		stale_memories = [m for m in all_memories if m.verification_status == "stale"]

		# 7. Deduplicate by content hash and enforce token budget
		ranked_all = sorted(candidate_chunks.values(), key=lambda c: c.score, reverse=True)
		selected_chunks: list[RetrievedChunk] = []
		seen_hashes: set[str] = set()
		used_tokens = 0

		# Reserve up to 25% of token budget for verified project memories
		memory_sections: list[str] = []
		for mem in verified_memories[:5]:
			mem_text = (
				f"[{mem.category} | {mem.summary_type} | provenance={mem.source_provenance}] "
				f"{mem.title}: {mem.content}"
			)
			mem_tok = max(1, len(mem_text) // 4)
			if used_tokens + mem_tok <= max(200, max_tokens_budget // 3):
				wrapped_mem, _ = self.injection_guard.wrap_untrusted_context(
					f"memory:{mem.memory_id}", mem_text
				)
				memory_sections.append(wrapped_mem)
				used_tokens += mem_tok

		if stale_memories:
			for sm in stale_memories[:3]:
				memory_sections.append(
					f"[STALE_MEMORY_WARNING id={sm.memory_id} title='{sm.title}' "
					f"reason='{sm.invalidation_reason or 'source changed'}' — DO NOT treat as current truth]"
				)

		chunk_sections: list[str] = []
		for ch in ranked_all:
			if len(selected_chunks) >= max_chunks:
				break
			ch_hash = f"{ch.rel_path}:{ch.start_line}:{ch.end_line}"
			if ch_hash in seen_hashes:
				continue
			if used_tokens + ch.token_estimate > max_tokens_budget and selected_chunks:
				continue
			seen_hashes.add(ch_hash)
			selected_chunks.append(ch)
			used_tokens += ch.token_estimate
			wrapped_chunk, _ = self.injection_guard.wrap_untrusted_context(
				f"{ch.rel_path}:{ch.start_line}-{ch.end_line} ({ch.provenance})",
				ch.content,
			)
			chunk_sections.append(wrapped_chunk)

		formatted_parts = memory_sections + chunk_sections
		formatted_context = default_redactor.redact("\n\n".join(formatted_parts))
		latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

		return HybridRetrievalResult(
			workspace_id=workspace_id,
			workspace_root=root_path.as_posix(),
			query=query,
			chunks=selected_chunks,
			symbols=matched_symbols[:20],
			dependencies=matched_deps[:20],
			verified_memories=verified_memories[:10],
			stale_memories=stale_memories[:10],
			total_tokens_estimated=used_tokens,
			retrieval_latency_ms=latency_ms,
			formatted_context=formatted_context,
		)

	@staticmethod
	def _extract_query_terms(query: str) -> list[str]:
		terms: list[str] = []
		for m in _WORD_RE.findall(query):
			low = m.lower()
			if len(low) >= 2 and low not in _STOPWORDS and low not in terms:
				terms.append(low)
		return terms

	@staticmethod
	def _extract_path_mentions(query: str, explicit_paths: list[str] | None) -> list[str]:
		paths: list[str] = []
		for p in explicit_paths or []:
			cleaned = p.strip().replace("\\", "/").lstrip("./")
			if cleaned and cleaned not in paths:
				paths.append(cleaned)
		for m in _PATH_TOKEN_RE.findall(query):
			cleaned = m.strip().replace("\\", "/").lstrip("./")
			if cleaned and cleaned not in paths:
				paths.append(cleaned)
		return paths


async def run_intelligence_benchmark(
	db: DatabaseManager,
	workspace_root: Path | str,
	*,
	sample_query: str = "architecture symbols and dependencies",
	max_tokens_budget: int = 1_200,
) -> IndexBenchmarkMetrics:
	"""Execute measurable performance benchmarks for indexing, incremental updates, retrieval, and memory."""
	root_path = Path(workspace_root).resolve()
	memory_mgr = PersistentMemoryManager(db)
	indexer = ProjectIndexingEngine(db, memory_mgr)
	retriever = HybridContextRetriever(db, indexer, memory_mgr)

	tracemalloc.start()
	snap_before = tracemalloc.take_snapshot()

	# 1. Full initial index
	t_init0 = time.perf_counter()
	init_status = await indexer.index_workspace(root_path, incremental=False)
	initial_index_ms = round((time.perf_counter() - t_init0) * 1000.0, 3)

	# 2. Incremental no-op index (all hashes match)
	t_noop0 = time.perf_counter()
	await indexer.index_workspace(root_path, incremental=True)
	incremental_noop_ms = round((time.perf_counter() - t_noop0) * 1000.0, 3)

	# 3. Incremental single-file event
	first_rel: str | None = None
	async with db.session_factory() as session:
		first_chunk = (
			await session.execute(
				select(IndexedChunkRow.rel_path)
				.where(IndexedChunkRow.workspace_id == init_status.workspace_id)
				.limit(1)
			)
		).scalar_one_or_none()
		if first_chunk:
			first_rel = str(first_chunk)

	t_single0 = time.perf_counter()
	if first_rel:
		await indexer.apply_file_events(
			root_path,
			[FileChangeEvent(event_type="modify", rel_path=first_rel)],
		)
	incremental_single_file_ms = round((time.perf_counter() - t_single0) * 1000.0, 3)

	# 4. Hybrid retrieval latency & token efficiency
	ret_res = await retriever.retrieve(
		root_path,
		sample_query,
		max_tokens_budget=max_tokens_budget,
		auto_index=False,
	)

	snap_after = tracemalloc.take_snapshot()
	tracemalloc.stop()
	stats = snap_after.compare_to(snap_before, "lineno")
	rss_delta_kb = round(sum(max(0, s.size_diff) for s in stats) / 1024.0, 2)

	async with db.session_factory() as session:
		raw_repo_tokens = int(
			(
				await session.execute(
					select(func.coalesce(func.sum(IndexedChunkRow.token_estimate), 0)).where(
						IndexedChunkRow.workspace_id == init_status.workspace_id
					)
				)
			).scalar_one()
		)

	db_size = db.db_path.stat().st_size if db.db_path.exists() else 0
	reduction = (
		round(1.0 - (ret_res.total_tokens_estimated / max(1, raw_repo_tokens)), 4)
		if raw_repo_tokens > ret_res.total_tokens_estimated
		else 0.0
	)

	return IndexBenchmarkMetrics(
		workspace_root=root_path.as_posix(),
		file_count=init_status.total_files,
		chunk_count=init_status.total_chunks,
		symbol_count=init_status.total_symbols,
		initial_index_ms=initial_index_ms,
		incremental_noop_ms=incremental_noop_ms,
		incremental_single_file_ms=incremental_single_file_ms,
		retrieval_latency_ms=ret_res.retrieval_latency_ms,
		rss_memory_delta_kb=rss_delta_kb,
		sqlite_db_size_bytes=db_size,
		raw_repo_tokens_estimate=raw_repo_tokens,
		assembled_context_tokens=ret_res.total_tokens_estimated,
		token_reduction_ratio=reduction,
	)
