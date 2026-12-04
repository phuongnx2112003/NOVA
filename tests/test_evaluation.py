import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.core import Blocked, execute, git, start
from nova.delivery import deliver
from nova.evaluation import (BACKEND, DockerEvaluator, evaluate, export_tree,
                             external_suite, normalize_policy, sha)
from nova.dx import report

IMAGE="sha256:"+"a"*64


class FakeBackend:
    code=0
    def __init__(self,config):
        self.config=config
    def verify_image(self,image):
        return image
    def run_check(self,image,candidate,script,timeout):
        assert (candidate/"answer.txt").read_text()=="new"
        assert not (candidate/".git").exists()
        assert not (candidate/"untracked.txt").exists()
        assert script.is_file()
        return {"exit_code":self.code,"elapsed_ms":1}


class FailingBackend(FakeBackend):
    code=1


class UnavailableBackend(FakeBackend):
    def verify_image(self,image):
        raise Blocked("Docker unavailable")


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.repo=self.root/"repo"
        self.repo.mkdir()
        self.runs=self.root/"runs"
        self.holdout=self.root/"private-holdout"
        self.holdout.mkdir()
        self.script=self.holdout/"check.py"
        self.suite=self.holdout/"suite.json"
        self.criteria=["Answer is new"]
        self.calls=[]
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"answer.txt").write_text("old",encoding="utf-8")
        self.script.write_text("assert True\n",encoding="utf-8")
        self.configure()

    def configure(self,image=IMAGE,refs=None):
        checks=[{"id":"answer","file":"check.py","sha256":sha(self.script.read_bytes()),
                 "criteria":[1] if refs is None else refs}]
        self.suite.write_text(json.dumps({"version":1,"criteria":self.criteria,"checks":checks}),encoding="utf-8")
        self.policy={"version":1,"image":image,"suite_sha256":sha(self.suite.read_bytes()),"timeout":15}
        (self.repo/".nova").mkdir(exist_ok=True)
        (self.repo/".nova/evaluation.json").write_text(json.dumps(self.policy),encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","pin evaluation contract")

    def agent(self,name,role,prompt,cwd,timeout):
        self.calls.append((name,role))
        self.assertNotIn(str(self.holdout),prompt)
        if role=="builder":
            (Path(cwd)/"answer.txt").write_text("new",encoding="utf-8")
        if role=="reviewer":
            return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS",
                "evidence":"answer.txt"}],"findings":[]})
        return "Plan"

    def candidate(self):
        self.folder=start(self.repo,"Change answer",self.criteria,
            [[sys.executable,"-c","from pathlib import Path; assert Path('answer.txt').read_text()=='new'"]],
            primary="codex",mode="fast",repairs=0,home=self.runs,
            verification={"criterion_checks":{"1":["check-1"]}})
        self.state=execute(self.folder,self.agent)
        self.assertEqual(self.state["phase"],"verified",self.state.get("reason"))
        self.assertEqual((self.repo/"answer.txt").read_text(),"old")
        return self.folder.name

    def preview(self):
        return evaluate(self.repo,self.runs,self.folder.name,self.suite)

    def run_eval(self,backend=FakeBackend):
        p=self.preview()
        return evaluate(self.repo,self.runs,self.folder.name,self.suite,
                        p["approval_evaluation"],backend_factory=backend)

    def test_required_gate_then_exact_delivery(self):
        task=self.candidate()
        with self.assertRaisesRegex(Blocked,"required external holdout"):
            deliver(self.repo,self.runs,task)
        self.assertTrue(report(self.repo,self.runs,task)["external_evaluation"]["required"])
        p=self.preview()
        self.assertEqual(p["status"],"PREVIEW")
        self.assertFalse((self.folder/"evaluation.json").exists())
        self.assertNotIn(str(self.holdout),json.dumps(p))
        with self.assertRaisesRegex(Blocked,"approval"):
            evaluate(self.repo,self.runs,task,self.suite,"0"*64,backend_factory=FakeBackend)
        result=self.run_eval()
        self.assertEqual(result["status"],"PASS",result)
        self.assertEqual(result["backend"],BACKEND)
        self.assertEqual(len(self.calls),3)
        self.assertEqual(report(self.repo,self.runs,task)["external_evaluation"]["status"],"PASS")
        d=deliver(self.repo,self.runs,task)
        self.assertTrue(d["external_evaluation"]["required"])
        self.assertTrue(deliver(self.repo,self.runs,task,d["approval_delivery"])["staged"])
        self.assertEqual(git(self.repo,"write-tree"),self.state["verified_tree"])
        self.assertEqual(git(self.repo,"rev-parse","HEAD"),self.state["base"])

    def test_multiple_readonly_scripts_are_cleaned_between_checks(self):
        manifest=json.loads(self.suite.read_text())
        manifest["checks"].append({**manifest["checks"][0],"id":"second"})
        self.suite.write_text(json.dumps(manifest),encoding="utf-8")
        self.policy["suite_sha256"]=sha(self.suite.read_bytes())
        (self.repo/".nova/evaluation.json").write_text(json.dumps(self.policy),encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","pin two holdout checks")
        self.candidate()
        result=self.run_eval()
        self.assertEqual(result["status"],"PASS",result)
        self.assertEqual([row["id"] for row in result["checks"]],["answer","second"])

    def test_failed_and_unavailable_evaluator_block_delivery(self):
        task=self.candidate()
        r=self.run_eval(FailingBackend)
        self.assertEqual(r["status"],"FAIL")
        with self.assertRaises(Blocked):
            deliver(self.repo,self.runs,task)
        with self.assertRaisesRegex(Blocked,"already attempted"):
            self.preview()

    def test_no_docker_fallback(self):
        task=self.candidate()
        r=self.run_eval(UnavailableBackend)
        self.assertEqual(r["status"],"BLOCKED")
        with self.assertRaises(Blocked):
            deliver(self.repo,self.runs,task)

    def test_receipt_tamper_denied(self):
        task=self.candidate()
        self.assertEqual(self.run_eval()["status"],"PASS")
        d=deliver(self.repo,self.runs,task)
        path=self.folder/"evaluation.json"
        doc=json.loads(path.read_text())
        doc["checks"][0]["id"]="different"
        path.write_text(json.dumps(doc))
        with self.assertRaises(Blocked):
            deliver(self.repo,self.runs,task,d["approval_delivery"])
        self.assertEqual((self.repo/"answer.txt").read_text(),"old")

    def test_changed_suite_or_script_denied(self):
        self.candidate()
        self.script.write_text("assert False\n")
        with self.assertRaisesRegex(Blocked,"script digest"):
            self.preview()
        self.suite.write_text("{}")
        with self.assertRaisesRegex(Blocked,"manifest differs"):
            self.preview()

    def test_mapping_missing_denied(self):
        self.configure(refs=[])
        self.candidate()
        with self.assertRaisesRegex(Blocked,"mapping"):
            self.preview()

    def test_policy_not_committed_and_nested_denied(self):
        self.candidate()
        with patch.dict(os.environ,{"NOVA_INTERNAL":"1"}):
            with self.assertRaisesRegex(Blocked,"nested"):
                self.preview()
        path=self.repo/".nova/evaluation.json"
        path.write_text("{}")
        with self.assertRaises(Blocked):
            self.preview()

    def test_exact_export_not_worktree_or_git_archive(self):
        self.candidate()
        cwd=Path(self.state["workspace"])
        (cwd/"answer.txt").write_text("dirty",encoding="utf-8")
        (cwd/"untracked.txt").write_text("not tracked",encoding="utf-8")
        dest=self.root/"export"
        export_tree(self.repo,self.state["verified_tree"],dest)
        self.assertEqual((dest/"answer.txt").read_text(),"new")
        self.assertFalse((dest/"untracked.txt").exists())
        self.assertFalse((dest/".git").exists())

    def test_secret_path_export_fails(self):
        (self.repo/".env").write_text("fake fixture")
        git(self.repo,"add",".env")
        git(self.repo,"commit","-m","fixture")
        with self.assertRaises(Blocked):
            export_tree(self.repo,git(self.repo,"rev-parse","HEAD^{tree}"),self.root/"export")

    def test_policy_rejects_mutable_image_tag(self):
        with self.assertRaises(Blocked):
            normalize_policy({**self.policy,"image":"python:3.12"})

    @unittest.skipUnless(os.environ.get("NOVA_TEST_EVAL_IMAGE"),"opt-in actual local Docker")
    def test_live_docker_evaluator_isolated_mounts_and_delivery_gate(self):
        self.script.write_text("""import os
from pathlib import Path
assert os.getuid()==65534
assert Path('/candidate/answer.txt').read_text()=='new'
assert not Path('/candidate/.git').exists()
assert not Path('/var/run/docker.sock').exists()
assert not Path('/candidate/untracked.txt').exists()
assert set(os.listdir('/sys/class/net'))=={'lo'}
assert 'NOVA_EVAL_FAKE_SECRET' not in os.environ
for p in (Path('/candidate/answer.txt'), Path('/holdout.py')):
    try:
        p.write_text('tamper')
    except OSError:
        pass
    else:
        raise AssertionError('mount writable')
Path('/tmp/allowed').write_text('temporary')
""",encoding="utf-8")
        self.configure(image=os.environ["NOVA_TEST_EVAL_IMAGE"])
        task=self.candidate()
        with patch.dict(os.environ,{"NOVA_EVAL_FAKE_SECRET":"do-not-forward"}):
            r=self.run_eval(DockerEvaluator)
        self.assertEqual(r["status"],"PASS",r)
        self.assertEqual(deliver(self.repo,self.runs,task)["external_evaluation"]["status"],"PASS")
