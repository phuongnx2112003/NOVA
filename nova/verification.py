"""Deterministic verification policy and criterion-linked evidence."""
import re
from pathlib import PurePosixPath
from .context import SECRET_TEXT

DEFAULT_PROTECTED = (".nova", ".claude", ".codex", ".agents", "AGENTS.md",
                     "CLAUDE.md", ".github/workflows")
SECRET_PATH = re.compile(r"(^|/)(\.env(?:\.[^/]+)?|id_rsa|id_ed25519|\.npmrc|\.pypirc|credentials\.json)$|"
                         r"\.(pem|key|p12|pfx)$", re.I)


def policy(value, criteria_count, check_count):
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {"protected_paths", "criterion_checks", "browser"}:
        raise ValueError("invalid verification policy fields")
    extra = value.get("protected_paths", [])
    if not isinstance(extra, list) or len(extra) > 100:
        raise ValueError("protected_paths must be a list of at most 100 paths")
    for p in extra:
        if (not isinstance(p, str) or not p or "\\" in p or ":" in p or
                PurePosixPath(p).is_absolute() or any(x in ("", ".", "..") for x in p.split("/"))):
            raise ValueError("protected paths must be literal repository-relative paths")
    browser = value.get("browser", [])
    if not isinstance(browser, list) or len(browser) > 5:
        raise ValueError("browser must contain at most five scenarios")
    from .browser import validate_scenario
    for scenario in browser:
        validate_scenario(scenario)
    mapping = value.get("criterion_checks", {})
    ids = {f"check-{i+1}" for i in range(check_count)} | {f"browser-{i+1}" for i in range(len(browser))}
    if not isinstance(mapping, dict):
        raise ValueError("criterion_checks must be an object")
    if mapping:
        if set(mapping) != {str(i+1) for i in range(criteria_count)}:
            raise ValueError("criterion_checks must map every criterion, numbered from 1")
        for refs in mapping.values():
            if not isinstance(refs, list) or not refs or any(not isinstance(x, str) or x not in ids for x in refs):
                raise ValueError("criterion_checks references unknown or empty checks")
    return {"protected_paths": sorted(set(DEFAULT_PROTECTED) | set(extra)),
            "criterion_checks": mapping, "browser": browser}


def preflight(paths, diff, config):
    """No source or credential values are included in findings."""
    findings = []
    for path in paths:
        normalized = path.replace("\\", "/").casefold()
        if any(normalized == p.casefold() or normalized.startswith(p.casefold()+"/")
               for p in config["protected_paths"]):
            findings.append({"kind": "protected_path", "path": path})
        if SECRET_PATH.search(normalized):
            findings.append({"kind": "sensitive_path", "path": path})
    # A diff is disclosed to another provider: scan added, deleted and context lines.
    # A deletion containing a secret needs a separately reviewed remediation.
    for line in diff.splitlines():
        if line.startswith(("+", "-", " ")) and not line.startswith(("+++ ", "--- ")) and SECRET_TEXT.search(line[1:]):
            findings.append({"kind": "possible_secret_in_diff"})
            break
    return findings


def evidence_contract(criteria, mapping, evidence, review, tree):
    by_id = {e["id"]: e for e in evidence}
    verdicts = {str(c["id"]): c for c in review["criteria"]}
    rows = []
    for i, criterion in enumerate(criteria, 1):
        key = str(i)
        refs = mapping.get(key, [])
        linked = [by_id.get(ref) for ref in refs]
        passed = bool(refs) and all(e and e["tree"] == tree and e["exit_code"] == 0 for e in linked)
        verdict = verdicts[key]
        rows.append({"id": i, "criterion": criterion, "review_status": verdict["status"],
                     "review_evidence": verdict["evidence"], "check_ids": refs,
                     "deterministic_status": ("PASS" if passed else "FAIL") if refs else "UNLINKED",
                     "status": "PASS" if verdict["status"] == "PASS" and (passed or not refs) else "FAIL"})
    return {"version": 1, "tree": tree, "strict_mapping": bool(mapping), "criteria": rows,
            "status": "PASS" if all(r["status"] == "PASS" for r in rows) else "FAIL"}
