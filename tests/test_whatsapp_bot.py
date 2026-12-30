"""A WhatsApp bot on the web server (server/app.py) and what the start hands in. test_selfhosted_whatsapp.py has a whole server on
WhatsApp, test_whatsapp.py what the bot does with messages."""
import itertools, json, os, types, unittest

import setups
from fake_whatsapp import FakeWhatsApp
from inside import Routine, wait_for


class TestWhatsAppBot(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3, rate_limits=False); self.addCleanup(self.wa.shutdown)
        self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!", "RELAY_TIME_SCALE": "0.05"}   # the 60 s rate windows take 3 s
        super().setUp(); self.key = self.wa.agent(777, name="Ann")

    def test_it_gets_what_every_bot_of_this_server_gets(self):
        """What the start hands in, and who made it: the start says that too, and names its agent."""
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); self.assertIs(self.app.start_whatsapp_bot("wa777"), t)
        self.assertEqual((t.agent, t.R.identity.platform(), t.creator_fn()), ("Claude", "claude", setups.OWNER)); self.assertTrue({"bots", "add_bot"} <= {x["name"] for x in t.tools("claude", "claude")})
        self.saving.asked.clear(); t.keep_state(); self.assertEqual(self.saving.asked, [("save_now", "bot:wa777")])

    def test_its_tools_are_not_named_for_telegram(self):
        """One list serves the bots of every messaging app, so its titles name none, and nor does what a tool is for."""
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key])
        for platform in ("claude", "chatgpt", "grokbot", "grokbuild"):
            for x in t.tools(platform):
                with self.subTest(platform, tool=x["name"]):
                    self.assertNotRegex(x["title"] + x["annotations"]["title"], "Telegram|WhatsApp")
                    if x["name"] in ("send", "wake_duet", "set_router_webhook") or platform.startswith("grok") and x["name"] in ("bots", "add_bot"):
                        self.assertNotRegex(x["description"], "Telegram|WhatsApp")
        self.assertNotIn("Telegram", self.app.grokbot.INSTRUCTIONS)

    def test_a_message_that_grok_bot_refuses(self):
        """It's kept, its owner is told what to do, and it goes out once the routine takes messages (as on Telegram: test_grokbot_refused.py)."""
        os.environ["RELAY_DIRECT_ALLOW_HTTP"] = "1"; routine = Routine(); self.addCleanup(routine.shutdown)
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); t.set_agent("Grok Bot"); t.grok.t_webhook_key(); t.grok.t_set_router_webhook(routine.url)
        self.wa.say(self.key, "hello"); wait_for(lambda: routine.posts, "the first wake"); routine.status = 400; routine.posts.clear()
        said = lambda: [m for m in map(json.dumps, self.wa.sent(self.key)) if "take new messages" in m]
        self.wa.say(self.key, "refused one"); wait_for(said, "the note"); self.assertTrue(t.away_note()); self.assertEqual(len(said()), 1)
        routine.status = 200; routine.posts.clear(); self.wa.say(self.key, "next one"); woken = lambda text: [b for _, b in routine.posts if text in b.decode()]
        wait_for(lambda: woken("refused one") and woken("next one"), "both"); wait_for(lambda: not t.grok.kept.waiting, "nothing left"); self.assertIsNone(t.away_note())

    def test_one_reply_answers_all_the_agent_was_handed(self):
        """As on Telegram: typing stops, for an agent that takes its messages in batches and for a Grok Bot's own conversation."""
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); router = Routine(); self.addCleanup(router.shutdown); ids = itertools.count(1)
        def says(*texts):   # as a poll brings them, without its wait
            for x in texts:
                self.wa.keys[self.key].inbound.add(f"wamid.t{(n := next(ids))}"); t.H.handle_change(t.Wa.key_id(self.key), "777", {"messages": [{"id": f"wamid.t{n}", "from": self.wa.keys[self.key].user, "type": "text", "text": {"body": x}}]})
        def left(text): t.Wa.send("777", text); return t.R.replies._pending("777")
        def earlier(): P.HANDED["777"] = [x - 25 for x in P.HANDED["777"]]
        t.R.router.setup("session_A"); says("hi"); t._take_batch(); left("Hi!")
        says("one", "two"); self.assertEqual(t.R.replies._pending("777"), 2); t._take_batch(); self.assertEqual(left("both"), 0)
        says("three", "four"); t._take_batch(); says("five"); self.assertEqual(left("three and four"), 2)   # five waits in the inbox
        t._take_batch(); self.assertEqual(left("five"), 0)
        says("six", "seven"); t._take_batch()
        with t.H.COMING_IN: self.assertEqual(left("six"), 1)   # one is just coming in
        self.assertEqual(left("seven"), 0)
        t.agent = "Grok Bot"; P = t.grok.P; P.OWN, P.WEBHOOK, P.SECRET = True, router.url, "k"; t.R.events.set_emit(P.deliver)
        says("eight", "nine"); earlier(); self.assertEqual(left("both"), 0)
        says("ten", "eleven"); earlier(); says("twelve"); self.assertEqual(left("ten and eleven"), 1); self.assertEqual(left("twelve"), 0)

    def test_a_message_the_agent_did_not_take_is_said_as_undelivered(self):
        """As on Telegram: nothing says that it reached the agent."""
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); said = []; E = t.R.events
        self.app.reports.listen(types.SimpleNamespace(bot_event=lambda R, kind, d: said.append((kind, d.get("chat_id"), d.get("error"))))); self.addCleanup(self.app.reports.listen)
        def down(d, u): raise E.DeliveryError("down")
        t.R.router.setup("session_A"); E.set_emit(down); self.wa.keys[self.key].inbound.add("wamid.t1")
        t.H.handle_change(t.Wa.key_id(self.key), "777", {"messages": [{"id": "wamid.t1", "from": self.wa.keys[self.key].user, "type": "text", "text": {"body": "hi"}}]})
        self.assertEqual(said, [("undelivered", 777, "down")])

    def test_a_choice_answered_twice_is_one_answer(self):
        """As on Telegram (test_telegram_taps.py). What they write after it is a message."""
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); got = []; t.R.router.setup("session_A"); t.R.events.set_emit(lambda d, u: got.append(d["text"]))
        t.Wa.set_choices("777", ["✅ Approve", "❌ Deny"], True)
        for i, x in enumerate(("yes", "yes", "2")):
            self.wa.keys[self.key].inbound.add(f"wamid.t{i}"); t.H.handle_change(t.Wa.key_id(self.key), "777", {"messages": [{"id": f"wamid.t{i}", "from": self.wa.keys[self.key].user, "type": "text", "text": {"body": x}}]})
        self.assertEqual(got, ["[approval] ✅ Approve", "yes", "2"])

    def test_a_muse_is_only_for_telegram(self):
        """WhatsApp has a Muse of its own built in, so its messages don't offer one."""
        for app, offered in (("telegram", True), ("whatsapp", False)): self.assertEqual("a new Muse chat" in self.app.bot_mod.connect_steps("https://cloud.test", app), offered, app)


if __name__ == "__main__":
    unittest.main()
