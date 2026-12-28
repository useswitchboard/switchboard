"""WhatsApp on the self-hosted server: python3 -m server setup with a WhatsApp agent's key, and python3 -m server on what it wrote,
against a fake WhatsApp. Setup keeps the key sealed. The first message names the owner, each agent that WhatsApp has on the hosted
server answers in it, and nothing says the key or the secret that seals it. Telegram is in test_selfhosted*.py."""
import contextlib, io, json, os, re, shutil, sys, tempfile, time, unittest
from unittest import mock

from fake_whatsapp import FakeWhatsApp
from inside import FakeTG, http, load_app
from outside import EVENT, PUBLIC, ROOT, World, agent, command, guide_names, hear, said, talk, told, until, write
from setups import BOT, KEY, SEAL, own_folder, own_whatsapp

sys.path.insert(0, ROOT)
from server.selfhosted import folder, setup  # noqa: E402
from server.storage import keybox  # noqa: E402

AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "gemini")   # as docs/messaging-apps/whatsapp.md has them
NAME, TOKEN = "wa777", f"{BOT}:made-up-token"
AS = {"codex": "chatgpt", "dot": "dots"}
WHATSAPP, TELEGRAM = "2", "1"


def files(home):
    """Every file in the folder, by its path in it."""
    out = {}
    for d, _, names in os.walk(home):
        for n in names:
            with open(os.path.join(d, n), "rb") as f: out[os.path.relpath(os.path.join(d, n), home)] = f.read().decode("latin-1")
    return out


class Case(unittest.TestCase):
    """Setup and the server on one folder, with the fake Telegram and WhatsApp of a World."""
    def setUp(self):
        self.w = World(); self.addCleanup(self.w.__exit__, None); self.wa, self.home = self.w.wa, self.w.home
        env = mock.patch.dict(os.environ, SWITCHBOARD_HOME=self.home, WHATSAPP_API_BASE=self.wa.base, TELEGRAM_API_BASE=f"http://127.0.0.1:{self.w.tg.server_address[1]}")
        env.start(); self.addCleanup(env.stop); os.environ.pop("PORT", None)
        self.key, self.logs = self.wa.agent(), []

    def run_setup(self, *typed, hi=None):
        """hi: the key whose agent the person writes to when setup asks them to. Returns all it said and asked."""
        out, answers = [], iter(typed)
        def ask(question): out.append(question); return next(answers)
        def secret(question): self.assertRegex(question, "^(Another )?(key|token)|^(Key|Token) "); return ask(question)   # what must not show as it's typed
        def say(text):
            out.append(text)
            if hi and "Now say hi" in text: self.wa.say(hi, "hi")
        setup.main([], ask, secret, say)
        self.assertEqual(list(answers), []); return "\n".join(out)

    def config(self):
        with open(os.path.join(self.home, "config.json")) as f: return json.load(f)

    def start(self):
        """python3 -m server, on the folder as it is. One that's up is stopped first."""
        self.w.start_on_folder(); own = self.config(); self.logs.append(self.w.up.log)
        return {"platform": own["agent"], "access": own["key"], "bot": own["bot"], "key": self.key, "agent": "openai-mcp/1.0.0" if own["agent"] == "dot" else "openai-mcp/1.0.0 (Codex)"}

    def let_in(self, me):
        """The agent sets itself up, as its page and guide say."""
        w, p = self.w, me["platform"]
        if p == "grokbot":
            hook = w.call(me, "webhook_key").split()[1]; self.wa.keys[hook] = self.wa.keys[self.key]; me["key"] = hook   # outside.py has one name for both keys
            w.call(me, "set_router_webhook", url="https://grok.test/automations/webhook/made-up")
        elif p == "grokbuild":
            said(w.call(me, "listen", chat_id="bc-madeup"), "TELL_FIRST")
            me["bell"] = re.search(re.escape(PUBLIC) + r"(/grok-build/bell/[\w-]+)", said(w.call(me, "listen", chat_id="bc-madeup"), "LISTENING " + NAME)).group(1)
        else:
            said(w.call(me, "router_setup", **(dict(session_id="duet", agent="duet") if p == "duet" else dict(session_id="madeup1"))), "RUNNING " + NAME)
            if p in ("chatgpt", "codex", "dot"):
                url = f"https://{'dots' if p == 'dot' else 'chatgpt'}.test/callback"
                w.mcp(me["access"], "events/subscribe", me["agent"], **dict(EVENT, arguments={"bot": NAME}, delivery=dict(EVENT["delivery"], url=url)))
            else: w.call(me, "next_events", mcp_tool_timeout="2400000", wait_s=1)

    def owner(self):
        with open(os.path.join(self.home, "state", "bots", NAME, "access.json")) as f: return json.load(f).get("owner")


class TestSetup(Case):
    def test_what_it_writes(self):
        before = int(time.time()); text = self.run_setup(WHATSAPP, f" {self.key}\n", "1", "", hi=self.key); got = self.config()
        self.assertEqual(set(got), {"agent", "whatsapp", "secret", "bot", "since", "key", "address"}); self.assertEqual(folder.read(), got)
        self.assertEqual((got["agent"], got["bot"], got["address"], keybox.open_(got["whatsapp"], got["secret"])), ("claude", NAME, "", self.key))
        self.assertTrue(before <= int(got["since"]) <= time.time())
        self.assertEqual([os.stat(p).st_mode & 0o777 for p in (self.home, os.path.join(self.home, "config.json"))], [0o700, 0o600])
        self.assertEqual(list(files(self.home)), ["config.json"]); self.assertNotIn(self.key, str(files(self.home)))
        for x in (self.key, got["secret"], got["whatsapp"]): self.assertNotIn(x, text)
        for part in ("say hi to your agent in WhatsApp", "\n1. Start the server", "\n     python3 -m server\n", "your first message makes it yours", "\n2. In a terminal, add the connector", f"http://localhost:8765/mcp/{got['key']}\n", "tells you in WhatsApp when"): self.assertIn(part, text)
        self.assertNotRegex(text, r"claim|t\.me|9  Muse|\n3\. "); self.assertEqual(self.w.tg.calls, [])
        self.assertIn("  8  Gemini", text)   # and no 9: a Muse isn't on WhatsApp

    def test_a_key_that_whatsapp_refuses(self):
        """It says so and asks again, and keeps nothing. A slow person's agent is found when they write."""
        out, asked = [], []
        def secret(question):
            asked.append(question)
            if len(asked) > 4: raise EOFError
            return ("", "made-up-bad-key", "two words", "x" * 600)[len(asked) - 1]
        with self.assertRaisesRegex(folder.Unusable, "Nothing was changed"): setup.main([], lambda q: WHATSAPP, secret, out.append)
        self.assertEqual("\n".join(out).count("WhatsApp doesn't accept that key. Copy it again"), 4); self.assertNotIn("made-up-bad-key", "\n".join(out)); self.assertEqual(files(self.home), {})

    def test_stopped_or_whatsapp_away(self):
        def stop(text):
            if "Waiting for it" in text: raise KeyboardInterrupt
        for there in (False, True):
            had = own_whatsapp(self.home, self.key) if there else {}
            with self.assertRaisesRegex(folder.Unusable, "Nothing was changed"): setup.main([], lambda q: WHATSAPP, lambda q: self.wa.agent(778), stop)
            self.wa.fail_next("POST", "/statuses", 503, 131016)
            with self.assertRaisesRegex(folder.Unusable, "^WhatsApp can't be reached") as e: setup.main([], lambda q: WHATSAPP, lambda q: self.key, lambda t: None)
            self.assertNotIn(self.key, str(e.exception)); self.assertEqual(folder.kept(), had)

    def test_no_message_comes(self):
        """A key that's replaced while setup waits, and a wait that ends."""
        def gone(text):
            if "Waiting for it" in text: self.wa.keys.pop(self.key)
        with self.assertRaisesRegex(folder.Unusable, "^No message came, or WhatsApp stopped accepting the key. Nothing was changed. Run: "): setup.main([], lambda q: WHATSAPP, lambda q: self.key, gone)
        self.wa.keys[self.key] = self.wa.keys[self.wa.agent()]
        with mock.patch.object(setup.onboard, "WAIT_S", 0), self.assertRaisesRegex(folder.Unusable, "^No message came"): self.run_setup(WHATSAPP, self.key)
        self.assertEqual(files(self.home), {})

    def test_again(self):
        """Enter keeps the agent, without another hi. A new key of the same agent is known by what's there already."""
        self.run_setup(WHATSAPP, self.key, "1", PUBLIC, hi=self.key); first = self.config()
        text = self.run_setup("", "", "", ""); self.assertEqual(self.config(), first); self.assertNotIn("Now say hi", text)
        for part in ("Enter keeps WhatsApp", "Enter keeps the agent you have", "Enter keeps Claude Code"): self.assertIn(part, text)
        new = self.wa.rotate(self.key); text = self.run_setup("", new, "2", ""); got = self.config()
        self.assertIn("doesn't accept the key you gave before", text); self.assertEqual((got["bot"], got["key"], got["agent"], folder.whatsapp_key(got)), (NAME, first["key"], "duet", new)); self.assertNotEqual(got["secret"], first["secret"])
        other = self.wa.agent(778); self.run_setup("", other, "3", "", hi=other); got = self.config(); self.assertEqual((got["bot"], got["agent"]), ("wa778", "chatgpt")); self.assertNotEqual(got["key"], first["key"])

    def test_from_one_app_to_the_other(self):
        """The folder holds one bot. What let the server into the last one is gone from it."""
        had = own_folder(self.home, "muse", token=TOKEN); text = self.run_setup(WHATSAPP, self.key, "", "0", "9", "1", "", hi=self.key); got = self.config()
        self.assertIn("Enter keeps Telegram", text); self.assertNotIn("Enter keeps Muse", text); self.assertNotIn(TOKEN, str(files(self.home))); self.assertNotEqual(got["key"], had["key"]); self.assertEqual(got["address"], had["address"])
        self.run_setup(TELEGRAM, TOKEN, "", ""); back = self.config(); self.assertEqual(set(back), {"agent", "token", "claim", "key", "address"}); self.assertEqual((back["agent"], back["key"]), ("claude", got["key"]))
        self.assertNotIn(got["secret"], str(files(self.home))); self.assertNotIn(self.key, str(files(self.home)))


class TestTheFolder(Case):
    def test_what_it_cannot_use(self):
        for wrong, what in (({"whatsapp": "v2.x"}, "whatsapp"), ({"whatsapp": keybox.seal(self.key, "another-secret-of-32-characters!")}, "whatsapp"), ({"whatsapp": "v1.AAAA"}, "whatsapp"),
                            ({"secret": "short"}, "secret"), ({"bot": "777"}, "bot"), ({"since": "soon"}, "since"), ({"agent": "muse"}, "agent"), ({"key": "short"}, "key")):
            with self.subTest(wrong):
                own_whatsapp(self.home, self.key, **wrong)
                with self.assertRaises(folder.Unusable) as e: folder.read()
                self.assertIn(f"config.json: {what} missing or not valid. Run: python3 -m server setup", str(e.exception)); self.assertNotIn(SEAL, str(e.exception))
        own_whatsapp(self.home, self.key, bot="777"); text = self.run_setup("", self.key, "", "", hi=self.key); self.assertIn("Key (it doesn't show", text); self.assertEqual(self.config()["bot"], NAME)

    def test_a_key_replaced_since(self):
        """The start says it in one line, without the key. If WhatsApp can't be reached, it goes on."""
        own = own_whatsapp(self.home, self.key); self.wa.rotate(self.key)
        with self.assertRaises(AssertionError) as e: self.start()
        self.assertIn("WhatsApp doesn't accept the agent's key: it was replaced, or the agent was deleted. Run: python3 -m server setup\n", str(e.exception)); self.w.up = None
        for x in (self.key, own["secret"], own["key"]): self.assertNotIn(x, str(e.exception))
        own_whatsapp(self.home, self.key); self.wa.agent(key=self.key); self.wa.fail_next("POST", "/statuses", 503, 131016); self.start(); self.wa.say(self.key, "hi"); until(lambda: told(self.w, {"bot": NAME, "key": self.key}), "the agent to answer")


class TestARound(Case):
    def nothing_says_a_secret(self, me):
        own = self.config(); w = self.w; seen = ["".join(x) for x in self.logs]
        for path in ("/setup.md", "/setup-muse.md", "/nowhere", "/mcp"): seen.append(str(http(w.up.base + path)))
        w.call(me, "send", chat="1", text="x"); seen += [w.call(me, "send"), w.call(me, "add_bot"), w.call(me, "bots"), json.dumps(w.mcp(me["access"], "tools/list"))]
        for text in seen:
            for x in (self.key, own["secret"], own["whatsapp"]): self.assertNotIn(x, text)
        there = files(self.home)
        for path, text in there.items():
            self.assertNotIn(self.key, text, path)
            if path != "config.json": self.assertNotIn(own["secret"], text, path)
        self.assertEqual(os.stat(os.path.join(self.home, "state", "bots", NAME, "wa_keys.sealed.json")).st_mode & 0o777, 0o600)
        return there

    def test_each_agent(self):
        for n, p in enumerate(AGENTS, 1):
            with self.subTest(p):
                for path in os.listdir(self.home): shutil.rmtree(os.path.join(self.home, path)) if path == "state" else os.remove(os.path.join(self.home, path))
                self.w.posts.clear(); self.key = self.wa.agent()
                self.run_setup(WHATSAPP, self.key, str(n), PUBLIC, hi=self.key); me = self.start(); name = folder.NAMES[p]
                until(lambda: told(self.w, me), "the agent to answer the hi from setup")
                self.assertEqual(told(self.w, me), [f"⏳ Almost there: now connect {name} to me, as the last step in your terminal says. I'll message you here when I'm ready."])
                self.assertEqual(self.owner(), self.wa.keys[self.key].user)   # the first message
                self.let_in(me)
                if p != "duet": until(lambda: any("🟢 I'm ready" in t for t in told(self.w, me)), "the agent to say it's ready")
                talk(self.w, AS.get(p, p), me, "remember the number 7", "7, noted"); bots = self.w.bots(me)
                self.assertIn(f'BOT {{"bot": "{NAME}", "state": "live"', bots); self.nothing_says_a_secret(me)
                hook = me["key"]; me = dict(me, **self.start()); me["key"] = hook   # a restart
                got = talk(self.w, AS.get(p, p), me, "what number?", "7!"); self.assertIn("7, noted", got); self.assertEqual(self.owner(), self.wa.keys[self.key].user)
                self.assertEqual(sum("as the last step in your terminal" in t for t in told(self.w, me)), 1); self.nothing_says_a_secret(me)
                self.assertEqual(self.w.tg.calls, [])

    def test_the_tools_about_bots(self):
        own_whatsapp(self.home, self.key); me = self.start()
        self.assertEqual(json.loads(said(self.w.call(me, "bots"), "BOT ")[4:]), {"bot": NAME, "state": "free", "connected": True})
        self.assertIn(f"ONE_BOT: this server runs one bot, {NAME}.", self.w.call(me, "add_bot")); self.assertEqual(self.w.call(me, "send", bot="@another", chat="1", text="x"), 'NOT_CONNECTED {"bot": "@another"}')
        agent(self.w, KEY, guide_names())   # its tools have the guides on record
        self.assertIn("the WhatsApp agent has no owner yet", "".join(self.w.up.log)); self.assertNotIn("claim", "".join(self.w.up.log))
        self.assertEqual([http(self.w.up.base + p, {})[0] for p in ("/whatsapp", "/whatsapp/key", "/authorize", "/mcp/" + KEY[:-1])], [404] * 4)

    def test_a_second_account(self):
        """WhatsApp lets only the agent's creator write to it, and the server leaves it to WhatsApp, as the hosted one does: the
        first who wrote stays the owner."""
        own_whatsapp(self.home, self.key); me = self.start(); write(self.w, me, "hi"); until(lambda: told(self.w, me), "an answer"); owner = self.owner(); self.let_in(me)
        self.wa.keys[self.key].user = "user:99"; write(self.w, me, "let me in"); hear(self.w, "claude", me, "let me in"); self.assertEqual(self.owner(), owner); self.start(); self.assertEqual(self.owner(), owner)

    def test_another_agent_and_a_new_key(self):
        """Setup names another agent and gets the agent's new key: the last one is let go, the owner stays, and it answers again."""
        self.run_setup(WHATSAPP, self.key, "1", PUBLIC, hi=self.key); me = self.start(); until(lambda: told(self.w, me), "an answer"); self.let_in(me); talk(self.w, "claude", me, "one", "1"); owner = self.owner()
        self.key = self.wa.rotate(self.key); until(lambda: "it was rotated" in "".join(self.w.up.log), "the log to say the key was replaced")
        self.assertIn("Switchboard needs the agent's new key", "".join(self.w.up.log))
        self.run_setup("", self.key, "3", ""); me = self.start(); self.assertIn('"state": "free"', self.w.bots(me)); self.assertEqual(self.owner(), owner)
        self.let_in(me); talk(self.w, "chatgpt", me, "two", "2"); self.assertEqual(sum("one" == t for t in told(self.w, me)), 0)
        me = self.start(); self.assertIn('"state": "live"', self.w.bots(me)); self.nothing_says_a_secret(me)

    def test_a_message_from_before_the_key(self):
        """It isn't answered, as on the hosted server."""
        self.wa.say(self.key, "an old one", ts=time.time() - 60); self.run_setup(WHATSAPP, self.key, "1", PUBLIC); me = self.start()
        write(self.w, me, "hi"); until(lambda: told(self.w, me), "an answer"); self.let_in(me); talk(self.w, "claude", me, "and now", "yes")
        self.assertNotIn("an old one", str(self.wa.sent(self.key))); self.assertNotIn("an old one", self.w.call(me, "next_events", wait_s=1))


class TestReports(unittest.TestCase):
    def test_none_holds_the_key_or_the_secret(self):
        """Nobody listens to them on this server. Someone who did would hear neither."""
        tg, wa, home, saved = FakeTG(), FakeWhatsApp(hold=0.3, rate_limits=False), tempfile.mkdtemp(), dict(os.environ); key = wa.agent()
        def put_back(): os.environ.clear(); os.environ.update(saved); shutil.rmtree(home, ignore_errors=True); tg.shutdown(); wa.shutdown()
        self.addCleanup(put_back); own_whatsapp(home, key)
        os.environ.update(SWITCHBOARD_HOME=home, WHATSAPP_API_BASE=wa.base, TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", RELAY_CA_BUNDLE="/nonexistent", RELAY_TIME_SCALE="0.05")
        heard = []
        class Listener:
            def __getattr__(self, name): return (lambda: True) if name == "enabled" else lambda *a, **k: heard.append((name, a, k))
        with contextlib.redirect_stderr(io.StringIO()) as log:
            app = load_app("self_hosted_whatsapp", start="server.selfhosted.start"); reports = sys.modules["server.reports"]; self.assertEqual(reports._listeners, ())
            reports.listen(Listener()); self.addCleanup(reports.listen); os.makedirs(app.CLOUD_DIR, exist_ok=True); app.bring_back(); t = app.BOTS[NAME]; self.addCleanup(t.stop)
            wa.say(key, "hi"); self.assertTrue(wa.wait_sent(key)); wa.fail_next("POST", "/messages", 400, 131009)
            with self.assertRaises(Exception) as e: t.H.say("777", "x")
            wa.rotate(key); until(lambda: "rejected" in log.getvalue(), "the key to be refused")
        self.assertLessEqual({"inbound", "outbound", "event"}, {name for name, _, _ in heard})
        for x in (key, SEAL): self.assertNotIn(x, repr(heard) + log.getvalue() + str(e.exception))


class TestThePort(Case):
    """$PORT is the one way to choose it, for setup and for the server."""
    def test_setup_and_the_server_say_the_same(self):
        os.environ["PORT"] = "9000"; text = self.run_setup(WHATSAPP, self.key, "1", "", hi=self.key)
        self.assertIn(f"http://localhost:9000/mcp/{self.config()['key']}\n", text); self.assertIn("\n     PORT=9000 python3 -m server\n", text)
        s = self.w.start_on_folder(PORT="9000")
        self.assertIn(":9000: 1 bot(s)", "".join(s.log)); self.assertIn("http://localhost:9000/mcp/<key>", http(s.base + "/setup.md")[2].decode())

    def test_it_is_no_argument(self):
        own_whatsapp(self.home, self.key)
        self.assertEqual(command(self.home, "9000"), (1, "usage: python3 -m server [setup]\nFor another port than 8765, set PORT for both: PORT=9000 python3 -m server\n"))


class TestTheSetupPage(Case):
    def test_each_agent_has_its_own(self):
        """What to do first, and nothing of Telegram, a claim link, a sign-in or the hosted server."""
        for a in AGENTS:
            with self.subTest(a):
                own_whatsapp(self.home, self.key, a); self.start(); page = http(self.w.up.base + "/setup.md")[2].decode()
                self.assertNotRegex(page, r"(?i)telegram|claim|t\.me|sign.?in|signed|manager bot|mybots|useswitchboard|oauth|\{\{|<!--")
                for part in ("with one WhatsApp agent, and want", "Message your agent in WhatsApp.", "their first message makes them its owner", "tell them to say hi to it again", "arrives from WhatsApp", "the WhatsApp agent's API key", f"`{PUBLIC}/mcp/<key>`", f"is set up for {folder.NAMES[a]}."): self.assertIn(part, page)
                for x in (self.key, SEAL, KEY): self.assertNotIn(x, page)


if __name__ == "__main__": unittest.main()
