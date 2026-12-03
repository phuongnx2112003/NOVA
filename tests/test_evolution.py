import json
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova import __version__
from nova import modules as harness
from nova.core import Blocked, execute, git
from nova.native import install
from nova.evolution import (actual_trial, candidates, digest, experiment, gate,
                            load_suite, plan, promote, rollback)
from nova.search import TreeSearch, LinearUCB, solve


class SearchTests(unittest.TestCase):
    def test_solver(self):
        self.assertEqual(solve([[2.,0.],[0.,4.]],[2.,8.]), [1.,2.])

    def test_search_no_duplicate_and_updates(self):
        configs = [{"context_bytes": b, "preferred": p, "mode": m}
                   for b in (4000,12000) for p in ("claude","codex") for m in ("auto","deep")]
        for search in (TreeSearch(configs), LinearUCB(configs, 0.25)):
            seen = set()
            for _ in configs:
                i = search.choose()
                self.assertNotIn(i, seen)
                seen.add(i)
                search.observe(i, i/len(configs))
            with self.assertRaises(ValueError):
                search.choose()

    def test_candidate_governance(self):
        base = {"context_bytes":12000, "preferred":"claude", "mode":"standard",
                "primary":"claude", "repairs":2, "timeout":60}
        pool = candidates(base, {"check_failed":4})
        self.assertTrue(pool)
        for c in pool:
            self.assertIn(c["mode"], ("standard","deep"))
            for k in ("primary","preferred","repairs","timeout"):
                self.assertEqual(c[k], base[k])
        self.assertTrue(all(c["context_bytes"] == 0 for c in candidates({**base,"context_bytes":0}, {})))

    def test_gate_no_regression_and_repeats(self):
        def row(case, repeat, passed, seconds):
            return {"case":case,"repeat":repeat,"verified":passed,"seconds":seconds}
        a = [row("h",0,False,2),row("h",1,True,2)]
        b = [row("h",0,True,2),row("h",1,True,2)]
        self.assertTrue(gate(a,b,2)["eligible"])
        self.assertFalse(gate(a,b,1)["eligible"])
        self.assertFalse(gate(b,a,2)["eligible"])
        self.assertFalse(gate(a,b[:1],2)["eligible"])
        self.assertTrue(gate(b,[{**r,"seconds":1} for r in b],2)["eligible"])
        self.assertFalse(gate(b,b,2)["eligible"])


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root/"repo"
        self.repo.mkdir()
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"a.txt").write_text("old")
        tests = self.repo/"tests"
        tests.mkdir()
        (tests/"check.py").write_text("from pathlib import Path\nassert Path('a.txt').read_text() == 'new'\n")
        install(self.repo)
        self.profile = self.repo/".nova/profile.json"
        d = json.loads(self.profile.read_text())
        d.update(primary="claude", mode="standard", timeout=60, repairs=0)
        self.profile.write_text(json.dumps(d))
        git(self.repo,"add","-A")
        git(self.repo,"commit","-m","benchmark fixture")
        self.head = git(self.repo,"rev-parse","HEAD")
        self.suite = self.root/"suite.json"
        self.cases = [{"id":f"case-{i}","split":"dev" if i<2 else "holdout",
                       "repo":str(self.repo),"commit":self.head,
                       "requirement":f"Adjust behavior case {i}","criteria":["File is new"],
                       "checks":[[sys.executable,"tests/check.py"]],
                       "verification":{"protected_paths":["tests/check.py"],"criterion_checks":{"1":["check-1"]}}}
                      for i in range(4)]
        self.suite.write_text(json.dumps({"cases":self.cases}))

    def make_plan(self, algorithm="mcts", repetitions=2):
        return plan(self.repo,self.suite,algorithm,1,repetitions,self.root/"history")

    def test_preview_pins_commit_and_budget(self):
        p = self.make_plan()
        self.assertEqual(p["approval"],digest(p["plan"]))
        self.assertEqual(p["plan"]["max_task_runs"],16)
        self.assertEqual(p["plan"]["cases"][0]["commit"],self.head)
        self.assertFalse((self.root/"experiments").exists())

    def test_suite_rejects_duplicate_and_missing_holdout(self):
        self.cases[3]["requirement"] = self.cases[0]["requirement"]
        self.suite.write_text(json.dumps({"cases":self.cases}))
        with self.assertRaises(ValueError):
            load_suite(self.suite)

    def test_plan_rejects_changed_profile_and_hash(self):
        p = self.make_plan()
        with self.assertRaises(Blocked):
            experiment(p,"wrong",self.root/"exp",lambda *a: None)
        self.profile.write_text("{}")
        with self.assertRaises(Blocked):
            experiment(p,p["approval"],self.root/"exp",lambda *a: None)

    def fake_runner(self, p, calls):
        # Unit fixture only: generate coherent synthetic state/evidence. The live
        # pipeline is tested separately with an actual Git worktree and mock agents.
        def run(case, config, runs):
            calls.append((case["split"], config == p["plan"]["baseline"]))
            baseline = config == p["plan"]["baseline"]
            task_id = f"{len(calls):012x}"
            folder = runs/task_id
            folder.mkdir(parents=True)
            passed = not baseline or case["id"] != "case-2"
            state = {"id":task_id,"repository":case["repo"],"base":case["commit"],
                     "requirement":case["requirement"],"criteria":case["criteria"],
                     "checks":case["checks"],"verification":case["verification"],
                     "context_bytes":config["context_bytes"],"max_repairs":config["repairs"],
                     "modules":config["modules"],"module_registry_sha256":harness.registry_hash(),
                     "timeout":config["timeout"],"phase":"verified" if passed else "blocked",
                     "routing":{"requested_primary":config["primary"],"requested_mode":config["mode"]},
                     "verified_tree":"fixture-tree", "harness_version":__version__, "workspace":str(folder/"workspace")}
            if passed:
                for name in ("security","evidence","review","verification"):
                    (folder/(name+".json")).write_text(json.dumps({"tree":"fixture-tree","status":"PASS","strict_mapping":True}))
                state["evidence_hashes"] = {name:hashlib.sha256((folder/(name+".json")).read_bytes()).hexdigest()
                                            for name in ("security","evidence","review","verification")}
            (folder/"state.json").write_text(json.dumps(state))
            return {"verified":passed,"seconds":2 if baseline else 1,"task_id":task_id,"phase":state["phase"]}
        return run

    def test_experiment_freezes_before_holdout_and_rolls_back(self):
        p = self.make_plan()
        calls = []
        original = self.profile.read_bytes()
        out = self.root/"exp"
        report = experiment(p,p["approval"],out,self.fake_runner(p,calls))
        self.assertEqual(len(calls),16)
        self.assertTrue(all(x[0]=="dev" for x in calls[:8]))
        self.assertTrue(all(x[0]=="holdout" for x in calls[8:]))
        self.assertTrue(report["report"]["gate"]["eligible"])
        self.assertEqual(self.profile.read_bytes(),original)
        with patch("nova.evolution.snapshot", return_value="fixture-tree"):
            result = promote(out,report["approval"])
        after = json.loads(self.profile.read_bytes())
        before = json.loads(original)
        for key in set(before)-{"context_bytes","preferred","mode"}:
            self.assertEqual(before[key],after[key])
        self.assertTrue(result["applied"])
        rollback(out,result["rollback_approval"])
        self.assertEqual(self.profile.read_bytes(),original)

    def test_outdated_holdout_version_cannot_promote(self):
        p = self.make_plan()
        out = self.root/"exp"
        r = experiment(p,p["approval"],out,self.fake_runner(p,[]))
        original = self.profile.read_bytes()
        path = out/"runs"/"00000000000b"/"state.json"
        state = json.loads(path.read_text())
        self.assertEqual(state["phase"], "verified")
        state["harness_version"] = "0.0.0"
        path.write_text(json.dumps(state))
        with patch("nova.evolution.snapshot", return_value="fixture-tree"):
            with self.assertRaisesRegex(Blocked, "holdout task requires current harness version"):
                promote(out,r["approval"])
        self.assertEqual(self.profile.read_bytes(),original)
        self.assertFalse((out/"promotion.json").exists())

    def test_single_repeat_cannot_promote(self):
        p = self.make_plan("linucb",1)
        out = self.root/"exp"
        r = experiment(p,p["approval"],out,self.fake_runner(p,[]))
        self.assertFalse(r["report"]["gate"]["eligible"])
        original = self.profile.read_bytes()
        with patch("nova.evolution.snapshot") as snapshot:
            with self.assertRaisesRegex(Blocked, "holdout promotion gate did not pass"):
                promote(out,r["approval"])
            snapshot.assert_not_called()
        self.assertEqual(self.profile.read_bytes(), original)

    def test_missing_evidence_prevents_promotion(self):
        p = self.make_plan("grid")
        out = self.root/"exp"
        r = experiment(p,p["approval"],out,self.fake_runner(p,[]))
        (out/"runs"/"000000000010"/"verification.json").unlink()
        with self.assertRaises((Blocked,OSError)):
            with patch("nova.evolution.snapshot", return_value="fixture-tree"):
                promote(out,r["approval"])

    @patch("nova.routing.available_agents", return_value={"claude":True,"codex":True})
    def test_actual_trial_uses_pipeline(self, _):
        p = self.make_plan()["plan"]
        def agent(name, role, prompt, cwd, timeout):
            if role == "builder":
                (Path(cwd)/"a.txt").write_text("new")
            if role == "reviewer":
                return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS","evidence":"a.txt:1"}],"findings":[]})
            return "plan"
        with patch("nova.evolution.execute", side_effect=lambda folder:execute(folder,agent)):
            result = actual_trial(p["cases"][0],p["baseline"],self.root/"trial-runs")
        self.assertTrue(result["verified"])
        folder = self.root/"trial-runs"/result["task_id"]
        self.assertTrue(json.loads((folder/"verification.json").read_text())["strict_mapping"])
        self.assertEqual((self.repo/"a.txt").read_text(),"old")


    def test_module_search_promotes_only_composition_and_rolls_back(self):
        p=plan(self.repo,self.suite,"grid",1,2,self.root/"history",True)
        self.assertEqual(len(p["plan"]["candidates"]),7)
        original=self.profile.read_bytes()
        out=self.root/"module-exp"
        r=experiment(p,p["approval"],out,self.fake_runner(p,[]))
        self.assertTrue(r["report"]["gate"]["eligible"])
        with patch("nova.evolution.snapshot",return_value="fixture-tree"):
            result=promote(out,r["approval"])
        before,after=json.loads(original),json.loads(self.profile.read_bytes())
        self.assertNotEqual(before["modules"],after["modules"])
        self.assertEqual({k:v for k,v in before.items() if k!="modules"},
                         {k:v for k,v in after.items() if k!="modules"})
        rollback(out,result["rollback_approval"])
        self.assertEqual(self.profile.read_bytes(),original)

    def test_frozen_selection_tamper_prevents_promotion(self):
        p=self.make_plan()
        out=self.root/"exp"
        r=experiment(p,p["approval"],out,self.fake_runner(p,[]))
        path=out/"selection.json"
        s=json.loads(path.read_text())
        s["winner"]=-1
        path.write_text(json.dumps(s))
        with self.assertRaisesRegex(Blocked,"frozen candidate selection"):
            promote(out,r["approval"])

    def test_tokens_objective_blocks_without_usage(self):
        p=plan(self.repo,self.suite,"grid",1,2,self.root/"history",True,"tokens")
        out=self.root/"exp"
        with self.assertRaisesRegex(Blocked,"complete recorded usage"):
            experiment(p,p["approval"],out,self.fake_runner(p,[]))
        self.assertFalse((out/"report.json").exists())
