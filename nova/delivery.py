"""Explicitly approved staging of a verified tree; never commit or merge."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from . import __version__, governance as gov, modules as harness
from .core import Blocked, git, assert_verified_candidate
from .learning import read_json, safe_id
from .native import root_for
from .verification import policy

ARTIFACTS = ("security", "evidence", "review", "verification")


def hash_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4_000_000:
        raise Blocked("missing, unsafe or oversized evidence artifact")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def object_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", value):
        raise Blocked("invalid Git object ID")
    return value


def binary_git(cwd, args, data=None):
    result = subprocess.run(["git", *args], cwd=cwd, input=data, capture_output=True,
                            timeout=120, shell=False)
    if result.returncode:
        raise Blocked("git " + args[0] + " failed: " + result.stderr.decode("utf-8", "replace")[:1500])
    return result.stdout


def inspect(root, folder, task_id, *, require_evaluation=True):
    if folder.is_symlink() or not folder.is_dir():
        raise Blocked("missing or unsafe task folder")
    state = read_json(folder / "state.json")
    if state["id"] != task_id or Path(state["repository"]).resolve() != root:
        raise Blocked("task belongs to another repository")
    if state["phase"] != "verified":
        raise Blocked("only verified candidates can be delivered")
    workspace = folder / "workspace"
    if workspace.is_symlink() or Path(state["workspace"]).resolve() != workspace.resolve():
        raise Blocked("task workspace mismatch")
    if root_for(workspace) != workspace.resolve():
        raise Blocked("candidate is not its own checkout")
    common = lambda p: Path(git(p, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    if common(root) != common(workspace):
        raise Blocked("candidate belongs to a different Git repository")
    base, tree = object_id(state["base"]), object_id(state["verified_tree"])
    if (state["branch"] != "nova/" + task_id or
            git(workspace, "symbolic-ref", "--short", "HEAD") != state["branch"] or
            git(workspace, "rev-parse", "HEAD") != base):
        raise Blocked("candidate branch or HEAD changed")
    assert_verified_candidate(state)
    if (git(root, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all") or
            git(root, "rev-parse", "HEAD") != base or
            git(root, "--no-optional-locks", "diff", "--cached", "--no-ext-diff",
                "--no-textconv", "--name-only", "-z", base, "--")):
        raise Blocked("target checkout dirty or baseline changed; new task required")
    target_branch = git(root, "symbolic-ref", "--short", "HEAD")
    if target_branch == state["branch"]:
        raise Blocked("target must be the original checkout")
    if (state.get("module_registry_sha256") != harness.registry_hash() or
            gov.task_digest(state) != state.get("governance_contract_sha256")):
        raise Blocked("task contract or module registry changed")
    audit = gov.audit_read(folder)
    if not audit or audit[-1]["sha256"] != state.get("governance_audit_head"):
        raise Blocked("audit head mismatch")
    live = gov.ensure_live(root, state["governance_sha256"])
    gov.validate_task(live, {"primary":state["primary"], "mode":state["mode"]}, state["checks"],
                      policy(state["verification"],len(state["criteria"]),len(state["checks"])),
                      state["max_repairs"], state["timeout"], state["context_bytes"])
    hashes = {name:hash_file(folder/(name+".json")) for name in ARTIFACTS}
    if hashes != state.get("evidence_hashes"):
        raise Blocked("verified evidence changed")
    verification = read_json(folder/"verification.json")
    if verification.get("status") != "PASS" or verification.get("tree") != tree:
        raise Blocked("verification does not match candidate")
    from .evaluation import evaluation_policy, receipt_status
    evaluation = evaluation_policy(root,base)
    if (gov.digest(evaluation) if evaluation else None)!=state.get("evaluation_policy_sha256"):
        raise Blocked("evaluation policy was not pinned to this task; new task required")
    evaluation_gate = receipt_status(root,folder,state,evaluation) if require_evaluation else {"required":bool(evaluation),"status":"NOT_CHECKED"}
    patch = binary_git(root, ["diff","--binary","--full-index","--no-ext-diff","--no-textconv",
                             "--no-renames","--no-color","--src-prefix=a/","--dst-prefix=b/",base,tree,"--"])
    if not patch or len(patch)>4_000_000:
        raise Blocked("empty or oversized candidate patch")
    # Preflight on approved application only: git apply --check --index can
    # acquire an index lock. Read-only preview does not touch either index.
    fields = {"version":__version__, "repository":str(root), "target_branch":target_branch,
              "task_id":task_id, "base":base, "verified_tree":tree, "evidence_hashes":hashes,
              "contract_sha256":state["governance_contract_sha256"], "audit_head":audit[-1]["sha256"],
              "patch_sha256":hashlib.sha256(patch).hexdigest(), "external_evaluation":evaluation_gate}
    approval = hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {**fields, "approval_delivery":approval,
            "changed_files":git(root,"diff","--no-ext-diff","--no-textconv","--no-renames",
                                "--name-only","-z",base,tree,"--").split("\0")[:-1],
            "workspace":str(workspace), "staged":False,
            "note":"Review candidate diff. Separate approval stages only; no commit, merge, push, test execution or cleanup."}, patch


def deliver(repo, runs_dir, task_id, approve=None):
    if os.environ.get("NOVA_INTERNAL") == "1":
        raise Blocked("nested delivery prohibited")
    root = root_for(repo)
    folder = Path(runs_dir).resolve() / safe_id(task_id)
    if folder.is_symlink() or not folder.is_dir():
        raise Blocked("missing or unsafe task folder")
    if folder.is_relative_to(root):
        raise Blocked("run storage must be outside source repository")
    lock = folder/"run.lock"
    if approve is None:
        if lock.exists() or lock.is_symlink():
            raise Blocked("run is locked")
        # Optimistic read-only preview; approval re-inspects under the lock.
        preview, _ = inspect(root,folder,task_id)
        if lock.exists() or lock.is_symlink():
            raise Blocked("run changed during preview")
        return preview
    try:
        fd = os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        raise Blocked("run is locked") from None
    os.close(fd)
    try:
        preview, patch = inspect(root,folder,task_id)
        if approve != preview["approval_delivery"]:
            raise Blocked("delivery approval missing or changed; preview again")
        # Revalidate target immediately before mutation. Git apply --index also
        # checks affected worktree and index entries, but does not isolate other processes.
        if (git(root,"status","--porcelain","--untracked-files=all") or
                git(root,"rev-parse","HEAD") != preview["base"] or
                git(root,"symbolic-ref","--short","HEAD") != preview["target_branch"]):
            raise Blocked("target changed since approval")
        binary_git(root,["apply","--check","--index","--binary","--whitespace=nowarn","-"],patch)
        binary_git(root,["apply","--index","--binary","--whitespace=nowarn","-"],patch)
        if (git(root,"write-tree") != preview["verified_tree"] or
                git(root,"rev-parse","HEAD") != preview["base"]):
            raise Blocked("post-stage integrity mismatch; inspect checkout manually, no automatic reset")
        return {**preview,"staged":True,
                "note":"Exact verified tree staged. Review staged diff and run trusted checks before separately approving a commit. Evidence retained."}
    finally:
        lock.unlink(missing_ok=True)
