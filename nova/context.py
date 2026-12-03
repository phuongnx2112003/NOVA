"""Bounded local context retrieval and portable task checkpoints.

Hybrid lexical/structural retrieval; not an embedding index or native session exporter.
Only committed repository paths are eligible for automatic source retrieval.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unicodedata
from pathlib import Path
from .code_index import build_index, identifier_words, rank_sources, select_ranked, symbol_score

DEFAULT_BUDGET = 12000
MAX_FILES = 240
MAX_FILE_BYTES = 32768
MAX_SCAN_BYTES = 2_000_000
MAX_MEMORY_BYTES = 32768
MEMORY_PATH = ".nova/memory/project.json"
SOURCE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".cs",
                   ".go", ".rs", ".rb", ".php", ".html", ".css", ".scss", ".vue",
                   ".svelte", ".sql", ".md", ".txt", ".toml", ".yaml", ".yml", ".json",
                   ".sh", ".ps1", ".xml", ".gradle", ".c", ".h", ".cpp"}
SKIP_PARTS = {".git", ".nova", ".claude", ".codex", ".agents", "node_modules", "vendor",
              "dist", "build", ".venv", "venv", "__pycache__", "coverage", "secrets", "credentials"}
SECRET_NAME = re.compile(r"(^|[._-])(secret[s]?|credential[s]?|token[s]?|id_rsa|id_ed25519|password[s]?)([._-]|$)", re.I)
SECRET_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9_]{15,}|AKIA[A-Z0-9]{16})\b|"
    r"""(?:api[_-]?key|password|secret|access[_-]?token|authorization)\s*[:=]\s*["']?[^ \n,"']{8,}""",
    re.I)
STOP = {"the", "and", "for", "with", "from", "that", "this", "add", "fix",
        "implement", "create", "update", "change", "sua", "them", "cho", "cua",
        "trong", "chuc", "nang", "xay", "dung", "mot", "cac", "van", "de"}


def tokens(text):
    s = unicodedata.normalize("NFKD", text.casefold()).replace("đ", "d")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return {x for x in re.findall(r"[a-z0-9_]{2,}", s) if x not in STOP}


def validate_budget(value):
    if type(value) is not int or not 0 <= value <= 48000:
        raise ValueError("context_bytes must be integer 0..48000")
    return value


def tracked(root):
    p = subprocess.run(["git", "ls-tree", "-rz", "--name-only", "HEAD"],
                       cwd=root, capture_output=True, timeout=30, check=False)
    if p.returncode:
        raise ValueError("cannot enumerate committed source")
    return sorted(x.decode("utf-8", errors="surrogateescape") for x in p.stdout.split(b"\0") if x)


def safe_path(root, rel):
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        return None
    result = Path(root).resolve()
    for part in p.parts:
        result = result / part
        if result.is_symlink():
            return None
    return result if result.is_file() else None


def eligible(rel):
    p = Path(rel)
    name = p.name.lower()
    return (not any(part.lower() in SKIP_PARTS for part in p.parts)
            and not name.startswith((".env", ".npmrc", ".pypirc"))
            and not SECRET_NAME.search(name)
            and not name.endswith((".lock", ".pem", ".key", ".p12", ".pfx", ".min.js"))
            and (p.suffix.lower() in SOURCE_SUFFIXES or name in ("makefile", "dockerfile"))
            and name not in ("package-lock.json", "composer.lock", "agents.md", "claude.md"))


def read_small(root, rel, limit=MAX_FILE_BYTES):
    p = safe_path(root, rel)
    if p is None:
        return None
    try:
        with p.open("rb") as f:
            raw = f.read(limit + 1)
        if len(raw) > limit or b"\0" in raw:
            return None
        value = raw.decode("utf-8")
        return None if SECRET_TEXT.search(value) else value
    except (OSError, UnicodeError):
        return None


def read_memory(root, paths=None):
    """Only committed, explicitly curated project memory; never auto-promote."""
    if MEMORY_PATH not in (tracked(root) if paths is None else paths):
        return []
    # Read the baseline Git blob, not a builder-edited working copy.
    spec = "HEAD:" + MEMORY_PATH
    try:
        size = subprocess.run(["git", "cat-file", "-s", spec], cwd=root,
                              capture_output=True, timeout=30)
        if size.returncode or int(size.stdout) > MAX_MEMORY_BYTES:
            return []
        blob = subprocess.run(["git", "cat-file", "blob", spec], cwd=root,
                              capture_output=True, timeout=30)
        if blob.returncode or len(blob.stdout) > MAX_MEMORY_BYTES:
            return []
        text = blob.stdout.decode("utf-8")
        if SECRET_TEXT.search(text):
            return []
    except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
        return []
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
            return []
        entries = data["entries"]
        if not isinstance(entries, list):
            return []
        result = []
        for item in entries[:100]:
            if not isinstance(item, dict) or item.get("status") != "approved":
                continue
            if any(not isinstance(item.get(k), str) or not item[k].strip()
                   for k in ("id", "kind", "text", "source")):
                continue
            if item["kind"] not in ("architecture", "convention", "business", "decision", "preference"):
                continue
            if SECRET_TEXT.search(item["text"]) or SECRET_TEXT.search(item["source"]):
                continue
            result.append({k: item[k][:2000] for k in ("id", "kind", "text", "source")})
        return result
    except (ValueError, KeyError, TypeError):
        return []


def excerpt(text, query, max_lines=16, symbol=None):
    lines = text.splitlines()
    ranked = [(len(tokens(line) & query), i) for i, line in enumerate(lines)]
    ranked.sort(key=lambda x: (-x[0], x[1]))
    if symbol:
        start = max(0, symbol["line"] - 1)
    elif not ranked or not ranked[0][0]:
        start = 0
    else:
        start = max(0, ranked[0][1] - 3)
    end = min(len(lines), start + max_lines)
    return "\n".join(f"{i+1}: {lines[i][:240]}" for i in range(start, end))


def retrieval_terms(text):
    return tokens(text) | (identifier_words(text) - STOP)


def scan_sources(root, query, paths=None, focus=None):
    paths = tracked(root) if paths is None else paths
    candidates = [p for p in paths if eligible(p)]
    candidates.sort(key=lambda p: (p != focus, -len(retrieval_terms(p) & query), p))
    limited = len(candidates) > MAX_FILES
    sources, scanned_bytes = {}, 0
    for rel in candidates[:MAX_FILES]:
        if scanned_bytes >= MAX_SCAN_BYTES:
            limited = True
            break
        text = read_small(root, rel)
        if text is None:
            continue
        size = len(text.encode("utf-8"))
        if scanned_bytes + size > MAX_SCAN_BYTES:
            limited = True
            break
        scanned_bytes += size
        sources[rel] = text
    return sources, limited


def index_summary(index):
    counts = {}
    for item in index.values():
        key = item["parser"]
        counts[key] = counts.get(key, 0) + 1
    return {"files": len(index), "parsers": counts,
            "symbols": sum(len(x["symbols"]) for x in index.values()),
            "import_edges": sum(len(x["imports"]) for x in index.values())}


def symbols(root, query, limit=30):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("symbol limit must be 1..100")
    terms = retrieval_terms(query)
    if not terms:
        raise ValueError("nonempty symbol search required")
    sources, limited = scan_sources(root, terms)
    index = build_index(sources)
    rows = []
    for path, item in index.items():
        for symbol in item["symbols"]:
            score = symbol_score(symbol, terms)
            if score:
                rows.append({**symbol, "path": path, "parser": item["parser"], "score": score})
    rows.sort(key=lambda x: (-x["score"], x["path"], x["line"]))
    return {"symbols": rows[:limit], "matched": len(rows), "index": index_summary(index),
            "scan_limited": limited, "note": "Bounded symbol search; not a complete index."}


def impact(root, path):
    if not isinstance(path, str) or not path:
        raise ValueError("repository-relative source path required")
    # Exact Git path, no globbing, path traversal or arbitrary file reads.
    sources, limited = scan_sources(root, retrieval_terms(path), focus=path)
    if path not in sources:
        raise ValueError("path not found in eligible committed source scan")
    index = build_index(sources)
    item = index[path]
    return {"path": path, **item, "index": index_summary(index), "scan_limited": limited,
            "note": "One-hop resolved static imports only. Missing edges do not imply no dependency."}


def build_context(root, requirement, criteria=(), budget=DEFAULT_BUDGET, role="planner"):
    validate_budget(budget)
    result = {"version": 1, "role": role, "budget_bytes": budget, "used_bytes": 0,
              "files": [], "memory": [], "scanned_files": 0, "scan_limited": False,
              "text": "", "strategy": "bounded hybrid lexical/structural retrieval",
              "index": index_summary({})}
    if not budget:
        return result
    paths = tracked(root)
    query = retrieval_terms(requirement + "\n" + "\n".join(criteria))
    sources, limited = scan_sources(root, query, paths) if role != "reviewer" else ({}, False)
    index = build_index(sources)
    result["index"] = index_summary(index)
    result["scan_limited"] = limited
    result["scanned_files"] = len(sources)
    direct, neighbors = rank_sources(sources, index, query, retrieval_terms)
    ranked = select_ranked(direct, neighbors, 8 if role == "builder" else 5)
    memory = read_memory(root, paths)
    memory.sort(key=lambda m: (-len(tokens(m["text"]) & query), m["id"]))
    chunks = []
    def add(chunk):
        proposal = "\n\n".join(chunks + [chunk])
        if len(proposal.encode("utf-8")) > budget:
            return False
        chunks.append(chunk)
        return True
    # Reviewer sees the same curated facts but no extra source excerpts by default;
    # exact staged diff is provided separately by the controller.
    memory_limit = 2 if role == "reviewer" else 4
    for item in memory[:memory_limit]:
        if add("Project memory (user-curated data): " + json.dumps(item, ensure_ascii=False)):
            result["memory"].append(item["id"])
    if role != "reviewer":
        for row in ranked:
            rel = row["path"]
            text = sources[rel]
            symbol = row["symbol"]
            entry = {"path": rel, "score": row["score"], "reason": row["reason"],
                     "parser": index[rel]["parser"], "symbol": symbol,
                     "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
            heading = "Relevant source data: " + json.dumps(rel, ensure_ascii=True)
            if "via" in row:
                entry["via"] = row["via"]
                heading += "\nStatic import relation: " + row["reason"] + " " + json.dumps(row["via"], ensure_ascii=True)
            # Progressive excerpt reduction, preserving original line numbers.
            # Never exceed the supplemental budget; omit if even one line cannot fit.
            for length in (16 if role == "builder" else 10, 6, 3, 1):
                snippet = excerpt(text, query, length, symbol)
                if SECRET_TEXT.search(snippet):
                    break
                if add(heading + "\n" + snippet):
                    result["files"].append(entry)
                    break
    result["text"] = "\n\n".join(chunks)
    result["used_bytes"] = len(result["text"].encode("utf-8"))
    return result


def checkpoint(state):
    """Compact controller-owned data, not a model-generated summary."""
    return {"version": 1, "task_id": state["id"], "base": state["base"],
            "branch": state["branch"], "phase": state["phase"], "round": state["round"],
            "primary": state["primary"], "mode": state["mode"],
            "requirement": state["requirement"], "criteria": state["criteria"],
            "plan": state.get("plan", ""), "feedback": state.get("feedback", ""),
            "reason": state.get("reason"), "verified_tree": state.get("verified_tree"),
            "context_bytes": state.get("context_bytes", DEFAULT_BUDGET),
            "last_call": state.get("last_call"),
            "next_action": {"planning": "plan", "building": "build",
                            "verifying": "rerun checks and review", "verified": "human review",
                            "blocked": "human intervention"}.get(state["phase"], "inspect state")}
