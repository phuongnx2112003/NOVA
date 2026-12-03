"""Opt-in actual Chromium smoke test, no paid models."""
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from nova.browser import run_scenario


@unittest.skipUnless(os.environ.get("NOVA_TEST_BROWSER") == "1", "optional browser smoke test")
class BrowserSmoke(unittest.TestCase):
    def test_local_ui_and_mock(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            site = root / "site"
            site.mkdir()
            (site / "index.html").write_text("""<!doctype html><html><body>
<h1>Products</h1><button id="load">Load</button><p id="status">Ready</p>
<script>document.querySelector('#load').onclick=async()=>{
const response=await fetch('/api/products');
const data=await response.json();
document.querySelector('#status').textContent=data.message;
};</script></body></html>""", encoding="utf-8")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            result = run_scenario({
                "url": f"http://127.0.0.1:{port}",
                "server": [sys.executable, "-m", "http.server", str(port),
                           "--bind", "127.0.0.1", "--directory", str(site)],
                "viewport": [390, 844],
                "steps": [{"op":"visible", "selector":"h1"},
                          {"op":"click", "selector":"#load"},
                          {"op":"text", "selector":"#status", "value":"Unavailable"},
                          {"op":"no_overflow"}, {"op":"image_alt"}],
                "mocks": {"/api/products":{"status":503,"body":{"message":"Unavailable"}}}
            }, root / "artifacts")
            self.assertEqual(result["status"], "PASS")
            self.assertTrue((root / "artifacts/screenshot.png").stat().st_size > 0)
