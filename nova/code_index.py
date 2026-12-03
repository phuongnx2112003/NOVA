"""Bounded structural code metadata. No imports of project code or model calls.

Python uses AST; JavaScript/TypeScript use explicitly heuristic static patterns.
Edges are local file-level import relationships, not a complete call graph.
"""
from __future__ import annotations

import ast
import posixpath
import re
from functools import lru_cache
from pathlib import PurePosixPath

JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
MAX_SYMBOLS = 200
MAX_IMPORTS = 100
MAX_EDGES_PER_FILE = 100


def identifier_words(text):
    """Split snake_case and camel/PascalCase, including acronym boundaries."""
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return set(re.findall(r"[a-z0-9]{2,}", text.casefold()))


JS_DECL = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?"
    r"(class|interface|type|enum|function)\s+([A-Za-z_$][\w$]*)"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s+)?(?:function\b|\([^;\n]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)"
)
JS_IMPORT = re.compile(
    r"""^\s*(?:(?:import|export)\b[^;\n]*?\bfrom\s*|import\s*)['"](\.{1,2}/[^'"\n]+)['"]"""
)


@lru_cache(maxsize=128)
def parse(suffix, text):
    """Process-local bounded cache keyed by source content and parser type.

    Entries are immutable. Content changes invalidate naturally. No disk index.
    """
    symbols, imports = [], []
    if suffix == ".py":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return "python-parse-failed", (), ()
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "class" if isinstance(node, ast.ClassDef) else (
                    "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")
                if len(symbols) < MAX_SYMBOLS:
                    symbols.append((node.name, kind, node.lineno, node.end_lineno or node.lineno))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if len(imports) < MAX_IMPORTS:
                        imports.append(("py", 0, alias.name, ()))
            elif isinstance(node, ast.ImportFrom) and len(imports) < MAX_IMPORTS:
                imports.append(("py", node.level, node.module or "",
                                tuple(a.name for a in node.names[:MAX_IMPORTS] if a.name != "*")))
        return "python-ast", tuple(sorted(symbols, key=lambda s: (s[2], s[0]))), tuple(imports)
    if suffix in JS:
        for i, line in enumerate(text.splitlines(), 1):
            if len(symbols) < MAX_SYMBOLS:
                m = JS_DECL.match(line)
                if m:
                    symbols.append((m[2] or m[3], m[1] or "function_binding", i, i))
            if len(imports) < MAX_IMPORTS:
                m = JS_IMPORT.match(line)
                if m:
                    imports.append(("js", 0, m[1], ()))
        return "js-ts-heuristic", tuple(symbols), tuple(imports)
    return "lexical-only", (), ()


def python_modules(paths):
    mapping = {}
    for path in paths:
        if not path.endswith(".py"):
            continue
        parts = list(PurePosixPath(path).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        variants = [parts]
        if parts and parts[0] == "src":
            variants.append(parts[1:])
        for variant in variants:
            if variant:
                mapping.setdefault(".".join(variant), set()).add(path)
    return mapping


def resolve_python(path, item, modules):
    _, level, module, names = item
    prefixes = []
    if level:
        package = list(PurePosixPath(path).parent.parts)
        if package and package[0] == "src":
            package = package[1:]
        if level > len(package):
            return set()
        package = package[:len(package) - level + 1]
        prefixes.append(".".join(package + ([module] if module else [])))
    else:
        prefixes.append(module)
    found = set()
    for prefix in prefixes:
        for key in [prefix] + [prefix + "." + n if prefix else n for n in names]:
            options = modules.get(key, set())
            # Ambiguous module roots are not guessed.
            if len(options) == 1:
                found.update(options)
    return found


def resolve_js(path, spec, paths):
    base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
    if base == ".." or base.startswith("../") or base.startswith("/"):
        return set()
    if base in paths:
        return {base}
    # Prefer no arbitrary extension precedence if more than one candidate.
    options = {base + suffix for suffix in JS} | {base + "/index" + suffix for suffix in JS}
    options &= paths
    return options if len(options) == 1 else set()


def build_index(sources):
    """sources is a bounded dict of already filtered repository-relative text."""
    paths = set(sources)
    modules = python_modules(paths)
    result = {}
    for path, text in sources.items():
        parser, symbols, imports = parse(PurePosixPath(path).suffix.lower(), text)
        edges = set()
        for item in imports:
            if item[0] == "py":
                edges.update(resolve_python(path, item, modules))
            else:
                edges.update(resolve_js(path, item[2], paths))
        edges.discard(path)
        result[path] = {"parser": parser, "symbols": [
            {"name": n, "kind": k, "line": a, "end_line": b}
            for n,k,a,b in symbols], "imports": sorted(edges)[:MAX_EDGES_PER_FILE],
            "imported_by": []}
    for path, item in result.items():
        for destination in item["imports"]:
            result[destination]["imported_by"].append(path)
    for item in result.values():
        item["imported_by"].sort()
    return result


def symbol_score(symbol, query):
    return len(identifier_words(symbol["name"]) & query)


def best_symbol(item, query):
    ranked = [(symbol_score(s, query), s["line"], s) for s in item["symbols"]]
    if not ranked:
        return None
    score, _, symbol = min(ranked, key=lambda r: (-r[0], r[1]))
    return symbol if score else None


def rank_sources(sources, index, query, tokenize):
    """Direct matches first, followed by bounded one-hop import neighbors."""
    direct = []
    for path, text in sources.items():
        path_score = len(tokenize(path) & query)
        content_score = len(tokenize(text) & query)
        symbol = best_symbol(index[path], query)
        score = 4*path_score + content_score + (5*symbol_score(symbol, query) if symbol else 0)
        if score:
            direct.append({"path": path, "score": score, "reason": "direct",
                           "symbol": symbol})
    direct.sort(key=lambda x: (-x["score"], x["path"]))
    direct_paths = {r["path"] for r in direct}
    neighbors = {}
    for seed in direct[:3]:
        item = index[seed["path"]]
        for relation in ("imported_by", "imports"):
            for path in item[relation]:
                if path in direct_paths:
                    continue
                neighbors.setdefault(path, {"path": path, "score": 0, "reason": relation,
                                            "via": seed["path"], "symbol": None})
    return direct, list(neighbors.values())


def select_ranked(direct, neighbors, limit):
    # Reserve at most two context slots for relationships missing direct matches.
    reserve = min(2, len(neighbors), max(0, limit-1))
    return (direct[:limit-reserve] + neighbors[:reserve] +
            direct[limit-reserve:])[:limit]
