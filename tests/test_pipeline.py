import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.core import Blocked, command, execute, git, review_result, start


def verdict(status="PASS"):
    return json.dumps({"status": status, "criteria": [{"id": 1, "status": status,
        "evidence": "answer.txt:1"}], "findings": [] if status == "PASS" else ["wrong value"]})


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "NOVA test")
        git(self.repo, "config", "user.email", "nova@example.invalid")
        (self.repo / "answer.txt").write_text("old", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "initial")
        self.calls = []

    def task(self, **kw):
        checks = [[sys.executable, "-c", "from pathlib import Path; assert Path('answer.txt').read_text() == 'new'"]]
        return start(self.repo, "Change answer", ["answer is new"], checks,
                     home=self.root / "runs", **kw)

    def agent(self, name, role, prompt, cwd, timeout):
        self.calls.append((name, role))
        if role == "planner":
            return "Change answer.txt"
        if role == "builder":
            (Path(cwd) / "answer.txt").write_text("new", encoding="utf-8")
            return "implemented"
        return verdict()

    def test_standard_cross_review(self):
        task = self.task()
        state = execute(task, self.agent)
        self.assertEqual(state["phase"], "verified")
        self.assertEqual(self.calls, [("claude", "planner"), ("claude", "builder"), ("codex", "reviewer")])
        self.assertEqual((self.repo / "answer.txt").read_text(), "old")
        self.assertEqual(json.loads((task / "evidence.json").read_text())[0]["exit_code"], 0)
        self.assertEqual(execute(task, self.agent)["phase"], "verified")
        self.assertEqual(len(self.calls), 3)

    def test_reverse_and_deep(self):
        state = execute(self.task(primary="codex", mode="deep"), self.agent)
        self.assertEqual(state["phase"], "verified")
        self.assertEqual(self.calls, [("codex", "planner"), ("claude", "planner"), ("codex", "builder"), ("claude", "reviewer")])

    def test_fast(self):
        state = execute(self.task(mode="fast"), self.agent)
        self.assertEqual(state["phase"], "verified")
        self.assertEqual(self.calls[-1], ("claude", "reviewer"))

    def test_failed_check_repair(self):
        attempts = 0
        def agent(name, role, prompt, cwd, timeout):
            nonlocal attempts
            if role == "builder":
                attempts += 1
                (Path(cwd) / "answer.txt").write_text("bad" if attempts == 1 else "new")
                return "done"
            return self.agent(name, role, prompt, cwd, timeout)
        state = execute(self.task(), agent)
        self.assertEqual(state["phase"], "verified")
        self.assertEqual(attempts, 2)

    def test_failed_check_cannot_pass(self):
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd) / "answer.txt").write_text("bad")
                return "done"
            return self.agent(name, role, prompt, cwd, timeout)
        state = execute(self.task(repairs=0), agent)
        self.assertEqual(state["phase"], "blocked")

    def test_reviewer_mutation(self):
        def agent(name, role, prompt, cwd, timeout):
            if role == "reviewer":
                (Path(cwd) / "answer.txt").write_text("tampered")
                return verdict()
            return self.agent(name, role, prompt, cwd, timeout)
        self.assertEqual(execute(self.task(), agent)["phase"], "blocked")

    def test_invalid_review(self):
        with self.assertRaises(Blocked):
            review_result('PASS', 1)
        with self.assertRaises(Blocked):
            review_result('{"status":"PASS","criteria":[],"findings":[]}', 1)

    def test_dirty_checkout(self):
        (self.repo / "answer.txt").write_text("dirty")
        with self.assertRaises(Blocked):
            self.task()

    def test_post_review_edit_invalidates(self):
        task = self.task()
        state = execute(task, self.agent)
        (Path(state["workspace"]) / "answer.txt").write_text("modified")
        self.assertEqual(execute(task, self.agent)["phase"], "blocked")

    def test_verified_resume_preserves_index_and_worktree(self):
        task = self.task()
        state = execute(task, self.agent)
        self.assertEqual(state["phase"], "verified")
        cwd = Path(state["workspace"])
        index = cwd / git(cwd, "rev-parse", "--git-path", "index")
        original_index = index.read_bytes()
        self.assertEqual(execute(task, self.agent)["phase"], "verified")
        self.assertEqual(index.read_bytes(), original_index)
        self.assertEqual(len(self.calls), 3)

    def test_verified_resume_rejects_index_only_tamper_without_staging(self):
        task = self.task()
        state = execute(task, self.agent)
        self.assertEqual(state["phase"], "verified")
        cwd = Path(state["workspace"])
        path = cwd / "answer.txt"
        # Index contains a user change; worktree contains the verified bytes.
        path.write_text("user staged change", encoding="utf-8")
        git(cwd, "add", "answer.txt")
        path.write_text("new", encoding="utf-8")
        index = cwd / git(cwd, "rev-parse", "--git-path", "index")
        before = index.read_bytes()
        self.assertEqual(execute(task, self.agent)["phase"], "blocked")
        self.assertEqual(index.read_bytes(), before)
        self.assertEqual(git(cwd, "show", ":answer.txt"), "user staged change")
        self.assertEqual(path.read_text(encoding="utf-8"), "new")
        self.assertEqual(len(self.calls), 3)

    def test_verified_resume_rejects_untracked_without_staging(self):
        task = self.task()
        state = execute(task, self.agent)
        cwd = Path(state["workspace"])
        (cwd / "user.txt").write_text("keep", encoding="utf-8")
        index = cwd / git(cwd, "rev-parse", "--git-path", "index")
        before = index.read_bytes()
        self.assertEqual(execute(task, self.agent)["phase"], "blocked")
        self.assertEqual(index.read_bytes(), before)
        self.assertEqual((cwd/"user.txt").read_text(encoding="utf-8"), "keep")

    def test_verified_resume_rejects_hidden_index_entries(self):
        task = self.task()
        state = execute(task, self.agent)
        cwd = Path(state["workspace"])
        git(cwd, "update-index", "--assume-unchanged", "answer.txt")
        index = cwd / git(cwd, "rev-parse", "--git-path", "index")
        before = index.read_bytes()
        self.assertEqual(execute(task, self.agent)["phase"], "blocked")
        self.assertEqual(index.read_bytes(), before)

    def test_interrupted_run_resumes_verification(self):
        task = self.task()
        def agent(name, role, prompt, cwd, timeout):
            if role == "reviewer":
                raise KeyboardInterrupt
            return self.agent(name, role, prompt, cwd, timeout)
        with self.assertRaises(KeyboardInterrupt):
            execute(task, agent)
        self.assertEqual(execute(task, self.agent)["phase"], "verified")
        self.assertEqual(self.calls.count(("claude", "builder")), 1)

    @patch('nova.core.shutil.which', return_value='/bin/agent')
    def test_permission_flags(self, _):
        self.assertIn('read-only', command('codex', 'reviewer', 'review', 'out'))
        self.assertIn('plan', command('claude', 'reviewer', 'review', 'out'))
        self.assertNotIn('--dangerously-skip-permissions', command('claude', 'builder', 'build', 'out'))


if __name__ == '__main__':
    unittest.main()
