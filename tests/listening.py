"""A chat that runs the bot by listening for it (Grok Build's, Antigravity's), for their tests: the server in this process with
the fake Telegram API from inside.py, the sign-in, the connector's calls, and the very command the chat waits with."""
import json, os, re, signal, subprocess, tempfile, threading, time
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import signin
from inside import MGR, FakeTG, Routine, _post, load_app, wait_for

JSON = {"Content-Type": "application/json"}


class ListeningChat:
    """A bot, and a chat that signs in and listens for it. For a TestCase, with path and platform."""
    platform, path = "grokbuild", "/grok-build"

    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.hook = FakeTG(), Routine()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=tempfile.mkdtemp(),
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", RELAY_DIRECT_ALLOW_HTTP="1",
                   CLOUD_GROKBUILD_HOLD_S="1", CLOUD_GROKBUILD_LATE_S="1")
        os.environ.clear(); os.environ.update(env)
        self.app = app = load_app("cloud_app_grokbuild_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True); app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"
        signin.create_bot(self.base, self.tg, 52, "3001")
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the tenant")
        self.t = app.BOTS["3001"]; self.uid = 100

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def message(self, text):
        self.uid += 1
        upd = {"update_id": self.uid, "message": {"message_id": self.uid, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                                  "from": {"id": 52, "first_name": "Ann"}, "text": text}}
        return _post(f"{self.base}/tg/3001/{self.t.webhook_path}", json.dumps(upd).encode(),
                     {"X-Telegram-Bot-Api-Secret-Token": self.t.webhook_secret, **JSON})[0]

    def sign_in(self, agent="Grok Build", mark="grokbuild-mark.svg", back=None):
        """A sign-in for this connector's address (Grok Build's own, or /mcp, Grok Bot's) -> its access token."""
        client = signin.register(self.base, self.platform, None, *([back] if back else [])); back = back or signin.CALLBACKS[self.platform]
        lg = signin.open_page(self.base, self.platform, client, resource=signin.PUBLIC + self.path, redirect_uri=back)
        self.assertIn(f"Plug the cord into <b>Telegram</b> to connect {agent}.", lg["html"]); self.assertIn(mark, lg["html"])
        signin.say(self.base, self.tg, 52, f"/start login_{lg['nonce']}")
        for verb in ("ok", "go"): signin.tap(self.base, self.tg, 52, f"{verb}:{lg['nonce']}:3001")
        go = signin.poll(self.base, lg)["go"]
        self.assertTrue(go.startswith(back + "?"), go)
        st, tok = signin.trade(self.base, lg, parse_qs(urlsplit(go).query)["code"][0], redirect_uri=back)
        self.assertEqual(st, 200, tok)
        return tok["access_token"]

    def rpc(self, method, params=None):
        raw = _post(self.base + self.path, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                    {"Authorization": f"Bearer {self.tok}", "Accept": "application/json, text/event-stream", **JSON})[2].decode()
        return json.loads(next((l[6:] for l in raw.splitlines() if l.startswith("data: ")), raw))["result"]

    def call(self, tool, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        return r["content"][0]["text"], r.get("isError", False)

    def listen(self, **args):
        """The chat listens -> (the result, the command it waits with, pointed at this test's server)."""
        out = self.call("listen", **{"chat_id": "bc-1234", **args})[0]
        if out.startswith("TELL_FIRST"): out = self.call("listen", **{"chat_id": "bc-1234", **args})[0]
        return out, re.search(r"`(bash -c '.*?')`", out).group(1).replace("https://cloud.test", self.base)

    def wait(self, cmd):
        """The chat's waiting command, run as the chat runs it."""
        p = subprocess.Popen("exec " + cmd, shell=True, stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(self._end, p.pid)
        return p

    @staticmethod
    def _end(group):   # a wait outlives the test's server: it asks again until it gets an answer
        try: os.killpg(group, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass

    def done(self, p): return p.communicate(timeout=15)[0].strip()
