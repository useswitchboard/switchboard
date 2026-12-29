"""A WhatsApp bot on the web server (server/app.py) and what the start hands in. test_selfhosted_whatsapp.py has a whole server on
WhatsApp, test_whatsapp.py what the bot does with messages."""
import json, os, unittest

import setups
from fake_whatsapp import FakeWhatsApp
from inside import Routine, wait_for


class TestWhatsAppBot(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3); self.addCleanup(self.wa.shutdown)
        self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!"}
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

    def test_a_muse_is_only_for_telegram(self):
        """WhatsApp has a Muse of its own built in, so its messages don't offer one."""
        for app, offered in (("telegram", True), ("whatsapp", False)): self.assertEqual("a new Muse chat" in self.app.bot_mod.connect_steps("https://cloud.test", app), offered, app)


if __name__ == "__main__":
    unittest.main()
