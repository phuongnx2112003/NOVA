import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.core import start, execute, git
from nova.learning import (experience, record_round, round_observation, classify_blocker,
                           proposals, feedback, metrics)
from nova.context import read_memory, MEMORY_PATH


class LearningTests(unittest.TestCase):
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
        git(self.repo, "commit", "-m", "base")

    def fixture(self, id="abc123def456", repo=None, phase="verified"):
        folder = self.root / "runs" / id
        folder.mkdir(parents=True)
        s = {"id": id, "repository": str(repo or self.repo), "phase": phase,
             "primary": "claude", "mode": "standard", "round": 1,
             "requirement": "PRIVATE TASK TEXT", "feedback": "PRIVATE RAW LOG",
             "learning_calls": [{"agent": "claude", "status": "completed", "elapsed_ms": 1000}],
             "learning_rounds": [{"round": 0, "failure_codes": ["check_failed"]}]}
        (folder / "state.json").write_text(json.dumps(s))
        return folder, s

    def test_metadata_only(self):
        _, s = self.fixture()
        e = experience(s)
        self.assertNotIn("PRIVATE", json.dumps(e))
        self.assertEqual(e["failure_codes"], ["check_failed"])
        self.assertEqual(e["agents"]["claude"]["elapsed_seconds"], 1.0)

    def test_round_idempotent(self):
        s = {}
        obs = round_observation(0, [{"id":"browser-1", "exit_code":1}],
                                {"status":"FAIL"})
        record_round(s, obs)
        record_round(s, obs)
        self.assertEqual(len(s["learning_rounds"]), 1)
        self.assertEqual(obs["failure_codes"], ["browser_failed", "review_failed"])

    def test_blocker_classification(self):
        self.assertEqual(classify_blocker("protected path or possible secret detected"), "security_gate")
        self.assertEqual(classify_blocker("other", {"recommended_mode":"deep"}), "scope_escalation")
        self.assertEqual(classify_blocker("random"), "unknown_blocker")

    def test_draft_never_promoted(self):
        folder, _ = self.fixture()
        result = proposals(folder)
        self.assertFalse(result["auto_promoted"])
        self.assertEqual(result["memory_drafts"][0]["status"], "draft")
        self.assertFalse((self.repo / MEMORY_PATH).exists())

    def test_feedback_and_preference(self):
        folder, _ = self.fixture()
        feedback(folder, "rejected", 2, "Prefer fewer abstractions")
        draft = proposals(folder)["memory_drafts"][-1]
        self.assertEqual(draft["kind"], "preference")
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(json.loads((folder / "state.json").read_text())["phase"], "verified")

    def test_feedback_validation(self):
        folder, _ = self.fixture()
        for rating in (True, 0, 6):
            with self.assertRaises(ValueError):
                feedback(folder, "accepted", rating)
        with self.assertRaises(ValueError):
            feedback(folder, "accepted", preference="sk-abcdefghijklmnopqrstuv")
        with patch.dict("os.environ", {"NOVA_INTERNAL":"1"}):
            with self.assertRaises(ValueError):
                feedback(folder, "accepted")

    def test_metrics_project_isolation(self):
        folder, _ = self.fixture()
        feedback(folder, "accepted", 5)
        self.fixture("abc123def457", self.root / "other")
        self.fixture("abc123def458", phase="building")
        m = metrics(self.repo, self.root / "runs")
        self.assertEqual(m["terminal_tasks"], 1)
        self.assertEqual(m["human_outcomes"], {"accepted":1})
        self.assertEqual(m["failure_task_counts"], {"check_failed":1})
        self.assertNotIn("PRIVATE", json.dumps(m))

    def test_legacy_run(self):
        _, s = self.fixture()
        del s["learning_calls"]
        del s["learning_rounds"]
        self.assertFalse(experience(s)["telemetry_available"])

    def test_approved_preference_committed(self):
        p = self.repo / MEMORY_PATH
        p.parent.mkdir(parents=True)
        item = {"id":"P1","kind":"preference","text":"Prefer small functions",
                "source":"explicit user feedback","status":"approved"}
        p.write_text(json.dumps({"version":1,"entries":[item]}))
        self.assertEqual(read_memory(self.repo), [])
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "memory")
        self.assertEqual(read_memory(self.repo)[0]["kind"], "preference")

    def test_runtime_learning_records_failed_round(self):
        import sys
        folder = start(self.repo, "Adjust behavior", ["Works"],
                       [[sys.executable, "-c", "from pathlib import Path; assert Path('a.txt').read_text()=='new'"]],
                       home=self.root / "runs")
        attempts = 0
        def agent(name, role, prompt, cwd, timeout):
            nonlocal attempts
            if role == "builder":
                attempts += 1
                (Path(cwd) / "a.txt").write_text("bad" if attempts == 1 else "new")
            if role == "reviewer":
                return json.dumps({"status":"PASS", "criteria":[{"id":1,"status":"PASS","evidence":"a.txt:1"}],"findings":[]})
            return "done"
        s = execute(folder, agent)
        self.assertEqual(s["phase"], "verified")
        self.assertEqual(len(s["learning_rounds"]), 2)
        self.assertEqual(s["learning_rounds"][0]["failure_codes"], ["check_failed"])
        self.assertEqual(len(s["learning_calls"]), 5)
        self.assertTrue(all(x["status"] == "completed" for x in s["learning_calls"]))
        self.assertTrue((folder / "experience.json").exists())
        self.assertEqual(proposals(folder)["memory_drafts"][0]["status"], "draft")

    def test_interrupted_call_is_recorded(self):
        folder = start(self.repo, "Adjust behavior", ["Works"], [["git","status"]],
                       home=self.root / "runs")
        def agent(*args):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            execute(folder, agent)
        s = json.loads((folder / "state.json").read_text())
        self.assertEqual(s["learning_calls"][0]["status"], "interrupted")
        self.assertEqual(s["phase"], "planning")
