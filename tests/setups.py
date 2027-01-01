"""Set-ups that several test files share: a class to put next to unittest.TestCase, which starts the server in setUp and
brings the steps those tests take. OwnBot is the one to use: a server with a key, and one bot. No tests here."""
import io, json, os, shutil, subprocess, sys, tempfile, threading, time
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

from fake_telegram import reply_text
from inside import FakeH, FakeTG, OpenCall, Routine, _mcp, _until, load_app, wait_for

BOT, OWNER = "3001", 50
FRIEND, GROUP = 77, -1009   # someone else, and a group of theirs
GROUP_CHAT = {"id": GROUP, "type": "group", "title": "Team"}
REPLY = {"reply_to_message": {"message_id": 1, "date": 1, "chat": {"id": GROUP}, "from": {"id": 3001, "is_bot": True, "username": "bot3001"}}}   # to the bot, in that group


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


def ucall(base, tok, ua, tool, at="/mcp", **args):
    """A tool call as one ChatGPT client makes it (its User-Agent says Codex or not): (the answer, whether it's an error)."""
    r = _mcp(base, tok, "tools/call", {"name": tool, "arguments": args}, at, ua)["result"]
    return r["content"][0]["text"], r.get("isError", False)


class Accounts:
    """What a start hands the web server, when a test needs none of it: nobody may call, and a bot is Claude's and OWNER's."""
    def caller(self, door, headers): return None
    def refuse(self, h, path, body): h._send(401)
    def look_first(self, h, path, query, body=b""): return False
    def other_address(self, h, path, query, body=b""): return False
    def setup_words(self): return {"CONNECTOR": "<the address>", "CLAUDE_ADD_LINK": "<how to add it>", "MANAGER": "<nobody>", "PROVIDER": "the-connection"}
    def start_bots(self): pass
    def fit_out(self, t): t.agent_fn, t.creator_fn, t.on_ready = lambda: "Claude", lambda: OWNER, lambda t, told: None


class Saving:
    """The files on disk are all there is: nothing to bring back, and nothing more to keep. asked: what it was asked, in order."""
    def __init__(self): self.asked, self.usable = [], True
    def restore(self, folder, name): self.asked.append(("restore", name)); return self.usable
    def save_now(self, name): self.asked.append(("save_now", name))


class WebServer:
    """The web server alone (server/app.py), with no start's code: for what every server does, whoever may call and wherever it's saved."""
    ENV = {}   # more settings for the server

    def setUp(self):
        saved = dict(os.environ); self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        self.tg, d = FakeTG(), tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        env = {k: v for k, v in saved.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_", "MANAGER_", "SWITCHBOARD_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", CLOUD_STATE_DIR=d, CLOUD_PUBLIC_URL="https://cloud.test",
                   RELAY_CA_BUNDLE="/nonexistent", **{"RELAY_SHARE": "0", **self.ENV})
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("web_server"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True)
        self.accounts, self.saving = Accounts(), Saving(); self.app.hand_in(self.accounts, self.saving)
        self.srv = self.app.Server(("127.0.0.1", 0), self.app.WebHandler)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.port = self.srv.server_address[1]; self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.app.HANDED_OVER.set()   # ends any start that's still trying
        bots = list(self.app.BOTS.values())
        # A bot's setup goes on in the background. Cut off by the fake Telegram's end, it logs that while Python exits, and
        # Python then aborts the process although every test passed.
        for th in [t.setup_done for t in bots if getattr(t, "setup_done", None)]: th.join(10); self.assertFalse(th.is_alive(), f"{th.name} still runs")
        for t in bots: t.stop()
        self.srv.shutdown(); self.srv.server_close(); self.tg.shutdown(); self.tg.server_close()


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
    """The self-hosted server (server/selfhosted/), in the test's own process: a key where the hosted one has a sign-in.
    set_up() has the owner, OWNER, claim the bot, BOT, and the agent, AGENT, set itself up as its router."""
    AGENT, ENV, CONFIG, TG = "claude", {}, {}, FakeTG   # CONFIG: what config.json has otherwise

    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.home, self.n = self.TG(), tempfile.mkdtemp(), 100
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "MANAGER_", "SWITCHBOARD_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", SWITCHBOARD_HOME=self.home, RELAY_CA_BUNDLE="/nonexistent",
                   RELAY_SHARE="0", **self.ENV)
        os.environ.clear(); os.environ.update(env)
        own_folder(self.home, self.AGENT, **self.CONFIG)
        self.app = load_app("self_hosted", start="server.selfhosted.start")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.loaded(); self.app.bring_back()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        for t in list(self.app.BOTS.values()): t.stop()
        self.srv.shutdown(); self.tg.shutdown(); os.environ.clear(); os.environ.update(self.saved)
        shutil.rmtree(self.home, ignore_errors=True)

    def loaded(self): """For a test to change the server before it starts the bot: its log, its clock."""

    def mcp(self, method, params=None, ua=None):
        """One MCP request -> its JSON-RPC message."""
        return _mcp(self.base, KEY, method, params, "/mcp/" + KEY, ua)

    def call(self, tool, /, **a): return self.ucall(None, tool, **a)[0]

    def ucall(self, ua, tool, /, **a):
        """A tool call by the app with this User-Agent: (the answer, whether it's an error)."""
        r = self.mcp("tools/call", {"name": tool, "arguments": a}, ua)["result"]
        return r["content"][0]["text"], r.get("isError", False)

    def open(self, tool, /, **a):
        """A tool call that waits (inside.OpenCall)."""
        return OpenCall(self.base, KEY, tool, "/mcp/" + KEY, **a)

    def anew(self):
        """The bot's first start, now that the test changed what it meets. Returns the bot."""
        d = self.app.BOTS[BOT].dir; self.app.stop_bot(BOT); shutil.rmtree(d); self.tg.calls.clear()
        self.app.accounts.start_bots(); return self.app.BOTS[BOT]

    def restart(self):
        """The server's next start, for the bot: a new one, on what the last one kept. Returns it."""
        self.app.stop_bot(BOT); self.app.accounts.start_bots(); return self.app.BOTS[BOT]

    def dm(self, uid, text, **chat):
        """Someone writes to the bot, in a DM or in a group (chat). Returns once the bot is done with it."""
        self.arrives(message={"message_id": self.n + 1, "date": int(time.time()), "text": text,
                              "chat": {"id": uid, "type": "private", **chat}, "from": {"id": uid, "first_name": "U"}})

    def arrives(self, **update):
        """Telegram has an update for the bot, of any kind. Returns once the bot is done with it."""
        self.n += 1; t = self.app.BOTS[BOT]; self.tg.push(BOT, {"update_id": self.n, **update})
        _until(lambda: t.poller._next > self.n, "the bot to take the update")

    def owner_sees(self, *starts):
        """The messages from the bot in its owner's chat as they read now, edits included, that start so."""
        return [p["text"] for _, p in sorted(self.tg.chat(BOT, OWNER).items()) if p.get("text", "").startswith(starts)]

    def set_up(self):
        self.dm(OWNER, "/start claim_" + CLAIM); self.call("router_setup", session_id="session_A")
        t = self.app.BOTS[BOT]
        self.assertEqual(t.owner(), str(OWNER)); self.assertTrue(t.ready())
        return t


class GrokBot(OwnBot):
    """A server of one's own whose bot a Grok Bot answers: its routine is a fake one (inside.Routine)."""
    AGENT, ENV = "grokbot", {"RELAY_DIRECT_ALLOW_HTTP": "1", "RELAY_TIME_SCALE": "0.02"}

    def setUp(self):
        super().setUp(); self.routine = Routine(); self.addCleanup(self.routine.shutdown)
        self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]; self.set_routine()
        self.lines = []; log = self.t._log; self.t._log = lambda *a: (self.lines.append(" ".join(map(str, a))), log(*a))

    def set_routine(self):
        """And its check has come (Grok.check): it's a wake of its own."""
        n = len(self.routine.checks); self.call("webhook_key"); self.assertIn("ok", self.call("set_router_webhook", url=self.routine.url))
        wait_for(lambda: len(self.routine.checks) > n, "the check"); time.sleep(0.05)

    def update(self, text, uid=OWNER, chat=None, **more):
        """One update as Telegram has it: the same one again is the same update."""
        self.n += 1
        return {"update_id": self.n, "message": {"message_id": self.n, "date": int(time.time()), "text": text, "chat": chat or {"id": uid, "type": "private"},
                                                 "from": {"id": uid, "first_name": "U"}, **more}}

    def takes(self, *a, **k): return self.t.take_update(self.update(*a, **k))

    def open(self, chat=OWNER):
        """How many messages the bot counts as waiting for their answer."""
        try:
            with open(f"{self.t.dir}/typing/{chat}") as f: return int(f.read())
        except FileNotFoundError: return 0

    def said(self, chat=OWNER): return [reply_text(m) for m in self.tg.by(BOT, "reply") if str(m["chat_id"]) == str(chat)]
    def notes(self, chat=OWNER): return [m for m in self.said(chat) if "right now, so I can't" in m]
    def got(self, text): return [b for _, b in self.routine.posts if text in b.decode()]
    def woken(self, text): return sum(any(l.startswith("EVENT ") and json.loads(l[6:])["text"] == text for l in json.loads(b)["answer"].splitlines()) for _, b in self.routine.posts)
    def kept(self): return [x["d"]["text"] for x in self.t.grok._load().get("kept", [])]
    def typing(self): return len(self.tg.by(BOT, "sendChatAction")) + len(self.tg.by(BOT, "sendMessageDraft"))
    def works(self): self.routine.status = 200; self.routine.posts.clear()

    def quiet(self):
        """Nothing shows "typing" or "Thinking…" from now on, also when a minute passes."""
        time.sleep(0.2); n = self.typing(); self.t.R.messenger._REFRESHED.clear(); time.sleep(0.6); self.assertEqual(self.typing(), n)


class MuseBot(OwnBot):
    """A bot that a Muse answers, set up: self.t is the bot, self.m its Muse side."""
    AGENT = "muse"

    def setUp(self):
        super().setUp()
        self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]; self.m = self.t.muse
        _until(self.m.active, "the Muse on"); self.m.command("hooks", [])


SB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server", "agents", "muse", "sb.py")   # what a Muse saves as its SB


class OnTheMuse:
    """With MuseBot: the real SB, as it's saved on a Muse. self.d is the bot's request folders there."""
    def setUp(self):
        super().setUp()
        self.home, self.hooks = tempfile.mkdtemp(), tempfile.mkdtemp(); self.sb = os.path.join(self.home, "sb")
        shutil.copy(SB, self.sb); self.d = os.path.join(self.home, "requests", "bot3001")
        self.env = dict({k: v for k, v in os.environ.items() if not k.startswith("SB_")}, SB_HOME=self.home, SB_CLOUD_TOKEN=KEY, RELAY_MUSE_HOOKS=self.hooks, SB_WAIT_LOGIN="0")
        with self.t.R.state.editing("muse.json") as m: m["identity_at"] = 1
        self.run_sb("cloud", self.base); self.run_sb("@bot3001", "hooks")

    def run_sb(self, *args):
        r = subprocess.run([sys.executable, self.sb, *args], capture_output=True, text=True, timeout=60, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr); return r.stdout.strip()
