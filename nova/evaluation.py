"""Opt-in external, pinned holdout evaluation of a frozen verified Git tree.

Only the evaluator subprocess is container-isolated. Native coding agents and
ordinary checks are NOT isolated by this module. Local evidence is not signed.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath

from .core import Blocked, git, save
from .learning import read_json, safe_id
from .native import root_for, target
from .governance import digest, load as governance
from .verification import SECRET_PATH

POLICY_PATH = ".nova/evaluation.json"
MAX_FILES = 2000
MAX_BYTES = 32 * 1024 * 1024
MAX_SCRIPT = 256 * 1024
BACKEND = "docker-linux-readonly-v1"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def hex64(value):
    return isinstance(value,str) and re.fullmatch(r"[a-f0-9]{64}",value) is not None


def normalize_policy(value):
    if not isinstance(value,dict) or set(value)!={"version","image","suite_sha256","timeout"}:
        raise Blocked("evaluation policy requires version, image, suite_sha256 and timeout")
    if type(value["version"]) is not int or value["version"]!=1:
        raise Blocked("unsupported evaluation policy version")
    if not isinstance(value["image"],str) or not re.fullmatch(r"sha256:[a-f0-9]{64}",value["image"]):
        raise Blocked("evaluation requires a local immutable Docker image ID")
    if not hex64(value["suite_sha256"]) or type(value["timeout"]) is not int or not 1<=value["timeout"]<=300:
        raise Blocked("invalid evaluation digest or timeout (1..300 seconds)")
    return value


def evaluation_policy(root, base=None):
    """Only a committed policy activates the required delivery gate."""
    root = Path(root).resolve()
    path = target(root,POLICY_PATH)
    base = base or git(root,"rev-parse","HEAD")
    listing = git(root,"ls-tree",base,"--",POLICY_PATH)
    if not listing:
        if path.exists():
            raise Blocked("evaluation policy must be reviewed and committed before task")
        return None
    if not path.is_file() or path.stat().st_size>64000:
        raise Blocked("missing or oversized committed evaluation policy")
    if not listing.startswith(("100644 blob ","100755 blob ")):
        raise Blocked("evaluation policy must be a regular tracked file")
    current=normalize_policy(read_json(path,64000))
    committed=normalize_policy(json.loads(git(root,"show",base+":"+POLICY_PATH)))
    if current!=committed:
        raise Blocked("evaluation policy changed; new approved baseline required")
    return committed


def relative_file(name):
    if (not isinstance(name,str) or not name or "\\" in name or ":" in name or
            any(x in ("",".","..") or x.casefold()==".git" for x in name.split("/")) or
            PurePosixPath(name).is_absolute()):
        raise Blocked("unsafe file path in evaluator input")
    return name


def external_suite(path, root, runs, policy, criteria):
    original=Path(path).absolute()
    if original.is_symlink() or not original.is_file():
        raise Blocked("holdout manifest must be a regular file")
    path=original.resolve()
    if path.is_relative_to(root) or path.is_relative_to(runs):
        raise Blocked("holdout must be outside source and run storage")
    if path.stat().st_size>64000:
        raise Blocked("holdout manifest too large")
    raw=path.read_bytes()
    if sha(raw)!=policy["suite_sha256"]:
        raise Blocked("holdout manifest differs from committed digest")
    value=json.loads(raw)
    if (not isinstance(value,dict) or set(value)!={"version","criteria","checks"} or
            type(value["version"]) is not int or value["version"]!=1 or value["criteria"]!=criteria):
        raise Blocked("holdout manifest must match the exact task criteria")
    checks=value["checks"]
    if not isinstance(checks,list) or not 1<=len(checks)<=8:
        raise Blocked("holdout requires 1..8 checks")
    covered=set()
    ids=set()
    scripts=[]
    for c in checks:
        if not isinstance(c,dict) or set(c)!={"id","file","sha256","criteria"}:
            raise Blocked("invalid holdout check fields")
        ident=c["id"]
        if not isinstance(ident,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}",ident) or ident in ids:
            raise Blocked("invalid or duplicate holdout check id")
        ids.add(ident)
        refs=c["criteria"]
        if (not isinstance(refs,list) or not refs or
                any(type(i) is not int or not 1<=i<=len(criteria) for i in refs) or len(set(refs))!=len(refs)):
            raise Blocked("invalid holdout criterion mapping")
        covered.update(refs)
        rel=relative_file(c["file"])
        p=target(path.parent,rel)
        if (not p.is_file() or p.resolve().is_relative_to(root) or
                p.resolve().is_relative_to(runs) or p.stat().st_size>MAX_SCRIPT):
            raise Blocked("holdout script missing, unsafe or oversized")
        data=p.read_bytes()
        if not hex64(c["sha256"]) or sha(data)!=c["sha256"]:
            raise Blocked("holdout script digest mismatch")
        scripts.append(({"id":ident,"sha256":c["sha256"],"criteria":refs},data))
    if covered!=set(range(1,len(criteria)+1)):
        raise Blocked("holdout must link every criterion")
    return scripts


def git_bytes(root,*args):
    p=subprocess.run(["git",*args],cwd=root,stdin=subprocess.DEVNULL,
                     capture_output=True,timeout=60,check=False)
    if p.returncode:
        raise Blocked("cannot export approved Git tree")
    return p.stdout


def export_tree(root,tree,dest):
    """Export exact blobs, not checkout files, filters, archives or Git metadata."""
    if not isinstance(tree,str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}",tree):
        raise Blocked("invalid candidate tree")
    listing=git_bytes(root,"ls-tree","-rlz",tree)
    if len(listing)>2_000_000:
        raise Blocked("candidate listing exceeds limit")
    entries=listing.split(b"\0")[:-1]
    if not entries or len(entries)>MAX_FILES:
        raise Blocked("candidate file count exceeds evaluator limits")
    total=0
    names=set()
    dest.mkdir(mode=0o755)
    for row in entries:
        header,name=row.split(b"\t",1)
        mode,kind,oid,size=header.decode("ascii").split()
        rel=relative_file(name.decode("utf-8"))
        if (kind!="blob" or mode not in ("100644","100755") or not size.isdecimal()
                or SECRET_PATH.search(rel) or rel.casefold() in names):
            raise Blocked("candidate contains unsupported link, submodule, sensitive path or collision")
        names.add(rel.casefold())
        total+=int(size)
        if total>MAX_BYTES:
            raise Blocked("candidate exceeds evaluator byte budget")
        data=git_bytes(root,"cat-file","blob",oid)
        if len(data)!=int(size):
            raise Blocked("candidate blob size mismatch")
        path=dest/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o555 if mode=="100755" else 0o444)
    return {"files":len(entries),"bytes":total}


class DockerEvaluator:
    """Trusted local Linux Docker daemon; no automatic download or remote context."""
    def __init__(self,config_dir):
        self.exe=shutil.which("docker")
        if os.name!="posix" or not self.exe:
            raise Blocked("Linux/WSL Docker CLI and local Unix socket required")
        self.socket=Path("/var/run/docker.sock")
        if not self.socket.exists() or not stat.S_ISSOCK(self.socket.stat().st_mode):
            raise Blocked("local Docker socket unavailable")
        self.config_dir=Path(config_dir)
        self.config_dir.mkdir(mode=0o700)
        self.env={"PATH":os.defpath,"HOME":str(self.config_dir),
                  "DOCKER_CONFIG":str(self.config_dir)}
        self.prefix=[self.exe,"--host","unix:///var/run/docker.sock","--config",str(self.config_dir)]

    def call(self,args,timeout=20,ok=True):
        try:
            p=subprocess.run(self.prefix+args,env=self.env,cwd=self.config_dir,
                             stdin=subprocess.DEVNULL,capture_output=True,text=True,
                             encoding="utf-8",errors="replace",timeout=timeout,check=False)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise Blocked("Docker operation failed or timed out: "+args[0]) from exc
        if ok and p.returncode:
            raise Blocked("Docker operation denied or failed: "+args[0])
        return p

    def verify_image(self,image):
        result=self.call(["image","inspect",image])
        info=json.loads(result.stdout)
        if (not isinstance(info,list) or len(info)!=1 or info[0].get("Id")!=image or
                info[0].get("Os")!="linux" or info[0].get("Config",{}).get("Volumes")):
            raise Blocked("trusted local Linux image ID mismatch or image declares volumes")
        return image

    def run_check(self,image,candidate,script,timeout):
        name="nova-eval-"+uuid.uuid4().hex
        for p in (candidate,script):
            if "," in str(p) or "\n" in str(p):
                raise Blocked("unsupported Docker mount path")
        args=["run","--detach","--name",name,"--pull=never","--network=none",
              "--read-only","--cap-drop=ALL","--security-opt=no-new-privileges:true",
              "--user=65534:65534","--pids-limit=64","--memory=256m","--memory-swap=256m",
              "--cpus=1","--ulimit","nofile=256:256","--log-driver=none",
              "--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
              "--mount",f"type=bind,src={candidate},dst=/candidate,readonly",
              "--mount",f"type=bind,src={script},dst=/holdout.py,readonly",
              "--workdir","/candidate","--entrypoint","python",
              image,"-I","-B","/holdout.py"]
        began=time.monotonic()
        try:
            self.call(args,timeout=30)
            p=self.call(["wait",name],timeout=timeout)
            code=p.stdout.strip()
            if not re.fullmatch(r"\d{1,3}",code) or int(code)>255:
                raise Blocked("invalid container exit status")
            return {"exit_code":int(code),"elapsed_ms":round((time.monotonic()-began)*1000)}
        finally:
            # Never accept a result if we cannot confirm our named container is removed.
            self.call(["rm","-f",name],timeout=30,ok=False)
            check=self.call(["ps","-a","--filter","name=^/"+name+"$","--format","{{.Names}}"])
            if check.stdout.strip():
                raise Blocked("evaluation container cleanup failed; inspect named container "+name)


def receipt_status(root,folder,state,policy):
    """Required delivery gate, checked again under delivery lock."""
    if policy is None:
        return {"required":False,"status":"NOT_REQUIRED"}
    path=folder/"evaluation.json"
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("missing receipt")
        r=read_json(path,128000)
        if (r["status"]!="PASS" or r["backend"]!=BACKEND or
                r["task_id"]!=state["id"] or r["tree"]!=state["verified_tree"] or
                r["base"]!=state["base"] or r["contract_sha256"]!=state["governance_contract_sha256"] or
                r["evidence_hashes"]!=state["evidence_hashes"] or
                r["policy_sha256"]!=digest(policy) or r["suite_sha256"]!=policy["suite_sha256"] or
                r["image"]!=policy["image"]):
            raise ValueError("receipt mismatch")
        rows=r["checks"]
        if not isinstance(rows,list) or not 1<=len(rows)<=8:
            raise ValueError("invalid checks")
        if any(type(x["exit_code"]) is not int or x["exit_code"]!=0 or not hex64(x["sha256"]) or
               not isinstance(x["criteria"],list) or not x["criteria"] or
               any(type(i) is not int for i in x["criteria"]) for x in rows):
            raise ValueError("failed or invalid check")
        if {i for x in rows for i in x["criteria"]}!=set(range(1,len(state["criteria"])+1)):
            raise ValueError("holdout mapping incomplete")
        plan={k:r[k] for k in ("version","task_id","tree","base","contract_sha256",
              "evidence_hashes","policy_sha256","suite_sha256","image","backend","timeout")}
        plan["checks"]=[{k:x[k] for k in ("id","sha256","criteria")} for x in rows]
        if r["approval_evaluation"]!=digest(plan) or r["timeout"]!=policy["timeout"]:
            raise ValueError("receipt contract mismatch")
        return {"required":True,"status":"PASS","receipt_sha256":sha(path.read_bytes()),
                "checks":len(rows),"backend":BACKEND}
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        raise Blocked("required external holdout has no matching PASS receipt; run nova evaluate in trusted terminal") from None


def evaluate(repo,runs_dir,task_id,suite,approve=None,*,backend_factory=DockerEvaluator):
    from .delivery import inspect
    if os.environ.get("NOVA_INTERNAL")=="1":
        raise Blocked("nested evaluation prohibited")
    root=root_for(repo)
    runs=Path(runs_dir).resolve()
    folder=runs/safe_id(task_id)
    if folder.is_symlink() or not folder.is_dir() or folder.is_relative_to(root):
        raise Blocked("invalid task folder")
    lock=folder/"run.lock"
    def prepare():
        d,_=inspect(root,folder,task_id,require_evaluation=False)
        state=read_json(folder/"state.json")
        p=evaluation_policy(root,state["base"])
        if p is None:
            raise Blocked("commit an opt-in evaluation policy before creating the task")
        scripts=external_suite(suite,root,runs,p,state["criteria"])
        limits=governance(root)["policy"]
        # Separate evaluator budget, capped by the project's check/time ceilings.
        if len(scripts)>limits["max_check_calls"] or p["timeout"]>limits["max_timeout"]:
            raise Blocked("external evaluation exceeds governance limits")
        fields={"version":1,"task_id":task_id,"tree":d["verified_tree"],"base":d["base"],
                "contract_sha256":d["contract_sha256"],"evidence_hashes":d["evidence_hashes"],
                "policy_sha256":digest(p),"suite_sha256":p["suite_sha256"],"image":p["image"],
                "backend":BACKEND,"timeout":p["timeout"]}
        plan={**fields,"checks":[x for x,_ in scripts]}
        return {**plan,"approval_evaluation":digest(plan),"status":"PREVIEW"},scripts,state,p
    if approve is None:
        if (folder/"evaluation.json").exists() or (folder/"evaluation.json").is_symlink():
            raise Blocked("evaluation already attempted; preserve receipt and use a new task")
        if lock.exists() or lock.is_symlink():
            raise Blocked("run is locked")
        result,_,_,_=prepare()
        return result
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        raise Blocked("run is locked") from None
    os.close(fd)
    try:
        result,scripts,state,p=prepare()
        if approve!=result["approval_evaluation"]:
            raise Blocked("evaluation approval mismatch; preview again")
        receipt=folder/"evaluation.json"
        if receipt.is_symlink():
            raise Blocked("unsafe evaluation receipt")
        if receipt.exists():
            raise Blocked("evaluation already attempted; preserve receipt and use a new task")
        result["status"]="RUNNING"
        result["checks"]=[]
        save(receipt,result)
        try:
            with tempfile.TemporaryDirectory(prefix="nova-eval-",dir="/tmp" if os.name=="posix" else None) as temp:
                temp=Path(temp)
                if temp.resolve().is_relative_to(root) or temp.resolve().is_relative_to(runs):
                    raise Blocked("evaluation staging must be outside source and run storage")
                candidate=temp/"candidate"
                result["export"]=export_tree(root,state["verified_tree"],candidate)
                backend=backend_factory(temp/"docker-config")
                backend.verify_image(p["image"])
                for meta,data in scripts:
                    script=temp/"holdout.py"
                    script.write_bytes(data)
                    script.chmod(0o444)
                    observed=backend.run_check(p["image"],candidate,script,p["timeout"])
                    result["checks"].append({**meta,**observed})
                    # Windows maps chmod(0444) to the read-only attribute and
                    # refuses unlink until it is cleared. The evaluator has
                    # exited and its container has been removed at this point.
                    if os.name == "nt":
                        script.chmod(stat.S_IREAD | stat.S_IWRITE)
                    script.unlink()
                # Revalidate frozen tree/evidence after evaluation, never expose holdout output to agents.
                after,_=inspect(root,folder,task_id,require_evaluation=False)
                if after["verified_tree"]!=result["tree"] or after["evidence_hashes"]!=result["evidence_hashes"]:
                    raise Blocked("candidate changed during evaluation")
                result["status"]="PASS" if all(x["exit_code"]==0 for x in result["checks"]) else "FAIL"
        except (Blocked,OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
            result["status"]="BLOCKED"
            result["failure_kind"]=type(exc).__name__
            if isinstance(exc,Blocked):
                result["diagnostic"]=str(exc)[:300]
        finally:
            if result["status"]=="RUNNING":
                result["status"]="BLOCKED"
            save(receipt,result)
        return result
    finally:
        lock.unlink(missing_ok=True)
