import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.core import Blocked, git
from nova.native import install
from nova.gateway import Gateway
from nova.launcher import launchers


class GatewayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "NOVA test")
        git(self.repo, "config", "user.email", "nova@example.invalid")
        install(self.repo)
        (self.repo/".nova/profile.json").write_text(json.dumps({"checks":[["python","-V"]]}))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "base")
        availability = patch("nova.routing.available_agents", return_value={"claude":True,"codex":True})
        availability.start()
        self.addCleanup(availability.stop)
        self.gateway = Gateway(self.repo, True, "codex")
        self.path = str(self.repo.resolve())

    def preview(self):
        return self.gateway.preview(self.path, "Add function", ["Works"])

    def test_preview_inherits_checks_and_prefers_current_agent(self):
        result = self.preview()
        self.assertFalse(result["executed"])
        self.assertEqual(result["request"]["checks"], [["python","-V"]])
        self.assertEqual(result["routing"]["primary"], "codex")
        self.assertEqual(git(self.repo,"status","--porcelain"), "")

    def test_disabled_execution(self):
        g = Gateway(self.repo)
        r = g.preview(self.path,"Add function",["Works"])
        self.assertFalse(r["execution_enabled"])
        with self.assertRaises(Blocked):
            g.execute(self.path,r["preview_id"],r["approval_request"])

    def test_wrong_repo_and_dirty_checkout(self):
        with self.assertRaises(Blocked):
            self.gateway.preview(str(self.root),"Add function",["Works"])
        (self.repo/"dirty.txt").write_text("dirty")
        with self.assertRaises(Blocked):
            self.preview()

    def test_changed_baseline_denied(self):
        r = self.preview()
        git(self.repo,"commit","--allow-empty","-m","changed")
        with self.assertRaisesRegex(Blocked,"changed"):
            self.gateway.execute(self.path,r["preview_id"],r["approval_request"])

    def test_replaced_preview_and_wrong_hash(self):
        old = self.preview()
        new = self.preview()
        self.assertNotEqual(old["preview_id"], new["preview_id"])
        with self.assertRaises(Blocked):
            self.gateway.execute(self.path,old["preview_id"],old["approval_request"])
        r = self.preview()
        with self.assertRaises(Blocked):
            self.gateway.execute(self.path,r["preview_id"],"0"*64)

    def test_expiry(self):
        with patch("nova.gateway.time.monotonic",return_value=1):
            r = self.preview()
        with patch("nova.gateway.time.monotonic",return_value=902):
            with self.assertRaisesRegex(Blocked,"expired"):
                self.gateway.execute(self.path,r["preview_id"],r["approval_request"])

    def test_execute_once_and_silent_native_submit(self):
        r = self.preview()
        state = {"id":"abc123def456","phase":"verified","branch":"nova/abc123def456",
                 "workspace":"candidate","round":0}
        with patch("nova.gateway.submit", side_effect=[r,state]) as submit, \
             patch.object(self.gateway,"task_report",return_value={"historical":True}):
            result = self.gateway.execute(self.path,r["preview_id"],r["approval_request"])
            self.assertEqual(result["phase"],"verified")
            self.assertEqual(submit.call_count,2)
            self.assertFalse(submit.call_args.kwargs["announce"])
            self.assertEqual(submit.call_args.kwargs["expected_request"],r["approval_request"])
            with self.assertRaises(Blocked):
                self.gateway.execute(self.path,r["preview_id"],r["approval_request"])

    def test_nested_gateway_denied(self):
        with patch.dict(os.environ,{"NOVA_INTERNAL":"1"}):
            with self.assertRaises(Blocked):
                self.preview()
            with self.assertRaises(Blocked):
                Gateway(self.repo,True)

    def test_history_is_project_scoped(self):
        with self.assertRaises(Blocked):
            self.gateway.history(str(self.root))
        with self.assertRaises(Blocked):
            self.gateway.task_report(str(self.root),"abc123def456")

    def test_profile_must_be_committed(self):
        git(self.repo,"rm",".nova/profile.json")
        git(self.repo,"commit","-m","remove profile")
        with self.assertRaises(Blocked):
            self.preview()


@unittest.skipUnless(os.name=="posix","POSIX launcher")
class LauncherTests(unittest.TestCase):
    def test_preview_apply_and_conflicts(self):
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp)
            preview=launchers(home=home,interpreter=sys.executable)
            self.assertFalse(preview["applied"])
            self.assertFalse((home/".local").exists())
            result=launchers(True,home,sys.executable)
            self.assertTrue(result["applied"])
            path=home/".local/bin/nova"
            self.assertTrue(os.access(path,os.X_OK))
            self.assertIn("-I -m nova ",path.read_text())
            self.assertEqual(launchers(True,home,sys.executable),result)
            path.write_text("user content")
            with self.assertRaises(Blocked):
                launchers(True,home,sys.executable)
            self.assertEqual(path.read_text(),"user content")


class InternalCLITests(unittest.TestCase):
    def test_worker_cannot_start_evolution_or_collaboration(self):
        import subprocess
        for argv in (["evolve","run","--plan","missing.json","--approve","fake","--output","missing"],
                     ["collaborate","run","--spec","missing.json","--approve","fake","--output","missing"]):
            with self.subTest(argv=argv):
                result = subprocess.run([sys.executable,"-m","nova",*argv],
                    env={**os.environ,"NOVA_INTERNAL":"1"},capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0)
                self.assertIn("nested NOVA operation",result.stdout+result.stderr)
