from unittest.mock import patch
import json
import tempfile
import unittest
from pathlib import Path
from nova import modules as harness
from nova.core import Blocked, execute, git, start
from nova.evolution import gate, token_total, candidates, reward
from nova.search import TreeSearch, LinearUCB
from nova.native import submit

ALT={"planning":"criteria_first","implementation":"test_first","context":"compact"}


class ModuleRegistryTests(unittest.TestCase):
    def test_closed_registry(self):
        self.assertEqual(harness.normalize({}),harness.DEFAULT_MODULES)
        self.assertEqual(len(harness.variants({})),7)
        self.assertEqual(len({harness.digest(x) for x in harness.variants({})}),7)
        for invalid in ({"planning":"arbitrary prompt"},{"tools":"bash"},{"context":True},[]):
            with self.assertRaises(ValueError):
                harness.normalize(invalid)

    def test_role_guidance_and_context_invariants(self):
        self.assertIn("acceptance criterion",harness.prompt_for(ALT,"planner"))
        self.assertIn("regression test",harness.prompt_for(ALT,"builder"))
        self.assertEqual(harness.prompt_for(ALT,"reviewer"),"")
        self.assertEqual(harness.context_budget(ALT,"planner",12000),6000)
        self.assertEqual(harness.context_budget(ALT,"builder",12000),6000)
        self.assertEqual(harness.context_budget(ALT,"reviewer",12000),12000)
        with self.assertRaises(ValueError):
            harness.context_budget(ALT,"planner",96000)

    def test_failure_hypotheses_no_raw_data(self):
        observations={"terminal_tasks":8,"scan_limited":False,"skipped_invalid":0,
                      "human_outcomes":{"accepted":4},"failure_task_counts":{"review_failed":4,"timeout":1,"check_failed":2}}
        result=harness.hypotheses(observations,{})
        self.assertEqual(result["hypotheses"][0]["module"],"planning")
        self.assertEqual(result["hypotheses"][0]["signal_count"],4)
        self.assertEqual(result["hypotheses"][0]["status"],"candidate_hypothesis_not_root_cause")

    def test_search_explores_compositions_without_changing_knobs(self):
        base={"context_bytes":12000,"preferred":"claude","mode":"standard","primary":"claude",
              "repairs":0,"timeout":60,"modules":harness.normalize({})}
        pool=candidates(base,{"review_failed":4},True)
        self.assertEqual(len(pool),7)
        for c in pool:
            self.assertEqual({k:v for k,v in c.items() if k!="modules"},
                             {k:v for k,v in base.items() if k!="modules"})
        for c in candidates({**base,"modules":ALT},{},False):
            self.assertEqual(c["modules"],ALT)
        for search in (TreeSearch(pool),LinearUCB(pool)):
            seen=set()
            for _ in pool:
                i=search.choose()
                self.assertNotIn(i,seen)
                seen.add(i)
                search.observe(i,0.5)
            self.assertEqual(len(seen),7)

    def test_token_gate_quality_latency_and_coverage(self):
        def row(repeat, tokens, seconds=10, verified=True):
            return {"case":"h","repeat":repeat,"verified":verified,"seconds":seconds,
                    "usage_summary":{"calls":3,"completed":3,"failed":0,"interrupted":0,"running":0,
                     "total_tokens":{"observed":tokens,"known_calls":3},
                     "estimated_cost_usd":{"observed":None,"known_calls":0},
                     "context_bytes":{"observed":10,"known_calls":3}}}
        a=[row(i,100) for i in range(2)]
        b=[row(i,80) for i in range(2)]
        self.assertEqual(token_total(a),200)
        self.assertTrue(gate(a,b,2,"tokens")["eligible"])
        self.assertFalse(gate(a,[row(i,80,12) for i in range(2)],2,"tokens")["eligible"])
        self.assertFalse(gate(a,[row(0,80,verified=False),row(1,80)],2,"tokens")["eligible"])
        self.assertFalse(gate(a,b,1,"tokens")["eligible"])
        b[0]["usage_summary"]["total_tokens"]["known_calls"]=2
        self.assertIsNone(token_total(b))
        self.assertFalse(gate(a,b,2,"tokens")["eligible"])
        with self.assertRaises(Blocked):
            reward(b,"tokens")


class ModuleRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"a.txt").write_text("old",encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","baseline")

    def task(self,**kw):
        return start(self.repo,"Adjust behavior",["Works"],[["git","status"]],
                     primary="claude",mode="standard",repairs=0,home=self.root/"runs",**kw)

    def agent(self,name,role,prompt,cwd,timeout):
        if role=="builder":
            (Path(cwd)/"a.txt").write_text("new",encoding="utf-8")
        if role=="reviewer":
            return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS","evidence":"a.txt:1"}],"findings":[]})
        return "plan"

    def test_modules_are_executed_by_runtime(self):
        folder=self.task(modules=ALT)
        prompts={}
        def agent(name,role,prompt,cwd,timeout):
            prompts[role]=prompt
            return self.agent(name,role,prompt,cwd,timeout)
        state=execute(folder,agent)
        self.assertEqual(state["phase"],"verified",state.get("reason"))
        self.assertEqual(state["modules"],ALT)
        self.assertIn(harness.prompt_for(ALT,"planner"),prompts["planner"])
        self.assertIn(harness.prompt_for(ALT,"builder"),prompts["builder"])
        self.assertNotIn(harness.prompt_for(ALT,"builder"),prompts["reviewer"])
        for role,agent_name,budget in (("planner","claude",6000),("builder","claude",6000),("reviewer","codex",12000)):
            data=json.loads((folder/f"context-0-{role}-{agent_name}.json").read_text())
            self.assertEqual(data["budget_bytes"],budget)
            self.assertEqual(data["modules"],ALT)

    def test_unknown_module_rejected_before_worktree(self):
        with self.assertRaisesRegex(Blocked,"unknown harness module"):
            self.task(modules={"planning":"arbitrary"})
        self.assertFalse((self.root/"runs").exists())

    def test_module_contract_tamper_is_denied(self):
        folder=self.task(modules=ALT)
        path=folder/"state.json"
        state=json.loads(path.read_text())
        state["modules"]["context"]="hybrid"
        path.write_text(json.dumps(state))
        with self.assertRaisesRegex(Blocked,"contract changed"):
            execute(folder,self.agent)

    def test_registry_hash_tamper_is_denied(self):
        folder=self.task(modules=ALT)
        path=folder/"state.json"
        state=json.loads(path.read_text())
        state["module_registry_sha256"]="0"*64
        path.write_text(json.dumps(state))
        with self.assertRaisesRegex(Blocked,"module registry changed"):
            execute(folder,self.agent)

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
    def test_profile_modules_in_native_approval(self,_):
        path=self.repo/".nova/profile.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"modules":ALT}))
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","profile")
        req=self.root/"request.json"
        req.write_text(json.dumps({"requirement":"Adjust behavior","criteria":["Works"],"checks":[["git","status"]],
                                    "primary":"claude","mode":"standard"}))
        preview=submit(self.repo,req,preview=True)
        self.assertEqual(preview["request"]["modules"],ALT)
        folder=self.task()
        self.assertEqual(json.loads((folder/"state.json").read_text())["modules"],ALT)
        req.write_text(json.dumps({**json.loads(req.read_text()),"modules":{"context":"hybrid"}}))
        with self.assertRaisesRegex(Blocked,"approval"):
            submit(self.repo,req,expected_request=preview["approval_request"])
