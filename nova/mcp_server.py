"""Optional read-only MCP integration."""
import shutil
from . import __version__
from .routing import resolve


def main():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise SystemExit('Install with python -m pip install -e ".[mcp]"')
    server = FastMCP("NOVA")

    @server.tool()
    def nova_capabilities() -> dict:
        """Report NOVA workflow modes and CLI availability, not authentication."""
        return {"version": __version__, "modes": ["auto", "fast", "standard", "deep"],
                "available": {x: bool(shutil.which(x)) for x in ("git", "claude", "codex")}}

    @server.tool()
    def nova_request_schema() -> dict:
        """Describe request format without executing any command."""
        return {"required": ["requirement", "criteria"],
                "optional": ["primary", "mode", "checks", "repairs", "timeout", "preferred", "context_bytes", "verification"],
                "checks": "nonempty trusted argv arrays or project profile",
                "example": {"requirement": "Fix bug", "criteria": ["Regression passes"],
                            "checks": [["python", "-m", "unittest", "discover"]]}}

    @server.tool()
    def nova_route(requirement: str, criteria: list[str] | None = None,
                   preferred: str = "claude") -> dict:
        """Explain a proposed route without writing files or invoking models."""
        return resolve(requirement, criteria or [], preferred=preferred)

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
