"""Gemini as a bot's agent: its one Agent chat sets the bot up and loops on next_events in one task. Its calls end after about
60 s, it has no MCP_TOOL_TIMEOUT to report, and a loop that goes on through a disconnect is told to set the bot up again."""
import time, unittest
from unittest import mock

import setups
from inside import wait_for
from setups import BOT, CLAIM, OWNER


class TestGemini(setups.OwnBot, unittest.TestCase):
    AGENT = "gemini"

    def ready(self):
        self.dm(OWNER, "/start claim_" + CLAIM)
        return self.call("router_setup", session_id="gemini")

    def test_it_reads_its_own_guide_only(self):
        init = self.mcp("initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
        self.assertIn("If you are Gemini, asked to set up Switchboard", init)
        for other in ("ChatGPT", "Claude Duet", "WAKER"): self.assertNotIn(other, init)
        tools = {t["name"]: t for t in self.mcp("tools/list")["result"]["tools"]}
        self.assertNotIn("wake_duet", tools)
        guide = tools["next_events"]["description"].split("\n\n", 1)[1]
        for own in ("Setup (Gemini)", "Loop (Gemini)", "call router_setup again as in your setup"): self.assertIn(own, guide)
        for other in ("ChatGPT", "Codex", "Dots", "Claude", "get_session", "run Bash", "send_later", "- CHECK_TIMEOUT"): self.assertNotIn(other, guide)
        self.assertIn("Gemini has one Agent chat, so it runs one bot.", tools["bots"]["description"])
        self.assertNotIn("Claude Code session", tools["bots"]["description"])

    def test_one_chat_runs_the_bot_whatever_id_it_gives(self):
        out = self.ready()
        self.assertEqual(out.split("\n")[0], "RUNNING @bot3001")
        for claudes in ("TITLE", "ENVIRONMENT"): self.assertNotIn("\n" + claudes, out)
        t = self.app.BOTS[BOT]
        self.assertTrue(t.R.router.config_()["session_id"].startswith("gemini:"))
        self.assertTrue(self.call("router_setup", session_id="something else", agent="duet", name="Not Gemini").startswith("ALREADY_RUNNING @bot3001"))
        self.assertEqual((t.agent, t.R.identity.platform()), ("Gemini", "gemini"))
        self.assertIn("https://gemini.google.com/agent", t.R.router.status_text())

    def test_a_wait_ends_before_gemini_cuts_it_and_never_asks_for_a_timeout(self):
        self.ready()
        t, waits = self.app.BOTS[BOT], []
        with mock.patch.object(t, "_next_events", lambda ping, s, *a: waits.append(s) or "NO ACTIONS"):
            for given in ({}, {"wait_s": 270}, {"wait_s": 5}, {"mcp_tool_timeout": "285000"}): self.assertEqual(self.call("next_events", **given), "NO ACTIONS")
        self.assertEqual(waits, [50, 50, 5, 50])

    def test_a_loop_that_went_on_through_a_disconnect_sets_the_bot_up_again(self):
        """Seen on 2026-12-28: signed in again, Gemini listened, while the bot said that its setup isn't done."""
        self.assertEqual(self.call("next_events"), "ROUTER_NOT_SET_UP")   # not set up yet
        self.ready()
        self.app.BOTS[BOT].reconnect()   # its sign-in was made again
        self.assertEqual(self.call("next_events"), "ROUTER_NOT_SET_UP")
        self.assertIn("RUNNING @bot3001", self.call("router_setup", session_id="gemini"))
        self.dm(OWNER, "are you there?")
        self.assertIn("are you there?", self.call("next_events"))

    def test_the_owner_hears_that_it_stopped_and_is_back(self):
        self.ready()
        t = self.app.BOTS[BOT]
        self.call("next_events", wait_s=1)
        said = lambda: [m["text"] for m in self.tg.by(BOT, "sendMessage")]
        t.last_poll = time.time() - t.watch_after() - 1
        t._watchdog_tick()
        self.assertIn("⚠️ Gemini stopped listening, so messages to this bot aren't answered right now.\n\n"
                      "To restart it, open https://gemini.google.com/agent and send: continue", said())
        self.call("next_events", wait_s=1)
        t._watchdog_tick()
        wait_for(lambda: any("Gemini is back and listening again" in x for x in said()), "the good news")


if __name__ == "__main__":
    unittest.main()
