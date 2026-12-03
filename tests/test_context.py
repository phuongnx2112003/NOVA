import json
import tempfile
import unittest
from pathlib import Path
from nova.context import build_context, read_memory, validate_budget, MEMORY_PATH
from nova.core import start, execute, git


class ContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "NOVA test")
        git(self.repo, "config", "user.email", "nova@example.invalid")
        self.put("search.py", "def search_products(query):\n    return query\n")
        self.put("unrelated.py", "def unrelated():\n    return 0\n")
        self.put(".env", "search token confidential")
        self.put("credentials.json", "search confidential")
        self.put("config.py", 'search_api_key = "sk-abcdefghijklmnopqrstuv"')
        self.commit()

    def put(self, rel, content):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    def commit(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "fixture")

    def test_rank_and_exclusions(self):
        c = build_context(self.repo, "search products")
        self.assertEqual(c["files"][0]["path"], "search.py")
        self.assertNotIn("confidential", c["text"])
        self.assertNotIn("sk-abcdefghijkl", c["text"])
        self.assertNotIn("unrelated.py", c["text"])

    def test_untracked_excluded(self):
        self.put("search-new.py", "search products")
        c = build_context(self.repo, "search")
        self.assertNotIn("search-new.py", c["text"])

    def test_utf8_budget(self):
        self.put("search.md", "search " + "tiếng Việt " * 70)
        self.commit()
        c = build_context(self.repo, "search", budget=150)
        self.assertLessEqual(len(c["text"].encode("utf-8")), 150)
        self.assertEqual(c["used_bytes"], len(c["text"].encode("utf-8")))

    def test_zero_budget(self):
        self.assertEqual(build_context(self.repo, "search", budget=0)["text"], "")

    def test_invalid_budget(self):
        for n in (-1, True, 48001):
            with self.assertRaises(ValueError):
                validate_budget(n)

    def test_curated_memory_only(self):
        self.put(MEMORY_PATH, json.dumps({"version": 1, "entries": [
            {"id": "M1", "kind": "convention", "text": "Search uses stable order",
             "source": "docs/search.md", "status": "approved"},
            {"id": "M2", "kind": "business", "text": "unverified idea",
             "source": "draft", "status": "draft"}]}))
        self.assertEqual(read_memory(self.repo), [])
        self.commit()
        c = build_context(self.repo, "search", role="reviewer")
        self.assertEqual(c["memory"], ["M1"])
        self.assertEqual(c["files"], [])
        self.assertNotIn("unverified idea", c["text"])

    def test_role_context_and_checkpoint(self):
        folder = start(self.repo, "Improve search", ["Search returns value"],
                       [["git", "status"]], home=self.root / "runs", context_bytes=3000)
        prompts = []
        def agent(name, role, prompt, cwd, timeout):
            prompts.append((role, prompt))
            if role == "builder":
                (Path(cwd) / "search.py").write_text("def search_products(query):\n    return [query]\n")
            if role == "reviewer":
                return json.dumps({"status": "PASS", "criteria": [{"id": 1, "status": "PASS",
                    "evidence": "search.py:2"}], "findings": []})
            return "plan"
        s = execute(folder, agent)
        self.assertEqual(s["phase"], "verified")
        self.assertIn("Relevant source data", prompts[0][1])
        self.assertNotIn("Relevant source data", prompts[-1][1])
        cp = json.loads((folder / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(cp["phase"], "verified")
        self.assertEqual(cp["verified_tree"], s["verified_tree"])
        self.assertTrue((folder / "context-0-planner-claude.json").exists())

    def test_interrupted_checkpoint(self):
        folder = start(self.repo, "Improve search", ["Search works"],
                       [["git", "status"]], home=self.root / "runs")
        def agent(name, role, prompt, cwd, timeout):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            execute(folder, agent)
        cp = json.loads((folder / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(cp["phase"], "planning")
        self.assertEqual(cp["last_call"]["role"], "planner")
        self.assertFalse((folder / "run.lock").exists())

    def test_memory_working_copy_cannot_override_committed_entry(self):
        item = {"id": "M1", "kind": "convention", "text": "Stable order",
                "source": "docs", "status": "approved"}
        self.put(MEMORY_PATH, json.dumps({"version": 1, "entries": [item]}))
        self.commit()
        item["text"] = "Uncommitted override"
        self.put(MEMORY_PATH, json.dumps({"version": 1, "entries": [item]}))
        self.assertEqual(read_memory(self.repo)[0]["text"], "Stable order")

    def test_reviewer_does_not_scan_source(self):
        c = build_context(self.repo, "search", role="reviewer")
        self.assertEqual(c["scanned_files"], 0)
        self.assertEqual(c["files"], [])

    def test_large_source_skipped(self):
        self.put("search-large.py", "search " * 6000)
        self.commit()
        c = build_context(self.repo, "search")
        self.assertNotIn("search-large.py", [x["path"] for x in c["files"]])
