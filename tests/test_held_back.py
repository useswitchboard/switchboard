"""Nothing said to a bot gets lost on the way to its agent: what a limit holds back, what an app splits, what came before the
bot was addressed, an edit, and a pickup whose answer never arrives. Each was seen or reproduced in December 2026, most with a real Muse."""
import json, os, sys, time, unittest
from unittest import mock

import setups
from setups import OWNER

BOT = {"id": 5, "first_name": "Other", "username": "OtherBot", "is_bot": True}
GROUP = {"id": -100555, "type": "supergroup", "title": "Team"}
ANN, EVE = {"id": OWNER, "first_name": "Ann"}, {"id": 777, "first_name": "Eve"}


def text(tag, n=700): return f"START-{tag} " + " ".join(f"w{i}" for i in range(9000))[:n] + f" END-{tag}"


class Base(setups.OnTheMuse, setups.MuseBot):
    def begin(self, **env):
        p = mock.patch.dict(os.environ, dict({"RELAY_BOT_MIN_INTERVAL": "0"}, **env)); p.start(); self.addCleanup(p.stop)
        self.me = f"@{self.t.username} "; self.R = self.t.R

    def say(self, frm, words, kind="message", **more):
        mid = more.pop("message_id", self.n + 1); now = int(time.time())
        self.arrives(**{kind: dict({"message_id": mid, "date": now, "text": words, "chat": GROUP, "from": frm}, **more)}); return mid

    def got(self):
        """What the Muse is given now, and it answers it: the events of its request files."""
        self.run_sb("@bot3001", "queue"); d, out = os.path.join(self.d, "pending"), []
        for f in sorted(os.listdir(d)):
            out += json.load(open(os.path.join(d, f)))["events"]; os.replace(os.path.join(d, f), os.path.join(self.d, "done", f))
        return out

    def texts(self): return [e["text"].replace(self.me, "") for e in self.got()]

    def release(self):
        with self.t.update_lock: self.R.handler.release_held()


class TestBotsThatTalkToTheBot(Base, unittest.TestCase):
    def test_what_the_limit_holds_back_comes_whole_when_a_person_writes(self):
        self.begin(); long = text("51")
        for i in range(1, 51): self.say(BOT, f"{self.me}{i}")
        self.assertEqual(self.texts(), [str(i) for i in range(1, 51)])
        self.say(BOT, self.me + long); self.say(BOT, self.me + "52"); self.assertEqual(self.got(), [])   # the loop ends here
        self.release(); self.assertEqual(self.got(), [])
        self.say(EVE, "is anyone there?"); self.assertEqual(self.texts(), [long, "52"])   # not even said to the bot
        self.say(BOT, self.me + "53"); self.assertEqual(self.texts(), ["53"])

    def test_a_stop_keeps_it_from_the_agent(self):
        self.begin()
        for i in range(52): self.say(BOT, f"{self.me}{i}")
        self.got(); self.say(ANN, f"/stop@{self.t.username}"); self.assertEqual([e.get("command") for e in self.got()], ["stop"])
        self.say(ANN, self.me + "what did it say last?"); (e,) = self.got(); self.assertIn("51", e["context"][-1])   # said, but no request

    def test_a_second_message_at_once_waits_a_moment(self):
        self.begin(RELAY_BOT_MIN_INTERVAL="0.7"); long = text("two")
        self.say(BOT, self.me + "one"); self.say(BOT, self.me + long); self.say(BOT, self.me + "three"); self.release()
        self.assertEqual(self.texts(), ["one"]); time.sleep(.8); self.release(); self.assertEqual(self.texts(), [long, "three"])

    def test_what_waits_survives_a_restart(self):
        self.begin(RELAY_BOT_MIN_INTERVAL="0.7"); self.say(BOT, self.me + "one"); self.say(BOT, self.me + "two"); self.got()
        self.R.access.HELD = self.R.access._load_held(); time.sleep(.8); self.release(); self.assertEqual(self.texts(), ["two"])

    def test_a_slow_exchange_is_not_cut_by_the_clock(self):
        self.begin(); self.say(BOT, self.me + "one"); real = time.time
        with mock.patch.object(sys.modules["server.apps.access"].time, "time", lambda: real() + 200): self.say(BOT, self.me + "two")
        with mock.patch.object(sys.modules["server.apps.access"].time, "time", lambda: real() + 1000): self.say(BOT, self.me + "three")
        self.assertEqual(self.texts(), ["one", "two", "three"])

    def test_the_same_words_again(self):
        self.begin()
        for _ in range(7): self.say(BOT, self.me + "please continue")
        self.assertEqual(len(self.got()), 5)   # again and again looks like a loop: the rest waits for a person
        self.say(EVE, "hm"); self.assertEqual(self.texts(), ["please continue"] * 2)

    def test_the_same_words_twice_at_once_are_one_message(self):
        self.begin(RELAY_BOT_MIN_INTERVAL="0.7"); self.say(BOT, self.me + "hi"); self.say(BOT, self.me + "hi"); time.sleep(.8); self.release()
        self.assertEqual(self.texts(), ["hi"])

    def test_a_bot_that_edits_its_message_as_it_works_sends_the_last_version(self):
        self.begin(RELAY_BOT_MIN_INTERVAL="0.7"); mid = self.say(BOT, self.me + "working"); self.assertEqual(self.texts(), ["working"])
        for w in ("working more", "done"): self.say(BOT, self.me + w, "edited_message", message_id=mid, edit_date=int(time.time()))
        self.release(); self.assertEqual(self.got(), []); time.sleep(.8); self.release()
        (e,) = self.got(); self.assertEqual((e["text"], e["edited"]), (self.me + "done", True))


class TestWhatCameBefore(Base, unittest.TestCase):
    def test_a_long_message_nobody_addressed_comes_whole(self):
        self.begin(); self.say(EVE, text("A", 3500)); self.say(EVE, self.me + "what do you think?")
        self.assertEqual(self.got()[0]["context"], ["Eve: " + text("A", 3500)])

    def test_many_messages_and_the_agent_is_told_what_is_left_out(self):
        self.begin()
        for i in range(53): self.say(EVE, f"chat {i}")
        self.say(EVE, self.me + "what was said?"); ctx = self.got()[0]["context"]
        self.assertEqual((ctx[0], ctx[1], len(ctx)), ("[3 earlier messages left out: only the latest are here]", "Eve: chat 3", 51))
        for i in range(7): self.say(EVE, text(str(i), 4000))
        self.say(EVE, self.me + "and now?"); ctx = self.got()[0]["context"]; self.assertLess(sum(map(len, ctx)), 20100); self.assertIn("END-6", ctx[-1])

    def test_a_cut_says_so(self):
        self.begin(); self.say(EVE, "x" * 8100); self.say(EVE, self.me + "?"); self.assertTrue(self.got()[0]["context"][0].endswith("… [cut here: 100 more characters]"))

    def test_a_quoted_message_comes_whole(self):
        self.begin(); old = {"message_id": 1, "date": 1, "chat": GROUP, "from": EVE, "text": text("Q", 3500)}
        self.say(EVE, self.me + "answer this", reply_to_message=old); self.assertEqual(self.got()[0]["reply_to"], old["text"])

    def test_a_member_over_the_limit_isnt_lost(self):
        self.begin(RELAY_MEMBER_RATE="2")
        for i in range(3): self.say(EVE, f"{self.me}question {i}")
        self.assertEqual(self.texts(), ["question 0", "question 1"]); self.say(ANN, self.me + "answer Eve"); self.assertIn("question 2", self.got()[0]["context"][0])

    def test_a_text_the_app_split(self):
        for who in (EVE, BOT):
            with self.subTest(who["first_name"]):
                self.begin(); self.say(who, self.me + text("one", 4030)); self.say(who, text("two", 4030)); self.say(who, text("three", 500)); self.say(who, "by the way")
                self.assertEqual([t.split()[0] for t in self.texts()], ["START-one", "START-two", "START-three"])
                self.say(ANN, self.me + "?"); self.assertEqual(self.got()[0]["context"][-1].split(": ")[1], "by the way")   # that wasn't part of it

    def test_a_short_message_after_a_long_one_much_later_isnt_a_part(self):
        self.begin(); self.say(EVE, self.me + text("one", 4030)); self.say(EVE, "lunch?", date=int(time.time()) + 9); self.assertEqual(len(self.got()), 1)


class TestEditsAndLostPickups(Base, unittest.TestCase):
    def test_an_edit_after_the_muse_has_the_message(self):
        self.begin(); mid = self.say(ANN, self.me + "at 3"); self.assertEqual(self.texts(), ["at 3"])
        for at, words in ((1, "at 5"), (2, "at 6")):
            self.say(ANN, self.me + words, "edited_message", message_id=mid, edit_date=at); (e,) = self.got(); self.assertEqual((e["text"], e["edited"]), (self.me + words, True))
        self.say(ANN, self.me + "at 6", "edited_message", message_id=mid, edit_date=3); self.assertEqual(self.got(), [])   # a link's preview: nothing new

    def test_an_edit_that_couldnt_be_saved_comes_again(self):
        self.begin(); mid = self.say(ANN, self.me + "at 3"); self.got(); real, n = self.R.spool.put, []
        def put(*a): n.append(1); return real(*a) if len(n) > 1 else (_ for _ in ()).throw(OSError("disk full"))
        with mock.patch.object(self.R.spool, "put", put): self.say(ANN, self.me + "at 5", "edited_message", message_id=mid, edit_date=1)   # the poller asks for it again
        self.assertEqual((len(n), self.texts()), (2, ["at 5"]))

    def test_an_answer_that_gets_lost_comes_again(self):
        """The server handed the messages over, and the Muse never got them."""
        self.begin(); self.say(ANN, self.me + "important"); lost, real = [], self.m.command
        def command(cmd, *a, **kw):
            out = real(cmd, *a, **kw)
            if cmd == "take" and "important" in out["out"] and not lost: lost.append(1); raise SystemExit   # the connection ends with no answer
            return out
        with mock.patch.object(self.m, "command", command), mock.patch.dict(self.env, SB_RETRY_503="0.1"): self.assertEqual(self.texts(), ["important"])
        self.assertEqual((lost, self.got(), self.m.S.pending(self.m.S.LANE)), ([1], [], []))   # once, and the server let go of it

    def test_messages_saved_before_the_connection_broke_are_answered(self):
        self.begin(); self.say(ANN, self.me + "one"); real, n = self.m.command, []
        def command(cmd, *a, **kw):
            if cmd == "take" and (n.append(1) or len(n) > 1): raise SystemExit
            return real(cmd, *a, **kw)
        with mock.patch.object(self.m, "command", command), mock.patch.dict(self.env, SB_RETRY_503=""): self.assertEqual(self.texts(), ["one"])
        self.assertEqual(self.got(), [])   # the server still had it, and it isn't handed over twice
        self.assertEqual(self.m.S.pending(self.m.S.LANE), [])

    def test_a_button_tap_isnt_handed_over_twice_either(self):
        self.begin(); self.m.deliver({"chat_id": OWNER, "from": "Ann", "text": "[button] Yes"}, {})
        one = json.loads(self.m.command("take", [], own_memory=True, rules="", got=[])["out"].splitlines()[1][6:])
        self.assertEqual(len(self.got()), 1); self.assertTrue(one["key"]); self.assertEqual(self.got(), [])

    def test_a_program_from_before_this(self):
        self.begin(); self.say(ANN, self.me + "hi"); self.assertNotIn('"key"', self.m.command("take", [], own_memory=True)["out"]); self.assertEqual(self.m.S.pending(self.m.S.LANE), [])

    def test_only_its_own_events_can_be_let_go(self):
        self.begin(); self.say(ANN, self.me + "hi"); self.m.command("take", [], own_memory=True, rules="", got=["../../access", "1"]); self.assertEqual(self.texts(), ["hi"]); self.assertTrue(os.path.exists(self.R.state.path("access.json")))


class TestAGrokBotRoutineFromBefore(unittest.TestCase):
    def test_what_came_before_is_dropped_first(self):
        from server.agents.grokbot import sink
        R = mock.Mock(); R.grok_sink.body = lambda b: json.dumps({"answer": b}, ensure_ascii=False)
        d = {"chat_id": 1, "text": "the question", "context": ["Eve: " + "a" * 3000, "Eve: " + "b" * 3000], "reply_to": "c" * 4500}
        block, new = sink.without_context(R, "ANSWER\nEVENT " + json.dumps(d, ensure_ascii=False), d)
        self.assertLessEqual(len(R.grok_sink.body(block)), sink.READ); self.assertIn("the question", block); self.assertIn("cut here", new["reply_to"]); self.assertEqual(json.loads(block.split("EVENT ")[1]), new)


if __name__ == "__main__": unittest.main()
