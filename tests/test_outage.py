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
        self.t.on_alert_answer = lambda t, key: (self.answers.append(key), "👍 Thanks!" if key != "help" else None)[1]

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
        self.assertFalse(self.out.tell("⚠️ stopped").edited); self.assertEqual(self.sees(), [BACK, "⚠️ stopped"])

    def test_a_restart_knows_the_message(self):
        self.out.tell("⚠️ stopped"); self.t = self.restart(); self.out = self.t.outage
        self.assertTrue(self.out.tell("⚠️ stopped").edited); self.out.back(); self.assertEqual(self.sees(), [BACK]); self.assertFalse(self.out.down)

    def test_too_soon_for_a_new_one(self):
        """The last one says it, and a new one is due later. Then the last one says that it was back."""
        self.assertFalse(self.out.tell("⚠️ stopped", new=False)); self.assertEqual(self.sees(), [])   # there is no last one
        self.out.tell("⚠️ stopped"); self.out.back(); self.out.next_is_new(); self.assertTrue(self.out.tell("⚠️ stopped", new=False).edited)
        self.assertTrue(self.out.hushed); self.assertEqual(self.sees(), ["⚠️ stopped"]); self.assertFalse(self.out.tell("⚠️ stopped").edited)
        self.assertFalse(self.out.hushed); self.assertEqual(self.sees(), [BACK, "⚠️ stopped"])

    def test_the_question_stays_until_it_is_answered(self):
        self.out.tell("⏳ silent", **ASKS); self.assertEqual(self.sees(), ["⏳ silent\n\nWhat did you find?"]); self.assertEqual([[b["callback_data"] for b in row] for row in self.keyboard()], [["relay:alert:usage", "relay:alert:ok"], ["relay:alert:help"]])
        self.out.back(); self.assertEqual(self.sees(), [BACK + "\n\nWhat did you find?"]); self.assertEqual(len(self.keyboard()), 2)
        self.taps("usage", by=77); self.assertEqual(self.answers, [])   # someone else
        self.taps("usage"); self.assertEqual(self.answers, ["usage"]); self.assertEqual(self.sent()[-1], "👍 Thanks!"); (gone,) = self.tg.by(BOT, "editMessageReplyMarkup"); self.assertNotIn("reply_markup", gone)
        self.assertFalse(os.path.exists(self.t.W.INBOX))   # the agent never hears of it
        self.out.tell("⏳ silent", **ASKS); self.assertEqual(len(self.keyboard()), 2); self.taps("help"); self.assertEqual(len(self.sent()), 2)   # nothing to say about that one here
        self.out.back(); self.assertEqual(self.sees()[0], BACK); self.assertEqual(self.keyboard(), [])

    def test_a_second_tap_is_none(self):
        self.out.tell("⏳ silent", **ASKS); again = self.unedited("Bad Request: message is not modified"); self.taps("ok"); self.assertEqual(self.answers, []); again()

    def test_a_message_that_was_deleted(self):
        self.out.tell("⚠️ stopped"); again = self.unedited("Bad Request: message to edit not found")
        self.out.tell("⚠️ stopped"); self.assertTrue(self.out.back()); self.assertFalse(self.out.down); self.assertEqual(len(self.sent()), 1)
        self.assertFalse(self.out.tell("⚠️ stopped").edited); again(); self.assertEqual(len(self.sent()), 2)

    def test_telegram_is_down_for_a_moment(self):
        """The watchdog tries again: a message that says "stopped" must not stay for good."""
        self.out.tell("⚠️ stopped"); again = self.unedited("Bad Gateway", 502); self.assertFalse(self.out.back()); self.assertTrue(self.out.down); again(); self.assertTrue(self.out.back()); self.assertEqual(self.sees(), [BACK])

    def test_another_bot_says_it(self):
        """To an owner who never opened this one: its message is edited there, in its words."""
        went = []; self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Bad Request: chat not found"; self.addCleanup(setattr, self.tg, "refuse", ())
        self.t.tell_through = lambda t, text, buttons=None, edit=None: (went.append((text, len(buttons or []), edit)), edit is None and 71 or True)[1]
        self.out.tell("⏳ I'm silent", other="⏳ It's silent", **ASKS); self.out.back(); self.out.answered("bot", 71); self.assertFalse(self.out.last["answered"])
        self.out.tell("⏳ I'm silent", other="⏳ It's silent", **ASKS); self.out.answered("other", 71); self.out.back()
        self.assertEqual(went, [("⏳ It's silent\n\nWhat did you find?", 2, None), ("🟢 It was disconnected, and now it's connected again. All good.\n\nWhat did you find?", 2, 71),
                                ("⏳ It's silent\n\nWhat did you find?", 2, 71), ("🟢 It was disconnected, and now it's connected again. All good.", 0, 71)])

    def test_an_agent_that_was_let_go(self):
        self.out.tell("⚠️ stopped"); self.t.disconnect(); self.assertFalse(self.out.told); self.t = self.restart(); self.assertFalse(self.t.outage.told)


if __name__ == "__main__": unittest.main()
