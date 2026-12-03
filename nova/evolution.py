"""Opt-in, local, bounded configuration experiments and human-controlled promotion.

The experiment suite and its checks are trusted human inputs. This is not a sandbox,
a hidden benchmark service, or an autonomous source-code mutation engine.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from itertools import product
from pathlib import Path
from . import __version__
from .core import Blocked, git, start, execute, validate_checks, save, snapshot
from .native import profile, root_for, target, write, pretty
from .context import validate_budget
from .learning import metrics, read_json
from .routing import classify, resolve
from .verification import policy
from .search import TreeSearch, LinearUCB
from . import governance as gov
from . import modules as harness

KNOBS = ("context_bytes", "preferred", "mode")
MAX_TASK_RUNS = 96


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def bytes_digest(value):
    return hashlib.sha256(value).hexdigest()


def human_only():
    if os.environ.get("NOVA_INTERNAL") == "1":
        raise Blocked("evolution execution and promotion must be initiated by the human")


def profile_bytes(root):
    p = target(Path(root), ".nova/profile.json")
    if not p.is_file():
        raise Blocked("run nova init and review the project profile first")
    raw = p.read_bytes()
    if len(raw) > 128000:
        raise Blocked("profile too large")
    return p, raw


def ensure_clean(root, commit=None):
    if git(root, "status", "--porcelain"):
        raise Blocked("benchmark repository must have a clean checkout: " + str(root))
    head = git(root, "rev-parse", "HEAD")
    if commit is not None and head != commit:
        raise Blocked("benchmark baseline changed: " + str(root))
    return head


def load_suite(path):
    path = Path(path).resolve()
    data = read_json(path, 256000)
    if not isinstance(data, dict) or set(data) != {"cases"} or not isinstance(data["cases"], list):
        raise ValueError("suite must contain a cases array")
    if not 4 <= len(data["cases"]) <= 12:
        raise ValueError("suite requires 4..12 cases, at least two per split")
    cases, ids, tasks = [], set(), set()
    for c in data["cases"]:
        if not isinstance(c, dict) or set(c) != {"id", "split", "repo", "commit", "requirement", "criteria", "checks", "verification"}:
            raise ValueError("case requires id, split, repo, commit, requirement, criteria, checks, verification")
        if not isinstance(c["id"], str) or not c["id"].strip() or c["id"] in ids or c["split"] not in ("dev", "holdout"):
            raise ValueError("invalid or duplicate case id/split")
        ids.add(c["id"])
        if not isinstance(c["requirement"], str) or not c["requirement"].strip() or not isinstance(c["criteria"], list) or not c["criteria"] or any(not isinstance(x, str) or not x.strip() for x in c["criteria"]):
            raise ValueError("case needs requirement and criteria")
        if not isinstance(c["repo"], str) or not isinstance(c["commit"], str) or len(c["commit"]) not in (40, 64):
            raise ValueError("case requires a repository path and full Git commit hash")
        root = root_for(path.parent / c["repo"])
        head = ensure_clean(root, c["commit"])
        key = (str(root), head, " ".join(c["requirement"].casefold().split()))
        if key in tasks:
            raise ValueError("duplicate benchmark task across suite")
        tasks.add(key)
        validate_checks(c["checks"])
        v = policy(c["verification"], len(c["criteria"]), len(c["checks"]))
        if not v["criterion_checks"]:
            raise ValueError("benchmark requires explicit check mapping for every criterion")
        if not isinstance(c["verification"], dict) or not c["verification"].get("protected_paths"):
            raise ValueError("benchmark must name protected test paths")
        for protected in c["verification"]["protected_paths"]:
            git(root, "cat-file", "-e", head + ":" + protected)
        cases.append({**c, "repo": str(root), "commit": head, "verification": v})
    if any(sum(c["split"] == split for c in cases) < 2 for split in ("dev", "holdout")):
        raise ValueError("need at least two distinct tasks per split")
    return cases


def candidates(base, failures, module_search=False):
    """MESH-inspired composition from a closed registry of executable knobs."""
    budget = base["context_bytes"]
    budgets = [0] if budget == 0 else sorted({budget, max(1000, budget//2), min(48000, max(12000, budget*2))})
    prefs = ["claude", "codex"] if base["primary"] == "auto" else [base["preferred"]]
    # Never weaken the baseline workflow; only consider DEEP as an alternative.
    modes = sorted({base["mode"], "deep"})
    items = [{**base, "context_bytes": b, "preferred": p, "mode": m}
             for b,p,m in product(budgets, prefs, modes)]
    # Preserve active module choices even for legacy knob-only experiments.
    if "modules" in base:
        items = [{**c,"modules":base["modules"]} for c in items]
    if module_search:
        if "modules" not in base:
            raise ValueError("module search requires an explicit baseline composition")
        # Closed combinatorial search: seven alternative compositions, fixed baseline knobs.
        items = [{**base,"modules":m} for m in harness.variants(base["modules"])]
    items = [c for c in items if c != base]
    # Evidence-informed ordering is a hypothesis, not a diagnosed root cause.
    def priority(c):
        return (int(bool(failures.get("review_failed") or failures.get("check_failed")) and c["mode"] == "deep")
                + int(bool(failures.get("timeout")) and c["context_bytes"] < budget))
    return sorted(items, key=lambda c: (-(priority(c)+ (harness.priority(c["modules"],base["modules"],failures) if module_search else 0)), digest(c)))


def governed_candidates(base, failures, cases, project_policy, module_search=False):
    """Only search configurations permitted for every approved benchmark case."""
    def permitted(config):
        for case in cases:
            case_policy = gov.load(case["repo"])["policy"]
            gov.allow_operation(case_policy,"evolution")
            route = resolve(case["requirement"],case["criteria"],config["primary"],
                            config["mode"],config["preferred"],
                            availability={"claude":True,"codex":True})
            for p in (project_policy,case_policy):
                gov.validate_task(p,route,case["checks"],case["verification"],
                                  config["repairs"],config["timeout"],config["context_bytes"])
    permitted(base)
    result=[]
    for candidate in candidates(base,failures,module_search):
        try:
            permitted(candidate)
        except gov.Denied:
            continue
        result.append(candidate)
    return result


def plan(repo, suite, algorithm="mcts", trials=3, repetitions=2, runs_dir=None, module_search=False, objective="latency"):
    root = root_for(repo)
    _, raw = profile_bytes(root)
    p = profile(root)
    if algorithm not in ("mcts", "linucb", "grid"):
        raise ValueError("unknown search algorithm")
    if objective not in ("latency","tokens"):
        raise ValueError("unknown experiment objective")
    if type(trials) is not int or not 1 <= trials <= 8 or type(repetitions) is not int or not 1 <= repetitions <= 3:
        raise ValueError("trials 1..8, repetitions 1..3")
    validate_budget(p["context_bytes"])
    if p["primary"] not in ("auto", "claude", "codex") or p["preferred"] not in ("claude", "codex") or p["mode"] not in ("auto", "fast", "standard", "deep"):
        raise ValueError("invalid profile route")
    if type(p["repairs"]) is not int or not 0 <= p["repairs"] <= 5 or type(p["timeout"]) is not int or not 1 <= p["timeout"] <= 3600:
        raise ValueError("invalid profile resource limits")
    base = {k:p[k] for k in (*KNOBS, "primary", "repairs", "timeout","modules")}
    cases = load_suite(suite)
    governance = gov.load(root)
    case_policies = {c["repo"]:gov.load(c["repo"])["sha256"] for c in cases}
    for c in cases:
        c["verification"] = gov.apply_verification(governance["policy"],gov.apply_verification(gov.load(c["repo"])["policy"],c["verification"]))
    observations = metrics(root, runs_dir or Path.home()/".nova"/"runs")
    pool = governed_candidates(base, observations["failure_task_counts"],cases,governance["policy"],module_search)
    if not pool:
        raise Blocked("no alternatives within the approved configuration space")
    trials = min(trials, len(pool))
    count = repetitions*((1+trials)*sum(c["split"] == "dev" for c in cases)
                         + 2*sum(c["split"] == "holdout" for c in cases))
    if count > MAX_TASK_RUNS:
        raise ValueError("experiment exceeds 96 task runs; reduce trials/repetitions/cases")
    gov.validate_experiment(governance["policy"],cases,count)
    value = {"version": 1, "harness_version": __version__, "project": str(root),
             "governance_sha256":governance["sha256"],"case_policies":case_policies,
             "profile_sha256": bytes_digest(raw), "baseline": base, "candidates": pool,
             "module_search":module_search,"module_registry_sha256":harness.registry_hash(), "objective":objective,
             "cases": cases, "algorithm": algorithm, "trials": trials, "repetitions": repetitions,
             "max_task_runs": count, "failure_task_counts": observations["failure_task_counts"],
             "provider_notice": "Candidates may use both Claude and Codex. Live runs require explicit approval and authorized code sharing."}
    return {"plan": value, "approval": digest(value)}


def actual_trial(case, config, runs_dir):
    from .telemetry import calls_from, summarize
    ensure_clean(case["repo"], case["commit"])
    route = resolve(case["requirement"], case["criteria"], config["primary"], config["mode"], config["preferred"])
    if route["blockers"] or route["missing_agents"]:
        raise Blocked("benchmark route unavailable or prohibited for " + case["id"])
    begin = time.monotonic()
    folder = start(case["repo"], case["requirement"], case["criteria"], case["checks"],
                   config["primary"], config["mode"], config["repairs"], config["timeout"],
                   home=runs_dir, preferred=config["preferred"], context_bytes=config["context_bytes"],
                   expected_route=route["primary"]+":"+route["mode"],
                   verification=case["verification"], modules=config.get("modules",{}))
    state = execute(folder)
    return {"verified": state["phase"] == "verified", "seconds": round(time.monotonic()-begin, 3),
            "task_id": state["id"], "phase": state["phase"],
            "usage_summary": summarize(calls_from(state))}


def summary(rows):
    usage = [r["usage_summary"] for r in rows if isinstance(r.get("usage_summary"),dict)]
    result = {"verified": sum(r["verified"] for r in rows), "total": len(rows),
              "seconds": round(sum(r["seconds"] for r in rows), 3)}
    if usage:
        result["usage_coverage"] = {"trials_with_summary":len(usage),"trials":len(rows),
            "calls":sum(u["calls"] for u in usage)}
        for key in ("total_tokens","estimated_cost_usd","context_bytes"):
            observed = [u[key]["observed"] for u in usage if u[key]["observed"] is not None]
            result["usage_coverage"][key] = {"observed":round(sum(observed),9) if observed else None,
                "known_calls":sum(u[key]["known_calls"] for u in usage)}
    return result


def token_total(rows):
    """Return full recorded token coverage only, not an estimated total."""
    if not rows:
        return None
    tokens=0
    for row in rows:
        u=row.get("usage_summary")
        if not isinstance(u,dict):
            return None
        n=u.get("calls")
        metric=u.get("total_tokens")
        if (type(n) is not int or n<=0 or u.get("completed")!=n
                or any(u.get(k)!=0 for k in ("failed","interrupted","running"))
                or not isinstance(metric,dict) or metric.get("known_calls")!=n
                or type(metric.get("observed")) is not int or metric["observed"]<0):
            return None
        tokens+=metric["observed"]
    return tokens


def reward(rows, objective="latency"):
    s = summary(rows)
    # Quality dominates; time term cannot outweigh a single failure for <=36 rows.
    if objective=="tokens":
        value=token_total(rows)
        if value is None:
            raise Blocked("token objective requires complete recorded usage")
        return s["verified"]/s["total"] - 0.001*min(1.0,value/max(1,s["total"])/1000000)
    return s["verified"]/s["total"] - 0.001*min(1.0, s["seconds"]/max(1,s["total"])/600)


def gate(baseline, candidate, repetitions, objective="latency"):
    a, b = summary(baseline), summary(candidate)
    pairs = {(r["case"],r["repeat"]):r for r in baseline}
    other = {(r["case"],r["repeat"]):r for r in candidate}
    aligned = (len(pairs) == len(baseline) and len(other) == len(candidate)
               and pairs.keys() == other.keys() and bool(pairs))
    regression = not aligned or any(r["verified"] and not other[k]["verified"] for k,r in pairs.items())
    improvement = b["verified"] > a["verified"]
    speed = (a["verified"] == b["verified"] == a["total"] == b["total"]
             and a["seconds"] > 0 and b["seconds"] <= a["seconds"]*0.90)
    ta,tb=token_total(baseline),token_total(candidate)
    token_saving=(ta is not None and tb is not None and ta>0 and tb*10<=ta*9
                  and a["verified"]==b["verified"]==a["total"]==b["total"]
                  and a["seconds"]>0 and b["seconds"]<=a["seconds"]*1.10)
    efficiency=(speed if objective=="latency" else token_saving)
    complete=objective=="latency" or (ta is not None and tb is not None)
    passed = repetitions >= 2 and not regression and complete and (improvement or efficiency) and b["verified"] == b["total"]
    return {"eligible": passed, "baseline": a, "candidate": b, "regression": regression,
            "quality_improved": improvement, "elapsed_improved_10pct": speed,
            "objective":objective,"token_improved_10pct_with_latency_guard":token_saving,
            "complete_observed_tokens":{"baseline":ta,"candidate":tb},
            "note": "Small-sample screening, not statistical proof. All candidate holdout tasks must verify; no paired regression."}


def validate_plan(p):
    if p["harness_version"] != __version__ or p["version"] != 1:
        raise Blocked("plan was created by a different NOVA version")
    gov.validate_experiment(gov.ensure_live(p["project"],p["governance_sha256"]),p["cases"],p["max_task_runs"])
    for c in p["cases"]:
        gov.ensure_live(c["repo"],p["case_policies"][c["repo"]])
    _, raw = profile_bytes(p["project"])
    if bytes_digest(raw) != p["profile_sha256"]:
        raise Blocked("project profile changed since plan")
    base = p["baseline"]
    live = profile(Path(p["project"]))
    if base != {k: live[k] for k in (*KNOBS, "primary", "repairs", "timeout","modules")}:
        raise Blocked("baseline mismatch")
    if type(p.get("module_search")) is not bool or p.get("module_registry_sha256")!=harness.registry_hash():
        raise Blocked("module registry or search mode changed")
    if p["candidates"] != governed_candidates(base,p["failure_task_counts"],p["cases"],gov.load(p["project"])["policy"],p["module_search"]):
        raise Blocked("candidate registry mismatch")
    if not 1 <= p["trials"] <= min(8,len(p["candidates"])) or not 1 <= p["repetitions"] <= 3:
        raise Blocked("invalid experiment budget")
    count = p["repetitions"]*((1+p["trials"])*sum(c["split"]=="dev" for c in p["cases"])
                              +2*sum(c["split"]=="holdout" for c in p["cases"]))
    if count != p["max_task_runs"] or count > MAX_TASK_RUNS:
        raise Blocked("invalid task run budget")
    if p["algorithm"] not in ("mcts", "linucb", "grid") or p.get("objective") not in ("latency","tokens"):
        raise Blocked("invalid search algorithm or objective")
    if not 4 <= len(p["cases"]) <= 12 or any(sum(c["split"] == split for c in p["cases"]) < 2 for split in ("dev", "holdout")):
        raise Blocked("invalid benchmark splits")
    for c in p["cases"]:
        ensure_clean(c["repo"], c["commit"])


def experiment(document, approval, output, runner=actual_trial):
    human_only()
    p = document["plan"]
    if digest(p) != approval or document["approval"] != approval:
        raise Blocked("plan approval hash mismatch")
    validate_plan(p)
    output = Path(output).resolve()
    for root in [p["project"]] + [c["repo"] for c in p["cases"]]:
        if output.is_relative_to(Path(root).resolve()):
            raise Blocked("experiment output must be outside project/benchmark repositories")
    # Fail early on an unavailable/prohibited baseline before any paid calls.
    if runner is actual_trial:
        for case in p["cases"]:
            for config in [p["baseline"]] + p["candidates"]:
                route = resolve(case["requirement"], case["criteria"], config["primary"],
                                config["mode"], config["preferred"])
                if route["blockers"] or route["missing_agents"]:
                    raise Blocked("benchmark configuration unavailable or prohibited for " + case["id"])
    output.mkdir(parents=True, exist_ok=False)
    save(output/"plan.json", document)
    gov.audit(output,p["governance_sha256"],"experiment_start","allow")
    rows = []
    def evaluate(config, label, split):
        result = []
        for case in p["cases"]:
            if case["split"] != split:
                continue
            for repeat in range(p["repetitions"]):
                if len(rows) >= p["max_task_runs"]:
                    raise Blocked("task run budget exhausted")
                gov.ensure_live(p["project"],p["governance_sha256"])
                gov.ensure_live(case["repo"],p["case_policies"][case["repo"]])
                route = resolve(case["requirement"],case["criteria"],config["primary"],config["mode"],config["preferred"])
                gov.validate_task(gov.load(p["project"])["policy"],route,case["checks"],case["verification"],config["repairs"],config["timeout"],config["context_bytes"])
                gov.audit(output,p["governance_sha256"],"benchmark_trial","allow")
                r = runner(case, config, output/"runs")
                if type(r.get("verified")) is not bool or type(r.get("seconds")) not in (float, int) or not 0 <= r["seconds"] < float("inf"):
                    raise Blocked("invalid trial observation")
                row = {**r, "candidate": label, "split": split, "case": case["id"], "repeat": repeat}
                result.append(row)
                rows.append(row)
                save(output/"trials.json", rows)
        if p["objective"]=="tokens" and token_total(result) is None:
            raise Blocked("token objective requires complete recorded usage; inspect retained trials")
        return result
    base_dev = evaluate(p["baseline"], "baseline", "dev")
    pool = p["candidates"]
    fraction = sum(classify(c["requirement"],c["criteria"])["recommended_mode"]=="deep"
                   for c in p["cases"] if c["split"]=="dev")/sum(c["split"]=="dev" for c in p["cases"])
    search = TreeSearch(pool) if p["algorithm"]=="mcts" else LinearUCB(pool, fraction) if p["algorithm"]=="linucb" else None
    scores = []
    for step in range(p["trials"]):
        i = search.choose() if search else step
        result = evaluate(pool[i], str(i), "dev")
        score = reward(result,p["objective"])
        if search:
            search.observe(i, score)
        scores.append({"index": i, "reward": score, "observed_tokens":token_total(result), **summary(result)})
    winner = max(scores, key=lambda s: (s["verified"],
        -s["observed_tokens"] if p["objective"]=="tokens" else -s["seconds"], -s["seconds"], -s["index"]))
    # Freeze winner before any holdout run. No candidate search sees holdout rewards.
    selection={"winner":winner["index"],"baseline_dev":summary(base_dev),"scores":scores,"objective":p["objective"]}
    save(output/"selection.json",selection)
    base_holdout = evaluate(p["baseline"], "baseline", "holdout")
    win_holdout = evaluate(pool[winner["index"]], str(winner["index"]), "holdout")
    result = {"version": 1, "plan_sha256": approval, "winner": winner["index"],
              "candidate": pool[winner["index"]], "dev_scores": scores, "baseline_dev": summary(base_dev),
              "gate": gate(base_holdout, win_holdout, p["repetitions"],p["objective"]),
              "selection_sha256":digest(selection),
              "trials_sha256": digest(rows), "runs": len(rows)}
    result["governance_audit_head"] = gov.audit(output,p["governance_sha256"],"experiment_complete","allow")
    save(output/"report.json", result)
    return {"report": result, "approval": digest(result)}


def promote(output, approval):
    human_only()
    output = Path(output).resolve()
    document = read_json(output/"plan.json")
    p = document["plan"]
    report = read_json(output/"report.json")
    rows = read_json(output/"trials.json")
    if digest(report) != approval or digest(p) != report["plan_sha256"] or digest(rows) != report["trials_sha256"]:
        raise Blocked("report/plan/trial hash mismatch")
    validate_plan(p)
    index = report["winner"]
    if type(index) is not int or not 0 <= index < len(p["candidates"]):
        raise Blocked("invalid winner")
    selection=read_json(output/"selection.json")
    if digest(selection)!=report.get("selection_sha256") or selection["winner"]!=index or selection["objective"]!=p["objective"]:
        raise Blocked("frozen candidate selection changed")
    if len(rows) != p["max_task_runs"] or len(rows) != report["runs"]:
        raise Blocked("incomplete experiment")
    candidate = p["candidates"][index]
    a = [r for r in rows if r["split"]=="holdout" and r["candidate"]=="baseline"]
    b = [r for r in rows if r["split"]=="holdout" and r["candidate"]==str(index)]
    expected = {(c["id"],i) for c in p["cases"] if c["split"]=="holdout" for i in range(p["repetitions"])}
    if ({(r["case"],r["repeat"]) for r in a} != expected
        or {(r["case"],r["repeat"]) for r in b} != expected
        or len(a) != len(expected) or len(b) != len(expected)):
        raise Blocked("incomplete holdout results")
    # Reject ineligible experiments before inspecting their worktrees.
    if not gate(a,b,p["repetitions"],p["objective"])["eligible"] or report["candidate"] != candidate:
        raise Blocked("holdout promotion gate did not pass")
    # Ensure each holdout result refers to a distinct controller-owned task record.
    # Local files are trusted, not a cryptographic attestation or hostile sandbox.
    from .learning import safe_id
    seen = set()
    for row in a+b:
        task_id = safe_id(row["task_id"])
        if task_id in seen:
            raise Blocked("duplicate holdout task record")
        seen.add(task_id)
        folder = output/"runs"/task_id
        state = read_json(folder/"state.json")
        case = next(c for c in p["cases"] if c["id"] == row["case"])
        config = p["baseline"] if row["candidate"] == "baseline" else candidate
        if (state["id"] != task_id or state["base"] != case["commit"]
                or Path(state["repository"]).resolve() != Path(case["repo"]).resolve()
                or state["requirement"] != case["requirement"] or state["criteria"] != case["criteria"]
                or state["checks"] != case["checks"] or state.get("verification") != case["verification"]
                or state.get("modules") != config["modules"]
                or state.get("module_registry_sha256") != p["module_registry_sha256"]
                or state.get("context_bytes") != config["context_bytes"]
                or state.get("max_repairs") != config["repairs"] or state.get("timeout") != config["timeout"]
                or state.get("phase") not in ("verified", "blocked")
                or row["verified"] != (state["phase"] == "verified")):
            raise Blocked("holdout task state does not match approved case/config")
        routing = state.get("routing", {})
        if routing.get("requested_primary") != config["primary"] or routing.get("requested_mode") != config["mode"]:
            raise Blocked("holdout route does not match approved configuration")
        if p["objective"]=="tokens":
            from .telemetry import calls_from, summarize
            calls=calls_from(state)
            if len(calls)!=len(state.get("learning_calls",[])) or summarize(calls)!=row.get("usage_summary"):
                raise Blocked("holdout usage evidence changed or incomplete")
        if row["verified"]:
            evidence = read_json(folder/"verification.json")
            if evidence.get("tree") != state.get("verified_tree") or evidence.get("status") != "PASS" or not evidence.get("strict_mapping"):
                raise Blocked("holdout verification evidence missing or mismatched")
            if state.get("harness_version") != __version__:
                raise Blocked("holdout task requires current harness version")
            if Path(state["workspace"]).resolve() != folder/"workspace" or snapshot(state) != state["verified_tree"]:
                raise Blocked("holdout workspace changed")
            for name in ("security", "evidence", "review", "verification"):
                if bytes_digest((folder/(name + ".json")).read_bytes()) != state["evidence_hashes"][name]:
                    raise Blocked("holdout evidence changed")
    audit_rows = gov.audit_read(output)
    if not audit_rows or audit_rows[-1]["sha256"] != report.get("governance_audit_head"):
        raise Blocked("experiment audit head mismatch")
    gov.ensure_live(p["project"],p["governance_sha256"])
    gov.audit(output,p["governance_sha256"],"promotion_authorized","allow")
    path, raw = profile_bytes(p["project"])
    updated = json.loads(raw)
    updated.update({k:candidate[k] for k in (*KNOBS,"modules")})
    new = pretty(updated)
    receipt = {"version": 1, "project": p["project"], "before": base64.b64encode(raw).decode(),
               "before_sha256": bytes_digest(raw), "after_sha256": bytes_digest(new),
               "report_sha256": approval}
    # Preserve recovery data before applying; no overwrite of previous receipts.
    with (output/"promotion.json").open("x", encoding="utf-8") as file:
        json.dump(receipt, file, indent=2)
    if path.read_bytes() != raw:
        raise Blocked("profile changed during promotion")
    write(path, new)
    return {"applied": True, "profile": str(path), "rollback_approval": digest(receipt),
            "note": "Review and commit the profile manually. Existing runs are unchanged."}


def rollback(output, approval):
    human_only()
    receipt = read_json(Path(output)/"promotion.json")
    if digest(receipt) != approval:
        raise Blocked("rollback approval hash mismatch")
    path, raw = profile_bytes(receipt["project"])
    previous = base64.b64decode(receipt["before"], validate=True)
    if bytes_digest(previous) != receipt["before_sha256"] or bytes_digest(raw) != receipt["after_sha256"]:
        raise Blocked("profile changed since promotion; restore manually after review")
    gov.audit(Path(output),gov.load(receipt["project"])["sha256"],"rollback_authorized","allow")
    write(path, previous)
    return {"rolled_back": True, "profile": str(path), "note": "Review and commit manually."}
