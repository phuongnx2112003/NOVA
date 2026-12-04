import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from nova import governance as gov
from nova.core import Blocked, git, start, execute
from nova.native import submit


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"a.txt").write_text("old")
        (self.repo/"tests").mkdir()
        (self.repo/"tests"/"check.txt").write_text("protected")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","baseline")

    def configure(self,data,commit=True):
        path=self.repo/".nova/governance.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data))
        if commit:
            git(self.repo,"add",".")
            git(self.repo,"commit","-m","policy")

    def task(self,**kwargs):
        return start(self.repo,"Adjust behavior",["Works"],[["git","status"]],
                     primary="claude",mode="standard",repairs=0,
                     home=self.root/"runs",**kwargs)

    def agent(self,name,role,prompt,cwd,timeout):
        if role=="builder":
            (Path(cwd)/"a.txt").write_text("new")
        if role=="reviewer":
            return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS","evidence":"a.txt:1"}],"findings":[]})
        return "plan"

    def test_default_policy_deterministic(self):
        self.assertEqual(gov.load(self.repo)["sha256"],gov.digest(gov.normalize({})))
        self.assertEqual(gov.load(self.repo)["source"],"default")

    def test_invalid_policy_denied(self):
        for data in ({"max_agent_calls":True},{"max_workers":9},{"allow_evolution":"false"},
                     {"version":True},{"minimum_mode":"unknown"},{"unknown":1}):
            with self.assertRaises(gov.Denied):
                gov.normalize(data)

    def test_provider_role_denied_before_worktree(self):
        self.configure({"role_agents":{"planner":["claude"],"builder":["claude"],"reviewer":["claude"]}})
        with self.assertRaisesRegex(Blocked,"provider/role"):
            self.task()
        self.assertFalse((self.root/"runs").exists())

    def test_minimum_mode_and_isolation(self):
        self.configure({"minimum_mode":"deep"})
        with self.assertRaisesRegex(Blocked,"workflow weaker"):
            self.task()
        self.configure({"require_os_isolation":True})
        with self.assertRaisesRegex(Blocked,"OS isolation required"):
            self.task()

    def test_resource_count_rejected_before_run(self):
        self.configure({"max_agent_calls":2})
        with self.assertRaisesRegex(Blocked,"planned call budget"):
            self.task()

    def test_require_mapping(self):
        self.configure({"require_strict_mapping":True})
        with self.assertRaisesRegex(Blocked,"criterion-to-check"):
            self.task()
        folder=self.task(verification={"criterion_checks":{"1":["check-1"]}})
        self.assertEqual(execute(folder,self.agent)["phase"],"verified")

    def test_exact_check_allowlist(self):
        self.configure({"allowed_checks":[["git","diff"]]})
        with self.assertRaisesRegex(Blocked,"allowlisted"):
            self.task()

    def test_policy_paths_are_additive(self):
        self.configure({"protected_paths":["tests"]})
        folder=self.task()
        def bad(name,role,prompt,cwd,timeout):
            if role=="builder":
                (Path(cwd)/"tests"/"check.txt").write_text("changed")
            return self.agent(name,role,prompt,cwd,timeout)
        result=execute(folder,bad)
        self.assertEqual(result["phase"],"blocked")
        self.assertIn("protected path",result["reason"])

    @patch("nova.routing.available_agents",return_value={"claude":True,"codex":True})
    def test_policy_change_invalidates_preview(self,_):
        req=self.root/"request.json"
        req.write_text(json.dumps({"requirement":"Adjust behavior","criteria":["Works"],
            "checks":[["git","status"]],"primary":"claude","mode":"standard"}))
        doc=submit(self.repo,req,preview=True)
        self.assertIsNotNone(doc["approval_request"])
        self.configure({"max_context_bytes":24000},commit=False)
        with self.assertRaises(Blocked):
            submit(self.repo,req,expected_request=doc["approval_request"])

    def test_policy_change_stops_next_agent(self):
        folder=self.task()
        calls=[]
        def change(name,role,prompt,cwd,timeout):
            calls.append(role)
            self.configure({"max_context_bytes":24000},commit=False)
            return self.agent(name,role,prompt,cwd,timeout)
        result=execute(folder,change)
        self.assertEqual(result["phase"],"blocked")
        self.assertEqual(calls,["planner"])
        events=gov.audit_report(folder)["events"]
        self.assertEqual(events[-1]["decision"],"deny")

    def test_contract_edit_denied_on_resume(self):
        folder=self.task()
        path=folder/"state.json"
        s=json.loads(path.read_text())
        s["criteria"]=["Changed"]
        path.write_text(json.dumps(s))
        with self.assertRaisesRegex(Blocked,"contract changed"):
            execute(folder,self.agent)

    def test_audit_tamper_rejected(self):
        folder=self.task()
        path=folder/"governance-audit.jsonl"
        path.write_text(path.read_text().replace('"decision":"allow"','"decision":"deny"'))
        with self.assertRaises(gov.Denied):
            gov.audit_report(folder)

    def test_audit_missing_tail_rejected(self):
        folder=self.task()
        self.assertEqual(execute(folder,self.agent)["phase"],"verified")
        path=folder/"governance-audit.jsonl"
        path.write_text("\n".join(path.read_text().splitlines()[:-1])+"\n")
        with self.assertRaisesRegex(Blocked,"audit head mismatch"):
            execute(folder,self.agent)

    def test_interrupted_attempt_counts_against_budget(self):
        self.configure({"max_agent_calls":3})
        folder=self.task()
        def interrupted(*args):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            execute(folder,interrupted)
        result=execute(folder,self.agent)
        self.assertEqual(result["phase"],"blocked")
        self.assertIn("attempt budget exhausted",result["reason"])
        self.assertEqual(len(result["learning_calls"]),3)

    def test_distinct_holdout_required(self):
        p=gov.normalize({"require_distinct_holdout_repos":True})
        with self.assertRaisesRegex(gov.Denied,"distinct"):
            gov.validate_experiment(p,[{"repo":str(self.repo),"split":"dev"},
                                       {"repo":str(self.repo),"split":"holdout"}],4)

    def test_collaboration_disabled_and_budget(self):
        for p in (gov.normalize({"allow_collaboration":False}),
                  gov.normalize({"max_agent_calls":4})):
            with self.assertRaises(gov.Denied):
                gov.validate_collaboration(p,[{"agent":"claude"},{"agent":"codex"}],2,"codex",
                   [["git","status"]],{"protected_paths":[],"criterion_checks":{},"browser":[]},60,1000)

    def test_experiment_disabled_and_budget(self):
        for p in (gov.normalize({"allow_evolution":False}),gov.normalize({"max_experiment_runs":1})):
            with self.assertRaises(gov.Denied):
                gov.validate_experiment(p,[],2)

    def test_verified_audit_has_no_contract_text(self):
        folder=self.task()
        self.assertEqual(execute(folder,self.agent)["phase"],"verified")
        report=gov.audit_report(folder)
        self.assertGreaterEqual(report["records"],6)
        self.assertNotIn("Adjust behavior",json.dumps(report))
        self.assertEqual(execute(folder,self.agent)["phase"],"verified")
