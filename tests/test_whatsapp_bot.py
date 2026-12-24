"""A WhatsApp bot on the web server (server/app.py): started with an agent's key, or again with the one it kept, with what the
start hands in. test_whatsapp.py has what the bot does with messages; hosted/test_cloud_whatsapp.py how people connect one."""
import unittest

import setups
from fake_whatsapp import FakeWhatsApp
from inside import _until


class TestWhatsAppBot(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3); self.addCleanup(self.wa.shutdown)
        self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!"}
        super().setUp(); self.key = self.wa.agent(777, name="Ann")

    def answers(self, t, text):
        """The owner writes, and the bot's agent gets it."""
        t.call_tool("router_setup", {"session_id": "session_A"}, None, "claude"); self.wa.say(self.key, text)
        got = []; _until(lambda: got.append(t.call_tool("next_events", {"wait_s": 1, "mcp_tool_timeout": "2400000"}, None, "claude")) or text in got[-1], "the message")

    def test_it_starts_with_a_key_and_again_without_one(self):
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key])
        self.assertIs(self.app.BOTS["wa777"], t); self.assertIs(self.app.start_whatsapp_bot("wa777"), t)
        self.assertEqual((t.agent, t.R.identity.platform()), ("Claude", "claude")); self.assertEqual(t.creator_fn(), setups.OWNER)   # as the start says
        self.assertTrue({"bots", "add_bot"} <= {x["name"] for x in t.tools("claude", "claude")})
        self.answers(t, "hello")
        self.assertEqual(self.saving.asked[0], ("restore", "bot:wa777")); self.saving.asked.clear()
        t.keep_state(); self.assertEqual(self.saving.asked, [("save_now", "bot:wa777")])
        self.app.stop_bot("wa777"); self.assertEqual(self.app.BOTS, {})
        self.answers(self.app.start_whatsapp_bot("wa777"), "hello again")   # the key it kept, sealed

    def test_a_muse_is_only_for_telegram(self):
        """WhatsApp has a Muse of its own built in, so its messages don't offer one."""
        for app, offered in (("telegram", True), ("whatsapp", False)): self.assertEqual("a new Muse chat" in self.app.bot_mod.connect_steps("https://cloud.test", app), offered, app)

    def test_the_agent_that_asked_for_it_names_it_until_the_start_knows(self):
        def fit_out(t): t.agent_fn = lambda: None
        self.accounts.fit_out = fit_out
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key], agent="ChatGPT")
        self.assertEqual((t.agent, t.R.identity.platform()), ("ChatGPT", "chatgpt"))


if __name__ == "__main__":
    unittest.main()
