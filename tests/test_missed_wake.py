"""Claude Duet's waker was told to wake it, and Duet didn't pick its messages up. Only the person can repair that, in their
Claude account, so the bot's owner hears it, once, and nothing shows "typing" meanwhile. The server's clock is the test's."""
import json, os, sys, time, unittest

import inside as T
import setups
from fake_telegram import reply_text
from fake_whatsapp import FakeWhatsApp
from server.apps.replies import Told  # noqa: E402
from setups import BOT, CLAIM, OWNER as U


class TestMissedWake(setups.OwnBot, unittest.TestCase):
    AGENT, GROUP = "duet", -57
    MISSED, STOPPED = "⚠️ Claude Duet didn't pick up new messages", "⚠️ Claude Duet's waker stopped"

    def loaded(self):
        self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(str(x) for x in a))
        self.clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30)   # and the watchdog looks when a test says so

    def duet(self):
        """The bot, its waker started, and Duet done with everything so far."""
        self.dm(U, "/start claim_" + CLAIM); self.call("router_setup", session_id="duet", agent="duet")
        self.waker_starts(); self.call("next_events", mcp_tool_timeout="2400000", wait_s=1); return self.app.BOTS[BOT]

    def waker_starts(self): self.assertTrue(self.call("wake_duet", project="chan_D").startswith("CHECK_TIMEOUT"))
    def wake(self): self.assertTrue(self.call("wake_duet", mcp_tool_timeout="2400000").startswith("WAKE "))
    def group(self, text): self.dm(U, "@bot3001 " + text, id=self.GROUP, type="group", title="Fam")
    def takes(self, *texts):
        out = self.call("next_events", mcp_tool_timeout="2400000", wait_s=1)
        for text in texts: self.assertEqual(out.count(text), 1, out)
    def answers(self, chat=U, text="done"): self.assertTrue(self.call("send", chat=str(chat), text=text).startswith("sent"))
    def hears_no_actions(self): self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")   # its turn ends with this

    def after(self, s):
        """The watchdog looks, s seconds later. Returns the start of each alert so far."""
        self.clock.ahead += s; self.app.BOTS[BOT]._watchdog_tick(); return self.alerts()

    def alerts(self, chat=U):
        said = [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(chat)]
        return [next((a for a in (self.MISSED, self.STOPPED) if x.startswith(a)), x) for x in said if x.startswith(("⚠️", "🟢 I was"))]

    def typing(self, chat=U):
        """Whether the chat shows "typing" now."""
        M = self.app.BOTS[BOT].R.messenger; n = len(self.tg.by(BOT, "sendChatAction"))
        M._REFRESHED.clear(); M.activity_tick(str(chat)); return len(self.tg.by(BOT, "sendChatAction")) > n

    def test_it_is_told_once_however_often_the_waker_calls(self):
        t = self.duet(); saved = []; t.keep_state = lambda: saved.append(dict(t.R.router.config_()))
        self.dm(U, "first"); self.wake()
        self.assertEqual(self.after(60), []); self.assertTrue(self.typing()); self.assertIn("listening", t.status())
        self.assertEqual(self.after(35), [self.MISSED]); self.assertFalse(self.typing())
        self.assertEqual(t.status(), "Claude Duet connected, ⚠️ it didn't pick up new messages")
        self.assertTrue(saved[-1].get("wake_missed")); self.assertTrue(any("Claude Duet missed a wake, owner alerted" in l for l in self.logs))
        self.clock.ahead += 206
        for _ in range(23):   # two hours: the waker is sent to wake Duet again every five minutes
            self.wake(); self.assertEqual(self.after(301), [self.MISSED]); self.assertFalse(self.typing())
        self.assertNotIn("listening", t.status())
        self.takes("first")   # and nothing was lost

    def test_it_is_told_once_when_the_waker_is_gone_too(self):
        t = self.duet(); self.dm(U, "first"); self.wake()
        self.assertEqual(self.after(95), [self.MISSED])
        self.assertEqual(self.after(210), [self.MISSED]); self.assertIn("its waker isn't running", t.status())
        self.assertTrue(t.away_note().startswith(self.STOPPED))   # the waker comes first: without it nothing is picked up
        for _ in range(3): self.assertEqual(self.after(4600), [self.MISSED])   # not "stopped listening" as well

    def test_a_duet_that_takes_its_messages_is_not_reported(self):
        self.duet(); self.dm(U, "first"); self.wake(); self.assertEqual(self.after(44), [])
        self.takes("first"); self.assertEqual(self.after(200), []); self.assertTrue(self.typing())   # it's on its answer
        self.answers(); self.assertEqual(self.after(200), [])

    def test_once_duet_takes_them_everything_is_as_before(self):
        t = self.duet(); self.dm(U, "first"); self.wake(); self.assertEqual(self.after(95), [self.MISSED])
        self.dm(U, "second"); self.assertFalse(self.typing())
        self.takes("first", "second"); self.assertTrue(self.typing()); self.assertIn("listening", t.status()); self.assertIsNone(t.away_note())
        self.answers(); self.assertEqual(self.after(30), [self.MISSED])   # the answer shows that it's back
        self.hears_no_actions()
        self.dm(U, "third"); self.wake(); self.assertEqual(self.after(60), [self.MISSED])
        self.assertEqual(self.after(35), [self.MISSED] * 2)   # missed again: told again

    def test_a_duet_that_stopped_in_the_middle_is_told_after_15_minutes(self):
        """It took a message and never answered, and another one waits. The waker's calls don't start the time again."""
        self.duet(); self.dm(U, "write a story"); self.wake(); self.takes("write a story"); self.dm(U, "how is it going?"); self.wake()
        for _ in range(2): self.assertEqual(self.after(301), []); self.wake()
        self.assertEqual(self.after(290), []); self.waker_starts(); self.assertEqual(self.after(20), [self.MISSED])
        self.wake(); self.assertEqual(self.after(901), [self.MISSED])

    def test_any_call_of_duets_shows_it_is_there(self):
        """Its first next_events call may bring no messages, only a question."""
        t = self.duet(); os.remove(t.R.state.path("client_timeout.json"))
        with t.R.state.editing("client_timeout.json") as x: x["router_since"] = time.time()
        self.dm(U, "first"); self.wake(); self.assertEqual(self.after(88), [])
        self.assertTrue(self.call("next_events").startswith("CHECK_TIMEOUT"))
        self.assertEqual(self.after(7), []); self.assertEqual(self.after(90), [self.MISSED])

    def test_a_duet_that_replied_may_still_be_at_work(self):
        """Its guide lets it say "I'll take it on" first. Only NO ACTIONS ends its turn, not a reply or a skip."""
        self.duet(); self.dm(U, "research solar"); self.group("coffee?"); self.wake(); self.takes("research solar", "coffee?")
        self.answers(text="I'll take it on, give me a few minutes"); self.call("skip", chat=str(self.GROUP))
        self.dm(U, "also wind power"); self.wake(); self.assertEqual(self.after(95), []); self.assertTrue(self.typing())
        self.answers(text="Solar: done"); self.assertEqual(self.after(600), []); self.waker_starts(); self.assertEqual(self.after(290), []); self.waker_starts()
        self.assertEqual(self.after(20), [self.MISSED])
        self.takes("also wind power"); self.answers(); self.hears_no_actions()
        self.dm(U, "thanks"); self.wake(); self.assertEqual(self.after(60), [self.MISSED]); self.assertEqual(self.after(35), [self.MISSED] * 2)

    def test_a_duet_that_stopped_long_ago_is_not_at_work(self):
        """It never asked for more after its answer. 15 minutes after its last call, a missed wake is told in time again."""
        self.duet(); self.dm(U, "first"); self.wake(); self.takes("first"); self.answers(); self.clock.ahead += 3600; self.waker_starts()
        self.dm(U, "second"); self.wake(); self.assertEqual(self.after(60), []); self.assertEqual(self.after(35), [self.MISSED])

    def test_a_restart_gives_the_waker_time_to_come_back(self):
        self.duet(); self.dm(U, "first"); self.wake(); self.assertEqual(self.after(60), []); self.restart()
        self.assertEqual(self.after(0), []); self.assertEqual(self.after(95), [])
        self.clock.ahead += 22; self.wake(); self.assertEqual(self.after(80), []); self.assertEqual(self.after(15), [self.MISSED])
        self.restart(); self.assertEqual(self.after(30), [self.MISSED]); self.assertFalse(self.typing())   # told before it: not again
        self.wake(); self.assertEqual(self.after(95), [self.MISSED]); self.takes("first")

    def test_messages_taken_after_a_restart(self):
        """They were held before it, and Duet is on them as on any others."""
        self.duet(); self.dm(U, "first"); self.wake(); self.restart(); self.takes("first"); self.answers(text="on it"); self.dm(U, "second"); self.wake()
        self.assertEqual(self.after(95), []); self.takes("second"); self.answers(); self.hears_no_actions()
        self.dm(U, "third"); self.wake(); self.assertEqual(self.after(95), [self.MISSED])

    def test_after_a_restart_with_no_waker_it_is_the_wakers_alert(self):
        self.duet(); self.dm(U, "first"); self.wake(); self.restart()
        self.assertEqual(self.after(290), []); self.assertEqual(self.after(15), [self.STOPPED])
        self.assertEqual(self.after(4600), [self.STOPPED])

    def test_messages_duet_was_not_woken_for_are_not_missed(self):
        """Held by an earlier chat's event, or before a restart: an old wake's time says nothing about them."""
        t = self.duet(); self.dm(U, "first"); self.wake(); self.takes("first"); self.answers(); self.hears_no_actions(); self.clock.ahead += 1000
        self.call("wake_duet", project="chan_D")   # the waker calls, and is only asked for its time limit
        self.dm(U, "second"); self.assertTrue(t.batch_waits()); self.assertEqual(self.after(0), [])
        self.wake(); self.assertEqual(self.after(60), []); self.assertEqual(self.after(35), [self.MISSED])

    def test_setting_up_again_starts_over(self):
        t = self.duet(); alerts = lambda: [a[:32] for a in self.alerts()]
        self.dm(U, "first"); self.wake(); self.after(95); self.clock.ahead += 400
        self.call("router_setup", session_id="duet", agent="duet"); self.assertTrue(t.waiting_for_waker())
        self.assertEqual(self.after(300), [self.MISSED])   # the bot just said to tap Start: nothing else to do
        self.after(4600); self.after(30); self.assertEqual(alerts()[1:], ["⚠️ Claude Duet's waker hasn't started"[:32]])
        # what the last Duet chat had to answer isn't the new one's: its first miss is told in time
        self.waker_starts(); self.takes("first"); self.clock.ahead += 400; self.call("router_setup", session_id="duet", agent="duet"); self.waker_starts()
        self.dm(U, "second"); self.wake(); self.assertEqual(len(self.after(95)), 3)

    def test_a_waker_that_stopped_is_told_after_15_minutes(self):
        self.duet(); gone = "⚠️ Claude Duet stopped listening"
        self.assertEqual(self.after(890), [])
        alerts = self.after(20); self.assertEqual(len(alerts), 1); self.assertTrue(alerts[0].startswith(gone), alerts)
        self.assertEqual(self.after(9000), alerts)   # once

    def test_duet_reading_its_messages_does_not_put_the_wakers_alert_off(self):
        self.duet(); self.assertEqual(self.after(600), [])
        self.call("next_events", mcp_tool_timeout="2400000", wait_s=1)   # the person wrote to Duet: the waker is still gone
        self.assertEqual(len(self.after(310)), 1)

    def test_a_waker_that_calls_is_not_reported_as_stopped(self):
        self.duet()
        for i in range(5):   # over 15 minutes in all
            self.dm(U, f"message {i}"); self.wake(); self.takes(f"message {i}"); self.answers(); self.hears_no_actions()
            self.assertEqual(self.after(240), [])

    def test_after_a_restart_the_waker_has_15_minutes_to_come_back(self):
        self.duet(); self.clock.ahead += 600; self.restart()
        self.assertEqual(self.after(890), []); self.assertEqual(len(self.after(20)), 1)

    def test_a_waker_that_never_started_is_told_after_75_minutes_as_before(self):
        self.dm(U, "/start claim_" + CLAIM); self.call("router_setup", session_id="duet", agent="duet")
        self.assertEqual(self.after(4400), [])
        self.assertTrue(self.after(200)[0].startswith("⚠️ Claude Duet's waker hasn't started"))

    def test_no_missed_wake_is_told_while_the_waker_is_awaited(self):
        t = self.duet(); self.dm(U, "first"); self.wake(); self.clock.ahead += 400
        self.call("router_setup", session_id="duet", agent="duet"); self.assertTrue(t.waiting_for_waker())
        self.assertEqual(self.after(95), [])

    def test_an_outage_the_older_server_told_is_not_told_again(self):
        t = self.duet(); self.dm(U, "first"); self.wake()
        with t.R.state.editing(t.R.state.ROUTER) as r: r.update(down_alerted="duet", back_pending=True)
        self.restart(); self.assertEqual(self.after(400), [])
        self.wake(); self.assertEqual(self.after(0), ["🟢 I was disconnected, and now I'm connected again. All good."])
        self.assertEqual(self.after(95)[1:], [self.MISSED])   # the waker is back, and Duet still doesn't take them: that's news

    def test_an_agent_that_takes_the_bot_over_inherits_none_of_it(self):
        t = self.duet(); move = lambda: self.assertTrue(self.call("router_setup", session_id="session_A", take_over=True).startswith("RUNNING"))
        self.dm(U, "first"); self.wake(); move(); self.assertEqual(self.after(95), [])
        self.clock.ahead += 300; self.call("router_setup", session_id="duet", agent="duet", take_over=True); self.waker_starts(); self.wake()
        self.assertEqual(self.after(95), [self.MISSED]); self.assertFalse(self.typing())
        move(); self.assertIsNone(t.away_note()); self.assertIn("Claude listening", t.status()); self.assertTrue(self.typing()); self.takes("first")

    def test_an_album_is_not_split_while_messages_wait(self):
        """The rest of it comes while Duet is already taking the messages, and nothing may hold that rest up."""
        self.duet(); self.dm(U, "first"); self.wake(); self.assertEqual(self.after(95), [self.MISSED])
        photo = lambda n, text: self.arrives(message={"message_id": n, "date": int(time.time()), "chat": {"id": U, "type": "private"},
                                                      "from": {"id": U, "first_name": "U"}, "text": text, "media_group_id": "g"})
        photo(900, "photo one"); took = self.open("next_events", wait_s=5); time.sleep(0.4); photo(901, "photo two")
        out = took.text(); self.assertIn("first", out); self.assertIn("photo one", out); self.assertIn("photo two", out)

    def test_a_groups_message_is_told_to_the_owner_only(self):
        self.duet(); self.group("hello"); self.wake(); self.assertTrue(self.typing(self.GROUP)); n = len(self.tg.by(BOT, "sendMessage"))
        self.assertEqual(self.after(95), [self.MISSED]); self.assertFalse(self.typing(self.GROUP)); self.group("anyone?")
        self.assertEqual([p["chat_id"] for p in self.tg.by(BOT, "sendMessage")[n:]], [str(U)]); self.assertFalse(self.typing(self.GROUP))

    def test_the_alert_says_when_its_over(self):
        """Nothing new comes: the alert changes, quietly. The next one, after Duet answered, takes its place."""
        t = self.duet(); sees = lambda: [p["text"][:40] for p in self.tg.chat(BOT, U).values() if p["text"].startswith(("⚠️", "🟢 I was"))]; over = "🟢 I was disconnected, and now I'm connected again."[:40]
        self.dm(U, "first"); self.wake(); self.after(95); t._back_tick(); (note,) = sees(); self.assertTrue(note.startswith("⚠️")); n = len(self.tg.by(BOT, "sendMessage"))
        self.takes("first"); t._back_tick(); t._back_tick(); self.assertEqual(sees(), [over]); self.assertEqual((len(self.tg.by(BOT, "sendMessage")), len(self.tg.by(BOT, "editMessageText"))), (n, 1))
        self.answers(); self.hears_no_actions(); self.dm(U, "second"); self.wake(); self.after(95); self.assertEqual([m[0] for m in sees()], ["⚠"])
        t = self.restart(); self.takes("second"); t._back_tick(); self.assertEqual([m[0] for m in sees()], ["⚠"])   # a deploy: nobody has seen the waker since
        self.waker_starts(); t._back_tick(); self.assertEqual(sees(), [over])

    # ------------------------------------------------------------ somebody writes in a group, while no waker runs
    def notes(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage") if "wrote to me in" in p["text"]]
    def warnings(self): return [m["text"] for m in self.tg.chat(BOT, U).values() if m["text"].startswith("⚠️")]   # what the owner still sees
    def quiet_group(self): self.assertEqual([p for p in self.tg.by(BOT, "sendMessage") if p["chat_id"].startswith("-") and "⚠️" in p["text"]], [])
    def member(self, text):
        self.arrives(message={"message_id": 900 + self.n, "date": int(time.time()), "text": "@bot3001 " + text, "chat": {"id": self.GROUP, "type": "group", "title": "Fam"},
                              "from": {"id": 99, "first_name": "Ann"}})
    def outage(self):
        """The waker stopped, somebody wrote in the group, and the watchdog told the owner."""
        t = self.duet(); self.clock.ahead += 400; self.group("one"); self.assertEqual(self.notes(), [])   # it may only be late: the watchdog decides
        (told,) = self.after(1500); self.assertTrue(told.startswith("⚠️ Claude Duet stopped listening"), told); return t

    def test_the_owner_is_reminded_in_private_once_an_hour(self):
        self.outage(); self.clock.ahead += 3500; self.group("two"); self.assertEqual(self.notes(), [])
        self.clock.ahead += 101; self.group("three"); (note,) = self.notes()
        sent = next(p for p in self.tg.by(BOT, "sendMessage") if p["text"] == note); self.assertEqual(sent["chat_id"], str(U))
        self.assertTrue(note.startswith("⚠️ You wrote to me in “Fam”, but Claude Duet's waker isn't running")); self.assertIn("tell Claude Duet:\nrestart Switchboard\nThen tap Start", note)
        self.assertEqual(self.warnings(), [note])   # in place of the alert: one outage is one message
        (code,) = json.loads(sent["entities"]); units = note.encode("utf-16-le")   # a code block, which a tap copies
        self.assertEqual((code["type"], units[2 * code["offset"]:2 * (code["offset"] + code["length"])].decode("utf-16-le").strip()), ("pre", "restart Switchboard"))
        self.group("four"); self.dm(U, "@bot3001 five", id=-58, type="group", title="Work"); self.assertEqual(len(self.notes()), 1)   # one an hour, for all groups
        self.clock.ahead += 3601; self.dm(U, "@bot3001 six", id=-58, type="group", title="Work"); self.assertIn("in “Work”", self.notes()[1])
        self.assertEqual(self.warnings(), self.notes()[1:])
        self.assertFalse(self.typing(self.GROUP)); self.quiet_group(); self.takes("one", "two", "three", "four", "five", "six")   # and nothing was lost

    def test_the_owner_hears_who_else_wrote(self):
        self.duet(); self.group("one"); self.wake(); self.assertEqual(self.after(95), [self.MISSED])   # Duet didn't come, and then its waker stops too
        self.restart(); self.clock.ahead += 3601; self.member("two"); self.assertEqual(self.warnings(), self.notes())   # also after a deploy
        self.assertTrue(self.notes()[0].startswith("⚠️ Ann wrote to me in “Fam”")); self.quiet_group()

    def test_the_owner_is_reminded_when_the_waker_never_started(self):
        self.dm(U, "/start claim_" + CLAIM); self.call("router_setup", session_id="duet", agent="duet"); self.clock.ahead += 301
        self.group("hi"); self.assertEqual(self.notes(), [])
        (told,) = [a for a in self.after(4600) if "hasn't started" in a]; self.clock.ahead += 3601; self.group("hi again"); self.assertEqual(len(self.notes()), 1)

    def test_the_owner_hears_nothing_when_nobody_waits_for_it(self):
        t = self.outage(); a = t.R.access.load(); a["mode"] = "smart"; t.R.access.save(a); self.clock.ahead += 3601
        self.dm(U, "who takes the bins out?", id=self.GROUP, type="group", title="Fam"); self.assertEqual(self.notes(), [])   # it may be for somebody else
        self.arrives(message={"message_id": 800, "date": int(time.time()), "text": "@bot3001 your turn", "chat": {"id": self.GROUP, "type": "group", "title": "Fam"},
                              "from": {"id": 4004, "is_bot": True, "first_name": "Dot", "username": "dot_bot"}}); self.assertEqual(self.notes(), [])   # a bot, not a person
        self.takes("one", "who takes the bins out?", "your turn"); self.group("and me?"); self.assertEqual(self.notes(), [])   # its owner wrote to Duet: it's reading them
        self.waker_starts(); self.clock.ahead += 100; self.group("back?"); self.assertEqual(self.notes(), [])   # the waker runs

    def test_a_reminder_that_does_not_go_out_costs_no_message(self):
        t = self.outage(); self.clock.ahead += 3601; call = t.R.messenger.call
        def refuse(method, **a):
            if "wrote to me in" in a.get("text", ""): raise RuntimeError("refused")
            return call(method, **a)
        t.R.messenger.call = refuse; self.group("hello"); self.assertEqual(self.notes(), []); self.assertEqual(len(self.warnings()), 1); self.takes("one", "hello")
        self.assertTrue(any("the owner couldn't be told" in l for l in self.logs))

    def test_who_writes_meanwhile_is_told_at_most_once_a_minute(self):
        t = self.duet(); a = t.R.access.load(); a["allowFrom"].append("77"); t.R.access.save(a)
        self.dm(U, "first"); self.wake(); self.after(95)
        self.dm(U, "hello?"); self.assertEqual(self.alerts(), [self.MISSED])   # the alert came just now
        self.clock.ahead += 61; self.dm(U, "hello??"); self.dm(U, "hello???"); self.assertEqual(self.alerts(), [self.MISSED] * 2)
        self.dm(77, "hi"); self.dm(77, "there"); self.assertEqual(self.alerts(77), [self.MISSED])
        self.assertTrue(any("the agent isn't getting messages: said so in a DM" in l for l in self.logs))
        self.dm(78, "hey"); self.assertEqual(self.alerts(78), [])   # nobody let them in
        note = next(p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == "77")
        self.assertIn("send:\ncheck Switchboard\n", note); self.assertTrue(note.endswith("Your messages here are kept until then."))
        self.dm(U, "/start"); self.assertIn("didn't pick up new messages", reply_text(self.tg.by(BOT, "reply")[-1]))

    def test_an_alert_that_does_not_go_out_is_not_tried_again(self):
        t = self.duet(); tries = []
        def fail(text): tries.append(text); return Told(error=RuntimeError("refused"))
        t.tell_owner = fail; self.dm(U, "first"); self.wake(); self.after(95); self.after(30); self.after(30)
        self.assertEqual(len(tries), 1); self.assertEqual(sum("watchdog alert failed: RuntimeError refused" in l for l in self.logs), 1)


class TestMissedWakeOnWhatsApp(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3); self.addCleanup(self.wa.shutdown)
        self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!", "CLOUD_DUET_MISSED_S": "40"}
        super().setUp(); self.key = self.wa.agent(777, name="Ann"); self.other = self.wa.agent(888, name="Ann two")

    def test_its_owner_is_told_in_their_chat_and_nothing_shows_typing(self):
        clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30); t = self.app.start_whatsapp_bot("wa777", keys=[self.key, self.other])
        call = lambda tool, **a: t.call_tool(tool, a, lambda: None, "claude")
        said = lambda key=self.key: [b["text"]["body"] for b in self.wa.sent(key) if b.get("type") == "text" and "didn't pick up new messages" in b["text"]["body"]]
        typing = lambda: sum("typing_indicator" in b for b in self.wa.statuses(self.key))
        self.wa.say(self.key, "hi"); T._until(t.owner); call("router_setup", session_id="duet", agent="duet"); call("wake_duet", project="chan_D")
        for key, chat in ((self.other, 888), (self.key, 777)): self.wa.say(key, "first"); T._until(lambda: os.path.exists(f"{t.R.config.TYP}/{chat}"))
        self.assertTrue(call("wake_duet", mcp_tool_timeout="2400000").startswith("WAKE ")); tick = lambda: (t.R.messenger._REFRESHED.clear(), t.R.messenger.activity_tick("777"))
        n = typing(); tick(); self.assertGreater(typing(), n)
        clock.ahead += 35; t._watchdog_tick(); self.assertEqual(said(), [])
        clock.ahead += 10; t._watchdog_tick(); t._watchdog_tick(); self.assertEqual(len(said()), 1)
        n = typing(); tick(); self.assertEqual(typing(), n)
        # the alert went to one of the owner's chats, so the other one is told when they write there
        self.wa.say(self.other, "anyone?"); T._until(lambda: said(self.other)); self.assertEqual([len(said()), len(said(self.other))], [1, 1])


if __name__ == "__main__":
    unittest.main()
