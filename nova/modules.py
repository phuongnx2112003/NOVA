"""Closed, versioned runtime module registry.

Only built-in reviewed behavior can be selected. No generated code, free-form
instructions, commands, plugins or policy changes are accepted by this registry.
"""
from itertools import product
from .governance import digest

REGISTRY = {
    "planning": {
        "standard": {"description":"Existing planning behavior","prompt":""},
        "criteria_first": {"description":"Map criteria to implementation and verification before editing",
            "prompt":"For the plan, enumerate every acceptance criterion, its likely implementation location, edge cases, and the existing approved check that can provide evidence. Identify any gaps without inventing test results."},
    },
    "implementation": {
        "standard": {"description":"Existing builder behavior","prompt":""},
        "test_first": {"description":"Prefer reproducing failures and targeted regression tests",
            "prompt":"Identify a targeted regression test or reproduction before changing production logic. If adding a test, keep it within approved scope and never modify protected tests or weaken assertions. Use the approved checks for verification; do not claim they ran unless actually observed."},
    },
    "context": {
        "hybrid": {"description":"Existing bounded hybrid context retrieval","factor":1},
        "compact": {"description":"Half the supplemental planner/builder byte budget","factor":0.5},
    },
}
DEFAULT_MODULES={"planning":"standard","implementation":"standard","context":"hybrid"}
SIGNALS={
    "planning":("review_failed","review_blocked","scope_escalation","no_changes"),
    "implementation":("check_failed","browser_failed","repair_exhausted"),
    "context":("timeout","diff_budget"),
}


def normalize(value):
    if not isinstance(value,dict) or set(value)-set(REGISTRY):
        raise ValueError("invalid harness module fields")
    result={**DEFAULT_MODULES,**value}
    for key,name in result.items():
        if not isinstance(name,str) or name not in REGISTRY[key]:
            raise ValueError("unknown harness module: "+key)
    return result


def registry_hash():
    return digest(REGISTRY)


def prompt_for(modules,role):
    m=normalize(modules)
    key={"planner":"planning","builder":"implementation"}.get(role)
    return REGISTRY[key][m[key]]["prompt"] if key else ""


def context_budget(modules,role,budget):
    from .context import validate_budget
    validate_budget(budget)
    m=normalize(modules)
    # Reviewer context and independent verdict are never altered by evolution.
    return int(budget*REGISTRY["context"][m["context"]]["factor"]) if role in ("planner","builder") else budget


def variants(base):
    base=normalize(base)
    return [m for choices in product(*(REGISTRY[key] for key in REGISTRY))
            if (m:=dict(zip(REGISTRY,choices)))!=base]


def priority(modules,base,failures):
    return sum(sum(failures.get(code,0) for code in SIGNALS[key])
               for key in REGISTRY if modules[key]!=base[key])


def hypotheses(observations,baseline):
    baseline=normalize(baseline)
    failures=observations["failure_task_counts"]
    rows=[]
    for key in REGISTRY:
        relevant={code:failures.get(code,0) for code in SIGNALS[key] if failures.get(code,0)>0}
        for name in REGISTRY[key]:
            if name==baseline[key]:
                continue
            rows.append({"module":key,"from":baseline[key],"to":name,
                         "observed_failure_task_counts":relevant,
                         "signal_count":sum(relevant.values()),
                         "hypothesis":REGISTRY[key][name]["description"],
                         "status":"candidate_hypothesis_not_root_cause"})
    rows.sort(key=lambda r:(-r["signal_count"],r["module"],r["to"]))
    return {"baseline":baseline,"registry_sha256":registry_hash(),
            "terminal_tasks":observations["terminal_tasks"],"scan_limited":observations["scan_limited"],
            "skipped_invalid":observations["skipped_invalid"],"human_outcomes":observations["human_outcomes"],
            "hypotheses":rows,"note":"Counts can overlap across failure categories. Associations are hypotheses, not proven causes. No change applied."}
