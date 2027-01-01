"""Grok Bot takes a message and does nothing after it, as when its owner's usage ran out (server/agents/grokbot/quiet.py): the owner
hears it once. Its routine said "ok", so nothing else shows it."""
import unittest
from unittest import mock

from inside import wait_for
from setups import FRIEND, GROUP, GROUP_CHAT, OWNER, REPLY, GrokBot

MIN = 60 * 0.02   # a minute, with this test's RELAY_TIME_SCALE


class TestQuiet(GrokBot, unittest.TestCase):
    def setUp(self):
        super().setUp(); self.t.grok.P.OWN = True

    def pass_(self, minutes):
        """So much time goes by, for who waits and for when the owner was told; and the bot's checks run, as every 30 s."""
        with self.t.grok._edit() as g:
            g["waits"] = {k: at - minutes * MIN for k, at in g.get("waits", {}).items()}
            if "silent_at" in g: g["silent_at"] -= minutes * MIN
        self.t.grok.quiet.tick()

    def told(self): return [m for m in self.said() if "hasn't answered for 30 minutes" in m]
    def waits(self): return self.t.grok._load().get("waits", {})

    def test_the_owner_hears_it_once(self):
        self.assertEqual(self.takes("first"), 200); self.assertEqual(self.woken("first"), 1)
        self.pass_(29); self.assertEqual(self.told(), [])
        self.pass_(2); self.assertEqual(len(self.told()), 1); self.assertIn("Settings → Usage", self.told()[0])
        self.takes("are you there?"); self.pass_(60 * 30); self.assertEqual(len(self.told()), 1)   # the same silence, also a day later
        self.assertTrue(any("silent for" in l and "was told" in l for l in self.lines))

    def test_the_server_checks_by_itself(self):
        """The watchdog's loop runs it, for a bot with no session."""
        self.takes("first")
        with self.t.grok._edit() as g: g["waits"] = {k: at - 31 * MIN for k, at in g["waits"].items()}
        naps = iter([None])
        def nap(s):
            if next(naps, "over") == "over": self.t.stopped = True
        with mock.patch("server.bot.time.sleep", nap): self.t._watchdog_loop()
        self.assertEqual(len(self.told()), 1)

    def test_an_answer_ends_it(self):
        for name, args in (("send", {"chat": str(OWNER), "text": "hi"}), ("skip", {"chat": str(OWNER)})):
            with self.subTest(name): self.takes("first"); self.assertTrue(self.waits()); self.call(name, **args); self.assertEqual(self.waits(), {}); self.pass_(60); self.assertEqual(self.told(), [])

    def test_a_long_task_gets_its_time_from_the_last_sign_of_life(self):
        self.takes("first"); self.pass_(25); self.call("progress", chat=str(OWNER), text="working"); self.pass_(25); self.assertEqual(self.told(), [])
        self.pass_(6); self.assertEqual(len(self.told()), 1)

    def test_its_message_says_when_it_is_over(self):
        """Quietly, and the same one says it when Grok Bot goes silent again without having written."""
        sees = lambda: [m[:12] for m in self.owner_sees("⏳ Grok Bot", "🟢 I'm answering")]; quiet, over = "⏳ Grok Bot hasn't"[:12], "🟢 I'm answering again"[:12]
        self.takes("first"); self.pass_(31); self.t._back_tick(); self.assertEqual(sees(), [quiet])   # its routine still says ok
        self.call("skip", chat=str(OWNER)); self.t._back_tick(); self.assertEqual(sees(), [over])
        self.takes("second"); self.pass_(31); self.assertEqual(sees(), [quiet]); self.assertEqual(len(self.told()), 1)
        self.call("send", chat=str(OWNER), text="back"); self.t._back_tick(); self.pass_(60 * 24); self.takes("third"); self.pass_(31); self.assertEqual((sees(), len(self.told())), ([quiet], 2))

    def test_a_call_that_fails_answers_nothing(self):
        self.takes("first"); self.call("send", chat="12345", text="to nobody"); self.assertTrue(self.waits())

    def test_the_next_silence_is_told_a_day_later_at_the_earliest(self):
        self.takes("first"); self.pass_(31); self.call("send", chat=str(OWNER), text="back")
        self.takes("second"); self.pass_(31); self.assertEqual(len(self.told()), 1)
        self.call("send", chat=str(OWNER), text="back"); self.pass_(60 * 24); self.takes("third"); self.pass_(31); self.assertEqual(len(self.told()), 2)

    def test_messages_that_need_no_answer(self):
        """In a smart group one may be for someone else, and nobody waits after a command, a reaction or another bot's message."""
        q = self.t.grok.quiet
        for d in ({"maybe_for_you": True}, {"from": "x [bot]"}, {"command": "status"}, {"edited": True}, {"text": "[reaction] 👍"}):
            with self.subTest(d): q.came({"chat_id": GROUP, "from": "M", "text": "hi", **d}); self.assertEqual(self.waits(), {})
        self.takes("/status"); self.assertEqual(self.waits(), {})

    def test_the_start_asks_the_owner(self):
        """It has a better way (Bot.on_silent): then the bot says nothing itself, unless that way fails."""
        asked, went = [], [True]; self.t.on_silent = lambda t, where, new: asked.append((t, where)) or went[0]
        self.takes("first"); self.pass_(31); self.assertEqual((asked, self.told()), ([(self.t, None)], []))
        went[0] = False; self.call("send", chat=str(OWNER), text="back"); self.pass_(60 * 24); self.takes("second"); self.pass_(31); self.assertEqual((len(asked), len(self.told())), (2, 1))

    def test_one_who_waits_in_a_group(self):
        """The owner hears it, not the group."""
        self.takes("hello", FRIEND, GROUP_CHAT, **REPLY); self.assertEqual(list(self.waits()), [str(GROUP)])
        self.pass_(31); self.assertEqual(len(self.told()), 1); self.assertEqual([m for m in self.said(GROUP) if "30 minutes" in m], [])

    def test_stop_and_new_end_that_chats_wait(self):
        for cmd in ("/stop", "/new"):
            with self.subTest(cmd):
                self.takes("elsewhere", FRIEND, GROUP_CHAT, **REPLY); self.takes("first"); self.assertEqual(len(self.waits()), 2)
                self.takes(cmd); self.assertEqual(list(self.waits()), [str(GROUP)])
        self.t.grok.deliver({"group_removed": GROUP}, {}); self.assertEqual(self.waits(), {})

    def test_a_routine_that_refuses_has_its_own_note(self):
        self.takes("first"); self.routine.status = 400; self.takes("second"); self.pass_(31); self.assertEqual((len(self.notes()), self.told()), (1, []))
        self.assertEqual(list(self.waits()), [str(OWNER)])

    def test_a_kept_message_waits_from_when_it_was_taken(self):
        self.routine.status = 400; self.takes("first"); self.assertEqual(self.waits(), {})
        self.works(); self.takes("second"); wait_for(lambda: not self.t.grok.kept.waiting, "nothing left"); self.assertEqual(list(self.waits()), [str(OWNER)])
        self.pass_(31); self.assertEqual(len(self.owner_sees("⏳ Grok Bot hasn't answered for 30 minutes")), 1); self.assertEqual(self.told(), [])   # it answered nobody since the last alert: that one says it

    def test_a_restart_keeps_since_when(self):
        self.takes("first"); self.pass_(20); self.t = self.restart(); self.pass_(11); self.assertEqual(len(self.told()), 1)
        self.t = self.restart(); self.pass_(31); self.assertEqual(len(self.told()), 1)

    def test_a_new_setup_or_another_agent_starts_over(self):
        self.takes("first"); self.pass_(31); self.set_routine(); g = self.t.grok._load()
        self.assertFalse({"waits", "silent", "silent_at"} & set(g))
        self.takes("second"); self.t.disconnect(); self.t.grok.quiet.tick(); self.assertEqual(self.waits(), {}); self.assertEqual(len(self.told()), 1)

    def test_another_agent_has_the_bot(self):
        self.takes("first"); self.t.R.events.set_emit(self.t.R.tools.event_sink); self.pass_(31); self.assertEqual(self.told(), [])

    def test_an_owner_who_never_opened_the_bot(self):
        """They hear it the other way (Bot.tell_owner)."""
        went = []; self.t.tell_through = lambda t, text, **more: went.append(text) or True
        self.tg.refuse, self.tg.refuse_why = {"sendMessage", "sendRichMessage"}, "Bad Request: chat not found"
        self.t.grok.quiet.came({"chat_id": GROUP, "from": "M", "text": "hi"}); self.pass_(31)
        self.assertEqual(len(went), 1); self.assertIn("hasn't answered for 30 minutes", went[0])


if __name__ == "__main__":
    unittest.main()
