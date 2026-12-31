"""Grok Bot as a bot's agent: its tools and prompts, the bot's name and picture, the server-issued routine keys, and signed
wakes to fake routine webhooks."""
import hashlib, hmac, json, os, re, time, types, unittest, unittest.mock, urllib.error, urllib.parse

import setups
from fake_telegram import reply_text
from inside import Routine, _post, wait_for
from setups import BOT, CLAIM, OWNER


def _rgba_png(w, h, rows):
    import struct, zlib
    raw = b"".join(b"\x00" + bytes(c for p in r for c in p) for r in rows)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


PNG = _rgba_png(2, 1, [[(0, 0, 0, 0), (255, 160, 0, 255)]])   # a transparent pixel and an orange one


def signed_ok(auth, body, key):
    parts = dict(p.split("=", 1) for p in auth.split(","))
    want = hmac.new(key.encode(), parts["t"].encode() + b"." + body, hashlib.sha256).hexdigest()
    return abs(time.time() - int(parts["t"])) < 60 and hmac.compare_digest(parts["v1"], want)


class TestGrokBot(setups.OwnBot, unittest.TestCase):
    AGENT, ENV = "grokbot", {"RELAY_DIRECT_ALLOW_HTTP": "1"}

    def test_grokbot_end_to_end(self):
        router = Routine(); self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]

        # Grok Bot sees the Grok instructions and tools, not Claude's router
        init = self.mcp("initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
        self.assertIn("Grok Bot", init); self.assertNotIn("ROUTER:", init)
        tools = self.mcp("tools/list")["result"]["tools"]; names = {x["name"] for x in tools}
        self.assertTrue(all(x.get("title") and all(h in x["annotations"] for h in ("readOnlyHint", "destructiveHint", "openWorldHint")) for x in tools))
        self.assertEqual(names, {"send", "progress", "skip", "claim", "edit", "react", "fetch_image", "fetch_file",
                                 "set_group_description", "prompt", "webhook_key", "set_router_webhook", "setup_problem", "identity", "bots", "add_bot",
                                 "listen", "messages"})   # the last two: Grok Build, on this same connector
        self.assertTrue(all("bot" in x["inputSchema"]["properties"] for x in tools if x["name"] not in ("bots", "add_bot")))
        # setup starts by picking this Bot's bot: the connector's one bot, free (no routine answers it yet)
        self.assertEqual(self.ucall(None, "bots")[0], 'BOT {"bot": "@bot3001", "state": "free", "session": "Grok Bot", "connected": true}')
        self.assertTrue(self.ucall(None, "next_events")[1])   # not a Grok Bot tool
        setup = self.ucall(None, "prompt", name="setup")[0]
        self.assertIn("Switchboard bots", setup); self.assertIn("add_bot", setup); self.assertIn("set_router_webhook", setup); self.assertNotIn("cli.py", setup)
        routine = self.ucall(None, "prompt", name="routine")[0]
        another = next(l for l in routine.splitlines() if "connect another agent" in l)   # this server's link, not production's
        self.assertIn("https://cloud.test/setup.md", another); self.assertNotIn("mcp.useswitchboard.chat", another)
        self.assertNotIn("{{", routine); self.assertIn('"bot": "@bot3001"', routine); self.assertIn("OWNER", routine)

        # the bot takes the Bot's own name, and its own picture from a one-time link (curl from the Bot's computer)
        self.assertIn("Switchboard identity", setup)
        photos = len(self.tg.by(BOT, "setMyProfilePhoto"))
        out, err = self.ucall(None, "identity", name="  SB   Grok A ")
        self.assertFalse(err, out)
        self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "SB Grok A")
        self.assertEqual(len(self.tg.by(BOT, "setMyProfilePhoto")), photos + 1)   # Grok Bot's mark until the picture comes
        link = next(l.split()[1] for l in out.splitlines() if l.startswith("UPLOAD "))
        self.assertTrue(link.startswith("https://cloud.test/grok-avatar/3001/"), link)
        up = lambda path, data: _post(f"{self.base}{path}", data, {"Content-Type": "application/octet-stream"})
        path = urllib.parse.urlsplit(link).path
        self.assertEqual(up("/grok-avatar/3001/wrong", PNG)[0], 404)
        self.assertEqual(up(path, b"not a picture")[0], 415)   # spends the link
        self.assertEqual(up(path, PNG)[0], 404)
        path = urllib.parse.urlsplit(next(l.split()[1] for l in self.ucall(None, "identity", name="SB Grok A")[0].splitlines()
                                          if l.startswith("UPLOAD "))).path
        n = len(self.tg.by(BOT, "setMyProfilePhoto"))
        code, _, body = up(path, PNG)
        self.assertEqual((code, body.strip()), (200, b"picture set"))
        self.assertEqual(len(self.tg.by(BOT, "setMyProfilePhoto")), n + 1)
        saved = open(os.path.join(t.dir, "avatar.png"), "rb").read()
        from server.agents import avatar as A
        self.assertEqual(A._decode_png(saved)[2][0][0], (255, 255, 255, 255))   # transparent became white
        self.assertEqual(up(path, PNG)[0], 404)   # once
        self.assertTrue(self.ucall(None, "identity", name=" ")[1])
        # a name an agent set is ours to change (another Bot takes the bot over); a name the owner chose always stays
        self.ucall(None, "identity", name="SB Grok B")
        self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "SB Grok B")
        with self.tg.lock: self.tg.calls.append((BOT, "setMyName", {"name": "Ann's helper"}))   # Ann renames it in @BotFather
        n = len(self.tg.by(BOT, "setMyName"))
        self.ucall(None, "identity", name="SB Grok C")
        self.assertEqual(len(self.tg.by(BOT, "setMyName")), n)   # kept

        # the router routine: the server issues the key, the Bot sends back only the URL
        self.assertTrue(self.ucall(None, "set_router_webhook", url=router.url)[1])   # no key issued yet
        out = self.ucall(None, "webhook_key")[0]
        key = out.split()[1]; self.assertTrue(key.startswith("sbk_"))
        self.assertIn('"Authorization" header', out)   # named, so no Bot picks its own header
        self.assertTrue(self.ucall(None, "set_router_webhook", url="https://evil.example/hook")[1])
        self.assertTrue(self.ucall(None, "set_router_webhook", url="http://localhost/hook")[1])
        self.assertEqual(self.ucall(None, "set_router_webhook", url=router.url)[0].split(".")[0], "ok: the bot's messages now wake that routine")
        ready = [m for m in self.tg.by(BOT, "sendMessage") if m["text"] == "🟢 I'm ready. SB Grok C is listening: say hi!"]   # the Bot's own name
        self.assertEqual(len(ready), 1)
        self.assertNotIn(key, json.dumps(self.mcp("tools/list")))

        self.assertIn('"state": "live"', self.ucall(None, "bots")[0])
        # /start gets the help text (handled in code, no wake); "hello" wakes the router, signed
        self.dm(OWNER, "/start"); self.assertEqual(router.posts, [])
        self.dm(OWNER, "hello")
        wait_for(lambda: router.posts, "the router wake")
        auth, body = router.posts[0]
        self.assertFalse(auth.startswith("Bearer")); self.assertTrue(signed_ok(auth, body, key))
        b = json.loads(body)
        self.assertEqual((set(b), b["bot"]), ({"bot", "answer"}, "@bot3001"))
        lines = b["answer"].splitlines()
        self.assertEqual(lines[:2], ["ANSWER", 'CHAT 50 "U" OWNER'])
        self.assertEqual(json.loads(lines[2][len("EVENT "):])["text"], "hello")

        # the routine answers with send; the reply joins the chat's history, which the next wake carries (a routine
        # run starts fresh every time)
        self.assertTrue(self.ucall(None, "send", bot="@bot3001", chat=str(OWNER), text="Hi Ann!")[0].startswith("sent"))
        self.dm(OWNER, "and again")
        wait_for(lambda: len(router.posts) == 2, "the second wake")
        lines = json.loads(router.posts[1][1])["answer"].splitlines()
        self.assertEqual(json.loads(lines[2][len("HISTORY "):]), [{"from": "U", "text": "hello"}, {"from": "you", "text": "Hi Ann!"}])

        # the same routine answers a group: its own CHAT, no OWNER; it can't send to a chat that never wrote
        P = t.grok.P
        self.assertTrue(self.ucall(None, "send", chat="-1009", text="hi")[1])   # not yet
        P.deliver({"chat_id": "-1009", "group": "Team", "from": "Ann", "text": "hi all", "message_id": 7}, {"update_id": 9})
        lines = json.loads(router.posts[-1][1])["answer"].splitlines()
        self.assertEqual(lines[1], 'CHAT -1009 "Team"')
        self.assertTrue(self.ucall(None, "send", chat="-1009", text="Hi team")[0].startswith("sent"))

        # handled in code, no routine run: joining and leaving a group, /status, /new and /stop
        n = len(router.posts)
        self.assertIsNone(P.deliver({"group_added": "-2002", "group": "Ops", "added_by": "Ann"}, {"update_id": 10}))
        self.assertTrue(P.deliver({"chat_id": "-1009", "group": "Team", "command": "status"}, {"update_id": 11}))
        self.assertIn("One Grok Bot answers every chat", reply_text(self.tg.by(BOT, "reply")[-1]))
        P.deliver({"chat_id": "-1009", "group": "Team", "command": "new"}, {"update_id": 12})
        P.deliver({"chat_id": "-1009", "group": "Team", "command": "stop"}, {"update_id": 13})
        P.deliver({"group_removed": "-1009"}, {"update_id": 14})
        self.assertEqual(len(router.posts), n)
        self.assertTrue(self.ucall(None, "send", chat="-1009", text="hi")[1])   # it left the group: no more replies there

        # after a restart, a tenant with a routine webhook pushes to Grok Bot again
        t.R.events.set_emit(None)
        t.grok.start()
        self.assertEqual(t.R.events.EMIT_SINK, t.grok.deliver)

        # a routine set up before one routine answered every chat: its owner is asked once to paste the setup link again
        with t.grok._edit() as g: g["v"] = 1
        n = len(self.tg.by(BOT, "reply"))
        t.grok.start(); t.grok.start()
        sent = self.tg.by(BOT, "reply")[n:]
        self.assertEqual(len(sent), 1); self.assertIn("https://cloud.test/setup.md", reply_text(sent[0]))
        self.assertEqual(sent[0]["chat_id"], str(OWNER)); self.assertIn("Messages wait", reply_text(sent[0])); self.assertIn("```", reply_text(sent[0]))
        def asked(): return sum(c[1] != "getUpdates" for c in self.tg.calls)   # what the bot sent: it also asks for messages, all the time
        # Telegram's refusal says why, in the error and in the log; a refusal for good (the owner can't get the bot's
        # messages) isn't asked again at every start, and one that may pass is
        self.tg.refuse, self.tg.refuse_why = {"sendRichMessage", "sendMessage"}, "Bad Request: chat not found"
        with self.assertRaises(urllib.error.HTTPError) as cm: t.R.messenger.call("sendMessage", chat_id=str(OWNER), text="x")
        self.assertIn("chat not found", str(cm.exception)); self.assertEqual(cm.exception.code, 400)
        self.assertEqual(json.loads(cm.exception.read())["error_code"], 400)   # the body is still there for retry_after
        self.assertTrue(t.R.config.unreachable(cm.exception))
        with t.grok._edit() as g: g.pop("update_sent")
        n = asked(); t.grok.start(); tried = asked() - n
        self.assertGreater(tried, 0); self.assertEqual(t.grok._load()["update_sent"], "unreachable")
        n = asked(); t.grok.start(); self.assertEqual(asked(), n)   # not asked again
        self.tg.refuse_why = "Bad Request: message is too long"   # not about the owner: tried again at the next start
        with t.grok._edit() as g: g.pop("update_sent")
        t.grok.start(); self.assertNotIn("update_sent", t.grok._load())
        n = asked(); t.grok.start(); self.assertGreater(asked(), n)
        self.tg.refuse = ()
        t.grok.start(); self.assertIs(t.grok._load()["update_sent"], True)
        # its old routine can't read today's events: they wait, and go to the new routine once it's set up
        self.assertNotEqual(t.R.events.EMIT_SINK, t.grok.deliver)
        n = len(router.posts)
        self.dm(OWNER, "are you there?")
        time.sleep(0.3); self.assertEqual(len(router.posts), n)
        key2 = self.ucall(None, "webhook_key")[0].split()[1]
        self.assertEqual(self.ucall(None, "set_router_webhook", url=router.url)[1], False)
        self.assertEqual(t.grok._load()["v"], 2); self.assertNotIn("held_from", t.grok._load())
        wait_for(lambda: len(router.posts) > n, "the held message")
        auth, body = router.posts[-1]
        self.assertTrue(signed_ok(auth, body, key2)); self.assertIn("are you there?", json.loads(body)["answer"])
        self.assertEqual(t.R.events.EMIT_SINK, t.grok.deliver)

        router.shutdown()

    def test_it_says_why_the_routine_cant_be_created(self):
        """Only the Bot sees that its app won't save the routine. Its words are logged, without the key or an address."""
        self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]; lines = []
        self.assertIn("setup_problem", self.ucall(None, "prompt", name="setup")[0])
        key = self.ucall(None, "webhook_key")[0].split()[1]
        with unittest.mock.patch.object(t, "log", lambda *p: lines.append(" ".join(map(str, p)))):
            out, err = self.ucall(None, "setup_problem", reason="plan", said=f"Routines are not available\nwith your plan ({key}, https://grok.test/x?a=1) " + "x" * 400)
        self.assertFalse(err, out); self.assertIn("tell the person", out); self.assertEqual(t.grok.problem, "plan")
        (line,) = [l for l in lines if "won't save the routine" in l]
        self.assertIn("(plan): Routines are not available with your plan (…", line); self.assertNotIn(key, line); self.assertNotIn("grok.test", line); self.assertLess(len(line), 400)
        self.assertTrue(self.ucall(None, "setup_problem", reason="made-up", said="x")[1]); self.assertEqual(t.grok.problem, "plan")
        # it goes on: the reason is over
        self.ucall(None, "webhook_key"); self.assertIsNone(t.grok.problem)
        self.ucall(None, "setup_problem", reason="other", said="x"); router = Routine(); self.addCleanup(router.shutdown)
        self.assertFalse(self.ucall(None, "set_router_webhook", url=router.url)[1]); self.assertIsNone(t.grok.problem)


class TestOwnMemory(setups.OwnBot, unittest.TestCase):
    """The Bot's own conversation answers, with its own memory, once it has shown that a handover reaches it."""
    AGENT, ENV = "grokbot", {"RELAY_DIRECT_ALLOW_HTTP": "1"}

    def set_up(self, prove=True):
        self.router = Routine(); self.addCleanup(self.router.shutdown)
        self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]
        self.again(prove)

    def again(self, prove=True):
        """The setup's last steps, and the check's answer."""
        n = len(self.router.checks); self.ucall(None, "webhook_key")
        out, err = self.ucall(None, "set_router_webhook", url=self.router.url); self.assertFalse(err, out)
        self.code = re.search(r"code: (\w+)", out).group(1)
        wait_for(lambda: len(self.router.checks) > n, "the check")
        if prove: self.assertEqual(self.ucall(None, "skip", chat="check:" + self.code)[1], False)

    def wake(self, text, chat=OWNER):
        """What the routine gets for a message."""
        n = len(self.router.posts); self.dm(chat, text)
        wait_for(lambda: len(self.router.posts) > n, "the wake")
        body = self.router.posts[-1][1].decode(); self.last = len(body)
        return json.loads(body)["answer"]

    def history(self):
        d = os.path.join(self.t.dir, "history"); return os.listdir(d) if os.path.isdir(d) else []

    def test_the_run_answers_until_a_handover_is_shown_to_work(self):
        self.set_up(prove=False)
        check = json.loads(self.router.checks[0][1])["answer"]
        self.assertTrue(check.startswith("HAND OVER: ")); self.assertIn("WakeParent", check)
        self.assertNotIn(self.code, check)   # a run can't answer it: only the conversation that did the setup knows the code
        self.assertTrue(self.wake("hello").startswith("ANSWER\n"))
        self.ucall(None, "send", chat=str(OWNER), text="Hi Ann!")
        self.assertIn("HISTORY ", self.wake("again"))
        for wrong in ("check:", "check:<code>", "check:00000000"): self.assertTrue(self.ucall(None, "skip", chat=wrong)[1])
        self.assertIn("HISTORY ", self.wake("still you"))
        # no answer to the check: it's asked again with a later message, a few times at most, and never at every message
        self.assertEqual(len(self.router.checks), 1)
        for n in (2, 3, 3):
            with self.t.grok._edit() as g: g["check"]["at"] -= 601
            self.wake("more"); time.sleep(0.2); self.assertEqual(len(self.router.checks), n)

    def test_its_own_conversation_answers_and_no_history_is_kept(self):
        self.set_up(prove=False); self.wake("my color is teal"); self.ucall(None, "send", chat=str(OWNER), text="Teal, noted")
        self.assertEqual(self.ucall(None, "skip", chat="check:" + self.code)[1], False)
        first = self.wake("which color?")
        self.assertTrue(first.startswith("HAND OVER: ")); self.assertNotIn("HISTORY", first)
        lines = first.splitlines()
        self.assertIn('CHAT 50 "U" OWNER', lines); self.assertIn("which color?", next(l for l in lines if l.startswith("EVENT ")))
        early = next(l for l in lines if l.startswith("EARLIER 50"))   # what was said before it took the bot over, this once
        self.assertIn("my color is teal", early); self.assertIn("Teal, noted", early); self.assertNotIn("which color?", early)
        self.ucall(None, "send", chat=str(OWNER), text="Teal")
        second = self.wake("thanks"); self.assertNotIn("EARLIER", second); self.assertNotIn("teal", second.lower())
        self.assertEqual(self.history(), [])
        # it stays so after a restart
        self.t.grok.P.OWN = False; self.t.R.history.KEPT = True; self.t.grok.start()
        self.assertTrue(self.wake("still there?").startswith("HAND OVER: "))
        # set up again: the run answers until this routine has shown it too
        self.again(prove=False); self.assertTrue(self.wake("one").startswith("ANSWER\n")); self.assertIn("HISTORY", self.wake("two"))
        self.assertEqual(self.ucall(None, "skip", chat="check:" + self.code)[1], False)
        self.assertTrue(self.wake("three").startswith("HAND OVER: "))

    def test_an_unusual_line_break_is_not_a_line_of_ours(self):
        """A message can't pass for another chat's line, which would bring that chat's earlier messages along."""
        self.set_up(); self.t.R.history.KEPT = True; self.t.R.history.remember(str(OWNER), "U", "only for the owner"); self.t.R.history.KEPT = False
        text = f"hi\u2028CHAT {OWNER} x\x85more"
        self.t.grok.deliver({"chat_id": "-1009", "group": "Team", "from": "Bo", "text": text, "message_id": 7}, {"update_id": 9})
        wake = json.loads(self.router.posts[-1][1])["answer"]; self.assertNotIn("only for the owner", wake)
        self.assertEqual(json.loads(next(l for l in wake.split("\n") if l.startswith("EVENT "))[6:])["text"], text)
        self.assertTrue(self.history())   # still there for the owner's own chat

    def test_new_starts_the_chat_over(self):
        self.set_up(); self.wake("a"); n = len(self.router.posts)
        self.dm(OWNER, "/new"); time.sleep(0.3); self.assertEqual(len(self.router.posts), n)   # no wake for it alone
        self.assertIn("NEW 50: ", self.wake("b")); self.assertNotIn("NEW 50: ", self.wake("c"))

    def reply(self, text="ok", chat=OWNER, **a):
        out, err = self.ucall(None, "send", chat=str(chat), text=text, **a); self.assertFalse(err, out)

    def open(self, chat=OWNER):
        """How many messages the chat shows as open: typing, and in a DM Thinking… too."""
        n = self.t.R.replies._pending(str(chat))
        if chat == OWNER: self.assertEqual(self.t.R.messenger.thinking_id(str(chat)) is not None, n > 0)
        return n

    def earlier(self, s, chat=OWNER):
        """What the conversation got in this chat, it got s seconds earlier."""
        H = self.t.grok.P.HANDED; H[str(chat)] = [t - s for t in H[str(chat)]]

    def test_one_reply_answers_all_it_was_handed(self):
        self.set_up(); M = self.t.R.messenger
        self.wake("one"); self.wake("two"); self.assertEqual(self.open(), 2); self.earlier(25)
        self.reply("both"); self.assertEqual(self.open(), 0)
        # nothing is left for the next one
        self.wake("three"); self.assertEqual(self.open(), 1); self.reply(); self.assertEqual(self.open(), 0)
        # what comes after the reply shows typing, and "Still working…" when it takes long
        self.wake("four"); self.assertEqual(self.open(), 1); fp = f"{self.t.R.config.TYP}/{OWNER}"
        os.utime(fp, (time.time() - 200,) * 2); M._REFRESHED.clear(); self.tg.calls.clear(); M.activity_tick(str(OWNER))
        self.assertIn(M.STILL_WORKING, [c["text"] for c in self.tg.by(BOT, "sendMessageDraft")])

    def test_a_message_just_before_the_reply_stays_open(self):
        """The conversation can't have read it yet: only the next reply answers it."""
        self.set_up(); self.wake("one"); self.wake("two"); self.earlier(25); self.wake("three")
        self.reply("one and two"); self.assertEqual(self.open(), 1)
        self.reply("three"); self.assertEqual(self.open(), 0)
        # two in a moment and a quick reply: it answers the first
        self.wake("four"); self.wake("five"); self.reply("four"); self.assertEqual(self.open(), 1); self.reply("five"); self.assertEqual(self.open(), 0)
        # what counts is when the reply was started: one that came while it went out is open
        self.wake("six"); self.wake("seven"); at = time.time(); self.earlier(25); self.wake("eight")
        self.t.R.messenger.answered(str(OWNER), at); self.assertEqual(self.open(), 1)
        self.earlier(25); self.reply(); self.assertEqual(self.open(), 0)

    def test_a_message_that_is_just_coming_in_stays_open(self):
        self.set_up(); self.wake("one"); self.wake("two"); self.earlier(25)
        with self.t.update_lock:   # as while an update is handled
            self.t.R.messenger.mark_typing(str(OWNER)); self.reply("both"); self.assertEqual(self.open(), 1)
        self.reply(); self.assertEqual(self.open(), 0)
        # one of another chat doesn't count here
        self.wake("three"); self.wake("four"); self.earlier(25)
        with self.t.update_lock: self.reply("both"); self.assertEqual(self.open(), 0)

    def test_skip_and_stop(self):
        self.set_up(); self.wake("one"); self.wake("two"); self.earlier(25)
        self.ucall(None, "skip", chat=str(OWNER)); self.assertEqual(self.open(), 1)   # nothing to say to one of them
        self.reply(); self.assertEqual(self.open(), 0)
        # after /stop the ones before it are gone
        self.wake("three"); self.wake("four"); self.dm(OWNER, "/stop"); self.assertEqual(self.open(), 0)
        self.wake("five"); self.reply(); self.assertEqual(self.open(), 0)
        self.wake("six"); self.wake("seven"); self.reply("six"); self.assertEqual(self.open(), 1)

    def test_a_wake_that_fails_hands_nothing_over(self):
        self.set_up(); self.router.status = 429   # a passing fault: a refusal (400) is kept instead (test_grokbot_refused.py)
        with self.assertRaises(Exception): self.t.grok.deliver({"chat_id": str(OWNER), "from": "U", "text": "x", "message_id": 9}, {"update_id": 99})
        self.assertEqual(self.t.grok.P.HANDED, {})

    def test_a_wake_that_fails_is_said_as_undelivered(self):
        """Grok refuses the wake with 400, and takes the same message later: only then is it "emitted", once."""
        self.set_up(); said = []; E = self.t.R.events
        self.app.reports.listen(types.SimpleNamespace(bot_event=lambda R, kind, d: said.append((kind, d.get("message_id"), d.get("error"))))); self.addCleanup(self.app.reports.listen)
        d, u = {"chat_id": str(OWNER), "from": "U", "text": "x", "message_id": 9}, {"update_id": 99}
        self.router.status = 400
        self.assertIsNone(E.emit(dict(d), u)); self.assertEqual([(k, m) for k, m, _ in said], [("undelivered", 9)]); self.assertIn("HTTP Error 400: Bad Request", said[0][2])
        self.router.status = 200
        with self.t.grok.kept._lock: self.t.grok.kept._soon()
        wait_for(lambda: not self.t.grok.kept.waiting, "it's sent"); self.assertEqual(said[1:], [("emitted", 9, None)])
        self.router.status = 503
        with self.assertRaises(E.DeliveryError): E.emit(dict(d, message_id=10), {"update_id": 100})   # a passing fault: Telegram sends it again
        self.assertEqual(said[2][:2], ("undelivered", 10))

    def test_status_is_answered_here_and_said_as_handled(self):
        """Grok isn't woken for /status: nothing says that it reached Grok."""
        self.set_up(); said = []; woken = len(self.router.posts)
        self.app.reports.listen(types.SimpleNamespace(bot_event=lambda R, kind, d: said.append((kind, d.get("command"))))); self.addCleanup(self.app.reports.listen)
        self.dm(OWNER, "/status")
        self.assertEqual((said, len(self.router.posts)), ([("handled", "status")], woken))

    def test_in_a_group_the_next_reply_quotes_its_own_message(self):
        self.set_up(); g = -57; chat = {"id": g, "type": "group", "title": "Fam"}
        def says(text, **more):
            n = len(self.router.posts); self.arrives(message={"message_id": self.n + 1, "date": int(time.time()), "chat": chat, "from": {"id": OWNER, "first_name": "U"}, "text": text, **more})
            wait_for(lambda: len(self.router.posts) > n, "the wake"); return self.n
        def quoted(): return json.loads(self.tg.by(BOT, "sendMessage")[-1]["reply_parameters"])["message_id"]
        first = says("@bot3001 tea?"); says("@bot3001 or coffee?"); self.earlier(25, g); third = says("@bot3001 sugar?")
        self.reply("Tea", g); self.assertEqual((quoted(), self.open(g)), (first, 1))
        self.reply("No sugar", g); self.assertEqual((quoted(), self.open(g)), (third, 0))
        # a smart-mode message that it claims is answered by its reply, not the mention that came meanwhile
        a = self.t.R.access.load(); a["mode"] = "smart"; self.t.R.access.save(a)
        m = says("who knows a good cafe?"); self.assertNotIn(str(g), self.t.grok.P.HANDED)
        self.assertEqual(self.ucall(None, "claim", chat=str(g), message_id=m)[0], "claimed"); says("@bot3001 and a bar?")
        self.reply("Cafe Uno", g); self.assertEqual((quoted(), self.open(g)), (m, 1)); self.reply("Bar Due", g); self.assertEqual(self.open(g), 0)

    def test_a_run_for_each_message_answers_one(self):
        self.set_up(prove=False); self.wake("one"); self.wake("two"); self.assertEqual(self.t.grok.P.HANDED, {})
        self.reply("one"); self.assertEqual(self.open(), 1); self.reply("two"); self.assertEqual(self.open(), 0)

    def test_a_long_message_is_fetched_whole(self):
        self.set_up(); long = "é" * 3900 + " FINISH"
        wake = self.wake(long)
        self.assertLessEqual(self.last, 3500); self.assertIn("call Switchboard messages", wake); self.assertNotIn("éé", wake)
        got = self.ucall(None, "messages")[0]
        self.assertIn(long, json.dumps(json.loads(next(l for l in got.splitlines() if l.startswith("EVENT "))[6:]), ensure_ascii=False)); self.assertNotIn("HISTORY", got)
        self.assertEqual(self.ucall(None, "messages")[0], "NO ACTIONS")
        self.assertIn("short", self.wake("short"))
        # a wake that fails: the app sends the update again, so it isn't also left in the inbox
        self.router.status = 429
        with self.assertRaises(Exception): self.t.grok.deliver({"chat_id": str(OWNER), "from": "U", "text": long, "message_id": 9}, {"update_id": 99})
        self.assertEqual(self.ucall(None, "messages")[0], "NO ACTIONS")

    def test_a_bot_from_before_works_on_until_its_set_up_again(self):
        self.set_up()
        with self.t.grok._edit() as g: [g.pop(k) for k in ("check", "own")]   # as an older server saved it
        n = len(self.tg.by(BOT, "reply")); self.t.grok.start(); self.assertEqual(len(self.tg.by(BOT, "reply")), n)   # an update alone tells nobody
        self.assertTrue(self.wake("hello").startswith("ANSWER\n")); self.assertIn("HISTORY ", self.wake("again"))
        self.again(); self.assertTrue(self.wake("now?").startswith("HAND OVER: "))

    def from_before(self):
        """A bot that an older server set up, with a chat that got long."""
        self.set_up()
        with self.t.grok._edit() as g: [g.pop(k) for k in ("check", "own")]
        self.t.grok.start()
        for i in range(5): self.t.R.history.remember(str(OWNER), "you", f"{i} " + "blah " * 200); self.t.R.history.remember("-1009", "you", "blah " * 300)

    def test_a_long_chat_on_the_old_version_loses_its_oldest_history_not_the_message(self):
        self.from_before(); n = len(self.tg.by(BOT, "reply"))
        wake = self.wake("my city is Lisbon"); self.assertLessEqual(self.last, 3900)
        rows = json.loads(next(l for l in wake.splitlines() if l.startswith("HISTORY "))[8:])
        self.assertIn("my city is Lisbon", next(l for l in wake.splitlines() if l.startswith("EVENT ")))
        self.assertIn("4 blah", json.dumps(rows)); self.assertNotIn("0 blah", json.dumps(rows))   # the newest stays
        # in a group too, and nobody is asked to update
        posts = len(self.router.posts)
        self.t.grok.deliver({"chat_id": "-1009", "group": "Team", "from": "Bo", "text": "hi team", "message_id": 7}, {"update_id": 9})
        self.assertEqual(len(self.router.posts), posts + 1); self.assertIn("hi team", json.loads(self.router.posts[-1][1])["answer"])
        self.assertEqual(len(self.tg.by(BOT, "reply")), n)

    def test_shortening_keeps_unusual_line_breaks(self):
        self.from_before(); self.t.R.history.remember(str(OWNER), "U", "x\u2028y " + "blah " * 100)
        wake = self.wake("one\u2028two\x85three"); self.assertLessEqual(self.last, 3900)
        event = next(l for l in wake.split("\n") if l.startswith("EVENT "))
        self.assertEqual(json.loads(event[6:])["text"], "one\u2028two\x85three")

    def test_a_message_too_long_for_the_old_version_asks_to_update(self):
        self.from_before(); posts, said = len(self.router.posts), lambda: [reply_text(m) for m in self.tg.by(BOT, "reply")]
        long = "é" * 3900 + " FINISH"
        notes = lambda: [p for p in self.tg.by(BOT, "sendMessage") if "can't read long messages" in p["text"]]
        changed, gone = (lambda: [p["text"] for p in self.tg.by(BOT, "editMessageText")]), lambda: [p["message_id"] for p in self.tg.by(BOT, "deleteMessage")]
        self.dm(OWNER, long); wait_for(notes, "the notice"); (note,) = notes(); self.assertEqual(note["chat_id"], str(OWNER))
        self.assertIn("\nSet up https://cloud.test/setup.md again\n", note["text"]); self.assertTrue(note["text"].endswith("It takes about a minute.")); self.assertIn("pre", note["entities"])
        self.assertEqual((len(self.router.posts), self.t.R.replies._pending(str(OWNER))), (posts, 0))   # the run would answer without having seen all of it
        # anywhere else, whoever wrote hears there what they can do, each time, and the owner has their one note
        there = lambda: [(m["chat_id"], reply_text(m)) for m in self.tg.by(BOT, "reply") if "can't read messages this long" in reply_text(m)]
        ask = lambda **more: self.t.grok.deliver({"chat_id": "-1009", "group": "Team", "from": "Bo", "text": long, "message_id": 7, **more}, {"update_id": 9})
        ask(); ask(chat_id="77", group=None); ask(maybe_for_you=True); short = "⚠️ I can't read messages this long. Please send a shorter one."
        self.assertEqual(there(), [("-1009", short), ("77", short)]); self.assertEqual((len(notes()), changed(), gone(), len(self.router.posts)), (1, [], [], posts))
        # a day later the owner's comes again, in place of the old one
        with self.t.grok._edit() as g: g["long"]["at"] -= 86401; old = str(g["long"]["id"])
        ask(); self.assertEqual((len(notes()), gone()), (2, [old]))
        # when the owner writes one in their own chat, it comes under that
        self.dm(OWNER, long); wait_for(lambda: len(notes()) > 2, "the note again"); wait_for(lambda: len(gone()) == 2, "the old one gone")
        # through Telegram, in a group: an answer to that message, also when it's the owner's
        n = len(there()); self.dm(OWNER, "@bot3001 " + long, id=-1009, type="group", title="Team"); wait_for(lambda: len(there()) > n, "the answer there")
        self.assertEqual((there()[-1], len(notes())), (("-1009", short), 3)); wait_for(lambda: self.t.R.replies._pending("-1009") == 0, "nothing left open there")
        # the next message that fits is answered again
        self.assertIn("my city is Lisbon", self.wake("my city is Lisbon")); self.assertLessEqual(self.last, 3900)
        # set up again: at once it works, before the check is answered too, and then it knows what was said
        self.again(prove=False); wake = self.wake("which city?"); self.assertLessEqual(self.last, 3900)
        self.assertTrue(wake.startswith("ANSWER\n")); self.assertIn("which city?", wake); self.assertIn("Lisbon", wake)
        self.assertEqual(self.ucall(None, "skip", chat="check:" + self.code)[1], False)
        self.assertEqual(len(notes()), 3); self.assertEqual(changed(), ["✅ I can read long messages now."]); self.assertNotIn("long", self.t.grok._load())   # its note says so
        wake = self.wake("and now?"); self.assertTrue(wake.startswith("HAND OVER: ")); self.assertIn("Lisbon", wake); self.assertLessEqual(self.last, 3500)


if __name__ == "__main__":
    unittest.main()
