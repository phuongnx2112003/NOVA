import argparse
import os
import json
import shutil
import subprocess
from pathlib import Path
from .core import Blocked, start, execute
from . import __version__
from .native import install, submit, package, record_hook, hook_config
from .routing import resolve
from .context import DEFAULT_BUDGET, build_context, checkpoint, symbols, impact
from .native import root_for, profile
from .learning import experience, proposals, feedback, metrics, read_json
from .evolution import plan, experiment, promote, rollback
from . import modules as harness
from .readiness import readiness
from .launcher import launchers
from .dx import onboard, task, tasks, report, dashboard, PHASES, execution_summary
from .delivery import deliver
from .evaluation import evaluate
from .environment import project_status, open_client
from .collaboration import preview as collaboration_preview, collaborate
from .telemetry import trace, project_usage, compare_traces, budget_check, export_html
from . import governance as gov


def main():
    parser = argparse.ArgumentParser(prog="nova")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run")
    run.add_argument("requirement")
    run.add_argument("--repo", type=Path, default=Path.cwd())
    run.add_argument("--accept", action="append", required=True)
    run.add_argument("--check", action="append", required=True, help='JSON argv, e.g. ["python","-m","unittest"]')
    run.add_argument("--primary", choices=["auto", "claude", "codex"], default="auto")
    run.add_argument("--prefer", choices=["claude", "codex"], default="claude")
    run.add_argument("--mode", choices=["auto", "fast", "standard", "deep"], default="auto")
    run.add_argument("--repairs", type=int, default=2)
    run.add_argument("--timeout", type=int, default=600)
    run.add_argument("--context-bytes", type=int, default=DEFAULT_BUDGET)
    run.add_argument("--verification", type=Path, help="Trusted verification policy JSON file")
    for name in ("resume", "status"):
        sub.add_parser(name).add_argument("folder", type=Path)
    sub.add_parser("doctor")
    governance = sub.add_parser("governance",help="Inspect local policy and audit chain")
    actions = governance.add_subparsers(dest="governance_action",required=True)
    p = actions.add_parser("show")
    p.add_argument("--repo",type=Path,default=Path.cwd())
    p = actions.add_parser("audit")
    p.add_argument("folder",type=Path)
    p = sub.add_parser("trace", help="Read sanitized historical agent/check telemetry")
    p.add_argument("folder", type=Path)
    p = sub.add_parser("compare-traces", help="Compare two task traces with matching contracts")
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p = sub.add_parser("observe", help="Aggregate project-local usage and timing")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--runs-dir", type=Path, default=Path.home()/".nova"/"runs")
    p.add_argument("--collaborations-dir", type=Path, default=Path.home()/".nova"/"collaborations")
    p.add_argument("--max-observed-tokens", type=int, help="Post-run audit threshold; not a live quota cap")
    p.add_argument("--html", type=Path, help="Export sanitized offline HTML to a new file")
    collab = sub.add_parser("collaborate", help="Approved multi-agent DAG execution")
    actions = collab.add_subparsers(dest="collaboration_action", required=True)
    for action in ("plan", "run"):
        p = actions.add_parser(action)
        p.add_argument("--repo", type=Path, default=Path.cwd())
        p.add_argument("--spec", type=Path, required=True)
        if action == "run":
            p.add_argument("--approve", required=True)
            p.add_argument("--output", type=Path)
    p = actions.add_parser("status")
    p.add_argument("folder", type=Path)
    p = sub.add_parser("onboard", help="Preview project setup and optional explicit installation")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--apply", action="store_true")
    p.add_argument("--hooks", action="store_true")
    p.add_argument("--check", action="append", help="Explicit trusted check as JSON argv")
    p = sub.add_parser("task", help="Preview or execute an approved task using project defaults")
    p.add_argument("requirement")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--accept", action="append", required=True)
    p.add_argument("--check", action="append", help="Override checks using JSON argv")
    p.add_argument("--primary", choices=["auto", "claude", "codex"])
    p.add_argument("--mode", choices=["auto", "fast", "standard", "deep"])
    p.add_argument("--prefer", choices=["claude", "codex"])
    p.add_argument("--approve", help="Exact approval_request from a previous preview")
    p.add_argument("--verification", type=Path, help="Explicit reviewed verification JSON (including criterion_checks)")
    p = sub.add_parser("deliver", help="Preview or stage the exact verified candidate; no commit or merge")
    p.add_argument("task_id")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--runs-dir", type=Path, default=Path.home()/".nova"/"runs")
    p.add_argument("--approve", help="Exact delivery approval from a reviewed preview")
    p = sub.add_parser("evaluate", help="Preview or run separately approved external holdout in local Docker")
    p.add_argument("task_id")
    p.add_argument("--repo",type=Path,default=Path.cwd())
    p.add_argument("--runs-dir",type=Path,default=Path.home()/".nova"/"runs")
    p.add_argument("--suite",type=Path,required=True)
    p.add_argument("--approve",help="Exact evaluation approval from preview")
    for name in ("tasks", "report", "dashboard"):
        p = sub.add_parser(name, help={"tasks": "List local project tasks",
             "report": "Read historical task metadata by ID",
             "dashboard": "Export a private offline HTML dashboard"}[name])
        p.add_argument("--repo", type=Path, default=Path.cwd())
        p.add_argument("--runs-dir", type=Path, default=Path.home()/".nova"/"runs")
        if name == "report":
            p.add_argument("task_id")
        else:
            p.add_argument("--limit", type=int, default=30 if name == "tasks" else 100)
        if name == "tasks":
            p.add_argument("--phase", choices=PHASES)
        if name == "dashboard":
            p.add_argument("--output", type=Path, required=True)
    sub.add_parser("readiness", help="Probe CLI versions and optional dependencies without model calls")
    evolve = sub.add_parser("evolve", help="Controlled local harness experiments")
    actions = evolve.add_subparsers(dest="evolution_action", required=True)
    p = actions.add_parser("plan", help="Build a reviewable experiment plan without model calls")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--suite", type=Path, required=True)
    p.add_argument("--algorithm", choices=["mcts", "linucb", "grid"], default="mcts")
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--repetitions", type=int, default=2)
    p.add_argument("--modules",action="store_true",help="Search built-in module compositions instead of routing knobs")
    p.add_argument("--objective",choices=["latency","tokens"],default="latency")
    p.add_argument("--runs-dir", type=Path, default=Path.home()/".nova"/"runs")
    p = actions.add_parser("propose",help="Analyze historical failure signals without model calls")
    p.add_argument("--repo",type=Path,default=Path.cwd())
    p.add_argument("--runs-dir",type=Path,default=Path.home()/".nova"/"runs")
    p = actions.add_parser("registry",help="Inspect closed module registry")
    p = actions.add_parser("run", help="Execute explicitly approved benchmark plan")
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--approve", required=True)
    p.add_argument("--output", type=Path, required=True)
    for action in ("promote", "rollback"):
        p = actions.add_parser(action)
        p.add_argument("--output", type=Path, required=True)
        p.add_argument("--approve", required=True)
    sub.add_parser("experience", help="Read metadata-only task experience").add_argument("folder", type=Path)
    sub.add_parser("learn", help="Generate draft lessons without changing memory").add_argument("folder", type=Path)
    human = sub.add_parser("feedback", help="Record explicit human feedback")
    human.add_argument("folder", type=Path)
    human.add_argument("--outcome", choices=["accepted", "rejected", "needs_changes"], required=True)
    human.add_argument("--rating", type=int)
    human.add_argument("--preference", help="Optional project preference; do not include secrets")
    stats = sub.add_parser("metrics", help="Aggregate local task outcomes for one repository")
    stats.add_argument("--repo", type=Path, default=Path.cwd())
    stats.add_argument("--runs-dir", type=Path, default=Path.home() / ".nova" / "runs")
    sub.add_parser("evidence", help="Read historical verification evidence").add_argument("folder", type=Path)
    p = sub.add_parser("symbols", help="Search bounded structural source symbols")
    p.add_argument("query")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--limit", type=int, default=30)
    p = sub.add_parser("impact", help="Inspect one-hop static import relationships")
    p.add_argument("path")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    context = sub.add_parser("context", help="Inspect bounded local context without calling agents")
    context.add_argument("requirement")
    context.add_argument("--repo", type=Path, default=Path.cwd())
    context.add_argument("--accept", action="append", default=[])
    context.add_argument("--budget", type=int)
    context.add_argument("--role", choices=["planner", "builder", "reviewer"], default="planner")
    context.add_argument("--show-text", action="store_true")
    sub.add_parser("handoff", help="Read a portable task checkpoint").add_argument("folder", type=Path)
    route = sub.add_parser("route", help="Explain routing without launching an agent")
    route.add_argument("requirement")
    route.add_argument("--accept", action="append", default=[])
    route.add_argument("--primary", choices=["auto", "claude", "codex"], default="auto")
    route.add_argument("--mode", choices=["auto", "fast", "standard", "deep"], default="auto")
    route.add_argument("--prefer", choices=["claude", "codex"], default="claude")
    for name in ("init", "sync"):
        p = sub.add_parser(name)
        p.add_argument("--repo", type=Path, default=Path.cwd())
        p.add_argument("--hooks", action="store_true")
        p.add_argument("--preview", action="store_true")
    p = sub.add_parser("inspect", help="Read project configuration, blockers and candidate history")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p = sub.add_parser("open", help="Open a native client with session-scoped NOVA MCP configuration")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--client", choices=("codex","claude"), default="codex")
    p.add_argument("--enable-execution", action="store_true", help="Opt in to scoped host execution; require per-call user confirmation")
    p.add_argument("--only", choices=("codex","claude"), help="Explicit single-provider session; FAST only if policy permits")
    p.add_argument("--preview", action="store_true", help="Show launch plan; do not start client or create storage")
    p = sub.add_parser("submit")
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--request", type=Path, required=True)
    p.add_argument("--preview", action="store_true")
    p.add_argument("--expect-route", help="Approved primary:mode from preview")
    p.add_argument("--expect-request", help="SHA-256 approval_request from preview")
    p = sub.add_parser("package")
    p.add_argument("--agent", choices=["claude", "codex"], required=True)
    p.add_argument("--output", type=Path, required=True)
    for name in ("hook", "hook-config"):
        sub.add_parser(name).add_argument("--agent", choices=["claude", "codex"], required=True)
    p = sub.add_parser("launcher", help="Preview or install user-local POSIX launchers for this virtual environment")
    p.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        if os.environ.get("NOVA_INTERNAL") == "1" and (
            args.action in ("run", "resume", "submit", "init", "sync", "package", "feedback",
                            "onboard", "task", "launcher", "deliver", "open", "evaluate")
            or (args.action == "evolve" and args.evolution_action in ("run", "promote", "rollback"))
            or (args.action == "collaborate" and args.collaboration_action == "run")
        ):
            raise Blocked("nested NOVA operation from a worker is prohibited")
        if args.action == "inspect":
            print(json.dumps(project_status(root_for(args.repo)),ensure_ascii=False,indent=2))
            return 0
        if args.action == "open":
            return open_client(args.repo,args.client,args.enable_execution,args.only,args.preview)
        if args.action == "evaluate":
            result=evaluate(args.repo,args.runs_dir,args.task_id,args.suite,args.approve)
            print(json.dumps(result,indent=2,ensure_ascii=True))
            return 0 if result["status"] in ("PREVIEW","PASS") else 1
        if args.action == "deliver":
            print(json.dumps(deliver(args.repo, args.runs_dir, args.task_id, args.approve), indent=2))
            return 0
        if args.action == "launcher":
            print(json.dumps(launchers(args.apply), indent=2))
            return 0
        if args.action == "governance":
            result = ({**gov.load(root_for(args.repo)),"constitution":list(gov.CONSTITUTION),
                       "os_isolation_available":False} if args.governance_action=="show"
                      else gov.audit_report(args.folder))
            print(json.dumps(result,ensure_ascii=True,indent=2))
            return 0
        if args.action in ("trace","compare-traces","observe"):
            if args.action == "trace":
                result = trace(args.folder)
            elif args.action == "compare-traces":
                result = compare_traces(args.baseline,args.candidate)
            else:
                result = project_usage(root_for(args.repo),args.runs_dir,args.collaborations_dir)
                if args.max_observed_tokens is not None:
                    result["budget_audit"] = budget_check(result,args.max_observed_tokens)
                if args.html:
                    result["html"] = export_html(result,root_for(args.repo),args.html)
            print(json.dumps(result,ensure_ascii=True,indent=2))
            return 1 if result.get("budget_audit",{}).get("status") in ("EXCEEDED","UNKNOWN") else 0
        if args.action == "collaborate":
            if args.collaboration_action == "plan":
                result = collaboration_preview(args.repo,args.spec)
            elif args.collaboration_action == "run":
                result = collaborate(args.repo,args.spec,args.approve,args.output)
            else:
                result = read_json(args.folder/"report.json")
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 1 if args.collaboration_action == "run" and result["phase"] != "verified" else 0
        if args.action in ("onboard", "task", "tasks", "report", "dashboard"):
            if args.action == "onboard":
                result = onboard(args.repo, args.apply,
                                 [json.loads(x) for x in args.check] if args.check else None, args.hooks)
            elif args.action == "task":
                result = task(args.repo, args.requirement, args.accept, args.primary, args.mode,
                              args.prefer, [json.loads(x) for x in args.check] if args.check else None,
                              args.approve, read_json(args.verification) if args.verification else None)
                if args.approve is not None:
                    result = execution_summary(result)
            elif args.action == "tasks":
                result = tasks(args.repo, args.runs_dir, args.phase, args.limit)
            elif args.action == "report":
                result = report(args.repo, args.runs_dir, args.task_id)
            else:
                result = dashboard(args.repo, args.runs_dir, args.output, args.limit)
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 1 if args.action == "task" and ((args.approve is not None and result["phase"] != "verified") or (args.approve is None and not result["approval_request"])) else 0
        if args.action == "evolve":
            if args.evolution_action == "plan":
                result = plan(args.repo, args.suite, args.algorithm, args.trials, args.repetitions, args.runs_dir,args.modules,args.objective)
            elif args.evolution_action == "propose":
                root=root_for(args.repo)
                result=harness.hypotheses(metrics(root,args.runs_dir),profile(root)["modules"])
            elif args.evolution_action == "registry":
                result={"registry":harness.REGISTRY,"sha256":harness.registry_hash(),"defaults":harness.DEFAULT_MODULES}
            elif args.evolution_action == "run":
                result = experiment(read_json(args.plan), args.approve, args.output)
            elif args.evolution_action == "promote":
                result = promote(args.output, args.approve)
            else:
                result = rollback(args.output, args.approve)
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0
        if args.action == "hook":
            try:
                record_hook(args.agent)
            except (OSError, ValueError):
                pass  # Optional telemetry must not block interactive sessions.
            return 0
        if args.action == "hook-config":
            print(json.dumps(hook_config(args.agent), indent=2))
            return 0
        if args.action in ("init", "sync"):
            print(json.dumps(install(args.repo, args.hooks, preview=args.preview), indent=2))
            return 0
        if args.action == "package":
            print(json.dumps(package(args.output, args.agent), indent=2))
            return 0
        if args.action in ("symbols", "impact"):
            root = root_for(args.repo)
            result = symbols(root, args.query, args.limit) if args.action == "symbols" else impact(root, args.path)
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0
        if args.action == "context":
            root = root_for(args.repo)
            config=profile(root)
            budget = config["context_bytes"] if args.budget is None else args.budget
            pack = build_context(root, args.requirement, args.accept, harness.context_budget(config["modules"],args.role,budget), args.role)
            pack["modules"]=config["modules"]
            if not args.show_text:
                pack.pop("text")
            print(json.dumps(pack, ensure_ascii=True, indent=2))
            return 0
        if args.action in ("experience", "learn", "feedback", "metrics"):
            if args.action == "experience":
                result = experience(read_json(args.folder / "state.json"))
            elif args.action == "learn":
                result = proposals(args.folder)
            elif args.action == "feedback":
                result = feedback(args.folder, args.outcome, args.rating, args.preference)
            else:
                result = metrics(root_for(args.repo), args.runs_dir)
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0
        if args.action == "evidence":
            result = {}
            for name in ("security", "evidence", "verification"):
                path = args.folder / (name + ".json")
                result[name] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0
        if args.action == "handoff":
            state = json.loads((args.folder / "state.json").read_text(encoding="utf-8"))
            print(json.dumps(checkpoint(state), ensure_ascii=True, indent=2))
            return 0
        if args.action == "route":
            decision = resolve(args.requirement, args.accept, args.primary, args.mode, args.prefer)
            print(json.dumps(decision, ensure_ascii=False, indent=2))
            return 0 if not decision["blockers"] and not decision["missing_agents"] else 1
        if args.action == "submit":
            state = submit(args.repo, args.request, args.preview, args.expect_route, args.expect_request)
            print(json.dumps(state if args.preview else execution_summary(state), indent=2, ensure_ascii=False))
            return 0 if (args.preview and state["approval_request"]) or (not args.preview and state["phase"] == "verified") else 1
        if args.action == "readiness":
            result = readiness(Path.cwd())
            print(json.dumps(result, indent=2))
            return 0 if result["ready_for_smoke_test"] else 1
        if args.action == "doctor":
            found = {name: shutil.which(name) for name in ("git", "claude", "codex")}
            print(json.dumps(found, indent=2))
            return 0 if all(found.values()) else 1
        if args.action == "run":
            folder = start(args.repo, args.requirement, args.accept,
                           [json.loads(s) for s in args.check], args.primary, args.mode,
                           args.repairs, args.timeout, preferred=args.prefer, context_bytes=args.context_bytes,
                           verification=json.loads(args.verification.read_text(encoding="utf-8")) if args.verification else None)
            print(f"Task folder: {folder}", flush=True)
            state = execute(folder)
        elif args.action == "resume":
            state = execute(args.folder)
        else:
            state = json.loads((args.folder / "state.json").read_text(encoding="utf-8"))
        print(json.dumps({k: state.get(k) for k in ("id", "phase", "branch", "workspace", "reason", "round", "routing", "escalation", "last_call", "context_bytes")}, indent=2))
        return 0 if state["phase"] == "verified" else 1
    except (Blocked, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(f"NOVA blocked: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
