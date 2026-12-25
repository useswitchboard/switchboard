"""No real credentials, network services or Telegram clients."""
import base64
import hashlib
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import threading
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from inside import _mcp
from hosted_setups import load_app

ROOT = Path(__file__).resolve().parents[2]
CMD = [sys.executable, "-B", "review/run.py"]


class Review(unittest.TestCase):
    def setUp(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.env = dict(PORT=str(self.port), REVIEW_PASSWORD=secrets.token_urlsafe(32), REVIEW_URL=self.base)

    def test_refuses_production(self):
        for bad in [dict(REVIEW_SNAPSHOT_KEY="x"*40), dict(REVIEW_DATABASE_URL="unused"),
                    dict(REVIEW_DATABASE_URL="postgresql://owner@db.neon.tech/production?sslmode=require",
                         REVIEW_GATEWAY_KEY="a"*40, REVIEW_SNAPSHOT_KEY="b"*40),
                    dict(DATABASE_URL="unused"), dict(CLOUD_STATE_DIR="unused"),
                    dict(REVIEW_URL="https://mcp.useswitchboard.chat"), dict(REVIEW_PASSWORD="")]:
            p = subprocess.run(CMD, cwd=ROOT, env={**self.env, **bad}, capture_output=True, timeout=5)
            self.assertNotEqual(p.returncode, 0)
            self.assertNotIn(b"Traceback", p.stderr)

    def request(self, path, data=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request("GET" if data is None else "POST", path, data, {"Origin": self.base, **headers})
            r = c.getresponse()
            return r.status, r.headers, r.read()
        finally:
            c.close()

    @contextmanager
    def running(self):
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen(CMD, cwd=ROOT, env=self.env, stdout=log, stderr=log)
            try:
                for _ in range(120):
                    if proc.poll() is not None:
                        log.seek(0)
                        self.fail(log.read().decode()[-1000:])
                    try:
                        if self.request("/healthz")[0] == 200:
                            break
                    except OSError:
                        time.sleep(.1)
                yield log
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    def test_header_values_drop_line_breaks(self):
        with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {
                "CLOUD_PUBLIC_URL": "https://cloud.example.org", "CLOUD_STATE_DIR": state}, clear=True):
            app = load_app("header_lines")
        sent = []
        h = app.H.__new__(app.H)
        h.send_response = lambda code: None
        h.send_header = lambda k, v: sent.append((k, v))
        h.end_headers = lambda: None
        h.wfile = type("W", (), {"write": lambda self, b: None})()
        h._send(303, extra={"Location": "/authorize?a=1\r\nSet-Cookie: x=1"})
        self.assertIn(("Location", "/authorize?a=1Set-Cookie: x=1"), sent)

    def test_demo(self):
        with self.running():
            self.exercise()

    def test_review_restart(self):
        # Two separate processes, fresh state directories. Substitute only Neon and the callback challenge.
        script = """
import io, json, sqlite3, sys, urllib.request
sys.path.insert(0, "review")
from server.connector import mcp_events
mcp_events.Events._verify = lambda *args: None
real = urllib.request.urlopen
def request(req, *args, **kwargs):
    if getattr(req, "full_url", "") != "https://fake.neon.tech/sql":
        return real(req, *args, **kwargs)
    payload = json.loads(req.data)
    with sqlite3.connect(sys.argv[1]) as db:
        db.row_factory = sqlite3.Row
        params = {str(n): p for n, p in enumerate(payload["params"], 1)}   # $1 is a named parameter to SQLite: Python 3.14 refuses a list for it
        rows = db.execute(payload["query"].replace("now()", "CURRENT_TIMESTAMP"), params)
        return io.BytesIO(json.dumps({"rows": [dict(r) for r in rows]}).encode())
urllib.request.urlopen = request
import run
run.start()
"""
        key = secrets.token_urlsafe(32)
        self.env.update(REVIEW_GATEWAY_KEY=key, REVIEW_SNAPSHOT_KEY=secrets.token_urlsafe(32),
                        REVIEW_DATABASE_URL="postgresql://review_owner@fake.neon.tech/switchboard_review?sslmode=require")
        with tempfile.TemporaryDirectory() as d, patch.object(sys.modules[__name__], "CMD",
                [sys.executable, "-B", "-c", script, d + "/db"]):
            with self.running():
                login = urlencode(dict(username="reviewer", password=self.env["REVIEW_PASSWORD"]))
                cookie_header = self.request("/", login)[1]["Set-Cookie"]
                self.assertIn("Max-Age=86400", cookie_header)
                cookie = cookie_header.split(";")[0]
                _mcp(self.base, key, "tools/call", dict(name="router_setup", arguments={"session_id":"demo"}))
                sub = dict(name="bot.message", arguments={"bot":"@bot3001"},
                           delivery=dict(mode="webhook", url="https://8.8.8.8/hook",
                                         secret="whsec_" + base64.b64encode(os.urandom(32)).decode()))
                self.assertIn("result", _mcp(self.base, key, "events/subscribe", sub))
            with self.running() as log:
                log.seek(0)
                self.assertIn(b"Review restored live subscriptions: 1", log.read())
                self.assertIn("bot3001", str(_mcp(self.base, key, "tools/call", dict(name="bots", arguments={}))))
                self.assertEqual(self.request("/messages", Cookie=cookie)[0], 200)
                self.assertEqual(self.request("/logout", "", Cookie=cookie)[0], 303)
            with self.running():
                self.assertEqual(self.request("/messages", Cookie=cookie)[0], 401)

    def test_gateway_grant_identity(self):
        from server.hosted.account.demo import Demo
        public, target = "https://gateway.example.org", "https://demo.example.org"
        password, key = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        user = Demo(public, target, password, key).user
        self.assertEqual(user, Demo(public, target, secrets.token_urlsafe(32), key).user)
        self.assertNotEqual(user, Demo(public, target, password, secrets.token_urlsafe(32)).user)
        self.assertNotEqual(user, Demo(public, "https://other.example.org", password, key).user)

    def test_gateway_readiness(self):
        from server.hosted.account.demo import Demo, EXPECTED
        demo = Demo("https://gateway.example.org", "https://demo.example.org",
                    secrets.token_urlsafe(32), secrets.token_urlsafe(32))
        with patch.object(demo, "connection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            def accepts(names, marker):
                tools = [dict(name=name, description=marker) for name in names]
                response.read.return_value = json.dumps(dict(result=dict(tools=tools))).encode()
                return demo.check_tools(5)
            self.assertFalse(accepts(EXPECTED - {"next_events"}, "Telegram simulation."))
            self.assertFalse(accepts(EXPECTED, "Regular bot"))
            self.assertTrue(accepts(EXPECTED, "Telegram simulation."))
            self.assertEqual(connect.return_value.timeout, 5)
            response.status = 503
            self.assertFalse(demo.check_tools(5))

    def test_gateway(self):
        public = "https://gateway.example.org"
        key = self.env["REVIEW_GATEWAY_KEY"] = secrets.token_urlsafe(32)
        with self.running(), tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {
                "CLOUD_PUBLIC_URL": public, "CLOUD_STATE_DIR": state,
                "CLOUD_DEMO_ENABLED": "1", "CLOUD_DEMO_URL": "https://demo.example.org",
                "CLOUD_DEMO_PASSWORD": self.env["REVIEW_PASSWORD"], "CLOUD_DEMO_KEY": key}, clear=True):
            app = load_app("demo_gateway")
            os.makedirs(app.CLOUD_DIR, exist_ok=True)
            app.AUTH.manager_username = "test_manager"
            demo = app.DEMO
            sandbox_port = self.port
            demo.connection = lambda: http.client.HTTPConnection("127.0.0.1", sandbox_port, timeout=12)
            self.assertEqual(self.request("/mcp", "{}", Authorization="Bearer unknown")[0], 401)
            self.assertEqual(self.request("/register", "{}")[0], 404)
            login = urlencode(dict(username="reviewer", password=self.env["REVIEW_PASSWORD"]))
            browser = self.request("/", login)[1]["Set-Cookie"].split(";")[0]
            with app.Server(("127.0.0.1", 0), app.H) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    self.port = server.server_port
                    self.gateway_flow(app, demo, login, public, sandbox_port, browser)
                finally:
                    server.shutdown()

    def gateway_flow(self, app, demo, login, public, sandbox_port, browser):
        gateway = f"http://127.0.0.1:{self.port}"
        cb = "https://chatgpt.com/connector/oauth/sample"
        reg = self.request("/register", json.dumps(dict(redirect_uris=[cb], client_name="ChatGPT")))
        client = json.loads(reg[2])["client_id"]
        verifier = secrets.token_urlsafe(40)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        url = "/authorize?" + urlencode(dict(response_type="code", client_id=client, redirect_uri=cb,
                                            code_challenge=challenge, code_challenge_method="S256", state="sample"))
        alt = "/review" + url
        app.DEMO = None
        self.assertEqual(self.request("/review")[0], 404)
        setup = self.request("/setup.md")[2]
        # Normalize random login values only, then compare the full page.
        def ordinary():
            with patch("secrets.token_urlsafe", return_value="fixed"), patch("secrets.token_hex", return_value="fixed"):
                return self.request(url)[2]
        old = ordinary()
        self.assertIn(b"Telegram", old)
        app.AUTH.whatsapp = True
        with patch("secrets.randbelow", return_value=41):
            both = ordinary()
        app.DEMO = demo
        app.AUTH.logins.clear()
        with patch("secrets.randbelow", return_value=41):
            self.assertEqual(both, ordinary())
        app.AUTH.whatsapp = False
        self.assertEqual(setup, self.request("/setup.md")[2])
        self.assertEqual(old, ordinary())
        for path in ("/setup.md", "/setup", "/test-setup.md"):
            status, headers, raw = self.request(path)
            self.assertEqual(status, 200)
            mime = "text/plain" if path == "/test-setup.md" else "text/markdown"
            self.assertEqual(headers["Content-Type"], mime + "; charset=utf-8")
        for label in "abc":
            self.assertEqual(self.request("/diagnostics/" + label)[0], 404)
        guide = self.request("/test-setup.md")[2].decode()
        for expected in (public + "/review", public + "/mcp", demo.target + "/", "Add custom MCP server",
                         "Switchboard Test", "Telegram simulation.", "/review/authorize", "Connect demo"):
            self.assertIn(expected, guide)
        for invalid in ("{{", "mcp.useswitchboard.chat", "existing plugin", self.env["REVIEW_PASSWORD"]):
            self.assertNotIn(invalid, guide)
        self.assertNotIn(b"Connect demo", self.request(url + "&demo=1")[2])
        self.assertEqual(self.request("/review", login, Origin="https://wrong.example.org")[0], 403)
        self.assertEqual(self.request(alt, "username=reviewer", Origin=public)[0], 403)
        self.assertEqual(self.request(alt.replace("chatgpt.com", "example.org"), login, Origin=public)[0], 400)
        self.assertEqual(self.request(alt.replace("S256", "plain"), login, Origin=public)[0], 400)
        def sign_in():
            status, headers, _ = self.request("/review", login, Origin=public)
            self.assertEqual(status, 303)
            self.assertIn("Secure", headers["Set-Cookie"])
            return headers["Set-Cookie"].split(";")[0]
        # Block the real sandbox probe while the reviewer signs in. Ordinary users
        # never wait for it and concurrent reviewer pages share the same request.
        self.assertEqual(demo.ready_until, 0)
        started, resume = threading.Event(), threading.Event()
        check = demo.check_tools
        def delayed(timeout):
            started.set()
            resume.wait(5)
            return check(timeout)
        with patch.object(demo, "check_tools", side_effect=delayed) as probe:
            try:
                self.assertIn(b'name="password"', self.request("/review")[2])
                self.assertTrue(started.wait(2))
                cookie = sign_in()
                for path, value in (("/review", cookie), (url, cookie), (alt, "")):
                    status, headers, page = self.request(path, Cookie=value)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers["Refresh"], "2")
                    self.assertIn(b"<progress", page)
                    self.assertNotIn(b"Connect demo", page)
                self.assertEqual(self.request(alt, login, Origin=public)[1]["Location"], alt)
                self.assertEqual(ordinary(), old)
                self.assertEqual(probe.call_count, 1)
            finally:
                resume.set()
            self.assertTrue(demo.probing.acquire(timeout=5))
            demo.probing.release()
        self.assertIn(b"Keep this tab open", self.request("/review", Cookie=cookie)[2])
        # A failed click-time recheck must not consume consent or lose OAuth state.
        with patch.object(demo, "connection", side_effect=TimeoutError):
            status, headers, _ = self.request(alt, "", Origin=public, Cookie=cookie)
            self.assertEqual(status, 303)
            self.assertEqual(headers["Location"], alt)
            self.assertNotIn(b"Connect demo", self.request(alt, Cookie=cookie)[2])
            self.assertTrue(demo.probing.acquire(timeout=5))
            demo.probing.release()
            self.assertEqual(self.request(alt, Cookie=cookie)[0], 503)
            self.assertEqual(ordinary(), old)
        demo.retry_after = 0
        demo.warm()
        self.assertTrue(demo.probing.acquire(timeout=5))
        demo.probing.release()
        self.assertIn(b"Connect demo", self.request(url, Cookie=cookie)[2])
        self.assertEqual(self.request("/setup.md", Cookie=cookie)[2], setup)
        demo.sessions[cookie.split("=")[1]] = 0
        self.assertNotIn(b"Connect demo", self.request(url, Cookie=cookie)[2])
        self.assertIn(b'name="password"', self.request(alt)[2])
        for cookie in (sign_in(), ""):
            status, headers, _ = self.request(alt, "" if cookie else login, Origin=public, Cookie=cookie)
            self.assertEqual(status, 303)
            if cookie:
                self.assertEqual(self.request(alt, "", Origin=public, Cookie=cookie)[0], 403)
            q = parse_qs(urlsplit(headers["Location"]).query)
            self.assertEqual(q["state"], ["sample"])
            body = urlencode(dict(grant_type="authorization_code", code=q["code"][0], client_id=client,
                                  redirect_uri=cb, code_verifier=verifier))
            tokens = json.loads(self.request("/token", body)[2])
            self.assertEqual(self.request("/token", body)[0], 400)
            refresh = urlencode(dict(grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client))
            token = json.loads(self.request("/token", refresh)[2])["access_token"]
            self.assertEqual(self.request("/token", refresh)[0], 400)
            self.assertEqual(app.AUTH.grant("Bearer " + token)["bots"], [])
            self.assertIn("bot.message", str(_mcp(gateway, token, "events/list")))
            tools = _mcp(gateway, token, "tools/list")["result"]["tools"]
            self.assertIn("fetch_file", {tool["name"] for tool in tools})
            self.assertTrue(next(tool["description"] for tool in tools if tool["name"] == "router_setup")
                            .startswith("Telegram simulation."))
        # A sign-in ends when the reviewer says so, and the oldest one when there are too many.
        first, second = sign_in(), sign_in()
        signed_in = lambda cookie: b'name="password"' not in self.request("/review", Cookie=cookie)[2]
        self.assertTrue(signed_in(first) and signed_in(second))
        self.assertEqual(self.request("/review/logout", "", Origin=public, Cookie=second)[0], 303)
        self.assertEqual((signed_in(first), signed_in(second)), (True, False))
        for _ in range(32):
            sign_in()
        self.assertFalse(signed_in(first))
        self.passes_calls_on(demo, token)
        regular = app.AUTH._issue(client, "88", "chatgpt", bot="111")["access_token"]
        rpc = json.dumps(dict(method="tools/list", id=1, jsonrpc="2.0"))
        self.assertEqual(self.request("/mcp", rpc, Authorization="Bearer " + regular, Cookie=sign_in())[0], 503)
        self.assertIn("RUNNING", str(_mcp(gateway, token, "tools/call", dict(name="router_setup",
                                                                          arguments={"session_id":"demo"}))))
        gateway_port, self.port = self.port, sandbox_port
        self.assertEqual(self.request("/send", '{"text":"sample request"}', Cookie=browser)[0], 200)
        self.port = gateway_port
        message = _mcp(gateway, token, "tools/call", dict(name="next_events", arguments={"bot":"@bot3001","wait_s":10}))
        self.assertIn("sample request", str(message))
        _mcp(gateway, token, "tools/call", dict(name="send", arguments={"chat":"52","text":"sample answer"}))
        self.port = sandbox_port
        self.assertIn(b"sample answer", self.request("/messages", Cookie=browser)[2])
        self.port = gateway_port
        app.DEMO = None
        self.assertEqual(self.request("/mcp", rpc, Authorization="Bearer " + token)[0], 403)
        app.DEMO = demo
        with patch.object(demo, "connection", side_effect=OSError):
            self.assertEqual(self.request("/mcp", rpc, Authorization="Bearer " + token)[0], 503)

    def passes_calls_on(self, demo, token):
        """The gateway's calls reach the demo as the client made them, and the answers come back the same way. Calls
        that ended leave their place to others."""
        seen = []

        class Upstream(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                seen.append(self.headers)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Mcp-Session-Id", "from-the-demo")
                self.end_headers()
                self.wfile.write(b": ping\n\n")

        client = {"User-Agent": "openai-mcp/1.0.0 (Codex)", "Mcp-Session-Id": "from-the-client", "MCP-Protocol-Version": "2025-06-18"}
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            with patch.object(demo, "connection", lambda: http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=12)):
                for _ in range(10):
                    status, headers, body = self.request("/mcp", "{}", Authorization="Bearer " + token, **client)
                    self.assertEqual((status, body), (200, b": ping\n\n"))
            server.shutdown()
        self.assertEqual({k: seen[0][k] for k in client}, client)
        self.assertEqual({k: headers[k] for k in ("Content-Type", "Cache-Control", "Connection", "Mcp-Session-Id")},
                         {"Content-Type": "text/event-stream", "Cache-Control": "no-store", "Connection": "close",
                          "Mcp-Session-Id": "from-the-demo"})

    def exercise(self):
        login = urlencode(dict(username="reviewer", password=self.env["REVIEW_PASSWORD"]))
        self.assertEqual(self.request("/messages")[0], 401)
        self.assertEqual(self.request("/send", "{}")[0], 401)
        self.assertEqual(self.request("/whatsapp/key", "{}")[0], 404)
        self.assertEqual(self.request("/", login, Origin="https://example.org")[0], 403)
        self.assertEqual(self.request("/", "password=wrong")[0], 403)
        cb = "https://chatgpt.com/connector/oauth/sample"
        _, _, reg = self.request("/register", json.dumps(dict(redirect_uris=[cb], client_name="ChatGPT")))
        client = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        url = "/authorize?" + urlencode(dict(response_type="code", client_id=client, redirect_uri=cb,
                                             code_challenge=challenge, code_challenge_method="S256", state="sample"))
        self.assertEqual(self.request(url.replace("chatgpt.com", "example.org"), login)[0], 400)
        self.assertEqual(self.request(url)[0], 200)
        status, headers, _ = self.request(url, login)
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertIn(b"compose", self.request("/", Cookie=cookie)[2])
        code = parse_qs(urlsplit(headers["Location"]).query)["code"][0]
        body = urlencode(dict(grant_type="authorization_code", code=code, client_id=client,
                              redirect_uri=cb, code_verifier=v))
        _, _, data = self.request("/token", body)
        token = json.loads(data)["access_token"]
        self.assertNotEqual(self.request("/token", body)[0], 200)

        def call(name, **args):
            result = _mcp(self.base, token, "tools/call", dict(name=name, arguments=args))["result"]
            self.assertFalse(result.get("isError"), result["content"][0].get("text", "")[:160])
            return result["content"][0]

        names = {t["name"] for t in _mcp(self.base, token, "tools/list")["result"]["tools"]}
        self.assertNotIn("add_bot", names)
        self.assertIn("error", _mcp(self.base, token, "tools/call", dict(name="add_bot", arguments={})))
        self.assertEqual(self.request("/send", '{"text":"Hi"}', Cookie=cookie)[0], 409)
        self.assertIn("RUNNING", call("router_setup", session_id="review1")["text"])
        self.assertIn("bot3001", call("bots", session_id="review1")["text"])
        self.assertEqual(self.request("/send", '{"text":"bad","file":"!!!"}', Cookie=cookie)[0], 400)
        png = (ROOT / "server/static/chatgpt-avatar.png").read_bytes()
        for text, data, tool in [("Picnic", None, None), ("Shopping", png, "fetch_image"),
                                 ("Menu", b"Soup 4, pasta 9, salad 6", "fetch_file")]:
            payload = dict(text=text)
            if data:
                payload["file"] = base64.b64encode(data).decode()
            self.assertEqual(self.request("/send", json.dumps(payload), Cookie=cookie)[0], 200)
            batch = ""
            for _ in range(6):
                batch = call("next_events", bot="@bot3001", wait_s=2)["text"]
                if text in batch:
                    break
            self.assertIn(text, batch)
            if tool:
                event = json.loads(re.search(r"^EVENT (.+)$", batch, re.M)[1])
                item = call(tool, file_id=event["image_file_id" if tool == "fetch_image" else "file_id"])
                if tool == "fetch_image":
                    self.assertEqual(base64.b64decode(item["data"]), png)
                else:
                    self.assertIn(data.decode(), item["text"])
            call("send", chat="52", text="Answer " + text)
            rows = json.loads(self.request("/messages", Cookie=cookie)[2])["messages"]
            self.assertTrue(any(r["sender"] == "Bot" and "Answer " + text in r["text"] for r in rows))
        self.request("/logout", "", Cookie=cookie)
        self.assertEqual(self.request("/messages", Cookie=cookie)[0], 401)
