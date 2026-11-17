"""Language-aware symbol, import dependency, and semantic chunk extraction."""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path, PurePosixPath
from typing import Any

from ..security.redactor import default_redactor
from .schemas import FileDependencyEdge, IndexedSymbolItem, LanguageSupportLevel

_TS_SYMBOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
	("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_][A-Za-z0-9_]*)\s*=")),
	("enum", re.compile(r"^\s*(?:export\s+)?(?:const\s+)?enum\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("const", re.compile(r"^\s*export\s+const\s+([A-Za-z_][A-Za-z0-9_]*)\s*[:=]")),
)

_TS_METHOD_RE = re.compile(
	r"^\s+(?:public\s+|private\s+|protected\s+|static\s+|readonly\s+|override\s+|async\s+)*"
	r"([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*(?::\s*[^{]+)?\{"
)
_TS_RESERVED_KEYWORDS = frozenset({"if", "for", "while", "switch", "catch", "constructor", "return"})

_ES_IMPORT_RE = re.compile(
	r"""(?:import|export)\s+(?:type\s+)?(?:[\s\S]*?\s+from\s+)?['"]([^'"]+)['"]""",
	re.MULTILINE,
)
_CJS_REQUIRE_RE = re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)""")


def classify_language(rel_path: str) -> tuple[str, LanguageSupportLevel]:
	"""Classify file language and honest semantic support level."""
	suffix = Path(rel_path).suffix.lower()
	if suffix == ".py":
		return "python", "full_ast"
	if suffix in (".ts", ".tsx"):
		return "typescript", "structural_symbols_and_imports"
	if suffix in (".js", ".mjs", ".cjs", ".jsx"):
		return "javascript", "structural_symbols_and_imports"
	if suffix == ".md":
		return "markdown", "text_chunk_only"
	if suffix == ".json":
		return "json", "text_chunk_only"
	if suffix == ".css":
		return "css", "text_chunk_only"
	if suffix in (".html", ".htm"):
		return "html", "text_chunk_only"
	if suffix in (".toml", ".yaml", ".yml"):
		return "config", "text_chunk_only"
	return "other", "text_chunk_only"


class WorkspaceCodeIntelligence:
	"""Extracts symbols, import dependencies, and symbol-bounded code chunks."""

	def analyze_file(
		self,
		workspace_root: Path,
		rel_path: str,
		source_text: str,
		known_rel_paths: set[str] | None = None,
	) -> tuple[list[IndexedSymbolItem], list[FileDependencyEdge], list[dict[str, Any]]]:
		language, _level = classify_language(rel_path)
		if language == "python":
			symbols, deps = self._analyze_python(
				workspace_root, rel_path, source_text, known_rel_paths
			)
		elif language in ("typescript", "javascript"):
			symbols, deps = self._analyze_ts_js(
				workspace_root, rel_path, source_text, known_rel_paths
			)
		else:
			symbols, deps = [], []

		chunks = self._build_chunks(rel_path, source_text, symbols)
		return symbols, deps, chunks

	def _analyze_python(
		self,
		workspace_root: Path,
		rel_path: str,
		source_text: str,
		known_rel_paths: set[str] | None,
	) -> tuple[list[IndexedSymbolItem], list[FileDependencyEdge]]:
		try:
			tree = ast.parse(source_text, filename=rel_path)
		except SyntaxError:
			return [], []

		symbols: list[IndexedSymbolItem] = []
		deps: list[FileDependencyEdge] = []

		for node in tree.body:
			if isinstance(node, ast.ClassDef):
				doc = ast.get_docstring(node)
				end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
				symbols.append(
					IndexedSymbolItem(
						name=node.name,
						qualified_name=node.name,
						kind="class",
						rel_path=rel_path,
						line=node.lineno,
						end_line=end_ln,
						signature=f"class {node.name}",
						docstring=default_redactor.redact(doc[:300]) if doc else None,
					)
				)
				for item in node.body:
					if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
						args = [a.arg for a in item.args.args]
						m_doc = ast.get_docstring(item)
						m_end = getattr(item, "end_lineno", item.lineno) or item.lineno
						symbols.append(
							IndexedSymbolItem(
								name=item.name,
								qualified_name=f"{node.name}.{item.name}",
								kind="method",
								rel_path=rel_path,
								line=item.lineno,
								end_line=m_end,
								signature=f"def {item.name}({', '.join(args)})",
								docstring=default_redactor.redact(m_doc[:240]) if m_doc else None,
							)
						)
			elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
				args = [a.arg for a in node.args.args]
				f_doc = ast.get_docstring(node)
				f_end = getattr(node, "end_lineno", node.lineno) or node.lineno
				symbols.append(
					IndexedSymbolItem(
						name=node.name,
						qualified_name=node.name,
						kind="function",
						rel_path=rel_path,
						line=node.lineno,
						end_line=f_end,
						signature=f"def {node.name}({', '.join(args)})",
						docstring=default_redactor.redact(f_doc[:300]) if f_doc else None,
					)
				)

		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				for alias in node.names:
					resolved = self._resolve_python_import(
						workspace_root, rel_path, alias.name, 0, known_rel_paths
					)
					deps.append(
						FileDependencyEdge(
							source_path=rel_path,
							imported_module=alias.name,
							resolved_target_path=resolved,
							import_kind="python_import",
						)
					)
			elif isinstance(node, ast.ImportFrom):
				mod = node.module or ""
				level = node.level or 0
				resolved = self._resolve_python_import(
					workspace_root, rel_path, mod, level, known_rel_paths
				)
				if resolved is None and node.names:
					for alias in node.names:
						sub_mod = f"{mod}.{alias.name}" if mod else alias.name
						sub_resolved = self._resolve_python_import(
							workspace_root, rel_path, sub_mod, level, known_rel_paths
						)
						if sub_resolved:
							resolved = sub_resolved
							break
				label = ("." * level) + mod if level else mod
				deps.append(
					FileDependencyEdge(
						source_path=rel_path,
						imported_module=label or ".",
						resolved_target_path=resolved,
						import_kind="python_import",
					)
				)

		return symbols, deps

	def _resolve_python_import(
		self,
		workspace_root: Path,
		source_rel_path: str,
		module_name: str,
		level: int,
		known_rel_paths: set[str] | None,
	) -> str | None:
		source_dir = PurePosixPath(source_rel_path).parent
		if level > 0:
			base_dir = source_dir
			for _ in range(level - 1):
				base_dir = base_dir.parent
			mod_parts = [p for p in module_name.split(".") if p]
			cand_rel = base_dir.joinpath(*mod_parts) if mod_parts else base_dir
			candidates = [
				f"{cand_rel.as_posix()}.py",
				f"{cand_rel.as_posix()}/__init__.py",
			]
		else:
			mod_Slash = module_name.replace(".", "/")
			candidates = [
				f"{mod_Slash}.py",
				f"{mod_Slash}/__init__.py",
				f"src/{mod_Slash}.py",
				f"src/{mod_Slash}/__init__.py",
			]
			if source_dir.as_posix() != ".":
				candidates.insert(0, f"{source_dir.as_posix()}/{mod_Slash}.py")

		for cand in candidates:
			norm = cand.lstrip("./")
			if known_rel_paths is not None:
				if norm in known_rel_paths:
					return norm
			elif (workspace_root / norm).is_file():
				return norm
		return None

	def _analyze_ts_js(
		self,
		workspace_root: Path,
		rel_path: str,
		source_text: str,
		known_rel_paths: set[str] | None,
	) -> tuple[list[IndexedSymbolItem], list[FileDependencyEdge]]:
		lines = source_text.splitlines()
		symbols: list[IndexedSymbolItem] = []
		current_class: str | None = None

		for line_no, line in enumerate(lines, start=1):
			matched_top = False
			for kind, pat in _TS_SYMBOL_PATTERNS:
				m = pat.match(line)
				if m:
					sym_name = m.group(1)
					if kind == "class":
						current_class = sym_name
					symbols.append(
						IndexedSymbolItem(
							name=sym_name,
							qualified_name=sym_name,
							kind=kind,
							rel_path=rel_path,
							line=line_no,
							end_line=min( len(lines), line_no + 25),
							signature=default_redactor.redact(line.strip()[:160]),
						)
					)
					matched_top = True
					break
			if not matched_top and current_class:
				m_method = _TS_METHOD_RE.match(line)
				if m_method:
					m_name = m_method.group(1)
					if m_name not in _TS_RESERVED_KEYWORDS:
						symbols.append(
							IndexedSymbolItem(
								name=m_name,
								qualified_name=f"{current_class}.{m_name}",
								kind="method",
								rel_path=rel_path,
								line=line_no,
								end_line=min(len(lines), line_no + 15),
								signature=default_redactor.redact(line.strip()[:160]),
							)
						)

		deps: list[FileDependencyEdge] = []
		seen_specs: set[str] = set()
		for match in _ES_IMPORT_RE.finditer(source_text):
			spec = match.group(1).strip()
			if spec and spec not in seen_specs:
				seen_specs.add(spec)
				resolved = self._resolve_ts_import(workspace_root, rel_path, spec, known_rel_paths)
				deps.append(
					FileDependencyEdge(
						source_path=rel_path,
						imported_module=spec,
						resolved_target_path=resolved,
						import_kind="es_import",
					)
				)
		for match in _CJS_REQUIRE_RE.finditer(source_text):
			spec = match.group(1).strip()
			if spec and spec not in seen_specs:
				seen_specs.add(spec)
				resolved = self._resolve_ts_import(workspace_root, rel_path, spec, known_rel_paths)
				deps.append(
					FileDependencyEdge(
						source_path=rel_path,
						imported_module=spec,
						resolved_target_path=resolved,
						import_kind="commonjs_require",
					)
				)

		return symbols, deps

	def _resolve_ts_import(
		self,
		workspace_root: Path,
		source_rel_path: str,
		specifier: str,
		known_rel_paths: set[str] | None,
	) -> str | None:
		if not specifier.startswith("."):
			return None
		source_dir = PurePosixPath(source_rel_path).parent
		raw_target = (source_dir / specifier).as_posix()
		# Normalize './' and '../' segments safely
		parts: list[str] = []
		for part in raw_target.split("/"):
			if not part or part == ".":
				continue
			if part == "..":
				if parts:
					parts.pop()
			else:
				parts.append(part)
		norm_base = "/".join(parts)
		if not norm_base:
			return None

		# Handle TypeScript '.js' import convention (e.g. './foo.js' -> './foo.ts')
		stem_no_js = norm_base[:-3] if norm_base.endswith(".js") else norm_base
		candidates = [
			norm_base,
			f"{stem_no_js}.ts",
			f"{stem_no_js}.tsx",
			f"{stem_no_js}.js",
			f"{stem_no_js}.mjs",
			f"{stem_no_js}/index.ts",
			f"{stem_no_js}/index.js",
		]
		for cand in candidates:
			if known_rel_paths is not None:
				if cand in known_rel_paths:
					return cand
			elif (workspace_root / cand).is_file():
				return cand
		return None

	def _build_chunks(
		self,
		rel_path: str,
		source_text: str,
		symbols: list[IndexedSymbolItem],
		*,
		lines_per_chunk: int = 50,
		overlap_lines: int = 8,
	) -> list[dict[str, Any]]:
		lines = source_text.splitlines()
		if not lines:
			return []

		chunks: list[dict[str, Any]] = []
		step = max(1, lines_per_chunk - overlap_lines)
		chunk_idx = 0

		for start_idx in range(0, len(lines), step):
			end_idx = min(len(lines), start_idx + lines_per_chunk)
			start_line = start_idx + 1
			end_line = end_idx
			snippet = default_redactor.redact("\n".join(lines[start_idx:end_idx]))

			overlapping_syms = [
				s.qualified_name
				for s in symbols
				if not (s.end_line < start_line or s.line > end_line)
			]
			sym_ctx = ", ".join(dict.fromkeys(overlapping_syms)) if overlapping_syms else None
			c_hash = hashlib.sha256(snippet.encode("utf-8", errors="ignore")).hexdigest()
			token_est = max(1, len(snippet) // 4)

			chunks.append(
				{
					"chunk_index": chunk_idx,
					"start_line": start_line,
					"end_line": end_line,
					"symbol_context": sym_ctx,
					"content": snippet,
					"token_estimate": token_est,
					"content_hash": c_hash,
				}
			)
			chunk_idx += 1
			if end_idx >= len(lines):
				break

		return chunks
