"""Dots is set up in two steps: router_setup, then a subscription to the bot's messages. Only the second lets a message wake it, and
some Dots never do it. So "I'm ready" waits for it, and the owner hears what's missing when it doesn't come."""
import json, os, sys, threading, time, types, unittest
from unittest import mock

import inside as T
import setups
from fake_whatsapp import FakeWhatsApp
from setups import BOT, DOT_UA, OWNER

READY, STARTING, MISSING = "🟢 I'm ready. ", "⏳ Almost there: Dots is starting to listen", "⚠️ Dots is connected, but new messages to this bot don't reach it yet"
ENDED = "⚠️ Dots no longer gets new messages to this bot"
KEEPS = "⚠️ Dots keeps disconnecting from this bot"
HELP = {"text": "💬 I need help", "url": f"https://t.me/helper_bot?start=help_{BOT}"}
SUBSCRIBE = {"name": "bot.inbox", "delivery": {"mode": "webhook", "url": "https://8.8.8.8/a", "secret": "whsec_" + "MDEy" * 8}}


def chatgpt(events):
    """ChatGPT's side of the events: it takes them all, and echoes the challenge."""
    def post(url, secret, sid, msg_id, body, timeout=10):
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        events.append(b["data"].get("answer") or b["data"]["summary"]); return 200, b""
    return post
BACK = "🟢 I was disconnected, and now I'm connected again. All good."


class TestDotsReady(setups.OwnBot, unittest.TestCase):
    AGENT = "dot"

    def setUp(self):
        super().setUp(); self.dm(OWNER, "/start claim_" + setups.CLAIM); self.events = []; self.app.EVENTS.post = chatgpt(self.events); self.clock = T.Clock(sys.modules["server.bot"])
        self.t = self.app.BOTS[BOT]; self.tg.calls.clear()

    def use(self, tool, **a): return self.ucall(DOT_UA, tool, **a)[0]
    def sets_up(self): self.assertTrue(self.use("router_setup", session_id="dot").startswith(("RUNNING ", "ALREADY_RUNNING ")))
    def subscribes(self, **more): r = self.mcp("events/subscribe", {**SUBSCRIBE, "arguments": {"bot": "@bot" + BOT}, **more}); self.assertIn("result", r); self.settle()
    def settle(self):
        """What now_listening says goes out beside the answer, on a thread that a busy machine can start late."""
        time.sleep(0.3); T.wait_for(lambda: not any("(now_listening)" in t.name for t in threading.enumerate()), "what it says when Dots subscribes")
    def said(self, *starts): return [m["text"] for m in self.tg.by(BOT, "sendMessage") if m["chat_id"] == str(OWNER) and m["text"].startswith(starts or ("🟢", "⚠️", "✅", "⏳"))]
    WORDS = f"Subscribe to Switchboard's bot.inbox event for @bot{BOT}"
    def copied(self, what=MISSING):
        """What a tap copies in the last ⚠️ message: its code blocks, by Telegram's UTF-16 offsets."""
        m = [m for m in self.tg.by(BOT, "sendMessage") + self.tg.by(BOT, "editMessageText") if what in m.get("text", "")][-1]; raw = m["text"].encode("utf-16-le")
        self.assertNotIn("```", m["text"]); ents = json.loads(m["entities"]); self.assertEqual({e["type"] for e in ents}, {"pre"})
        return [raw[2 * e["offset"]:2 * (e["offset"] + e["length"])].decode("utf-16-le") for e in ents]
    def back(self): T.wait_for(lambda: self.owner_sees(BACK), "the note to say that it's back")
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
        with self.app.EVENTS.lock: self.app.EVENTS.subs.clear()   # it ran out, and nobody said so: from now on it can stop
        self.later(4000); self.assertIn("Dots stopped listening", self.said()[-1]); n = len(self.said())
        self.use("next_events"); self.t._watchdog_tick(); self.assertEqual(len(self.said()), n)   # that call doesn't let a message wake it: not back
        self.subscribes(); self.t.event_tick(); self.t._watchdog_tick(); self.assertEqual(len(self.said()), n); self.assertEqual(self.owner_sees("⚠️ Dots stopped"), []); self.back()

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

    # ------------------------------------------------------------ the subscription ends
    def ends(self, **more): self.assertEqual(self.mcp("events/unsubscribe", {**SUBSCRIBE, "arguments": {"bot": "@bot" + BOT}, **more})["result"], {})
    def runs(self):
        """Set up, subscribed and ready, with a message whose event ChatGPT took (200)."""
        self.sets_up(); self.subscribes(); self.assertEqual(len(self.said(READY)), 1); self.dm(OWNER, "hello PLUM-5")
        T.wait_for(lambda: self.events, "the event"); self.assertTrue(self.typing()); self.tg.calls.clear()

    def test_chatgpt_ends_the_subscription(self):
        """Seconds after an event it took. Nothing wakes Dots now: no "typing", the owner hears it once, and what waits is answered after a new one."""
        self.runs(); self.ends(); self.assertFalse(self.typing()); self.assertEqual(self.said(), []); self.assertEqual(self.t.status(), "Dots connected, ⚠️ it no longer gets new messages")
        self.later(5); self.dm(OWNER, "and PLUM-6"); self.assertEqual(self.said(), []); self.assertFalse(self.typing())   # it may only be replacing it
        self.later(6); said = self.said(); self.assertEqual(len(said), 1); self.assertTrue(said[0].startswith(ENDED)); self.assertNotIn("skipped", said[0]); self.assertEqual(self.copied(ENDED), [self.WORDS])
        self.assertEqual(os.listdir(self.t.R.config.TYP), []); self.dm(OWNER, "PLUM-7"); self.assertEqual(self.said(), said)   # just told
        self.later(61); self.dm(OWNER, "PLUM-8"); self.assertEqual(self.said(), said * 2); self.assertFalse(self.typing())
        self.later(4000); self.assertEqual(self.said(), said * 2); self.assertEqual(len(self.events), 1)
        self.subscribes(); self.back(); self.assertEqual(self.said()[2:], []); self.assertEqual(self.t.status(), "Dots listening 🟢")
        T.wait_for(lambda: len(self.events) > 1, "the event with what waited"); self.assertIn("PLUM-5", self.events[1]); self.later(100)
        waits = self.use("next_events"); [self.assertIn(x, waits) for x in ("PLUM-5", "PLUM-6", "PLUM-7", "PLUM-8")]; self.assertEqual(len(self.said()), 2)
        self.ends(); self.later(11); self.assertEqual(len(self.said(ENDED)), 2); self.assertEqual(self.owner_sees(BACK), [])   # it ended again, and Dots wrote nothing in between
        self.subscribes(); self.back(); self.use("send", chat=str(OWNER), text="hi"); self.ends(); self.later(11); self.assertEqual(len(self.said(ENDED)), 3); self.assertEqual(self.owner_sees(BACK), [])   # a new one, in place of the last

    # ------------------------------------------------------------ it ends again and again
    def has_support(self): self.t.support_fn = lambda: "helper_bot"   # as the hosted service sets it

    def buttons(self, what=KEEPS):
        """The buttons under each message with these words."""
        return [json.loads(p["reply_markup"])["inline_keyboard"] if "reply_markup" in p else None for _, _, p in self.tg.calls if what in str(p.get("text"))]

    def cut(self, n=1):
        """ChatGPT ends it n times: each time seconds after an event it took, that Dots never picked up. Dots is told to subscribe in between."""
        for _ in range(n):
            if not self.t.events_on(): self.subscribes()
            n = len(self.events); self.clock.ahead += 61; self.dm(OWNER, "hello PLUM-9"); self.clock.ahead += 301; self.t.event_tick()
            T.wait_for(lambda: len(self.events) > n, "the event"); self.tg.calls.clear(); self.ends(); self.later(11)

    def test_a_subscription_that_keeps_being_ended(self):
        """The second time, the owner is asked what ChatGPT shows, with a button to our support. Everywhere where they'd hear to subscribe."""
        self.has_support(); self.sets_up(); self.subscribes(); self.cut(); self.assertEqual(len(self.said(ENDED)), 1); self.assertEqual(self.said(KEEPS), [])
        self.cut(); said = self.said(); self.assertEqual(len(said), 1); self.assertTrue(said[0].startswith(KEEPS)); self.assertNotIn("Subscribe to", said[0]); self.assertIn("open Scheduled (chatgpt.com/scheduled)", said[0]); self.assertTrue(said[0].endswith("\n\n💬 Tell us what you see, and we'll help.")); self.assertEqual(self.buttons(), [[[HELP]]])
        self.assertEqual(self.t.status(), "Dots connected, ⚠️ it no longer gets new messages"); self.assertEqual(os.listdir(self.t.R.config.TYP), [])   # no "typing"
        self.t = self.restart(); self.has_support(); self.later(400); self.assertEqual(self.said(), said)   # once, also after a restart
        self.clock.ahead += 61; self.dm(OWNER, "PLUM-10"); self.assertEqual(self.said(), said * 2)
        n = len(self.tg.calls); self.dm(OWNER, "/start"); self.assertIn(KEEPS, str(self.tg.calls[n:])); self.assertEqual(self.buttons(), [[[HELP]]] * 3)
        self.cut(); self.assertEqual((len(self.owner_sees(KEEPS)), self.said(KEEPS)), (1, []))   # the same message: they had Dots subscribe all the same
        self.sets_up(); self.subscribes(); self.cut(); self.assertEqual(len(self.owner_sees(KEEPS)), 1)   # set up again by the same Dots: that didn't help either
        self.t.t_router_setup("chatgpt:k7", agent="codex", app="codex", take_over=True); self.assertIsNone(self.t.away_note()); self.assertIn("PLUM-9", self.use("next_events"))   # Codex takes what waited
        self.t.t_router_setup("chatgpt:dot", agent="dot", take_over=True); self.subscribes(); self.cut(); self.assertEqual((len(self.owner_sees(ENDED)), self.owner_sees(KEEPS)), (1, []))   # moved back: it starts over

    def test_the_button_everywhere_else(self):
        """With the first group's question it goes under that one's buttons. Told another way (tell_through), it's a line that with_code makes a button of."""
        self.has_support(); self.sets_up(); self.subscribes(); self.cut(2); self.tg.calls.clear()
        self.t.R.handler._welcome("-57", "Fam", "Ann", str(OWNER), {}, admin=True); rows = self.buttons()[0]
        self.assertEqual(([b["text"] for b in rows[0]], rows[1:]), (["Mention 💬", "Smart 🧠"], [[HELP]])); self.assertNotIn("t.me/", self.tg.by(BOT, "sendMessage")[-1]["text"])
        told = []; self.t.tell_through = lambda t, text, **more: told.append(text) or True
        self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"; self.t.outage.next_is_new(); self.cut(); self.assertEqual(len(told), 1)
        self.assertTrue(told[0].endswith(f"we'll help.\n\n💬 I need help: {HELP['url']}")); self.tg.refuse = ()

    def test_a_server_without_a_support(self):
        """Your own server: there's nobody to write to, so it goes on saying how to subscribe again."""
        self.sets_up(); self.subscribes()
        for _ in range(3): self.cut(); self.assertEqual((len(self.owner_sees(ENDED)), self.owner_sees(KEEPS)), (1, [])); self.assertEqual(self.copied(ENDED), [self.WORDS])

    def test_only_the_owner_hears_that_it_ended(self):
        """In their own chat. A group hears nothing, and someone the owner let in only that the owner has to fix it."""
        self.has_support(); self.sets_up(); self.subscribes(); a = self.t.R.access.load(); a["allowFrom"].append("77"); self.t.R.access.save(a)
        others = lambda: [(m["chat_id"], m["text"]) for m in self.tg.by(BOT, "sendMessage") if m["chat_id"] != str(OWNER)]
        for start in (ENDED, KEEPS):
            self.cut(); self.assertEqual(len(self.said(start)), 1); self.clock.ahead += 61
            for uid in (OWNER, 77): [self.dm(uid, x, id=-57, type="group", title="Fam") for x in ("@bot3001 hi", "/start@bot3001", "Start Switchboard")]
            self.assertEqual([p for _, _, p in self.tg.calls if str(p.get("chat_id")) == "-57" and "⚠️" in str(p)], [])   # whatever it is sent with
            self.assertEqual(others(), []); [self.dm(77, x) for x in ("hi", "/start")]
            self.assertEqual(len(others()), 2); [self.assertTrue(c == "77" and x.startswith("⏳ I can't answer right now: my owner has to fix")) for c, x in others()]

    def test_what_does_not_count_as_ended_again(self):
        """Dots picked up an event in between, nothing waited for it, it only replaced its subscription, or its connection is a new one."""
        def once(): self.assertEqual((len(self.owner_sees(ENDED)), self.owner_sees(KEEPS)), (1, []))
        self.has_support(); self.sets_up(); self.subscribes(); self.cut(); once(); self.subscribes(); self.t.take_event(self.t._new_batch(self.t._held_answer())); self.assertFalse(self.t._held_answer()); self.cut(); once()
        self.subscribes(); self.use("next_events"); self.tg.calls.clear(); self.ends(); self.later(11); once()   # nothing waited
        self.subscribes(); self.dm(OWNER, "PLUM-11"); self.t.event_tick(); self.tg.calls.clear()
        self.ends(); self.subscribes(); self.later(100); self.assertEqual(self.said(ENDED, KEEPS), []); self.assertEqual(self.ready_file().get("events_cut"), 1)   # replaced
        self.t.reconnect(); self.app.EVENTS.connected_again(BOT, "another"); self.sets_up(); self.subscribes(); self.cut(); once()

    def test_messages_read_when_the_person_writes_to_dots(self):
        """"continue" has Dots fetch what waited (next_events). That doesn't say that an event ever woke it, so the next end counts."""
        self.has_support(); self.sets_up(); self.subscribes(); self.cut(); self.use("next_events"); self.cut(); self.assertEqual(len(self.said(KEEPS)), 1)

    def test_an_event_without_the_messages(self):
        """bot.message, or a long block: Dots fetches them with next_events, so nothing says whether the event woke it. The usual words."""
        old = {"name": "bot.message"}; self.has_support(); self.sets_up()
        for _ in range(3): self.subscribes(**old); self.clock.ahead += 61; self.dm(OWNER, "PLUM-12"); self.t.event_tick(); self.tg.calls.clear(); self.ends(**old); self.later(11); self.assertEqual((len(self.owner_sees(ENDED)), self.owner_sees(KEEPS)), (1, []))
        with mock.patch.object(sys.modules["server.connector.mcp_events"], "ANSWER_MAX", 10):
            for _ in range(3): self.subscribes(); self.tg.calls.clear(); self.ends(); self.later(11); self.assertEqual((len(self.owner_sees(ENDED)), self.owner_sees(KEEPS)), (1, []))

    def test_what_is_reported_about_it(self):
        """How long it lasted, that the owner was told, and that it's back. One that is only replaced has no "told", another subscription that goes on
        has nothing, and a chat that may loop has its end only."""
        got = []; self.app.reports.listen(types.SimpleNamespace(subscription=lambda *a: got.append(a))); self.addCleanup(self.app.reports.listen); steps = lambda: [a[3:] for a in got]
        self.runs(); self.assertEqual(got, []); self.later(100); self.app.EVENTS.subs[next(iter(self.app.EVENTS.subs))]["since"] -= 600
        self.ends(); self.assertEqual([a[:4] for a in got], [(str(OWNER), BOT, "Dots", "ended")]); self.assertAlmostEqual(got[0][4], 600, delta=5)
        self.later(11); self.later(400); self.subscribes(); self.assertEqual([s for s, _ in steps()], ["ended", "told", "unheard", "back"]); self.assertAlmostEqual(steps()[1][1], 11, delta=3); self.assertAlmostEqual(steps()[2][1], 11, delta=3); self.assertAlmostEqual(steps()[3][1], 411, delta=5)
        got.clear(); self.ends(); self.subscribes(); self.assertEqual([s for s, _ in steps()], ["ended", "back"]); got.clear()
        self.subscribes(delivery={**SUBSCRIBE["delivery"], "url": "https://8.8.8.8/b"}); self.ends(); self.later(100); self.assertEqual(got, [])
        self.t.t_router_setup("chatgpt:k7", agent="codex", take_over=True); self.subscribes(delivery={**SUBSCRIBE["delivery"], "url": "https://8.8.8.8/c"})
        self.ends(delivery={**SUBSCRIBE["delivery"], "url": "https://8.8.8.8/c"}); self.later(100); self.assertEqual([(a[2], a[3]) for a in got], [("ChatGPT", "ended")])

    def reported(self):
        got = []; self.app.reports.listen(types.SimpleNamespace(subscription=lambda *a: got.append(a[3]))); self.addCleanup(self.app.reports.listen); return got
    def came(self, **d):
        with open(self.t.W.INBOX, "a") as f: f.write(json.dumps({"chat_id": OWNER, "user_id": OWNER, "from": "U", "message_id": 900, "text": "x", **d}) + "\n")
    def picks_up(self): self.t.take_event(self.t._new_batch(self.t._held_answer())); self.assertFalse(self.t._held_answer())

    def test_a_dots_that_never_heard_anything_is_reported_at_once(self):
        """An event took the message, Dots never picked it up, and the subscription ended: each time, once per end."""
        got = self.reported(); self.runs()
        for _ in range(2):
            self.ends(); self.later(11); self.later(400); self.dm(OWNER, "anyone?"); self.later(30); self.assertEqual(got, ["ended", "told", "unheard"])
            n = len(self.events); self.subscribes(); self.t.event_tick(); T.wait_for(lambda: len(self.events) > n, "what waited"); got.clear()

    def test_when_it_is_not_known_that_no_event_woke_it(self):
        """A bot from before this was recorded, an event without the messages in it, and a Dots that was picked again in a sign-in: what waits is for
        somebody else in a smart group, so there's nothing to report."""
        old = {"name": "bot.message"}; self.sets_up(); self.t.R.access.save({**self.t.R.access.load(), "groups": {"-57": {}}, "groupMode": "smart"}); got = self.reported()
        def cut(**sub):
            self.subscribes(**sub); got.clear(); self.came(chat_id=-57, maybe_for_you=True); self.t.event_tick(); self.assertTrue(self.t._held_answer()); self.ends(**sub); self.later(11); return got
        self.assertEqual(cut(**old), ["ended", "told"]); self.assertEqual(cut(), ["ended", "told", "unheard"])
        with self.t.R.state.editing("cloud_ready.json") as r: r.pop("events_never")
        self.assertEqual(cut(), ["ended", "told"]); self.subscribes(); self.t.reconnect(); self.app.EVENTS.connected_again(BOT, "another"); self.sets_up(); self.assertEqual(cut(), ["ended", "told"])

    def test_an_end_is_reported_as_waiting_once_somebody_waits(self):
        """Dots had worked, and nobody writes: its owner may have ended it for the night. Then a person writes, and it's reported, once."""
        got = self.reported(); self.runs(); self.picks_up(); self.ends(); self.later(11); self.later(4000); self.assertEqual(got, ["ended", "told"])
        self.t = self.restart(); self.app.reports.listen(types.SimpleNamespace(subscription=lambda *a: got.append(a[3]))); self.later(60); self.assertEqual(got, ["ended", "told"])
        self.dm(OWNER, "/status"); self.later(30); self.assertEqual(got, ["ended", "told"])   # answered here
        self.dm(OWNER, "good morning"); self.later(30); self.later(400); self.dm(OWNER, "hello?"); self.later(30); self.assertEqual(got, ["ended", "told", "waits"])
        self.subscribes(); self.use("next_events"); self.use("send", chat=str(OWNER), text="hi"); got.clear()
        self.ends(); self.subscribes(); self.assertEqual(got, ["ended", "back"]); got.clear()   # only replaced
        self.dm(OWNER, "PLUM-7"); self.t.event_tick(); self.ends(); self.later(11); self.assertEqual(got, ["ended", "told", "waits"])   # it waited when it ended

    def test_who_does_not_wait_after_an_end(self):
        """Another bot, somebody in a smart group who didn't ask this bot, a reaction to nothing: no answer is due. A message taken back with /stop isn't either."""
        self.sets_up(); self.subscribes(); self.t.R.access.save({**self.t.R.access.load(), "groups": {"-57": {}}, "groupMode": "smart"}); got = self.reported()
        came = self.came
        self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event"); self.picks_up()
        came(chat_id=-57, maybe_for_you=True); self.t.event_tick(); self.assertTrue(self.t._held_answer())   # sent to it, and not picked up
        self.ends(); self.later(11); self.assertEqual(got, ["ended", "told"])
        came(chat_id=-57, maybe_for_you=True); came(chat_id=-57, **{"from": "Ann [bot]"}); came(edited=True); came(text="[reaction] 👍"); came(); came(command="stop", text="/stop")
        self.later(30); self.assertEqual(got, ["ended", "told"])
        came(chat_id=-58); came(chat_id=None, group_removed="-58"); self.later(30); self.assertEqual(got, ["ended", "told"])   # the bot has left that group
        came(chat_id=-57); self.later(30); self.assertEqual(got, ["ended", "told", "waits"])

    def test_who_waits_after_an_end(self):
        """Who asked for a group's picture waits too, also when that had been sent to Dots. How long it is since the end, also after Dots set the bot up again without subscribing."""
        self.sets_up(); self.subscribes(); got = []; self.app.reports.listen(types.SimpleNamespace(subscription=lambda *a: got.append(a[3:]))); self.addCleanup(self.app.reports.listen)
        self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event"); self.picks_up(); self.ends(); self.later(3600); self.sets_up(); self.later(3600)
        self.came(chat_id=-57, command="groupphoto"); self.later(30); self.assertEqual([s for s, _ in got], ["ended", "told", "waits"]); self.assertAlmostEqual(got[2][1], 7230, delta=5)
        self.subscribes(); self.t.event_tick(); self.assertIn("GROUP PHOTO TASK -57", self.t._held_answer()); got.clear(); self.ends(); self.later(11); self.assertEqual([s for s, _ in got], ["ended", "told", "waits"])

    def test_an_end_that_an_older_version_told_of(self):
        """It was reported then. An upgrade in between reports nothing, whoever waits."""
        self.runs(); self.ends(); self.later(11)
        with self.t.R.state.editing("cloud_ready.json") as r: r.pop("events_unreported", None)
        self.t = self.restart(); got = self.reported(); self.dm(OWNER, "hello?"); self.later(60); self.assertEqual(got, [])

    def test_the_owner_hears_it_in_seconds(self):
        """Not at the watchdog's next look, which comes every 30 s."""
        self.runs()
        with mock.patch.object(sys.modules["server.bot"], "DOT_GONE_S", 0.5):
            self.ends(); self.assertEqual(self.said(), []); T.wait_for(lambda: self.said(ENDED), "the note"); self.later(400); self.assertEqual(len(self.said()), 1)
            self.subscribes(); self.back(); self.assertEqual(self.said(READY), []); self.tg.calls.clear()
            self.ends(); self.t.reconnect(); time.sleep(0.8); self.assertEqual(self.said(), [])   # picked again meanwhile: its setup says what's missing

    def test_a_subscription_that_is_only_replaced(self):
        """At once, or a new one before the old one ends: the owner hears nothing, and "typing" goes on."""
        self.runs(); other = {"delivery": {**SUBSCRIBE["delivery"], "url": "https://8.8.8.8/b"}}
        with mock.patch.object(sys.modules["server.bot"], "DOT_GONE_S", 0.5):
            self.ends(); self.subscribes(); self.assertTrue(self.typing()); time.sleep(0.6); self.later(100)
            self.subscribes(**other); self.ends(); self.assertTrue(self.typing()); time.sleep(0.6); self.later(100)
            self.assertEqual(self.said(), []); self.assertFalse(self.t.waiting_for_events()); self.assertEqual(self.t.status(), "Dots listening 🟢")
            self.ends(); self.assertTrue(self.t.events_on()); self.ends(**other); T.wait_for(lambda: self.said(ENDED), "the note after the last one")   # (the first was gone: ended twice)

    def test_the_new_one_and_the_end_cross(self):
        """Each is told on a thread of its own: what counts is whether there is one now."""
        self.sets_up(); go = type(self.t).now_listening
        with mock.patch.object(type(self.t), "now_listening", lambda t: None): self.subscribes()
        self.ends(); go(self.t); self.assertEqual(self.said(READY), []); self.assertTrue(self.t.waiting_for_events())
        with mock.patch.object(type(self.t), "events_on", side_effect=[False, True]): self.t.unsubscribed()   # a new one came while it was noted
        self.assertTrue(self.t.waiting_for_events())   # (there is none after all)
        with mock.patch.object(type(self.t), "subscribed", lambda t: None): self.subscribes()
        with mock.patch.object(type(self.t), "events_on", side_effect=[False, True]): self.t.unsubscribed()
        self.assertFalse(self.t.waiting_for_events()); self.assertEqual(self.said(ENDED), [])

    def test_a_restart_after_the_end(self):
        """Before the owner was told: they hear it from the next server, once. A new subscription counts there too."""
        self.runs(); self.ends(); self.t = self.restart(); self.later(5); self.assertEqual(self.said(), []); self.assertFalse(self.typing())
        self.later(6); self.assertEqual(len(self.said(ENDED)), 1); self.t = self.restart(); self.later(400); self.assertEqual(len(self.said()), 1)
        self.subscribes(); self.back(); self.assertEqual(self.said(READY), [])

    def test_a_bot_from_before_whose_subscription_ends(self):
        """Set up by an older version: the same. One that had lost its subscription before the upgrade is told as before."""
        with mock.patch.object(sys.modules["server.bot"], "EVENTS", None): self.sets_up()
        self.subscribes(); self.t = self.restart(); self.tg.calls.clear(); self.later(100); self.assertEqual(self.said(), [])
        self.ends(); self.later(11); self.assertEqual(len(self.said(ENDED)), 1); self.subscribes(); self.back(); self.use("send", chat=str(OWNER), text="hi"); self.tg.calls.clear()
        with self.app.EVENTS.lock: self.app.EVENTS.subs.clear()   # as the older version left it
        self.t = self.restart(); self.later(361); self.assertEqual(self.said(ENDED), []); self.assertEqual(len(self.said()), 1); self.assertIn("Dots stopped listening", self.said()[0])

    def test_what_waited_gets_new_time_with_a_new_subscription(self):
        """The owner was told that Dots didn't pick up a message, and then its subscription ended. With a new subscription the same message goes out
        again: only if Dots doesn't pick it up this time either, they hear that again."""
        missed = "⚠️ Dots didn't pick up new messages"; self.runs(); self.later(151); self.assertEqual(len(self.said(missed)), 1); self.assertFalse(self.typing())
        for n in (1, 2):
            self.ends(); self.later(11); self.clock.ahead += 60; self.tg.calls.clear(); self.subscribes(); self.back(); self.assertEqual(self.said(), [])
            self.t.event_tick(); T.wait_for(lambda: len(self.events) == n + 1, "the event with what waited"); self.assertIn("PLUM-5", self.events[-1])
            self.clock.ahead += 5; self.dm(OWNER, f"PLUM-6{n}"); self.assertEqual(self.said(), []); self.assertTrue(self.typing()); self.assertEqual(self.t.status(), "Dots listening 🟢")
            self.later(140); self.assertEqual(self.owner_sees(missed), []); self.later(11); self.assertEqual(len(self.owner_sees(missed)), 1); self.assertFalse(self.typing())
        self.t = self.restart(); self.later(400); self.assertEqual((len(self.owner_sees(missed)), self.said(missed)), (1, []))   # once

    def test_only_the_owner_hears_that_it_was_missed(self):
        """In their own chat. A group hears nothing, and someone the owner let in only that the owner has to fix it."""
        self.runs(); a = self.t.R.access.load(); a["allowFrom"].append("77"); self.t.R.access.save(a); self.later(151); self.assertEqual(len(self.said("⚠️ Dots didn't pick up")), 1)
        others = lambda: [(m["chat_id"], m["text"]) for m in self.tg.by(BOT, "sendMessage") if m["chat_id"] != str(OWNER)]
        for uid in (OWNER, 77): [self.dm(uid, x, id=-57, type="group", title="Fam") for x in ("@bot3001 hi", "/start@bot3001")]
        self.assertEqual([p for _, _, p in self.tg.calls if str(p.get("chat_id")) == "-57" and "⚠️" in str(p)], [])   # whatever it is sent with
        self.assertEqual(others(), []); [self.dm(77, x) for x in ("hi", "/start")]
        self.assertEqual(len(others()), 2); [self.assertTrue(c == "77" and x.startswith("⏳ I can't answer right now: my owner has to fix")) for c, x in others()]

    def test_set_up_again_after_the_end(self):
        """Dots has the time a setup has, and then it's the setup's last step that is missing."""
        self.runs(); self.ends(); self.sets_up(); self.later(50); self.assertEqual(self.said(), []); self.later(11); self.assertEqual(len(self.said(MISSING)), 1); self.assertEqual(len(self.said()), 1)

    def test_an_end_that_is_not_dots_own(self):
        """A bot that moved, was connected again, was picked again or was let go, and a subscription that had expired: nothing about it."""
        self.runs(); self.app.EVENTS.connected_again(BOT, "another"); self.ends(); self.assertFalse(self.t.waiting_for_events())
        self.subscribes()
        with self.app.EVENTS.lock: [s.update(exp=1) for s in self.app.EVENTS.subs.values()]
        self.ends(); self.assertFalse(self.t.waiting_for_events())
        self.subscribes(); self.t.reconnect(); self.ends(); self.assertFalse(self.t.waiting_for_events()); self.sets_up()
        self.subscribes(); self.t.disconnect(); self.ends(); self.assertFalse(self.t.waiting_for_events()); self.assertEqual(self.said(ENDED), [])

    def test_an_owner_who_cannot_be_told(self):
        """The bot was deleted in Telegram: one try. They never opened it: told when they do, unless Dots subscribed again."""
        self.runs(); self.use("next_events"); self.tg.refuse, self.tg.refuse_why = {"sendMessage", "sendChatAction"}, "Unauthorized"; self.ends(); self.later(11)
        n = len(self.tg.calls); self.later(400); self.assertEqual([m for _, m, _ in self.tg.calls[n:] if m == "sendMessage"], [])
        self.tg.refuse = (); self.subscribes()
        for again in (False, True):
            self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"; self.ends(); self.later(11)
            if again: self.subscribes()
            self.tg.refuse = (); self.tg.calls.clear(); self.clock.ahead += 61; self.dm(OWNER, "hi"); self.assertEqual(len(self.said(ENDED, KEEPS)), 0 if again else 1)
            if not again: self.assertEqual(self.copied(ENDED), [self.WORDS]); self.subscribes()

    def test_a_chat_that_may_loop_instead(self):
        """A Work chat or a Codex thread without events isn't told off for it: it has the time a loop has, and then what a loop's owner hears."""
        for app in (None, "codex"):
            with self.subTest(app=app):
                self.t.t_router_setup("chatgpt:k7" + str(app), agent="codex", app=app, take_over=True); self.subscribes(); self.dm(OWNER, "hello"); self.t.event_tick()
                self.clock.ahead += 1000; self.t.event_tick(); self.tg.calls.clear(); self.ends(); self.later(340); self.assertEqual(self.said(), []); self.assertTrue(self.typing())
                self.t.last_poll = self.clock.time(); self.later(340); self.assertEqual(self.said(), [])   # it loops
                self.later(30); self.assertEqual(len(self.said()), 1); self.assertIn("stopped listening", self.said()[0]); self.assertTrue(self.said()[0].endswith("send:\nkeep answering until I tell you to stop" if app else "send:\ncontinue"))
                self.clock.ahead += 7 * 3600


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
        self.app.EVENTS.unsubscribe({"user": "50"}, {**SUBSCRIBE, "arguments": {"bot": "wa777"}}); self.wa.say(self.key, "PLUM-5"); time.sleep(0.5); t._watchdog_tick(); self.assertEqual(self.said(ENDED), [])
        clock.ahead += 11; t._watchdog_tick(); t._watchdog_tick(); self.assertEqual(len(self.said(ENDED)), 1); self.assertIn("```", self.said(ENDED)[0])
        self.app.EVENTS.subscribe({"user": "50", "id": "g", "bots": ["wa777"]}, {**SUBSCRIBE, "arguments": {"bot": "wa777"}}); T.wait_for(lambda: self.said(BACK), "the bot to say it's back"); self.assertEqual(len(self.said(READY)), 1)   # WhatsApp edits nothing
        t.support_fn = lambda: "helper_bot"; n = len(self.events); t.event_tick(); T.wait_for(lambda: len(self.events) > n, "the event with what waits")
        self.app.EVENTS.unsubscribe({"user": "50"}, {**SUBSCRIBE, "arguments": {"bot": "wa777"}}); clock.ahead += 11; t._watchdog_tick()   # again: WhatsApp has no such button, so the link is in the text
        self.assertEqual(len(self.said(KEEPS)), 1); self.assertIn("💬 I need help: https://t.me/helper_bot?start=help_wa777", self.said(KEEPS)[0])


if __name__ == "__main__":
    unittest.main()
