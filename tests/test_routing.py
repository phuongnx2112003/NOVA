import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.core import Blocked, execute, git, start
from nova.native import submit
from nova.routing import classify, resolve, scope_guard

BOTH = {"claude": True, "codex": True}


class RoutingTests(unittest.TestCase):
    def test_vietnamese_sensitive(self):
        self.assertEqual(classify("Thêm chức năng đăng nhập")["recommended_mode"], "deep")

    def test_vietnamese_small(self):
        self.assertEqual(classify("Sửa lỗi chính tả trong README")["recommended_mode"], "fast")

    def test_unknown_standard(self):
        self.assertEqual(classify("Adjust behavior")["recommended_mode"], "standard")

    def test_high_over_low(self):
        self.assertEqual(classify("Fix CSS in payment module")["recommended_mode"], "deep")

    def test_criteria_affect_risk(self):
        self.assertEqual(classify("Fix typo", ["Preserve authorization"])["recommended_mode"], "deep")

    def test_preferred_agent(self):
        r = resolve("Fix typo", preferred="codex", availability=BOTH)
        self.assertEqual((r["primary"], r["mode"]), ("codex", "fast"))
        self.assertEqual(r["required_agents"], ["codex"])

    def test_missing_cli_no_downgrade(self):
        r = resolve("Add feature", availability={"codex": True})
        self.assertEqual((r["primary"], r["mode"]), ("codex", "standard"))
        self.assertEqual(r["missing_agents"], ["claude"])

    def test_explicit_mode_sensitive_blocked(self):
        r = resolve("Change password", primary="codex", mode="fast", availability=BOTH)
        self.assertTrue(r["blockers"])

    def test_deep_composition(self):
        r = resolve("Refactor architecture", availability=BOTH)
        self.assertEqual(r["mode"], "deep")
        self.assertIn({"mechanism": "independent_plan_critique", "agent": "codex"}, r["stages"])

    def test_scope_guard(self):
        self.assertEqual(scope_guard(["src/auth/service.py"], "fast")["recommended_mode"], "deep")
        self.assertEqual(scope_guard(["file" + str(i) for i in range(6)], "fast")["recommended_mode"], "standard")
        self.assertIsNone(scope_guard(["src/auth/service.py"], "deep"))

    def test_explicit_workflow_preserved(self):
        self.assertEqual(resolve("Adjust behavior", primary="codex", mode="fast", availability=BOTH)["mode"], "fast")

    def test_long_contract(self):
        self.assertEqual(classify("Fix typo", ["criterion"] * 4)["recommended_mode"], "standard")


class AdaptiveRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "NOVA test")
        git(self.repo, "config", "user.email", "nova@example.invalid")
        (self.repo / "a.txt").write_text("old")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "initial")

    @patch("nova.routing.available_agents", return_value=BOTH)
    def test_auto_persisted_and_executed(self, _):
        folder = start(self.repo, "Fix typo", ["Correct text"], [["git", "status"]],
                       primary="auto", mode="auto", home=self.root / "runs")
        calls = []
        def agent(name, role, prompt, cwd, timeout):
            calls.append((name, role))
            if role == "builder":
                (Path(cwd) / "a.txt").write_text("new")
            if role == "reviewer":
                return json.dumps({"status": "PASS", "criteria": [
                    {"id": 1, "status": "PASS", "evidence": "a.txt:1"}], "findings": []})
            return "done"
        s = execute(folder, agent)
        self.assertEqual(s["phase"], "verified")
        self.assertEqual(s["routing"]["mode"], "fast")
        self.assertEqual(calls, [("claude", "planner"), ("claude", "builder"), ("claude", "reviewer")])

    @patch("nova.routing.available_agents", return_value=BOTH)
    def test_late_escalation_blocks(self, _):
        folder = start(self.repo, "Fix typo", ["Correct text"], [["git", "status"]],
                       primary="auto", mode="auto", home=self.root / "runs")
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd) / "auth.py").write_text("x = 1")
            if role == "reviewer":
                self.fail("must stop before reviewer")
            return "done"
        s = execute(folder, agent)
        self.assertEqual(s["phase"], "blocked")
        self.assertEqual(s["escalation"]["recommended_mode"], "deep")

    @patch("nova.routing.available_agents", return_value={"claude": True, "codex": False})
    def test_no_auto_downgrade(self, _):
        with self.assertRaises(Blocked):
            start(self.repo, "Add feature", ["Works"], [["git", "status"]],
                  primary="auto", mode="auto", home=self.root / "runs")
        self.assertFalse((self.root / "runs").exists())

    @patch("nova.routing.available_agents", return_value=BOTH)
    def test_preview_no_execution(self, _):
        p = self.root / "request.json"
        p.write_text(json.dumps({"requirement": "Fix typo", "criteria": ["Works"],
             "checks": [["git", "status"]], "primary": "auto", "mode": "auto"}))
        result = submit(self.repo, p, preview=True)
        self.assertFalse(result["executed"])
        self.assertEqual(result["routing"]["mode"], "fast")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    @patch("nova.routing.available_agents", return_value=BOTH)
    def test_auto_submit_requires_approved_route(self, _):
        p = self.root / "request.json"
        p.write_text(json.dumps({"requirement": "Fix typo", "criteria": ["Works"],
             "checks": [["git", "status"]], "primary": "auto", "mode": "auto"}))
        with self.assertRaises(Blocked):
            submit(self.repo, p)
        with self.assertRaises(Blocked):
            submit(self.repo, p, expected_route="codex:fast")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
