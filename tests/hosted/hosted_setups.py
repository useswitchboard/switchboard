"""Set-ups for the hosted server, as setups.py has them for the server with a key: a class to put next to unittest.TestCase,
which starts server/hosted/start.py in setUp and signs people in. And the database it saves to. No tests here."""
import base64, json, os, shutil, tempfile, threading, time, urllib.request, zlib
from http.server import ThreadingHTTPServer

import inside, signin
from fake_whatsapp import FakeWhatsApp
from inside import FakeTG, _mcp, _post, _until, wait
from setups import BOT, OWNER, RotatingTG
from signin import MGR


def load_app(name):
    """The hosted server, freshly imported (inside.load_app)."""
    return inside.load_app(name, "server.hosted.start")


class FakeDB:
    """The snapshots table, as server/hosted/persist.py queries it."""
    def __init__(self): self.rows = {}; self.writes = []; self.table = False

    def sql(self, query, params=()):
        q = " ".join(query.split())
        if q.startswith("CREATE TABLE IF NOT EXISTS snapshots"): self.table = True; return {}
        if not self.table: raise OSError(f"no snapshots table yet: {q}")   # as a new database answers
        if q.startswith("SELECT id FROM snapshots"): return {"rows": [{"id": k} for k in self.rows if k.startswith(params[0][:-1])]}
        if q.startswith("SELECT data FROM snapshots"): return {"rows": [{"data": self.rows[params[0]]}] if params[0] in self.rows else []}
        if q.startswith("INSERT INTO snapshots"): self.rows[params[0]] = params[1]; self.writes.append(params[0]); return {}
        if q.startswith("DELETE FROM snapshots"): self.rows.pop(params[0], None); return {}
        raise AssertionError(f"unexpected query {q}")

    def attach(self, app):
        """From now on a running server saves here."""
        self.table, app.persist.DB, app.persist._sql = True, "postgresql://made-up@db.fake/db", self.sql; return self

    def files(self, key, persist=None):
        """What's saved for key, {file: base64}. persist: opens a sealed row."""
        row = self.rows[key]
        return json.loads(zlib.decompress(persist.keybox.open_bytes(row, persist.PURPOSE) if row.startswith("v1.") else base64.b64decode(row)))

    def has_all(self, app, *keys):
        """Whether the database has every file of these ("cloud", "bot:<id>") as it is now: a crash would lose nothing."""
        return all(k in self.rows and self.files(k, app.persist) == app.persist._files(app.CLOUD_DIR if k == "cloud" else app._bot_dir(k[4:])) for k in keys)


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
