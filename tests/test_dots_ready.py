"""Dots is set up in two steps: router_setup, then a subscription to the bot's messages. Only the second lets a message wake it, and
some Dots never do it. So "I'm ready" waits for it, and the owner hears what's missing when it doesn't come."""
import json, sys, time, unittest
from unittest import mock

import inside as T
import setups
from fake_whatsapp import FakeWhatsApp
from setups import BOT, DOT_UA, OWNER

READY, STARTING, MISSING = "🟢 I'm ready. ", "⏳ Almost there: Dots is starting to listen", "⚠️ Dots is connected, but new messages to this bot don't reach it yet"
SUBSCRIBE = {"name": "bot.inbox", "delivery": {"mode": "webhook", "url": "https://8.8.8.8/a", "secret": "whsec_" + "MDEy" * 8}}


def chatgpt(events):
    """ChatGPT's side of the events: it takes them all, and echoes the challenge."""
    def post(url, secret, sid, msg_id, body, timeout=10):
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        events.append(b["data"]["answer"]); return 200, b""
    return post


class TestDotsReady(setups.OwnBot, unittest.TestCase):
    AGENT = "dot"

    def setUp(self):
        super().setUp(); self.dm(OWNER, "/start claim_" + setups.CLAIM); self.events = []; self.app.EVENTS.post = chatgpt(self.events); self.clock = T.Clock(sys.modules["server.bot"])
        self.t = self.app.BOTS[BOT]; self.tg.calls.clear()

    def use(self, tool, **a): return self.ucall(DOT_UA, tool, **a)[0]
    def sets_up(self): self.assertTrue(self.use("router_setup", session_id="dot").startswith(("RUNNING ", "ALREADY_RUNNING ")))
    def subscribes(self, **more): r = self.mcp("events/subscribe", {**SUBSCRIBE, "arguments": {"bot": "@bot" + BOT}, **more}); self.assertIn("result", r); self.settle()
    def settle(self): time.sleep(0.3)   # what now_listening says goes out beside the answer
    def said(self, *starts): return [m["text"] for m in self.tg.by(BOT, "sendMessage") if m["chat_id"] == str(OWNER) and m["text"].startswith(starts or ("🟢", "⚠️", "✅", "⏳"))]
    WORDS = f"Subscribe to Switchboard's bot.inbox event for @bot{BOT}"
    def copied(self):
        """What a tap copies in the last ⚠️ message: its code blocks, by Telegram's UTF-16 offsets."""
        m = [m for m in self.tg.by(BOT, "sendMessage") if MISSING in m.get("text", "")][-1]; raw = m["text"].encode("utf-16-le")
        self.assertNotIn("```", m["text"]); ents = json.loads(m["entities"]); self.assertEqual({e["type"] for e in ents}, {"pre"})
        return [raw[2 * e["offset"]:2 * (e["offset"] + e["length"])].decode("utf-16-le") for e in ents]
    def later(self, s):
        self.clock.ahead += s
        for _ in range(2): self.t._watchdog_tick()
    def typing(self):
        n = len(self.tg.by(BOT, "sendChatAction")); self.t.R.messenger._REFRESHED.clear(); self.t.R.messenger.activity_tick(str(OWNER)); return len(self.tg.by(BOT, "sendChatAction")) > n
    def ready_file(self): return self.t.R.state.read_json("cloud_ready.json", {})

    def test_ready_comes_with_the_subscription_once(self):
        self.sets_up(); self.later(20); self.assertEqual(self.said(), []); self.assertEqual(self.t.status(), "Dots connected, setting up…")
        self.subscribes(); self.assertEqual(self.said(), [READY + "Dots is listening: say hi!"]); self.assertEqual(self.t.status(), "Dots listening 🟢"); self.assertIsNone(self.t.away_note())
        self.subscribes(); self.sets_up(); self.later(200); self.subscribes(); self.settle(); self.assertEqual(len(self.said()), 1)   # renewed, and set up again for its picture

    def test_the_owner_hears_once_what_is_missing(self):
        self.sets_up(); self.later(59); self.assertEqual(self.said(), []); self.later(2)
        said = self.said(); self.assertEqual(len(said), 1); self.assertTrue(said[0].startswith(MISSING)); self.assertIn(f"send:\nSubscribe to Switchboard's bot.inbox event for @bot{BOT}\n\n", said[0]); self.assertEqual(self.copied(), [self.WORDS])
        self.assertIn("⚠️ new messages don't reach it yet", self.t.status())
        for _ in range(3): self.use("next_events"); self.later(400)   # it was "continued", and still nothing wakes it: it never listened, so it didn't stop and isn't back
        self.sets_up(); self.later(400); self.assertEqual(self.said(), said)
        self.subscribes(); self.later(60); self.assertEqual(self.said()[1:], [READY + "Dots is listening: say hi!"])
        self.app.EVENTS.unsubscribe({"user": next(iter(self.app.EVENTS.subs.values()))["user"]}, {**SUBSCRIBE, "arguments": {"bot": "@bot" + BOT}})   # from now on it can stop
        self.later(4000); self.assertIn("Dots stopped listening", self.said()[-1]); n = len(self.said())
        self.use("next_events"); self.t._watchdog_tick(); self.assertEqual(len(self.said()), n)   # that call doesn't let a message wake it: not back
        self.subscribes(); self.t.event_tick(); self.t._watchdog_tick(); self.assertEqual(self.said()[n:], ["✅ Dots is back and listening again."])

    def test_what_is_written_before_it_subscribed(self):
        """Each says that Dots isn't listening yet, nothing shows "typing", and the messages go out as an event once it subscribes."""
        self.sets_up(); self.dm(OWNER, "hello PLUM-1"); self.dm(OWNER, "anyone?"); self.assertEqual([x[:len(STARTING)] for x in self.said()], [STARTING]); self.assertFalse(self.typing())
        self.dm(OWNER, "/start"); self.assertIn("Dots is starting to listen", str(self.tg.calls)[-3000:])
        self.later(61); self.assertEqual(len(self.said(MISSING)), 1); self.dm(OWNER, "still PLUM-2"); self.assertEqual(len(self.said(MISSING)), 1)   # just told
        n = len(self.tg.calls); self.dm(OWNER, "/start"); self.assertIn("send:\n```\n" + self.WORDS + "\n```", "\n".join(str(v) for _, _, p in self.tg.calls[n:] for v in p.values()).replace("\\n", "\n"))
        self.clock.ahead += 61; self.dm(OWNER, "and PLUM-3"); self.assertEqual(len(self.said(MISSING)), 2); self.assertEqual(self.copied(), [self.WORDS]); self.assertFalse(self.typing())
        def join(gid):
            self.arrives(my_chat_member={"date": int(time.time()), "chat": {"id": gid, "type": "group", "title": "Fam 🏡 <b>`x`"}, "from": {"id": OWNER, "first_name": "U"},
                                         "old_chat_member": {"status": "left", "user": {"id": int(BOT)}}, "new_chat_member": {"status": "member", "user": {"id": int(BOT)}}})
            T._until(lambda: any(m["chat_id"] == str(gid) for m in self.tg.by(BOT, "sendMessage")), "the hello"); T._until(lambda: self.said("✅ You added me"), "the owner's note"); return self.said("✅ You added me")[-1]
        out = join(-55); self.assertIn(MISSING, out); self.assertIn("“Fam 🏡 <b>`x`”", out); self.assertEqual(self.copied(), [self.WORDS]); self.assertNotIn("ready there", out)
        self.assertEqual(self.events, []); self.subscribes(); self.assertEqual(len(self.said(READY)), 1)
        T.wait_for(lambda: self.events, "the event with what waited"); [self.assertIn(x, self.events[0]) for x in ("PLUM-1", "PLUM-2", "PLUM-3")]; self.assertTrue(self.typing())

    def test_a_restart_in_between(self):
        """The wait goes on, with new time for Dots; what was told isn't told again; and a subscription that came just before the end counts."""
        self.sets_up(); self.later(50); self.t = self.restart(); self.later(30); self.assertEqual(self.said(), [])
        self.later(40); self.assertEqual(len(self.said(MISSING)), 1); self.t = self.restart(); self.later(400); self.assertEqual(len(self.said()), 1)
        with mock.patch.object(type(self.t), "subscribed", lambda t: None): self.subscribes()   # the server went before it said so
        self.t = self.restart(); self.t._watchdog_tick(); self.t._watchdog_tick(); self.assertEqual(len(self.said(READY)), 1)

    def test_a_bot_that_was_ready_already(self):
        """Set up by the version before: an upgrade says nothing, with a subscription or without. Set up again, it keeps its mark."""
        with mock.patch.object(sys.modules["server.bot"], "EVENTS", None): self.sets_up()   # as that version left it
        self.assertEqual(len(self.said(READY)), 1); self.assertNotIn("events_pending", self.ready_file())
        self.tg.calls.clear(); self.t = self.restart(); self.later(100); self.assertEqual(self.said(), [])
        self.sets_up(); self.later(20); self.subscribes(); self.later(100); self.assertEqual(self.said(), [])

    def test_picked_again_in_a_sign_in(self):
        """It has to subscribe anew, and its earlier subscription, renewed meanwhile, doesn't make it ready."""
        self.sets_up(); self.later(61); self.t.reconnect(); self.assertFalse(self.t.waiting_for_events()); self.tg.calls.clear()
        self.subscribes(); self.later(100); self.assertEqual(self.said(), [])
        self.app.EVENTS.connected_again(BOT, "another"); self.sets_up(); self.later(30); self.assertEqual(self.said(), [])   # its time starts over
        self.later(31); self.assertEqual(len(self.said(MISSING)), 1); self.subscribes(); self.assertEqual(len(self.said(READY)), 1)

    def test_an_expired_subscription_made_again(self):
        self.sets_up(); self.subscribes(ttlMs=60_000); self.tg.calls.clear()
        with self.app.EVENTS.lock: [s.update(exp=1) for s in self.app.EVENTS.subs.values()]
        self.sets_up(); self.later(61); self.assertEqual(len(self.said(MISSING)), 1); self.subscribes(); self.assertEqual(len(self.said(READY)), 1)

    def test_who_does_not_wait(self):
        """Other ChatGPT chats may loop, a server without events has nothing to subscribe to, and another agent that takes over isn't Dots."""
        self.t.t_router_setup("chatgpt:k7", agent="codex"); self.assertEqual(len(self.said(READY)), 1); self.t.reconnect()
        with mock.patch.object(sys.modules["server.bot"], "EVENTS", None): self.sets_up(); self.assertEqual(len(self.said(READY)), 2)
        self.t.reconnect(); self.sets_up(); self.assertTrue(self.t.waiting_for_events())
        with mock.patch.object(sys.modules["server.bot"], "EVENTS", None): self.t._watchdog_tick()   # turned off while it waited
        self.assertEqual(len(self.said(READY)), 3); self.t.reconnect(); self.sets_up()
        self.t.t_router_setup("chatgpt:k7", agent="codex", take_over=True); self.assertFalse(self.t.waiting_for_events()); self.assertEqual(len(self.said(READY)), 4); self.assertEqual(self.said(MISSING), [])

    def test_an_owner_who_never_opened_the_bot(self):
        """What's missing is told when they open it, unless it's no longer true."""
        for subscribed in (False, True):
            self.t.reconnect(); self.app.EVENTS.subs.clear(); self.sets_up(); self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"; self.later(61)
            if subscribed: self.subscribes()
            self.tg.refuse = (); self.tg.calls.clear(); self.clock.ahead += 61; self.dm(OWNER, "hi"); self.assertEqual(len(self.said(MISSING)), 0 if subscribed else 1)
            if not subscribed: self.assertEqual(self.copied(), [self.WORDS])


class TestDotsReadyOnWhatsApp(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3); self.addCleanup(self.wa.shutdown); self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!"}
        super().setUp(); self.accounts.still_theirs = lambda grant, bid: True
        self.key = self.wa.agent(777, name="Ann"); self.events = []; self.app.EVENTS.post = chatgpt(self.events)

    def said(self, start): return [x for x in map(str, self.wa.sent(self.key)) if start in x]

    def test_the_same_there(self):
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); clock = T.Clock(sys.modules["server.bot"]); self.wa.say(self.key, "hi"); T.wait_for(lambda: self.wa.sent(self.key), "the first note")
        t.t_router_setup("chatgpt:dot", agent="dot"); time.sleep(0.3); self.assertEqual(self.said(READY), [])
        self.wa.say(self.key, "hello PLUM-4"); T.wait_for(lambda: self.said(STARTING), "the note on a message")
        clock.ahead += 61; t._watchdog_tick(); t._watchdog_tick(); self.assertEqual(len(self.said(MISSING)), 1); self.assertIn("```", self.said(MISSING)[0])
        clock.ahead += 400; t._watchdog_tick(); self.assertEqual(self.said("stopped listening") + self.said("back and listening"), [])
        self.app.EVENTS.subscribe({"user": "50", "id": "g", "bots": ["wa777"]}, {**SUBSCRIBE, "arguments": {"bot": "wa777"}})
        T.wait_for(lambda: self.said(READY), "the bot to say it's ready"); t._watchdog_tick(); self.assertEqual(len(self.said(READY)), 1)
        self.assertEqual(self.said("stopped listening") + self.said("back and listening"), [])   # the wait was no outage
        t.event_tick(); T.wait_for(lambda: self.events, "the event with what waited"); self.assertIn("PLUM-4", self.events[0])


if __name__ == "__main__":
    unittest.main()
