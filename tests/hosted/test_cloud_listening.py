"""The calls that wait, on the hosted server: also for a tap in Telegram and for a new bot. And what the owner was told about a
session that stopped is in the database, so a deploy doesn't say it again. test_listening.py has the rest."""
import base64, json, os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

DUETS = "3002"   # a second bot, for Claude Duet


class TestListening(hosted_setups.OneBot, unittest.TestCase):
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

    def test_the_owner_hears_when_nobody_listens_and_a_deploy_doesnt_say_it_again(self):
        t, tok = self.claude(); db = hosted_setups.FakeDB().attach(self.app)
        told = lambda: "down_alerted" in self.saved_file(db, BOT, "router.json")
        self.clock.ahead += 361; self.clock.turn(); self.said("⚠️ Your Claude agent stopped listening"); T._until(told, "the alert to be saved")
        self.call(tok, "next_events", wait_s=1); self.clock.turn(); self.said("✅ Your Claude agent is back"); T._until(lambda: not told(), "that, too")

    def saved_file(self, db, bot, name):
        """A bot's JSON file, as the database has it ({}: not there)."""
        key = f"bot:{bot}"; got = db.files(key, self.app.persist).get(name) if key in db.rows else None
        return json.loads(base64.b64decode(got)) if got else {}


if __name__ == "__main__":
    unittest.main()
