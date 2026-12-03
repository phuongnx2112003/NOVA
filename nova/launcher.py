"""User-owned POSIX launchers for an existing NOVA virtual environment."""
import os
import shlex
import sys
from pathlib import Path
from .core import Blocked


def launchers(apply=False, home=None, interpreter=None):
    if os.name != "posix":
        raise Blocked("launcher setup supports POSIX/WSL; use installed console scripts on Windows")
    if os.environ.get("NOVA_INTERNAL") == "1":
        raise Blocked("nested launcher installation prohibited")
    if interpreter is None and sys.prefix == sys.base_prefix:
        raise Blocked("activate the NOVA virtual environment before creating launchers")
    python = Path(interpreter or sys.executable).absolute()
    if not python.is_file():
        raise Blocked("interpreter not found")
    folder = Path(home or Path.home()) / ".local" / "bin"
    if folder.is_symlink() or folder.parent.is_symlink():
        raise Blocked("refusing symlinked launcher directory")
    # Isolated Python prevents a same-named module in the current project
    # or PYTHONPATH from shadowing the installed harness.
    q = shlex.quote
    desired = {}
    for name, module in (("nova", "nova"), ("nova-mcp", "nova.mcp_server")):
        desired[folder / name] = ("#!/bin/sh\nexport PATH=" + q(str(python.parent)) +
            ':"$PATH"\nexec ' + q(str(python)) + " -I -m " + module + ' "$@"\n')
    conflicts = []
    for path, body in desired.items():
        if path.is_symlink() or (path.exists() and (
                not path.is_file() or path.read_text(encoding="utf-8") != body
                or not os.access(path, os.X_OK))):
            conflicts.append(str(path))
    if apply:
        if conflicts:
            raise Blocked("existing launchers preserved; inspect manually: " + ", ".join(conflicts))
        folder.mkdir(parents=True, exist_ok=True)
        for path, body in desired.items():
            if not path.exists():
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(body)
    return {"applied": apply, "paths": [str(p) for p in desired],
            "conflicts": conflicts, "interpreter": str(python),
            "on_path": str(folder) in os.environ.get("PATH", "").split(os.pathsep),
            "note": "No shell configuration changed. Keep this virtual environment; add ~/.local/bin to PATH if needed."}
