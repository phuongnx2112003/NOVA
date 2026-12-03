import argparse
import json
import shutil
from pathlib import Path
from .core import Blocked, start, execute


def main():
    parser = argparse.ArgumentParser(prog="nova")
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run")
    run.add_argument("requirement")
    run.add_argument("--repo", type=Path, default=Path.cwd())
    run.add_argument("--accept", action="append", required=True)
    run.add_argument("--check", action="append", required=True, help='JSON argv, e.g. ["python","-m","unittest"]')
    run.add_argument("--primary", choices=["claude", "codex"], default="claude")
    run.add_argument("--mode", choices=["fast", "standard", "deep"], default="standard")
    run.add_argument("--repairs", type=int, default=2)
    run.add_argument("--timeout", type=int, default=600)
    for name in ("resume", "status"):
        sub.add_parser(name).add_argument("folder", type=Path)
    sub.add_parser("doctor")
    args = parser.parse_args()
    try:
        if args.action == "doctor":
            found = {name: shutil.which(name) for name in ("git", "claude", "codex")}
            print(json.dumps(found, indent=2))
            return 0 if all(found.values()) else 1
        if args.action == "run":
            folder = start(args.repo, args.requirement, args.accept,
                           [json.loads(s) for s in args.check], args.primary, args.mode,
                           args.repairs, args.timeout)
            print(f"Task folder: {folder}", flush=True)
            state = execute(folder)
        elif args.action == "resume":
            state = execute(args.folder)
        else:
            state = json.loads((args.folder / "state.json").read_text(encoding="utf-8"))
        print(json.dumps({k: state.get(k) for k in ("id", "phase", "branch", "workspace", "reason", "round")}, indent=2))
        return 0 if state["phase"] == "verified" else 1
    except (Blocked, OSError, ValueError) as exc:
        print(f"NOVA blocked: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
