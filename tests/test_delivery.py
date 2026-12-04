import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.core import Blocked, execute, git, start
from nova.delivery import deliver
from nova.dx import execution_summary
from nova.telemetry import AgentAnswer


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)/"repo"
        self.repo.mkdir()
        self.runs = Path(tmp.name)/"runs"
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"answer.txt").write_text("old",encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","base")
        self.base = git(self.repo,"rev-parse","HEAD")
        self.calls = []
        self.folder = start(self.repo,"Change answer",["Answer is new"],
            [[sys.executable,"-c","from pathlib import Path; assert Path('answer.txt').read_text()=='new'"]],
            primary="codex",mode="fast",repairs=0,home=self.runs,
            verification={"criterion_checks":{"1":["check-1"]}})
        self.state = execute(self.folder,self.agent)
        self.assertEqual(self.state["phase"],"verified",self.state.get("reason"))

    def agent(self,name,role,prompt,cwd,timeout):
        self.calls.append((name,role))
        answer = "Plan"
        if role=="builder":
            (Path(cwd)/"answer.txt").write_text("new",encoding="utf-8")
            answer = "Done"
        if role=="reviewer":
            answer = json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS",
                "evidence":"answer.txt"}],"findings":[]})
        return AgentAnswer(answer,{"source":"codex_turn_completed","input_tokens":10,"output_tokens":2,"total_tokens":12})

    def preview(self):
        return deliver(self.repo,self.runs,self.folder.name)

    def test_fast_codex_only_and_report(self):
        self.assertEqual(self.calls,[("codex","planner"),("codex","builder"),("codex","reviewer")])
        r = execution_summary(self.state)["report"]
        self.assertEqual(r["review_kind"],"same_provider")
        self.assertEqual(r["usage"]["total_tokens"],{"observed":36,"known_calls":3})
        self.assertIsNone(r["usage"]["estimated_cost_usd"]["observed"])
        self.assertEqual(r["verification_summary"]["linked_pass"],1)
        self.assertTrue(r["complete_records"])

    def test_delivery_stages_exact_tree_no_commit(self):
        p = self.preview()
        self.assertFalse(p["staged"])
        self.assertEqual(git(self.repo,"status","--porcelain"),"")
        with self.assertRaises(Blocked):
            deliver(self.repo,self.runs,self.folder.name,"0"*64)
        r = deliver(self.repo,self.runs,self.folder.name,p["approval_delivery"])
        self.assertTrue(r["staged"])
        self.assertEqual(git(self.repo,"write-tree"),self.state["verified_tree"])
        self.assertEqual(git(self.repo,"rev-parse","HEAD"),self.base)
        self.assertEqual((self.repo/"answer.txt").read_text(),"new")
        self.assertTrue((self.folder/"verification.json").is_file())
        with self.assertRaises(Blocked):
            deliver(self.repo,self.runs,self.folder.name,p["approval_delivery"])

    def test_dirty_or_changed_target_denied(self):
        p = self.preview()
        (self.repo/"untracked.txt").write_text("user data")
        with self.assertRaises(Blocked):
            deliver(self.repo,self.runs,self.folder.name,p["approval_delivery"])
        (self.repo/"untracked.txt").unlink()
        git(self.repo,"commit","--allow-empty","-m","different base")
        with self.assertRaises(Blocked):
            self.preview()

    def test_changed_candidate_denied(self):
        (self.folder/"workspace/answer.txt").write_text("other")
        with self.assertRaises(Blocked):
            self.preview()

    def test_preview_preserves_indexes_without_run_lock(self):
        cwd=self.folder/"workspace"
        target_index=self.repo/git(self.repo,"rev-parse","--git-path","index")
        candidate_index=cwd/git(cwd,"rev-parse","--git-path","index")
        before=(target_index.read_bytes(),candidate_index.read_bytes())
        real_open=os.open
        def no_lock(path,*args,**kwargs):
            if isinstance(path,(str,bytes,os.PathLike)) and os.fsdecode(path).endswith("run.lock"):
                raise PermissionError("run storage read-only")
            return real_open(path,*args,**kwargs)
        with patch("nova.delivery.os.open",side_effect=no_lock):
            p=self.preview()
        self.assertFalse(p["staged"])
        self.assertFalse((self.folder/"run.lock").exists())
        self.assertEqual((target_index.read_bytes(),candidate_index.read_bytes()),before)

    def test_index_only_tamper_preserved(self):
        cwd = self.folder/"workspace"
        path = cwd/"answer.txt"
        path.write_text("staged user data", encoding="utf-8")
        git(cwd,"add","answer.txt")
        path.write_text("new", encoding="utf-8")
        index = cwd / git(cwd,"rev-parse","--git-path","index")
        before = index.read_bytes()
        with self.assertRaises(Blocked):
            self.preview()
        self.assertEqual(index.read_bytes(),before)
        self.assertEqual(git(cwd,"show",":answer.txt"),"staged user data")
        self.assertEqual(path.read_text(encoding="utf-8"),"new")

    def test_evidence_tamper_denied(self):
        (self.folder/"review.json").write_text("{}")
        with self.assertRaises(Blocked):
            self.preview()

    def test_internal_and_lock_denied(self):
        with patch.dict(os.environ,{"NOVA_INTERNAL":"1"}):
            with self.assertRaises(Blocked):
                self.preview()
        (self.folder/"run.lock").touch()
        with self.assertRaises(Blocked):
            self.preview()
