"""One message tells a bot's owner that its agent stopped, says so when it's back and when it stops again, and a new one comes only after
the agent wrote in a chat (server/outage.py). What brings it is tested where it happens: test_watchdog.py, test_muse_quiet.py,
test_missed_wake.py, test_dots_ready.py, test_grokbot_refused.py."""
import json, os, unittest, urllib.error

import setups
from setups import BOT, OWNER

BACK = "🟢 I was disconnected, and now I'm connected again. All good."
ASKS = dict(ask="What did you find?", buttons=[[("⏳ Out of usage", "usage"), ("🎉 All fine", "ok")], [("💬 Need help", "help")]])


class TestOutage(setups.OwnBot, unittest.TestCase):
    def setUp(self):
        super().setUp(); self.t = self.set_up(); self.tg.calls.clear(); self.out = self.t.outage; self.answers = []
        self.t.on_alert_answer = lambda t, key: (self.answers.append(key), ("🔎 Look there", [[("🎉 All fine", "ok")]]) if key == "help" else "👍 Thanks!")[1]

    def sent(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage")]
    def sees(self): return self.owner_sees("⚠️", "⏳", "🟢")
    def keyboard(self): return json.loads(self.tg.chat(BOT, OWNER)[self.out.last["id"]].get("reply_markup", '{"inline_keyboard": []}'))["inline_keyboard"]
    def taps(self, key, by=OWNER, message=None):
        self.arrives(callback_query={"id": "q", "from": {"id": by, "first_name": "U"}, "data": "relay:alert:" + key, "message": {"message_id": message or self.out.last["id"], "chat": {"id": by, "type": "private"}}})
    def unedited(self, why, code=400):
        """Telegram refuses the next edits."""
        real = self.t.R.messenger.call
        def call(method, **p):
            if not method.startswith("edit"): return real(method, **p)
            e = urllib.error.HTTPError("", code, why, None, None); e.description = why; raise e
        self.t.R.messenger.call = call; return lambda: setattr(self.t.R.messenger, "call", real)

    def test_one_message_until_the_agent_wrote(self):
        self.assertFalse(self.out.tell("⚠️ stopped").edited); self.assertTrue(self.out.tell("⚠️ stopped").edited); self.assertEqual(self.sees(), ["⚠️ stopped"])
        for _ in range(3):
            self.assertTrue(self.out.back()); self.assertEqual(self.sees(), [BACK]); self.assertTrue(self.out.tell("⚠️ didn't wake").edited); self.assertEqual(self.sees(), ["⚠️ didn't wake"])
        self.assertEqual(len(self.sent()), 1); self.out.back()
        self.call("skip", chat=str(OWNER)); self.assertTrue(self.out.repeats)   # nobody sees that
        self.call("send", chat=str(OWNER), text="hi"); self.assertFalse(self.out.repeats)
        self.assertFalse(self.out.tell("⚠️ stopped").edited); self.assertEqual(self.sees(), ["⚠️ stopped"])   # in place of the one before

    def test_a_restart_knows_the_message(self):
        self.out.tell("⚠️ stopped"); self.t = self.restart(); self.out = self.t.outage
        self.assertTrue(self.out.tell("⚠️ stopped").edited); self.out.back(); self.assertEqual(self.sees(), [BACK]); self.assertFalse(self.out.down)

    def test_too_soon_for_a_new_one(self):
        """The last one says it, and a new one is due later. It takes the place of the last one."""
        self.assertFalse(self.out.tell("⚠️ stopped", new=False)); self.assertEqual(self.sees(), [])   # there is no last one
        self.out.tell("⚠️ stopped"); self.out.back(); self.out.next_is_new(); self.assertTrue(self.out.tell("⚠️ stopped", new=False).edited)
        self.assertTrue(self.out.hushed); self.assertEqual(self.sees(), ["⚠️ stopped"]); self.assertFalse(self.out.tell("⚠️ stopped").edited)
        self.assertFalse(self.out.hushed); self.assertEqual(self.sees(), ["⚠️ stopped"]); self.assertEqual(len(self.sent()), 2)

    def test_the_question_stays_until_it_is_answered(self):
        self.out.tell("⏳ silent", **ASKS); self.assertEqual(self.sees(), ["⏳ silent\n\nWhat did you find?"]); self.assertEqual([[b["callback_data"] for b in row] for row in self.keyboard()], [["relay:alert:usage", "relay:alert:ok"], ["relay:alert:help"]])
        self.out.back(); self.assertEqual(self.sees(), [BACK + "\n\nWhat did you find?"]); self.assertEqual(len(self.keyboard()), 2)
        self.taps("usage", by=77); self.assertEqual(self.answers, [])   # someone else
        n = len(self.sent()); self.taps("usage"); self.assertEqual(self.answers, ["usage"]); self.assertEqual(self.sees() + self.owner_sees("👍"), ["👍 Thanks!"]); self.assertEqual(self.keyboard(), [])   # the message itself says it
        self.taps("usage"); self.taps("ok"); self.assertEqual(self.answers, ["usage"]); self.assertEqual(len(self.sent()), n)   # those buttons are gone
        self.assertFalse(os.path.exists(self.t.W.INBOX))   # the agent never hears of it
        self.out.tell("⏳ silent", **ASKS); self.assertEqual(self.sees(), ["⏳ silent\n\nWhat did you find?"]); self.out.back(); self.assertEqual(len(self.keyboard()), 2)   # it stopped again: asked again

    def test_an_answer_with_a_next_step(self):
        """A guide opens in the message, with buttons of its own. All is good again: no question is left."""
        self.out.tell("⏳ silent", **ASKS); self.taps("help"); self.assertEqual(self.owner_sees("🔎"), ["🔎 Look there"]); self.assertEqual([r[0]["callback_data"] for r in self.keyboard()], ["relay:alert:ok"])
        self.taps("usage"); self.assertEqual(self.answers, ["help"]); self.taps("ok"); self.assertEqual(self.answers, ["help", "ok"]); self.assertEqual(self.owner_sees("👍"), ["👍 Thanks!"])
        self.out.back(); self.assertEqual(self.sees(), [BACK]); self.assertEqual(self.keyboard(), [])

    def test_an_answer_that_telegram_doesnt_take_as_an_edit(self):
        self.out.tell("⏳ silent", **ASKS); again = self.unedited("Bad Request: message can't be edited"); self.taps("usage"); again(); self.assertEqual(self.sent()[-1], "👍 Thanks!")

    def test_a_tap_under_an_alert_that_another_took_the_place_of(self):
        """It couldn't be deleted: it loses its question, and says nothing any more."""
        self.out.tell("⏳ silent", **ASKS); old = self.out.last["id"]; self.out.next_is_new(); self.t.take_back = lambda m: False; self.out.tell("⚠️ stopped")
        self.assertEqual(self.sees(), [BACK, "⚠️ stopped"]); self.taps("usage", message=old); self.assertEqual(self.answers, []); (gone,) = self.tg.by(BOT, "editMessageReplyMarkup"); self.assertNotIn("reply_markup", gone)

    def test_a_reminder_is_always_new(self):
        self.out.tell("⚠️ stopped"); self.assertFalse(self.out.tell("⚠️ Ann wrote", remind=True).edited); self.assertEqual(self.sees(), ["⚠️ Ann wrote"]); self.out.back(); self.assertEqual(self.sees(), [BACK])

    def test_the_alert_of_an_older_version(self):
        """It kept the message's id with the session. When it's over that message says so, and the next one takes its place."""
        self.out.tell("⚠️ stopped"); mid = self.out.last["id"]; st = self.t.R.state; self.out.forget()
        with st.editing(st.ROUTER) as r: r["alert_msg"], r["alert_open"] = mid, True
        self.t = self.restart(); self.out = self.t.outage; self.assertTrue(self.out.down); self.out.back(); self.assertEqual(self.sees(), [BACK])
        self.assertFalse(self.out.tell("⚠️ again").edited); self.assertEqual(self.sees(), ["⚠️ again"])

    def test_a_message_that_was_deleted(self):
        self.out.tell("⚠️ stopped"); again = self.unedited("Bad Request: message to edit not found")
        self.out.tell("⚠️ stopped"); self.assertTrue(self.out.back()); self.assertFalse(self.out.down); self.assertEqual(len(self.sent()), 1)
        self.assertFalse(self.out.tell("⚠️ stopped").edited); again(); self.assertEqual(len(self.sent()), 2)

    def test_telegram_is_down_for_a_moment(self):
        """The watchdog tries again: a message that says "stopped" must not stay for good."""
        self.out.tell("⚠️ stopped"); again = self.unedited("Bad Gateway", 502); self.assertFalse(self.out.back()); self.assertTrue(self.out.down); again(); self.assertTrue(self.out.back()); self.assertEqual(self.sees(), [BACK])

    def test_another_bot_says_it(self):
        """To an owner who never opened this one: its message is edited there, in this one's words."""
        went = []; self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"; self.addCleanup(setattr, self.tg, "refuse", ())
        self.t.tell_through = lambda t, text, buttons=None, edit=None: (went.append((text, len(buttons or []), edit)), edit is None and 71 or True)[1]
        self.out.tell("⏳ I'm silent", **ASKS); self.out.back(); self.assertIsNone(self.out.tapped("bot", 71, "usage"))
        self.out.tell("⏳ I'm silent", **ASKS); self.assertTrue(self.out.tapped("other", 71, "usage")); self.out.back()
        self.assertEqual(went, [("⏳ I'm silent\n\nWhat did you find?", 2, None), (BACK + "\n\nWhat did you find?", 2, 71), ("⏳ I'm silent\n\nWhat did you find?", 2, 71), ("👍 Thanks!", 0, 71), (BACK, 0, 71)])

    def test_an_agent_that_was_let_go(self):
        self.out.tell("⚠️ stopped"); self.t.disconnect(); self.assertFalse(self.out.told); self.t = self.restart(); self.assertFalse(self.t.outage.told)


if __name__ == "__main__": unittest.main()
