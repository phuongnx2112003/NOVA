"""Deterministic, explainable routing; no model calls or external services."""
import re
import shutil
import unicodedata

AGENTS = ("claude", "codex")
MODES = ("fast", "standard", "deep")
POLICY_VERSION = "0.3.0"


def normalize(text):
    text = unicodedata.normalize("NFKD", text.casefold()).replace("đ", "d")
    return "".join(c for c in text if not unicodedata.combining(c))


def matches(text, terms):
    return [t for t in terms if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", text)]


HIGH = (
    "authentication", "authorization", "auth", "oauth", "password", "permission",
    "security", "secret", "payment", "billing", "migration", "database schema",
    "production", "deploy", "architecture", "concurrency", "race condition",
    "bao mat", "phan quyen", "xac thuc", "dang nhap", "mat khau", "thanh toan",
    "co so du lieu", "kien truc", "dong thoi", "du lieu nhay cam", "trien khai production",
)
LOW = ("typo", "spelling", "documentation", "readme", "copy edit", "css",
       "loi chinh ta", "tai lieu", "doi mau", "sua mau", "chinh van ban")
WIDE = ("refactor", "integration", "api", "feature", "module", "multiple", "database",
        "backend", "frontend", "tinh nang", "tich hop", "nhieu", "quan ly", "du lieu")
BUG = ("bug", "fix", "debug", "error", "sua loi", "loi", "khac phuc")
AMBIGUOUS = ("make it better", "improve everything", "fix everything",
             "lam tot hon", "sua tat ca", "toi uu tat ca")


def classify(requirement, criteria=()):
    text = normalize(requirement + "\n" + "\n".join(criteria))
    high, low, wide, bug, ambiguous = (matches(text, terms)
                                      for terms in (HIGH, LOW, WIDE, BUG, AMBIGUOUS))
    # Only a narrow explicit low-risk signal earns FAST. Unknown means STANDARD.
    if high:
        mode, category = "deep", "sensitive"
    elif wide or ambiguous or len(criteria) > 3 or len(text) > 1500:
        mode, category = "standard", "broad"
    elif low:
        mode, category = "fast", "small_change"
    else:
        mode, category = "standard", "bug" if bug else "general"
    signals = {"high": high, "low": low, "wide": wide, "bug": bug,
               "ambiguous": ambiguous}
    reasons = []
    if high:
        reasons.append("Sensitive terms require independent planning and review: " + ", ".join(high))
    if wide:
        reasons.append("Broad change signals: " + ", ".join(wide))
    if ambiguous:
        reasons.append("Ambiguous intent; confirm material assumptions before implementation.")
    if len(criteria) > 3 or len(text) > 1500:
        reasons.append("Larger contract; avoid FAST.")
    if mode == "fast":
        reasons.append("Narrow low-risk signal: " + ", ".join(low))
    if not reasons:
        reasons.append("Unknown or ordinary scope defaults to STANDARD.")
    return {"category": category, "recommended_mode": mode,
            "signals": signals, "reasons": reasons}


def available_agents():
    return {a: bool(shutil.which(a)) for a in AGENTS}


def compose(primary, mode):
    """The actual v0.1 runtime stages, not speculative plugins."""
    other = "codex" if primary == "claude" else "claude"
    stages = [{"mechanism": "plan", "agent": primary}]
    if mode == "deep":
        stages.append({"mechanism": "independent_plan_critique", "agent": other})
    stages.extend([{"mechanism": "build", "agent": primary},
                   {"mechanism": "trusted_checks", "agent": None},
                   {"mechanism": "self_review" if mode == "fast" else "cross_review",
                    "agent": primary if mode == "fast" else other},
                   {"mechanism": "evidence_gate", "agent": None},
                   {"mechanism": "bounded_repair", "agent": primary}])
    return stages


def resolve(requirement, criteria=(), primary="auto", mode="auto",
            preferred="claude", availability=None):
    if primary not in (*AGENTS, "auto") or mode not in (*MODES, "auto"):
        raise ValueError("invalid requested agent or mode")
    if preferred not in AGENTS:
        raise ValueError("invalid preferred agent")
    availability = available_agents() if availability is None else availability
    analysis = classify(requirement, criteria)
    reasons = list(analysis["reasons"])
    recommended = analysis["recommended_mode"]
    effective = recommended if mode == "auto" else mode
    # Explicit selections remain compatible except that known sensitive tasks
    # must not use a weaker workflow. Never silently expand provider access.
    blockers = []
    if recommended == "deep" and effective != "deep":
        blockers.append("Sensitive task requires DEEP; approve DEEP explicitly or use auto.")
    if mode != "auto":
        reasons.append("Explicit workflow: " + mode)
    chosen = primary
    if primary == "auto":
        alternate = "codex" if preferred == "claude" else "claude"
        chosen = preferred if availability.get(preferred) or not availability.get(alternate) else alternate
        reasons.append("Auto primary selected by preference and executable availability; not model ranking.")
    else:
        reasons.append("Explicit primary: " + primary)
    stages = compose(chosen, effective)
    required = sorted({s["agent"] for s in stages if s["agent"]})
    missing = [a for a in required if not availability.get(a)]
    if missing:
        reasons.append("Required CLI not detected: " + ", ".join(missing) + ". No automatic downgrade.")
    return {"policy_version": POLICY_VERSION, "requested_primary": primary,
            "requested_mode": mode, "primary": chosen, "mode": effective,
            "analysis": analysis, "reasons": reasons, "stages": stages,
            "required_agents": required, "missing_agents": missing,
            "blockers": blockers, "availability": {a: bool(availability.get(a)) for a in AGENTS}}


def scope_guard(paths, mode):
    """Conservative late scope check. Stops, rather than silently adds a provider."""
    sensitive = []
    for path in paths:
        p = normalize(path).replace("\\", "/")
        if (re.search(r"(^|[/_.-])(auth|authentication|authorization|oauth|password|permissions?|"
                      r"payments?|billing|migrations?|secrets?|security)([/_.-]|$)", p)
                or p.startswith((".github/workflows/", ".nova/", ".claude/", ".codex/", ".agents/"))
                or p in ("agents.md", "claude.md", ".env", "docker-compose.yml")
                or p.endswith((".pem", ".key"))):
            sensitive.append(path)
    if sensitive and mode != "deep":
        return {"recommended_mode": "deep", "reason": "Sensitive paths discovered after implementation",
                "paths": sensitive[:30]}
    if mode == "fast" and len(paths) > 5:
        return {"recommended_mode": "standard", "reason": "FAST exceeded five changed files",
                "paths": paths[:30]}
    return None
