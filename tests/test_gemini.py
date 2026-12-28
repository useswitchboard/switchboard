"""Gemini as a bot's agent: its one Agent chat sets the bot up and loops on next_events in one task. Its calls end after about
60 s, it has no MCP_TOOL_TIMEOUT to report, and a loop that goes on after a new sign-in is told to set the bot up again."""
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
        with mock.patch.object(t, "_next_events", lambda ping, s, *a, **k: waits.append(s) or "NO ACTIONS"):
            for given in ({}, {"wait_s": 270}, {"wait_s": 5}, {"mcp_tool_timeout": "285000"}): self.assertEqual(self.call("next_events", **given), "NO ACTIONS")
        self.assertEqual(waits, [50, 50, 5, 50])

    def test_a_loop_that_goes_on_after_a_new_sign_in_sets_the_bot_up_again(self):
        """Seen on 2026-12-28: signed in again, Gemini listened, while the bot said that its setup isn't done."""
        self.assertEqual(self.call("next_events"), "ROUTER_NOT_SET_UP")   # not set up yet
        self.ready()
        self.app.BOTS[BOT].reconnect()   # its sign-in was made again
        self.assertEqual(self.call("next_events"), "ROUTER_NOT_SET_UP")
        self.assertIn("RUNNING @bot3001", self.call("router_setup", session_id="gemini"))
        self.dm(OWNER, "are you there?")
        self.assertIn("are you there?", self.call("next_events"))

    def calls_until_the_limit(self, n=3):
        """From now on a task has n calls, and this one has made them all."""
        p = mock.patch("server.bot.GEMINI_CALLS", n); p.start(); self.addCleanup(p.stop)
        while self.app.BOTS[BOT].task_calls < n - 1: self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")

    def test_a_task_near_geminis_limit_ends_with_a_report_that_starts_the_next(self):
        """Seen on 2026-12-28: after about 116 calls Gemini ended the task ("the maximum number of tool calls for a single turn"), and
        its Agent chat asked the person to write "continue"."""
        self.ready()
        self.calls_until_the_limit()
        out = self.call("next_events")
        self.assertTrue(out.startswith("TASK_LIMIT: "))
        self.assertIn('start a new task now, without asking them: call Switchboard\'s next_events with {\\"bot\\": \\"@bot3001\\"}', out)
        self.assertNotIn("<bot>", out)
        self.dm(OWNER, "between two tasks")   # it waits for the new task, which has all its calls
        self.assertIn("between two tasks", self.call("next_events"))
        self.assertEqual(self.app.BOTS[BOT].task_calls, 1)
        self.assertEqual(self.app.BOTS[BOT].task_ended, 0)

    def test_a_message_is_answered_before_the_task_ends(self):
        self.ready()
        self.calls_until_the_limit()
        self.dm(OWNER, "one more thing")
        self.assertIn("one more thing", self.call("next_events"))
        self.call("send", chat=str(OWNER), text="done")
        self.assertTrue(self.call("next_events").startswith("TASK_LIMIT: "))

    def test_a_new_task_after_a_stop_has_all_its_calls(self):
        self.ready()
        t = self.app.BOTS[BOT]
        self.calls_until_the_limit()
        t.task_seen = time.time() - 3600   # Gemini ended the task by itself, and the owner sent "continue" an hour later
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")
        self.calls_until_the_limit()
        self.call("router_setup", session_id="gemini")
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")

    def test_a_message_the_last_call_took_along_is_handed_over_again(self):
        """Gemini can end the task on the very call that brought a message: the next task gets it too."""
        self.ready()
        self.dm(OWNER, "nobody read this")
        self.assertIn("nobody read this", self.call("next_events"))
        again = self.call("next_events")   # the next task: no call came about the message
        self.assertIn("nobody read this", again)
        self.assertIn("AGAIN: ", again)

    def test_the_guide_says_when_a_new_task_starts(self):
        guide = {t["name"]: t for t in self.mcp("tools/list")["result"]["tools"]}["next_events"]["description"]
        for part in ("When next_events returns TASK_LIMIT, finish the task", "because it hit the maximum number of tool calls, start a new one at once",
                     "Finish this one, and don't start another."): self.assertIn(part, guide)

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
