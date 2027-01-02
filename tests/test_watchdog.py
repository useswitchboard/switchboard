"""The bot's owner hears when nobody listens: one message per outage, which says so when somebody listens again and when nobody does
once more (server/outage.py, test_outage.py). Not after a restart."""
import os, time, unittest, urllib.error

import setups
from server.apps.replies import Told  # noqa: E402
from setups import BOT, OWNER

BACK = "🟢 I was disconnected, and now I'm connected again. All good."


class TestWatchdog(setups.OwnBot, unittest.TestCase):
    def bot_says(self):
        return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER)]

    def set_up_day_one(self):
        """A new bot and its session (session_A), chatting; then the session dies."""
        t = self.set_up(); self.dm(OWNER, "hello")
        self.assertIn("ANSWER", self.call("next_events", wait_s=2, mcp_tool_timeout="2400000"))
        self.assertEqual(self.bot_says().count("🟢 I'm ready. Claude is listening: say hi!"), 1)
        return t

    def test_restart_is_not_back(self):
        t = self.set_up_day_one()
        t.last_poll = time.time() - 3600; t._watchdog_tick()
        self.assertTrue(self.bot_says()[-1].startswith("⚠️"))
        t.last_poll = 0.0; t.watch = {"since": time.time()}   # a deploy: nothing has polled this server yet
        t._watchdog_tick()
        self.assertEqual(self.owner_sees(BACK), [])
        t.last_poll = time.time(); t._watchdog_tick()           # the router really polls
        self.assertEqual(self.owner_sees(BACK, "⚠️"), [BACK])

    def test_each_outage_is_told(self):
        """Once per outage, not once per session: back, then down again, its message says it again. A new one follows once the agent wrote."""
        t = self.set_up_day_one()
        def alerts(): return ["down" if m.startswith("⚠️") else "back" for m in self.owner_sees("⚠️", BACK)]
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down"])   # one outage: told once
        t.last_poll = time.time(); t._watchdog_tick()
        self.assertEqual(alerts(), ["back"]); edits = len(self.tg.by(BOT, "editMessageText")); t._watchdog_tick(); self.assertEqual(len(self.tg.by(BOT, "editMessageText")), edits)
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down"]); t.last_poll = time.time(); t._watchdog_tick(); self.assertEqual(alerts(), ["back"])   # all of it in one message
        self.call("send", chat=str(OWNER), text="hello"); t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down"]); self.assertEqual(len([m for m in self.bot_says() if m.startswith("⚠️")]), 2)   # a new message, in place of the one before

    def test_a_session_on_its_alarm_is_not_an_outage(self):
        """A session that ended its turn wakes from send_later over 6 minutes after its last call. The gaps are from a real one."""
        t = self.set_up_day_one(); alerts = lambda: [m for m in self.bot_says() if m.startswith(("⚠️", "✅"))]
        for gap in (369, 367, 367, 378, 379, 367, 357, 370):
            t.last_poll = time.time() - gap; t._watchdog_tick()
            t.last_poll = time.time(); t._watchdog_tick()
        self.assertEqual(alerts(), [])
        t.last_poll = time.time() - 590; t._watchdog_tick(); self.assertEqual(alerts(), [])
        t.last_poll = time.time() - 601; t._watchdog_tick(); self.assertEqual(len(alerts()), 1)   # it really stopped

    def test_only_claude_in_the_cloud_gets_the_longer_wait(self):
        t = self.set_up_day_one(); t.last_poll = time.time() - 400
        for sid, silent in (("session_A", False), ("chatgpt:k7", True), ("grokbuild:k7", True), ("claude-computer:k7", True)):
            with self.subTest(sid=sid):
                with t.R.state.editing(t.R.state.ROUTER) as r: r["session_id"] = sid
                self.assertEqual(t.went_silent(), silent)

    def test_told_down_and_replaced_there_is_no_back(self):
        """The router that stopped never comes back: another one took over. The new one isn't down before its first poll
        either, however long the server has been up. The message about the old one says that all is good again."""
        t = self.set_up_day_one()
        def gone(): t.last_poll = time.time() - 3600; t.watch = {"since": time.time() - 3600}; t._watchdog_tick()
        gone(); before = self.bot_says(); self.assertTrue(before[-1].startswith("⚠️"))
        self.call("router_setup", session_id="session_B"); t._watchdog_tick()
        for _ in range(3): self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"); t._watchdog_tick()
        self.assertFalse([m for m in self.bot_says()[len(before):] if m.startswith(("⚠️", BACK))]); self.assertEqual(self.owner_sees("⚠️", BACK), [BACK])

    def sees(self): return [p["text"] for p in self.tg.chat(BOT, OWNER).values() if p["text"].startswith(("⚠️", "✅", "🟢"))]

    def test_one_message_says_how_it_goes(self):
        """It changes, and notifies nobody, until the agent writes again. The next outage's is a new message, at the bottom of the chat,
        also when they wrote in between. The one before goes."""
        t = self.set_up_day_one(); ready = "🟢 I'm ready. Claude is listening: say hi!"; back = BACK
        def down(): t.last_poll = time.time() - 3600; t._watchdog_tick(); t._back_tick()
        def up(): t.last_poll = time.time(); t._watchdog_tick(); t._back_tick()
        down(); hi, first = self.sees(); self.assertEqual(hi, ready); self.assertTrue(first.startswith("⚠️"))
        self.dm(OWNER, "are you there?"); self.assertEqual(len(self.sees()), 2)   # it stays while it's true
        up(); self.assertEqual(self.sees(), [ready, back])
        t = self.restart(); t.watch = {"since": time.time() - 3600}; n = len(self.bot_says()); down(); self.assertEqual([m[0] for m in self.sees()], ["🟢", "⚠"])   # again, after a deploy
        up(); self.assertEqual(self.sees(), [ready, back]); self.assertEqual(len(self.bot_says()), n)
        self.call("send", chat=str(OWNER), text="here I am"); down(); self.assertEqual([m[0] for m in self.sees()], ["🟢", "⚠"]); self.assertEqual(len(self.bot_says()), n + 2)

    def test_set_up_again_after_it_stopped(self):
        """"I'm ready" is the news then: the warning goes."""
        t = self.set_up_day_one(); t.last_poll = time.time() - 3600; t._watchdog_tick(); t.reconnect(); self.dm(OWNER, "hello?")
        self.assertIn("⏳ Reconnecting", self.bot_says()[-1]); self.call("router_setup", session_id="session_B"); t._back_tick()
        self.assertEqual([m[0] for m in self.sees()], ["🟢", "🟢"]); self.assertFalse([p for p in self.tg.chat(BOT, OWNER).values() if "Reconnecting" in p["text"]])

    def test_the_bot_stops_typing_once_nobody_listens(self):
        """Nothing works on the message any more, so the chat doesn't go on showing that something does."""
        t = self.set_up_day_one(); typing = lambda: os.listdir(t.R.config.TYP)
        self.dm(OWNER, "one more"); self.assertEqual(typing(), [str(OWNER)])
        t.last_poll = time.time() - 3600; t._watchdog_tick(); self.assertEqual(typing(), [])

    def test_failed_alert_is_not_retried(self):
        t = self.set_up_day_one()
        tries = []
        def fail(text): tries.append(text); return Told(error=RuntimeError("WhatsApp 400: Invalid or missing Authorization Bearer token"))
        t.tell_owner = fail
        t.last_poll = time.time() - 3600
        t._watchdog_tick(); t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(len(tries), 1)


class TestOwnerNeverOpenedTheBot(setups.OwnBot, unittest.TestCase):
    """Telegram lets a bot write first only to someone who opened its chat. An owner who uses it in a group alone hears of an
    outage another way, or when they open the bot; and the log never says they were told when they weren't."""
    DOWN = "⚠️ Your Claude agent stopped listening"

    def loaded(self): self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(str(x) for x in a))

    def never_opened(self, other=None):
        """The bot, set up, its owner's chat closed to it. other: what tell_through answers. Returns (bot, what went that way)."""
        t = self.set_up(); self.shut(); went = []
        if other is not None: t.tell_through = lambda t_, text, **more: (went.append(text), other)[1]
        return t, went

    def shut(self): self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"
    def opens(self, text="/start"): self.tg.refuse = (); self.tg.calls.clear(); self.dm(OWNER, text); return self.told()
    def told(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER) and p["text"].startswith(("⚠️", BACK))]
    def down(self, t): t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
    def back(self, t): t.last_poll = time.time(); t._watchdog_tick(); t._watchdog_tick()
    def says(self, words): return sum(words in l for l in self.logs)

    def test_it_goes_another_way_once_and_so_does_back(self):
        t, went = self.never_opened(other=True)
        self.down(t); self.assertEqual(len(went), 1); self.assertTrue(went[0].startswith(self.DOWN))
        self.assertEqual(self.says("router down, owner alerted another way (once)"), 1); self.assertEqual(self.says("owner alerted (once)"), 0)
        self.back(t); self.assertEqual(went[1:], [BACK])   # that way gave no id, so it can't be edited there
        self.down(t); self.assertEqual(len(went), 3)   # the next outage too
        self.assertEqual(self.opens(), [])   # they know already

    def test_with_no_other_way_it_waits_until_they_open_the_bot(self):
        for other in (None, False):
            with self.subTest(other=other):
                t, went = self.never_opened(other); self.down(t); self.assertEqual(len(went), 0 if other is None else 1)
                self.assertGreaterEqual(self.says("router down, owner not alerted: kept until they open the bot"), 1); self.assertEqual(self.says("owner alerted"), 0)
                t.last_poll = 0.0; t.watch = {"since": time.time()}   # a deploy in between
                told = self.opens(); self.assertEqual(len(told), 1); self.assertTrue(told[0].startswith(self.DOWN))
                self.assertEqual(self.opens("hello"), [])   # once
                self.back(t); self.assertEqual(self.told(), []); self.assertEqual([p["text"] for p in self.tg.by(BOT, "editMessageText")], [BACK])
                self.tearDown(); self.doCleanups(); self.setUp()

    def test_another_way_that_breaks_is_no_way(self):
        t, _ = self.never_opened()
        def broken(t_, text, **more): raise RuntimeError("no manager")
        t.tell_through = broken; self.down(t)
        self.assertEqual(self.says("telling the owner another way failed: RuntimeError no manager"), 1); self.assertEqual(len(self.opens()), 1)

    def test_an_alert_that_is_no_longer_true_is_never_told(self):
        t, _ = self.never_opened(); self.down(t)
        self.tg.refuse = (); self.tg.calls.clear(); self.back(t); self.assertEqual(self.told(), [])   # not "back": they never heard that it stopped
        self.assertEqual(self.opens(), [])
        self.shut(); self.down(t); t.last_poll = time.time()   # it listens again, and the watchdog hasn't looked yet
        self.assertEqual(self.opens(), [])
        self.shut(); self.back(t); self.down(t); self.call("router_setup", session_id="session_B")   # another session took over
        self.assertEqual(self.opens(), [])

    def test_only_the_owner_is_told(self):
        t, _ = self.never_opened(); self.down(t); self.tg.refuse = (); self.tg.calls.clear()
        self.dm(77, "/start"); self.dm(OWNER, "@bot3001 hi", id=-57, type="group", title="Fam")
        self.assertFalse([p for p in self.tg.by(BOT, "sendMessage") if p["text"].startswith("⚠️")]); self.assertEqual(len(self.opens()), 1)

    def test_an_owner_who_blocked_the_bot_is_left_alone(self):
        t, went = self.never_opened(other=True); self.tg.refuse_why = "Forbidden: bot was blocked by the user"
        self.down(t); self.assertEqual(went, []); self.assertEqual(self.says("router down, owner not alerted"), 1); self.assertEqual(self.opens(), [])

    def test_what_telegram_says_when_they_never_opened_it(self):
        t = self.set_up(); never = t.R.config.never_opened
        def no(code, why): return urllib.error.HTTPError("", code, why, None, None)
        self.assertTrue(never(no(403, "Forbidden: bot can't initiate conversation with a user"))); self.assertTrue(never(no(400, "Bad Request: chat not found")))
        for e in (no(403, "Forbidden: bot was blocked by the user"), no(403, "Forbidden: user is deactivated"), no(400, "Bad Request"), OSError("no route")):
            self.assertFalse(never(e), e)


class TestChatThatLoopsInItsTurn(setups.OwnBot, unittest.TestCase):
    """A Codex thread, or a Work chat no event wakes, listens until ChatGPT ends its turn: many times a day. The owner hears it
    only when messages wait, once until it's back, and with a new message at most once in 6 hours."""
    def loops(self, agent="codex", app="codex"):
        t = self.set_up(); self.assertTrue(t.t_router_setup("chatgpt:k7", agent=agent, app=app, take_over=True).startswith("RUNNING")); self.takes(t); return t

    def takes(self, t): out = t._next_events(lambda: None, 1); t._watchdog_tick(); return out
    def stops(self, t): t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
    def told(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER) and p["text"].startswith(("⚠️", "🟢 I was"))]
    def wrote(self, t): self.call("send", chat=str(OWNER), text="hello")
    def hours_pass(self, t, h):
        with t.R.state.editing(t.R.state.ROUTER) as r: r["computer_alerted"] -= h * 3600

    def test_only_when_messages_wait(self):
        t = self.loops(); self.stops(t); self.assertEqual(self.told(), [])
        self.dm(OWNER, "anyone?"); self.stops(t); self.assertEqual(len(self.told()), 1)
        self.assertTrue(self.told()[0].startswith("⚠️ Codex stopped listening")); self.assertTrue(self.told()[0].endswith("open the bot's Codex thread in ChatGPT and send:\nkeep answering until I tell you to stop"))
        self.assertIn('"pre"', [p for p in self.tg.by(BOT, "sendMessage") if p["text"] == self.told()[0]][0]["entities"])   # one tap copies the words
        self.assertIn("anyone?", self.takes(t)); self.assertEqual(len(self.told()), 1); self.assertEqual(self.owner_sees("⚠️", BACK), [BACK])   # nothing was lost

    def test_also_when_the_chat_took_the_message_and_did_nothing(self):
        """Seen 2027-01-02 in the real app: the chat was stopped while it waited, and a message seconds later went out on its dead call. Nothing
        waited any more, so the owner heard nothing. The same when it waits for a click in ChatGPT: "can I answer?"."""
        t = self.loops(); self.dm(OWNER, "PLUM-77"); self.assertIn("PLUM-77", t._next_events(lambda: None, 1, again=True)); self.stops(t)
        self.assertEqual(len(self.told()), 1); self.assertTrue(self.told()[0].startswith("⚠️ Codex stopped listening")); self.assertEqual(os.listdir(t.R.config.TYP), [])
        self.hours_pass(t, 7); self.stops(t); self.assertEqual(len(self.told()), 1)   # one stop is told once
        self.assertIn("PLUM-77", t._next_events(lambda: None, 1, again=True)); t._watchdog_tick(); self.assertEqual(self.owner_sees("⚠️", BACK), [BACK])

    def test_not_when_it_answered_or_says_how_it_goes(self):
        t = self.loops(); takes = lambda: t._next_events(lambda: None, 1, again=True); self.dm(OWNER, "one"); self.assertIn("one", takes()); self.wrote(t); self.stops(t); self.assertEqual(self.told(), [])   # answered, then its turn ended
        self.dm(OWNER, "two"); self.assertIn("two", takes()); self.call("progress", chat=str(OWNER), text="Reading the files"); self.stops(t); self.assertEqual(self.told(), [])   # at work on it

    def test_at_most_once_in_six_hours(self):
        t = self.loops()
        for i in range(5): self.dm(OWNER, f"m{i}"); self.stops(t); self.assertEqual(len(self.owner_sees("⚠️")), 1); self.assertIn(f"m{i}", self.takes(t)); self.wrote(t)
        self.assertEqual(len(self.told()), 1); self.assertEqual(self.owner_sees("⚠️", BACK), [BACK])   # sooner, that one message is edited
        self.dm(OWNER, "later"); self.hours_pass(t, 5); self.stops(t); self.assertEqual(len(self.told()), 1)
        self.hours_pass(t, 1.1); self.stops(t); self.assertEqual(len(self.told()), 2)
        self.hours_pass(t, 7); self.stops(t); self.assertEqual(len(self.told()), 2)   # the same outage: told already
        self.takes(t); self.dm(OWNER, "more"); self.hours_pass(t, 7); self.stops(t); self.assertEqual(len(self.told()), 2)   # and it wrote nothing in between
        self.assertEqual(len(self.owner_sees("⚠️")), 1)

    def test_a_restart_does_not_tell_it_again(self):
        t = self.loops(); self.dm(OWNER, "hi"); self.stops(t); self.hours_pass(t, 7)
        t.last_poll = 0.0; t.watch = {"since": time.time()}; t._watchdog_tick()
        t.watch = {"since": time.time() - 3600}; t._watchdog_tick(); self.assertEqual(len(self.told()), 1)

    def test_an_outage_the_version_before_told_is_not_told_again(self):
        t = self.loops(); self.dm(OWNER, "hi")
        with t.R.state.editing(t.R.state.ROUTER) as r: r.update(down_alerted="chatgpt:k7", back_pending=True)
        self.stops(t); self.assertEqual(self.told(), [])
        self.assertIn("hi", self.takes(t)); self.assertEqual(self.told(), [])
        self.dm(OWNER, "next"); self.hours_pass(t, 7); self.stops(t); self.assertEqual(len(self.told()), 1)

    def test_nothing_shows_typing_in_an_outage_that_is_not_told(self):
        t = self.loops(); self.dm(OWNER, "one"); self.stops(t); self.takes(t)
        self.dm(OWNER, "two"); self.assertTrue(os.listdir(t.R.config.TYP)); self.stops(t); self.assertEqual(os.listdir(t.R.config.TYP), []); self.assertEqual(len(self.told()), 1)

    def test_it_goes_another_way_or_waits_as_every_alert_does(self):
        t = self.loops(); self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"; went = []
        group = lambda text: self.dm(OWNER, "@bot3001 " + text, id=-57, type="group", title="Fam")
        t.tell_through = lambda t_, text, **more: (went.append(text), True)[1]
        for i in range(3): group(f"g{i}"); self.stops(t); self.takes(t)
        self.assertEqual(len(went), 1); t.outage.next_is_new()
        t.tell_through = lambda t_, text: False; self.hours_pass(t, 7); group("g4"); self.stops(t)
        self.tg.refuse = (); self.tg.calls.clear(); self.dm(OWNER, "/start"); self.assertEqual(len(self.told()), 1)

    def test_dots_is_always_told(self):
        """Dots never loops: events wake it, so when it has none, something is wrong. One that never subscribed didn't stop
        (test_dots_ready.py)."""
        t = self.loops("dot", None); self.app.EVENTS.subs["s"] = {"bot": t.id, "exp": None}; t.now_listening(); self.app.EVENTS.subs.clear(); t.waker_poll = 0.0
        self.stops(t); self.assertEqual(len(self.told()), 1); self.assertIn("stopped listening", self.told()[0])


if __name__ == "__main__":
    unittest.main()
