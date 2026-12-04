import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.core import Blocked, execute, git, review_result, run, start
from nova.native import install, submit
from nova.verification import policy, preflight


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root/"repo"
        self.repo.mkdir()
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"a.txt").write_text("old")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","base")

    def task(self, **kwargs):
        return start(self.repo,"Adjust behavior",["Works"],[[sys.executable,"-c","pass"]],
                     home=self.root/"runs", **kwargs)

    def agent(self, name, role, prompt, cwd, timeout):
        if role == "builder":
            (Path(cwd)/"a.txt").write_text("new")
        if role == "reviewer":
            return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS","evidence":"a.txt:1"}],"findings":[]})
        return "plan"

    def test_review_boolean_id_rejected(self):
        with self.assertRaises(Blocked):
            review_result('{"status":"PASS","criteria":[{"id":true,"status":"PASS","evidence":"x"}],"findings":[]}',1)

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
    def test_request_digest_binds_checks_and_head(self,_):
        path = self.root/"request.json"
        data = {"requirement":"Adjust behavior","criteria":["Works"],"checks":[[sys.executable,"-V"]],
                "primary":"claude","mode":"standard"}
        path.write_text(json.dumps(data))
        preview = submit(self.repo,path,True)
        self.assertIsNotNone(preview["approval_request"])
        data["checks"] = [[sys.executable,"-c","pass"]]
        path.write_text(json.dumps(data))
        with self.assertRaises(Blocked):
            submit(self.repo,path,expected_request=preview["approval_request"])
        path.write_text(json.dumps({**data,"checks":[[sys.executable,"-V"]]}))
        git(self.repo,"commit","--allow-empty","-m","changed head")
        with self.assertRaises(Blocked):
            submit(self.repo,path,expected_request=preview["approval_request"])

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
    def test_request_approval_positive(self,_):
        path = self.root/"request.json"
        path.write_text(json.dumps({"requirement":"Adjust behavior","criteria":["Works"],
                       "checks":[[sys.executable,"-V"]],"primary":"claude","mode":"standard"}))
        preview = submit(self.repo,path,True)
        with patch("nova.native.start", return_value=self.root/"fixture") as starter:
            (self.root/"fixture").mkdir()
            (self.root/"fixture/state.json").write_text(json.dumps({"base":preview["base"]}))
            with patch("nova.native.execute",return_value={"phase":"verified"}):
                self.assertEqual(submit(self.repo,path,expected_request=preview["approval_request"])["phase"],"verified")
            starter.assert_called_once()

    def test_profile_protection_cannot_be_removed_by_request(self):
        install(self.repo)
        p=self.repo/".nova/profile.json"
        d=json.loads(p.read_text())
        d["verification"]={"protected_paths":["tests/holdout"]}
        p.write_text(json.dumps(d))
        req=self.root/"request.json"
        req.write_text(json.dumps({"requirement":"Adjust behavior","criteria":["Works"],
                                   "checks":[[sys.executable,"-V"]],"verification":{}}))
        preview=submit(self.repo,req,True)
        self.assertIn("tests/holdout",preview["request"]["verification"]["protected_paths"])

    def test_evidence_tamper_invalidates_verified_state(self):
        folder=self.task()
        self.assertEqual(execute(folder,self.agent)["phase"],"verified")
        (folder/"review.json").write_text("{}")
        self.assertEqual(execute(folder,self.agent)["phase"],"blocked")

    def test_invalid_phase_fails_closed(self):
        folder=self.task()
        p=folder/"state.json"
        s=json.loads(p.read_text())
        s["phase"]="unexpected"
        p.write_text(json.dumps(s))
        with self.assertRaises(Blocked):
            execute(folder,self.agent)
        self.assertFalse((folder/"run.lock").exists())

    def test_workspace_mismatch_refused(self):
        folder=self.task()
        p=folder/"state.json"
        s=json.loads(p.read_text())
        s["workspace"]=str(self.repo)
        p.write_text(json.dumps(s))
        with self.assertRaises(Blocked):
            execute(folder,self.agent)
        self.assertEqual((self.repo/"a.txt").read_text(),"old")

    def test_run_storage_inside_repo_refused(self):
        with self.assertRaises(Blocked):
            start(self.repo,"Adjust behavior",["Works"],[["git","status"]],home=self.repo/"runs")

    def test_stale_review_removed_on_replay(self):
        folder=self.task()
        (folder/"review.json").write_text('{"status":"PASS"}')
        def interrupt(name,role,prompt,cwd,timeout):
            if role=="builder":
                raise KeyboardInterrupt
            return self.agent(name,role,prompt,cwd,timeout)
        with self.assertRaises(KeyboardInterrupt):
            execute(folder,interrupt)
        self.assertFalse((folder/"review.json").exists())

    def test_secret_in_context_or_removal_is_blocked(self):
        for prefix in (" ","-","+"):
            self.assertTrue(preflight(["a.py"],prefix+'api_key = "sk-abcdefghijklmnopqrstuv"',policy({},1,1)))

    @unittest.skipUnless(os.name=="posix","POSIX process-group behavior")
    def test_timeout_kills_ordinary_descendant(self):
        marker=self.root/"marker"
        child="import time; from pathlib import Path; time.sleep(1.5); Path("+repr(str(marker))+").touch()"
        parent="import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',"+repr(child)+"]); time.sleep(30)"
        with self.assertRaises(subprocess.TimeoutExpired):
            run([sys.executable,"-c",parent],self.repo,timeout=0.5)
        time.sleep(1.7)
        self.assertFalse(marker.exists())
