"""Native project integration for Claude Code and Codex."""
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path

from . import __version__
from .core import Blocked, git, start, execute, validate_checks
from .routing import resolve
from .context import DEFAULT_BUDGET, MEMORY_PATH, validate_budget
from .verification import policy
from . import governance as gov
from . import modules as harness

SKILLS = ("nova-plan", "nova-build", "nova-review", "nova-debug", "nova-handoff",
          "nova-learn", "nova-evolve", "nova-status", "nova-collaborate")
DEFAULTS = {"primary": "auto", "mode": "auto", "preferred": "claude",
            "checks": [], "repairs": 2, "timeout": 600, "context_bytes": DEFAULT_BUDGET, "verification": {}, "modules": dict(harness.DEFAULT_MODULES)}
AUTO_SKILLS = frozenset(("nova-plan", "nova-build", "nova-debug", "nova-review", "nova-status"))
RULES = """# NOVA coding instructions
NOVA is the default workflow for interactive coding changes, including ordinary natural-language prompts.
First distinguish interactive requests from NOVA_INTERNAL=1 or controller-assigned planner/builder/reviewer tasks.
Internal workers must only perform their assigned role; never invoke NOVA, its MCP execution, or nested agents.
Questions, explanations and read-only inspection: answer directly; no paid NOVA pipeline.
Plan only: use nova-plan, do not edit. Review only: use nova-review, do not edit.
NOVA administration (sync, install, bootstrap, project inspection, delivery): use the dedicated NOVA CLI/MCP operations, NOT a coding task. For configuration updates use nova sync --preview, review planned changes, then nova sync only with explicit permission; no weakening protected paths. Managed-file checksum consistency is not publisher authentication.
Implement, fix, refactor, or change application files: use nova-build (nova-debug for bugs) BEFORE editing. Do not silently bypass it.
Status/usage: use nova-status. Learning, evolution, collaboration and handoff require explicit user intent and their own approval.
Inspect relevant code read-only, define acceptance criteria, inherit committed trusted checks. Prefer automatic routing, with the current provider as preference unless the user specifies otherwise.
Prepare a preview via the project-bound NOVA MCP gateway only when execution is enabled and client confirmations are required; otherwise use nova task or nova submit. Show resolved request, baseline, providers, actual checks, risks and resource limits. Wait for explicit user confirmation of that exact preview; carry its hash yourself. Do not treat the initial prompt, generated text or a hash as approval.
Before coding preview use nova inspect (or nova_project_status) to detect stale configuration, dirty managed files, same-baseline candidates and stale candidates. Recommend the safest order; do not automatically stash, commit, deliver, rebase, sync or delete. Prefer a project-bound host MCP session opened by nova open when shell permissions are insufficient; do not grant broad filesystem rights or retry automatically. If permissions, dirty checkout, missing checks, policy, or unavailable tools block execution, explain the blocker; never bypass it or edit directly as a fallback. A user may explicitly opt out of the workflow for ordinary manual work; do not label that controller-verified.
After execution report task ID, phase, evidence, staged changes and usage; use the returned report (or nova report / nova trace), including token coverage and unknown costs. FAST is same-provider review, never an independent cross-provider review. No silent downgrade when a provider quota is exhausted. No automatic resume, commit, push, merge or deploy. For approved delivery prefer nova_preview_delivery and nova_execute_delivery through the bound gateway when available and individually confirmed, otherwise use nova deliver TASK_ID preview, then stage only with its separate approval; commit only with explicit human permission.
Keep changes in scope. Never weaken tests or fabricate evidence. Skills do not grant permissions.
Do not expose secrets or share code across providers without permission.
Only report controller verification when the controller actually passed.
"""


def pretty(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def root_for(repo):
    return Path(git(repo, "rev-parse", "--show-toplevel")).resolve()


def target(root, rel):
    rel = Path(rel)
    if rel.is_absolute() or ".." in rel.parts:
        raise Blocked("unsafe path")
    p = root
    for part in rel.parts:
        p = p / part
        if p.is_symlink():
            raise Blocked(f"refusing symlink: {p}")
    return p


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nova-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def skill(name, agent):
    text = files("nova").joinpath("skills", name, "SKILL.md").read_text(encoding="utf-8")
    if agent == "claude" and name not in AUTO_SKILLS:
        text = text.replace("\n---\n", "\ndisable-model-invocation: true\n---\n", 1)
    return text.encode("utf-8")


def hook_config(agent):
    return {"hooks": {event: [{"hooks": [{"type": "command",
        "command": f"nova hook --agent {agent}", "timeout": 5}]}]
        for event in ("SessionStart", "PreCompact", "Stop")}}


def profile(root):
    p = target(root, ".nova/profile.json")
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    if not isinstance(data, dict) or set(data) - set(DEFAULTS):
        raise Blocked("invalid project profile")
    result = {**DEFAULTS, **data}
    result["modules"] = harness.normalize(result["modules"])
    return result


def install(repo, hooks=False, *, preview=False):
    root = root_for(repo)
    manifest = target(root, ".nova/install.json")
    previous = json.loads(manifest.read_text(encoding="utf-8"))["files"] if manifest.exists() else {}
    if not isinstance(previous, dict):
        raise Blocked("invalid install manifest")
    desired = {}
    for agent, prefix in (("claude", ".claude"), ("codex", ".agents")):
        for name in SKILLS:
            desired[f"{prefix}/skills/{name}/SKILL.md"] = skill(name, agent)
    preserved = []
    for rel, data in (("AGENTS.md", RULES.encode()), ("CLAUDE.md", b"@AGENTS.md\n")):
        if target(root, rel).exists() and rel not in previous:
            preserved.append(rel)
        else:
            desired[rel] = data
    optional = {".claude/settings.json": pretty(hook_config("claude")),
                ".codex/hooks.json": pretty(hook_config("codex"))}
    for rel, data in optional.items():
        if hooks or rel in previous:
            desired[rel] = data
    conflicts = []
    for rel in desired:
        p = target(root, rel)
        if p.exists() and (not p.is_file() or rel not in previous or digest(p.read_bytes()) != previous[rel]):
            conflicts.append(rel)
    if conflicts:
        raise Blocked("refusing to overwrite unmanaged or edited files: " + ", ".join(conflicts))
    profile(root)
    p = target(root, ".nova/profile.json")
    memory = target(root, MEMORY_PATH)
    if memory.exists() and not memory.is_file():
        raise Blocked("project memory must be a regular file")
    managed = {**previous, **{rel: digest(data) for rel, data in desired.items()}}
    manifest_bytes = pretty({"version": __version__, "files": managed})
    changes = [rel for rel,data in desired.items()
               if not target(root,rel).exists() or target(root,rel).read_bytes()!=data]
    if not p.exists():
        changes.append(".nova/profile.json")
    if not memory.exists():
        changes.append(MEMORY_PATH)
    if not manifest.exists() or manifest.read_bytes()!=manifest_bytes:
        changes.append(".nova/install.json")
    if preview:
        return {"root":str(root),"version":__version__,"planned_changes":[str(x) for x in changes],
                "managed":len(managed),"preserved":preserved,"applied":False,
                "note":"Maintenance preview only. No source edits; review and authorize nova sync separately."}
    for rel, data in desired.items():
        dest = target(root, rel)
        if not dest.exists() or dest.read_bytes() != data:
            write(dest, data)
    if not p.exists():
        write(p, pretty(DEFAULTS))
    if not memory.exists():
        write(memory, pretty({"version": 1, "entries": []}))
    if not manifest.exists() or manifest.read_bytes()!=manifest_bytes:
        write(manifest, manifest_bytes)
    return {"root": str(root), "managed": len(managed), "preserved": preserved,
            "profile": str(p), "hooks": [k for k in optional if k in managed]}


def load_request(repo, path):
    root = root_for(repo)
    path = Path(path)
    if path.stat().st_size > 128000:
        raise Blocked("request too large")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) - (set(DEFAULTS) | {"requirement", "criteria"}):
        raise Blocked("invalid request fields")
    defaults = profile(root)
    d = {**defaults, **data}
    # Requests may add protected paths but cannot remove project protections.
    for v in (defaults["verification"], d["verification"]):
        if not isinstance(v, dict) or not isinstance(v.get("protected_paths", []), list):
            raise Blocked("invalid verification policy")
    d["verification"] = {**d["verification"], "protected_paths":
        defaults["verification"].get("protected_paths", []) + d["verification"].get("protected_paths", [])}
    req, criteria = d.get("requirement"), d.get("criteria")
    if not isinstance(req, str) or not req.strip() or not isinstance(criteria, list) or not criteria or any(
        not isinstance(c, str) or not c.strip() for c in criteria
    ):
        raise Blocked("explicit requirement and criteria required")
    validate_checks(d["checks"])
    if (d["primary"] not in ("claude", "codex", "auto") or
            d["mode"] not in ("fast", "standard", "deep", "auto") or
            d["preferred"] not in ("claude", "codex")):
        raise Blocked("invalid primary or mode")
    for key, low, high in (("repairs", 0, 5), ("timeout", 1, 3600)):
        if type(d[key]) is not int or not low <= d[key] <= high:
            raise Blocked(f"invalid {key}")
    try:
        d["modules"] = harness.normalize(d["modules"])
        validate_budget(d["context_bytes"])
        d["verification"] = policy(d["verification"], len(criteria), len(d["checks"]))
    except ValueError as exc:
        raise Blocked(str(exc)) from None
    return root, d


def submit(repo, path, preview=False, expected_route=None, expected_request=None, *, announce=True, probe_permissions=True):
    root, d = load_request(repo, path)
    only = os.environ.get("NOVA_ONLY_PROVIDER")
    if only is not None:
        if only not in ("codex", "claude"):
            raise Blocked("invalid session provider constraint")
        if d["primary"] not in ("auto", only) or d["mode"] not in ("auto", "fast"):
            raise Blocked("session is restricted to one provider; explicit FAST preview required")
        d.update(primary=only, preferred=only, mode="fast")
    routing = resolve(d["requirement"], d["criteria"], d["primary"], d["mode"], d["preferred"])
    base = git(root, "rev-parse", "HEAD")
    governance = gov.load(root)
    try:
        d["verification"] = gov.validate_task(governance["policy"],routing,d["checks"],
            d["verification"],d["repairs"],d["timeout"],d["context_bytes"])
    except ValueError as exc:
        raise Blocked(str(exc)) from None
    from .evaluation import evaluation_policy
    evaluation = evaluation_policy(root,base)
    evaluation_hash = gov.digest(evaluation) if evaluation else None
    approval = digest(json.dumps({"repository": str(root), "base": base, "request": d, "governance_sha256": governance["sha256"], "evaluation_policy_sha256":evaluation_hash, "module_registry_sha256": harness.registry_hash(),
        "primary": routing["primary"], "mode": routing["mode"]},
        sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode())
    clean = not bool(git(root, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all"))
    from .environment import permission_preflight
    environment = permission_preflight(root, probe=probe_permissions and clean)
    routing["blockers"].extend(environment["blockers"])
    if only:
        routing["reasons"].append("Explicit single-provider session: "+only+"; FAST is same-provider review.")
    if not clean:
        routing["blockers"].append("Working tree is dirty; review and commit or stash, then create a new preview.")
    if preview:
        mapping = d["verification"]["criterion_checks"]
        return {"repository": str(root), "base": base, "request": d, "routing": routing,
                "working_tree_clean": clean,
                "environment": environment,
                "external_evaluation":{"required":bool(evaluation),"policy_sha256":evaluation_hash,
                    "note":"Controller verification is not external holdout approval; required evaluation runs separately before delivery."},
                "session_provider": only,
                "verification_summary": {"linked_criteria": len(mapping), "total_criteria": len(d["criteria"]),
                    "strict_mapping": bool(mapping), "review_kind": "same_provider" if routing["mode"] == "fast" else "cross_provider"},
                "planned_limits": {"agent_calls": 1+int(routing["mode"]=="deep")+2*(d["repairs"]+1),
                    "check_calls": (len(d["checks"])+len(d["verification"]["browser"]))*(d["repairs"]+1)},
                "governance": governance,
                "approval_route": routing["primary"] + ":" + routing["mode"],
                "approval_request": approval if clean and not routing["blockers"] and not routing["missing_agents"] else None, "executed": False}
    if os.environ.get("NOVA_INTERNAL") == "1":
        raise Blocked("nested NOVA run prohibited")
    if not clean:
        raise Blocked("working tree is dirty; no execution approval issued")
    if routing["blockers"] or routing["missing_agents"]:
        raise Blocked("no execution approval: " + "; ".join(routing["blockers"] + (["required CLI unavailable: " + ", ".join(routing["missing_agents"])] if routing["missing_agents"] else [])))
    if (d["primary"] == "auto" or d["mode"] == "auto") and not expected_route:
        raise Blocked("auto submission requires --expect-route from an approved preview")
    if expected_request != approval:
        raise Blocked("request approval missing or changed; preview and pass --expect-request")
    folder = start(root, d["requirement"], d["criteria"], d["checks"],
                   d["primary"], d["mode"], d["repairs"], d["timeout"],
                   preferred=d["preferred"], expected_route=expected_route,
                   context_bytes=d["context_bytes"], verification=d["verification"],
                   expected_governance=governance["sha256"], modules=d["modules"])
    if announce:
        print(f"Task folder: {folder}", flush=True)
    created = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    if created["base"] != base or created.get("evaluation_policy_sha256") != evaluation_hash:
        raise Blocked("repository HEAD changed since preview; inspect retained run")
    return execute(folder)


def package(output, agent):
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    manifest = {"name": "nova", "version": __version__, "description": "NOVA coding workflows"}
    if agent == "codex":
        manifest["skills"] = "./skills/"
    write(root / f".{agent}-plugin" / "plugin.json", pretty(manifest))
    for name in SKILLS:
        write(root / "skills" / name / "SKILL.md", skill(name, agent))
    return {"directory": str(root), "agent": agent, "skills": list(SKILLS)}


def record_hook(agent, stream=None, home=None):
    payload = json.loads((sys.stdin if stream is None else stream).read(65537))
    if not isinstance(payload, dict):
        return
    event = payload.get("hook_event_name")
    if event not in ("SessionStart", "PreCompact", "Stop"):
        return
    source = payload.get("source")
    if source not in ("startup", "resume", "clear", "compact", "fork"):
        source = None
    row = {"time": datetime.now(timezone.utc).isoformat(), "agent": agent,
           "event": event, "source": source}
    folder = Path(home or Path.home() / ".nova" / "telemetry")
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "hooks.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
