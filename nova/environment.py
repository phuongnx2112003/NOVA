"""Native environment inspection and explicitly opted-in session bootstrap.

No permission changes, shell RC edits, global client config changes, or sandbox bypass.
A trusted host MCP process is not an OS-level sandbox or an authorization boundary.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from itertools import islice
from pathlib import Path

from . import __version__
from .core import Blocked, git
from .learning import read_json, safe_id
from .native import root_for, target, install, digest

MAX_SCAN = 1000


def nearest_directory(path):
    path = Path(path)
    while not path.exists():
        if path.is_symlink() or path.parent == path:
            raise OSError("missing or unsafe parent")
        path = path.parent
    if not path.is_dir():
        raise OSError("not a directory")
    return path


def check_write(path, probe):
    """A temporary file, not a Git ref, branch or task. Always remove our probe."""
    parent = nearest_directory(path)
    if not os.access(parent, os.W_OK | os.X_OK):
        raise PermissionError("directory is not writable/searchable")
    if hasattr(os, "statvfs") and os.statvfs(parent).f_flag & getattr(os,"ST_RDONLY",1):
        raise OSError("read-only filesystem")
    if probe:
        fd, name = tempfile.mkstemp(prefix=".nova-preflight-", dir=parent)
        try:
            os.close(fd)
        finally:
            Path(name).unlink()
    return str(parent)


def permission_preflight(repo, runs_dir=None, *, probe=True):
    root = root_for(repo)
    runs = Path(runs_dir or Path.home()/".nova"/"runs").absolute()
    common = Path(git(root,"rev-parse","--path-format=absolute","--git-common-dir"))
    gitdir = Path(git(root,"rev-parse","--absolute-git-dir"))
    locations = [("run_storage",runs),("git_metadata",common),
                 ("git_worktree_metadata",common/"worktrees"),
                 ("git_refs",common/"refs"/"heads"),("git_objects",common/"objects"),
                 ("git_index_directory",gitdir)]
    rows, blockers = [], []
    if runs.resolve().is_relative_to(root):
        blockers.append("Run storage must be outside the source repository")
    for name,path in locations:
        row = {"kind":name,"path":str(path),"writable":False}
        try:
            row["checked_directory"] = check_write(path,probe)
            row["writable"] = True
        except OSError as exc:
            row["error"] = str(exc)
            blockers.append(f"{name}: {path} is not writable in this execution environment; use a trusted project-bound host gateway or obtain scoped permission.")
        rows.append(row)
    return {"ready":not blockers,"write_probe":probe,"locations":rows,"blockers":blockers,
            "note":"Temporary write probes do not create a worktree or prove future permissions, provider quota, or OS isolation." if probe else
                   "Read-only access checks are advisory; a write probe is required before execution."}


def candidate_status(root, runs, head, head_tree):
    rows = []
    if not runs.is_dir():
        return rows, False
    entries = list(islice(runs.iterdir(),MAX_SCAN+1))
    for folder in entries[:MAX_SCAN]:
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            task_id = safe_id(folder.name)
            state_file = folder/"state.json"
            startup = not state_file.exists()
            state = read_json(folder/"startup.json" if startup else state_file)
            if state.get("id") != task_id or Path(state["repository"]).resolve()!=root:
                continue
            if startup and state.get("phase")=="startup_failed":
                status = "startup_failed"
            elif state.get("phase")=="verified":
                if state.get("verified_tree")==head_tree:
                    status = "exact_tree_at_head"
                elif state.get("base")==head:
                    status = "same_baseline_candidate"
                else:
                    status = "stale_baseline"
            else:
                continue
            rows.append({"task_id":task_id,"status":status,"locked":(folder/"run.lock").exists(),
                         "same_baseline":state.get("base")==head})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return sorted(rows,key=lambda r:r["task_id"]),len(entries)>MAX_SCAN


def project_status(repo, runs_dir=None):
    """Read-only project health. No model calls or automatic remediation."""
    root = root_for(repo)
    runs = Path(runs_dir or Path.home()/".nova"/"runs")
    head = git(root,"rev-parse","HEAD")
    head_tree = git(root,"rev-parse","HEAD^{tree}")
    status = git(root,"--no-optional-locks","status","--porcelain=v1",
                 "--untracked-files=all","--no-renames","-z")
    dirty = [row[3:] for row in status.split("\0") if len(row)>3]
    manifest = target(root,".nova/install.json")
    configuration = {"cli_version":__version__,"manifest_version":None,"mismatches":[],
                     "managed_only_dirty":False,"state":"not_installed","planned_changes":[]}
    if manifest.exists():
        try:
            doc = read_json(manifest,128000)
            files = doc["files"]
            if not isinstance(files,dict) or len(files)>100:
                raise ValueError("invalid manifest")
            configuration["manifest_version"] = doc.get("version")
            for rel,expected in files.items():
                p = target(root,rel)
                if not p.is_file() or p.stat().st_size>1_000_000 or digest(p.read_bytes())!=expected:
                    configuration["mismatches"].append(rel)
            configuration["managed_only_dirty"] = bool(dirty) and set(dirty)<=set(files)|{".nova/install.json"}
            if configuration["mismatches"]:
                configuration["state"]="checksum_conflict"
            else:
                plan = install(root,preview=True)
                configuration["planned_changes"]=plan["planned_changes"]
                configuration["state"]="current" if not plan["planned_changes"] else "update_available"
        except (Blocked,OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            configuration["state"]="conflict"
            configuration["error"]=str(exc)
    candidates,truncated = candidate_status(root,runs,head,head_tree)
    recommendations = []
    if configuration["state"] in ("conflict","checksum_conflict"):
        recommendations.append("Review managed-file conflicts manually; never overwrite or weaken protections.")
    if any(c["status"]=="same_baseline_candidate" for c in candidates):
        recommendations.append("Review same-baseline verified candidates before committing configuration; delivery still requires a clean target and separate approval.")
    if dirty:
        recommendations.append("Review and resolve dirty files before a coding run. Do not auto-stash, reset or commit.")
    if configuration["state"] in ("not_installed","update_available"):
        recommendations.append("Use nova sync --preview and review the planned maintenance, not a coding task; apply sync only with permission.")
    if any(c["status"]=="stale_baseline" for c in candidates):
        recommendations.append("A stale candidate is historical, not proof of delivery. Use a new approved task or separately reviewed manual integration; never auto-rebase.")
    if any(c["status"]=="startup_failed" for c in candidates):
        recommendations.append("Inspect retained startup failures; do not delete or retry automatically.")
    return {"repository":str(root),"base":head,"working_tree_clean":not dirty,
            "dirty_paths":dirty,"configuration":configuration,
            "candidates":candidates,"scan_limited":truncated,"recommendations":recommendations,
            "note":"Historical candidate metadata and local checksums, not fresh verification, publisher authentication or proof of delivery."}


def launch_plan(repo, client="codex", enable_execution=False, only=None, *, probe=False):
    if os.environ.get("NOVA_INTERNAL")=="1":
        raise Blocked("nested native client launch prohibited")
    if client not in ("claude","codex") or only not in (None,client):
        raise Blocked("single-provider session must match the interactive client")
    inherited = os.environ.get("NOVA_ONLY_PROVIDER")
    if inherited and (inherited not in ("claude","codex") or inherited!=client or only!=inherited):
        raise Blocked("cannot change inherited single-provider constraint")
    root = root_for(repo)
    executable = shutil.which(client)
    if not executable:
        raise Blocked(f"{client} CLI not found")
    if importlib.util.find_spec("mcp") is None:
        raise Blocked("install the NOVA MCP extra in its virtual environment")
    # A deterministic project-specific name avoids collisions with ordinary user MCP servers.
    name = "nova_native_"+hashlib.sha256(str(root).encode()).hexdigest()[:12]
    interpreter = str(Path(sys.executable).absolute())
    args = ["-I","-m","nova.mcp_server","--repo",str(root),"--preferred",client]
    if enable_execution:
        args.append("--enable-execution")
    if only:
        args.extend(["--only",only])
    if client=="codex":
        # Session-local CLI overrides, never persistent edits to config.toml.
        # Explicit prompt for mutation tools; read-only tools retain normal policy.
        q = lambda x:json.dumps(x,ensure_ascii=False)
        fields = {"command":q(interpreter),"args":q(args),"enabled":"true",
                  "required":"true","startup_timeout_sec":"30","tool_timeout_sec":"7200",
                  "default_tools_approval_mode":q("auto"),
                  "tools":'{nova_execute_task={approval_mode="prompt"},nova_execute_delivery={approval_mode="prompt"}}'}
        config = "mcp_servers."+name+"={"+",".join(k+"="+v for k,v in fields.items())+"}"
        argv = [executable,"-c",config]
    else:
        # Claude accepts inline JSON; keep the client's existing permission mode.
        config = json.dumps({"mcpServers":{name:{"command":interpreter,"args":args}}},
                            ensure_ascii=False)
        argv = [executable,"--mcp-config",config]
    environment = permission_preflight(root,probe=probe)
    return {"repository":str(root),"client":client,"server":name,"argv":argv,
            "execution_enabled":bool(enable_execution),"session_provider":only,
            "environment":environment,"project":project_status(root),
            "note":"Host stdio server has the launching account's rights. Keep client sandbox and tool confirmations; no permanent config changes. The actual host must pass its own preflight."}


def open_client(repo, client="codex", enable_execution=False, only=None, preview=False):
    plan = launch_plan(repo,client,enable_execution,only,probe=enable_execution and not preview)
    if preview:
        print(json.dumps(plan,ensure_ascii=False,indent=2))
        return 0
    if enable_execution and not plan["environment"]["ready"]:
        raise Blocked("; ".join(plan["environment"]["blockers"]))
    if enable_execution:
        # Host bootstrap only; core creates the unique per-task directory/worktree.
        (Path.home()/".nova"/"runs").mkdir(mode=0o700,parents=True,exist_ok=True)
    if plan["project"]["configuration"]["state"]!="current":
        print("NOVA: project configuration needs review; use nova inspect / nova sync --preview.",file=sys.stderr)
    if enable_execution:
        print("NOVA: confirm each execution/delivery tool call in the client; never grant permanent approval.",file=sys.stderr)
    env = os.environ.copy()
    if only:
        env["NOVA_ONLY_PROVIDER"]=only
    return subprocess.call(plan["argv"],cwd=plan["repository"],env=env)
