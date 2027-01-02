"""Claude Duet as a bot's agent. Duet can't create sessions, so router_setup with
agent "duet" turns on solo mode: next_events returns ANSWER blocks (the events per chat, with each chat's recent
conversation), and Duet replies itself with the send tool."""
import base64, json, os, threading, time, unittest

import inside as T
import setups
from fake_telegram import reply_text
from setups import BOT, CLAIM, OWNER as U


class TestDuet(setups.OwnBot, unittest.TestCase):
    AGENT = "duet"

    def claimed(self):
        """The bot, once its owner opened the claim link."""
        self.writes(0, "/start claim_" + CLAIM); return self.app.BOTS[BOT]

    def writes(self, n, text, **more):
        """The owner's message, n its id."""
        self.arrives(message={"message_id": n, "date": int(time.time()), "chat": {"id": U, "type": "private"},
                             "from": {"id": U, "first_name": "Ann"}, "text": text, **more})

    def test_open_waits_end_when_the_server_is_replaced(self):
        """Seen on every deploy: the agent isn't told that its open call was cut, and calls again only when it gives up on it,
        5 minutes after it made it. So a server that is about to be replaced ends the open calls itself."""
        t = self.claimed(); self.call("router_setup", session_id="duet", agent="duet"); self.call("wake_duet")
        for tool, says, started in (("wake_duet", "NO WAKE", lambda: t.waker_gen), ("next_events", "NO ACTIONS", lambda: t.gen)):
            with self.subTest(tool):
                box, was = {}, started(); t.replaced = False
                threading.Thread(target=lambda: box.update(out=self.call(tool, mcp_tool_timeout="2400000")), daemon=True).start()
                T._until(lambda: started() > was); time.sleep(0.5); self.assertEqual(box, {})
                t.end_waits(); T._until(lambda: box, 3); self.assertTrue(box["out"].startswith(says), box["out"])

    def test_duet_answers_the_owner_itself_with_history(self):
        t = self.claimed()
        out = self.call("router_setup", session_id="duet", agent="duet")
        self.assertTrue(out.startswith("RUNNING @bot3001\nDuet mode is on"), out)
        self.assertNotIn("You are Claude Duet", out)   # the rules are in router_setup's description, not its result
        desc = next(x["description"] for x in t.tools() if x["name"] == "router_setup")
        self.assertIn("Claude Duet only: how Duet runs its bot", desc); self.assertIn("SWITCHBOARD WAKER. Bot: @<bot>.", desc)
        self.assertNotIn("create_session", out)   # no worker sessions: the owner's DM is routed to Duet itself
        self.assertTrue(t.duet())
        self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "Claude Duet")   # not Claude's, from the sign-in
        self.assertEqual(t.agent, "Claude Duet")
        self.assertEqual(len(self.tg.by(BOT, "setMyProfilePhoto")), 2)   # Claude's at the start, then Duet's icon
        # set up, but nothing wakes Duet until its waker runs: the bot says what's left, not "I'm ready"
        texts = lambda: [m["text"] for m in self.tg.by(BOT, "sendMessage")]
        T._until(lambda: any(x.startswith("⏳ Almost there: go back to your Claude Duet chat") for x in texts()))
        self.assertFalse(any(x.startswith("🟢") for x in texts()))
        self.assertTrue(t.waiting_for_waker())
        self.writes(0, "/start")
        self.assertIn("tap Start on the waker card", reply_text(self.tg.by(BOT, "reply")[-1]))
        n = len(texts())
        self.assertTrue(self.call("router_setup", session_id="duet", agent="duet").startswith("RUNNING"))
        self.assertEqual(len(texts()), n)   # set up again before the waker: not said twice
        self.assertTrue(self.call("wake_duet").startswith("CHECK_TIMEOUT"))   # the waker's first call
        T._until(lambda: any(x.startswith("🟢 I'm ready. Claude Duet is listening") for x in texts()))
        self.assertFalse(t.waiting_for_waker())
        self.writes(0, "/start")
        self.assertIn("Claude Duet is listening: say hi!", reply_text(self.tg.by(BOT, "reply")[-1]))

        self.assertTrue(self.call("next_events").startswith("CHECK_TIMEOUT"))
        self.writes(1, "what's 2+2?")
        first = self.call("next_events", mcp_tool_timeout="60000", wait_s=20)
        self.assertTrue(first.startswith("APP telegram: ") and "\nANSWER\n" in first, first)   # the bot's app, then the batch
        self.assertNotIn("You are Claude Duet", first)   # ANSWER carries only the chats' data
        self.assertNotIn("Answer each chat", first)
        self.assertIn(f'CHAT {U} "Ann" OWNER', first); self.assertIn("what's 2+2?", first)   # OWNER: Duet answers without asking

        sent = self.call("send", chat=str(U), text="4")
        self.assertTrue(sent.startswith("sent"), sent)
        self.assertEqual(reply_text(self.tg.by(BOT, "reply")[-1]), "4")

        self.writes(2, "double it")
        second = self.call("next_events", wait_s=20)
        self.assertIn('HISTORY [{"from": "Ann", "text": "what\'s 2+2?"}, {"from": "you", "text": "4"}]', second)
        self.assertIn("Claude Duet listening", t.status())
        # a Duet set up before this server answers through forward_worker_message: unlisted, and still delivered
        tools = {x["name"] for x in self.mcp("tools/list")["result"]["tools"]}
        self.assertNotIn("forward_worker_message", tools)
        self.assertTrue(self.call("forward_worker_message", text=f"REPLY {U}\n8").startswith("sent"))
        self.assertEqual(reply_text(self.tg.by(BOT, "reply")[-1]), "8")
        ups = lambda: [m for m in self.tg.by(BOT, "reply") if "Switchboard update" in reply_text(m)]
        self.assertEqual(ups(), [])   # set up with today's router_setup: never asked to set up again
        # a Duet set up before the waker: at boot its owner is asked, once, to paste the setup link again
        os.remove(t.R.state.path("legacy_update.json")); t._legacy_update(); t._legacy_update()
        ups = ups()
        self.assertEqual(len(ups), 1); self.assertIn("#switchboard-router", reply_text(ups[0]))
        self.assertIn("```\nSet up https://cloud.test/setup.md\n```", reply_text(ups[0]))
        self.assertTrue(self.call("forward_worker_message", text=f"PROGRESS {U}\nthinking"))
        self.assertEqual(self.call("forward_worker_message", text=f"SKIP {U}"), self.call("skip", chat=str(U)))
        self.assertIn("Nothing was sent", self.call("forward_worker_message", text="REPLY -100999\nhi"))   # a chat that never reached it
        self.assertIn("Nothing was sent", self.call("forward_worker_message", text="hello"))
        self.assertEqual(len([m for m in self.tg.by(BOT, "reply") if "Switchboard update" in reply_text(m)]), 1)
        # an owner who can't get the bot's messages isn't asked again at every start; a refusal that may pass is
        self.tg.refuse, self.tg.refuse_why = {"sendRichMessage", "sendMessage"}, "Bad Request: chat not found"
        os.remove(t.R.state.path("legacy_update.json")); t._legacy_update()
        n = len(self.tg.calls); t._legacy_update(); self.assertEqual(len(self.tg.calls), n)
        self.tg.refuse_why = "Bad Request: message is too long"
        os.remove(t.R.state.path("legacy_update.json")); t._legacy_update()
        n = len(self.tg.calls); t._legacy_update(); self.assertGreater(len(self.tg.calls), n)
        self.tg.refuse = ()

    def test_the_waker_wakes_duet_once_per_batch_and_never_sees_messages(self):
        t = self.claimed()
        self.assertTrue(self.call("wake_duet").startswith("NOT_DUET "))   # Duet doesn't run this bot yet
        self.call("router_setup", session_id="duet", agent="duet")
        self.assertTrue(self.call("wake_duet", project="chan_D").startswith("CHECK_TIMEOUT"))
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call("wake_duet", mcp_tool_timeout="2400000")))
        th.start(); time.sleep(0.5)
        self.writes(3, "/status")   # answered in code: nothing for Duet, so no wake
        time.sleep(6); self.assertTrue(th.is_alive(), box)
        self.assertTrue(any("Claude Duet" in m["text"] for m in self.tg.by(BOT, "sendMessage")[-1:]))
        self.writes(1, "secret plan")
        th.join(10)
        self.assertEqual(box["out"], "WAKE " + json.dumps({"bot": "@bot3001", "project": "chan_D"}))   # remembered project
        self.assertNotIn("secret plan", box["out"])   # the waker never gets message text
        # the same batch doesn't wake Duet again while it hasn't been fetched (until REWAKE_S)
        t.wake_at = time.time()
        th = threading.Thread(target=lambda: box.update(out=self.call("wake_duet")))
        th.start(); time.sleep(2.5)
        self.assertTrue(th.is_alive())
        t.waker_gen += 1; th.join(5)   # (ends the wait)
        self.assertTrue(box["out"].startswith("SUPERSEDED"), box["out"])
        # Duet, woken, fetches with a short wait, and the waker counts as listening for the watchdog
        self.assertTrue(self.call("next_events").startswith("CHECK_TIMEOUT"))
        got = self.call("next_events", mcp_tool_timeout="60000", wait_s=5)
        self.assertIn("secret plan", got); self.call("skip", chat=str(U))
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")
        t.last_poll = 0.0; t.waker_poll = time.time()
        self.assertIn("Claude Duet listening", t.status())
        # a Claude Code router takes the bot over: the waker is told to stop
        self.move_here("session_B")
        self.assertTrue(self.call("wake_duet").startswith("NOT_DUET "))

    def test_the_waker_raises_its_own_timeout_and_a_short_one_is_asked_again(self):
        t = self.claimed()
        self.call("router_setup", session_id="duet", agent="duet")
        check = self.call("wake_duet", project="chan_D")
        # the step itself is in the result (a waker that read an older description does it too): Claude Code's own
        # settings, never the environment card
        self.assertTrue(check.startswith("CHECK_TIMEOUT: run Bash `python3 -c "), check)
        self.assertIn("~/.claude/settings.json", check); self.assertIn("'MCP_TOOL_TIMEOUT']='2400000'", check)
        self.assertIn('"bot": "@bot3001"', check)
        self.assertNotIn("update_environment", check)
        tools = {x["name"]: x for x in self.mcp("tools/list")["result"]["tools"]}
        waker = tools["wake_duet"]["description"]
        self.assertNotIn("update_environment", waker); self.assertIn("timed out", waker)
        # a short timeout waits WAIT_SHORT, and is asked again once RECHECK_S has passed
        with t.R.state.editing("duet_waker.json") as w: w.update(ms=60000, at=time.time())
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call("wake_duet")))
        th.start(); time.sleep(1.5); self.assertTrue(th.is_alive()); t.waker_gen += 1; th.join(5)
        self.assertTrue(box["out"].startswith("SUPERSEDED"), box["out"])   # short, but reported just now: it waits
        with t.R.state.editing("duet_waker.json") as w: w["at"] = time.time() - 3600
        self.assertTrue(self.call("wake_duet").startswith("CHECK_TIMEOUT"))
        # a waker from before this step (no "at") with a short timeout is asked at once; a long one never
        with t.R.state.editing("duet_waker.json") as w: w.pop("at", None)
        self.assertTrue(self.call("wake_duet").startswith("CHECK_TIMEOUT"))
        with t.R.state.editing("duet_waker.json") as w: w.update(ms=2400000); w.pop("at", None)
        th = threading.Thread(target=lambda: box.update(out=self.call("wake_duet")))
        th.start(); time.sleep(1.5); self.assertTrue(th.is_alive()); t.waker_gen += 1; th.join(5)
        self.assertTrue(box["out"].startswith("SUPERSEDED"), box["out"])
        # a new waker is asked, whatever the last one had: its machine may be on the 60 s default
        self.assertTrue(self.call("wake_duet", project="chan_D").startswith("CHECK_TIMEOUT"))

    def waiting(self, tool, **a):
        """A tool call waiting for messages, on its own thread: join() returns (its result, when it came)."""
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tool, **a), at=time.time()))
        th.start(); time.sleep(0.5)
        def join():
            th.join(15); return box["out"], box["at"]
        return join

    def test_a_polling_session_gets_a_message_at_once(self):
        self.claimed()
        self.call("router_setup", session_id="session_A")
        self.call("next_events", mcp_tool_timeout="2400000", wait_s=1)
        for n, text in enumerate(("hello", "can you fix it", "milk, eggs and")):   # however it ends: no guess that more is coming
            join = self.waiting("next_events", wait_s=10)
            t0 = time.time(); self.writes(10 + n, text)
            out, at = join()
            self.assertIn(text, out); self.assertLess(at - t0, 0.9, text); self.call("skip", chat=str(U))
        # an album: each photo is an update of its own, and they come together
        join = self.waiting("next_events", wait_s=10)
        self.writes(20, "photo one", media_group_id="g"); time.sleep(0.4); self.writes(21, "photo two", media_group_id="g")
        out, _ = join()
        self.assertIn("photo one", out); self.assertIn("photo two", out)

    def test_a_message_sent_together_with_the_first_is_answered_with_it(self):
        t = self.claimed()
        self.call("router_setup", session_id="session_A")
        self.call("next_events", mcp_tool_timeout="2400000", wait_s=1)
        sent = lambda: [p.get("text") or p.get("rich_message") for b, m, p in self.tg.calls if b == BOT and m in ("sendMessage", "sendRichMessage")]
        def ask(n, text):
            join = self.waiting("next_events", wait_s=10); self.writes(n, text); return join()[0]
        reply = lambda text, chat=U: self.call("send", chat=str(chat), text=text)
        # a comment, then the message it forwards: the comment's answer isn't sent, and both come back together
        self.assertIn("what language is this?", ask(30, "what language is this?"))
        self.writes(31, "Bonjour tout le monde", forward_origin={"type": "hidden_user", "sender_user_name": "Bo"})
        before = len(sent()); out = reply("English")
        self.assertTrue(out.startswith("NOT_SENT: "), out); self.assertEqual(len(sent()), before)
        self.assertLess(out.index("what language is this?"), out.index("Bonjour tout le monde"))
        self.assertEqual((out.count("ANSWER\n"), out.count(f"\nCHAT {U} ")), (1, 1), out)
        self.assertIn("sent", reply("French")); self.assertEqual(len(sent()), before + 1)
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")   # both were handed over, once
        # once per batch: the person who keeps typing still gets an answer
        ask(40, "one"); self.writes(41, "two"); self.assertTrue(reply("a").startswith("NOT_SENT: "))
        self.writes(42, "three"); self.assertIn("sent", reply("a and b"))
        self.assertIn("three", self.call("next_events", wait_s=5)); reply("c")
        # a message that came later than that is the next batch, and only a batch's first answer is held back
        ask(50, "write a story"); t.handed["at"] -= 60; self.writes(51, "how is it going?"); self.assertIn("sent", reply("Once"))
        self.assertIn("how is it going?", self.call("next_events", wait_s=5))
        self.assertIn("sent", reply("on it")); self.writes(52, "ok"); self.assertIn("sent", reply("done"))
        self.assertIn('"ok"', self.call("next_events", wait_s=5)); self.call("skip", chat=str(U))
        # /new sent right after: the old question's answer isn't sent
        ask(60, "old question"); self.writes(61, "/new"); out = reply("old answer")
        self.assertTrue(out.startswith("NOT_SENT: "), out); self.assertIn(f"NEW {U}:", out); self.assertNotIn("old question", out)

    # ------------------------------------------------------------ set up, and no waker runs
    def set_up(self):
        t = self.claimed()
        self.call("router_setup", session_id="duet", agent="duet")
        T._until(lambda: self.said("⏳ Almost there: go back to your Claude Duet chat"))
        return t

    def said(self, start):
        return [m["text"] for m in self.tg.by(BOT, "sendMessage") if m["text"].startswith(start)]

    def typing(self):
        return len(self.tg.by(BOT, "sendChatAction") + self.tg.by(BOT, "sendMessageDraft"))

    def waker_calls(self):
        """The waker's first call: Duet is woken from now on."""
        self.assertTrue(self.call("wake_duet", project="chan_D").startswith("CHECK_TIMEOUT"))

    def waker_stopped(self, t, ago=600):
        t.waker_poll = min(t.waker_poll, time.time() - ago); t.watch = {"since": time.time() - ago}

    def test_without_a_waker_a_dm_is_told_so_and_nothing_shows_typing(self):
        t = self.set_up(); note = "⏳ Almost there: go back to your Claude Duet chat"
        self.assertIn("No card there? Tell Claude Duet:\nrestart Switchboard\n", self.said(note)[0])
        n = len(self.said(note)); self.writes(1, "hello")
        self.assertEqual(len(self.said(note)), n)   # the setup note came just now
        t.away_told.clear(); self.writes(2, "did it work?"); self.writes(3, "hm")
        self.assertEqual(len(self.said(note)), n + 1)   # told again, once for messages in a row
        t.away_told.clear(); self.writes(4, "still there?"); self.assertEqual(len(self.said(note)), n + 2)
        tick = lambda: (t.R.messenger._REFRESHED.clear(), t.R.messenger.activity_tick(str(U)))   # due now, whenever the last one was
        tick(); self.assertEqual(self.typing(), 0)
        self.assertEqual(t.status(), "Claude Duet connected, ⚠️ its waker isn't running")
        # someone the owner didn't let in gets no note
        self.tg.calls.clear(); t.away_told.clear()
        self.arrives(message={"message_id": 9, "date": int(time.time()),
                "chat": {"id": 77, "type": "private"}, "from": {"id": 77, "first_name": "Eve"}, "text": "hey"})
        self.assertEqual(self.said(note), [])
        # nothing was lost, and Duet, reading because the person wrote to it, is asked to offer the card again
        self.call("next_events")   # CHECK_TIMEOUT
        out = self.call("next_events", mcp_tool_timeout="60000", wait_s=5)
        for text in ("hello", "did it work?", "hm", "still there?"): self.assertIn(text, out)
        self.assertNotIn("NO_WAKER", out)   # said once, when there is nothing left to answer
        self.assertTrue(self.call("send", chat=str(U), text="It did").startswith("sent"))
        out = self.call("next_events", wait_s=1)
        self.assertTrue(out.startswith("NO ACTIONS\nNO_WAKER: "), out)
        self.assertIn("SWITCHBOARD WAKER. Bot: @bot3001. Claude Duet session: <your current session id>.", out)
        # the waker runs: typing is back, also for a message that came before it, and nobody is told anything is missing
        self.writes(5, "one more"); tick(); self.assertEqual(self.typing(), 0)   # nor a fresh Thinking… under the reply
        self.waker_calls(); T._until(lambda: self.said("🟢 I'm ready"))
        tick(); self.assertGreater(self.typing(), 0)
        t.away_told.clear(); self.tg.calls.clear(); self.writes(6, "and this")
        self.assertGreater(self.typing(), 0); self.assertEqual(self.said("⏳"), []); self.assertIn("listening", t.status())
        self.assertIn("one more", self.call("next_events", wait_s=5)); self.call("skip", chat=str(U))
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")

    def test_one_reply_to_several_messages_ends_typing(self):
        """Duet and every other agent answer a chat's messages in one reply. It counted as an answer to only one of them, so
        "Still working…" stayed under the reply for up to 15 minutes, with nothing left to do."""
        t = self.set_up(); M = t.R.messenger
        tick = lambda: (self.tg.calls.clear(), M._REFRESHED.clear(), M.activity_tick(str(U)))
        idle = lambda: not os.path.exists(f"{t.R.config.TYP}/{U}") and M.thinking_id(U) is None
        nxt = lambda: self.call("next_events", wait_s=5); send = lambda x: self.call("send", chat=str(U), text=x)
        self.writes(1, "hello"); self.writes(2, "anyone there?")   # before the waker runs
        self.waker_calls(); self.call("next_events")   # CHECK_TIMEOUT
        self.assertIn("anyone there?", self.call("next_events", mcp_tool_timeout="60000", wait_s=5))
        self.assertFalse(idle()); tick(); self.assertGreater(self.typing(), 0)   # Duet has them now
        self.assertTrue(send("Hi! Yes, I'm here.").startswith("sent")); self.assertTrue(idle())
        # a message that comes while Duet is answering is still open after that reply, and typing goes on for it
        self.writes(3, "one"); self.writes(4, "two"); self.assertIn('"two"', nxt())
        t.handed["at"] -= 60; self.writes(5, "three"); self.assertTrue(send("one and two").startswith("sent"))
        self.assertFalse(idle()); tick(); self.assertGreater(self.typing(), 0)
        self.assertIn('"three"', nxt()); self.assertTrue(send("three").startswith("sent")); self.assertTrue(idle())
        # so it does while a batch waits for Duet to wake
        self.writes(6, "four"); self.writes(7, "five"); self.assertIn('"five"', nxt()); t.handed["at"] -= 60; self.writes(8, "six")
        self.assertTrue(self.call("wake_duet", mcp_tool_timeout="2400000").startswith("WAKE "))
        self.assertTrue(send("four and five").startswith("sent")); self.assertFalse(idle())
        # and while one is just coming in (its photo is downloading): it isn't in the inbox yet
        self.assertIn('"six"', nxt()); self.assertTrue(t.all_handed(str(U)))
        with t.update_lock: self.assertFalse(t.all_handed(str(U)))
        self.assertTrue(send("six").startswith("sent")); self.assertTrue(idle())
        # an agent with a run for each message: a reply answers one of them
        t.agent = "Grok Bot"; self.assertFalse(t.all_handed(str(U)))

    def test_after_one_reply_to_two_group_messages_the_next_quotes_its_own(self):
        self.set_up(); self.waker_calls(); self.call("next_events")   # CHECK_TIMEOUT
        def says(n, text):
            self.arrives(message={"message_id": n, "date": int(time.time()),
                    "chat": {"id": -57, "type": "group", "title": "Fam"}, "from": {"id": U, "first_name": "Ann"}, "text": f"@bot3001 {text}"})
        def reply(text):
            self.assertTrue(self.call("send", chat="-57", text=text).startswith("sent"))
            m = [m for m in self.tg.by(BOT, "sendMessage") if m["text"] == text][-1]
            return json.loads(m.get("reply_parameters") or "{}").get("message_id")
        says(1, "tea?"); says(2, "or coffee?")
        self.assertIn("or coffee?", self.call("next_events", mcp_tool_timeout="60000", wait_s=5)); self.assertEqual(reply("Tea"), 1)
        says(3, "sugar?"); self.assertIn("sugar?", self.call("next_events", wait_s=5)); self.assertEqual(reply("No sugar"), 3)

    def test_a_waker_that_stopped_is_said_so_too(self):
        t = self.set_up(); self.waker_calls()
        self.call("next_events", mcp_tool_timeout="60000", wait_s=1)
        self.waker_stopped(t); self.tg.calls.clear(); t.away_told.clear()
        self.writes(1, "hello"); self.assertEqual(len(self.said("⚠️ Claude Duet's waker stopped")), 1); self.assertEqual(self.typing(), 0)
        self.writes(2, "/start"); self.assertIn("Claude Duet's waker stopped", reply_text(self.tg.by(BOT, "reply")[-1]))
        self.assertIn("hello", self.call("next_events", wait_s=5)); self.call("skip", chat=str(U))
        self.assertIn("NO_WAKER", self.call("next_events", wait_s=1))
        t.watch = {"since": time.time()}; t.waker_poll = 0.0; t.away_told.clear()   # a deploy: the waker gets time to call again
        n = len(self.said("⚠️")); self.writes(3, "hi"); self.assertEqual(len(self.said("⚠️")), n)
        self.assertIn("hi", self.call("next_events", wait_s=5)); self.call("skip", chat=str(U)); self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")

    def test_the_owner_hears_that_the_waker_never_started_once_and_no_false_back(self):
        t = self.set_up(); alerts = lambda: [x[:32] for x in self.owner_sees("⚠️", "🟢")]
        never, stopped, back = "⚠️ Claude Duet's waker hasn't started"[:32], "⚠️ Claude Duet stopped listening"[:32], "🟢 I was disconnected, and now I'm connected again."[:32]
        silent = lambda: (setattr(t, "last_poll", 0.0), self.waker_stopped(t, 9000), t._watchdog_tick())
        silent(); silent(); self.assertEqual(alerts(), [never])
        self.call("next_events", mcp_tool_timeout="60000", wait_s=1); t._watchdog_tick()   # Duet reads, as the person wrote to it
        silent(); self.assertEqual(alerts(), [never])   # it isn't listening: no "back", and no second alert
        self.waker_calls(); T._until(lambda: self.said("🟢 I'm ready")); t._watchdog_tick()
        self.assertEqual(alerts(), [self.said("🟢")[0][:32]])   # "I'm ready" takes its place, and no "back" with it
        silent(); silent(); self.assertEqual(alerts()[1:], [stopped])   # it did run: its outage is told as one
        self.assertIn("Then tap Start on the waker card", self.said("⚠️ Claude Duet stopped")[0])
        self.call("next_events", mcp_tool_timeout="60000", wait_s=1); t._watchdog_tick(); self.assertEqual(alerts()[1:], [stopped])
        self.waker_calls(); t._watchdog_tick(); self.assertEqual(alerts()[1:], [back])

    def test_picked_again_its_new_waker_gets_time_to_start_and_is_watched(self):
        """Every Duet chat sets up as "duet": signed in again, the old waker's silence isn't the new one's."""
        t = self.set_up(); self.waker_calls(); T._until(lambda: self.said("🟢 I'm ready")); self.waker_stopped(t, 9000); t.last_poll = 0.0; t._watchdog_tick()
        self.assertEqual(len(self.said("⚠️ Claude Duet stopped")), 1); t.reconnect()
        self.call("router_setup", session_id="duet", agent="duet"); t._watchdog_tick()
        self.assertEqual(self.said("⚠️ Claude Duet's waker hasn't"), []); self.assertEqual(len(self.said("⚠️ Claude Duet stopped")), 1)
        self.waker_calls(); T._until(lambda: len(self.said("🟢 I'm ready")) == 2); self.waker_stopped(t, 9000); t.last_poll = 0.0; t._watchdog_tick()
        self.assertEqual(len(self.said("⚠️ Claude Duet stopped")), 2)

    def test_a_bot_already_told_stopped_by_the_older_server_hears_no_false_back(self):
        t = self.set_up()
        with t.R.state.editing(t.R.state.ROUTER) as r: r.update(down_alerted="duet", back_pending=True)   # as that server left it
        self.call("next_events", mcp_tool_timeout="60000", wait_s=1); t._watchdog_tick()
        self.assertEqual(self.owner_sees("🟢 I was"), [])
        self.waker_calls(); T._until(lambda: self.said("🟢 I'm ready")); t._watchdog_tick(); self.assertEqual(self.owner_sees("🟢 I was"), [])

    def test_a_duet_from_before_the_waker_is_left_as_it_was(self):
        t = self.set_up()   # it loops on next_events itself: its own calls are listening
        with t.R.state.editing("cloud_ready.json") as r: r.pop("waker_pending", None)
        os.remove(t.R.state.path("legacy_update.json")); self.waker_stopped(t, 9000); self.tg.calls.clear()
        self.assertFalse(t.no_waker()); t.last_poll = time.time() - 9000; t._watchdog_tick()
        self.assertTrue(self.said("⚠️ Claude Duet stopped listening")[0].endswith("tell Claude Duet:\nrestart Switchboard"))
        self.assertEqual(self.call("next_events", mcp_tool_timeout="60000", wait_s=1), "NO ACTIONS")
        t._watchdog_tick(); self.assertEqual(self.owner_sees("⚠️", "🟢 I was"), ["🟢 I was disconnected, and now I'm connected again. All good."])
        self.writes(1, "hello"); self.assertGreater(self.typing(), 0)

    def test_joining_a_group_without_a_waker_doesnt_claim_to_be_ready(self):
        self.set_up()
        def join(gid):
            self.arrives(my_chat_member={"date": int(time.time()),
                    "chat": {"id": gid, "type": "group", "title": "Fam"}, "from": {"id": U, "first_name": "Ann"},
                    "old_chat_member": {"status": "left", "user": {"id": 3001}}, "new_chat_member": {"status": "member", "user": {"id": 3001}}})
            T._until(lambda: len(self.said("✅ You added me")) == (1 if gid == -55 else 2))
            return self.said("✅ You added me")[-1]
        out = join(-55); self.assertIn("tap Start on the waker card", out); self.assertNotIn("ready there", out)
        self.waker_calls(); self.assertEqual(join(-56), "✅ You added me to “Fam”. I'm ready there.")

    def test_what_arrives_before_duet_fetches_joins_the_batch(self):
        t = self.claimed()
        self.call("router_setup", session_id="duet", agent="duet")
        self.call("wake_duet", project="chan_D")   # CHECK_TIMEOUT
        join = self.waiting("wake_duet", mcp_tool_timeout="2400000")
        t0 = time.time(); self.writes(1, "look at this")
        out, at = join()
        self.assertTrue(out.startswith("WAKE "), out); self.assertLess(at - t0, 0.9)
        self.writes(2, "the red one")   # sent while Duet is still waking
        self.call("next_events", wait_s=1)   # CHECK_TIMEOUT
        out = self.call("next_events", mcp_tool_timeout="60000", wait_s=5)
        self.assertLess(out.index("look at this"), out.index("the red one"))
        self.assertEqual((out.count("ANSWER\n"), out.count(f"\nCHAT {U} "), out.count("look at this")), (1, 1, 1), out); self.call("skip", chat=str(U))
        self.assertEqual(self.call("next_events", wait_s=1), "NO ACTIONS")   # nothing left, nothing twice
        # /new while Duet is waking: what it hadn't seen yet belongs to the conversation the person dropped
        self.writes(3, "old question"); self.assertTrue(self.call("wake_duet").startswith("WAKE "))
        self.writes(4, "/new"); self.writes(5, "fresh question")
        out = self.call("next_events", wait_s=5)
        self.assertNotIn("old question", out); self.assertIn(f"NEW {U}:", out); self.assertIn("fresh question", out); self.call("skip", chat=str(U))
        # after a restart only the held text is left: it's handed over, and what came since is the next batch
        self.writes(6, "before restart"); self.assertTrue(self.call("wake_duet").startswith("WAKE "))
        t.batch = t.held = (None, None)
        self.writes(7, "after restart")
        out = self.call("next_events", wait_s=5)
        self.assertIn("before restart", out); self.assertNotIn("after restart", out); self.call("skip", chat=str(U))
        self.assertIn("after restart", self.call("next_events", wait_s=5))

    def test_a_name_its_owner_chose_stays(self):
        self.tg.names = {BOT: "Jarvis"}   # named at @BotFather
        self.anew(); t = self.claimed()
        self.call("router_setup", session_id="duet", agent="duet")
        self.assertEqual(t.agent, "Claude Duet")
        self.assertEqual(self.tg.by(BOT, "setMyName"), [])   # neither Claude nor Claude Duet replaced it
        self.assertEqual(len(self.tg.by(BOT, "setMyProfilePhoto")), 2)   # the picture still follows the agent

    def move_here(self, sid):
        """router_setup from session sid for a bot live elsewhere, then again once the person agreed to move it."""
        out = self.call("router_setup", session_id=sid); self.assertTrue(out.startswith("LIVE_ELSEWHERE "), out)
        return self.call("router_setup", session_id=sid, take_over=True)

    def test_a_claude_code_router_takes_over_from_duet(self):
        t = self.claimed()
        self.call("router_setup", session_id="duet", agent="duet")
        # Duet is listening: a Claude Code session gets the bot only once the person agrees
        out = self.move_here("session_B")
        self.assertFalse(t.duet())
        self.assertEqual(out.splitlines()[0], "RUNNING @bot3001")
        self.assertEqual(t.R.state.route(str(U))["id"], "session_B")   # every chat is the new session's now
        self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "Claude")   # and the bot is Claude's again
        self.assertEqual(t.agent, "Claude")

    def test_a_second_duet_chat_gets_no_second_waker_while_the_first_ones_runs(self):
        t = self.claimed()
        self.assertTrue(self.call("router_setup", session_id="duet", agent="duet").startswith("RUNNING @bot3001"))
        t.waker_poll = time.time()   # the first chat's waker is waiting for messages
        out = self.call("router_setup", session_id="duet", agent="duet")
        self.assertEqual(out, "DUET_RUNNING @bot3001")   # every Duet chat is "duet": the bot is answered in the first one
        self.assertNotIn("ELSEWHERE", self.call("router_setup", agent="duet"))   # it isn't asked to move its own bot, also when it leaves session_id out
        t.waker_poll = time.time() - 600   # that waker stopped: setting up again starts over, with a new waker
        self.assertTrue(self.call("router_setup", session_id="duet", agent="duet").startswith("RUNNING @bot3001"))

    def test_status_is_answered_at_once_even_with_no_session_listening(self):
        self.claimed()
        self.call("router_setup", session_id="session_A")
        self.writes(1, "/status")
        sent = lambda: [str(m.get("text") or m.get("rich_message")) for m in self.tg.by(BOT, "sendMessage") + self.tg.by(BOT, "sendRichMessage")]
        T._until(lambda: any("claude.ai/code/session_A" in x for x in sent()))
        self.assertFalse(any("Checking who answers" in x for x in sent()))

    def test_a_router_whose_bot_moved_away_is_told_so(self):
        self.claimed()
        self.call("router_setup", session_id="session_A")
        self.call("next_events")   # the first call asks for the timeout
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call("next_events", mcp_tool_timeout="60000", wait_s=20)))
        th.start(); time.sleep(0.5)
        self.move_here("session_B")
        th.join(4)   # at once, before the new session listens (seen 2026-12-28: it went on for 100 s)
        self.assertTrue(box.get("out", "").startswith("MOVED "), box)
        self.assertEqual(json.loads(box["out"][6:].split("\n")[0]), {"bot": "@bot3001", "session": "https://claude.ai/code/session_B"})


    def test_the_session_sets_a_group_photo_from_base64_and_answers_only_its_chats(self):
        t = self.claimed()
        self.call("router_setup", session_id="session_A")
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
        r = self.call("set_group_photo", chat="-5", png_base64=png)
        self.assertIn("hasn't written to this bot", r)   # a group that never reached the bot
        t.R.state.set_route("-5", "session_A", "Team")
        self.assertEqual(self.call("set_group_photo", chat="-5", png_base64="data:image/png;base64," + png), "group photo set")
        self.assertEqual(len(self.tg.by(BOT, "setChatPhoto")), 1)
        self.assertIn("not a PNG or JPEG", self.call("set_group_photo", chat="-5", png_base64=base64.b64encode(b"<svg/>").decode()))
        self.assertEqual(self.call("skip", chat=str(U)), "skipped")

if __name__ == "__main__":
    unittest.main()
