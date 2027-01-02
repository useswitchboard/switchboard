"""The bot's notes give its owner words to send to their agent, in the agent's own app: "done", "Start Switchboard", "continue".
Some send them to the bot, where they do nothing. It says where to send them, each time, whatever else the message has."""
import json, os, sys, time, unittest

import inside as T
import setups
from fake_whatsapp import FakeWhatsApp
from setups import BOT, CLAIM, OWNER

POINTS = "👉 I can't do that from here. Open "
START = "ChatGPT, go to a chat on Medium or higher (or to Dots), and send:\nStart Switchboard"
DONE = "Claude, go to the chat where you started the setup, and send:\ndone"
DUET = "the Claude app, go to your Claude Duet chat, and send:\n"


def copied(sent):
    """What a tap on the code block of a message copies."""
    (code,) = json.loads(sent["entities"]); units = sent["text"].encode("utf-16-le")
    return units[2 * code["offset"]:2 * (code["offset"] + code["length"])].decode("utf-16-le")


class TestBeforeTheSetup(setups.WebServer, unittest.TestCase):
    ENV = {"RELAY_SHARE": "1"}

    def bot(self, agent, **more):
        def fit_out(t):
            t.agent_fn, t.creator_fn = lambda: agent, lambda: OWNER
            for k, v in more.items(): setattr(t, k, v)
        self.accounts.fit_out = fit_out; self.n = 0
        self.t = self.app.start_telegram_bot(BOT, f"{BOT}:made-up"); self.t.setup_done.join(10); self.t.agent = agent
        self.addCleanup(self.app.stop_bot, BOT); return self.t

    def writes(self, text, who=OWNER):
        """Someone writes to the bot. Returns what it says to that."""
        said = lambda: [str(p.get("text") or p.get("rich_message")) for m in ("sendMessage", "sendRichMessage") for p in self.tg.by(BOT, m) if str(p["chat_id"]) == str(who)]
        self.n += 1; before = len(said())
        self.t.take_update({"update_id": self.n, "message": {"message_id": self.n, "date": 1, "text": text, "chat": {"id": who, "type": "private"}, "from": {"id": who, "first_name": "Bo"}}})
        return said()[before:]

    def test_claude(self):
        self.bot("Claude"); self.assertIn("say:\ndone\n", self.writes("hi")[0]); self.assertEqual(copied(self.tg.by(BOT, "sendMessage")[-1]), "done")
        for text in ("done", "Done!", "I'm done, what now?", "/done done", "restart Switchboard", "please run the set up again", "Switchboardを開始"):
            with self.subTest(text): self.assertEqual(self.writes(text), [] if text[0] == "/" else [POINTS + DONE])   # each time, and right after the note
        self.assertEqual(copied(self.tg.by(BOT, "sendMessage")[-1]), "done")   # one tap copies the word
        for text in ("hello?", "it's abandoned", "I started it"):
            with self.subTest(text): self.assertEqual(self.writes(text), [])   # as before: the last note was just now
        self.t.call_tool("router_setup", {"session_id": "session_A"}, None, "claude"); self.assertEqual(self.writes("done"), [])   # it's set up: the message is the agent's

    def test_chatgpt(self):
        self.bot("ChatGPT")
        for text in ("Start Switchboard", "start", "ok I'll start it"): self.assertEqual(self.writes(text), [POINTS + START])
        self.assertIn("Setup is still in progress", (self.t.noted.update({str(OWNER): 1}), self.writes("hi"))[1][0])

    def test_where_words_are_not_what_it_takes(self):
        for agent, more in (("Grok Bot", {}), ("Muse", {}), ("Grok Build", {}), ("Claude", {"connect_note": "⏳ In your terminal"})):
            with self.subTest(agent): self.assertNotIn(POINTS, self.bot(agent, **more) and self.writes("done")[0]); self.app.stop_bot(BOT)

    def test_only_the_owner_hears_it(self): self.bot("Claude"); self.assertNotIn(POINTS, str(self.writes("done", who=60)))

    def test_while_it_reconnects(self):
        t = self.bot("Claude"); t.call_tool("router_setup", {"session_id": "session_A"}, None, "claude"); t.reconnect()
        self.assertEqual(self.writes("done"), [POINTS + DONE]); before = len(self.tg.by(BOT, "sendMessage"))
        t.call_tool("router_setup", {"session_id": "session_B"}, None, "claude"); self.assertIn("🟢 I'm ready", self.tg.by(BOT, "sendMessage")[before]["text"])


class Stopped(setups.OwnBot):
    def says(self, text):
        said = lambda: [p["text"] for p in self.tg.by(BOT, "sendMessage")]
        before = len(said()); self.dm(OWNER, text); return said()[before:]

    def stops(self, session, **more):
        """The agent, set up, answered; then it's away, and its owner is told."""
        self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]; t.t_router_setup(session, take_over=True, **more)
        self.dm(OWNER, "hello"); self.assertEqual(self.says("continue, resume"), [])   # it listens: the message is the agent's
        t.last_poll = time.time() - 9000; t._watchdog_tick(); self.assertIn("⚠️", self.tg.by(BOT, "sendMessage")[-1]["text"]); return t

    def points(self, t, to):
        for text in ("continue", "please resume", "continue"): self.assertEqual(self.says(text), [POINTS + to])
        self.assertEqual(copied(self.tg.by(BOT, "sendMessage")[-1]), to.split("\n")[-1])   # one tap copies the words
        self.assertEqual(os.listdir(t.R.config.TYP), [])   # nobody is on it
        self.assertEqual(self.says("hello?"), [])
        self.assertIn("please resume", open(t.W.INBOX).read())   # the agent still gets it
        t.last_poll = 0.0; self.assertEqual(self.says("continue"), [POINTS + to])   # a deploy: nothing polled this server yet
        t.last_poll = time.time(); self.assertEqual(self.says("continue"), [])   # it listens again


class TestClaudeStopped(Stopped, unittest.TestCase):
    def test_on_the_web(self): self.points(self.stops("session_A"), "https://claude.ai/code/session_A and send:\nresume")


class TestChatGPTStopped(Stopped, unittest.TestCase):
    AGENT = "chatgpt"
    def test_a_work_chat(self): self.points(self.stops("chatgpt:q7m4xk", agent="work"), "the bot's ChatGPT chat in ChatGPT and send:\ncontinue")
    def test_codex(self):
        t = self.stops("chatgpt:q7m4xk", agent="codex", app="codex"); to = "the bot's Codex thread in ChatGPT and send:\nkeep answering until I tell you to stop"
        self.assertEqual(self.says("keep answering until I tell you to stop"), [POINTS + to])   # sent to the bot by mistake
        self.points(t, to)


class TestDuet(Stopped, unittest.TestCase):
    def test_its_waker(self):
        self.dm(OWNER, "/start claim_" + CLAIM); self.call("router_setup", session_id="duet", agent="duet"); t = self.app.BOTS[BOT]
        T._until(lambda: any("tap Start on the waker card" in p["text"] for p in self.tg.by(BOT, "sendMessage")))
        for text in ("restart Switchboard", "done", "please run the setup again"): self.assertEqual(self.says(text), [POINTS + DUET + "restart Switchboard"])
        self.call("wake_duet", project="chan_D"); T._until(lambda: any(p["text"].startswith("🟢 I'm ready") for p in self.tg.by(BOT, "sendMessage")))
        self.assertEqual(self.says("restart Switchboard"), [])
        t.waker_poll = time.time() - 600; t.watch = {"since": time.time() - 600}   # it ran, and stopped
        self.assertEqual(self.says("restart Switchboard"), [POINTS + DUET + "restart Switchboard"])
        t.waker_poll = time.time(); t.wake_missed = lambda: True   # it runs, and Duet didn't pick up its messages
        self.assertEqual(self.says("check Switchboard"), [POINTS + DUET + "check Switchboard"])


class NoSession:
    """Grok Bot and a Muse take their messages without a session: nothing the owner could send them brings them back, so the bot
    points nowhere, whatever words the message has."""
    WORDS = ("are you done?", "let's start", "what is Switchboard?", "please set up the meeting", "resume", "continue")

    def says(self, text):
        said = lambda: [str(p.get("text") or p.get("rich_message")) for m in ("sendMessage", "sendRichMessage") for p in self.tg.by(BOT, m)]
        before = len(said()); self.dm(OWNER, text); return said()[before:]

    def nowhere(self, t):
        self.assertTrue(t.ready()); self.assertFalse(t.R.router.config_().get("session_id"))
        for text in self.WORDS:
            with self.subTest(text): self.assertIsNone(t.in_its_app(text)); self.assertNotIn(POINTS, str(self.says(text)))


class TestAMuse(NoSession, setups.MuseBot, unittest.TestCase):
    def test_it_points_nowhere(self):
        self.nowhere(self.t)
        with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_told"] = True   # also when its owner heard that it's away
        self.nowhere(self.t)
        self.assertIn("are you done?", self.m.command("take", [])["out"])   # the Muse gets every one of them


class TestGrokBot(NoSession, setups.OwnBot, unittest.TestCase):
    AGENT = "grokbot"

    def test_it_points_nowhere(self):
        self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]
        with t.grok._edit() as g: g["router"] = {"url": "http://127.0.0.1:9/hook"}
        self.nowhere(t)


class TestOnWhatsApp(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3); self.addCleanup(self.wa.shutdown); self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!"}
        super().setUp(); self.accounts.still_theirs = lambda grant, bid: True; self.key = self.wa.agent(777, name="Ann")

    def test_the_same_there(self):
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); t.agent = "Claude"; pointed = lambda: [x for x in map(str, self.wa.sent(self.key)) if "I can't do that from here" in x]
        self.wa.say(self.key, "hi"); T.wait_for(lambda: self.wa.sent(self.key), "the first note"); self.assertEqual(pointed(), [])
        for n in (1, 2): self.wa.say(self.key, "done"); T.wait_for(lambda: len(pointed()) == n, "where to say it"); self.assertIn(DONE.replace("\ndone", r"\n```\ndone\n```"), pointed()[-1])
        t.t_router_setup("session_A", take_over=True); t.last_poll = time.time() - 9000; t._watchdog_tick()
        self.wa.say(self.key, "resume"); T.wait_for(lambda: len(pointed()) == 3, "where to say it"); self.assertIn(r"claude.ai/code/session_A and send:\n```\nresume\n```", pointed()[-1])


if __name__ == "__main__":
    unittest.main()
