import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.core import Blocked, git
from nova.dx import onboard, task, tasks, report, dashboard


class DeveloperExperienceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "NOVA test")
        git(self.repo, "config", "user.email", "nova@example.invalid")
        (self.repo / "package.json").write_text(json.dumps({"scripts":{"test":"not executed","build":"not executed"}}))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "base")
        self.runs = self.root / "runs"

    def fixture(self, id="abc123def456", phase="verified", repository=None):
        folder = self.runs / id
        folder.mkdir(parents=True)
        state = {"id":id, "repository":str(repository or self.repo),
                 "primary":"claude","mode":"standard","phase":phase,"round":0,
                 "requirement":"PRIVATE PROMPT <script>alert(1)</script>",
                 "reason":"PRIVATE REASON","events":[{"time":"2026-01-01T00:00:00Z"}]}
        (folder/"state.json").write_text(json.dumps(state))
        return folder

    def test_onboard_preview_no_mutation(self):
        r = onboard(self.repo)
        self.assertIn(["npm","run","test"],r["suggested_checks"])
        self.assertFalse(r["applied"])
        self.assertFalse((self.repo/".nova").exists())

    def test_onboard_explicit_checks_and_preservation(self):
        checks = [["npm","run","test"]]
        r = onboard(self.repo,True,checks)
        self.assertEqual(r["configured_checks"],checks)
        self.assertEqual(onboard(self.repo,True)["configured_checks"],checks)
        with self.assertRaises(Blocked):
            onboard(self.repo,True,[["npm","run","build"]])

    def test_suggestions_not_automatically_adopted(self):
        self.assertEqual(onboard(self.repo,True)["configured_checks"],[])

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
    def test_task_preview_and_changed_request(self,_):
        kwargs = {"checks":[["git","status"]],"primary":"claude","mode":"standard"}
        r = task(self.repo,"Adjust behavior",["Works"],**kwargs)
        self.assertFalse(r["executed"])
        self.assertEqual(len(r["approval_request"]),64)
        with self.assertRaises(Blocked):
            task(self.repo,"Different behavior",["Works"],approve=r["approval_request"],**kwargs)

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
    def test_task_calls_native_with_approval(self,_):
        kwargs = {"checks":[["git","status"]],"primary":"claude","mode":"standard"}
        r = task(self.repo,"Adjust behavior",["Works"],**kwargs)
        with patch("nova.dx.submit",side_effect=[r,{"phase":"verified"}]) as call:
            result = task(self.repo,"Adjust behavior",["Works"],approve=r["approval_request"],**kwargs)
            self.assertEqual(result["phase"],"verified")
            self.assertEqual(call.call_args.kwargs["expected_request"],r["approval_request"])
            self.assertEqual(call.call_args.kwargs["expected_route"],"claude:standard")

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":False})
    def test_task_missing_reviewer_blocked(self,_):
        kwargs = {"checks":[["git","status"]],"primary":"claude","mode":"standard"}
        r = task(self.repo,"Adjust behavior",["Works"],**kwargs)
        self.assertIsNone(r["approval_request"])
        with self.assertRaises(Blocked):
            task(self.repo,"Adjust behavior",["Works"],approve="0"*64,**kwargs)

    def test_tasks_scoped_and_filtered(self):
        self.fixture()
        self.fixture("abc123def457","blocked")
        self.fixture("abc123def458",repository=self.root/"other")
        r=tasks(self.repo,self.runs,phase="blocked")
        self.assertEqual(r["matched"],1)
        self.assertEqual(r["tasks"][0]["task_id"],"abc123def457")
        self.assertNotIn("PRIVATE",json.dumps(r))
        self.assertEqual(tasks(self.repo,self.runs,limit=1)["matched"],2)

    def test_report_refuses_other_repo_and_traversal(self):
        self.fixture(repository=self.root/"other")
        with self.assertRaises(Blocked):
            report(self.repo,self.runs,"abc123def456")
        with self.assertRaises(ValueError):
            report(self.repo,self.runs,"../other")

    def test_report_metadata_only(self):
        folder=self.fixture()
        (folder/"review.json").write_text('{"raw":"PRIVATE REVIEW"}')
        r=report(self.repo,self.runs,folder.name)
        self.assertTrue(r["artifacts_present"]["review"])
        self.assertNotIn("PRIVATE",json.dumps(r))

    def test_dashboard_no_raw_private_data_or_overwrite(self):
        self.fixture()
        path=self.root/"dashboard.html"
        dashboard(self.repo,self.runs,path)
        s=path.read_text(encoding="utf-8")
        self.assertIn("abc123def456",s)
        self.assertNotIn("PRIVATE",s)
        self.assertNotIn("<script>",s)
        with self.assertRaises(FileExistsError):
            dashboard(self.repo,self.runs,path)
        with self.assertRaises(Blocked):
            dashboard(self.repo,self.runs,self.repo/"dashboard.html")

    def test_empty_and_malformed_history(self):
        self.assertEqual(tasks(self.repo,self.runs)["matched"],0)
        self.runs.mkdir()
        (self.runs/"bad").mkdir()
        self.assertEqual(tasks(self.repo,self.runs)["skipped_invalid"],1)


    @patch("nova.routing.available_agents",return_value={"claude":False,"codex":True})
    def test_dirty_preview_never_issues_approval(self,_):
        kwargs={"checks":[["git","status"]],"primary":"codex","mode":"fast"}
        clean=task(self.repo,"Add function",["Works"],**kwargs)
        self.assertTrue(clean["working_tree_clean"])
        (self.repo/"untracked.txt").write_text("data")
        dirty=task(self.repo,"Add function",["Works"],**kwargs)
        self.assertFalse(dirty["working_tree_clean"])
        self.assertIsNone(dirty["approval_request"])
        self.assertTrue(dirty["routing"]["blockers"])
        with patch("nova.native.start") as starter:
            with self.assertRaisesRegex(Blocked,"dirty"):
                task(self.repo,"Add function",["Works"],approve=clean["approval_request"],**kwargs)
            starter.assert_not_called()

    @patch("nova.routing.available_agents",return_value={"claude":False,"codex":True})
    def test_explicit_fast_and_mapping(self,_):
        kwargs={"checks":[["git","status"]],"primary":"codex","mode":"fast"}
        result=task(self.repo,"Add function",["Works"],
                    verification={"criterion_checks":{"1":["check-1"]}},**kwargs)
        self.assertEqual(result["routing"]["required_agents"],["codex"])
        self.assertEqual(result["verification_summary"]["review_kind"],"same_provider")
        self.assertEqual(result["verification_summary"]["linked_criteria"],1)
        self.assertEqual(result["planned_limits"]["agent_calls"],7)
        self.assertEqual(result["planned_limits"]["check_calls"],3)
        with self.assertRaises(Blocked):
            task(self.repo,"Add function",["Works"],approve=result["approval_request"],**kwargs)
