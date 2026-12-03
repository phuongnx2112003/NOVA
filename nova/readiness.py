"""Local environment probes; authenticated smoke tests are explicitly separate."""
import importlib.util
import os
import platform
import shutil
import sys
from . import __version__
from .core import run


def readiness(cwd):
    tools = {}
    for name in ("git", "claude", "codex"):
        path = shutil.which(name)
        entry = {"available": bool(path), "version": None}
        if path:
            try:
                result = run([path, "--version"], cwd, timeout=15)
                entry["version"] = result.stdout.strip()[:300] if result.returncode == 0 else None
            except (OSError, TimeoutError, __import__("subprocess").TimeoutExpired):
                pass
        tools[name] = entry
    return {"nova": __version__, "python": platform.python_version(),
            "platform": platform.system(), "wsl": bool(os.environ.get("WSL_DISTRO_NAME")),
            "tools": tools, "optional": {x: importlib.util.find_spec(x) is not None
                                        for x in ("playwright", "mcp")},
            "ready_for_smoke_test": sys.version_info >= (3,10) and all(v["version"] for v in tools.values()),
            "authenticated": "not checked",
            "note": "Version probes only; no model calls, no guarantee of sandbox or native compatibility. WSL/Linux recommended."}
