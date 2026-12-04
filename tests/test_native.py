import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.core import Blocked, git
from nova.native import AUTO_SKILLS, SKILLS, install, load_request, package, record_hook, submit


class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "NOVA test")
        git(self.repo, "config", "user.email", "nova@example.invalid")
        git(self.repo, "commit", "--allow-empty", "-m", "base")

    def test_install_sync(self):
        report = install(self.repo)
        self.assertEqual(report["managed"], 2 * len(SKILLS) + 2)
        for n in SKILLS:
            a = (self.repo / ".agents/skills" / n / "SKILL.md").read_text()
            b = (self.repo / ".claude/skills" / n / "SKILL.md").read_text()
            self.assertEqual(a, b.replace("disable-model-invocation: true\n", ""))
            self.assertEqual("disable-model-invocation: true" in b, n not in AUTO_SKILLS)
        self.assertEqual(install(self.repo), report)

    def test_rules_default_to_native_workflow(self):
        install(self.repo)
        rules = (self.repo / "AGENTS.md").read_text()
        self.assertIn("default workflow", rules)
        self.assertIn("NOVA_INTERNAL=1", rules)
        self.assertIn("explicit user confirmation", rules)
        self.assertIn("no paid NOVA pipeline", rules)
        self.assertIn("Plan only: use nova-plan, do not edit",rules)
        self.assertIn("Review only: use nova-review, do not edit",rules)
        self.assertIn("Questions, explanations and read-only inspection: answer directly",rules)
        self.assertIn("Status/usage: use nova-status",rules)
        self.assertIn("NOVA administration",rules)
        self.assertFalse(any(line.rstrip()!=line for line in rules.splitlines()))
        self.assertEqual((self.repo / "CLAUDE.md").read_text(), "@AGENTS.md\n")

    def test_preserve_rules(self):
        (self.repo / "AGENTS.md").write_text("existing")
        self.assertIn("AGENTS.md", install(self.repo)["preserved"])
        self.assertEqual((self.repo / "AGENTS.md").read_text(), "existing")

    def test_conflict(self):
        p = self.repo / ".agents/skills/nova-build/SKILL.md"
        p.parent.mkdir(parents=True)
        p.write_text("existing")
        with self.assertRaises(Blocked):
            install(self.repo)
        self.assertFalse((self.repo / ".nova/install.json").exists())

    def test_local_edit(self):
        install(self.repo)
        p = self.repo / ".agents/skills/nova-build/SKILL.md"
        p.write_text("edited")
        with self.assertRaises(Blocked):
            install(self.repo)
        self.assertEqual(p.read_text(), "edited")

    def test_hooks(self):
        install(self.repo)
        self.assertFalse((self.repo / ".claude/settings.json").exists())
        self.assertEqual(len(install(self.repo, True)["hooks"]), 2)
        self.assertEqual(len(install(self.repo)["hooks"]), 2)

    def test_hook_conflict(self):
        p = self.repo / ".claude/settings.json"
        p.parent.mkdir()
        p.write_text("{}")
        with self.assertRaises(Blocked):
            install(self.repo, True)
        self.assertEqual(p.read_text(), "{}")

    def test_preview(self):
        install(self.repo)
        (self.repo / ".nova/profile.json").write_text(json.dumps({"primary": "codex", "checks": [["python", "-V"]]}))
        p = self.root / "req.json"
        p.write_text(json.dumps({"requirement": "Fix", "criteria": ["Works"]}))
        result = submit(self.repo, p, True)
        self.assertFalse(result["executed"])
        self.assertEqual(result["request"]["primary"], "codex")

    def test_bad_request(self):
        p = self.root / "req.json"
        p.write_text(json.dumps({"requirement": "Fix", "criteria": ["Works"], "checks": []}))
        with self.assertRaises(Blocked):
            load_request(self.repo, p)

    def test_recursion_guard(self):
        p = self.root / "req.json"
        p.write_text(json.dumps({"requirement": "Fix", "criteria": ["Works"], "checks": [["python"]]}))
        with patch.dict("os.environ", {"NOVA_INTERNAL": "1"}):
            with self.assertRaises(Blocked):
                submit(self.repo, p)

    def test_package(self):
        for a in ("claude", "codex"):
            out = self.root / a
            package(out, a)
            self.assertTrue((out / f".{a}-plugin/plugin.json").is_file())
            self.assertEqual(len(list((out / "skills").glob("*/SKILL.md"))), len(SKILLS))
            with self.assertRaises(FileExistsError):
                package(out, a)

    def test_hook_privacy(self):
        p = self.root / "telemetry"
        record_hook("claude", io.StringIO(json.dumps({"hook_event_name": "SessionStart", "source": "startup",
            "prompt": "SECRET", "cwd": "/private"})), p)
        row = json.loads((p / "hooks.jsonl").read_text())
        self.assertEqual(row["event"], "SessionStart")
        self.assertNotIn("SECRET", json.dumps(row))
        self.assertNotIn("cwd", row)
