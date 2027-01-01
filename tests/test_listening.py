"""An agent listening for its bot's messages. A call that waits stays open, costs nothing and
ends when a newer one opens; Claude Duet is woken once per batch; what came with a message holds back the answer to it; and
when nobody listens, the bot's owner hears so. The server's clock is the test's, so nobody waits for real."""
import json, os, sys, threading, unittest

import inside as T
import setups
from fake_telegram import reply_text
from setups import BOT, CLAIM, OWNER


class TestListening(setups.OwnBot, unittest.TestCase):
    def loaded(self):
        self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(str(x) for x in a))
        self.clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30)   # the watchdog looks every 30 s

    def says(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER)]
    def said(self, start, n=1): T._until(lambda: sum(m.startswith(start) for m in self.says()) == n, f"{start!r}, {n} times")

    def still_there(self, wait):
        """Every 16 s an open call says it's still there: an app gives up on one that's silent for long."""
        said = wait.pings
        def again(): self.clock.ahead += 16; return wait.pings > said
        self.assertTrue(T.wait(again, step=1.1), "the call didn't say it's still there")   # it looks at the clock every second

    def claude(self):
        """The bot and its Claude session, which waits for long."""
        t = self.set_up(); self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"); return t

    def duet(self):
        """The bot, set up by Claude Duet; its waker hasn't started."""
        self.dm(OWNER, "/start claim_" + CLAIM)
        self.assertTrue(self.call("router_setup", session_id="duet", agent="duet").startswith("RUNNING")); return self.app.BOTS[BOT]

    # ------------------------------------------------------------ the calls that wait
    def test_a_call_that_waits_stays_open_and_costs_nothing(self):
        self.claude(); wait = self.open("next_events")
        self.assertEqual([wait.headers[k] for k in ("Content-Type", "Cache-Control", "Connection")], ["text/event-stream", "no-store", "close"])
        self.waits(wait, "NO ACTIONS")
        self.assertTrue(self.call("router_setup", session_id="duet", agent="duet", take_over=True).startswith("RUNNING")); self.call("wake_duet", project="chan_D")
        self.waits(self.open("wake_duet", mcp_tool_timeout="2400000"), "NO WAKE")

    def waits(self, call, end):
        T._until(lambda: call.pings == 1, "the call to say it's there, at once"); self.assertLess(T.busy(), 0.3)
        self.still_there(call); self.clock.ahead += 300; self.assertTrue(call.text().startswith(end), call.answer)

    def test_a_call_the_app_cut_makes_the_next_ones_short(self):
        """Claude Code ends a call at its own time limit: once it did, the waits are short until it says how long it allows."""
        self.claude(); wait = self.open("next_events"); T._until(lambda: wait.pings); wait.cut()
        def noticed(): self.clock.ahead += 4; return any("next_events was cut after" in l for l in self.logs)   # when it says it's still there
        T._until(noticed, "the server to notice")
        self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT"))

    # ------------------------------------------------------------ messages on a call that was dead
    def test_what_a_sleeping_computer_never_got_is_handed_over_again(self):
        """Seen 2026-12-28: a Mac went to sleep, and the message sent a minute later went out on its dead call. When it woke, one
        more call came and was dropped before the app's own, which was told NO ACTIONS: nobody ever answered."""
        self.claude(); asleep = self.open("next_events"); T._until(lambda: asleep.pings)
        self.dm(OWNER, "What is 16 + 8?"); self.assertIn("16 + 8", asleep.text())   # our side is done. The Mac never reads it
        dropped = self.open("next_events"); self.assertIn("16 + 8", dropped.text())
        self.assertIn("16 + 8", self.call("next_events", wait_s=1))
        self.assertEqual(self.app.BOTS[BOT].unseen["again"], 2)
        self.call("send", chat=str(OWNER), text="24"); self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")

    def test_the_call_that_gets_them_again_is_the_open_one(self):
        """An older call that still looks open ends, so the next message doesn't go out on it."""
        self.claude(); t = self.app.BOTS[BOT]; before = t.last_poll
        asleep = self.open("next_events"); T._until(lambda: t.last_poll > before)   # it waits
        t.unseen = {"text": "ANSWER\nCHAT 50 \"U\"", "chats": None, "again": 0}
        self.assertTrue(self.call("next_events", wait_s=1).startswith("ANSWER")); self.assertTrue(asleep.text().startswith("SUPERSEDED"))

    def test_newer_messages_join_what_is_handed_over_again(self):
        self.claude(); self.dm(OWNER, "first one"); self.call("next_events", wait_s=2)
        self.dm(OWNER, "second one"); self.dm(51, "from a group", id=-77, type="group", title="G")
        got = self.call("next_events", wait_s=2)
        events = [json.loads(l[6:])["text"] for l in got.splitlines() if l.startswith("EVENT ")]
        self.assertEqual(events[:2], ["first one", "second one"]); self.assertEqual(got.count("CHAT 50 "), 1)
        self.call("progress", chat=str(OWNER), text="working"); self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")   # any call shows it has them

    def test_they_come_again_twice_at_most(self):
        """An agent that has them and does nothing about them isn't asked forever."""
        self.claude(); self.dm(OWNER, "hello"); got = [self.call("next_events", wait_s=1) for _ in range(5)]
        self.assertEqual(["hello" in g for g in got], [True, True, True, False, False])
        self.assertEqual(["\nAGAIN: " in g for g in got], [False, True, True, False, False])
        self.dm(OWNER, "anyone?"); got = self.call("next_events", wait_s=2)   # those no longer come along with a newer one
        self.assertEqual(self.events(got), ["anyone?"])

    def test_what_was_held_since_joins_them(self):
        """While the computer sleeps, the watchdog holds what comes: a /new or /stop there counts for the lost messages too."""
        t = self.claude(); self.dm(OWNER, "lost one"); self.call("next_events", wait_s=2)
        self.dm(OWNER, "held one"); self.assertTrue(t.batch_waits()); self.dm(OWNER, "last one")
        got = self.call("next_events", wait_s=2); self.assertEqual(self.events(got), ["lost one", "held one", "last one"])
        self.assertEqual(got.count("CHAT 50 "), 1); self.assertFalse(t.batch_waits())
        self.dm(OWNER, "/new"); self.dm(OWNER, "fresh"); self.assertTrue(t.batch_waits())
        got = self.call("next_events", wait_s=2); self.assertEqual(self.events(got), ["fresh"]); self.assertIn("NEW 50:", got)

    def test_what_says_nothing_about_them(self):
        """Another session of the account asks for the bots, or this one sets up again: the messages still come."""
        self.claude(); self.dm(OWNER, "hello"); self.call("next_events", wait_s=1); self.call("bots", session_id="session_A")
        self.assertIn("hello", self.call("next_events", wait_s=1))

    def test_another_agent_never_gets_them(self):
        """The bot was disconnected: what the last agent was handed isn't the next one's."""
        t = self.claude(); self.dm(OWNER, "hello"); self.call("next_events", wait_s=1); t._let_go(); t.set_agent("Claude")
        self.call("router_setup", session_id="session_B"); self.assertNotIn("hello", self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"))

    def test_a_group_the_bot_left_does_not_come_again(self):
        self.claude(); t = self.app.BOTS[BOT]
        t.unseen = {"text": "ANSWER", "chats": {"-77": {"title": "G", "history": [], "lines": ["EVENT {}"]}}, "again": 0}
        with open(t.W.INBOX, "a") as f: f.write(json.dumps({"group_removed": -77}) + "\n")
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")

    def test_what_needs_no_answer_does_not_come_again(self):
        """The guide has the agent make no call for these, so its silence says nothing."""
        self.claude(); t = self.app.BOTS[BOT]
        line = lambda **ev: "EVENT " + json.dumps(ev)
        wants = lambda *lines: t._wants_answer({"50": {"lines": list(lines)}})
        self.assertTrue(wants(line(text="hello"))); self.assertTrue(wants(line(text="hello"), line(text="[reaction] 👍")))
        self.assertTrue(wants("GROUP PHOTO TASK -77")); self.assertTrue(wants("STOP 50: x", line(text="hello")))
        for lines in ([line(text="hi all", maybe_for_you=True)], [line(text="hello!", edited=True)], [line(text="[reaction] 👍")],
                      ["NEW 50: x"], [line(text="hello"), "STOP 50: x"]): self.assertFalse(wants(*lines), lines)

    def test_a_new_session_gets_them_too(self):
        self.claude(); self.dm(OWNER, "hello"); self.call("next_events", wait_s=1)   # that computer is closed for the night
        self.call("router_setup", session_id="session_B", take_over=True); self.assertIn("hello", self.call("next_events", wait_s=1))

    # ------------------------------------------------------------ Claude Duet's waker
    def test_duet_is_woken_once_per_batch_until_it_fetches_it(self):
        self.duet(); self.call("wake_duet", project="chan_D")
        old = self.open("wake_duet", mcp_tool_timeout="${MCP_TOOL_TIMEOUT:-0}")   # not a number: short waits, and no second question
        self.still_there(old); wait = self.open("wake_duet", mcp_tool_timeout="2400000")   # the first ping comes before it waits
        self.assertTrue(old.text().startswith("SUPERSEDED"), old.text())
        self.dm(OWNER, "hello"); self.assertTrue(wait.text().startswith("WAKE "))
        for _ in range(2):   # Duet hasn't fetched it: woken again after five minutes, each time
            self.clock.ahead += 60; wait = self.open("wake_duet"); self.still_there(wait); self.assertIsNone(wait.answer)
            self.clock.ahead += 210; self.assertTrue(wait.text().startswith("WAKE "), wait.answer)

    def test_what_duet_was_woken_for_survives_a_restart(self):
        self.duet(); self.call("wake_duet"); wait = self.open("wake_duet", mcp_tool_timeout="2400000"); self.dm(OWNER, "hello"); wait.text()
        self.restart()
        self.assertIn("hello", self.call("next_events", mcp_tool_timeout="2400000"))

    def test_each_new_setup_of_duet_waits_for_its_waker(self):
        """Whether the last waker stopped or never started, setting up again asks for the waker's Start, and says ready after it."""
        self.duet(); start, ready = "⏳ Almost there: go back to your Claude Duet chat", "🟢 I'm ready. Claude Duet is listening"
        self.said(start, 1); self.call("wake_duet"); self.said(ready, 1)
        self.clock.ahead += 301   # that waker stopped
        self.call("router_setup", session_id="duet", agent="duet"); self.said(start, 2)
        self.clock.ahead += 4501; self.call("router_setup", session_id="session_A")   # Claude Code takes over meanwhile
        self.clock.ahead += 361; self.call("router_setup", session_id="duet", agent="duet"); self.said(start, 3)
        self.call("wake_duet"); self.said(ready, 2)

    def test_a_duet_set_up_before_the_waker_is_asked_to_set_up_again(self):
        t = self.duet(); os.remove(t.R.state.path("legacy_update.json")); self.dm(OWNER, "hello")
        self.call("forward_worker_message", text=f"REPLY {OWNER}\nhi")
        self.assertEqual(sum("Switchboard update" in reply_text(m) for m in self.tg.by(BOT, "reply")), 1)

    # ------------------------------------------------------------ what the inbox keeps
    def inbox(self, t):
        with open(t.W.INBOX, encoding="utf-8") as f: return f.read()

    def forgot(self, t): self.assertEqual(set(self.inbox(t).splitlines()), {"{}"})   # still JSON lines, and nothing in them

    def events(self, out): return [json.loads(x[6:])["text"] for x in out.splitlines() if x.startswith("EVENT ")]

    def test_the_inbox_forgets_what_the_agent_has(self):
        """A message handed over is emptied from the file, one that waits stays, and each comes once, after a restart too."""
        t = self.claude(); self.dm(OWNER, "first"); self.assertIn("first", self.inbox(t))
        self.assertIn("first", self.call("next_events", wait_s=5)); self.assertNotIn("first", self.inbox(t))
        self.dm(OWNER, "second"); self.assertIn("second", self.inbox(t)); self.restart(); t = self.app.BOTS[BOT]
        out = self.call("next_events", wait_s=5); self.assertEqual(self.events(out), ["second"])
        self.forgot(t); self.assertEqual(len(t.W._lines()), t.W._int_file(t.W.DONE))   # an older version counts the same

    def test_only_what_the_agent_has_is_emptied_and_the_chat_remembers_it(self):
        """One that comes just as the first is handed over still waits: it stays as it was, to the letter. And the agent is
        reminded of the first one from the chat's history, which isn't the inbox."""
        t = self.claude(); collect, waits = t.W.collect, []
        def and_another(*a, **k):
            t.W.collect = collect; out = collect(*a, **k); self.dm(OWNER, "the second"); waits.append(t.W._lines()[-1]); return out
        self.dm(OWNER, "the first"); t.W.collect = and_another
        self.assertEqual(self.events(self.call("next_events", wait_s=5)), ["the first"])
        done, lines = t.W._int_file(t.W.DONE), t.W._lines()
        self.assertEqual((set(lines[:done]), lines[done:]), ({"{}"}, waits)); self.assertIn("the second", waits[0])
        t.unseen = None   # it has the first one
        out = self.call("next_events", wait_s=5); self.assertEqual(self.events(out), ["the second"])
        history = next(json.loads(x[8:]) for x in out.splitlines() if x.startswith("HISTORY "))
        self.assertIn("the first", [m["text"] for m in history]); self.forgot(t)

    def test_an_inbox_from_an_older_version_is_emptied_with_the_next_message(self):
        t = self.claude(); n = 300
        with open(t.W.INBOX, "w") as f: f.writelines(json.dumps({"chat_id": OWNER, "text": f"old {i}"}) + "\n" for i in range(n))
        with open(t.W.DONE, "w") as f: f.write(str(n))
        self.dm(OWNER, "new one"); out = self.call("next_events", wait_s=5)
        self.assertEqual(self.events(out), ["new one"])
        self.forgot(t); self.assertEqual(t.W._int_file(t.W.DONE), len(t.W._lines()))
        with open(t.W.DONE, "w") as f: f.write("0")   # a copy of the folder that caught the count before, and the inbox after
        self.call("skip", chat=str(OWNER)); self.dm(OWNER, "and another"); self.assertEqual(self.events(self.call("next_events", wait_s=5)), ["and another"])

    def test_an_inbox_that_cant_be_emptied_loses_no_message(self):
        t = self.claude(); os.mkdir(t.W.INBOX + ".tmp")   # nothing can be written there
        self.dm(OWNER, "hello"); self.assertIn("hello", self.call("next_events", wait_s=5))
        self.call("skip", chat=str(OWNER)); os.rmdir(t.W.INBOX + ".tmp"); self.dm(OWNER, "again"); out = self.call("next_events", wait_s=5)
        self.assertEqual(self.events(out), ["again"]); self.forgot(t)

    def test_what_arrives_while_the_inbox_is_emptied_stays(self):
        t = self.claude(); tools, before, n = t.R.tools, len(t.W._lines()), 300
        writer = threading.Thread(target=lambda: [tools.inbox_write({"n": i}) for i in range(n)]); writer.start()
        while writer.is_alive(): tools.inbox_forget(max(len(t.W._lines()) - 5, 0))   # the last 5 aren't read yet
        writer.join(); lines = t.W._lines()
        self.assertEqual(len(lines), before + n); self.assertEqual([json.loads(x)["n"] for x in lines[-5:]], list(range(n - 5, n)))

    # ------------------------------------------------------------ what comes with a message
    def test_a_message_that_comes_while_the_first_is_handed_over_is_answered_with_it(self):
        t = self.claude(); take = t._take_batch
        def and_another(*a, **k):
            got = take(*a, **k)
            if got: t._take_batch = take; self.dm(OWNER, "and this")
            return got
        t._take_batch = and_another; self.dm(OWNER, "look at this")
        self.assertNotIn("and this", self.call("next_events", wait_s=5))
        out = self.call("send", chat=str(OWNER), text="nice"); self.assertTrue(out.startswith("NOT_SENT: "), out); self.assertIn("and this", out)

    def test_a_skipped_message_holds_nothing_back(self):
        self.claude(); self.dm(OWNER, "thanks"); self.call("next_events", wait_s=5); self.dm(OWNER, "one more thing")
        self.assertEqual(self.call("skip", chat=str(OWNER)), "skipped")
        self.assertTrue(self.call("send", chat=str(OWNER), text="by the way").startswith("sent"))

    # ------------------------------------------------------------ the watchdog, every 30 s
    def test_the_owner_hears_when_nobody_listens_and_a_restart_doesnt_say_it_again(self):
        t = self.claude(); told = lambda: "down_alerted" in t.R.state.read_json(t.R.state.ROUTER, {})
        self.clock.ahead += 601; self.clock.turn(); self.said("⚠️ Your Claude agent stopped listening"); T._until(told, "the alert to be saved")
        self.call("next_events", wait_s=1); self.clock.turn(); T._until(lambda: not told(), "that, too")
        self.assertEqual(self.owner_sees("🟢 I was disconnected", "⚠️"), ["🟢 I was disconnected, and now I'm connected again. All good."])

    def test_the_owner_hears_when_duet_stopped(self):
        self.duet(); self.call("wake_duet")
        self.clock.ahead += 4501; self.clock.turn(); self.said("⚠️ Claude Duet stopped listening, so messages to this bot", 1)

    def test_what_telegram_put_off_is_done_later(self):
        """Telegram allows a bot only so many renames and command menus: what it turned down for now is sent again."""
        self.tg.refuse, self.tg.retry_after = {"setMyName", "setMyCommands"}, 1; self.anew()
        self.set_up(); T._until(lambda: any("commands not set" in l for l in self.logs), "the refused menu"); T._until(lambda: self.tg.by(BOT, "setMyName"))
        self.tg.refuse = (); names, menus = len(self.tg.by(BOT, "setMyName")), len(self.tg.by(BOT, "setMyCommands"))
        T._until(lambda: (self.clock.turn(), len(self.tg.by(BOT, "setMyName")) > names and len(self.tg.by(BOT, "setMyCommands")) > menus)[1])


if __name__ == "__main__":
    unittest.main()
