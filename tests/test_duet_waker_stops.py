"""Claude ends the process of the waker's session while its wake_duet call waits (SWI-14): the call is lost with it, and nothing
starts the waker again. With wake_duet as an MCP task (server/connector/tasks.py) there's no open call to lose."""
import json, time, unittest

import setups
from setups import BOT, CLAIM, OWNER as U

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "claude-code", "version": "2.1.358"},
        "io.modelcontextprotocol/clientCapabilities": {"extensions": {"io.modelcontextprotocol/tasks": {}}}}
WAKE = "WAKE " + json.dumps({"bot": "@bot3001", "project": "chan_D"})


class TestDuetWakerStops(setups.OwnBot, unittest.TestCase):
    AGENT = "duet"

    def setUp(self):
        super().setUp()
        global bot_mod
        from server import bot as bot_mod   # setups put it on the path
        self.writes(0, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]

    def duet(self):
        self.call("router_setup", session_id="duet", agent="duet"); return self.t

    def rpc(self, method, **p): return self.mcp(method, {**p, "_meta": META})
    def wake(self, **a): return self.rpc("tools/call", name="wake_duet", arguments=a)["result"]
    def state(self, tid): return self.rpc("tasks/get", taskId=tid)["result"]
    def text(self, v): return v["result"]["content"][0]["text"]

    def writes(self, n, text):
        self.arrives(message={"message_id": n, "date": int(time.time()), "chat": {"id": U, "type": "private"},
                             "from": {"id": U, "first_name": "Ann"}, "text": text})

    def test_only_an_app_that_takes_tasks_is_told_we_have_them(self):
        got = self.rpc("server/discover")["result"]
        self.assertIn("io.modelcontextprotocol/tasks", got["capabilities"]["extensions"])
        self.assertEqual(self.mcp("server/discover", {"_meta": {**META, "io.modelcontextprotocol/clientCapabilities": {}}})["error"]["code"], -32601)
        self.assertEqual(self.rpc("tools/list")["result"]["resultType"], "complete")
        self.assertEqual(self.rpc("tools/call", name="next_events", arguments={"wait_s": 1})["result"]["resultType"], "complete")   # only wake_duet is a task

    def test_a_call_held_open_is_lost_with_its_session(self):
        t = self.duet(); self.call("wake_duet", project="chan_D")
        with t.R.state.editing(bot_mod.WAKER_FILE) as w: w.update(ms=2400000, at=time.time())
        old, bot_mod.PING = bot_mod.PING, 0.5; self.addCleanup(setattr, bot_mod, "PING", old)
        c = self.open("wake_duet"); time.sleep(1); c.cut(); time.sleep(2.5)
        self.writes(1, "are you there?"); time.sleep(1)
        self.assertIsNone(c.answer)   # nobody is told, and nothing here can start the session again

    def test_the_owner_hears_of_a_stopped_waker_after_ten_minutes(self):
        t = self.duet(); alerts = lambda: [m["text"] for m in self.tg.by(BOT, "sendMessage") if m["text"].startswith("⚠️")]
        def quiet(minutes): t.last_poll = 0.0; t.watch = {"since": time.time() - minutes * 60}; t._watchdog_tick()
        quiet(20); self.assertEqual(alerts(), [])   # never started: that alert keeps its 75 minutes
        self.call("wake_duet", project="chan_D")
        for minutes, told in ((8, 0), (11, 1), (30, 1)):
            t.waker_poll = time.time() - minutes * 60; quiet(minutes); self.assertEqual(len(alerts()), told, minutes)

    def test_a_task_outlives_its_session_and_our_restart(self):
        t = self.duet(); v = self.wake(project="chan_D")
        self.assertEqual((v["resultType"], v["status"]), ("task", "working"))   # no CHECK_TIMEOUT: no call to time out
        self.assertFalse(t.waiting_for_waker())   # the waker runs: the bot is ready
        self.assertEqual(self.state(v["taskId"])["status"], "working")
        t.waker_poll = time.time() - 3600   # nobody asks for an hour
        t = self.restart()
        self.writes(1, "are you there?")
        got = self.state(v["taskId"])
        self.assertEqual((got["status"], self.text(got)), ("completed", WAKE))
        self.assertEqual(self.text(self.state(v["taskId"])), WAKE)   # asked again: the same answer
        self.assertNotIn("there", json.dumps(got))   # never the messages themselves
        # the next one waits: the same batch doesn't wake Duet twice
        n = self.wake()
        self.assertEqual(self.state(n["taskId"])["status"], "working")
        self.assertTrue(self.text(self.state(v["taskId"])).startswith("SUPERSEDED"))
        t.wake_at = time.time() - bot_mod.REWAKE_S - 1   # still not fetched: again
        self.assertEqual(self.text(self.state(n["taskId"])), WAKE)

    def test_a_paused_waker_gets_its_time_to_start_again(self):
        t = self.duet(); v = self.wake(project="chan_D"); self.writes(1, "hi"); self.assertEqual(self.text(self.state(v["taskId"])), WAKE)
        late = lambda s: (setattr(t, "duet_call", 0.0), setattr(t, "woken", (t.woken[0], time.time() - s)), bool(t._overdue()))[2]
        self.assertEqual([late(100), late(230), late(250)], [False, False, True])   # its session is starting again
        self.wake()   # it's back, and told Duet
        self.assertFalse(late(250))
        with t.R.state.editing(bot_mod.WAKER_FILE) as w: w["task"]["at"] -= 100
        self.assertTrue(late(250))   # Duet had its 90 s

    def test_a_task_ends_by_itself_and_when_duet_leaves(self):
        t = self.duet(); v = self.wake()
        with t.R.state.editing(bot_mod.WAKER_FILE) as w: w["task"]["at"] -= bot_mod.WAKE_TASK_S + 1
        self.assertEqual(self.text(self.state(v["taskId"])), "NO WAKE")
        v = self.wake(); self.assertEqual(self.rpc("tasks/cancel", taskId=v["taskId"])["result"]["status"], "cancelled")
        self.assertTrue(self.text(self.state(v["taskId"])).startswith("SUPERSEDED"))
        self.assertEqual(self.rpc("tasks/get", taskId="999.ab")["error"]["code"], -32602)   # another account's bot

    def test_the_newer_waker_wins_whichever_way_it_waits(self):
        t = self.duet(); self.call("wake_duet", project="chan_D")
        with t.R.state.editing(bot_mod.WAKER_FILE) as w: w.update(ms=2400000, at=time.time())
        c = self.open("wake_duet"); time.sleep(0.5)
        v = self.wake(); self.assertTrue(c.text().startswith("SUPERSEDED"))
        c = self.open("wake_duet"); time.sleep(0.5)
        self.assertTrue(self.text(self.state(v["taskId"])).startswith("SUPERSEDED"))
        t.waker_gen += 1; c.text()


if __name__ == "__main__":
    unittest.main()
