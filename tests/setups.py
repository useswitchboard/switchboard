"""Set-ups that several test files share: a class to put next to unittest.TestCase, which starts the server in setUp and
brings the steps those tests take. No tests here."""
import io, json, os, shutil, tempfile, threading, time, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

import signin
from fake_whatsapp import FakeWhatsApp
from inside import MGR, FakeH, FakeTG, _mcp, _post, _until, load_app, wait

BOT, OWNER = "3001", 50


class RotatingTG(FakeTG):
    """The fake Telegram, plus tokens that change: current[bot] is the bot's token; any other token of it is refused."""
    def __init__(self):
        self.current, self.seen = {}, []   # seen: (token, method, params)
        super().__init__()
        self.RequestHandlerClass = RotatingH

    def with_token(self, tok, method): return [p for t, m, p in self.seen if t == tok and m == method]


class RotatingH(FakeH):
    def do_POST(self):
        tok, method = self.path.split("/")[1:3]; tok = tok[3:]; bot = tok.split(":")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        srv = self.server
        if bot in srv.current and tok != srv.current[bot]:   # a revoked token
            out = json.dumps({"ok": False, "error_code": 401, "description": "Unauthorized"}).encode()
            self.send_response(401); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
            return
        p = {} if self.headers.get("Content-Type", "").startswith("multipart/") else {k: v[0] for k, v in parse_qs(body.decode()).items()}
        with srv.lock: srv.seen.append((tok, method, p))
        if method == "getManagedBotToken" and p.get("user_id") in srv.current:
            out = json.dumps({"ok": True, "result": srv.current[p["user_id"]]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
            return
        self.rfile = io.BytesIO(body)
        super().do_POST()


CODEX_UA, DOT_UA = "openai-mcp/1.0.0 (Codex)", "openai-mcp/1.0.0"   # a Work chat's MCP client, and Dots'


def ucall(base, tok, ua, tool, **args):
    """A tool call as one ChatGPT client makes it (its User-Agent says Codex or not)."""
    code, _, body = _post(f"{base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": tool, "arguments": args}}).encode(),
                          {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": ua})
    assert code == 200, (code, body)
    text = body.decode()
    r = json.loads(text if text.startswith("{") else [l for l in text.splitlines() if l.startswith("data: ")][-1][6:])["result"]
    return r["content"][0]["text"], r.get("isError", False)


class OneBot:
    """One Telegram bot, BOT: set_up() has it created and signed in by OWNER, claimed, and its router up."""
    ENV = {}   # more settings for the server

    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = RotatingTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", **self.ENV)
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_one_bot"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.n = 100

    def tearDown(self):
        for t in self.app.BOTS.values(): t.stopped = True
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    # ------------------------------------------------------------ helpers
    def managed_bot(self, user): signin.create_bot(self.base, self.tg, user, BOT)

    def to_manager(self, user): return [p["text"] for p in self.tg.by("1000", "sendMessage") if p["chat_id"] == str(user)]

    def login(self, uid):
        """A Claude sign-in by uid that picks the bot. Returns the access token."""
        return signin.sign_in(self.base, self.tg, uid, BOT, pick=True)["access"]

    def call(self, tok, name, **a):
        return _mcp(self.base, tok, "tools/call", {"name": name, "arguments": a})["result"]["content"][0]["text"]

    def dm(self, uid, text, bot=BOT):
        t = self.app.BOTS[bot]; self.n += 1
        _post(f"{self.base}/tg/{bot}/{t.webhook_path}", json.dumps({"update_id": self.n, "message": {
            "message_id": self.n, "date": int(time.time()), "chat": {"id": uid, "type": "private"},
            "from": {"id": uid, "first_name": "U"}, "text": text}}).encode(),
            {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})

    def set_up(self):
        """The bot is created (the new-bot path, as before), signed in, claimed by its owner and its router set up."""
        self.managed_bot(OWNER)
        _until(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        _until(lambda: any("is created" in m for m in self.to_manager(OWNER)))
        tok = self.login(OWNER)
        self.call(tok, "router_setup", session_id="session_A")
        self.dm(OWNER, "/start")   # the owner claims the bot (once it's set up)
        t = self.app.BOTS[BOT]
        self.assertEqual(t.owner(), str(OWNER)); self.assertTrue(t.ready())
        return t, tok


KEY, CLAIM = "made-up-key-for-tests-only-0123456789abcdef", "made-up-claim-code"   # the self-hosted server's


def own_folder(home, agent="claude", mode=0o600, **config):
    """The self-hosted server's folder, as its setup leaves it (server/selfhosted/folder.py). config: what config.json has
    otherwise. Returns what it holds."""
    os.makedirs(home, mode=0o700, exist_ok=True)
    got = {"agent": agent, "token": f"{BOT}:token-of-{BOT}", "key": KEY, "claim": CLAIM, "address": "https://cloud.test", **config}
    path = os.path.join(home, "config.json")
    with open(path, "w") as f: os.chmod(path, mode); json.dump(got, f)
    return got


SEAL = "made-up-sealing-secret-for-tests-0123456789"   # what seals a WhatsApp agent's key in that folder


def own_whatsapp(home, wa_key, agent="claude", **config):
    """The same for a WhatsApp agent, the fake one with this key (fake_whatsapp.py: 777)."""
    from server.storage import keybox
    got = own_folder(home, agent, **{"whatsapp": keybox.seal(wa_key, SEAL), "secret": SEAL, "bot": "wa777", "since": "1", **config})
    got = {k: v for k, v in got.items() if k not in ("token", "claim")}
    with open(os.path.join(home, "config.json"), "w") as f: json.dump(got, f)
    return got


class OwnBot:
    """The self-hosted server (server/selfhosted/), which has a key where OneBot has a sign-in, in the test's own process:
    set_up() has the owner, OWNER, claim the bot, BOT, and the agent, AGENT, set itself up as its router."""
    AGENT, ENV, CONFIG = "claude", {}, {}   # CONFIG: what config.json has otherwise

    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.home, self.n = FakeTG(), tempfile.mkdtemp(), 100
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "MANAGER_", "SWITCHBOARD_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", SWITCHBOARD_HOME=self.home, RELAY_CA_BUNDLE="/nonexistent",
                   RELAY_SHARE="0", **self.ENV)
        os.environ.clear(); os.environ.update(env)
        own_folder(self.home, self.AGENT, **self.CONFIG)
        self.app = load_app("self_hosted", start="server.selfhosted.start")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.bring_back()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        for t in list(self.app.BOTS.values()): t.stop()
        self.srv.shutdown(); self.tg.shutdown(); os.environ.clear(); os.environ.update(self.saved)
        shutil.rmtree(self.home, ignore_errors=True)

    def call(self, name, **a):
        return _mcp(self.base, KEY, "tools/call", {"name": name, "arguments": a}, at="/mcp/" + KEY)["result"]["content"][0]["text"]

    def dm(self, uid, text, **chat):
        """Someone writes to the bot, in a DM or in a group (chat). Returns once the bot is done with it."""
        self.n += 1; t = self.app.BOTS[BOT]
        self.tg.push(BOT, {"update_id": self.n, "message": {"message_id": self.n, "date": int(time.time()), "text": text,
                           "chat": {"id": uid, "type": "private", **chat}, "from": {"id": uid, "first_name": "U"}}})
        _until(lambda: t.poller._next > self.n, "the bot to take the message")

    def set_up(self):
        self.dm(OWNER, "/start claim_" + CLAIM); self.call("router_setup", session_id="session_A")
        t = self.app.BOTS[BOT]
        self.assertEqual(t.owner(), str(OWNER)); self.assertTrue(t.ready())
        return t


class WhatsApp:
    """The server with WhatsApp on: agents whose keys are pasted, signed in with a code and talked to."""
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.wa, self.dir = FakeTG(), FakeWhatsApp(hold=0.5, rate_limits=False), tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=self.dir,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                   WHATSAPP_API_BASE=self.wa.base, CLOUD_KEY_SECRET="test-secret-" + "x" * 32, CLOUD_WA_CONFLICT_RETRY="1", RELAY_TIME_SCALE="0.05",
                   CLOUD_PLUGINS="fake_plugin")   # every WhatsApp test runs with a plugin on: it must change nothing
        import fake_plugin
        for x in (fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS): x.clear()
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_whatsapp")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        for t in list(self.app.BOTS.values()): t.stop()
        self.srv.shutdown(); self.wa.shutdown(); self.tg.shutdown()
        os.environ.clear(); os.environ.update(self.saved)
        shutil.rmtree(self.dir, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    def paste(self, key):
        code, _, body = _post(f"{self.base}/whatsapp/key", json.dumps({"key": key}).encode(), {"Content-Type": "application/json"})
        return code, json.loads(body)

    def status(self, page):
        return json.loads(urllib.request.urlopen(f"{self.base}/whatsapp/poll?page={page}").read())["status"]

    def texts(self, key):
        return [m["text"]["body"] for m in self.wa.sent(key) if m.get("type") == "text"]

    def said(self, key, part):
        return wait(lambda: any(part in t for t in self.texts(key)))

    def sign_in(self, key, platform="claude"):
        """A sign-in approved by sending the page's code to the agent. Returns the access token."""
        return signin.sign_in_whatsapp(self.base, self.wa, key, platform)["access"]

    def tool(self, token, name, **args):
        if name == "next_events": args.setdefault("mcp_tool_timeout", "2400000")   # what the router reports on CHECK_TIMEOUT
        r = _mcp(self.base, token, "tools/call", {"name": name, "arguments": args})
        return "".join(c.get("text", "") for c in r["result"]["content"])

    def connect(self, key):
        code, j = self.paste(key)
        time.sleep(0.3); self.wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(j["page"]) if self.status(j["page"]) != "waiting" else None), "connected")
        return j["page"]
