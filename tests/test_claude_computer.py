"""Claude Code on its owner's own computer: it's asked for first, and it's watched as something that sleeps every night."""
import json, pathlib, threading, time, types, unittest

import setups
from setups import BOT, OWNER

from server.agents.claude import computer

SID = "0a1b2c3d-1111-2222-3333-444455556666"
HERE = {"session_id": SID, "on_computer": True}
SETUP = pathlib.Path(computer.__file__).with_name("SETUP.md")


class TestClaudeOnAComputer(setups.OwnBot, unittest.TestCase):
    def says(self, *words):
        return [p["text"] for p in self.tg.by(BOT, "sendMessage") if any(w in p["text"] for w in words)]

    def sid(self): return self.app.BOTS[BOT].R.router.config_().get("session_id")

    def gone(self):
        t = self.app.BOTS[BOT]; t.last_poll = time.time() - 3600; t.watch = {"since": 0}; t._watchdog_tick()

    def test_its_person_says_yes_first(self):
        self.dm(OWNER, "/start claim_" + setups.CLAIM)
        for sid in (SID, SID.upper(), "local_" + SID):   # what a session there has, also from the desktop app's own get_session
            out = self.call("router_setup", session_id=sid)
            self.assertTrue(out.startswith("ON_COMPUTER"), out); self.assertIn(computer.ASK, out)
            self.assertTrue(self.call("router_setup", session_id=sid, on_computer=False).startswith("ON_COMPUTER"))
        self.assertIsNone(self.sid())
        self.assertIn(computer.ALLOW, out)
        self.assertIn(computer.ASK, SETUP.read_text())   # the setup page asks the same
        for line in SETUP.read_text().splitlines():   # and says how to answer the permission prompt before the tool that brings it
            if '"on_computer": true' in line: self.assertLess(line.index(computer.ALLOW), line.index('"on_computer": true'))
        self.assertEqual(SETUP.read_text().count(computer.ALLOW), 2)
        out = self.call("router_setup", **HERE); self.assertNotIn(computer.ALLOW, out)
        self.assertTrue(out.startswith("RUNNING @")); self.assertIn("\nCOMPUTER ", out); self.assertIn("\nAPP telegram", out)
        self.assertNotIn("\nTITLE", out); self.assertNotIn("\nENVIRONMENT", out)
        self.assertEqual(self.sid(), computer.SESSION + SID)
        out = self.call("router_setup", session_id=SID)   # again, after it lost track: not asked twice, no steps twice
        self.assertTrue(out.startswith("ALREADY_RUNNING @"), out); self.assertNotIn("COMPUTER", out)
        self.assertIn('"state": "this"', self.call("bots", session_id=SID))

    def test_the_desktop_app_is_reloaded(self):
        """/reload-plugins does nothing there for a connector that was added in the browser (seen 2026-12-27)."""
        app, rest = SETUP.read_text().split("`claude-desktop`, the desktop app:", 1)[1].split("Anything else:", 1)
        self.assertIn("Cmd+R", app); self.assertNotIn("/reload-plugins", app); self.assertIn("/reload-plugins", rest)

    def test_a_cloud_session_is_as_before(self):
        self.dm(OWNER, "/start claim_" + setups.CLAIM)
        for sid in ("session_A", "cse_01abc"):
            out = self.call("router_setup", session_id=sid, take_over=True)
            self.assertTrue(out.startswith("RUNNING @")); self.assertIn("\nTITLE", out); self.assertIn("\nENVIRONMENT", out); self.assertEqual(self.sid(), sid)
        self.gone(); told = self.says("stopped listening")[-1]
        self.assertIn("https://claude.ai/code/cse_01abc", told)
        self.assertIn("asking for permission, allow it", told); self.assertIn("choose Auto", told)   # a prompt there stops the loop, and only the owner sees it
        self.assertTrue(told.endswith("send:\nresume"), told)

    def test_a_word_of_its_own(self):
        """A session that can't read its id makes one up, and says where it runs."""
        self.dm(OWNER, "/start claim_" + setups.CLAIM)
        self.assertTrue(self.call("router_setup", session_id="k7f3qz", on_computer="true").startswith("RUNNING @"))
        self.assertEqual(self.sid(), computer.SESSION + "k7f3qz")

    def test_it_answers_and_says_where_it_runs(self):
        self.dm(OWNER, "/start claim_" + setups.CLAIM); self.call("router_setup", **HERE)
        self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT"))
        self.dm(OWNER, "hello"); self.assertIn("hello", self.call("next_events", wait_s=2, mcp_tool_timeout="2400000"))
        self.call("send", chat=str(OWNER), text="hi there"); self.assertTrue(self.says("hi there"))
        self.dm(OWNER, "/status"); self.call("next_events", wait_s=1)
        said = self.says("**Sessions**", "Sessions") or [json.dumps(self.tg.calls)]
        self.assertIn("on your computer", said[-1]); self.assertNotIn("claude.ai/code", said[-1])
        out = self.call("router_setup", session_id="session_B")   # another session: the person decides
        self.assertTrue(out.startswith("LIVE_ELSEWHERE")); self.assertIn("a Claude Code session on your computer", out)

    def test_the_desktop_app_ends_calls_after_3_minutes(self):
        """Seen 2026-12-27: it reported 2400000, so every quiet wait of 270 s ended in an error after 180 s, one after the other."""
        self.dm(OWNER, "/start claim_" + setups.CLAIM); out = self.call("router_setup", **HERE); t = self.app.BOTS[BOT]
        self.assertIn('claude-desktop, this is the desktop app: change no setting', out); self.assertIn('report "180000"', out)
        self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT"))
        self.assertEqual(self.call("next_events", wait_s=1, mcp_tool_timeout="180000"), "NO ACTIONS")
        self.assertEqual(t.wait_limit(), 165); self.assertEqual(t.open_call, (0.0, None))
        with t.R.state.editing("client_timeout.json") as x: x["at"] -= 3600
        self.assertFalse(t.needs_timeout_check())   # that limit never grows
        for after, limit in ((181, 165), (62, 50)):   # its next call comes before we notice that the last one was cut
            t.set_client_timeout("2400000"); t.open_call = (time.time() - after, computer.SESSION + SID)
            self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS"); self.assertEqual(t.wait_limit(), limit)
        t.set_client_timeout("2400000"); t.call_was_cut(190); self.assertEqual(t.wait_limit(), 165)   # noticed by us first
        t.call_was_cut(62); self.assertEqual(t.wait_limit(), 50)
        self.call("router_setup", session_id="session_B", take_over=True)   # a cloud session has a limit of its own
        self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT"))
        self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"); self.assertEqual(t.wait_limit(), 270)
        t.open_call = (time.time() - 181, "session_B"); self.call("next_events", wait_s=1); self.assertEqual(t.wait_limit(), 270)   # the cloud is as before

    def test_a_terminal_waits_no_longer_than_the_app(self):
        """Seen 2026-12-28, twice: a terminal's first wait of 270 s lost its connection, and Claude Code noticed up to 46 s later."""
        self.dm(OWNER, "/start claim_" + setups.CLAIM); self.call("router_setup", **HERE); t = self.app.BOTS[BOT]
        self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT"))
        asked = []; real = t._next_events
        t._next_events = lambda ping, wait_s, *a, **k: (asked.append(wait_s), real(ping, 1))[1]
        self.call("next_events", mcp_tool_timeout="2400000"); self.call("next_events", wait_s=270)
        self.assertEqual(asked, [165, 165]); self.assertFalse(t.needs_timeout_check())

    def test_where_it_runs(self):
        """The log and the reports say where Claude Code runs once, when a new bot is first set up."""
        said, ask = [], '"runs_in": "<the first word it printed>"'
        self.app.reports.listen(types.SimpleNamespace(runs_in=lambda *a: said.append(a))); self.addCleanup(self.app.reports.listen)
        self.dm(OWNER, "/start claim_" + setups.CLAIM); t = self.app.BOTS[BOT]
        self.assertIn(ask, self.call("router_setup", **HERE)); self.assertEqual(said, [])
        self.assertTrue(self.call("next_events", wait_s=1, runs_in="cli").startswith("CHECK_TIMEOUT"))   # taken from this call too
        once = [(str(OWNER), BOT, "Claude", "terminal")]; self.assertEqual(said, once)
        self.call("next_events", wait_s=1, mcp_tool_timeout="2400000", runs_in="cli")
        self.call("router_setup", session_id="session_B", take_over=True); self.call("next_events", wait_s=1)   # another session, or app
        out = self.call("router_setup", take_over=True, **HERE); self.assertIn("COMPUTER", out); self.assertNotIn(ask, out)
        self.call("next_events", wait_s=1, runs_in="claude-desktop"); self.assertEqual(said, once)
        t._let_go(); t.set_agent("Claude"); self.call("router_setup", session_id="session_C"); self.call("next_events", wait_s=1)   # disconnected, and signed in anew
        self.assertEqual([s[-1] for s in said], ["terminal", "cloud"])
        for word, place in (("claude-desktop", "desktop"), ("claude-vscode", "claude-vscode"), ("A b/<c>" * 20, ("abc" * 20)[:40]), ("", "computer")):
            self.assertEqual(computer.place(computer.SESSION + SID, word), place)

    def test_a_bot_from_before_says_nothing(self):
        """One that was set up before this server never had the mark, so nothing is reported for it."""
        said = []; self.app.reports.listen(types.SimpleNamespace(runs_in=lambda *a: said.append(a))); self.addCleanup(self.app.reports.listen)
        self.dm(OWNER, "/start claim_" + setups.CLAIM); self.call("router_setup", **HERE); st = self.app.BOTS[BOT].R.state
        with st.editing(st.ROUTER) as r: r.pop("say_where")
        self.call("next_events", wait_s=1, runs_in="cli"); self.assertEqual(said, [])

    def test_a_move_ends_the_old_session_s_wait(self):
        """Seen 2026-12-28: the desktop app's session waited on after the move, so its limit became the terminal's."""
        self.dm(OWNER, "/start claim_" + setups.CLAIM); self.call("router_setup", **HERE); t = self.app.BOTS[BOT]
        self.call("next_events", wait_s=1, mcp_tool_timeout="180000"); box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call("next_events", wait_s=20))); th.start()
        end = time.time() + 5
        while not t.open_call[0] and time.time() < end: time.sleep(0.02)
        t.open_call = (time.time() - 100, t.open_call[1])   # it has waited for a while
        self.call("router_setup", session_id=SID.replace("0a1b", "9f8e"), on_computer=True, take_over=True)
        self.assertEqual(t.open_call, (0.0, None)); th.join(4)
        self.assertTrue(box.get("out", "").startswith("MOVED "), box)
        self.dm(OWNER, "hello"); self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT"))   # the new one's own limit
        self.assertIn("hello", self.call("next_events", wait_s=2, mcp_tool_timeout="60000")); self.assertEqual(t.wait_limit(), 50)

    def test_the_computer_sleeps(self):
        """Its owner hears of it only once messages wait, once, with a new message at most every 6 hours, and that one says when it's back."""
        self.dm(OWNER, "/start claim_" + setups.CLAIM); self.call("router_setup", **HERE); t = self.app.BOTS[BOT]
        alerts = lambda: self.says("It runs on your computer", "stopped listening")
        self.call("next_events", wait_s=1, mcp_tool_timeout="2400000")
        self.gone(); self.assertEqual(alerts(), [])
        self.dm(OWNER, "anyone?"); self.gone(); self.gone()
        self.assertEqual(len(alerts()), 1); self.assertIn("Claude Code isn't answering", alerts()[0])
        self.assertIn("anyone?", self.call("next_events", wait_s=2)); t._watchdog_tick(); self.assertEqual(len(alerts()), 1)
        t._watchdog_tick(); self.assertEqual((self.owner_sees("⚠️ Messages"), len(self.owner_sees("🟢 I was"))), ([], 1)); self.call("send", chat=str(OWNER), text="hi")
        self.dm(OWNER, "and now?"); self.gone(); self.assertEqual(len(alerts()), 1)   # within 6 hours
        self.call("next_events", wait_s=2); t._watchdog_tick()
        with t.R.state.editing(t.R.state.ROUTER) as r: r["computer_alerted"] = 0
        self.dm(OWNER, "next day"); self.gone(); self.assertEqual(len(alerts()), 2)


if __name__ == "__main__": unittest.main()
