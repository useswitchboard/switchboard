"""The bot's owner hears when nobody listens, and when somebody does again: once per outage, not after a restart, and never of
a session that was replaced."""
import os, time, unittest

import setups
from setups import BOT, OWNER


class TestWatchdog(setups.OwnBot, unittest.TestCase):
    def bot_says(self):
        return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER)]

    def set_up_day_one(self):
        """A new bot and its session (session_A), chatting; then the session dies."""
        t = self.set_up(); self.dm(OWNER, "hello")
        self.assertIn("ANSWER", self.call("next_events", wait_s=2, mcp_tool_timeout="2400000"))
        self.assertEqual(self.bot_says().count("🟢 I'm ready. Claude is listening: say hi!"), 1)
        return t

    def test_restart_is_not_back(self):
        t = self.set_up_day_one()
        t.last_poll = time.time() - 3600; t._watchdog_tick()
        self.assertTrue(self.bot_says()[-1].startswith("⚠️"))
        t.last_poll = 0.0; t.watch = {"since": time.time()}   # a deploy: nothing has polled this server yet
        t._watchdog_tick()
        self.assertFalse(self.bot_says()[-1].startswith("✅"), self.bot_says()[-1])
        t.last_poll = time.time(); t._watchdog_tick()           # the router really polls
        self.assertEqual(self.bot_says()[-1], "✅ Your Claude agent is back and listening again.")

    def test_each_outage_is_told(self):
        """Once per outage, not once per session: back, then down again, the owner hears it again."""
        t = self.set_up_day_one()
        def alerts(): return ["down" if m.startswith("⚠️") else "back" for m in self.bot_says() if m.startswith(("⚠️", "✅"))]
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down"])   # one outage: told once
        t.last_poll = time.time(); t._watchdog_tick()
        self.assertEqual(alerts()[-1], "back"); t._watchdog_tick(); self.assertEqual(alerts(), ["down", "back"])   # told once too
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down", "back", "down"])   # the same session down again: told again

    def test_told_down_and_replaced_there_is_no_back(self):
        """The router that stopped never comes back: another one took over. The new one isn't down before its first poll
        either, however long the server has been up."""
        t = self.set_up_day_one()
        def gone(): t.last_poll = time.time() - 3600; t.watch = {"since": time.time() - 3600}; t._watchdog_tick()
        gone(); before = self.bot_says(); self.assertTrue(before[-1].startswith("⚠️"))
        self.call("router_setup", session_id="session_B"); t._watchdog_tick()
        self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"); t._watchdog_tick()
        self.assertFalse([m for m in self.bot_says()[len(before):] if m.startswith(("⚠️", "✅"))])

    def test_the_bot_stops_typing_once_nobody_listens(self):
        """Nothing works on the message any more, so the chat doesn't go on showing that something does."""
        t = self.set_up_day_one(); typing = lambda: os.listdir(t.R.config.TYP)
        self.dm(OWNER, "one more"); self.assertEqual(typing(), [str(OWNER)])
        t.last_poll = time.time() - 3600; t._watchdog_tick(); self.assertEqual(typing(), [])

    def test_failed_alert_is_not_retried(self):
        t = self.set_up_day_one()
        tries = []
        def fail(text): tries.append(text); raise RuntimeError("WhatsApp 400: Invalid or missing Authorization Bearer token")
        t._owner_alert = fail
        t.last_poll = time.time() - 3600
        t._watchdog_tick(); t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(len(tries), 1)


if __name__ == "__main__":
    unittest.main()
