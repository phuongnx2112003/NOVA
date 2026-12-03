import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.collaboration import preview, collaborate, apply_patch
from nova.core import git, Blocked


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"README.md").write_text("fixture",encoding="utf-8")
        (self.repo/"check.py").write_text(
            "from pathlib import Path\n"
            "assert Path('left.txt').read_text() == 'L'\n"
            "assert Path('right.txt').read_text() == 'R'\n"
            "assert Path('joined.txt').read_text() == 'LR'\n", encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","base")
        self.head = git(self.repo,"rev-parse","HEAD")
        self.spec = self.root/"spec.json"
        self.data = {
            "requirement":"Create two texts and their combined result",
            "criteria":["All three texts contain the expected values"],
            "checks":[[sys.executable,"check.py"]],
            "verification":{"protected_paths":["check.py"],"criterion_checks":{"1":["check-1"]}},
            "workers":[
                {"id":"left","agent":"claude","requirement":"Create left text","criteria":["Left text is L"],"depends_on":[],"owns":["left.txt"]},
                {"id":"right","agent":"codex","requirement":"Create right text","criteria":["Right text is R"],"depends_on":[],"owns":["right.txt"]},
                {"id":"join","agent":"claude","requirement":"Combine the two texts","criteria":["Combined text is LR"],"depends_on":["left","right"],"owns":["joined.txt"]}
            ]
        }
        self.write_spec()

    def write_spec(self):
        self.spec.write_text(json.dumps(self.data),encoding="utf-8")

    def plan(self):
        self.write_spec()
        return preview(self.repo,self.spec)

    def run_collaboration(self, agent, doc=None):
        doc = doc or self.plan()
        return collaborate(self.repo,self.spec,doc["approval"],self.root/"output",
                           self.root/"runs",agent_call=agent)

    def review(self):
        return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS","evidence":"check.py:2-4"}],"findings":[]})

    def agent(self, name, role, prompt, cwd, timeout):
        cwd = Path(cwd)
        key = cwd.parent.name
        if role == "reviewer":
            return self.review()
        if role == "builder":
            if key == "left":
                (cwd/"left.txt").write_text("L",encoding="utf-8")
            elif key == "right":
                (cwd/"right.txt").write_text("R",encoding="utf-8")
            elif key == "join":
                value = (cwd/"left.txt").read_text()+(cwd/"right.txt").read_text()
                (cwd/"joined.txt").write_text(value,encoding="utf-8")
        return "plan"

    def test_preview_is_read_only_and_has_exact_waves(self):
        with patch("nova.collaboration.invoke",side_effect=AssertionError("unexpected model call")):
            doc = self.plan()
        self.assertEqual(doc["plan"]["waves"],[["left","right"],["join"]])
        self.assertEqual(doc["plan"]["agent_call_limit"],7)
        self.assertEqual(len(doc["approval"]),64)
        self.assertEqual(git(self.repo,"status","--porcelain"),"")
        self.assertFalse((self.root/"output").exists())

    def test_parallelism_one(self):
        self.data["parallelism"]=1
        self.assertEqual(self.plan()["plan"]["waves"],[["left"],["right"],["join"]])

    def test_same_provider_not_parallel(self):
        self.data["workers"][1]["agent"]="claude"
        self.data["workers"][2]["agent"]="codex"
        self.assertEqual(self.plan()["plan"]["waves"],[["left"],["right"],["join"]])

    def test_reject_cycle(self):
        self.data["workers"][0]["depends_on"]=["join"]
        with self.assertRaises(ValueError):
            self.plan()

    def test_reject_unknown_dependency(self):
        self.data["workers"][0]["depends_on"]=["missing"]
        with self.assertRaises(ValueError):
            self.plan()

    def test_reject_overlapping_case_and_prefix(self):
        for a,b in (("src","src/main.py"),("LEFT.txt","left.txt")):
            self.data["workers"][0]["owns"]=[a]
            self.data["workers"][1]["owns"]=[b]
            with self.assertRaises(Blocked):
                self.plan()

    def test_reject_protected_ownership(self):
        self.data["workers"][0]["owns"]=["check.py"]
        with self.assertRaises(Blocked):
            self.plan()

    def test_reject_invalid_ownership(self):
        for path in ("../escape","/tmp/file","C:/file",".git/config","src/*.py"):
            self.data["workers"][0]["owns"]=[path]
            with self.assertRaises(ValueError):
                self.plan()

    def test_reject_sensitive_task(self):
        self.data["workers"][0]["requirement"]="Implement authentication"
        with self.assertRaises(Blocked):
            self.plan()

    def test_require_explicit_evidence_mapping(self):
        self.data["verification"]={}
        with self.assertRaises(Blocked):
            self.plan()

    def test_reject_changed_plan_before_execution(self):
        doc=self.plan()
        self.data["workers"][0]["criteria"]=["Different criterion"]
        self.write_spec()
        with self.assertRaises(Blocked):
            self.run_collaboration(self.agent,doc)
        self.assertFalse((self.root/"output").exists())

    def test_reject_changed_head_before_execution(self):
        doc=self.plan()
        git(self.repo,"commit","--allow-empty","-m","new baseline")
        with self.assertRaises(Blocked):
            self.run_collaboration(self.agent,doc)
        self.assertFalse((self.root/"output").exists())

    def test_project_protections_preserved(self):
        profile=self.repo/".nova"/"profile.json"
        profile.parent.mkdir()
        profile.write_text(json.dumps({"checks":self.data["checks"],"verification":{"protected_paths":["left.txt"]}}))
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","profile")
        with self.assertRaises(Blocked):
            self.plan()

    def test_parallel_dag_integration_and_final_evidence(self):
        barrier=threading.Barrier(2,timeout=20)
        observed=[]
        def agent(name,role,prompt,cwd,timeout):
            key=Path(cwd).parent.name
            if role=="builder" and key in ("left","right"):
                other="right.txt" if key=="left" else "left.txt"
                self.assertFalse((Path(cwd)/other).exists())
                barrier.wait()
            if role=="builder":
                observed.append(key)
            return self.agent(name,role,prompt,cwd,timeout)
        result=self.run_collaboration(agent)
        self.assertEqual(result["phase"],"verified",result)
        self.assertEqual(set(observed[:2]),{"left","right"})
        self.assertIsInstance(result['elapsed_ms'],int)
        for key in ('left','right','join'):
            telemetry=json.loads((self.root/'output'/key/'telemetry.json').read_text())
            self.assertEqual(len(telemetry['learning_calls']),2)
            self.assertEqual(result['workers'][key]['usage_summary']['calls'],2)
            self.assertIsNone(result['workers'][key]['usage_summary']['total_tokens']['observed'])
        self.assertEqual(observed[2:],"join".split())
        capsule=Path(result["integration_task"])
        evidence=json.loads((capsule/"verification.json").read_text(encoding="utf-8"))
        self.assertTrue(evidence["strict_mapping"])
        self.assertEqual(evidence["status"],"PASS")
        self.assertEqual((capsule/"workspace"/"joined.txt").read_text(),"LR")
        self.assertEqual(git(self.repo,"rev-parse","HEAD"),self.head)
        self.assertEqual(git(self.repo,"status","--porcelain"),"")
        self.assertFalse((self.repo/"joined.txt").exists())

    def test_out_of_scope_change_blocks_following_wave(self):
        def agent(name,role,prompt,cwd,timeout):
            if role=="builder" and Path(cwd).parent.name=="left":
                (Path(cwd)/"README.md").write_text("outside")
            return self.agent(name,role,prompt,cwd,timeout)
        result=self.run_collaboration(agent)
        self.assertEqual(result["phase"],"blocked")
        self.assertEqual(result["workers"]["left"]["status"],"blocked")
        self.assertNotIn("join",result["workers"])
        self.assertIsNone(result["integration_task"])

    def test_planner_mutation_blocks(self):
        def agent(name,role,prompt,cwd,timeout):
            if role=="planner" and Path(cwd).parent.name=="left":
                (Path(cwd)/"left.txt").write_text("unexpected")
            return self.agent(name,role,prompt,cwd,timeout)
        result=self.run_collaboration(agent)
        self.assertEqual(result["phase"],"blocked")
        self.assertEqual(result["workers"]["left"]["status"],"blocked")

    def test_failed_integration_check_is_not_verified(self):
        self.data["checks"]=[[sys.executable,"-c","raise SystemExit(1)"]]
        result=self.run_collaboration(self.agent)
        self.assertEqual(result["phase"],"blocked",result)
        self.assertIsNotNone(result["integration_task"])
        capsule=Path(result["integration_task"])
        self.assertNotEqual(json.loads((capsule/"state.json").read_text())["phase"],"verified")

    def test_tampered_patch_refused(self):
        path=self.root/"worker.patch"
        path.write_bytes(b"changed")
        with self.assertRaises(Blocked):
            apply_patch(self.repo,path,"0"*64)

    def test_nested_run_blocked(self):
        doc=self.plan()
        with patch.dict(os.environ,{"NOVA_INTERNAL":"1"}):
            with self.assertRaises(Blocked):
                self.run_collaboration(self.agent,doc)

    def test_transitive_dependencies_available(self):
        self.data["workers"][1]["depends_on"]=["left"]
        self.data["workers"][2]["depends_on"]=["right"]
        def agent(name,role,prompt,cwd,timeout):
            if role=="builder" and Path(cwd).parent.name=="right":
                self.assertEqual((Path(cwd)/"left.txt").read_text(),"L")
            return self.agent(name,role,prompt,cwd,timeout)
        result=self.run_collaboration(agent)
        self.assertEqual(result["phase"],"verified",result)
        self.assertEqual(result["completed_order"],["left","right","join"])

    def test_worker_exception_blocks(self):
        def agent(name,role,prompt,cwd,timeout):
            if Path(cwd).parent.name=="left":
                raise RuntimeError("unexpected fixture error")
            return self.agent(name,role,prompt,cwd,timeout)
        result=self.run_collaboration(agent)
        self.assertEqual(result["phase"],"blocked")
        self.assertEqual(result["workers"]["left"]["error_type"],"RuntimeError")
        self.assertIsNone(result["integration_task"])
