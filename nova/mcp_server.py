"""Optional local stdio MCP. Execution is explicitly enabled per bound project."""
import argparse
import os
import shutil
from pathlib import Path
from . import __version__
from .core import Blocked
from .gateway import Gateway
from .routing import resolve


def create_server(repo=None, enable_execution=False, preferred="claude"):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    if enable_execution and repo is None:
        raise Blocked("--enable-execution requires an explicit --repo")
    gateway = Gateway(repo, enable_execution, preferred) if repo is not None else None
    server = FastMCP("NOVA")
    read = ToolAnnotations(readOnlyHint=True)

    @server.tool(annotations=read)
    def nova_capabilities() -> dict:
        """Report modes, CLI availability, bound project and execution opt-in; not authentication."""
        return {"version": __version__, "modes": ["auto", "fast", "standard", "deep"],
                "available": {x: bool(shutil.which(x)) for x in ("git", "claude", "codex")},
                "repository": str(gateway.root) if gateway else None,
                "execution_enabled": bool(gateway and gateway.enabled),
                "session_provider": os.environ.get("NOVA_ONLY_PROVIDER"),
                "approval_note":"Execution opt-in is not human authentication; require separate tool-call confirmation."}

    @server.tool(annotations=read)
    def nova_request_schema() -> dict:
        """Describe CLI request format without executing commands."""
        return {"required": ["requirement", "criteria"],
                "optional": ["primary", "mode", "checks", "repairs", "timeout", "preferred", "context_bytes", "verification", "modules"],
                "checks": "nonempty trusted argv arrays or project profile; MCP inherits committed checks only"}

    @server.tool(annotations=read)
    def nova_route(requirement: str, criteria: list[str] | None = None,
                   preferred: str = "claude") -> dict:
        """Explain a proposed route without model calls."""
        return resolve(requirement, criteria or [], preferred=preferred)

    if gateway:
        @server.tool(annotations=read)
        def nova_preview_task(repository: str, requirement: str, criteria: list[str],
                              primary: str | None = None, mode: str | None = None) -> dict:
            """Preview a coding change in the bound repo. No model calls. Show entire preview to user."""
            return gateway.preview(repository, requirement, criteria, primary, mode)

        @server.tool(annotations=read)
        def nova_project_status(repository: str) -> dict:
            """Inspect configuration version, dirty paths, candidate baselines and remediation options."""
            return gateway.status(repository)

        @server.tool(annotations=read)
        def nova_preview_delivery(repository: str, task_id: str) -> dict:
            """Read-only preview of exact verified candidate staging; review diff and obtain approval."""
            return gateway.preview_delivery(repository,task_id)

        @server.tool(annotations=read)
        def nova_task_report(repository: str, task_id: str) -> dict:
            """Read scoped historical evidence presence and usage summary, not raw transcripts."""
            return gateway.task_report(repository, task_id)

        @server.tool(annotations=read)
        def nova_task_history(repository: str, limit: int = 10) -> dict:
            """List historical task metadata for the bound project."""
            return gateway.history(repository, limit)

        if gateway.enabled:
            @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                                       idempotentHint=False, openWorldHint=True))
            def nova_execute_task(repository: str, preview_id: str, approval_request: str) -> dict:
                """Paid execution: only after explicit human confirmation of exact preview and client tool-call permission. Never auto-approve, retry, merge or resume."""
                return gateway.execute(repository, preview_id, approval_request)

            @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                                       idempotentHint=False, openWorldHint=True))
            def nova_execute_delivery(repository: str, preview_id: str, approval_delivery: str) -> dict:
                """Stage a reviewed candidate only after separate human and client confirmation. No commit or merge."""
                return gateway.execute_delivery(repository,preview_id,approval_delivery)
    return server


def main():
    parser = argparse.ArgumentParser(prog="nova-mcp")
    parser.add_argument("--repo", type=Path, help="Bind tools to one trusted local project")
    parser.add_argument("--enable-execution", action="store_true", help="Opt in to paid execution; require client confirmations")
    parser.add_argument("--preferred", choices=("claude", "codex"), default="claude")
    parser.add_argument("--only", choices=("claude","codex"), help="Explicit single-provider session")
    args = parser.parse_args()
    if args.only:
        if os.environ.get("NOVA_ONLY_PROVIDER") not in (None,args.only):
            raise SystemExit("cannot change inherited single-provider constraint")
        os.environ["NOVA_ONLY_PROVIDER"] = args.only
    try:
        server = create_server(args.repo, args.enable_execution, args.preferred)
    except ImportError:
        raise SystemExit('Install with python -m pip install -e ".[mcp]"')
    except (Blocked, OSError, ValueError) as exc:
        raise SystemExit(str(exc))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
