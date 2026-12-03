"""Optional Playwright scenario runner; local test servers only."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

OPS = {"click", "fill", "visible", "text", "no_overflow", "image_alt"}
MAX_STEPS = 30


def validate_scenario(s):
    if not isinstance(s, dict) or set(s) - {"url", "server", "steps", "viewport", "mocks"}:
        raise ValueError("invalid browser scenario fields")
    url = s.get("url")
    if not isinstance(url, str):
        raise ValueError("browser url required")
    u = urlsplit(url)
    if (u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost") or
            not u.port or u.username or u.password):
        raise ValueError("browser URL must be HTTP loopback with explicit port")
    server = s.get("server")
    if not isinstance(server, list) or not server or any(not isinstance(x, str) or not x for x in server):
        raise ValueError("browser server must be a trusted argv array")
    steps = s.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError("browser steps must contain 1..30 entries")
    assertions = 0
    for step in steps:
        if not isinstance(step, dict) or set(step) - {"op", "selector", "value"} or step.get("op") not in OPS:
            raise ValueError("invalid browser step")
        op = step["op"]
        if op in ("click", "fill", "visible", "text") and (
            not isinstance(step.get("selector"), str) or not step["selector"]):
            raise ValueError("selector required")
        if op in ("fill", "text") and not isinstance(step.get("value"), str):
            raise ValueError("string value required")
        assertions += op in ("visible", "text", "no_overflow", "image_alt")
    if not assertions:
        raise ValueError("browser scenario needs at least one assertion")
    viewport = s.get("viewport", [1280, 720])
    if not isinstance(viewport, list) or len(viewport) != 2 or any(type(x) is not int or not 240 <= x <= 2560 for x in viewport):
        raise ValueError("viewport must be [width,height] in 240..2560")
    mocks = s.get("mocks", {})
    if not isinstance(mocks, dict) or len(mocks) > 20:
        raise ValueError("mocks must be an object of at most 20 same-origin paths")
    for path, response in mocks.items():
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
            raise ValueError("mock path must be a local absolute URL path")
        if not isinstance(response, dict) or set(response) - {"status", "body"} or "body" not in response:
            raise ValueError("mock must specify body and optional status")
        status = response.get("status", 200)
        if type(status) is not int or not 200 <= status <= 599:
            raise ValueError("invalid mock status")
        if len(json.dumps(response["body"])) > 64000:
            raise ValueError("mock response too large")
    return s


def listening(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def run_scenario(s, output):
    validate_scenario(s)
    from playwright.sync_api import sync_playwright, expect
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    u = urlsplit(s["url"])
    if listening(u.hostname, u.port):
        raise RuntimeError("test port already in use; refusing unrelated server")
    # User-approved command, run from the candidate worktree.
    with (output / "server.log").open("wb") as log:
        server = subprocess.Popen(s["server"], stdout=log, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, shell=False)
        try:
            deadline = time.monotonic() + 30
            while not listening(u.hostname, u.port):
                if server.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("test server did not become ready")
                time.sleep(0.2)
            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    w, h = s.get("viewport", [1280, 720])
                    ctx = browser.new_context(viewport={"width": w, "height": h},
                                              service_workers="block", accept_downloads=False)
                    origin = (u.scheme, u.hostname, u.port)
                    def route_request(route):
                        dest = urlsplit(route.request.url)
                        if (dest.scheme, dest.hostname, dest.port) != origin:
                            route.abort()
                            return
                        mock = s.get("mocks", {}).get(dest.path)
                        if mock is not None:
                            route.fulfill(status=mock.get("status", 200),
                                          content_type="application/json",
                                          body=json.dumps(mock["body"]))
                        else:
                            route.continue_()
                    ctx.route("**/*", route_request)
                    page = ctx.new_page()
                    page.set_default_timeout(5000)
                    page_errors = []
                    page.on("pageerror", lambda _: page_errors.append(True))
                    response = page.goto(s["url"], wait_until="domcontentloaded", timeout=10000)
                    if response is None or not response.ok:
                        raise RuntimeError("navigation did not return successful HTTP status")
                    try:
                        for step in s["steps"]:
                            op = step["op"]
                            if op in ("click", "fill", "visible", "text"):
                                loc = page.locator(step["selector"])
                                if op == "click":
                                    loc.click()
                                elif op == "fill":
                                    loc.fill(step["value"])
                                elif op == "visible":
                                    expect(loc).to_be_visible(timeout=5000)
                                else:
                                    expect(loc).to_have_text(step["value"], timeout=5000)
                            elif op == "no_overflow":
                                if not page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"):
                                    raise AssertionError("horizontal viewport overflow")
                            elif op == "image_alt":
                                if page.locator("img:not([alt])").count():
                                    raise AssertionError("image missing alt attribute")
                        if page_errors:
                            raise AssertionError("uncaught page JavaScript error")
                    finally:
                        page.screenshot(path=str(output / "screenshot.png"), timeout=5000)
                finally:
                    browser.close()
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
    return {"status": "PASS", "assertions": sum(x["op"] not in ("click", "fill") for x in s["steps"]),
            "screenshot": "screenshot.png"}


def main():
    # Called by controller using stdin; no user-provided shell expressions.
    try:
        result = run_scenario(json.load(sys.stdin), sys.argv[1])
        print(json.dumps(result))
        return 0
    except Exception as exc:
        # Do not emit arbitrary browser content or filled values to agent logs.
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
