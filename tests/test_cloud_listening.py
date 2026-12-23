"""Switchboard Cloud, offline: an agent listening for its bot's messages. A call that waits stays open, costs nothing and
ends when a newer one opens; Claude Duet is woken once per batch; what came with a message holds back the answer to it; and
when nobody listens, the bot's owner hears so. The server's clock is the test's, so nobody waits for real."""
import base64, json, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inside as T   # noqa: E402
import setups, signin   # noqa: E402
from fake_telegram import reply_text   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

DUETS = "3002"   # a second bot, for Claude Duet


class TestListening(setups.OneBot, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.logs = []; signin.log_to(self.app, lambda *a: self.logs.append(" ".join(str(x) for x in a)))
        self.clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30)   # the watchdog looks every 30 s

    def open(self, tok, name, **a): return T.OpenCall(self.base, tok, name, **a)
    def says(self, bot=BOT): return [p["text"] for p in self.tg.by(bot, "sendMessage") if p["chat_id"] == str(OWNER)]
    def said(self, start, n=1, bot=BOT): T._until(lambda: sum(m.startswith(start) for m in self.says(bot)) == n, f"{start!r}, {n} times")

    def still_there(self, *waits, also=None):
        """Every 16 s an open call says it's still there: an app gives up on one that's silent for long. also: another clock."""
        said = [w.pings for w in waits]
        def again():
            for c in filter(None, (self.clock, also)): c.ahead += 16
            return all(w.pings > n for w, n in zip(waits, said))
        self.assertTrue(T.wait(again, step=1.1), "a call didn't say it's still there")   # they look at the clock every second

    def claude(self):
        """The bot and its Claude session, which waits for long. Returns the bot and the session's token."""
        t, tok = self.set_up(); self.call(tok, "next_events", wait_s=1, mcp_tool_timeout="2400000"); return t, tok

    def duet(self, bot=DUETS):
        """A bot Claude Duet set up; its waker hasn't started. Returns the bot and Duet's token."""
        tok = signin.sign_in(self.base, self.tg, OWNER, bot)["access"]
        T._until(lambda: bot in self.app.BOTS and self.app.BOTS[bot].username)
        self.assertTrue(self.call(tok, "router_setup", session_id="duet", agent="duet").startswith("RUNNING")); return self.app.BOTS[bot], tok

    # ------------------------------------------------------------ the calls that wait
    def test_a_call_that_waits_stays_open_and_costs_nothing(self):
        t, tok = self.claude(); _, duet = self.duet(); self.call(duet, "wake_duet", project="chan_D")
        signin.wait_for_taps(self.app, 0)
        add, pick = (json.loads(out.split(" ", 1)[1])["request"] for out in (self.call(tok, "add_bot"), self.call(tok, "router_setup", session_id="session_B")))
        taps = signin.wait_for_taps(self.app, 60)
        waits = [self.open(tok, "next_events"), self.open(duet, "wake_duet", mcp_tool_timeout="2400000"),
                 self.open(tok, "add_bot", request=add), self.open(tok, "router_setup", session_id="session_B", request=pick)]
        self.assertEqual([waits[0].headers[k] for k in ("Content-Type", "Cache-Control", "Connection")], ["text/event-stream", "no-store", "close"])
        T._until(lambda: [w.pings for w in waits] == [1] * 4, "each call to say it's there, at once")
        self.assertLess(T.busy(), 0.3)
        self.still_there(*waits, also=taps)
        self.clock.ahead += 300; taps.ahead += 60
        self.assertEqual([w.text().split(" {")[0] for w in waits], ["NO ACTIONS", "NO WAKE", "WAITING", "WAITING"])

    def test_a_call_the_app_cut_makes_the_next_ones_short(self):
        """Claude Code ends a call at its own time limit: once it did, the waits are short until it says how long it allows."""
        t, tok = self.claude(); wait = self.open(tok, "next_events"); T._until(lambda: wait.pings); wait.cut()
        def noticed(): self.clock.ahead += 4; return any("next_events was cut after" in l for l in self.logs)   # when it says it's still there
        T._until(noticed, "the server to notice")
        self.assertTrue(self.call(tok, "next_events", wait_s=1).startswith("CHECK_TIMEOUT"))

    # ------------------------------------------------------------ Claude Duet's waker
    def test_duet_is_woken_once_per_batch_until_it_fetches_it(self):
        t, tok = self.duet(); self.call(tok, "wake_duet", project="chan_D")
        old = self.open(tok, "wake_duet", mcp_tool_timeout="${MCP_TOOL_TIMEOUT:-0}")   # not a number: short waits, and no second question
        self.still_there(old); wait = self.open(tok, "wake_duet", mcp_tool_timeout="2400000")   # the first ping comes before it waits
        self.assertTrue(old.text().startswith("SUPERSEDED"), old.text())
        self.dm(OWNER, "hello", DUETS); self.assertTrue(wait.text().startswith("WAKE "))
        for _ in range(2):   # Duet hasn't fetched it: woken again after five minutes, each time
            self.clock.ahead += 60; wait = self.open(tok, "wake_duet"); self.still_there(wait); self.assertIsNone(wait.answer)
            self.clock.ahead += 210; self.assertTrue(wait.text().startswith("WAKE "), wait.answer)

    def test_what_duet_was_woken_for_survives_a_restart(self):
        t, tok = self.duet(); self.call(tok, "wake_duet"); wait = self.open(tok, "wake_duet", mcp_tool_timeout="2400000"); self.dm(OWNER, "hello", DUETS); wait.text()
        t.stop(); del self.app.BOTS[DUETS]; self.app.start_telegram_bot(DUETS)
        self.assertIn("hello", self.call(tok, "next_events", mcp_tool_timeout="2400000"))

    def test_each_new_setup_of_duet_waits_for_its_waker(self):
        """Whether the last waker stopped or never started, setting up again asks for the waker's Start, and says ready after it."""
        t, tok = self.duet(); start, ready = "⏳ Almost there: go back to your Claude Duet chat", "🟢 I'm ready. Claude Duet is listening"
        self.said(start, 1, DUETS); self.call(tok, "wake_duet"); self.said(ready, 1, DUETS)
        self.clock.ahead += 301   # that waker stopped
        self.call(tok, "router_setup", session_id="duet", agent="duet"); self.said(start, 2, DUETS)
        self.clock.ahead += 4501; self.call(tok, "router_setup", session_id="session_A")   # Claude Code takes over meanwhile
        self.clock.ahead += 361; self.call(tok, "router_setup", session_id="duet", agent="duet"); self.said(start, 3, DUETS)
        self.call(tok, "wake_duet"); self.said(ready, 2, DUETS)

    def test_a_duet_set_up_before_the_waker_is_asked_to_set_up_again(self):
        t, tok = self.duet(); os.remove(t.R.state.path("legacy_update.json")); self.dm(OWNER, "hello", DUETS)
        self.call(tok, "forward_worker_message", text=f"REPLY {OWNER}\nhi")
        self.assertEqual(sum("Switchboard update" in reply_text(m) for m in self.tg.by(DUETS, "reply")), 1)

    # ------------------------------------------------------------ what comes with a message
    def test_a_message_that_comes_while_the_first_is_handed_over_is_answered_with_it(self):
        t, tok = self.claude(); take = t._take_batch
        def and_another(*a, **k):
            got = take(*a, **k)
            if got: t._take_batch = take; self.dm(OWNER, "and this")
            return got
        t._take_batch = and_another; self.dm(OWNER, "look at this")
        self.assertNotIn("and this", self.call(tok, "next_events", wait_s=5))
        out = self.call(tok, "send", chat=str(OWNER), text="nice"); self.assertTrue(out.startswith("NOT_SENT: "), out); self.assertIn("and this", out)

    def test_a_skipped_message_holds_nothing_back(self):
        t, tok = self.claude(); self.dm(OWNER, "thanks"); self.call(tok, "next_events", wait_s=5); self.dm(OWNER, "one more thing")
        self.assertEqual(self.call(tok, "skip", chat=str(OWNER)), "skipped")
        self.assertTrue(self.call(tok, "send", chat=str(OWNER), text="by the way").startswith("sent"))

    # ------------------------------------------------------------ the watchdog, every 30 s
    def test_the_owner_hears_when_nobody_listens_and_a_deploy_doesnt_say_it_again(self):
        t, tok = self.claude(); db = T.FakeDB().attach(self.app)
        told = lambda: "down_alerted" in self.saved_file(db, BOT, "router.json")
        self.clock.ahead += 361; self.clock.turn(); self.said("⚠️ Your Claude agent stopped listening"); T._until(told, "the alert to be saved")
        self.call(tok, "next_events", wait_s=1); self.clock.turn(); self.said("✅ Your Claude agent is back"); T._until(lambda: not told(), "that, too")

    def saved_file(self, db, bot, name):
        """A bot's JSON file, as the database has it ({}: not there)."""
        key = f"bot:{bot}"; got = db.files(key, self.app.persist).get(name) if key in db.rows else None
        return json.loads(base64.b64decode(got)) if got else {}

    def test_the_owner_hears_when_duet_stopped(self):
        t, tok = self.duet(); self.call(tok, "wake_duet")
        self.clock.ahead += 4501; self.clock.turn(); self.said("⚠️ Claude Duet stopped listening, so messages to this bot", 1, DUETS)

    def test_what_telegram_put_off_is_done_later(self):
        """Telegram allows a bot only so many renames and command menus: what it turned down for now is sent again."""
        self.tg.refuse, self.tg.retry_after = {"setMyName", "setMyCommands"}, 1
        self.set_up(); T._until(lambda: any("commands not set" in l for l in self.logs), "the refused menu"); T._until(lambda: self.tg.by(BOT, "setMyName"))
        self.tg.refuse = (); names, menus = len(self.tg.by(BOT, "setMyName")), len(self.tg.by(BOT, "setMyCommands"))
        T._until(lambda: (self.clock.turn(), len(self.tg.by(BOT, "setMyName")) > names and len(self.tg.by(BOT, "setMyCommands")) > menus)[1])


if __name__ == "__main__":
    unittest.main()
