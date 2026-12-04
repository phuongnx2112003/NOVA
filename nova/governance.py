"""Controller-enforced local policy. Not an OS isolation or authorization boundary."""
import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone

CONSTITUTION = (
    "Human authority over execution and promotion",
    "No self-granted permissions or weakening protected tests",
    "Evidence before completion",
    "No automatic commit, push, merge or deployment",
    "Unknown usage is not zero",
)
ROLES = ("planner", "builder", "reviewer")
AGENTS = ("claude", "codex")
MODES = ("fast", "standard", "deep")
DEFAULT = {
    "version":1, "allowed_agents":list(AGENTS),
    "role_agents":{r:list(AGENTS) for r in ROLES},
    "minimum_mode":"fast", "max_agent_calls":32, "max_check_calls":128,
    "max_timeout":3600, "max_repairs":5, "max_context_bytes":48000,
    "max_workers":8, "max_parallelism":2, "max_experiment_runs":96,
    "allow_collaboration":True,"allow_evolution":True,
    "require_strict_mapping":False,"require_distinct_holdout_repos":False,
    "require_os_isolation":False,"protected_paths":[],"allowed_checks":None,
}
LIMITS = {"max_agent_calls":(1,32),"max_check_calls":(1,128),
          "max_timeout":(1,3600),"max_repairs":(0,5),"max_context_bytes":(0,48000),
          "max_workers":(2,8),"max_parallelism":(1,2),"max_experiment_runs":(1,96)}
BOOLS = ("allow_collaboration","allow_evolution","require_strict_mapping",
         "require_distinct_holdout_repos","require_os_isolation")
MAX_AUDIT = 1024


class Denied(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,
        separators=(",",":"),allow_nan=False).encode()).hexdigest()


def normalize(data):
    if not isinstance(data,dict) or set(data)-set(DEFAULT):
        raise Denied("invalid governance policy fields")
    p = json.loads(json.dumps({**DEFAULT,**data}))
    if type(p["version"]) is not int or p["version"]!=1:
        raise Denied("unsupported governance policy version")
    for key,(lo,hi) in LIMITS.items():
        if type(p[key]) is not int or not lo<=p[key]<=hi:
            raise Denied("invalid governance limit: "+key)
    for key in BOOLS:
        if type(p[key]) is not bool:
            raise Denied("invalid governance flag: "+key)
    if p["minimum_mode"] not in MODES:
        raise Denied("invalid minimum mode")
    def agents(values):
        if not isinstance(values,list) or not values or any(v not in AGENTS for v in values) or len(set(values))!=len(values):
            raise Denied("invalid allowed agents")
        return sorted(values)
    p["allowed_agents"]=agents(p["allowed_agents"])
    if not isinstance(p["role_agents"],dict) or set(p["role_agents"])!=set(ROLES):
        raise Denied("role_agents must define all three roles")
    for role in ROLES:
        p["role_agents"][role]=agents(p["role_agents"][role])
    from .verification import policy
    paths=p["protected_paths"]
    policy({"protected_paths":paths},1,1)
    p["protected_paths"]=sorted(set(paths))
    checks=p["allowed_checks"]
    if checks is not None and (not isinstance(checks,list) or not checks or len(checks)>128
            or any(not isinstance(c,list) or not c or any(not isinstance(v,str) or not v for v in c) for c in checks)):
        raise Denied("allowed_checks must be nonempty exact argv lists or null")
    return p


def load(root):
    root=Path(root).resolve()
    path=root/".nova"/"governance.json"
    if path.parent.is_symlink() or path.is_symlink():
        raise Denied("symlink governance policy refused")
    if not path.exists():
        p=normalize({})
    else:
        with path.open("rb") as file:
            raw=file.read(64001)
        if len(raw)>64000:
            raise Denied("governance policy exceeds size limit")
        p=normalize(json.loads(raw))
    return {"policy":p,"sha256":digest(p),"source":"project" if path.exists() else "default"}


def ensure_live(root, expected):
    live=load(root)
    if live["sha256"]!=expected:
        raise Denied("governance policy changed; new approval required")
    return live["policy"]


def allow_agent(p,agent,role):
    if role not in ROLES or agent not in p["allowed_agents"] or agent not in p["role_agents"][role]:
        raise Denied("provider/role denied by governance")


def allow_operation(p,kind):
    # Current native CLI permissions are not sufficient for an OS isolation guarantee.
    if p["require_os_isolation"]:
        raise Denied("OS isolation required but no verified isolation backend is installed")
    if kind=="collaboration" and not p["allow_collaboration"]:
        raise Denied("collaboration disabled by governance")
    if kind=="evolution" and not p["allow_evolution"]:
        raise Denied("evolution disabled by governance")


def apply_verification(p, config):
    if p["require_strict_mapping"] and not config["criterion_checks"]:
        raise Denied("governance requires explicit criterion-to-check mapping")
    return {**config,"protected_paths":sorted(set(config["protected_paths"])|set(p["protected_paths"]))}


def validate_task(p, routing, checks, verification, repairs, timeout, context_bytes):
    allow_operation(p,"delivery")
    if routing["mode"] not in MODES or MODES.index(routing["mode"])<MODES.index(p["minimum_mode"]):
        raise Denied("workflow weaker than governance minimum")
    for key,value in (("max_repairs",repairs),("max_timeout",timeout),("max_context_bytes",context_bytes)):
        if type(value) is not int or value<0 or value>p[key]:
            raise Denied("resource limit denied: "+key)
    primary=routing["primary"]
    other="codex" if primary=="claude" else "claude"
    for agent,role in [(primary,"planner"),(primary,"builder"),
                       (primary if routing["mode"]=="fast" else other,"reviewer")]:
        allow_agent(p,agent,role)
    if routing["mode"]=="deep":
        allow_agent(p,other,"planner")
    # Worst case planned calls, including all allowed repairs; interrupted replays
    # are separately capped by actual persisted attempts.
    call_limit=1+int(routing["mode"]=="deep")+2*(repairs+1)
    check_limit=(len(checks)+len(verification["browser"]))*(repairs+1)
    if call_limit>p["max_agent_calls"] or check_limit>p["max_check_calls"]:
        raise Denied("planned call budget exceeds governance")
    if p["allowed_checks"] is not None:
        if any(c not in p["allowed_checks"] for c in checks):
            raise Denied("check argv not explicitly allowlisted")
        if verification["browser"]:
            raise Denied("browser scenarios unavailable with exact argv allowlist")
    return apply_verification(p,verification)


def validate_collaboration(p, workers, parallelism, reviewer, checks, verification, timeout, context_bytes):
    allow_operation(p,"collaboration")
    if len(workers)>p["max_workers"] or parallelism>p["max_parallelism"] or 2*len(workers)+1>p["max_agent_calls"]:
        raise Denied("collaboration exceeds governance limits")
    for w in workers:
        for role in ("planner","builder"):
            allow_agent(p,w["agent"],role)
    allow_agent(p,reviewer,"reviewer")
    # Validate actual final verification without inventing unused planner/builder permissions.
    if MODES.index(p["minimum_mode"])>MODES.index("standard"):
        raise Denied("collaboration cannot meet minimum workflow")
    if timeout>p["max_timeout"] or context_bytes>p["max_context_bytes"]:
        raise Denied("collaboration resource limit denied")
    if len(checks)+len(verification["browser"])>p["max_check_calls"]:
        raise Denied("collaboration check budget exceeded")
    if p["allowed_checks"] is not None and (any(c not in p["allowed_checks"] for c in checks) or verification["browser"]):
        raise Denied("collaboration check not allowlisted")
    return apply_verification(p,verification)


def validate_experiment(p,cases,count):
    allow_operation(p,"evolution")
    if count>p["max_experiment_runs"]:
        raise Denied("experiment run budget exceeded")
    if p["require_distinct_holdout_repos"]:
        dev={str(Path(c["repo"]).resolve()) for c in cases if c["split"]=="dev"}
        hold={str(Path(c["repo"]).resolve()) for c in cases if c["split"]=="holdout"}
        if dev & hold:
            raise Denied("holdout repository must be distinct from development repositories")


def audit_read(folder):
    path=Path(folder)/"governance-audit.jsonl"
    if path.is_symlink():
        raise Denied("symlink audit refused")
    if not path.exists():
        return []
    with path.open("rb") as file:
        raw=file.read(2_000_001)
    if len(raw)>2_000_000:
        raise Denied("audit size limit")
    rows=[]
    prev="0"*64
    for line in raw.splitlines():
        if len(rows)>=MAX_AUDIT:
            raise Denied("audit record limit")
        row=json.loads(line)
        if not isinstance(row,dict) or set(row)!={"seq","previous","time","event","decision","policy_sha256","sha256"}:
            raise Denied("invalid audit record")
        payload={k:v for k,v in row.items() if k!="sha256"}
        if row["seq"]!=len(rows)+1 or row["previous"]!=prev or digest(payload)!=row["sha256"]:
            raise Denied("audit chain mismatch")
        prev=row["sha256"]
        rows.append(row)
    return rows


def audit(folder,policy_hash,event,decision):
    rows=audit_read(folder)
    if len(rows)>=MAX_AUDIT:
        raise Denied("audit record limit")
    row={"seq":len(rows)+1,"previous":rows[-1]["sha256"] if rows else "0"*64,
         "time":datetime.now(timezone.utc).isoformat(),"event":event,
         "decision":decision,"policy_sha256":policy_hash}
    row["sha256"]=digest(row)
    with (Path(folder)/"governance-audit.jsonl").open("a",encoding="utf-8") as file:
        file.write(json.dumps(row,ensure_ascii=True,separators=(",",":"))+"\n")
    return row["sha256"]


def audit_report(folder):
    rows=audit_read(folder)
    return {"records":len(rows),"head":rows[-1]["sha256"] if rows else None,
            "chain_valid":True,"events":rows,
            "note":"Local hash chain, not a signature or tamper-proof external log. Missing/truncated tail needs a trusted external anchor."}


def task_digest(state):
    keys=("id","repository","workspace","branch","base","requirement","criteria","checks",
          "primary","mode","max_repairs","timeout","context_bytes","verification","governance_sha256")
    payload={**{k:state[k] for k in keys},"collaboration":state.get("collaboration")}
    if "modules" in state:
        payload.update(modules=state["modules"],module_registry_sha256=state["module_registry_sha256"])
    if "evaluation_policy_sha256" in state:
        payload["evaluation_policy_sha256"]=state["evaluation_policy_sha256"]
    return digest(payload)
