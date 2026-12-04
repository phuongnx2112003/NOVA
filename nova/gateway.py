"""Project-bound native task gateway; not a separate authorization authority."""
import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path

from .core import Blocked, git
from .native import root_for, target, profile, pretty, submit
from .dx import report, tasks
from .learning import safe_id
from .environment import project_status
from .delivery import deliver

PREVIEW_TTL = 900


class Gateway:
    def __init__(self, repo, enable_execution=False, preferred="claude"):
        self.root = root_for(repo)
        self.enabled = bool(enable_execution)
        self.preferred = preferred
        self.runs = Path.home() / ".nova" / "runs"
        self.lock = threading.Lock()
        self.pending = None
        self.pending_delivery = None
        self.guard()

    def guard(self):
        if os.environ.get("NOVA_INTERNAL") == "1":
            raise Blocked("nested NOVA gateway prohibited")

    def scope(self, repository):
        self.guard()
        if not Path(repository).is_absolute() or Path(repository).resolve() != self.root:
            raise Blocked("gateway is bound to a different repository")
        if root_for(self.root) != self.root:
            raise Blocked("repository root changed")

    def clean_profile(self, repository):
        self.scope(repository)
        if git(self.root, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all"):
            raise Blocked("commit or stash changes before preview or execution")
        p = target(self.root, ".nova/profile.json")
        if not p.is_file():
            raise Blocked("onboard and commit trusted checks first")
        git(self.root, "ls-files", "--error-unmatch", ".nova/profile.json")
        committed = json.loads(git(self.root, "show", "HEAD:.nova/profile.json"))
        if json.loads(p.read_text(encoding="utf-8")) != committed:
            raise Blocked("profile differs from committed HEAD")
        if not profile(self.root)["checks"]:
            raise Blocked("configure committed trusted checks first")

    def request(self, data, *, preview=True, approval=None, route=None):
        with tempfile.TemporaryDirectory(prefix="nova-gateway-") as tmp:
            path = Path(tmp) / "request.json"
            if path.resolve().is_relative_to(self.root):
                raise Blocked("temporary request must be outside the repository")
            path.write_bytes(pretty(data))
            return submit(self.root, path, preview=preview,
                          expected_route=route, expected_request=approval, announce=False,
                          probe_permissions=self.enabled)

    def preview(self, repository, requirement, criteria, primary=None, mode=None):
        with self.lock:
            self.pending = None
            self.clean_profile(repository)
            if (not isinstance(requirement, str) or not requirement.strip() or len(requirement) > 12000
                or not isinstance(criteria, list) or not 1 <= len(criteria) <= 32
                or any(not isinstance(c, str) or not c.strip() or len(c) > 2000 for c in criteria)):
                raise Blocked("invalid or oversized task contract")
            data = {"requirement": requirement, "criteria": list(criteria), "preferred": self.preferred}
            if primary is not None:
                data["primary"] = primary
            if mode is not None:
                data["mode"] = mode
            result = self.request(data)
            ticket = secrets.token_hex(16)
            routing = result["routing"]
            if self.enabled and result["approval_request"] and not routing["blockers"] and not routing["missing_agents"]:
                self.pending = (ticket, time.monotonic()+PREVIEW_TTL, data,
                                result["approval_request"], result["approval_route"])
            return {**result, "preview_id": ticket, "expires_in_seconds": PREVIEW_TTL,
                    "execution_enabled": self.enabled,
                    "approval_note": "Show the complete preview and obtain explicit human approval before execution. Hashes bind content, not human identity. Client tool-call permission is required."}

    def execute(self, repository, preview_id, approval_request):
        self.guard()
        if not self.enabled:
            raise Blocked("MCP execution is disabled")
        with self.lock:
            pending = self.pending
            self.pending = None  # one attempt; no automatic retry, even on failure
            self.clean_profile(repository)
            if pending is None:
                raise Blocked("no pending preview")
            ticket, expires, data, approval, route = pending
            if (time.monotonic() > expires or preview_id != ticket or approval_request != approval):
                raise Blocked("preview expired or approval mismatch; preview again")
            current = self.request(data)
            if (current["approval_request"] != approval or current["approval_route"] != route
                    or current["routing"]["blockers"] or current["routing"]["missing_agents"]):
                raise Blocked("approved contract, route or availability changed; preview again")
            state = self.request(data, preview=False, approval=approval, route=route)
            task_id = safe_id(state["id"])
            # The task has already executed; do not hide its ID if reporting fails.
            try:
                metadata = self.task_report(repository, task_id)
            except (OSError, ValueError, KeyError, TypeError, Blocked):
                metadata = {"note": "Report unavailable; inspect retained task locally. Do not retry execution."}
            return {"id": task_id, "phase": state["phase"], "branch": state["branch"],
                    "workspace": state["workspace"], "round": state["round"],
                    "task_folder": str(self.runs / task_id),
                    "report": metadata,
                    "note": "Candidate only. No commit or merge. Review before delivery."}

    def status(self, repository):
        self.scope(repository)
        return project_status(self.root,self.runs)

    def preview_delivery(self, repository, task_id):
        self.scope(repository)
        with self.lock:
            self.pending_delivery = None
            result = deliver(self.root,self.runs,task_id)
            ticket = secrets.token_hex(16)
            if self.enabled:
                self.pending_delivery = (ticket,time.monotonic()+PREVIEW_TTL,
                                         task_id,result["approval_delivery"])
            return {**result,"preview_id":ticket,"execution_enabled":self.enabled,
                    "expires_in_seconds":PREVIEW_TTL}

    def execute_delivery(self, repository, preview_id, approval_delivery):
        self.scope(repository)
        if not self.enabled:
            raise Blocked("MCP execution is disabled")
        with self.lock:
            pending = self.pending_delivery
            self.pending_delivery = None
            if pending is None:
                raise Blocked("no pending delivery preview")
            ticket,expires,task_id,approval = pending
            if time.monotonic()>expires or preview_id!=ticket or approval_delivery!=approval:
                raise Blocked("delivery preview expired or approval mismatch")
            return deliver(self.root,self.runs,task_id,approval)

    def task_report(self, repository, task_id):
        self.scope(repository)
        return report(self.root, self.runs, task_id)

    def history(self, repository, limit=10):
        self.scope(repository)
        return tasks(self.root, self.runs, limit=limit)
