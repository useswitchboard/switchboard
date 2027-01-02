"""A Muse that goes quiet while someone waits, or nears its usage limit (server/agents/muse/quiet.py), what its computer tells the
bell, and how a bot's files on it are kept as the server has them (server/agents/muse/sb.py)."""
import hashlib, json, os, subprocess, sys, tempfile, time, unittest, unittest.mock, urllib.request

import setups
from server.agents.muse import cli, quiet
from setups import BOT, OWNER

GROUP = {"id": -100555, "type": "supergroup", "title": "Team"}


class Quiet(setups.MuseBot):
    def setUp(self):
        super().setUp()
        self.t.watch["since"] = 0; self.told, self.usage = [], []
        def ask(t, where, new):
            if not t.outage.tell("⏳ I haven't answered.", ask="What did you find?", buttons=[[("🟢 All fine", "ok")]], new=new).edited: self.told.append(where)
        self.t.on_silent = ask
        self.t.on_usage = lambda t, used, resets: self.usage.append((used, resets))

    def later(self, s):
        """Time passes: everything that was noted is s older."""
        with self.t.R.state.editing(quiet.MUSE_FILE) as m:
            m["waits"] = {c: at - s for c, at in (m.get("waits") or {}).items()}
            for k in ("silent_at", "asked_at"):
                if k in m: m[k] -= s
        if self.t.outage.told: self.t.outage._save(at=self.t.outage.at - s)

    def waits(self): return set(self.m._state().get("waits") or {})
    def bell(self, **q): self.m.quiet.heard({k: [str(v)] for k, v in q.items()})
    def look(self): self.told.clear(); self.m.quiet.tick(); return self.told
    def after(self, s, **q): self.later(s); self.bell(**q); return self.look()
    def take(self, **kw): return self.m.command("take", [], own_memory=True, **kw)["out"]


class TestSilence(Quiet, unittest.TestCase):
    def test_told_after_half_an_hour_once(self):
        self.dm(OWNER, "hello"); self.take()
        self.assertEqual(self.after(29 * 60), []); self.assertEqual(self.after(61), ["collected"]); self.assertEqual(self.after(3600), [])

    def test_a_reply_ends_the_wait_and_progress_starts_it_again(self):
        self.dm(OWNER, "hello"); self.take(); self.later(1700); self.m.command("progress", [str(OWNER)], "🔍 searching…")
        self.assertEqual(self.after(1700), []); self.assertEqual(self.after(200), ["collected"])
        self.dm(OWNER, "and?"); self.m.command("send", [str(OWNER)], "Here it is"); self.assertEqual(self.waits(), set()); self.assertEqual(self.after(9999), [])

    def test_at_most_once_a_day(self):
        silence = lambda: (self.dm(OWNER, "hello"), self.take(), self.after(1801))[-1]
        self.assertEqual(silence(), ["collected"]); self.m.command("send", [str(OWNER)], "back")
        self.assertEqual(silence(), []); self.m.command("send", [str(OWNER)], "back"); self.later(quiet.TOLD_EVERY)
        self.assertEqual(silence(), ["collected"])

    # ------------------------------------------------------------ one message per outage (server/outage.py)
    ASK, BACK, ANSWERS = "⏳ I haven't answered.\n\nWhat did you find?", "🟢 I was disconnected, and now I'm connected again. All good.\n\nWhat did you find?", "🟢 I'm answering again. All good.\n\nWhat did you find?"
    def shows(self): return self.owner_sees("⏳ I haven't", "🟢 I was", "🟢 I'm answering")
    def off(self, s): self.m.quiet.bell_at = time.time() - s; return self.look()
    def group(self, text, chat=GROUP): self.arrives(message={"message_id": 41, "date": int(time.time()), "chat": chat, "from": {"id": OWNER, "first_name": "Ann"}, "text": "@bot3001 " + text})

    def test_its_message_says_when_the_computer_is_back_and_when_it_is_off_again(self):
        """Days of a computer that comes and goes, and a Muse that writes nothing: one message, always as it is now, with its buttons."""
        self.dm(OWNER, "hello"); self.later(1900); self.assertEqual(self.off(1900), ["computer_off"]); self.assertEqual(self.shows(), [self.ASK])
        for day in range(3):
            self.later(quiet.TOLD_EVERY); self.assertEqual(self.off(9999), []); self.assertEqual(self.shows(), [self.ASK])
            self.bell(); self.assertEqual(self.look(), []); self.assertEqual(self.shows(), [self.BACK]); self.assertIn("relay:alert:ok", self.tg.by(BOT, "editMessageText")[-1]["reply_markup"])
            self.assertEqual(self.off(590), []); self.assertEqual(self.shows(), [self.BACK]); self.assertEqual(self.off(601), []); self.assertEqual(self.shows(), [self.ASK])
        self.bell(); self.look(); self.later(29 * 60); self.bell(); self.look(); self.assertEqual(self.shows(), [self.BACK])
        self.later(61); self.bell(); self.assertEqual(self.look(), []); self.assertEqual(self.shows(), [self.ASK])   # its computer is on, and it still doesn't answer

    def test_its_message_says_when_it_answers_and_a_new_silence_is_a_new_message(self):
        self.dm(OWNER, "hello"); self.take(); self.after(1801); self.m.command("send", [str(OWNER)], "hi"); self.look(); self.assertEqual(self.shows(), [self.ANSWERS])
        self.dm(OWNER, "and?"); self.take(); self.assertEqual(self.after(1801), []); self.assertEqual(self.shows(), [self.ASK])   # the same day: that one is edited
        self.assertEqual(self.after(quiet.TOLD_EVERY - 1900), []); self.assertEqual(self.after(200), ["collected"]); self.assertEqual(self.shows(), [self.ASK])   # a new one, in place of it

    def test_a_message_it_never_answered_is_asked_about_once(self):
        """It works on in other chats: days later that old message is no reason to ask again. A new one in the same chat is."""
        self.dm(OWNER, "hello"); self.take(); self.assertEqual(self.after(1801), ["collected"])
        for _ in range(3):
            self.group("hi"); self.m.command("send", ["-100555"], "hi"); self.assertEqual(self.waits(), set())
            self.assertEqual(self.after(quiet.TOLD_EVERY + 9), []); self.assertEqual(self.shows(), [self.ANSWERS])
        self.dm(OWNER, "still there?"); self.assertEqual(self.after(1801), ["not_collected"]); self.later(quiet.TOLD_EVERY + 9)
        self.dm(OWNER, "hello??"); self.m.command("send", ["-100555"], "hi"); self.assertEqual(self.waits(), {str(OWNER)}); self.look(); self.assertEqual(self.after(1801), ["not_collected"])

    def test_a_group_that_became_a_supergroup_meanwhile(self):
        """Its wait began under the old id, and the answer goes to the new one."""
        self.group("hello", dict(GROUP, id=-555, type="group")); self.assertEqual(self.waits(), {"-555"})
        self.t.R.state.migrate_chat("-555", "-100555"); self.m.command("send", ["-100555"], "hi"); self.assertEqual(self.waits(), set())

    def test_stop_from_the_owner_is_no_sign_of_life(self):
        self.dm(OWNER, "hello"); self.later(1900); self.off(1900); self.dm(OWNER, "/stop"); self.assertEqual(self.waits(), set()); self.off(1900); self.assertEqual(self.shows(), [self.ASK])
        self.bell(); self.look(); self.assertEqual(self.shows(), [self.BACK]); self.off(1900); self.assertEqual(self.shows(), [self.BACK])   # nobody waits

    def test_an_older_version_asked(self):
        """There is no message to edit: nothing more is said until it did something."""
        self.dm(OWNER, "hello"); self.later(9999); now = int(time.time())
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.update(silent=True, silent_at=now - 5000, silent_where="computer_off")
        self.assertEqual(self.off(9999), []); self.bell(); self.assertEqual(self.look(), []); self.assertEqual(self.shows(), [])
        self.group("hi"); self.m.command("send", ["-100555"], "hi"); self.assertEqual(self.waits(), set()); self.assertEqual(self.after(quiet.TOLD_EVERY), [])

    def test_what_expects_no_answer(self):
        says = lambda **kw: self.arrives(message=dict({"message_id": 40, "date": int(time.time()), "chat": GROUP, "from": {"id": OWNER, "first_name": "Ann"}}, **kw))
        with self.t.R.state.editing("access.json") as a: a.setdefault("groups", {})["-100555"] = {"title": "Team", "mode": "smart"}
        says(text="lunch?"); self.assertEqual(self.waits(), set())   # in a smart group: maybe not for the bot
        says(text="@bot3001 lunch?", **{"from": {"id": 9, "first_name": "B", "username": "b_bot", "is_bot": True}}); self.assertEqual(self.waits(), set())
        self.dm(OWNER, "/status"); self.assertEqual(self.waits(), set())   # answered here
        self.dm(OWNER, "a question"); self.assertEqual(self.waits(), {str(OWNER)}); self.dm(OWNER, "/stop"); self.assertEqual(self.waits(), set())

    def test_an_answer_that_quotes_the_message_ends_the_wait(self):
        """The Muse may write --reply-to before the chat or after it."""
        for chat, ask in ((str(OWNER), lambda: self.dm(OWNER, "hello")), ("-100555", lambda: self.group("hello"))):
            for args in ([chat, "--reply-to", "41"], ["--reply-to", "41", chat]):
                with self.subTest(args=args):
                    ask(); self.assertEqual(self.waits(), {chat}); self.take(); self.assertIn("sent", self.m.command("send", args, "hi")["out"])
                    self.assertEqual(self.waits(), set()); self.assertEqual(self.after(quiet.TOLD_EVERY), [])
        self.dm(OWNER, "hello"); self.group("hello"); self.take(); self.m.command("send", ["--reply-to", "41", "-100555"], "hi")
        self.assertEqual(self.waits(), {str(OWNER)}); self.assertEqual(self.after(1801), ["collected"])   # the other chat still waits

    def test_a_send_that_was_refused_ends_no_wait(self):
        self.dm(OWNER, "hello"); self.take()
        for args in (["--reply-to"], [str(OWNER), "--reply-to"], ["--reply-to", "41"]):
            with self.subTest(args=args): self.assertRaises(ValueError, self.m.command, "send", args, "hi"); self.assertEqual(self.waits(), {str(OWNER)})
        self.assertEqual(self.after(1801), ["collected"])

    def test_an_answer_elsewhere_shows_its_alive(self):
        self.dm(OWNER, "hello"); self.arrives(message={"message_id": 41, "date": int(time.time()), "chat": GROUP, "from": {"id": OWNER, "first_name": "Ann"}, "text": "@bot3001 hi"})
        self.assertEqual(self.waits(), {str(OWNER), "-100555"}); self.take(); self.later(1700); self.m.command("send", ["-100555"], "hi")
        self.assertEqual(self.waits(), {str(OWNER)}); self.assertEqual(self.after(1700), []); self.assertEqual(self.after(200), ["collected"])

    def test_where_the_messages_are(self):
        def where(**q): self.m.quiet.said_at = self.m.quiet.took_at = 0; self.bell(**q); return self.m.quiet.where()
        self.dm(OWNER, "hello"); self.assertEqual(where(pending=0, processing=0), "not_collected"); self.take()
        self.assertEqual(where(), "collected")   # a hook script from before the counts
        self.assertEqual(where(pending=1, processing=1), "not_opened"); self.assertEqual(where(pending=0, processing=1), "not_finished")
        self.assertEqual(where(pending=0, processing=0), "finished"); self.assertEqual(where(pending=1, processing=0, used=100), "out_of_usage")
        self.m.quiet.bell_at = self.m.quiet.said_at = time.time() - 300; self.assertEqual(self.m.quiet.where(), "computer_off")

    def test_a_muse_that_chose_not_to_answer_isnt_silent(self):
        self.dm(OWNER, "thanks!"); self.take(); self.m.quiet.took_at -= 9; self.assertEqual(self.after(1801, pending=0, processing=0), []); self.assertEqual(self.waits(), set())

    def test_no_answer_needed(self):
        """From today's SB, and from an older one, whose "status" passes on what follows it."""
        for cmd, args in (("skip", [str(OWNER)]), ("status", ["skip", str(OWNER)])):
            with self.subTest(cmd): self.dm(OWNER, "thanks!"); self.take(); self.assertEqual(self.m.command(cmd, args)["out"], "skipped"); self.assertEqual(self.waits(), set()); self.assertEqual(self.after(9999), [])

    def test_where_the_messages_are_is_reported_all_along(self):
        said = []; listener = type("L", (), {"muse_state": staticmethod(lambda owner, bot, where, waited, **c: said.append((where, waited // 60, c.get("processing"))))})
        reports = sys.modules[type(self.m.quiet).__module__].reports; was = reports._listeners; reports.listen(listener); self.addCleanup(reports.listen, *was)
        look = lambda **q: (q and self.bell(**q), self.m.quiet.tick())
        look(); self.assertEqual(said, [])
        self.dm(OWNER, "hello"); look(pending=0, processing=0); look(); self.take(); self.m.quiet.took_at -= 9; look(pending=1, processing=0); look(pending=0, processing=1); look()
        self.m.command("send", [str(OWNER)], "hi"); look(); look()
        self.assertEqual([s[0] for s in said], ["not_collected", "not_opened", "not_finished", "answered"])
        self.dm(OWNER, "thanks"); look(); self.m.command("skip", [str(OWNER)]); look(); self.assertEqual(said[-1][0], "no answer needed"); n = len(said)
        look(pending=0, processing=0, used=12); look(pending=0, processing=0, used=19); self.assertEqual(len(said), n + 1); look(pending=0, processing=0, used=20); self.assertEqual(len(said), n + 2)

    def test_a_server_that_just_started_waits_for_the_bell(self):
        self.dm(OWNER, "hello"); self.t.watch["since"] = time.time(); self.assertEqual(self.after(1801), [])
        self.t.watch["since"] = 0; self.assertEqual(self.look(), ["not_collected"])

    def test_a_computer_that_stays_off_is_reported(self):
        """Its job turns it on every 5 minutes: off for 10, and two runs didn't come. Told once, and once when it's back, also after a restart."""
        said = []; listener = type("L", (), {"muse_computer": staticmethod(lambda owner, bot, step, s, waiting, age, used: said.append((str(owner), bot, step, s, waiting, age // 60, used)))})
        reports = sys.modules[type(self.m.quiet).__module__].reports; was = reports._listeners; reports.listen(listener); self.addCleanup(reports.listen, *was)
        def off(s): self.m.quiet.bell_at = time.time() - s; self.look()
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m["hooks_at"] -= 3600
        self.bell(pending=0, processing=0, used=40); self.look(); off(590); self.assertEqual(said, [])   # a job that came late, or a replaced computer
        off(601); off(700); (one,) = said; self.assertEqual(one, (str(OWNER), self.t.id, "off", 601, 0, 60, 40))
        self.m.quiet = type(self.m.quiet)(self.m); self.look(); self.assertEqual(len(said), 1)   # a restart: it was told
        self.dm(OWNER, "hello"); self.bell(); self.look(); self.look()
        self.assertEqual([(s[2], s[4], s[6]) for s in said[1:]], [("back", 1, None)]); self.assertAlmostEqual(said[1][3], 601, delta=5)
        self.assertNotIn("off_at", self.m._state()); off(601); self.assertEqual([s[2] for s in said], ["off", "back", "off"])

    def test_a_computer_that_stays_off_is_reported_once_however_often_we_look(self):
        """Its last sign of life came at a fraction of a second, as it always does. Looked at every 30 s, also after a restart, and with
        the whole second that an older version saved."""
        said = []; listener = type("L", (), {"muse_computer": staticmethod(lambda owner, bot, step, s, *more: said.append((step, s)))})
        reports = sys.modules[type(self.m.quiet).__module__].reports; was = reports._listeners; reports.listen(listener); self.addCleanup(reports.listen, *was)
        def look(): [self.m.quiet.tick() for _ in range(5)]; return [step for step, _ in said]
        def restart(): self.m.quiet = type(self.m.quiet)(self.m)
        last = self.m.quiet.bell_at = int(time.time()) - 700 + .6
        self.assertEqual(look(), ["off"]); self.assertEqual(self.m._state()["off_at"], last)
        restart(); self.assertEqual(self.m.quiet.off_at, last); self.assertEqual(look(), ["off"])
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m["off_at"] = int(last)
        restart(); self.assertEqual(look(), ["off"])
        self.bell(); self.assertEqual(look(), ["off", "back"]); self.assertAlmostEqual(said[1][1], 700, delta=5)

    def test_a_bot_with_the_old_job_tells_its_owner_to_run_setup_again_once(self):
        """Its hooks are paused, and only setup gives it today's job. Told when someone has waited 10 minutes with the bell unasked, once per bot,
        and the question after half an hour isn't asked on top."""
        said = []; listener = type("L", (), {"muse_job": staticmethod(lambda owner, bot, step, ok: said.append((str(owner), bot, step, ok)))})
        reports = sys.modules[type(self.m.quiet).__module__].reports; was = reports._listeners; reports.listen(listener); self.addCleanup(reports.listen, *was)
        texts = lambda: [json.dumps(p, ensure_ascii=False) for p in self.tg.by(BOT, "reply") + self.tg.by(BOT, "sendMessage")]
        def off(s): self.m.quiet.bell_at = time.time() - s; return self.look()
        self.dm(OWNER, "hello"); self.later(700); before = texts(); off(700); self.assertEqual(texts(), before)   # set up today: it has today's job
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job")
        self.assertTrue(self.m.old_job()); self.later(-200); off(700); self.assertEqual(texts(), before)   # nobody has waited that long
        self.later(200); off(100); self.assertEqual(texts(), before)   # its computer asks the bell: the message is on its way
        self.assertEqual(off(601), []); (new,) = [t for t in texts() if t not in before]
        self.assertIn("Set up https://cloud.test/setup.md again", new); self.assertIn("**I stopped hearing new messages after a change on Muse's side**", new)
        self.assertEqual(said, [(str(OWNER), self.t.id, "told", True)]); after = texts()
        there = "👉 I can't do that from here. Open the Muse app, go to the chat you set me up in, and send:\n```\nSet up https://cloud.test/setup.md again\n```"
        self.assertEqual(self.t.in_its_app("Set up https://cloud.test/setup.md again"), there)   # the line, pasted to the bot
        self.m.quiet.bell_at = time.time(); self.assertIsNone(self.t.in_its_app("set up"))   # its computer asks again: the message is the Muse's
        self.m.quiet.bell_at = time.time() - 9999
        self.later(3600); self.assertEqual(off(9999), []); self.assertEqual(texts(), after); self.assertEqual(len(said), 1)
        self.later(quiet.TOLD_EVERY); self.assertEqual(off(9999), []); self.assertEqual(texts(), after)   # nor a day later: it did nothing since
        self.bell(); self.m.command("progress", [str(OWNER)], "on it"); self.later(quiet.TOLD_EVERY); self.assertEqual(off(9999), ["computer_off"]); self.assertEqual(len(said), 1)
        self.m.command("hooks", []); self.assertFalse(self.m.old_job()); self.assertEqual(said[1:], [(str(OWNER), self.t.id, "updated", None)])   # setup, run again
        self.m.command("hooks", []); self.assertEqual(len(said), 2)

    def test_an_owner_who_was_asked_why_it_is_silent_is_told_without_a_new_message(self):
        """They know it didn't answer and may have given up on it: nobody has to write to it again."""
        texts = lambda: [json.dumps(p, ensure_ascii=False) for p in self.tg.by(BOT, "reply") + self.tg.by(BOT, "sendMessage")]
        def off(s): self.m.quiet.bell_at = time.time() - s; self.look(); return [t for t in texts() if "I stopped hearing new messages" in t]
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job")
        self.assertEqual(self.waits(), set()); self.assertEqual(off(700), [])   # never asked, and nobody waits: nothing to tell
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m["silent_at"] = int(time.time()) - 86400 * 2
        self.assertEqual(off(100), [])   # its computer asks the bell
        self.assertEqual(len(off(601)), 1); self.assertEqual(len(off(9999)), 1)   # once
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job_told"); m["job"] = self.m._state().get("job") or 2
        self.m.command("hooks", []); self.assertEqual(len(off(9999)), 1)   # with today's job there is nothing to fix

    def test_another_bot_passes_its_words_on_when_its_owner_never_opened_it(self):
        went = []; self.t.tell_through = lambda t, text, **more: (went.append(text), True)[1]
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job")
        self.dm(OWNER, "hello"); self.later(700); self.m.quiet.bell_at = time.time() - 700
        self.tg.refuse, self.tg.refuse_why = {"sendMessage", "sendRichMessage"}, "Bad Request: chat not found"
        try: self.look()
        finally: self.tg.refuse = ()
        self.assertEqual(went, ["⚠️ I stopped hearing new messages after a change on Muse's side\n\n"
                                "Update me and it works again. Paste this in the Muse chat you set me up in:\n```\nSet up https://cloud.test/setup.md again\n```\n"   # what to copy keeps its marks
                                "It takes about a minute. Messages sent meanwhile are kept, and I'll answer them right after."])

    def test_a_server_that_just_started_doesnt_call_a_computer_off(self):
        self.t.watch["since"] = time.time() - 590; self.look(); self.assertNotIn("off_at", self.m._state())
        self.t.watch["since"] = time.time() - 601; self.look(); self.assertAlmostEqual(self.m._state()["off_at"], time.time() - 601, delta=3)

    def test_nothing_happens_where_nobody_listens(self):
        self.t.on_silent = self.t.on_usage = None; self.dm(OWNER, "hello"); self.take(); self.assertEqual(self.after(9999, pending=1, processing=0, used=99), [])
        self.assertNotIn("silent", self.m._state())

    def test_usage_is_told_once_a_period(self):
        def used(n, resets="Jan 2"): self.bell(pending=0, processing=0, used=n, resets=resets); self.m.quiet.tick(); return self.usage
        self.assertEqual(used(89), []); self.assertEqual(used(91), [(91, "Jan 2")]); self.assertEqual(len(used(100)), 1); self.assertEqual(used(95, "Jan 9")[1:], [(95, "Jan 9")])

    def test_the_bell_takes_only_counts(self):
        self.bell(pending="1; x", processing=1, used="-5", resets="<b>"); self.assertEqual(self.m.quiet.said, {})
        self.bell(pending=1, processing=0, used="x", resets="<b>"); self.assertEqual((self.m.quiet.said["used"], self.m.quiet.said["resets"]), (None, None))


class TestFilesOnTheMuse(setups.OnTheMuse, Quiet, unittest.TestCase):
    """What SB and the hook script it writes keep there."""
    def read(self, *p): return open(os.path.join(self.d, *p), encoding="utf-8").read()
    def event(self): self.dm(OWNER, "hello"); return self.run_sb("@bot3001", "queue")

    def hook(self, status="echo 'The user does not have a subscription.'; echo 'Usage: 91% of free weekly limit.'; echo 'Weekly limit resets Jan 2 at 12:43 PM UTC'"):
        """One run of the hook script, with Muse's own command for its usage and what the script needs of a Linux."""
        bin_ = tempfile.mkdtemp()
        for name, body in (("subscription-status", status), ("timeout", 'shift; exec "$@"')):
            p = os.path.join(bin_, name); open(p, "w").write("#!/bin/bash\n" + body + "\n"); os.chmod(p, 0o755)
        rt = os.path.join(bin_, "rt"); open(rt, "w").write('wake() { echo "WAKE $1"; }\nsilent() { echo "SILENT $1"; }\n')
        sys.modules["server.agents.muse"].HOLD = 0.2
        r = subprocess.run(["bash", os.path.join(self.hooks, "switchboard-bot3001.sh")], capture_output=True, text=True, timeout=30,
                           env=dict(self.env, PATH=bin_ + ":" + os.environ["PATH"], HATCH_HOOK_RUNTIME=rt, HATCH_HOOK_DRY_RUN="0"))
        self.assertEqual(r.stderr, ""); return r.stdout.strip()

    def test_the_hook_tells_the_bell_what_waits(self):
        hold = sys.modules["server.agents.muse"].HOLD; self.addCleanup(setattr, sys.modules["server.agents.muse"], "HOLD", hold)
        self.assertEqual(self.hook(), "SILENT nothing new"); said = self.m.quiet.said
        self.assertEqual((said["pending"], said["processing"], said["used"], said["resets"]), (0, 0, 91, "Jan 2"))
        self.event(); (f,) = os.listdir(os.path.join(self.d, "pending"))
        old = f"{time.time_ns() - 600 * 10 ** 9}-50.json"; os.rename(os.path.join(self.d, "pending", f), os.path.join(self.d, "processing", old))
        self.hook("echo boom >&2; exit 1"); said = self.m.quiet.said   # looked up 10 minutes ago at most: not asked again
        self.assertEqual((said["pending"], said["processing"], said["used"]), (0, 1, 91)); self.assertAlmostEqual(said["processing_s"], 600, delta=5)
        os.remove(os.path.join(self.home, "usage")); self.assertEqual(self.hook("echo boom >&2; exit 1"), "SILENT nothing new")
        self.assertIsNone(self.m.quiet.said["used"]); self.assertEqual(self.m.quiet.said["processing"], 1)

    def test_changed_texts_reach_a_bot_that_is_set_up(self):
        before = self.read("HANDLING.md"); self.event(); os.remove(os.path.join(self.d, "HANDLING.md")); self.dm(OWNER, "2"); self.run_sb("@bot3001", "queue")
        self.assertFalse(os.path.exists(os.path.join(self.d, "HANDLING.md")))   # nothing changed on the server: nothing is written
        real = self.m.files; self.m.files = lambda: dict(real(), rules="new", prompts={"relay": "r", "handling": "the new rules"})
        self.dm(OWNER, "3"); self.assertIn("TELEGRAM REQUESTS WAITING", self.run_sb("@bot3001", "queue"))
        self.assertEqual(self.read("HANDLING.md"), "the new rules\n"); self.assertTrue(self.read("rules").startswith("new.")); self.assertIn("SB progress", before)

    def test_a_bot_with_the_old_job_changes_it_with_its_next_message(self):
        """HANDLING.md gets one more step, and the wake line says so: a Muse chat that knows its rules doesn't read them again by itself.
        Its answer goes through `status`, which every SB passes on, and takes the step out again."""
        new, step = "has a new step since you last read it: read the file again first.", "5. One more thing, once"
        self.assertNotIn(new, self.event()); self.assertNotIn(step, self.read("HANDLING.md"))   # set up today: setup added today's job
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job")
        said = []; listener = type("L", (), {"muse_job": staticmethod(lambda owner, bot, step, ok: said.append((step, ok)))})
        reports = sys.modules[type(self.m.quiet).__module__].reports; was = reports._listeners; reports.listen(listener); self.addCleanup(reports.listen, *was)
        out, text = self.event(), self.read("HANDLING.md")
        self.assertTrue(out.splitlines()[0].startswith("TELEGRAM REQUESTS WAITING")); self.assertIn(new, out.splitlines()[0])
        for part in (step, "about 200 scheduled runs a day", '"id": "switchboard-keep-awake"', '"every": "15m"', "sleep 840", "SB status job ok"): self.assertIn(part, text)
        self.assertNotIn("{{", text); self.assertLess(text.index("4. Move the file"), text.index(step)); self.assertLess(text.index(step), text.index("This chat stays quiet"))
        self.assertIn(new, self.event())   # until it answers
        self.assertEqual(self.run_sb("@bot3001", "status", "job", "ok"), "noted"); self.assertFalse(self.m.old_job()); self.assertEqual(said, [("ok", None)])
        self.assertNotIn(new, self.event()); self.assertNotIn(step, self.read("HANDLING.md"))
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job")
        self.assertIn(new, self.event()); self.assertIn(step, self.read("HANDLING.md"))
        self.assertEqual(self.run_sb("@bot3001", "status", "job", "failed"), "noted")   # Muse wouldn't save it: not asked with every message
        self.assertNotIn(new, self.event()); self.assertNotIn(step, self.read("HANDLING.md")); self.assertTrue(self.m.old_job())
        self.m.command("hooks", []); self.assertFalse(self.m.old_job()); self.assertNotIn("job_failed", self.m._state())   # setup, run again
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job")
        del said[:]; asked = [new in self.event() for _ in range(6)]   # a busy chat: six messages within minutes, before its Muse chat got to the step
        self.assertEqual(asked, [True] * 6); self.assertEqual(said, []); self.assertIn(step, self.read("HANDLING.md"))
        def ten_minutes_later():
            with self.t.R.state.editing(quiet.MUSE_FILE) as m: m["job_asked_at"] -= 600
            return new in self.event()
        asked = [ten_minutes_later() for _ in range(5)]   # a Muse chat that doesn't answer isn't asked with every message for good
        self.assertEqual(asked, [True] * 3 + [False] * 2); self.assertEqual(said, [("ignored", None)]); self.assertNotIn(step, self.read("HANDLING.md"))
        self.assertTrue(self.m.old_job())   # its owner is still told when it stops hearing messages
        with self.t.R.state.editing(quiet.MUSE_FILE) as m: m.pop("job_asked_at")   # counted out within minutes, before asks were spaced
        self.assertIn(new, self.event()); self.assertIn(step, self.read("HANDLING.md")); self.assertEqual(self.m._state()["job_asks"], 1)

    def test_a_newer_program_replaces_the_old_one(self):
        with open(self.sb, "a") as f: f.write("\n# older\n")
        script = os.path.join(self.hooks, "switchboard-bot3001.sh"); os.remove(script)
        out = self.event(); self.assertIn("TELEGRAM REQUESTS WAITING", out)
        self.assertEqual(open(self.sb, "rb").read(), open(setups.SB, "rb").read()); self.assertTrue(os.access(self.sb, os.X_OK)); self.assertTrue(os.path.exists(script))
        self.assertTrue(self.read("rules").strip().endswith(hashlib.sha256(open(setups.SB, "rb").read()).hexdigest())); self.assertTrue(self.m.ready())

    def test_a_copy_with_its_setups_id_is_todays(self):
        mine = self.app.muse_sb_for("6b3400000a1b2c3d").decode(); self.assertIn('\nSETUP_FROM = "6b34', mine); open(self.sb, "w").write(mine)
        self.assertIn("TELEGRAM REQUESTS WAITING", self.event()); self.assertEqual(open(self.sb).read(), mine)   # not downloaded again
        self.assertRegex(self.run_sb("sign-in"), r"/authorize\?setup=[\w-]{24}&from=6b3400000a1b2c3d$")
        sent, real = [], self.app.accounts.which_bot
        with unittest.mock.patch.object(self.app.accounts, "which_bot", lambda caller, cmd, req: sent.append((cmd, req.get("setup"))) or real(caller, cmd, req)):
            self.run_sb("@bot3001", "status"); self.run_sb("@bot3001", "take")
        self.assertEqual(sent, [("status", "6b3400000a1b2c3d"), ("take", None)])   # setup's commands name it, the others don't

    def test_with_bots_on_two_servers_the_program_stays(self):
        with open(self.sb, "a") as f: f.write("\n# older\n")
        conf = json.load(open(os.path.join(self.home, "cloud.json"))); conf["bots"]["other"] = {"url": "https://other.test", "connection": "x"}
        json.dump(conf, open(os.path.join(self.home, "cloud.json"), "w")); self.event(); self.assertIn("# older", open(self.sb).read())

    def test_a_broken_download_changes_nothing(self):
        with open(self.sb, "a") as f: f.write("\n# older\n")
        self.app.MUSE_SB, was = b"def broken(", self.app.MUSE_SB; self.addCleanup(setattr, self.app, "MUSE_SB", was)
        self.assertIn("TELEGRAM REQUESTS WAITING", self.event()); self.assertIn("# older", open(self.sb).read())

    def test_an_older_setup_hears_of_updates_with_the_message(self):
        """Its HANDLING.md and SB can't be changed from here: only what comes with a message reaches it."""
        def event(**kw): self.dm(OWNER, "hello"); return json.loads([l for l in self.take(**kw).splitlines() if l.startswith("EVENT ")][-1][6:])
        self.assertEqual(event()["note"], cli.UPDATES_NOTE); self.assertNotIn("note", event(rules=""))
        self.dm(OWNER, "x"); self.assertNotIn("about every 3 minutes", self.m.command("take", [])["out"])   # an even older one, whose worker answers and is over soon


if __name__ == "__main__": unittest.main()
