import json
import tempfile
import unittest
from pathlib import Path
from nova.code_index import build_index, parse, identifier_words
from nova.context import build_context, symbols, impact
from nova.core import git, start, execute


class StructuralIndexTests(unittest.TestCase):
    def test_identifier_splitting(self):
        self.assertEqual(identifier_words("HTTPProductService"), {"http", "product", "service"})
        self.assertEqual(identifier_words("search_products"), {"search", "products"})

    def test_python_ast_and_relative_imports(self):
        index = build_index({
            "src/shop/service.py": "from . import storage\nclass ProductService:\n    async def fetch(self):\n        return storage.load()\n",
            "src/shop/storage.py": "def load():\n    return 1\n",
            "src/shop/controller.py": "import shop.service\n",
        })
        s = index["src/shop/service.py"]
        self.assertEqual(s["parser"], "python-ast")
        self.assertEqual(s["symbols"][0], {"name":"ProductService","kind":"class","line":2,"end_line":4})
        self.assertEqual(s["symbols"][1]["kind"], "async_function")
        self.assertEqual(s["imports"], ["src/shop/storage.py"])
        self.assertEqual(s["imported_by"], ["src/shop/controller.py"])

    def test_nested_relative_imports(self):
        index = build_index({"pkg/sub/a.py": "from .. import common\n",
                             "pkg/common.py": "x = 1\n"})
        self.assertEqual(index["pkg/sub/a.py"]["imports"], ["pkg/common.py"])

    def test_ambiguous_python_module_not_guessed(self):
        index = build_index({"app.py":"import util\n","util.py":"x=1\n","src/util.py":"x=2\n"})
        self.assertEqual(index["app.py"]["imports"], [])

    def test_js_ts_heuristic_and_relative_import(self):
        index = build_index({"src/main.tsx": "import { api } from './api';\nexport function ProductCard() { return null; }\n",
                             "src/api.ts": "export const api = () => 1;\n"})
        self.assertEqual(index["src/main.tsx"]["parser"], "js-ts-heuristic")
        self.assertEqual(index["src/main.tsx"]["imports"], ["src/api.ts"])
        self.assertEqual(index["src/main.tsx"]["symbols"][0]["name"], "ProductCard")
        self.assertEqual(index["src/api.ts"]["symbols"][0]["name"], "api")

    def test_ambiguous_js_extension_not_guessed(self):
        index = build_index({"main.js":"import './util';\n","util.ts":"export const x=1;",
                             "util.js":"export const x=2;"})
        self.assertEqual(index["main.js"]["imports"], [])

    def test_invalid_python_falls_back(self):
        index = build_index({"broken.py":"def broken(:\n","readme.md":"Some docs"})
        self.assertEqual(index["broken.py"]["parser"],"python-parse-failed")
        self.assertEqual(index["broken.py"]["symbols"],[])
        self.assertEqual(index["readme.md"]["parser"],"lexical-only")

    def test_content_cache_reuses_and_invalidates(self):
        parse.cache_clear()
        self.addCleanup(parse.cache_clear)
        parse(".py","def before(): pass\n")
        parse(".py","def before(): pass\n")
        self.assertEqual(parse.cache_info().hits,1)
        result=parse(".py","def after(): pass\n")
        self.assertEqual(parse.cache_info().misses,2)
        self.assertEqual(result[1][0][0],"after")
        self.assertEqual(parse.cache_info().maxsize,128)


class HybridRetrievalTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.repo=self.root/"repo"
        self.repo.mkdir()
        git(self.repo,"init")
        git(self.repo,"config","user.name","NOVA test")
        git(self.repo,"config","user.email","nova@example.invalid")
        self.put("pkg/service.py","from . import storage\n\n" + "# header\n"*12 +
                 "class ProductService:\n    def run(self):\n        return storage.load()\n")
        self.put("pkg/storage.py","def load():\n    return 1\n")
        self.put("pkg/controller.py","from . import service\n")
        self.put("unrelated.py","def anything():\n    return 0\n")
        self.put("credentials.json","ProductService private")
        self.put("pkg/private.py",'api_key = "sk-abcdefghijklmnopqrstuv"\nclass ProductService: pass\n')
        git(self.repo,"add",".")
        git(self.repo,"commit","-m","fixture")

    def put(self,path,text):
        f=self.repo/path
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(text,encoding="utf-8")

    def test_hybrid_rank_symbol_and_one_hop_neighbors(self):
        pack=build_context(self.repo,"Refactor product service",budget=12000)
        self.assertEqual(pack["files"][0]["path"],"pkg/service.py")
        self.assertEqual(pack["files"][0]["symbol"]["name"],"ProductService")
        self.assertIn("15: class ProductService",pack["text"])
        rows={r["path"]:r for r in pack["files"]}
        self.assertEqual(rows["pkg/storage.py"]["reason"],"imports")
        self.assertIn("pkg/controller.py",rows)
        self.assertNotIn("unrelated.py",rows)
        self.assertNotIn("pkg/private.py",rows)
        self.assertIn("Static import relation:",pack["text"])

    def test_symbols_and_impact_no_raw_source(self):
        result=symbols(self.repo,"ProductService")
        self.assertEqual(result["matched"],1)
        self.assertEqual(result["symbols"][0]["path"],"pkg/service.py")
        graph=impact(self.repo,"pkg/service.py")
        self.assertEqual(graph["imports"],["pkg/storage.py"])
        self.assertEqual(graph["imported_by"],["pkg/controller.py"])
        self.assertNotIn("return storage.load()",json.dumps(graph))
        with self.assertRaises(ValueError):
            impact(self.repo,"../outside.py")
        with self.assertRaises(ValueError):
            impact(self.repo,"pkg/private.py")

    def test_modified_content_reparsed_and_untracked_excluded(self):
        self.put("pkg/service.py","class UpdatedService: pass\n")
        self.put("pkg/new.py","class UpdatedService: pass\n")
        result=symbols(self.repo,"UpdatedService")
        self.assertEqual(result["matched"],1)
        self.assertEqual(result["symbols"][0]["path"],"pkg/service.py")
        self.assertEqual(impact(self.repo,"pkg/service.py")["imports"],[])

    def test_compression_and_budget(self):
        pack=build_context(self.repo,"ProductService",budget=90)
        self.assertLessEqual(pack["used_bytes"],90)
        self.assertIn("class ProductService",pack["text"])
        self.assertEqual(pack["used_bytes"],len(pack["text"].encode("utf-8")))
        disabled=build_context(self.repo,"ProductService",budget=0)
        self.assertEqual(disabled["index"]["files"],0)
        self.assertEqual(disabled["text"],"")

    def test_reviewer_still_isolated(self):
        pack=build_context(self.repo,"ProductService",role="reviewer")
        self.assertEqual(pack["scanned_files"],0)
        self.assertEqual(pack["index"]["symbols"],0)
        self.assertEqual(pack["files"],[])

    def test_pipeline_uses_structural_context(self):
        folder=start(self.repo,"Improve ProductService",["Works"],[["git","status"]],
                     home=self.root/"runs")
        calls=[]
        def agent(name,role,prompt,cwd,timeout):
            calls.append((role,prompt))
            if role=="builder":
                p=Path(cwd)/"pkg/service.py"
                p.write_text(p.read_text()+"\n# improved\n")
            if role=="reviewer":
                return json.dumps({"status":"PASS","criteria":[{"id":1,"status":"PASS",
                    "evidence":"pkg/service.py:15"}],"findings":[]})
            return "plan"
        state=execute(folder,agent)
        self.assertEqual(state["phase"],"verified")
        self.assertIn("Static import relation:",calls[0][1])
        self.assertNotIn("Static import relation:",calls[-1][1])
        meta=json.loads((folder/"context-0-planner-claude.json").read_text())
        self.assertGreater(meta["index"]["symbols"],0)
        self.assertNotIn("text",meta)

    def test_cli_symbols_and_impact(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        from nova.__main__ import main
        for command, value, key in (("symbols", "ProductService", "symbols"),
                                    ("impact", "pkg/service.py", "imported_by")):
            out = StringIO()
            with patch("sys.argv", ["nova", command, value, "--repo", str(self.repo)]):
                with redirect_stdout(out):
                    self.assertEqual(main(), 0)
            self.assertTrue(json.loads(out.getvalue())[key])
