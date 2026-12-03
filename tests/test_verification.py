import json
import tempfile
import unittest
from pathlib import Path
from nova.core import Blocked, start, execute, git
from nova.verification import policy, preflight, evidence_contract
from nova.browser import validate_scenario


def scenario():
    return {"url": "http://127.0.0.1:8765", "server": ["python", "-m", "http.server", "8765"],
            "steps": [{"op": "visible", "selector": "h1"}]}


def review():
    return {"status": "PASS", "criteria": [{"id": 1, "status": "PASS", "evidence": "a.txt:1"}],
            "findings": []}


class VerificationTests(unittest.TestCase):
    def test_protected_prefix_and_case(self):
        p = policy({"protected_paths": ["tests/holdout"]}, 1, 1)
        self.assertEqual(len(preflight(["tests/HOLDOUT/test.py", ".nova/profile.json"], "", p)), 2)
        self.assertEqual(preflight(["tests/holdout_other.py"], "", p), [])

    def test_secret_gate_no_value(self):
        p = policy({}, 1, 1)
        findings = preflight(["a.py"], '+api_key = "sk-abcdefghijklmnopqrstuv"', p)
        self.assertTrue(findings)
        self.assertNotIn("abcdefghijkl", json.dumps(findings))

    def test_deleted_secret_blocks_diff_disclosure(self):
        self.assertTrue(preflight(["a.py"], '-api_key = "sk-abcdefghijklmnopqrstuv"', policy({}, 1, 1)))

    def test_sensitive_path(self):
        self.assertTrue(preflight([".env"], "", policy({}, 1, 1)))

    def test_invalid_mapping(self):
        for mapping in ({"1": ["check-2"]}, {"1": []}, {"2": ["check-1"]}):
            with self.assertRaises(ValueError):
                policy({"criterion_checks": mapping}, 1, 1)

    def test_mapping_and_tree(self):
        mapping = {"1": ["check-1"]}
        ev = [{"id": "check-1", "tree": "abc", "exit_code": 0}]
        self.assertEqual(evidence_contract(["works"], mapping, ev, review(), "abc")["status"], "PASS")
        self.assertEqual(evidence_contract(["works"], mapping, ev, review(), "xyz")["status"], "FAIL")

    def test_legacy_unlinked(self):
        c = evidence_contract(["works"], {}, [], review(), "abc")
        self.assertEqual(c["criteria"][0]["deterministic_status"], "UNLINKED")
        self.assertFalse(c["strict_mapping"])

    def test_invalid_protected_path(self):
        for p in ("../tests", "/tests", "C:/tests", "tests//a"):
            with self.assertRaises(ValueError):
                policy({"protected_paths": [p]}, 1, 1)

    def test_browser_valid(self):
        s = scenario()
        s["mocks"] = {"/api/products": {"status": 503, "body": {"error": "offline"}}}
        self.assertEqual(validate_scenario(s), s)
        self.assertIn("browser-1", policy({"browser": [s], "criterion_checks": {"1": ["browser-1"]}}, 1, 1)["criterion_checks"]["1"])

    def test_browser_invalid(self):
        for url in ("https://example.com", "http://127.0.0.1", "http://user@localhost:8000"):
            s = scenario()
            s["url"] = url
            with self.assertRaises(ValueError):
                validate_scenario(s)
        s = scenario()
        s["steps"] = [{"op": "click", "selector": "button"}]
        with self.assertRaises(ValueError):
            validate_scenario(s)


class RuntimeVerificationTests(unittest.TestCase):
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
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "base")

    def task(self, config):
        return start(self.repo, "Adjust behavior", ["Works"], [["git", "status"]],
                     home=self.root / "runs", verification=config)

    def test_gate_blocks_before_review(self):
        folder = self.task({"protected_paths": ["a.txt"]})
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd) / "a.txt").write_text("new")
            if role == "reviewer":
                self.fail("must not review protected changes")
            return "done"
        state = execute(folder, agent)
        self.assertEqual(state["phase"], "blocked")
        self.assertTrue((folder / "security.json").exists())

    def test_evidence_contract_written(self):
        folder = self.task({"criterion_checks": {"1": ["check-1"]}})
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd) / "a.txt").write_text("new")
            return json.dumps(review()) if role == "reviewer" else "done"
        state = execute(folder, agent)
        self.assertEqual(state["phase"], "verified")
        data = json.loads((folder / "verification.json").read_text())
        self.assertEqual(data["tree"], state["verified_tree"])
        self.assertTrue(data["strict_mapping"])
        self.assertEqual(data["criteria"][0]["deterministic_status"], "PASS")

    def test_failed_linked_check_cannot_pass(self):
        import sys
        folder = start(self.repo, "Adjust behavior", ["Works"], [[sys.executable, "-c", "raise SystemExit(1)"]],
                       home=self.root / "runs", repairs=0, verification={"criterion_checks":{"1":["check-1"]}})
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd) / "a.txt").write_text("new")
            return json.dumps(review()) if role == "reviewer" else "done"
        state = execute(folder, agent)
        self.assertEqual(state["phase"], "blocked")
        report = json.loads((folder / "verification.json").read_text())
        self.assertEqual(report["status"], "FAIL")

    def test_secret_prevents_reviewer_call(self):
        folder = self.task({})
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd) / "a.txt").write_text('api_key = "sk-abcdefghijklmnopqrstuv"')
            if role == "reviewer":
                self.fail("secret must not reach reviewer")
            return "done"
        state = execute(folder, agent)
        self.assertEqual(state["phase"], "blocked")
        self.assertNotIn("abcdefghijkl", (folder / "security.json").read_text())
