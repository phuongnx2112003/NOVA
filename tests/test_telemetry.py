import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nova.core import Blocked, command, execute, git, invoke, start
from nova.telemetry import (AgentAnswer, claude_result, codex_usage, calls_from,
                            summarize, trace, project_usage, compare_traces, budget_check, export_html)
from nova.evolution import summary as evolution_summary


def claude_envelope(**extra):
    return {"type":"result","is_error":False,"result":"answer",
            "usage":{"input_tokens":10,"cache_read_input_tokens":20,
                     "cache_creation_input_tokens":30,"output_tokens":40},
            "total_cost_usd":0.0125,**extra}


def codex_events(**extra):
    return "\n".join(json.dumps(x) for x in (
        {"type":"thread.started","thread_id":"PRIVATE"},
        {"type":"item.completed","item":{"text":"PRIVATE SOURCE"}},
        {"type":"turn.completed","usage":{"input_tokens":100,"cached_input_tokens":80,
                                          "output_tokens":20,"reasoning_output_tokens":5,**extra}}))


def row(agent="claude",usage=None,role="builder"):
    return {"agent":agent,"role":role,"round":0,"status":"completed","elapsed_ms":120,
            "context_bytes":30,"context_ms":5,"usage":usage,"raw":"PRIVATE"}


class ProviderUsageTests(unittest.TestCase):
    def test_claude_cache_not_double_counted(self):
        answer,u=claude_result(json.dumps(claude_envelope()))
        self.assertEqual(answer,"answer")
        self.assertEqual(u["input_tokens"],60)
        self.assertEqual(u["total_tokens"],100)
        self.assertEqual(u["estimated_cost_usd"],0.0125)
        self.assertIsNone(u["reasoning_output_tokens"])

    def test_claude_missing_cache_not_assumed_zero(self):
        _,u=claude_result(json.dumps(claude_envelope(usage={"input_tokens":5,"output_tokens":2})))
        self.assertEqual(u["uncached_input_tokens"],5)
        self.assertIsNone(u["total_tokens"])

    def test_claude_error_does_not_deliver_answer(self):
        answer,u=claude_result(json.dumps(claude_envelope(is_error=True)))
        self.assertIsNone(answer)
        self.assertEqual(u["total_tokens"],100)
        with self.assertRaises(ValueError):
            claude_result('{"result":"not an envelope"}')

    def test_codex_cache_and_reasoning_are_subsets(self):
        u=codex_usage(codex_events())
        self.assertEqual(u["total_tokens"],120)
        self.assertEqual(u["uncached_input_tokens"],20)
        self.assertEqual(u["reasoning_output_tokens"],5)
        self.assertIsNone(u["estimated_cost_usd"])
        self.assertNotIn("PRIVATE",json.dumps(u))

    def test_codex_ambiguous_and_invalid_stream_unknown(self):
        self.assertIsNone(codex_usage(codex_events()+"\n"+codex_events()))
        self.assertIsNone(codex_usage(codex_events()+"\nnot json"))
        self.assertIsNone(codex_usage(codex_events()+'\n{"type":"turn.failed"}'))
        self.assertIsNone(codex_usage('{"type":"turn.started"}'))

    def test_bad_values_are_not_numeric_usage(self):
        u=codex_usage(codex_events(input_tokens=True,output_tokens=-1))
        self.assertIsNone(u["total_tokens"])
        self.assertIsNone(u["cached_input_tokens"])
        _,u=claude_result(json.dumps(claude_envelope(total_cost_usd=float("nan"))))
        self.assertIsNone(u["estimated_cost_usd"])

    @patch("nova.core.shutil.which",return_value="fake-cli")
    def test_native_flags_and_permissions(self,_):
        codex=command("codex","reviewer","x","out")
        claude=command("claude","reviewer","x","out")
        self.assertIn("--json",codex)
        self.assertIn("read-only",codex)
        self.assertEqual(claude[claude.index("--output-format")+1],"json")
        self.assertIn("plan",claude)

    @patch("nova.core.shutil.which",return_value="fake-cli")
    def test_claude_prompt_precedes_variadic_tools_for_all_roles(self,_):
        for role,mode,tools in (
            ("planner","plan","Read,Glob,Grep"),
            ("reviewer","plan","Read,Glob,Grep"),
            ("builder","acceptEdits","Read,Glob,Grep,Edit,Write"),
        ):
            with self.subTest(role=role):
                argv=command("claude",role,"task from stdin","out")
                self.assertEqual(argv,[
                    "fake-cli","-p","Follow the full task instructions supplied on stdin.",
                    "--output-format","json","--permission-mode",mode,"--tools",tools])
                self.assertNotIn("task from stdin",argv)

    @patch("nova.core.shutil.which",return_value="fake-cli")
    @patch("nova.core.run")
    def test_claude_invoke_preserves_reviewer_text(self,run,_):
        review='{"status":"PASS"}'
        run.return_value=subprocess.CompletedProcess([],0,json.dumps(claude_envelope(result=review)),"")
        result=invoke("claude","reviewer","x",".",10)
        self.assertEqual(json.loads(result),{"status":"PASS"})
        self.assertEqual(result.usage["total_tokens"],100)
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.kwargs["input_text"],"x")
        self.assertEqual(run.call_args.kwargs["env"]["NOVA_INTERNAL"],"1")

    @patch("nova.core.shutil.which",return_value="fake-cli")
    @patch("nova.core.run")
    def test_codex_invoke_reads_final_message(self,run,_):
        def fixture(argv,*args,**kwargs):
            Path(argv[argv.index("--output-last-message")+1]).write_text("answer",encoding="utf-8")
            return subprocess.CompletedProcess(argv,0,codex_events(),"")
        run.side_effect=fixture
        result=invoke("codex","builder","x",".",10)
        self.assertEqual(result,"answer")
        self.assertEqual(result.usage["total_tokens"],120)

    @patch("nova.core.shutil.which",return_value="fake-cli")
    @patch("nova.core.run")
    def test_error_preserves_usage_without_retry(self,run,_):
        run.return_value=subprocess.CompletedProcess([],1,json.dumps(claude_envelope(is_error=True)),"")
        with self.assertRaises(Blocked) as err:
            invoke("claude","builder","x",".",10)
        self.assertEqual(err.exception.usage["total_tokens"],100)
        self.assertEqual(run.call_count,1)

    def test_missing_usage_not_zero_in_summary(self):
        calls=calls_from({"learning_calls":[row(usage=claude_result(json.dumps(claude_envelope()))[1]),row()]})
        s=summarize(calls)
        self.assertEqual(s["calls"],2)
        self.assertEqual(s["total_tokens"],{"observed":100,"known_calls":1})
        self.assertIsNone(summarize([calls[1]])["total_tokens"]["observed"])
        self.assertNotIn("PRIVATE",json.dumps(calls))


class TraceTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        self.runs=self.root/"runs"
        self.collabs=self.root/"collabs"
        self.usage=claude_result(json.dumps(claude_envelope()))[1]

    def fixture(self,name,repository=None,usage=True,collaboration=False):
        folder=self.runs/name
        folder.mkdir(parents=True)
        s={"repository":str(repository or self.repo),"base":"base","requirement":"PRIVATE requirement",
           "criteria":["PRIVATE criterion"],"checks":[["PRIVATE"]],"verification":{},
           "phase":"verified","mode":"standard",
           "learning_calls":[row(usage=self.usage if usage else None)],
           "learning_checks":[{"id":"check-1","round":0,"elapsed_ms":42,"status":"completed","exit_code":0}]}
        if collaboration:
            s["collaboration"]="PRIVATE collaboration folder"
        (folder/"state.json").write_text(json.dumps(s),encoding="utf-8")
        return folder

    def test_trace_excludes_private_content(self):
        s=trace(self.fixture("a"))
        self.assertEqual(s["checks"][0]["elapsed_ms"],42)
        self.assertNotIn("PRIVATE",json.dumps(s))

    def test_project_scope_and_unknown_budget(self):
        self.fixture("a")
        self.fixture("b",usage=False)
        self.fixture("c",repository=self.root/"other")
        s=project_usage(self.repo,self.runs,self.collabs)
        self.assertEqual(s["summary"]["calls"],2)
        self.assertEqual(s["summary"]["total_tokens"]["observed"],100)
        self.assertEqual(budget_check(s,1000)["status"],"UNKNOWN")
        self.assertEqual(budget_check(s,99)["status"],"EXCEEDED")

    def test_project_budget_complete(self):
        self.fixture("a")
        s=project_usage(self.repo,self.runs,self.collabs)
        self.assertEqual(budget_check(s,100)["status"],"PASS")

    def test_collaboration_workers_not_double_counted(self):
        self.fixture("integrated",collaboration=True)
        folder=self.collabs/"group"
        folder.mkdir(parents=True)
        (folder/"plan.json").write_text(json.dumps({"plan":{"repository":str(self.repo),"workers":[{"id":"left"}]}}))
        (folder/"left").mkdir()
        (folder/"left"/"telemetry.json").write_text(json.dumps({"learning_calls":[row("codex",codex_usage(codex_events()))]}))
        (folder/"report.json").write_text(json.dumps({"learning_calls":[row(usage=self.usage)]}))
        s=project_usage(self.repo,self.runs,self.collabs)
        self.assertEqual(s["summary"]["calls"],2)
        self.assertEqual(s["summary"]["total_tokens"]["observed"],220)
        self.assertIn("codex:builder:collaboration_worker",s["by_agent_role_workflow"])
        self.assertIn("claude:builder:integration",s["by_agent_role_workflow"])
        self.assertEqual(budget_check(s,220)["status"],"PASS")

    def test_compare_contract_and_coverage(self):
        a=self.fixture("a")
        b=self.fixture("b",usage=False)
        result=compare_traces(a,b)
        self.assertIsNone(result["changes"]["total_tokens"]["delta"])
        self.assertEqual(result["changes"]["elapsed_ms"]["delta"],0)
        state=json.loads((b/"state.json").read_text())
        state["base"]="different"
        (b/"state.json").write_text(json.dumps(state))
        with self.assertRaises(ValueError):
            compare_traces(a,b)

    def test_evolution_coverage_without_changing_success(self):
        rows=[{"verified":True,"seconds":2,"usage_summary":summarize(calls_from({"learning_calls":[row(usage=self.usage)]}))},
              {"verified":False,"seconds":3}]
        s=evolution_summary(rows)
        self.assertEqual(s["verified"],1)
        self.assertEqual(s["seconds"],5)
        self.assertEqual(s["usage_coverage"]["trials_with_summary"],1)
        self.assertEqual(s["usage_coverage"]["total_tokens"]["observed"],100)

    def test_runtime_records_usage_and_check_timing(self):
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        (self.repo/"a.txt").write_text("old",encoding="utf-8")
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","base")
        folder=start(self.repo,"Adjust behavior",["Works"],[[sys.executable,"-c","pass"]],
                     home=self.runs,primary="claude",mode="standard",repairs=0)
        def agent(name,role,prompt,cwd,timeout):
            if role=="builder":
                (Path(cwd)/"a.txt").write_text("new",encoding="utf-8")
            answer="plan" if role!="reviewer" else json.dumps({"status":"PASS","criteria":[
                {"id":1,"status":"PASS","evidence":"a.txt:1"}],"findings":[]})
            return AgentAnswer(answer,self.usage if name=="claude" else codex_usage(codex_events()))
        state=execute(folder,agent)
        self.assertEqual(state["phase"],"verified",state.get("reason"))
        s=trace(folder)
        self.assertEqual(s["summary"]["calls"],3)
        self.assertEqual(s["summary"]["total_tokens"],{"observed":320,"known_calls":3})
        self.assertEqual(len(s["checks"]),1)
        self.assertEqual(s["checks"][0]["exit_code"],0)
        self.assertIsNotNone(s["calls"][0]["context_ms"])


    def test_offline_report_no_private_content_or_overwrite(self):
        self.fixture("a")
        data=project_usage(self.repo,self.runs,self.collabs)
        path=self.root/"usage.html"
        export_html(data,self.repo,path)
        page=path.read_text(encoding="utf-8")
        self.assertIn("100 (1/1 calls)",page)
        self.assertNotIn("PRIVATE",page)
        self.assertNotIn("<script>",page)
        with self.assertRaises(FileExistsError):
            export_html(data,self.repo,path)
        with self.assertRaises(ValueError):
            export_html(data,self.repo,self.repo/"usage.html")
