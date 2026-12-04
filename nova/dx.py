"""Local developer experience: no new execution or approval authority."""
import html
import json
import tempfile
from pathlib import Path
from .core import Blocked, git, validate_checks
from .native import root_for, target, profile, install, submit, write, pretty
from .learning import read_json, safe_id, experience, MAX_RUNS
from .telemetry import trace

PHASES = ("planning", "building", "verifying", "verified", "blocked")


def suggestions(root):
    """Read conventional manifest names; never execute detected commands."""
    stacks, checks = [], []
    if any((root / name).is_file() for name in ("pyproject.toml", "setup.py", "requirements.txt")):
        stacks.append("python")
        if (root / "tests").is_dir():
            checks.append(["python", "-m", "unittest", "discover", "-s", "tests", "-v"])
    manifest = target(root, "package.json")
    if manifest.is_file():
        stacks.append("javascript/typescript")
        data = read_json(manifest, 128000)
        scripts = data.get("scripts", {}) if isinstance(data, dict) else {}
        if isinstance(scripts, dict):
            for name in ("lint", "test", "build", "typecheck"):
                if isinstance(scripts.get(name), str) and scripts[name].strip():
                    checks.append(["npm", "run", name])
    if (root / "pom.xml").is_file():
        stacks.append("maven")
        checks.append(["mvn", "test"])
    if (root / "Cargo.toml").is_file():
        stacks.append("rust")
        checks.append(["cargo", "test"])
    if (root / "go.mod").is_file():
        stacks.append("go")
        checks.append(["go", "test", "./..."])
    return stacks, checks


def onboard(repo, apply=False, checks=None, hooks=False):
    root = root_for(repo)
    current = profile(root)
    stacks, proposed = suggestions(root)
    if checks is not None:
        validate_checks(checks)
        if current["checks"] and current["checks"] != checks:
            raise Blocked("existing checks are user-owned; edit .nova/profile.json manually")
    if hooks and not apply:
        raise Blocked("--hooks requires --apply")
    result = {"repository": str(root), "stacks": stacks, "suggested_checks": proposed,
              "configured_checks": current["checks"], "proposed_checks": checks,
              "applied": False, "installation": None,
              "note": "Suggestions are unverified. Review scripts and explicitly approve checks; review and commit installation before starting a task."}
    if apply:
        result["installation"] = install(root, hooks)
        if checks is not None and not current["checks"]:
            path = target(root, ".nova/profile.json")
            latest = profile(root)
            if latest["checks"] and latest["checks"] != checks:
                raise Blocked("profile changed; review manually")
            latest["checks"] = checks
            write(path, pretty(latest))
        result["configured_checks"] = profile(root)["checks"]
        result["applied"] = True
    return result


def task(repo, requirement, criteria, primary=None, mode=None, prefer=None,
         checks=None, approve=None, verification=None):
    """Reconstruct a request on each invocation and use the existing SHA approval."""
    root = root_for(repo)
    data = {"requirement": requirement, "criteria": criteria}
    for key, value in (("primary", primary), ("mode", mode), ("preferred", prefer), ("checks", checks), ("verification", verification)):
        if value is not None:
            data[key] = value
    # Temp data lives outside the checkout, with no permanent request file.
    with tempfile.TemporaryDirectory(prefix="nova-request-") as temp:
        path = Path(temp) / "request.json"
        if path.resolve().is_relative_to(root):
            raise Blocked("temporary directory must be outside repository")
        path.write_bytes(pretty(data))
        preview = submit(root, path, preview=True)
        if approve is None:
            return preview
        if preview["routing"]["blockers"] or preview["routing"]["missing_agents"]:
            raise Blocked("approved route is unavailable or prohibited: " + "; ".join(preview["routing"]["blockers"] + preview["routing"]["missing_agents"]))
        if approve != preview["approval_request"]:
            raise Blocked("request or baseline changed; preview and approve again")
        return submit(root, path, expected_route=preview["approval_route"],
                      expected_request=approve)


def task_record(folder, root):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("invalid task folder")
    state = read_json(folder / "state.json")
    if not isinstance(state, dict) or safe_id(state["id"]) != folder.name:
        raise ValueError("task id mismatch")
    if Path(state["repository"]).resolve() != root:
        return None
    phase = state.get("phase")
    if phase not in PHASES:
        raise ValueError("invalid phase")
    result = experience(state)
    # Metadata only: do not expose raw reason, prompt, checks, logs, or preferences.
    events = state.get("events", [])
    stamp = events[-1].get("time", "") if events and isinstance(events[-1], dict) else ""
    if not isinstance(stamp, str) or len(stamp) > 64:
        stamp = ""
    result["updated"] = stamp
    result["locked"] = (folder / "run.lock").exists()
    return result


def tasks(repo, runs_dir, phase=None, limit=30):
    if type(limit) is not int or not 1 <= limit <= MAX_RUNS:
        raise ValueError("limit must be 1..1000")
    if phase is not None and phase not in PHASES:
        raise ValueError("unknown phase")
    root = root_for(repo)
    rows, skipped, scanned, truncated = [], 0, 0, False
    directory = Path(runs_dir)
    if directory.exists():
        for folder in directory.iterdir():
            if scanned >= MAX_RUNS:
                truncated = True
                break
            scanned += 1
            try:
                row = task_record(folder, root)
                if row is not None and (phase is None or row["phase"] == phase):
                    rows.append(row)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                skipped += 1
    rows.sort(key=lambda r: (r["updated"], r["task_id"]), reverse=True)
    return {"tasks": rows[:limit], "matched": len(rows), "scanned": scanned,
            "skipped_invalid": skipped, "scan_limited": truncated,
            "historical": True}


def report(repo, runs_dir, task_id):
    root = root_for(repo)
    folder = Path(runs_dir) / safe_id(task_id)
    row = task_record(folder, root)
    if row is None:
        raise Blocked("task belongs to another repository")
    evidence = {}
    for name in ("security", "evidence", "review", "verification"):
        p = folder / (name + ".json")
        # Only expose existence, not raw evidence, even in HTML.
        evidence[name] = p.is_file() and not p.is_symlink()
    observed = trace(folder)
    # Do not expose criterion text, source, raw transcripts, or check commands.
    verification = None
    if evidence["verification"]:
        try:
            v = read_json(folder / "verification.json")
            rows = v["criteria"]
            if isinstance(rows, list) and len(rows) <= 10000:
                verification = {"strict_mapping": v.get("strict_mapping") is True,
                    "criteria": len(rows), "linked_pass": sum(r.get("deterministic_status")=="PASS" for r in rows),
                    "unlinked": sum(r.get("deterministic_status")=="UNLINKED" for r in rows),
                    "status": v.get("status") if v.get("status") in ("PASS","FAIL") else "UNKNOWN"}
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            pass
    evaluation = {"required":False,"status":"NOT_REQUIRED"}
    try:
        state=read_json(folder/"state.json")
        if state.get("evaluation_policy_sha256"):
            evaluation={"required":True,"status":"PENDING_OR_INVALID"}
            from .evaluation import evaluation_policy, receipt_status
            p=evaluation_policy(root,state["base"])
            if p is not None:
                evaluation=receipt_status(root,folder,state,p)
    except (Blocked,OSError,ValueError,KeyError,TypeError,AttributeError):
        pass
    return {"task": row, "artifacts_present": evidence, "verification_summary": verification,
            "external_evaluation":evaluation,
            "usage": observed["summary"], "complete_records": observed["complete_records"],
            "checks": observed["checks"], "review_kind": "same_provider" if row["mode"]=="fast" else "cross_provider",
            "note": "Historical state, not a fresh verification. Observed usage is not a bill; unknown costs are not zero. Review full evidence locally."}


def dashboard(repo, runs_dir, output, limit=100):
    root = root_for(repo)
    output = Path(output).absolute()
    if output.suffix.lower() != ".html" or output.resolve().is_relative_to(root):
        raise Blocked("dashboard must be a new .html file outside the project repository")
    if output.is_symlink():
        raise Blocked("refusing symlink output")
    data = tasks(root, runs_dir, limit=limit)
    rows = data["tasks"]
    counts = {phase: sum(r["phase"] == phase for r in rows) for phase in PHASES}
    esc = lambda value: html.escape(str(value), quote=True)
    cards = "".join('<div class="stat"><small>'+esc(k.title())+'</small><strong>'+str(v)+'</strong></div>'
                    for k, v in counts.items())
    table = "".join("<tr>"+"".join("<td>"+esc(v)+"</td>" for v in (
        r["task_id"], r["phase"], r["primary"], r["mode"], r["repair_rounds"],
        ", ".join(r["failure_codes"]) or "—", "Locked" if r["locked"] else "—", r["updated"]))+"</tr>" for r in rows)
    body = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>NOVA — Task dashboard</title><style>
:root{color-scheme:light dark;font:15px system-ui,sans-serif}body{margin:auto;max-width:1120px;padding:32px;line-height:1.5}
h1{margin:0;font-size:30px}p{max-width:75ch}.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:12px}
.stat{border:1px solid #8886;border-radius:10px;padding:16px}.stat strong{display:block;font-size:30px}.scroll{overflow:auto}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:10px;border-bottom:1px solid #8886}th{white-space:nowrap}
small{opacity:.8}code{font-family:monospace}footer{margin-top:24px}</style></head><body>
<h1>NOVA / Task dashboard</h1><p>Local historical snapshot. No model calls, network requests, or interactive execution.</p>"""
    body += "<p>Showing "+str(len(rows))+" of "+str(data["matched"])+" matching tasks; counts below cover displayed rows only. Scan limited: "+esc(data["scan_limited"])+".</p>"
    body += '<div class="stats">'+cards+'</div><h2>Task history</h2><div class="scroll"><table><thead><tr>'
    body += "".join("<th>"+x+"</th>" for x in ("Task ID","Phase","Primary","Workflow","Repairs","Failure categories","Lock","Updated"))
    body += "</tr></thead><tbody>"+table+"</tbody></table></div>"
    body += "<footer>Historical outcomes are not proof of current verification or a model ranking. Use <code>nova report TASK_ID</code> to inspect metadata.</footer></body></html>"
    # Exclusive creation: never replace a user's file.
    with output.open("x", encoding="utf-8") as file:
        file.write(body)
    return {"output": str(output), "displayed": len(rows), "matched": data["matched"],
            "scan_limited": data["scan_limited"], "historical": True}


def execution_summary(state):
    """Keep the run ID even if optional reporting fails after execution."""
    result = {k: state.get(k) for k in ("id", "phase", "branch", "workspace",
              "reason", "round", "routing", "escalation", "last_call", "context_bytes")}
    try:
        folder = Path(state["workspace"]).parent
        result["task_folder"] = str(folder)
        if folder.name != safe_id(state["id"]):
            raise ValueError("task folder mismatch")
        result["report"] = report(state["repository"], folder.parent, state["id"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, Blocked):
        result["report"] = {"note": "Report unavailable; inspect retained task with nova report/trace. Do not retry execution."}
    return result
