"""Optional single-account demo. No production grant, cookie or client credentials go to the simulator."""
import hmac
import html
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit

EXPECTED = {"router_setup", "bots", "next_events", "fetch_image", "fetch_file", "send", "progress", "skip"}
CALLBACK = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]+")
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
           "X-Robots-Tag": "noindex", "Content-Security-Policy":
           "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"}
LOGIN = """<label>Username<input name="username" autocomplete="username" required></label>
<label>Password<input name="password" type="password" autocomplete="current-password" required></label>"""
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Switchboard · Telegram simulation</title>
<style>body{font:16px/1.5 system-ui;background:#eff4f3;color:#173d38;margin:8vh auto;max-width:29rem;padding:1rem}
main{padding:1.6rem;background:white;border-radius:16px} input,button{display:block;font:inherit;padding:.65rem;
border:1px solid #abbdb9;border-radius:.5rem;box-sizing:border-box;width:100%;margin:.3rem 0 1rem}
button{background:#006959;color:white;cursor:pointer}a{color:#006959}</style>
<main><h1>Switchboard demo</h1><p>This account uses a simulated Telegram chat. Use sample data only.</p>"""


def configured(public):
    if os.environ.get("CLOUD_DEMO_ENABLED") != "1":
        return None
    try:
        return Demo(public, os.environ["CLOUD_DEMO_URL"].rstrip("/"),
                    os.environ["CLOUD_DEMO_PASSWORD"], os.environ["CLOUD_DEMO_KEY"])
    except (KeyError, ValueError):
        # Incorrect demo settings must never prevent the regular service from starting.
        return None


class Demo:
    def __init__(self, public, target, password, key):
        if (not re.fullmatch(r"https://[a-z0-9.-]+", target) or target == public
                or not public.startswith("https://") or len(password) < 24
                or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", key) or key == password):
            raise ValueError("Invalid demo settings")
        self.public, self.target = public, target
        self.password, self.key = password.encode(), key
        # Bind grants to the gateway key and simulator origin. The password only authenticates sign-in.
        self.user = "demo-" + hmac.digest(key.encode(), b"review-user:" + target.encode(), "sha256").hex()[:24]
        self.sessions = {}
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(8)
        self.probing = threading.Lock()
        self.ready_until = self.retry_after = 0
        self.cookie = "__Host-sb-demo"
        self.clear = f"{self.cookie}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Lax"

    def check_tools(self, timeout):
        # A health page can respond before the simulated bot has restored its tools.
        upstream = self.connection()
        try:
            upstream.timeout = timeout
            upstream.request("POST", "/mcp", body=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                             headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
            response = upstream.getresponse()
            if response.status != 200:
                return False
            tools = json.loads(response.read(512 * 1024))["result"]["tools"]
            descriptions = {tool["name"]: tool["description"] for tool in tools}
            return (descriptions.keys() == EXPECTED and
                    descriptions["router_setup"].startswith("Telegram simulation."))
        finally:
            upstream.close()

    def probe(self, timeout, cooldown=5):
        # Caller holds the single probe slot. Never hold the session lock during network I/O.
        ready = False
        try:
            ready = self.check_tools(timeout)
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
            pass
        finally:
            self.ready_until = time.monotonic() + 30 if ready else 0
            self.retry_after = 0 if ready else time.monotonic() + cooldown
            self.probing.release()
        return ready

    def warm(self):
        now = time.monotonic()
        if now < self.ready_until:
            return True
        if now >= self.retry_after and self.probing.acquire(False):
            threading.Thread(target=self.probe, args=(90,), daemon=True).start()
        return False

    def preparing(self, h):
        if time.monotonic() < self.retry_after:
            return self.page(h, "<p>The demo is unavailable. Wait five seconds and reload this page to retry.</p>", 503)
        # Reload only GET pages. Preserve the OAuth query without embedding it in the refresh header.
        return self.page(h, '<p role="status">Preparing your demo environment…</p>'
                         '<progress aria-label="Preparing demo"></progress><p>This page will update automatically.</p>',
                         Refresh="2")

    def session(self, h):
        for part in h.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == self.cookie and self.sessions.get(value, 0) > time.monotonic():
                return value
        return None

    @staticmethod
    def page(h, content, status=200, **headers):
        h._send(status, (PAGE + content + "</main></html>").encode(), "text/html; charset=utf-8",
                {**PRIVATE, **headers})

    def get(self, h, path, query):
        if path == "/test-setup.md":
            guide = Path(__file__).with_name("test-setup.md").read_text(encoding="utf-8")
            text = guide.replace("{{PUBLIC}}", self.public).replace("{{CHAT}}", self.target)
            return h._send(200, text.encode(), "text/plain; charset=utf-8", PRIVATE)
        if path == "/review":
            ready = self.warm()
            if not self.session(h):
                return self.page(h, '<form method="post" action="/review">' + LOGIN + '<button>Sign in</button></form>')
            if not ready:
                return self.preparing(h)
            return self.page(h, f"""<p>Keep this tab open. In ChatGPT, connect Switchboard and choose
                <b>Connect demo</b> within ten minutes.</p>
                <p>If the normal sign-in opens, you can sign in at <code>{self.public}/review</code>
                in another tab of that browser, then reload the original sign-in window.</p>
                <p>If cookies are unavailable, change only <code>/authorize</code> to
                <code>/review/authorize</code> in that window's address bar. Keep everything after
                the question mark unchanged. Sign in there and confirm. Never share that address.</p>
                <p>After setup, <a href="{self.target}/" rel="noreferrer">open the simulated chat</a>
                and use the same demo credentials.</p>
                <form method="post" action="/review/logout"><button>End demo sign-in</button></form>""")
        if path in ("/authorize", "/review/authorize"):
            session = self.session(h)
            if path == "/authorize" and not session:
                return False
            if not self.allowed(query):
                if path == "/authorize":
                    return False
                return self.page(h, "<p>Start a new connection from ChatGPT.</p>", 400)
            if not self.warm():
                return self.preparing(h)
            action = html.escape("/review/authorize?" + query, quote=True)
            fields = LOGIN if not session else ""
            return self.page(h, f"""<p>Connect the shared demo account to ChatGPT at chatgpt.com?
                ChatGPT can read and reply to this simulated conversation.</p>
                <form method="post" action="{action}">{fields}<button>Connect demo</button></form>
                <form method="post" action="/review/logout?{html.escape(query, quote=True)}">
                <button>Use regular sign-in</button></form>""")
        return False

    @staticmethod
    def allowed(query):
        if not query.isascii() or len(query) > 8192:
            return False
        q = parse_qs(query, keep_blank_values=True)
        return (all(len(v) == 1 for v in q.values()) and
                q.get("response_type") == ["code"] and q.get("code_challenge_method") == ["S256"] and
                re.fullmatch(r"[a-zA-Z0-9_-]{43}", q.get("code_challenge", [""])[0]) is not None and
                CALLBACK.fullmatch(q.get("redirect_uri", [""])[0]) is not None)

    def post(self, h, auth, path, query, body):
        if h.headers.get("Origin") != self.public or len(body) > 4096:
            return h._send(403)
        session = self.session(h)
        if path == "/review/logout":
            with self.lock:
                self.sessions.pop(session, None)
            dest = "/authorize?" + query if query and self.allowed(query) and query.isascii() else "/review"
            return h._send(303, extra={**PRIVATE, "Location": dest, "Set-Cookie": self.clear})
        if not session:
            f = parse_qs(body.decode("utf-8", "replace"))
            if f.get("username") != ["reviewer"] or not secrets.compare_digest(
                    f.get("password", [""])[0].encode(), self.password):
                return self.page(h, "<p>Sign-in failed. Go back and try again.</p>", 403)
        if path == "/review":
            token = secrets.token_urlsafe(32)
            with self.lock:
                if len(self.sessions) >= 32:
                    self.sessions.pop(next(iter(self.sessions)))
                self.sessions[token] = time.monotonic() + 600
            cookie = f"{self.cookie}={token}; Max-Age=600; Path=/; Secure; HttpOnly; SameSite=Lax"
            return h._send(303, extra={**PRIVATE, "Location": "/review", "Set-Cookie": cookie})
        if not self.allowed(query):
            return h._send(400)
        # A consent tab may have been idle long enough for the sandbox to sleep again.
        # Redirect to GET on failure so a slow wake gets a full background check.
        # Never replay credentials or issue a code without fresh confirmation.
        if not self.probing.acquire(False) or not self.probe(5, cooldown=0):
            return h._send(303, extra={**PRIVATE, "Location": "/review/authorize?" + query})
        if session:
            with self.lock:
                if self.sessions.pop(session, 0) <= time.monotonic():
                    return h._send(403)
        code, kind, dest = auth.authorize(query, demo_user=self.user)
        if code != 302 or kind != "location":
            return self.page(h, "<p>Start a new connection from ChatGPT.</p>", 400)
        return h._send(303, extra={**PRIVATE, "Location": dest, "Set-Cookie": self.clear})

    def proxy(self, h, grant, body):
        if grant["user"] != self.user or grant["bots"]:
            return h._send(401)
        if not self.slots.acquire(False):
            return h._send(503)
        upstream = None
        started = False
        try:
            # A fresh connection to a fixed host. No redirects, cookies, or user-supplied destinations.
            upstream = self.connection()
            headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"}
            for name in ("User-Agent", "Mcp-Session-Id", "MCP-Protocol-Version"):
                if h.headers.get(name):
                    headers[name] = h.headers[name]
            upstream.request("POST", "/mcp", body=body, headers=headers)
            r = upstream.getresponse()
            if r.status not in (200, 202):
                return h._send(503)
            ctype = r.getheader("Content-Type", "application/json")
            if ctype.split(";")[0] not in ("application/json", "text/event-stream"):
                return h._send(502)
            h.close_connection = True
            started = True
            h.send_response(r.status)
            h.send_header("Content-Type", ctype)
            h.send_header("Cache-Control", "no-store")
            h.send_header("Connection", "close")
            if r.getheader("Mcp-Session-Id"):
                h.send_header("Mcp-Session-Id", r.getheader("Mcp-Session-Id"))
            h.end_headers()
            while chunk := r.read1(65536):
                h.wfile.write(chunk)
                h.wfile.flush()
        except (OSError, http.client.HTTPException):
            if not started:
                h._send(503)
        finally:
            if upstream:
                upstream.close()
            self.slots.release()

    def connection(self):
        return http.client.HTTPSConnection(urlsplit(self.target).hostname, timeout=130)
