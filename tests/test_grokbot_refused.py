"""Grok Bot's routine doesn't take a message (server/agents/grokbot/kept.py): nothing is lost, the owner hears it once with what to
do, nothing shows "typing" meanwhile, and a message that the app sends again counts as one."""
import json, os, sys, threading, time, unittest

import setups
from fake_telegram import reply_text
from inside import Routine, wait_for
from setups import BOT, CLAIM, OWNER
from unittest import mock

FRIEND, GROUP = 77, -1009
GROUP_CHAT = {"id": GROUP, "type": "group", "title": "Team"}
REPLY = {"reply_to_message": {"message_id": 1, "date": 1, "chat": {"id": GROUP}, "from": {"id": 3001, "is_bot": True, "username": "bot3001"}}}
PASTE = "again\n"   # the end of what the owner is told to paste


class Refused(setups.OwnBot):
    AGENT, ENV = "grokbot", {"RELAY_DIRECT_ALLOW_HTTP": "1", "RELAY_TIME_SCALE": "0.02"}

    def setUp(self):
        super().setUp(); self.routine = Routine(); self.addCleanup(self.routine.shutdown)
        self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]; self.set_routine()
        self.lines = []; log = self.t._log; self.t._log = lambda *a: (self.lines.append(" ".join(map(str, a))), log(*a))

    def set_routine(self):
        """And its check has come (Grok.check): it's a wake of its own."""
        n = len(self.routine.checks); self.call("webhook_key"); self.assertIn("ok", self.call("set_router_webhook", url=self.routine.url))
        wait_for(lambda: len(self.routine.checks) > n, "the check"); time.sleep(0.05)

    def update(self, text, uid=OWNER, chat=None, **more):
        """One update as Telegram has it: the same one again is the same update."""
        self.n += 1
        return {"update_id": self.n, "message": {"message_id": self.n, "date": int(time.time()), "text": text, "chat": chat or {"id": uid, "type": "private"},
                                                 "from": {"id": uid, "first_name": "U"}, **more}}

    def takes(self, *a, **k): return self.t.take_update(self.update(*a, **k))

    def open(self, chat=OWNER):
        """How many messages the bot counts as waiting for their answer."""
        try:
            with open(f"{self.t.dir}/typing/{chat}") as f: return int(f.read())
        except FileNotFoundError: return 0

    def said(self, chat=OWNER): return [reply_text(m) for m in self.tg.by(BOT, "reply") if str(m["chat_id"]) == str(chat)]
    def notes(self, chat=OWNER): return [m for m in self.said(chat) if "right now, so I can't" in m]
    def got(self, text): return [b for _, b in self.routine.posts if text in b.decode()]
    def woken(self, text): return sum(any(l.startswith("EVENT ") and json.loads(l[6:])["text"] == text for l in json.loads(b)["answer"].splitlines()) for _, b in self.routine.posts)
    def kept(self): return [x["d"]["text"] for x in self.t.grok._load().get("kept", [])]
    def typing(self): return len(self.tg.by(BOT, "sendChatAction")) + len(self.tg.by(BOT, "sendMessageDraft"))
    def works(self): self.routine.status = 200; self.routine.posts.clear()

    def quiet(self):
        """Nothing shows "typing" or "Thinking…" from now on, also when a minute passes."""
        time.sleep(0.2); n = self.typing(); self.t.R.messenger._REFRESHED.clear(); time.sleep(0.6); self.assertEqual(self.typing(), n)


class TestRefused(Refused, unittest.TestCase):
    def test_a_refused_message_waits_for_the_new_setup(self):
        self.routine.status = 400
        self.assertEqual(self.takes("first"), 200)   # Telegram doesn't send it again
        self.assertEqual(self.takes("second"), 200)
        self.assertEqual(len(self.notes()), 1); self.assertIn("https://cloud.test/setup.md again", self.notes()[0]); self.assertNotIn("```", self.notes()[0])
        self.assertEqual((self.kept(), self.open()), (["first", "second"], 0)); self.quiet(); self.assertIn("doesn't get new messages", self.t.status())
        self.routine.shutdown(); self.routine = Routine(); self.set_routine()   # a new routine
        wait_for(lambda: not self.t.grok._load().get("kept"), "the kept messages"); time.sleep(0.3)
        self.assertEqual((len(self.got("first")), len(self.got("second"))), (1, 1))
        self.assertIsNone(self.t.away_note()); self.assertEqual(self.open(), 1)   # one wake, which one reply answers
        self.t._alert_ends(); self.assertEqual([p["text"] for p in self.tg.by(BOT, "editMessageText")], ["✅ Grok Bot is back and listening again."])   # what they were told says so
        self.call("send", chat=str(OWNER), text="both"); self.assertEqual(self.open(), 0); self.assertEqual(len(self.notes()), 1); self.assertEqual(self.t.status(), "Grok Bot connected")

    def test_the_setup_finds_the_bot_whose_routine_is_gone(self):
        """The Bot has no routine of that name any more, so what `bots` says is how it knows which bot to set up again. Others still see it as taken."""
        line = lambda: json.loads(self.call("bots").split("BOT ", 1)[1])
        self.assertEqual((line()["state"], line()["session"]), ("live", "Grok Bot"))
        self.routine.status = 401; self.takes("first")
        self.assertEqual(line()["state"], "live"); self.assertTrue(line()["session"].startswith("Grok Bot, but its routine doesn't take messages now"))
        self.assertIn("don't add a new bot", line()["session"])   # it may follow an older setup text, which doesn't say so
        self.assertEqual(self.t.router_state("cse_other"), ("live", "Grok Bot"))
        self.assertIn("its routine doesn't take messages now", self.call("prompt", name="setup"))
        self.routine.shutdown(); self.routine = Routine(); self.set_routine()
        self.assertEqual(line()["session"], "Grok Bot")

    def test_one_reply_to_all_that_was_kept(self):
        """The Bot's own conversation answers what was kept in one reply: nothing stays open, also when a delivery failed in between."""
        self.t.grok.P.OWN = True; self.routine.status = 400; self.takes("first"); self.takes("second"); self.assertEqual(self.open(), 0)
        self.works(); self.takes("third")
        wait_for(lambda: all(self.got(x) for x in ("first", "second", "third")), "all three"); wait_for(lambda: not self.t.grok.kept.waiting, "nothing left"); time.sleep(0.2)
        self.assertGreater(self.open(), 0); time.sleep(0.5)   # past READ_S: 0.4 s here
        self.call("send", chat=str(OWNER), text="all three"); self.assertEqual(self.open(), 0); self.quiet()
        self.routine.status = 503; u = self.update("fourth")
        for _ in range(3): self.assertEqual(self.t.take_update(u), 500)
        self.works(); self.assertEqual(self.t.take_update(u), 200); self.assertEqual(self.open(), 1); time.sleep(0.5)
        self.call("send", chat=str(OWNER), text="four"); self.assertEqual(self.open(), 0)

    def test_the_same_routine_takes_messages_again(self):
        """As it did on 2026-12-25, with no new setup: the next message, or a while, brings what waited."""
        self.routine.status = 400; self.takes("first"); self.works(); self.takes("second")
        wait_for(lambda: self.got("first") and self.got("second"), "both"); wait_for(lambda: not self.t.grok.kept.waiting, "nothing left")
        self.assertIsNone(self.t.away_note()); self.assertNotIn("refused", self.t.grok._load())
        self.takes("third"); wait_for(lambda: self.got("third"), "the third")
        with mock.patch.object(sys.modules["server.agents.grokbot.kept"], "FIRST_S", 25):   # 0.5 s here
            self.routine.status = 400; self.takes("fourth"); self.works(); wait_for(lambda: self.got("fourth"), "it, with no new message")
        self.assertEqual(sum("doesn't take new messages" in m for m in self.said()), 2)   # each outage once

    def test_the_message_that_gets_through_isnt_told_it_waits(self):
        """The routine is tried before anyone hears that it refuses: the first message after it works again is only answered."""
        self.routine.status = 400; self.takes("first"); self.assertEqual(len(self.notes()), 1)
        self.t.away_told.clear(); self.takes("second")   # over a minute later, and it still refuses
        wait_for(lambda: len(self.notes()) == 2, "the note again"); time.sleep(0.3)   # past that try
        self.t.away_told.clear(); self.works(); self.takes("third")
        wait_for(lambda: not self.t.grok.kept.waiting, "nothing left"); time.sleep(0.2)
        self.assertEqual([self.woken(x) for x in ("first", "second", "third")], [1, 1, 1]); self.assertEqual(len(self.notes()), 2)

    def test_one_message_that_it_refuses(self):
        """The others go past it, and it's given up."""
        self.routine.refuses = "poison"; self.takes("poison"); self.assertEqual(self.kept(), ["poison"]); self.takes("fine")
        wait_for(lambda: self.got("fine") and not self.t.grok.kept.refused, "the other one"); self.assertEqual(self.kept(), ["poison"])
        for n in range(3): self.takes(f"more {n}"); wait_for(lambda: self.got(f"more {n}"), "the next"); time.sleep(0.05)
        self.assertEqual(self.kept(), ["poison"])   # not for a few quick messages: the refusal may be about a limit
        notes = len(self.notes())
        for n in range(2): time.sleep(1.3); self.takes(f"later {n}"); wait_for(lambda: self.got(f"later {n}"), "the next")   # over FIRST_S apart
        wait_for(lambda: not self.t.grok.kept.waiting, "it's given up"); self.assertEqual((self.kept(), len(self.notes())), ([], notes))
        self.assertTrue(any("given up" in l for l in self.lines)); self.assertFalse(any("poison" in l for l in self.lines)); self.assertEqual(self.woken("fine"), 1)

    def test_it_takes_one_and_then_refuses_again(self):
        """That's the routine, not the messages: none is given up, and the owner hears it."""
        post, left = self.t.grok.P._post, [0]
        def one(*a):
            if not left[0]: raise sys.modules["server.agents.grokbot.sink"].Refused("HTTP Error 400")
            left[0] -= 1; post(*a)
        self.t.grok.P._post = one; texts = [f"m{n}" for n in range(5)]
        for x in texts: self.takes(x, 50 if x == "m0" else FRIEND, *([] if x == "m0" else [dict(GROUP_CHAT, id=GROUP - int(x[1]))]), **({} if x == "m0" else REPLY))
        n = len(self.kept()); self.assertGreater(n, 1); self.t.grok.kept._tries = 0; notes = len(self.notes()); left[0] = 1
        with self.t.grok.kept._lock: self.t.grok.kept._soon()
        wait_for(lambda: len(self.kept()) == n - 1, "one gets through"); wait_for(lambda: len(self.notes()) > notes, "the owner hears it", 20)
        time.sleep(3); self.assertEqual(len(self.kept()), n - 1); self.assertTrue(self.t.grok.kept.refused)

    def test_the_order_in_a_chat(self):
        self.routine.status = 400
        for x in ("poison 1", "poison 2", "poison 3", "poison 4", "one", "two", "three"): self.takes(x)
        self.works(); self.routine.refuses = "poison"; self.set_routine(); wait_for(lambda: not [x for x in self.kept() if "poison" not in x], "all")
        self.assertEqual([x for _, b in self.routine.posts if b"poison" not in b for l in json.loads(b)["answer"].splitlines() if l.startswith("EVENT ") for x in [json.loads(l[6:])["text"]]], ["one", "two", "three"])

    def test_a_save_that_fails(self):
        self.routine.status = 400; self.t.keep_state = mock.Mock(side_effect=OSError("disk")); self.takes("first"); self.works(); self.takes("second")
        wait_for(lambda: self.got("first") and self.got("second"), "both")

    def test_one_whose_note_cant_be_sent(self):
        """Too long, and the sender blocked the bot: the others go past it, and it's given up."""
        self.routine.status = 400
        for x in ("stuck", "one"): self.takes(x)
        deliver = self.t.grok.P.deliver
        def blocked(d, u):
            if d["text"] == "stuck": raise RuntimeError("blocked by the user")
            return deliver(d, u)
        self.t.grok.P.deliver = blocked; self.works()
        with self.t.grok.kept._lock: self.t.grok.kept._soon()
        wait_for(lambda: self.got("one"), "the other one"); wait_for(lambda: not self.t.grok.kept.waiting, "it's given up", 20)

    def test_new_while_a_kept_one_is_being_sent(self):
        """The Bot's own conversation still hears that the chat starts over, with its next message."""
        self.t.grok.P.OWN = True; self.routine.status = 400; self.takes("old"); self.works(); post, sent = self.t.grok.P._post, threading.Event()
        def slow(*a): sent.set(); time.sleep(0.3); post(*a)
        self.takes("/new"); self.t.grok.kept._keep([{"chat_id": OWNER, "from": "U", "text": "before", "message_id": 1}]); self.t.grok.P._post = slow
        with self.t.grok.kept._lock: self.t.grok.kept._soon()
        self.assertTrue(sent.wait(5)); self.takes("/new"); wait_for(lambda: self.got("before"), "it went out"); time.sleep(0.2)
        self.assertEqual(self.t.grok._load().get("new"), [str(OWNER)])

    def test_messages_that_it_refuses_dont_hold_up_the_others(self):
        """Also when they're all at the front, and after a new setup."""
        self.routine.status = 400
        for x in ("poison 1", "poison 2", "poison 3", "one", "two"): self.takes(x)
        self.routine = Routine(); self.addCleanup(self.routine.shutdown); self.routine.refuses = "poison"; self.set_routine()   # the old one goes on refusing: it must not take the good ones first
        wait_for(lambda: not {"one", "two"} & set(self.kept()), "the good ones"); time.sleep(0.2)
        self.assertIsNone(self.t.away_note()); self.assertEqual(len(self.notes()), 1)

    def test_a_long_one_waits_for_the_check_of_a_new_setup(self):
        """Until the Bot's own conversation shows that it answers, it would only be told that it's too long."""
        self.routine.status = 400; long = "start " + "x" * 3800 + " FINISH"; self.takes(long); self.takes("and this?"); self.takes("elsewhere", FRIEND, GROUP_CHAT, **REPLY)
        self.works(); self.set_routine(); wait_for(lambda: self.got("elsewhere"), "the other chat's"); time.sleep(0.2)
        self.assertEqual(self.kept(), [long, "and this?"]); self.assertFalse([m for m in self.said() if "too long" in m])
        self.call("skip", chat="check:" + self.t.grok._load()["check"]["code"]); wait_for(lambda: self.got("and this?"), "the rest"); wait_for(lambda: not self.t.grok.kept.waiting, "nothing left")
        self.assertIn("FINISH", self.call("messages")); self.assertFalse([m for m in self.said() if "too long" in m])

    def test_a_long_one_just_after_the_setup_waits_too(self):
        self.takes("x" * 3900 + " FINISH"); self.assertEqual(len(self.kept()), 1); self.assertIsNone(self.t.away_note())
        self.call("skip", chat="check:" + self.t.grok._load()["check"]["code"]); wait_for(lambda: not self.t.grok.kept.waiting, "it's sent"); self.assertIn("FINISH", self.call("messages"))

    def test_disconnected_and_connected_again(self):
        self.t.R.tools.inbox_write({"chat_id": OWNER, "from": "U", "text": "long ago", "message_id": 1})
        self.routine.status = 400; self.takes("first"); self.t.disconnect(); self.works()
        self.t.set_agent("Grok Bot"); self.set_routine(); wait_for(lambda: self.got("first"), "what was kept"); time.sleep(0.2)
        self.assertEqual((self.woken("first"), self.got("long ago")), (1, []))

    def test_what_waits_is_saved(self):
        """A crash right after must not lose a message, nor send one again."""
        saved = []; self.t.keep_state = lambda: saved.append(self.kept()); last = lambda: saved[-1] if saved else None
        self.routine.status = 400; self.takes("first"); self.takes("second"); wait_for(lambda: last() == ["first", "second"], "both saved")
        self.works(); self.takes("third"); wait_for(lambda: last() == [], "saved without them")
        self.routine.status = 400; self.takes("fourth"); wait_for(lambda: last() == ["fourth"], "it's saved"); self.takes("/stop"); wait_for(lambda: last() == [], "saved after /stop")

    def test_group_chatter_goes_first_when_too_many_wait(self):
        with mock.patch.object(sys.modules["server.agents.grokbot.kept"], "MOST", 3):
            k = self.t.grok.kept; self.routine.status = 400; self.takes("mine")
            k._keep([{"chat_id": GROUP, "from": "M", "text": f"chat {n}", "maybe_for_you": True} for n in range(4)]); self.assertEqual(self.kept(), ["mine", "chat 2", "chat 3"])

    def test_stop_while_a_kept_one_is_being_sent(self):
        self.routine.status = 400; self.takes("old"); self.works(); post, sent = self.t.grok.P._post, threading.Event()
        def slow(*a): sent.set(); time.sleep(0.5); post(*a)
        self.t.grok.P._post = slow
        with self.t.grok.kept._lock: self.t.grok.kept._soon()
        self.assertTrue(sent.wait(5)); self.takes("/stop"); wait_for(lambda: self.got("old"), "it went out"); time.sleep(0.3)
        self.call("send", chat=str(OWNER), text="too late"); self.assertNotIn("too late", self.said()); self.assertEqual(self.open(), 0)

    def test_a_group_that_became_a_supergroup(self):
        for gone in ({"command": "new", "chat_id": -100900}, {"group_removed": -100900}):
            self.t.grok.kept._keep([{"chat_id": GROUP, "from": "M", "text": "old", "message_id": 1}])
            with mock.patch.object(self.t.R.state, "resolve", lambda key: str(key).replace(str(GROUP), "-100900")): self.t.grok.kept._over(gone)
            self.assertEqual(self.kept(), [])

    def test_several_that_dont_fit_in_one_wake(self):
        """Quotes and line breaks take twice the room."""
        self.t.grok.P.OWN = True; self.t.R.history.KEPT = False; self.routine.status = 400; texts = [c + '"\\' * 45 for c in "ABC"]
        for x in texts: self.takes(x)
        self.works(); self.takes("last"); wait_for(lambda: not self.t.grok.kept.waiting, "all sent")
        self.assertEqual([self.woken(x) for x in texts], [1, 1, 1])   # in a wake itself, not to be fetched

    def test_a_restart_keeps_them(self):
        self.routine.status = 400; self.takes("first"); self.t = self.restart(); self.assertTrue(self.t.away_note()); self.assertEqual((self.kept(), len(self.notes())), (["first"], 1))
        self.works(); self.takes("second"); wait_for(lambda: self.got("first") and self.got("second"), "both")

    def test_an_owner_who_cant_be_told_hears_it_at_start(self):
        self.tg.refuse, self.tg.refuse_why = {"sendMessage", "sendRichMessage"}, "Bad Request: chat not found"
        self.routine.status = 400; self.takes("from a group", FRIEND, {"id": GROUP, "type": "group", "title": "Team"}, reply_to_message={"message_id": 1, "date": 1, "chat": {"id": GROUP}, "from": {"id": 3001, "is_bot": True, "username": "bot3001"}})
        self.assertEqual(self.kept(), ["from a group"]); self.tg.refuse = (); n = len(self.notes())
        self.takes("/start"); self.assertEqual(len(self.notes()), n + 1); self.assertIn("cloud.test/setup.md again", self.notes()[-1])

    def test_someone_else_hears_something_else(self):
        a = self.t.R.access.load(); a["allowFrom"].append(str(FRIEND)); self.t.R.access.save(a)
        self.routine.status = 400; self.takes("hi", FRIEND); theirs = self.said(FRIEND)
        self.assertEqual(len(theirs), 1); self.assertIn("my owner", theirs[0]); self.assertNotIn("setup.md", theirs[0]); self.assertIn("setup.md again", self.said()[-1])
        self.takes("/start", FRIEND); self.assertEqual(self.said(FRIEND)[1:], theirs)

    def test_stop_and_new_end_what_waits(self):
        for cmd in ("/stop", "/new"):
            self.routine.status = 400; self.takes("old"); self.takes(cmd); self.assertEqual(self.kept(), []); self.works()
            self.takes("after " + cmd); wait_for(lambda: self.got("after " + cmd), "the next one"); self.assertEqual(self.got('\\"old\\"'), [])
            wait_for(lambda: not self.t.grok.kept.waiting, "nothing left")

    def test_disconnected_they_go_to_the_next_agent(self):
        self.routine.status = 400; self.takes("first"); self.t.disconnect(); self.assertIsNone(self.t.away_note())
        with open(self.t.W.INBOX) as f: self.assertIn("first", f.read())

    def test_what_grok_said_is_logged_without_secrets_or_messages(self):
        key = self.t.grok.P.SECRET; self.routine.status = 400
        self.routine.says = json.dumps({"error": "automation is paused", "key": key, "url": self.routine.url, "input": "my secret plan is to move to Lisbon"}).encode() + b" x" * 500
        self.takes("my secret plan is to move to Lisbon"); line = next(l for l in self.lines if "wake failed" in l)
        self.assertIn("HTTP Error 400", line); self.assertIn("automation is paused", line); self.assertLess(len(line), 450)
        for s in (key, self.routine.url, "Lisbon", "secret plan"): self.assertNotIn(s, line)


class TestSentAgain(Refused, unittest.TestCase):
    """A passing fault: Telegram sends the update again."""
    def test_it_counts_once(self):
        for status in (503, 429, 408):
            with self.subTest(status=status):
                self.routine.status = status; u = self.update(f"hello {status}"); seen = len(self.lines)
                for _ in range(3): self.assertEqual(self.t.take_update(u), 500)
                self.assertEqual((self.open(), self.kept(), self.notes()), (0, [], []))   # the agent wasn't handed it yet
                self.works(); self.assertEqual(self.t.take_update(u), 200); self.assertEqual((self.open(), len(self.routine.posts)), (1, 1))
                self.assertEqual(self.routine.posts[0][1].decode().count(f"hello {status}"), 1)   # not in its history too
                self.call("send", chat=str(OWNER), text="hi"); self.assertEqual(self.open(), 0)

    def test_a_reply_to_an_earlier_one_meanwhile(self):
        """It's counted when it comes again, so typing shows while the agent works on it."""
        self.takes("earlier"); self.assertEqual(self.open(), 1); u = self.update("later"); self.routine.status = 503; self.assertEqual(self.t.take_update(u), 500); self.assertEqual(self.open(), 1)
        self.call("send", chat=str(OWNER), text="to the earlier one"); self.assertEqual(self.open(), 0)
        self.routine.status = 200; self.assertEqual(self.t.take_update(u), 200); self.assertEqual(self.open(), 1); self.call("send", chat=str(OWNER), text="to the later one"); self.assertEqual(self.open(), 0)

    def test_another_bots_message_isnt_taken_for_a_repeated_one(self):
        """As on 2026-12-25: the loop guard threw the second try away."""
        self.dm(OWNER, "/mode mention"); a = self.t.R.access.load(); a.setdefault("groups", {})[str(GROUP)] = {"title": "Team"}; self.t.R.access.save(a)
        u = self.update("@bot3001 your turn", 88, {"id": GROUP, "type": "group", "title": "Team"}); u["message"]["from"].update(is_bot=True, username="other_bot")
        self.routine.status = 503; self.assertEqual(self.t.take_update(u), 500); self.works(); self.assertEqual(self.t.take_update(u), 200); self.assertEqual(len(self.got("your turn")), 1)


class TestOldRoutine(Refused, unittest.TestCase):
    """A routine from before one routine answered every chat."""
    def test_it_says_so_and_keeps_the_messages(self):
        with self.t.grok._edit() as g: g["v"] = 1; g["update_sent"] = "unreachable"   # its owner's DM failed
        self.t = self.restart(); note = lambda: [m for m in self.said() if "Switchboard update" in m]; self.assertEqual(note(), [])
        self.takes("/start"); self.assertEqual(len(note()), 1); self.assertNotIn("**", note()[0]); self.assertIn("setup.md", note()[0])
        self.takes("are you there?"); self.assertEqual((len(note()), self.kept(), self.open()), (2, ["are you there?"], 0)); self.quiet(); self.assertEqual(self.routine.posts, [])
        self.set_routine(); wait_for(lambda: self.got("are you there?"), "the kept message"); time.sleep(0.2); self.assertEqual(len(self.routine.posts), 1)
        self.call("send", chat=str(OWNER), text="yes"); self.assertEqual(self.open(), 0); self.assertIsNone(self.t.away_note())

    def test_what_an_older_version_left_in_the_inbox(self):
        with self.t.grok._edit() as g: g["v"] = 1; g["update_sent"] = True; g["held_from"] = 1
        for text in ("dropped", "/new", "one", "two " + "x" * 3000):
            self.t.R.tools.inbox_write({"chat_id": OWNER, "from": "U", **({"command": "new"} if text == "/new" else {"text": text, "message_id": 5})})
        self.t = self.restart(); self.set_routine(); wait_for(lambda: self.got("two x"), "the last one"); wait_for(lambda: not self.t.grok.kept.waiting, "nothing left")
        self.assertEqual((self.got("dropped"), self.woken("one"), self.woken("two " + "x" * 3000)), ([], 1, 1))


if __name__ == "__main__":
    unittest.main()
