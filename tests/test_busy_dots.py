"""Messages that come while Dots, or a ChatGPT Work chat on events, is still at work on earlier ones. ChatGPT starts no run
while one goes on, so they wait, and that's no outage: the owner is told only when the chat was idle, or silent for 15
minutes. test_events.py has how it's told, test_missed_wake.py the same for Claude Duet. The server's clock is the test's."""
import json, sys, unittest

import inside as T
import setups
from fake_whatsapp import FakeWhatsApp
from setups import BOT, CLAIM, CODEX_UA, DOT_UA, OWNER as U


def subscribe(app, bot, send):
    """A ChatGPT chat subscribes to bot, and its address takes every event. send: one MCP request. Returns the events so far."""
    got = []
    def address(url, secret, sid, msg_id, body, timeout=10):
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        got.append(b["data"]); return 200, b""
    app.EVENTS.post = address
    out = send("events/subscribe", {"name": "bot.inbox", "arguments": {"bot": bot},
                                    "delivery": {"mode": "webhook", "url": "https://8.8.8.8/a", "secret": "whsec_" + "MDEy" * 8}})
    assert "result" in out, out
    return got


class TestBusyDots(setups.OwnBot, unittest.TestCase):
    AGENT, UA, NAME = "chatgpt", DOT_UA, "Dots"

    def loaded(self):
        self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(map(str, a)))
        self.clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30)   # and the watchdog looks when a test says so

    def listening(self):
        """The bot, set up and subscribed to by its chat a while ago. The chat has made no call since."""
        self.dm(U, "/start claim_" + CLAIM); self.assertIn("RUNNING", self.use("router_setup", session_id="chat-a"))
        self.events = subscribe(self.app, "@bot" + BOT, self.mcp)
        t = self.app.BOTS[BOT]; T.wait_for(lambda: not t.waiting_for_events(), "the bot to see its subscription"); self.clock.ahead += 1000; return t

    def use(self, tool, **a): return self.ucall(self.UA, tool, **a)[0]

    def event(self, text):
        """Someone writes, and it goes out as an event: its batch."""
        self.dm(U, text); T.wait_for(lambda: self.events and text in self.events[-1]["answer"], "the event"); return self.events[-1]["batch"]

    def held(self, text):
        """The same while the chat is at work. A reply asked for one more call (NEXT), which would take it: that time is over."""
        self.app.BOTS[BOT].linger_due = 0.0; return self.event(text)

    def answers(self, text="done", **a): out = self.use("send", chat=str(U), text=text, **a); self.assertTrue(out.startswith("sent"), out); return out
    def hears_no_actions(self): self.assertTrue(self.use("next_events").startswith("NO ACTIONS"))
    def takes(self, text): self.assertIn(text, self.use("next_events"))

    def after(self, s):
        """The watchdog looks, s seconds later. Returns how often the owner was told so far."""
        t = self.app.BOTS[BOT]; self.clock.ahead += s; self.app.EVENTS.arrived.set()   # the server's look every second, at the new time
        T.wait_for(lambda: self.clock.time() - t.waker_poll < 5, "a look"); t._watchdog_tick()
        said = [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(U) and p["text"].startswith("⚠️")]
        for x in said: self.assertTrue(x.startswith(f"⚠️ {self.NAME} didn't pick up new messages"), x)
        return len(said)

    def typing(self):
        M = self.app.BOTS[BOT].R.messenger; n = len(self.tg.by(BOT, "sendChatAction"))
        M._REFRESHED.clear(); M.activity_tick(str(U)); return len(self.tg.by(BOT, "sendChatAction")) > n

    def test_a_chat_that_just_replied_is_not_reported(self):
        """The event is 160 s old, and the chat's last call 10 s."""
        t = self.listening(); batch = self.event("first"); self.answers("on it", batch=batch); self.held("second")
        self.assertEqual(self.after(150), 0); self.assertIn("MORE_WAITING", self.answers("nearly there"))
        self.assertEqual(self.after(10), 0); self.assertIsNone(t.away_note()); self.assertIn("listening", t.status())
        self.dm(U, "hello?"); self.assertEqual(self.after(0), 0); self.assertTrue(self.typing())   # who writes sees "typing", and gets no note
        self.assertFalse([l for l in self.logs if "missed a wake" in l])

    def test_a_long_task_gets_15_minutes_from_its_last_call(self):
        """However it took the messages: from the event itself, or with next_events. Its event is sent again meanwhile, which doesn't start the time anew."""
        t = self.listening()
        for n, take in enumerate((lambda batch: self.use("progress", chat=str(U), text="looking", batch=batch), lambda batch: self.takes("task"))):
            take(self.event(f"task {n}")); self.held(f"more {n}"); told = self.after(0)
            for _ in range(2): self.assertEqual(self.after(301), told); self.app.EVENTS.arrived.set(); T.wait_for(lambda: self.clock.time() - t.wake_at < 60, "the event again")
            self.assertEqual(self.after(290), told); self.assertTrue(self.typing()); self.assertEqual(self.after(20), told + 1)
            self.assertFalse(self.typing()); self.assertTrue(t.away_note()); self.assertEqual(self.after(901), told + 1)   # once
            self.takes(f"more {n}"); self.assertIsNone(t.away_note()); self.answers(); self.hears_no_actions()

    def test_an_idle_chat_that_misses_an_event_is_reported_as_before(self):
        self.listening(); self.answers(batch=self.event("first")); self.hears_no_actions(); self.clock.ahead += 60
        self.event("second"); self.assertEqual(self.after(145), 0); self.assertEqual(self.after(10), 1); self.assertEqual(self.after(301), 1)
        self.assertTrue([l for l in self.logs if f"{self.NAME} missed a wake, owner alerted" in l])

    def test_the_time_counts_from_an_idle_chats_last_call_too(self):
        """It asked for its picture's file, say, or its person had it do something else."""
        self.listening(); self.hears_no_actions(); self.event("first"); self.assertEqual(self.after(140), 0)
        self.use("bots"); self.use("router_setup", session_id="chat-a"); self.assertEqual(self.after(140), 0); self.assertEqual(self.after(15), 1)

    def test_a_turn_that_ended_without_asking_for_more(self):
        """send or skip was its last call. The server can't tell that from a long task: 15 minutes from that call, and after
        them a missed event is told in time again. After a skip nobody saw it write, so the owner's last message says it (server/outage.py)."""
        for n, last in enumerate(("send", "skip")):
            if not n: self.listening()
            batch = self.event(f"first {n}"); self.answers(batch=batch) if last == "send" else self.use("skip", chat=str(U), batch=batch)
            down = lambda: self.app.BOTS[BOT].outage.down
            self.held(f"second {n}"); self.assertEqual(self.after(890), 2 * n); self.assertFalse(down()); self.assertEqual(self.after(20), n + 1); self.assertTrue(down())
            self.takes(f"second {n}"); self.answers(); self.clock.ahead += 3600
            self.held(f"third {n}"); self.assertEqual(self.after(145), n + 1); self.assertEqual(self.after(10), n + 2)
            self.takes(f"third {n}"); self.hears_no_actions(); self.app.BOTS[BOT]._watchdog_tick()

    def test_a_restart_in_a_long_task_is_no_alert_and_no_silence(self):
        """The server forgot what the chat was at, and sends the held batch again at once."""
        self.listening(); self.answers("on it", batch=self.event("first")); self.held("second"); self.clock.ahead += 100
        t = self.restart(); T.wait_for(lambda: t.wake_at, "the event again")
        self.assertEqual(self.after(200), 0); self.assertTrue(self.typing()); self.assertEqual(self.after(690), 0); self.assertEqual(self.after(20), 1)
        t = self.restart(); T.wait_for(lambda: t.wake_at, "the event again"); self.assertEqual(self.after(1000), 1)   # told before it: not again

    def test_after_a_restart_the_chats_calls_say_what_it_is_at(self):
        self.listening(); self.answers("on it", batch=self.event("first")); self.held("second"); t = self.restart(); T.wait_for(lambda: t.wake_at, "the event again")
        self.clock.ahead += 600; self.answers("still on it"); self.assertEqual(self.after(890), 0)   # not NO ACTIONS yet: at work
        self.takes("second"); self.hears_no_actions(); self.event("third"); self.assertEqual(self.after(155), 1)   # idle

    def test_a_chat_that_set_up_is_idle(self):
        """A first message that isn't picked up is told in time, counted from the setup's last call. So is one after the chat, or
        another one, set the bot up again: what was in hand before is nobody's now."""
        self.dm(U, "/start claim_" + CLAIM); self.use("router_setup", session_id="chat-a"); self.dm(U, "early")
        self.clock.ahead += 100; self.use("router_setup", session_id="chat-a")   # with its picture
        self.events = subscribe(self.app, "@bot" + BOT, self.mcp); T.wait_for(lambda: self.events, "what already waits")
        self.assertEqual(self.after(140), 0); self.assertEqual(self.after(15), 1)
        for n, chat in enumerate(("chat-a", "chat-b"), 2):
            self.use("next_events"); self.answers(); self.held(f"next {n}"); self.takes(f"next {n}")
            self.use("router_setup", session_id=chat, take_over=True)
            if chat == "chat-b":
                self.app.EVENTS.revoked.clear(); self.events = subscribe(self.app, "@bot" + BOT, self.mcp)
            self.held(f"then {n}"); self.assertEqual(self.after(145), n - 1); self.assertEqual(self.after(10), n)

    def test_a_chat_that_subscribes_gets_its_own_time(self):
        """The messages waited for the chat before it, whose event went out long ago."""
        self.listening(); self.hears_no_actions(); self.event("first"); self.clock.ahead += 140; n = len(self.events)
        for sid in list(self.app.EVENTS.subs): self.app.EVENTS.subs.pop(sid)
        self.events = subscribe(self.app, "@bot" + BOT, self.mcp); T.wait_for(lambda: self.events, "the event for the new listener")
        self.assertEqual(self.after(140), 0); self.assertEqual(self.after(15), 1)


class TestBusyWorkChat(TestBusyDots):
    """A Work chat that subscribed to the bot's events."""
    UA, NAME = CODEX_UA, "ChatGPT"


class TestBusyDotsOnWhatsApp(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=2); self.addCleanup(self.wa.shutdown)
        self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!"}
        super().setUp(); self.key = self.wa.agent(777, name="Ann")

    def test_a_busy_chat_is_not_reported_and_a_silent_one_is(self):
        """And no note comes before the alert. WhatsApp can't edit it, so it comes again only after Dots wrote."""
        clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30); t = self.app.start_whatsapp_bot("wa777", keys=[self.key])
        call = lambda tool, **a: t.call_tool(tool, a, lambda: None, "chatgpt")
        said = lambda: len([b for b in self.wa.sent(self.key) if b.get("type") == "text" and "Dots didn't pick up new messages" in b["text"]["body"]])
        self.wa.say(self.key, "hi"); T._until(t.owner); call("router_setup", session_id="chatgpt:dot", agent="dot")
        self.accounts.still_theirs = lambda grant, bot: True
        events = subscribe(self.app, "wa777", lambda method, p: {"result": self.app.EVENTS.subscribe({"id": "g", "user": "u", "bots": ["wa777"]}, p)})
        def event(text):   # no start's loop runs here, so the test looks for what's new itself
            t.linger_due = 0.0; self.wa.say(self.key, text)
            T.wait_for(lambda: t.event_tick() or events and text in events[-1]["answer"], "the event"); return events[-1]["batch"]
        def after(s): clock.ahead += s; t.event_tick(); t._watchdog_tick(); return said()
        self.assertTrue(call("send", chat="777", text="on it", batch=event("a long task")).startswith("sent")); event("and this")
        self.assertEqual(after(160), 0); self.assertIsNone(t.away_note()); self.assertEqual(after(730), 0); self.assertEqual(after(20), 1); self.assertTrue(t.away_note())
        self.assertIn("and this", call("next_events")); self.assertTrue(call("next_events").startswith("NO ACTIONS")); event("idle now"); self.assertEqual(after(155), 1)
        self.assertIn("idle now", call("next_events")); self.assertTrue(call("send", chat="777", text="here").startswith("sent")); self.assertTrue(call("next_events").startswith("NO ACTIONS")); event("and now?"); self.assertEqual(after(155), 2)


if __name__ == "__main__":
    unittest.main()
