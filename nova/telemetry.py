"""Provider-reported usage and bounded local metadata-only aggregation.

Provider values are not invoices, subscription limits, or complete tool traces.
Missing/invalid fields remain null, including on interrupted or legacy calls.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

FIELDS = ("input_tokens", "uncached_input_tokens", "cached_input_tokens",
          "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens",
          "total_tokens", "estimated_cost_usd")
MAX_EVENTS = 200
MAX_SCAN = 1000
MAX_BYTES = 4_000_000
AGENTS = ("claude", "codex")
ROLES = ("planner", "builder", "reviewer")
STATUSES = ("running", "completed", "failed", "interrupted")


class AgentAnswer(str):
    """Preserve the existing string-return adapter interface."""
    def __new__(cls, answer, usage=None):
        obj = super().__new__(cls, answer)
        obj.usage = usage
        return obj


def count(value):
    return value if type(value) is int and 0 <= value <= 10**12 else None


def money(value):
    return float(value) if type(value) in (int, float) and 0 <= value <= 10**9 else None


def total(*values):
    return sum(values) if all(v is not None for v in values) else None


def claude_result(stdout):
    """Return text and normalized usage from one JSON result envelope."""
    obj = json.loads(stdout)
    if not isinstance(obj, dict) or obj.get("type") != "result":
        raise ValueError("invalid Claude result envelope")
    usage = obj.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    uncached = count(usage.get("input_tokens"))
    cached = count(usage.get("cache_read_input_tokens"))
    written = count(usage.get("cache_creation_input_tokens"))
    inputs = total(uncached, cached, written)
    outputs = count(usage.get("output_tokens"))
    stats = {"source":"claude_result", "input_tokens":inputs,
             "uncached_input_tokens":uncached, "cached_input_tokens":cached,
             "cache_write_input_tokens":written, "output_tokens":outputs,
             "reasoning_output_tokens":None, "total_tokens":total(inputs,outputs),
             "estimated_cost_usd":money(obj.get("total_cost_usd"))}
    answer = obj.get("result")
    ok = obj.get("is_error") is False and isinstance(answer,str) and bool(answer.strip())
    return answer if ok else None, stats


def codex_usage(stdout):
    """Only accept an unambiguous single completed turn; no partial/double counts."""
    found = []
    failed = False
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            return None
        if not isinstance(obj,dict):
            return None
        if obj.get("type") == "turn.failed":
            failed = True
        if obj.get("type") == "turn.completed":
            found.append(obj.get("usage"))
            if len(found) > 1:
                return None
    if failed or len(found) != 1 or not isinstance(found[0],dict):
        return None
    u = found[0]
    inputs, cached, outputs = (count(u.get(k)) for k in
                               ("input_tokens","cached_input_tokens","output_tokens"))
    if cached is not None and (inputs is None or cached > inputs):
        cached = None
    reasoning = count(u.get("reasoning_output_tokens"))
    if reasoning is not None and (outputs is None or reasoning > outputs):
        reasoning = None
    return {"source":"codex_turn_completed", "input_tokens":inputs,
            "uncached_input_tokens":inputs-cached if inputs is not None and cached is not None else None,
            "cached_input_tokens":cached, "cache_write_input_tokens":None,
            "output_tokens":outputs,"reasoning_output_tokens":reasoning,
            "total_tokens":total(inputs,outputs),"estimated_cost_usd":None}


def sanitize_usage(value, agent):
    if not isinstance(value,dict) or value.get("source") != {
        "claude":"claude_result","codex":"codex_turn_completed"}.get(agent):
        return None
    result = {"source":value["source"]}
    for k in FIELDS:
        result[k] = money(value.get(k)) if k=="estimated_cost_usd" else count(value.get(k))
    # Never trust a separately supplied total; derive it from normalized components.
    result["total_tokens"] = total(result["input_tokens"], result["output_tokens"])
    if agent == "codex":
        result["estimated_cost_usd"] = None
    if result["cached_input_tokens"] is not None and result["input_tokens"] is not None and result["cached_input_tokens"] > result["input_tokens"]:
        result["cached_input_tokens"] = None
    if result["reasoning_output_tokens"] is not None and result["output_tokens"] is not None and result["reasoning_output_tokens"] > result["output_tokens"]:
        result["reasoning_output_tokens"] = None
    return result


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def call_event(agent, role, round_number, context_bytes, context_ms=None):
    return {"agent":agent,"role":role,"round":round_number,"status":"running",
            "started_at":timestamp(),"elapsed_ms":None,"context_bytes":context_bytes,
            "context_ms":context_ms,"usage":None}


def finish_event(event, started, status, value=None):
    event.update(status=status,elapsed_ms=round((time.monotonic()-started)*1000),
                 ended_at=timestamp(),usage=sanitize_usage(getattr(value,"usage",None),event["agent"]))


def clean_call(row):
    if not isinstance(row,dict) or row.get("agent") not in AGENTS or row.get("role") not in ROLES or row.get("status") not in STATUSES:
        return None
    agent = row["agent"]
    result = {k:row[k] for k in ("agent","role","status")}
    for k in ("round","elapsed_ms","context_bytes","context_ms"):
        result[k] = count(row.get(k))
    for k in ("started_at","ended_at"):
        v = row.get(k)
        try:
            result[k] = datetime.fromisoformat(v).isoformat() if isinstance(v,str) and len(v)<=40 else None
        except ValueError:
            result[k] = None
    result["usage"] = sanitize_usage(row.get("usage"),agent)
    return result


def calls_from(state):
    rows = state.get("learning_calls",[])
    if not isinstance(rows,list):
        raise ValueError("invalid call records")
    return [c for row in rows[:MAX_EVENTS] if (c:=clean_call(row)) is not None]


def summarize(calls):
    """Totals are observed subtotals, accompanied by explicit coverage."""
    stats = {"calls":len(calls),"completed":sum(c["status"]=="completed" for c in calls),
             "failed":sum(c["status"]=="failed" for c in calls),
             "interrupted":sum(c["status"]=="interrupted" for c in calls),
             "running":sum(c["status"]=="running" for c in calls)}
    for k in ("elapsed_ms","context_bytes","context_ms"):
        vals = [c[k] for c in calls if c.get(k) is not None]
        stats[k] = {"observed":sum(vals) if vals else None,"known_calls":len(vals)}
    for k in FIELDS:
        vals = [c["usage"][k] for c in calls if c.get("usage") and c["usage"].get(k) is not None]
        stats[k] = {"observed":round(sum(vals),9) if vals else None,"known_calls":len(vals)}
    return stats


def read_metadata(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("symlink metadata refused")
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("metadata exceeds limit")
    data = json.loads(raw)
    if not isinstance(data,dict):
        raise ValueError("invalid metadata")
    return data


def check_records(state):
    result = []
    for row in state.get("learning_checks",[])[:MAX_EVENTS]:
        if not isinstance(row,dict):
            continue
        key = row.get("id")
        if not isinstance(key,str) or not re.fullmatch(r"(?:check|browser)-[1-9][0-9]{0,3}",key):
            continue
        status = row.get("status")
        if status not in STATUSES:
            continue
        exit_code = row.get("exit_code")
        result.append({"id":key,"round":count(row.get("round")),
                       "elapsed_ms":count(row.get("elapsed_ms")),"status":status,
                       "exit_code":exit_code if type(exit_code) is int and abs(exit_code)<2**31 else None})
    return result


def trace(folder):
    folder = Path(folder)
    state = read_metadata(folder/"state.json")
    calls = calls_from(state)
    return {"historical":True,"phase":state.get("phase") if state.get("phase") in
            ("planning","building","verifying","verified","blocked") else "unknown",
            "calls":calls,"checks":check_records(state),"summary":summarize(calls),
            "complete_records":len(state.get("learning_calls",[]))==len(calls),
            "note":"Observed subtotals only; not a bill, quota estimate, or full provider trace."}


def scan_limited(root):
    root = Path(root)
    if not root.exists():
        return False
    return any(i >= MAX_SCAN for i,_ in enumerate(root.iterdir()))


def iter_folders(root):
    root = Path(root)
    if not root.exists():
        return
    for i, path in enumerate(root.iterdir()):
        if i>=MAX_SCAN:
            break
        if path.is_dir() and not path.is_symlink():
            yield path


def project_usage(repo,runs_dir,collaborations_dir):
    root = Path(repo).resolve()
    calls, groups, failures = [], {}, {}
    counts = {"ordinary_capsules":0,"collaborations":0,"worker_records":0,
              "capsules_without_usage":0,"invalid_records":0,"truncated_call_records":0,
              "expected_worker_records":0,"empty_worker_records":0}
    def add(rows, workflow):
        calls.extend(rows)
        for c in rows:
            key = c["agent"]+":"+c["role"]+":"+workflow
            groups.setdefault(key,[]).append(c)
    for folder in iter_folders(runs_dir):
        try:
            s = read_metadata(folder/"state.json")
            if Path(s["repository"]).resolve()!=root:
                continue
            mode = s.get("mode")
            if mode not in ("fast","standard","deep"):
                raise ValueError("invalid workflow")
            rows = calls_from(s)
            add(rows,"integration" if s.get("collaboration") else mode)
            counts["ordinary_capsules"]+=1
            counts["capsules_without_usage"]+=int(not any(c.get("usage") for c in rows))
            counts["truncated_call_records"]+=int(len(s.get("learning_calls",[]))!=len(rows))
            for row in s.get("learning_rounds",[])[:MAX_EVENTS]:
                from .learning import LESSONS
                for code in row.get("failure_codes",[]):
                    if code in LESSONS:
                        failures[code]=failures.get(code,0)+1
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            counts["invalid_records"]+=1
    for folder in iter_folders(collaborations_dir):
        try:
            p=read_metadata(folder/"plan.json")["plan"]
            if Path(p["repository"]).resolve()!=root:
                continue
            counts["collaborations"]+=1
            workers=p["workers"]
            if not isinstance(workers,list) or len(workers)>8:
                raise ValueError("invalid worker plan")
            counts["expected_worker_records"]+=len(workers)
            seen=set()
            for w in workers:
                key=w["id"]
                if not isinstance(key,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}",key) or key in seen:
                    raise ValueError("invalid worker id")
                seen.add(key)
                path=folder/key
                if path.is_symlink() or not (path/"telemetry.json").exists():
                    continue
                record=read_metadata(path/"telemetry.json")
                rows=calls_from(record)
                counts["truncated_call_records"]+=int(len(record.get("learning_calls",[]))!=len(rows))
                add(rows,"collaboration_worker")
                counts["worker_records"]+=1
                counts["empty_worker_records"]+=int(not rows)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            counts["invalid_records"]+=1
    return {"version":1,"historical":True,"counts":counts,"summary":summarize(calls),
            "by_agent_role_workflow":{k:summarize(v) for k,v in sorted(groups.items())},
            "failure_round_observations":failures,
            "scan_limit_per_directory":MAX_SCAN,
            "scan_limited":scan_limited(runs_dir) or scan_limited(collaborations_dir),
            "note":"Integration capsules counted once in runs; workers separately. Custom run roots and experiment runs must be supplied separately. Parallel call time is summed work, not wall-clock duration. Unknown usage is not zero."}


def compare_traces(baseline,candidate):
    a,b = (read_metadata(Path(folder)/"state.json") for folder in (baseline,candidate))
    keys = ("repository","base","requirement","criteria","checks","verification")
    if any(a.get(k)!=b.get(k) for k in keys) or any(k not in a or k not in b for k in keys):
        raise ValueError("trace comparison requires matching repository, baseline, contract and verification")
    left,right = trace(baseline),trace(candidate)
    changes = {}
    for key in ("total_tokens","elapsed_ms","context_bytes","estimated_cost_usd"):
        x,y = left["summary"][key],right["summary"][key]
        complete = (left["summary"]["calls"]>0 and right["summary"]["calls"]>0
            and x["known_calls"]==left["summary"]["calls"] and y["known_calls"]==right["summary"]["calls"]
            and left["complete_records"] and right["complete_records"])
        changes[key] = {"delta":round(y["observed"]-x["observed"],9) if complete else None,
                        "complete":complete}
    return {"baseline":left,"candidate":right,"changes":changes,
            "note":"Matched historical contracts only. Model versions, environment and random variation are not controlled. Timing is sum of agent call durations."}


def budget_check(report,limit):
    if type(limit) is not int or limit<0:
        raise ValueError("max observed tokens must be a nonnegative integer")
    stats=report["summary"]
    known=stats["total_tokens"]["known_calls"]
    observed=stats["total_tokens"]["observed"]
    counts=report["counts"]
    complete=(stats["calls"]>0 and known==stats["calls"] and not report["scan_limited"]
        and not counts["invalid_records"] and not counts["truncated_call_records"]
        and not counts["capsules_without_usage"] and not counts["empty_worker_records"]
        and not stats["running"] and not stats["interrupted"] and not stats["failed"]
        and counts["worker_records"]==counts["expected_worker_records"])
    status=("EXCEEDED" if observed is not None and observed>limit else
            "PASS" if complete else "UNKNOWN")
    return {"status":status,"limit":limit,"observed":observed,"complete":complete,
            "note":"Post-run local audit only; cannot enforce provider quota or cancel ongoing calls."}


def export_html(report,repo,output):
    """Offline escaped view of sanitized aggregate metadata; never overwrite."""
    import html
    root=Path(repo).resolve()
    path=Path(output).absolute()
    if path.suffix.lower()!=".html" or path.is_symlink() or path.resolve().is_relative_to(root):
        raise ValueError("HTML output must be a new file outside repository")
    esc=lambda v: html.escape(str(v),quote=True)
    def value(stats,key):
        item=stats[key]
        return ("Unknown" if item["observed"] is None else str(item["observed"])) + \
            " ("+str(item["known_calls"])+"/"+str(stats["calls"])+" calls)"
    def cell(v):
        return "<td>"+esc(v)+"</td>"
    s=report["summary"]
    body="""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>NOVA — Observability</title><style>
:root{color-scheme:light dark;font:15px system-ui,sans-serif}body{max-width:1180px;margin:auto;padding:32px}
h1{font-size:30px}p{max-width:85ch;line-height:1.5}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.card{border:1px solid #8886;border-radius:10px;padding:16px}.card strong{display:block;margin-top:6px;font-size:20px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:10px;border-bottom:1px solid #8886;text-align:left}.scroll{overflow:auto}
footer{margin-top:24px}small{opacity:.85}</style></head><body><h1>NOVA / Deep Observability</h1>
<p>Historical observed subtotals. Coverage is known calls / recorded calls. Unknown is not zero. Cost is a provider estimate, not an invoice or subscription charge.</p><div class="cards">"""
    for label,key in (("Total tokens","total_tokens"),("Agent elapsed ms","elapsed_ms"),
                      ("Context bytes","context_bytes"),("Claude cost estimate (USD)","estimated_cost_usd")):
        body+='<div class="card"><small>'+esc(label)+'</small><strong>'+esc(value(s,key))+'</strong></div>'
    body+="</div><h2>Agent / role / workflow</h2><div class='scroll'><table><thead><tr>"
    body+="".join("<th>"+esc(k)+"</th>" for k in ("Group","Calls","Tokens (coverage)","Elapsed ms (coverage)","Context bytes (coverage)","Estimated USD (coverage)"))
    body+="</tr></thead><tbody>"
    for group,stats in sorted(report["by_agent_role_workflow"].items()):
        body+="<tr>"+cell(group)+cell(stats["calls"])+"".join(cell(value(stats,k)) for k in
            ("total_tokens","elapsed_ms","context_bytes","estimated_cost_usd"))+"</tr>"
    body+="</tbody></table></div><h2>Coverage and scan</h2><table><tbody>"
    for key,v in sorted(report["counts"].items()):
        body+="<tr>"+cell(key)+cell(v)+"</tr>"
    body+="<tr>"+cell("scan_limited")+cell(report["scan_limited"])+"</tr></tbody></table>"
    if "budget_audit" in report:
        audit=report["budget_audit"]
        body+="<h2>Post-run budget audit</h2><p>"+esc(audit["status"])+" — observed "+esc(audit["observed"])+" / "+esc(audit["limit"])+" tokens. Not a live spending limit.</p>"
    body+="<h2>Failure observations</h2><table><tbody>"
    for key,v in sorted(report["failure_round_observations"].items()):
        body+="<tr>"+cell(key)+cell(v)+"</tr>"
    body+="</tbody></table><footer><p>"+esc(report["note"])+"</p></footer></body></html>"
    with path.open("x",encoding="utf-8") as file:
        file.write(body)
    return str(path)
