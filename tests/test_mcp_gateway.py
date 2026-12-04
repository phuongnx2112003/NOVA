"""Opt-in actual MCP stdio smoke; no provider calls, no approved execution."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from nova.core import git
from nova.native import install


class MCPGatewaySmoke(unittest.TestCase):
    def check_transport(self, execution_enabled):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        import anyio

        async def check(repo, enabled, bound):
            args = ["-m", "nova.mcp_server"]
            if bound:
                args += ["--repo", str(repo)]
            if enabled:
                args += ["--enable-execution"]
            params = StdioServerParameters(command=sys.executable, args=args)
            # Bound the whole session including transport setup and shutdown;
            # each awaited protocol operation has its own deadline.
            with anyio.fail_after(60):
                async with stdio_client(params) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        with anyio.fail_after(15):
                            await session.initialize()
                        with anyio.fail_after(15):
                            tools = {t.name for t in (await session.list_tools()).tools}
                        self.assertIn("nova_capabilities", tools)
                        self.assertIn("nova_request_schema", tools)
                        self.assertIn("nova_route", tools)
                        self.assertEqual("nova_preview_task" in tools, bound)
                        self.assertEqual("nova_execute_task" in tools, enabled)
                        self.assertEqual("nova_project_status" in tools, bound)
                        self.assertEqual("nova_preview_delivery" in tools, bound)
                        self.assertEqual("nova_execute_delivery" in tools, enabled)

                        async def call(name, arguments, error=False):
                            with anyio.fail_after(15):
                                result = await session.call_tool(name, arguments)
                            self.assertEqual(result.isError, error, name)

                        await call("nova_capabilities", {})
                        await call("nova_request_schema", {})
                        await call("nova_route", {"requirement":"Add function", "criteria":["Works"]})
                        if bound:
                            await call("nova_preview_task", {
                                "repository":str(repo.resolve()), "requirement":"Add function",
                                "criteria":["Works"]})
                            await call("nova_task_history", {"repository":str(repo.resolve())})
                            await call("nova_project_status", {"repository":str(repo.resolve())})
                            await call("nova_preview_task", {
                                "repository":str(repo.parent.resolve()), "requirement":"Add function",
                                "criteria":["Works"]}, error=True)
                        if enabled:
                            # Invalid approval only; never execute a real task or agent.
                            await call("nova_execute_task", {"repository":str(repo.resolve()),
                                "preview_id":"bad", "approval_request":"bad"}, error=True)
                            await call("nova_execute_delivery", {"repository":str(repo.resolve()),
                                "preview_id":"bad","approval_delivery":"bad"}, error=True)

        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)/"repo"
            repo.mkdir()
            git(repo,"init")
            git(repo,"config","user.name","NOVA test")
            git(repo,"config","user.email","nova@example.invalid")
            install(repo)
            (repo/".nova/profile.json").write_text('{"checks":[["python","-V"]]}',encoding="utf-8")
            git(repo,"add",".")
            git(repo,"commit","-m","base")
            base = git(repo,"rev-parse","HEAD")
            cases = [(True, True)] if execution_enabled else [(False, False),(True, False)]
            for bound, enabled in cases:
                with self.subTest(bound=bound, enabled=enabled):
                    asyncio.run(check(repo,enabled,bound))
            self.assertEqual(git(repo,"status","--porcelain"),"")
            self.assertEqual(git(repo,"rev-parse","HEAD"),base)

    @unittest.skipUnless(os.environ.get("NOVA_TEST_MCP")=="1","opt-in read-only MCP transport")
    def test_readonly_transport(self):
        self.check_transport(False)

    @unittest.skipUnless(os.environ.get("NOVA_TEST_MCP_EXECUTION")=="1",
                         "separate opt-in execution-tool exposure test; invalid approval only")
    def test_execution_tool_rejects_invalid_approval(self):
        self.check_transport(True)
