"""Optional actual MCP stdio transport smoke, with no provider calls."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from nova.core import git
from nova.native import install


@unittest.skipUnless(os.environ.get("NOVA_TEST_MCP")=="1","opt-in MCP SDK transport test")
class MCPGatewaySmoke(unittest.TestCase):
    def test_transport_and_tool_exposure(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def check(repo, enabled, bound):
            args=["-m","nova.mcp_server"]
            if bound:
                args+=["--repo",str(repo)]
            if enabled:
                args+=["--enable-execution"]
            params=StdioServerParameters(command=sys.executable,args=args)
            async with stdio_client(params) as (reader,writer):
                async with ClientSession(reader,writer) as session:
                    await session.initialize()
                    tools={t.name for t in (await session.list_tools()).tools}
                    self.assertIn("nova_capabilities",tools)
                    self.assertEqual("nova_preview_task" in tools,bound)
                    self.assertEqual("nova_execute_task" in tools,enabled)
                    result=await session.call_tool("nova_capabilities",{})
                    self.assertFalse(result.isError)
                    if bound:
                        result=await session.call_tool("nova_preview_task",{
                            "repository":str(repo.resolve()),"requirement":"Add function","criteria":["Works"]})
                        self.assertFalse(result.isError)
                        if enabled:
                            bad=await session.call_tool("nova_execute_task",{
                                "repository":str(repo.resolve()),"preview_id":"bad","approval_request":"bad"})
                            self.assertTrue(bad.isError)

        with tempfile.TemporaryDirectory() as temp:
            repo=Path(temp)
            git(repo,"init")
            git(repo,"config","user.name","NOVA test")
            git(repo,"config","user.email","nova@example.invalid")
            install(repo)
            (repo/".nova/profile.json").write_text('{"checks":[["python","-V"]]}')
            git(repo,"add",".")
            git(repo,"commit","-m","base")
            for bound,enabled in ((False,False),(True,False),(True,True)):
                asyncio.run(check(repo,enabled,bound))
            self.assertEqual(git(repo,"status","--porcelain"),"")
