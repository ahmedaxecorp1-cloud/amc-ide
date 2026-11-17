"""Bounded Code Intelligence: symbol search, definitions/references, and workspace diagnostics."""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
from pathlib import Path
from typing import Any

from ..security.policy import WorkspacePermissionGuard
from ..security.redactor import default_redactor
from .git_worktree import _IGNORED_DIRS

_TS_SYMBOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
	("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("interface", re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("type", re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_][A-Za-z0-9_]*)\s*=")),
	("enum", re.compile(r"^\s*(?:export\s+)?(?:const\s+)?enum\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("function", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)")),
	("const", re.compile(r"^\s*export\s+const\s+([A-Za-z_][A-Za-z0-9_]*)\s*[:=]")),
)


class CodeIntelligenceEngine:
	"""Extracts symbols, definitions, references, and diagnostics within bounded workspace scopes."""

	def search_symbols(
		self,
		workspace_root: Path,
		*,
		query: str = "",
		file_glob: str = "**/*",
		max_results: int = 50,
	) -> dict[str, Any]:
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		q_lower = query.strip().lower()
		symbols: list[dict[str, Any]] = []

		for dirpath, dirnames, filenames in os.walk(resolved_root):
			dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS)
			for fname in sorted(filenames):
				fpath = Path(dirpath) / fname
				if fpath.is_symlink():
					continue
				rel_posix = fpath.resolve().relative_to(resolved_root).as_posix()
				ok, _, _ = guard.check_path(rel_posix, for_write=False)
				if not ok:
					continue
				if file_glob not in ("**/*", "*"):
					norm_glob = file_glob.replace("\\", "/")
					if not (
						fnmatch.fnmatch(rel_posix, norm_glob)
						or (norm_glob.startswith("**/") and fnmatch.fnmatch(rel_posix, norm_glob[3:]))
					):
						continue

				if fname.endswith(".py"):
					for sym in self._extract_python_symbols(fpath, rel_posix):
						if not q_lower or q_lower in sym["name"].lower():
							symbols.append(sym)
							if len(symbols) >= max_results:
								return {"symbols": symbols}
				elif fname.endswith((".ts", ".tsx", ".js", ".mjs")):
					for sym in self._extract_ts_symbols(fpath, rel_posix):
						if not q_lower or q_lower in sym["name"].lower():
							symbols.append(sym)
							if len(symbols) >= max_results:
								return {"symbols": symbols}

		return {"symbols": symbols}

	def find_definitions_references(
		self,
		workspace_root: Path,
		symbol: str,
		*,
		max_results: int = 50,
	) -> dict[str, Any]:
		sym_clean = symbol.strip()
		if not sym_clean:
			return {"symbol": symbol, "definitions": [], "references": []}

		all_syms = self.search_symbols(workspace_root, query=sym_clean, max_results=max_results)["symbols"]
		definitions = [s for s in all_syms if s["name"] == sym_clean]

		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		word_re = re.compile(rf"\b{re.escape(sym_clean)}\b")
		def_locations = {(d["path"], d["line"]) for d in definitions}
		references: list[dict[str, Any]] = []

		for dirpath, dirnames, filenames in os.walk(resolved_root):
			dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS)
			for fname in sorted(filenames):
				if not fname.endswith((".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".md")):
					continue
				fpath = Path(dirpath) / fname
				if fpath.is_symlink():
					continue
				rel_posix = fpath.resolve().relative_to(resolved_root).as_posix()
				ok, _, _ = guard.check_path(rel_posix, for_write=False)
				if not ok:
					continue
				try:
					text = fpath.read_text(encoding="utf-8", errors="ignore")
				except OSError:
					continue
				for line_no, line in enumerate(text.splitlines(), start=1):
					if (rel_posix, line_no) in def_locations:
						continue
					if word_re.search(line):
						references.append(
							{
								"path": rel_posix,
								"line": line_no,
								"snippet": default_redactor.redact(line.strip()[:200]),
							}
						)
						if len(references) >= max_results:
							return {
								"symbol": sym_clean,
								"definitions": definitions,
								"references": references,
							}

		return {
			"symbol": sym_clean,
			"definitions": definitions,
			"references": references,
		}

	def get_diagnostics(
		self,
		workspace_root: Path,
		*,
		paths: list[str] | None = None,
	) -> dict[str, Any]:
		"""Collect syntax and structural diagnostics for workspace files."""
		resolved_root = workspace_root.resolve()
		guard = WorkspacePermissionGuard(resolved_root)
		diagnostics: list[dict[str, Any]] = []

		candidate_files: list[tuple[Path, str]] = []
		if paths:
			for p in paths:
				ok, _, _ = guard.check_path(p, for_write=False)
				if not ok:
					continue
				fp = (resolved_root / p).resolve()
				if fp.exists() and fp.is_file():
					candidate_files.append((fp, fp.relative_to(resolved_root).as_posix()))
		else:
			for dirpath, dirnames, filenames in os.walk(resolved_root):
				dirnames[:] = sorted(
					d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith(".")
				)
				for fname in sorted(filenames):
					if not fname.endswith((".py", ".json")):
						continue
					fp = Path(dirpath) / fname
					if fp.is_symlink():
						continue
					rel = fp.resolve().relative_to(resolved_root).as_posix()
					ok, _, _ = guard.check_path(rel, for_write=False)
					if ok:
						candidate_files.append((fp, rel))
						if len(candidate_files) >= 30:
							break
				if len(candidate_files) >= 30:
					break

		for fp, rel_posix in candidate_files:
			try:
				source = fp.read_text(encoding="utf-8", errors="replace")
			except OSError as exc:
				diagnostics.append(
					{
						"path": rel_posix,
						"line": 1,
						"column": 1,
						"severity": "error",
						"message": str(exc),
						"source": "filesystem",
					}
				)
				continue

			if rel_posix.endswith(".py"):
				try:
					ast.parse(source, filename=rel_posix)
				except SyntaxError as syn_err:
					diagnostics.append(
						{
							"path": rel_posix,
							"line": syn_err.lineno or 1,
							"column": syn_err.offset or 1,
							"severity": "error",
							"message": f"SyntaxError: {syn_err.msg}",
							"source": "python-ast",
						}
					)
			elif rel_posix.endswith(".json"):
				try:
					json.loads(source)
				except json.JSONDecodeError as json_err:
					diagnostics.append(
						{
							"path": rel_posix,
							"line": json_err.lineno,
							"column": json_err.colno,
							"severity": "error",
							"message": f"JSONDecodeError: {json_err.msg}",
							"source": "json-parser",
						}
					)

		return {"diagnostics": diagnostics}

	@staticmethod
	def _extract_python_symbols(fpath: Path, rel_posix: str) -> list[dict[str, Any]]:
		try:
			source = fpath.read_text(encoding="utf-8", errors="ignore")
			tree = ast.parse(source, filename=rel_posix)
		except Exception:
			return []

		out: list[dict[str, Any]] = []
		for node in tree.body:
			if isinstance(node, ast.ClassDef):
				out.append(
					{
						"name": node.name,
						"kind": "class",
						"path": rel_posix,
						"line": node.lineno,
						"signature": f"class {node.name}",
					}
				)
				for item in node.body:
					if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
						args = [a.arg for a in item.args.args]
						out.append(
							{
								"name": f"{node.name}.{item.name}",
								"kind": "method",
								"path": rel_posix,
								"line": item.lineno,
								"signature": f"def {item.name}({', '.join(args)})",
							}
						)
			elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
				args = [a.arg for a in node.args.args]
				out.append(
					{
						"name": node.name,
						"kind": "function",
						"path": rel_posix,
						"line": node.lineno,
						"signature": f"def {node.name}({', '.join(args)})",
					}
				)
		return out

	@staticmethod
	def _extract_ts_symbols(fpath: Path, rel_posix: str) -> list[dict[str, Any]]:
		try:
			lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
		except OSError:
			return []

		out: list[dict[str, Any]] = []
		for line_no, line in enumerate(lines, start=1):
			for kind, pat in _TS_SYMBOL_PATTERNS:
				m = pat.match(line)
				if m:
					out.append(
						{
							"name": m.group(1),
							"kind": kind,
							"path": rel_posix,
							"line": line_no,
							"signature": line.strip()[:160],
						}
					)
					break
		return out
