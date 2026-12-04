import io
import json
import os
from contextlib import redirect_stdout
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova import __version__
from nova.core import Blocked, git, invoke
from nova.native import install, submit
from nova.dx import task
from nova.environment import permission_preflight, project_status, launch_plan, open_client
from nova.gateway import Gateway


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.repo=self.home/"project"
        self.repo.mkdir()
        self.runs=self.home/"runs"
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        install(self.repo)
        (self.repo/".nova/profile.json").write_text('{"checks":[["python","-V"]]}',encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","base")
        available=patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
        available.start()
        self.addCleanup(available.stop)

    def test_permission_probe_leaves_no_task_or_probe(self):
        index=self.repo/git(self.repo,"rev-parse","--git-path","index")
        before=index.read_bytes()
        result=permission_preflight(self.repo,self.runs)
        self.assertTrue(result["ready"],result)
        self.assertFalse(self.runs.exists())
        self.assertEqual(list(self.home.rglob(".nova-preflight-*")),[])
        self.assertEqual(index.read_bytes(),before)

    def test_permission_blocker_has_no_approval_and_no_execution(self):
        failure={"ready":False,"blockers":["git_metadata: read-only filesystem"]}
        with patch("nova.environment.permission_preflight",return_value=failure):
            p=task(self.repo,"Add function",["Works"],primary="codex",mode="fast")
            self.assertIsNone(p["approval_request"])
            self.assertIn("git_metadata",p["routing"]["blockers"][0])
            with patch("nova.native.start") as starter:
                with self.assertRaisesRegex(Blocked,"git_metadata"):
                    task(self.repo,"Add function",["Works"],primary="codex",mode="fast",approve="0"*64)
                starter.assert_not_called()

    def test_sync_preview_is_readonly_and_updates_only_managed(self):
        path=self.repo/".nova/install.json"
        doc=json.loads(path.read_text())
        doc["version"]="2.0.4"
        path.write_text(json.dumps(doc),encoding="utf-8")
        before=path.read_bytes()
        preview=install(self.repo,preview=True)
        self.assertEqual(preview["planned_changes"],[".nova/install.json"])
        self.assertEqual(path.read_bytes(),before)
        r=project_status(self.repo,self.runs)
        self.assertEqual(r["configuration"]["state"],"update_available")
        self.assertTrue(r["configuration"]["managed_only_dirty"])
        install(self.repo)
        self.assertEqual(json.loads(path.read_text())["version"],__version__)

    def test_managed_conflict_not_overwritten(self):
        path=self.repo/"AGENTS.md"
        path.write_text("user change",encoding="utf-8")
        self.assertEqual(project_status(self.repo,self.runs)["configuration"]["state"],"checksum_conflict")
        with self.assertRaises(Blocked):
            install(self.repo,preview=True)
        self.assertEqual(path.read_text(),"user change")

    def test_scoped_candidate_status(self):
        base=git(self.repo,"rev-parse","HEAD")
        self.runs.mkdir()
        for ident,repo,old,phase in [
                ("abc123def456",self.repo,base,"verified"),
                ("abc123def457",self.repo,"0"*40,"verified"),
                ("abc123def458",self.home/"other",base,"verified"),
                ("abc123def459",self.repo,base,"startup_failed")]:
            folder=self.runs/ident
            folder.mkdir()
            (folder/("startup.json" if phase=="startup_failed" else "state.json")).write_text(json.dumps(
                {"id":ident,"repository":str(repo),"base":old,"phase":phase,"requirement":"PRIVATE"}))
        result=project_status(self.repo,self.runs)
        self.assertEqual([r["status"] for r in result["candidates"]],
                         ["same_baseline_candidate","stale_baseline","startup_failed"])
        self.assertNotIn("PRIVATE",json.dumps(result))

    def test_explicit_single_provider_session_and_sensitive_denial(self):
        with patch.dict(os.environ,{"NOVA_ONLY_PROVIDER":"codex"}):
            p=task(self.repo,"Add function",["Works"])
            self.assertEqual(p["routing"]["required_agents"],["codex"])
            self.assertEqual(p["routing"]["mode"],"fast")
            self.assertEqual(p["session_provider"],"codex")
            with self.assertRaises(Blocked):
                task(self.repo,"Add function",["Works"],mode="standard")
            p=task(self.repo,"Change authentication",["Works"])
            self.assertIsNone(p["approval_request"])
            with self.assertRaises(Blocked):
                invoke("claude","planner","no",self.repo,1)

    def test_codex_session_launch_plan_never_writes_config(self):
        with patch("nova.environment.shutil.which",return_value="/fake/codex"), \
             patch("nova.environment.importlib.util.find_spec",return_value=True):
            p=launch_plan(self.repo,"codex",True,"codex")
        self.assertTrue(p["execution_enabled"])
        self.assertEqual(p["session_provider"],"codex")
        cfg=p["argv"][2]
        self.assertIn("--enable-execution",cfg)
        self.assertIn('nova_execute_task={approval_mode="prompt"}',cfg)
        self.assertIn('nova_execute_delivery={approval_mode="prompt"}',cfg)
        self.assertNotIn("danger-full-access",cfg)
        self.assertEqual(git(self.repo,"status","--porcelain"),"")

    def test_readonly_launch_default_and_explicit_provider(self):
        with patch("nova.environment.shutil.which",return_value="/fake/claude"), \
             patch("nova.environment.importlib.util.find_spec",return_value=True):
            p=launch_plan(self.repo,"claude")
            self.assertFalse(p["execution_enabled"])
            config=json.loads(p["argv"][2])
            server=next(iter(config["mcpServers"].values()))
            self.assertNotIn("--enable-execution",server["args"])
            with self.assertRaises(Blocked):
                launch_plan(self.repo,"claude",True,"codex")

    def test_open_creates_storage_and_launches_only_explicitly(self):
        with patch("nova.environment.Path.home",return_value=self.home), \
             patch("nova.environment.shutil.which",return_value="/fake/codex"), \
             patch("nova.environment.importlib.util.find_spec",return_value=True), \
             patch("nova.environment.subprocess.call",return_value=0) as launch:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(open_client(self.repo,"codex",True,"codex",preview=True),0)
            self.assertFalse((self.home/".nova/runs").exists())
            launch.assert_not_called()
            self.assertEqual(open_client(self.repo,"codex",True,"codex"),0)
            self.assertTrue((self.home/".nova/runs").is_dir())
            self.assertEqual(launch.call_args.kwargs["env"]["NOVA_ONLY_PROVIDER"],"codex")
            self.assertEqual(launch.call_args.kwargs["cwd"],str(self.repo.resolve()))

    def test_delivery_ticket_one_attempt_and_scope(self):
        gateway=Gateway(self.repo,True,"codex")
        path=str(self.repo.resolve())
        with patch("nova.gateway.deliver",return_value={"approval_delivery":"a"*64,"staged":False}) as d:
            p=gateway.preview_delivery(path,"abc123def456")
            with self.assertRaises(Blocked):
                gateway.execute_delivery(str(self.home),p["preview_id"],p["approval_delivery"])
            with self.assertRaises(Blocked):
                gateway.execute_delivery(path,p["preview_id"],"b"*64)
            with self.assertRaises(Blocked):
                gateway.execute_delivery(path,p["preview_id"],p["approval_delivery"])
            self.assertEqual(d.call_count,1)
            p=gateway.preview_delivery(path,"abc123def456")
            gateway.execute_delivery(path,p["preview_id"],p["approval_delivery"])
            self.assertEqual(d.call_args.args[-1],"a"*64)
            with self.assertRaises(Blocked):
                gateway.execute_delivery(path,p["preview_id"],p["approval_delivery"])


    def test_gateway_host_execution_and_delivery_without_live_model(self):
        from nova.core import execute
        calls=[]
        def agent(name,role,prompt,cwd,timeout):
            calls.append((name,role))
            if role=="planner":
                return "Add answer.txt"
            if role=="builder":
                (Path(cwd)/"answer.txt").write_text("new",encoding="utf-8")
                return "Done"
            return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS",
                               "evidence":"answer.txt"}],"findings":[]})
        with patch("nova.environment.Path.home",return_value=self.home), \
             patch.dict(os.environ,{"NOVA_ONLY_PROVIDER":"codex"}), \
             patch("nova.native.execute",side_effect=lambda folder:execute(folder,agent)):
            # real task/approval/worktree/evidence/delivery, only model adapter mocked.
            gateway=Gateway(self.repo,True,"codex")
            path=str(self.repo.resolve())
            p=gateway.preview(path,"Add answer file",["Works"])
            self.assertTrue(p["approval_request"])
            self.assertFalse((self.repo/"answer.txt").exists())
            result=gateway.execute(path,p["preview_id"],p["approval_request"])
            self.assertEqual(result["phase"],"verified")
            self.assertEqual(calls,[("codex","planner"),("codex","builder"),("codex","reviewer")])
            self.assertFalse((self.repo/"answer.txt").exists())
            self.assertEqual(git(self.repo,"status","--porcelain"),"")
            delivery=gateway.preview_delivery(path,result["id"])
            self.assertFalse(delivery["staged"])
            done=gateway.execute_delivery(path,delivery["preview_id"],delivery["approval_delivery"])
            self.assertTrue(done["staged"])
            self.assertEqual((self.repo/"answer.txt").read_text(),"new")
            self.assertEqual(git(self.repo,"rev-parse","HEAD"),p["base"])
            self.assertTrue(Path(result["task_folder"]).is_dir())
