"""An idle bot does nothing: its loops sleep until there is something to do, and then go on at once. Most bots are idle most of the
time, so what each of them does then is most of what a server with many bots does."""
import os, sys, tempfile, threading, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests"))
from inside import _until  # noqa: E402
from setups import BOT, OWNER, MuseBot, OwnBot  # noqa: E402

GROUP = -1001


class Looks(threading.Event):
    """The event a loop sleeps on, which counts the loop's looks: it clears the event before each."""
    def __init__(self): super().__init__(); self.n = 0
    def clear(self): self.n += 1; super().clear()


class TypingLoop:
    APP = None

    def setUp(self):
        import importlib
        from server.relay import Relay
        self.api = importlib.import_module(f"server.apps.{self.APP}.api")
        p = mock.patch.object(self.api, "TIME_SCALE", 0.02); p.start(); self.addCleanup(p.stop)
        self.R = Relay(tempfile.mkdtemp(), self.APP, "7:fake" if self.APP == "telegram" else "", *([["k"]] if self.APP == "whatsapp" else []))
        M = self.M = self.R.messenger; M._BUSY = self.looks = Looks(); self.ticks = []
        M.call = lambda *a, **k: {"ok": True, "result": True}
        M.mark_read = lambda *a, **k: True
        M.activity_tick = self.ticks.append

    def go(self): threading.Thread(target=self.M.typing_loop, daemon=True).start(); _until(lambda: self.looks.n, "the loop's first look")

    def test_an_idle_bot_is_looked_at_once_and_a_request_wakes_it(self):
        self.go(); time.sleep(0.3)
        self.assertEqual((self.looks.n, self.ticks), (1, []))
        t = time.time(); self.M.mark_typing("42"); _until(lambda: len(self.ticks) > 3, "typing to go on")
        self.assertLess(time.time() - t, 2)   # not at the next idle look, a minute later
        self.M.clear_activity("42"); time.sleep(0.1); n = self.looks.n; time.sleep(0.3)
        self.assertEqual(self.looks.n, n)     # answered: idle again

    def test_a_request_from_before_the_start_goes_on(self):
        os.makedirs(self.R.config.TYP); open(f"{self.R.config.TYP}/42", "w").write("1")
        self.go(); _until(lambda: len(self.ticks) > 3, "typing to go on")


class TestTelegramTyping(TypingLoop, unittest.TestCase): APP = "telegram"
class TestWhatsAppTyping(TypingLoop, unittest.TestCase): APP = "whatsapp"


class TestWaiting(OwnBot, unittest.TestCase):
    """The loop for a new group's welcome, and for other bots' messages that wait (server/apps/telegram/bot.py _joins_loop)."""
    def setUp(self):
        super().setUp(); self.t = self.set_up(); self.A, self.H = self.t.R.access, self.t.R.handler
        old, self.A.WAITS = self.A.WAITS, Looks(); old.set()   # the loop took its event at the start: a loop of our own
        real = time.sleep; m = sys.modules["server.apps.telegram.bot"]
        clock = mock.Mock(wraps=time); clock.sleep = lambda s: real(0.02 if s == 5 else s)
        p = mock.patch.object(m, "time", clock); p.start(); self.addCleanup(p.stop)
        self.loop = threading.Thread(target=self.t._joins_loop, daemon=True); self.loop.start(); _until(lambda: self.A.WAITS.n, "the loop's first look")

    def test_idle_until_a_bots_message_waits_for_its_time(self):
        time.sleep(0.3); self.assertEqual(self.A.WAITS.n, 1)
        got = []; self.H.handle = lambda u, released=False: got.append((u["update_id"], released))
        def hold(n, due):
            with self.t.update_lock: self.A.hold(str(GROUP), "9", {"update_id": n, "message": {"message_id": n, "chat": {"id": GROUP}, "from": {"id": 9}}}, f"m{n}", due)
        hold(1, time.time() + 0.3); time.sleep(0.1); self.assertEqual(got, [])
        _until(lambda: got == [(1, True)], "the message to go to the agent")
        hold(2, "person"); time.sleep(0.2); n = self.A.WAITS.n; time.sleep(0.3)   # that one waits for a person, not for a time
        self.assertEqual((got, self.A.WAITS.n), ([(1, True)], n))

    def test_a_message_that_could_not_be_delivered_is_tried_again(self):
        self.H.handle = mock.Mock(side_effect=self.t.R.events.DeliveryError("no"))
        with self.t.update_lock:
            self.A.hold(str(GROUP), "9", {"update_id": 1, "message": {"message_id": 1, "chat": {"id": GROUP}, "from": {"id": 9}}}, "m", "person")
            self.H.release_held(str(GROUP))   # a person wrote: it goes now, and fails, so it gets a time
        self.assertTrue(self.H.waiting()); n = self.A.WAITS.n; _until(lambda: self.A.WAITS.n > n + 2, "the loop to go on looking")

    def test_a_new_supergroup_is_welcomed(self):
        with mock.patch.object(sys.modules["server.apps.telegram.handler"], "JOIN_WAIT", 0.3):
            me = {"id": int(BOT), "is_bot": True, "first_name": "B"}
            self.arrives(my_chat_member={"chat": {"id": GROUP, "type": "supergroup", "title": "T"}, "from": {"id": OWNER, "first_name": "O"}, "date": int(time.time()),
                                         "old_chat_member": {"status": "left", "user": me}, "new_chat_member": {"status": "member", "user": me}})
            _until(lambda: any(str(p.get("chat_id")) == str(GROUP) for p in self.tg.by(BOT, "sendMessage")), "the welcome")

    def test_a_stopped_bots_loop_ends(self):
        self.app.stop_bot(BOT); self.loop.join(5); self.assertFalse(self.loop.is_alive())


class TestMenu(OwnBot, unittest.TestCase):
    def test_no_thread_while_the_menu_is_as_it_should_be(self):
        t = self.set_up(); t.setup_done.join(5); _until(lambda: not t._menu_stale(), "the menu to be sent")
        t._menu_retry = None; t._housekeeping(); self.assertIsNone(t._menu_retry)
        t.R.handler.COMMANDS_PENDING[0] = True; t._housekeeping(); t._menu_retry.join(5)
        self.assertFalse(t._menu_stale())
        for change in ("NO_NEW", None):   # what it offers changed: /new, or /newavatar
            if change: t.R.handler.NO_NEW = lambda: "no"
            else: t.R.identity.generates_avatars = lambda was=t._menu_avatars: not was
            self.assertTrue(t._menu_stale()); t._housekeeping(); t._menu_retry.join(5); self.assertFalse(t._menu_stale())


class TestReads(OwnBot, unittest.TestCase):
    def test_the_router_file_is_read_again_only_when_it_changed(self):
        t = self.set_up(); S = t.R.state; real, reads = S.read_json, []
        S.read_json = lambda name, *a: (reads.append(name), real(name, *a))[1]
        for _ in range(5): self.assertEqual(t.R.router.config_()["session_id"], "session_A")
        self.assertLessEqual(len(reads), 1)
        for sid in ("session_B", "session_C", "session_D"):   # as long as the one before, moments later
            with S.editing(S.ROUTER) as r: r["session_id"] = sid
            self.assertEqual(t.R.router.config_()["session_id"], sid)
        os.remove(S.path(S.ROUTER)); self.assertEqual(t.R.router.config_(), {})

    def test_a_waiting_call_reads_the_inbox_only_when_something_came(self):
        t = self.set_up(); real, reads = t.W._lines, []; self.call("next_events", wait_s=1, mcp_tool_timeout="2400000")
        t.W._lines = lambda: (reads.append(1), real())[1]
        c = self.open("next_events", wait_s=20); time.sleep(4.2); self.assertLessEqual(len(reads), 2)   # not every second
        s = time.time(); self.dm(OWNER, "second"); self.assertIn("second", c.text()); self.assertLess(time.time() - s, 2)


class TestBell(MuseBot, unittest.TestCase):
    def test_it_looks_when_something_came_and_rings_at_once(self):
        lane = self.m.S.LANES[0]; real, looks, out = self.m.ring, [], []
        self.m.ring = lambda *a, **k: (looks.append(1), real(*a, **k))[1]
        th = threading.Thread(target=lambda: out.append((self.m.wait_ring(lane), time.time()))); th.start(); time.sleep(2.5)
        self.assertEqual((len(looks), out), (1, [])); s = time.time(); self.dm(OWNER, "hi"); th.join(5)
        self.assertEqual(out[0][0][0], "wake"); self.assertLess(out[0][1] - s, 1)

    def test_a_message_that_waits_for_a_worker_rings_when_that_one_is_done(self):
        lane = self.m.S.LANES[0]; self.m.S.set_busy(lane, []); self.dm(OWNER, "hi"); out = []
        th = threading.Thread(target=lambda: out.append(self.m.wait_ring(lane))); th.start(); time.sleep(1.5); self.assertEqual(out, [])
        self.m.S.clear_busy(lane); th.join(3); self.assertEqual(out[0][0], "wake")

    def test_a_hook_that_hung_up_is_noticed_while_nothing_waits(self):
        s = time.time(); self.assertIsNone(self.m.wait_ring(self.m.S.LANES[0], lambda: time.time() - s > 1.2)); self.assertLess(time.time() - s, 4)


if __name__ == "__main__":
    unittest.main()
