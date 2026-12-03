"""Explicitly opt-in, paid/authenticated smoke test on disposable repositories."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from nova.core import start, execute, git


@unittest.skipUnless(os.environ.get("NOVA_TEST_LIVE_AGENTS")=="1",
                     "live Claude/Codex smoke test requires explicit opt-in")
class LiveAgents(unittest.TestCase):
    def test_cross_agent_both_directions(self):
        # No private project is used; both providers receive only this fixture.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            repo=root/"fixture"
            repo.mkdir()
            git(repo,"init")
            git(repo,"config","user.name","NOVA smoke")
            git(repo,"config","user.email","nova@example.invalid")
            (repo/"answer.txt").write_text("old",encoding="utf-8")
            (repo/"check.py").write_text("from pathlib import Path\nassert Path('answer.txt').read_text().strip() == 'new'\n")
            git(repo,"add",".")
            git(repo,"commit","-m","fixture")
            for primary in ("claude","codex"):
                with self.subTest(primary=primary):
                    folder=start(repo,"Change answer.txt from old to new. Do not change check.py.",
                                 ["answer.txt contains new"],[[sys.executable,"check.py"]],
                                 primary=primary,mode="standard",repairs=0,timeout=180,
                                 home=root/"runs",context_bytes=0,
                                 verification={"protected_paths":["check.py"],"criterion_checks":{"1":["check-1"]}})
                    state=execute(folder)
                    self.assertEqual(state["phase"],"verified",state.get("reason"))
                    self.assertTrue(json.loads((folder/"verification.json").read_text())["strict_mapping"])
                    self.assertEqual((repo/"answer.txt").read_text(),"old")
