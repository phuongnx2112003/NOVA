"""Local, evidence-derived experience and explicitly approved learning.

No model calls, transcript mining, automatic memory promotion or cross-project sharing.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
from .context import SECRET_TEXT

MAX_RUNS = 1000
MAX_STATE_BYTES = 4_000_000
TERMINAL = {"verified", "blocked"}
LESSONS = {
    "check_failed": ("convention", "Reproduce failing checks and add a targeted regression test before claiming completion."),
    "browser_failed": ("convention", "Reproduce failed browser scenarios with the approved viewport and test data before delivery."),
    "review_failed": ("convention", "Validate every acceptance criterion and address concrete review findings before delivery."),
    "review_blocked": ("decision", "Resolve missing evidence or ambiguity reported by the reviewer before requesting approval."),
    "security_gate": ("convention", "Inspect protected paths and sensitive-file policy before editing; resolve violations separately."),
    "scope_escalation": ("decision", "Inspect expected change scope before selecting a workflow; escalate when sensitive paths emerge."),
    "invalid_review": ("convention", "Validate structured reviewer output before using its verdict."),
    "workspace_mutation": ("convention", "Keep verification read-only with respect to tracked source and verify the exact candidate tree."),
    "timeout": ("decision", "Break long-running work into smaller checkpoints and inspect timeout causes before retrying."),
    "agent_unavailable": ("decision", "Check coding CLI availability, authentication and permissions before starting work."),
    "no_changes": ("decision", "Confirm the requested change is necessary and that the builder produced the expected diff."),
    "diff_budget": ("decision", "Split large changes into independently reviewable tasks."),
    "repair_exhausted": ("decision", "Investigate repeated failures and change strategy instead of retrying without progress."),
    "unknown_blocker": ("decision", "Inspect the recorded blocker before choosing a corrective action.")
}


def read_json(path, limit=MAX_STATE_BYTES):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("refusing symlink artifact")
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("artifact exceeds size limit")
    return json.loads(raw)


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{12}", value):
        raise ValueError("invalid task id")
    return value


def classify_blocker(reason, escalation=None):
    if escalation:
        return "scope_escalation"
    reason = str(reason or "").lower()
    if "protected path" in reason or "possible secret" in reason:
        return "security_gate"
    if "invalid or contradictory reviewer" in reason:
        return "invalid_review"
    if "modified workspace" in reason or "modified tracked" in reason or "workspace changed" in reason or "changed head" in reason:
        return "workspace_mutation"
    if "timed out" in reason or "timeout" in reason:
        return "timeout"
    if "cli not found" in reason or "authentication/permissions" in reason:
        return "agent_unavailable"
    if "no changes produced" in reason:
        return "no_changes"
    if "diff exceeds" in reason:
        return "diff_budget"
    if "repair budget exhausted" in reason:
        return "repair_exhausted"
    return "unknown_blocker"


def round_observation(round_number, evidence, review):
    failed = [e for e in evidence if e.get("exit_code") != 0]
    codes = []
    if any(str(e.get("id", "")).startswith("browser-") for e in failed):
        codes.append("browser_failed")
    if any(not str(e.get("id", "")).startswith("browser-") for e in failed):
        codes.append("check_failed")
    if review["status"] == "FAIL":
        codes.append("review_failed")
    elif review["status"] == "BLOCKED":
        codes.append("review_blocked")
    return {"round": round_number, "checks_total": len(evidence),
            "checks_failed": len(failed), "review_status": review["status"],
            "failure_codes": codes}


def record_round(state, observation):
    rows = state.setdefault("learning_rounds", [])
    # Resume may replay a round; replace rather than count it twice.
    rows[:] = [r for r in rows if r["round"] != observation["round"]]
    rows.append(observation)
    rows.sort(key=lambda r: r["round"])


def experience(state):
    task_id = safe_id(state["id"])
    primary, mode = state.get("primary"), state.get("mode")
    if primary not in ("claude", "codex") or mode not in ("fast", "standard", "deep"):
        raise ValueError("invalid task routing")
    rows = state.get("learning_rounds", [])
    codes = {code for row in rows for code in row.get("failure_codes", []) if code in LESSONS}
    phase = state.get("phase")
    if phase == "blocked":
        codes.add(classify_blocker(state.get("reason"), state.get("escalation")))
    calls = state.get("learning_calls", [])
    agents = {}
    for name in ("claude", "codex"):
        selected = [c for c in calls if c.get("agent") == name]
        agents[name] = {"attempts": len(selected),
                        "completed": sum(c.get("status") == "completed" for c in selected),
                        "elapsed_seconds": round(sum(max(0, c.get("elapsed_ms") or 0) for c in selected) / 1000, 3)}
    category = state.get("routing", {}).get("analysis", {}).get("category", "unknown")
    if category not in ("sensitive", "broad", "small_change", "bug", "general"):
        category = "unknown"
    return {"version": 1, "task_id": task_id, "phase": phase, "primary": primary,
            "mode": mode, "category": category, "repair_rounds": state.get("round", 0),
            "rounds_observed": len(rows), "failure_codes": sorted(codes),
            "agents": agents, "telemetry_available": "learning_calls" in state,
            "verified": phase == "verified", "historical": True}


def get_feedback(folder):
    path = Path(folder) / "human-feedback.json"
    return read_json(path, 16000) if path.exists() else None


def feedback(folder, outcome, rating=None, preference=None):
    if os.environ.get("NOVA_INTERNAL") == "1":
        raise ValueError("internal workers cannot record human feedback")
    folder = Path(folder)
    state = read_json(folder / "state.json")
    safe_id(state["id"])
    if state.get("phase") not in TERMINAL:
        raise ValueError("feedback requires a terminal task")
    if outcome not in ("accepted", "rejected", "needs_changes"):
        raise ValueError("invalid human outcome")
    if rating is not None and (type(rating) is not int or not 1 <= rating <= 5):
        raise ValueError("rating must be integer 1..5")
    if preference is not None:
        if not isinstance(preference, str) or not preference.strip() or len(preference) > 1000 or SECRET_TEXT.search(preference):
            raise ValueError("preference must be nonempty, <=1000 chars, without detected secrets")
    item = {"version": 1, "task_id": state["id"], "outcome": outcome,
            "rating": rating, "preference": preference,
            "time": datetime.now(timezone.utc).isoformat()}
    # One current explicit feedback record per run; never changes verification state.
    fd, name = tempfile.mkstemp(prefix=".feedback-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(item, file, ensure_ascii=False, indent=2)
        os.replace(name, folder / "human-feedback.json")
    finally:
        Path(name).unlink(missing_ok=True)
    return item


def proposals(folder):
    state = read_json(Path(folder) / "state.json")
    e = experience(state)
    if e["phase"] not in TERMINAL:
        raise ValueError("learning requires a terminal task")
    items = []
    for code in e["failure_codes"]:
        kind, text = LESSONS[code]
        items.append({"id": "L-" + e["task_id"] + "-" + code,
                      "kind": kind, "text": text,
                      "source": "NOVA run " + e["task_id"] + " (state observations: " + code + ")",
                      "status": "draft"})
    human = get_feedback(folder)
    if human and human.get("task_id") == e["task_id"] and human.get("preference"):
        pref = human["preference"]
        if isinstance(pref, str) and len(pref) <= 1000 and not SECRET_TEXT.search(pref):
            items.append({"id": "L-" + e["task_id"] + "-preference",
                          "kind": "preference", "text": pref,
                          "source": "NOVA run " + e["task_id"] + " explicit human feedback",
                          "status": "draft"})
    return {"experience": e, "memory_drafts": items,
            "validation_required": "Review evidence, investigate root cause, validate against project needs; edit and commit approved entries manually.",
            "auto_promoted": False}


def metrics(repo, runs_dir):
    root = Path(repo).resolve()
    runs_dir = Path(runs_dir)
    buckets = {}
    failures = Counter()
    human_outcomes = Counter()
    scanned = skipped = matched = 0
    truncated = False
    if runs_dir.exists():
        for folder in runs_dir.iterdir():
            if scanned >= MAX_RUNS:
                truncated = True
                break
            scanned += 1
            if not folder.is_dir() or folder.is_symlink():
                continue
            try:
                state = read_json(folder / "state.json")
                if Path(state["repository"]).resolve() != root:
                    continue
                e = experience(state)
                if e["task_id"] != folder.name or e["phase"] not in TERMINAL:
                    continue
                key = e["primary"] + ":" + e["mode"] + ":" + e["category"]
                b = buckets.setdefault(key, {"tasks": 0, "verified": 0, "blocked": 0,
                                            "repair_rounds": 0, "telemetry_tasks": 0,
                                            "agent_attempts": {"claude": 0, "codex": 0},
                                            "agent_elapsed_seconds": {"claude": 0.0, "codex": 0.0}})
                matched += 1
                b["tasks"] += 1
                b[e["phase"]] += 1
                b["repair_rounds"] += e["repair_rounds"]
                b["telemetry_tasks"] += int(e["telemetry_available"])
                for name, stat in e["agents"].items():
                    b["agent_attempts"][name] += stat["attempts"]
                    b["agent_elapsed_seconds"][name] += stat["elapsed_seconds"]
                failures.update(e["failure_codes"])
                try:
                    h = get_feedback(folder)
                    if h and h.get("task_id") == e["task_id"] and h.get("outcome") in ("accepted", "rejected", "needs_changes"):
                        human_outcomes[h["outcome"]] += 1
                except (OSError, ValueError, TypeError, AttributeError):
                    pass
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                skipped += 1
    for b in buckets.values():
        b["verified_fraction"] = round(b["verified"] / b["tasks"], 4)
        b["agent_elapsed_seconds"] = {k: round(v, 3) for k, v in b["agent_elapsed_seconds"].items()}
    return {"version": 1, "terminal_tasks": matched, "scanned_entries": scanned,
            "skipped_invalid": skipped, "scan_limited": truncated,
            "by_primary_mode_category": buckets, "failure_task_counts": dict(failures),
            "human_outcomes": dict(human_outcomes),
            "note": "Historical controller outcomes; not model quality rankings, token costs, or causal comparisons. Use nova observe for usage coverage."}
