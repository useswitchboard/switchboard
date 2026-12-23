"""Switchboard Cloud, offline: Claude Duet as a bot's agent. Duet can't create sessions, so router_setup with
agent "duet" turns on solo mode: next_events returns ANSWER blocks (the events per chat, with each chat's recent
conversation), and Duet replies itself with the send tool."""
import base64, hashlib, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402
from fake_telegram import reply_text   # noqa: E402

U = 60


class TestDuet(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = T.FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=T.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        self.app = T.load_app("cloud_app_duet"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.app.bots.WAIT = 2   # a wait for a tap in Telegram
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    def mgr(self, u):
        T._post(f"{self.base}/tg-manager/{self.app.AUTH.mhook}", json.dumps(u).encode(),
                {"X-Telegram-Bot-Api-Secret-Token": self.app.AUTH.mhook_header, "Content-Type": "application/json"})

    def login(self):
        """A sign-in from claude.ai (Duet uses the account's connector) that creates bot 4001. Returns the token."""
        base = self.base
        _, _, reg = T._post(f"{base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]; v = secrets.token_urlsafe(40)
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.mgr({"update_id": 1, "message": {"chat": {"id": U, "type": "private"}, "from": {"id": U}, "text": f"/start login_{nonce}"}})
        self.mgr({"update_id": 3, "managed_bot": {"user": {"id": U}, "bot": {"id": 4001, "username": "bot4001"}}})
        T._until(lambda: "4001" in self.app.BOTS)
        poll = lambda: json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())
        got = {}
        T._until(lambda: got.update(poll()) or got.get("go"))
        c = parse_qs(urllib.parse.urlsplit(got["go"]).query)["code"][0]
        _, _, tok = T._post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": c, "client_id": cid,
                            "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    def call(self, tok, name, args):
        return T._mcp(self.base, tok, "tools/call", {"name": name, "arguments": args})["result"]["content"][0]["text"]

    def dm(self, t, n, text, **more):
        u = {"update_id": 100 + n, "message": {"message_id": n, "date": int(time.time()), "chat": {"id": U, "type": "private"},
                                               "from": {"id": U, "first_name": "Ann"}, "text": text, **more}}
        code, _, _ = T._post(f"{self.base}/tg/4001/{t.webhook_path}", json.dumps(u).encode(),
                             {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        self.assertEqual(code, 200)

    def test_duet_answers_the_owner_itself_with_history(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertTrue(out.startswith("RUNNING @bot4001\nDuet mode is on"), out)
        self.assertNotIn("You are Claude Duet", out)   # the rules are in router_setup's description, not its result
        desc = next(x["description"] for x in t.tools() if x["name"] == "router_setup")
        self.assertIn("Claude Duet only: how Duet runs its bot", desc); self.assertIn("SWITCHBOARD WAKER. Bot: @<bot>.", desc)
        self.assertNotIn("create_session", out)   # no worker sessions: the owner's DM is routed to Duet itself
        self.assertTrue(t.duet())
        self.assertEqual(self.tg.by("4001", "setMyName")[-1]["name"], "Claude Duet")   # not Claude's, from the sign-in
        self.assertEqual(t.agent, "Claude Duet")
        self.assertEqual(len(self.tg.by("4001", "setMyProfilePhoto")), 2)   # Claude's at sign-in, then Duet's icon
        # set up, but nothing wakes Duet until its waker runs: the bot says what's left, not "I'm ready"
        texts = lambda: [m["text"] for m in self.tg.by("4001", "sendMessage")]
        T._until(lambda: any(x.startswith("⏳ Almost there: go back to your Claude Duet chat") for x in texts()))
        self.assertFalse(any(x.startswith("🟢") for x in texts()))
        self.assertTrue(t.waiting_for_waker())
        self.dm(t, 0, "/start")
        self.assertIn("tap Start on the waker card", reply_text(self.tg.by("4001", "reply")[-1]))
        n = len(texts())
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"}).startswith("RUNNING"))
        self.assertEqual(len(texts()), n)   # set up again before the waker: not said twice
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("CHECK_TIMEOUT"))   # the waker's first call
        T._until(lambda: any(x.startswith("🟢 I'm ready. Claude Duet is listening") for x in texts()))
        self.assertFalse(t.waiting_for_waker())
        self.dm(t, 0, "/start")
        self.assertIn("Claude Duet is listening: say hi!", reply_text(self.tg.by("4001", "reply")[-1]))

        self.assertTrue(self.call(tok, "next_events", {}).startswith("CHECK_TIMEOUT"))
        self.dm(t, 1, "what's 2+2?")
        first = self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 20})
        self.assertTrue(first.startswith("APP telegram: ") and "\nANSWER\n" in first, first)   # the bot's app, then the batch
        self.assertNotIn("You are Claude Duet", first)   # ANSWER carries only the chats' data
        self.assertNotIn("Answer each chat", first)
        self.assertIn(f'CHAT {U} "Ann" OWNER', first); self.assertIn("what's 2+2?", first)   # OWNER: Duet answers without asking

        sent = self.call(tok, "send", {"chat": str(U), "text": "4"})
        self.assertTrue(sent.startswith("sent"), sent)
        self.assertEqual(reply_text(self.tg.by("4001", "reply")[-1]), "4")

        self.dm(t, 2, "double it")
        second = self.call(tok, "next_events", {"wait_s": 20})
        self.assertIn('HISTORY [{"from": "Ann", "text": "what\'s 2+2?"}, {"from": "you", "text": "4"}]', second)
        self.assertIn("Claude Duet listening", t.status())
        # a Duet set up before this server answers through forward_worker_message: unlisted, and still delivered
        tools = {x["name"] for x in T._mcp(self.base, tok, "tools/list")["result"]["tools"]}
        self.assertNotIn("forward_worker_message", tools)
        self.assertTrue(self.call(tok, "forward_worker_message", {"text": f"REPLY {U}\n8"}).startswith("sent"))
        self.assertEqual(reply_text(self.tg.by("4001", "reply")[-1]), "8")
        ups = lambda: [m for m in self.tg.by("4001", "reply") if "Switchboard update" in reply_text(m)]
        self.assertEqual(ups(), [])   # set up with today's router_setup: never asked to set up again
        # a Duet set up before the waker: at boot its owner is asked, once, to paste the setup link again
        os.remove(t.R.state.path("legacy_update.json")); t._legacy_update(); t._legacy_update()
        ups = ups()
        self.assertEqual(len(ups), 1); self.assertIn("#switchboard-router", reply_text(ups[0]))
        self.assertIn("```\nSet up https://cloud.test/setup.md\n```", reply_text(ups[0]))
        self.assertTrue(self.call(tok, "forward_worker_message", {"text": f"PROGRESS {U}\nthinking"}))
        self.assertEqual(self.call(tok, "forward_worker_message", {"text": f"SKIP {U}"}), self.call(tok, "skip", {"chat": str(U)}))
        self.assertIn("Nothing was sent", self.call(tok, "forward_worker_message", {"text": "REPLY -100999\nhi"}))   # a chat that never reached it
        self.assertIn("Nothing was sent", self.call(tok, "forward_worker_message", {"text": "hello"}))
        self.assertEqual(len([m for m in self.tg.by("4001", "reply") if "Switchboard update" in reply_text(m)]), 1)
        # an owner who can't get the bot's messages isn't asked again at every start; a refusal that may pass is
        self.tg.refuse, self.tg.refuse_why = {"sendRichMessage", "sendMessage"}, "Bad Request: chat not found"
        os.remove(t.R.state.path("legacy_update.json")); t._legacy_update()
        n = len(self.tg.calls); t._legacy_update(); self.assertEqual(len(self.tg.calls), n)
        self.tg.refuse_why = "Bad Request: message is too long"
        os.remove(t.R.state.path("legacy_update.json")); t._legacy_update()
        n = len(self.tg.calls); t._legacy_update(); self.assertGreater(len(self.tg.calls), n)
        self.tg.refuse = ()

    def test_the_waker_wakes_duet_once_per_batch_and_never_sees_messages(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("NOT_DUET "))   # Duet doesn't run this bot yet
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertTrue(self.call(tok, "wake_duet", {"project": "chan_D"}).startswith("CHECK_TIMEOUT"))
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "wake_duet", {"mcp_tool_timeout": "2400000"})))
        th.start(); time.sleep(0.5)
        self.dm(t, 3, "/status")   # answered in code: nothing for Duet, so no wake
        time.sleep(6); self.assertTrue(th.is_alive(), box)
        self.assertTrue(any("Claude Duet" in m["text"] for m in self.tg.by("4001", "sendMessage")[-1:]))
        self.dm(t, 1, "secret plan")
        th.join(10)
        self.assertEqual(box["out"], "WAKE " + json.dumps({"bot": "@bot4001", "project": "chan_D"}))   # remembered project
        self.assertNotIn("secret plan", box["out"])   # the waker never gets message text
        # the same batch doesn't wake Duet again while it hasn't been fetched (until REWAKE_S)
        t.wake_at = time.time()
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "wake_duet", {})))
        th.start(); time.sleep(2.5)
        self.assertTrue(th.is_alive())
        t.waker_gen += 1; th.join(5)   # (ends the wait)
        self.assertTrue(box["out"].startswith("SUPERSEDED"), box["out"])
        # Duet, woken, fetches with a short wait, and the waker counts as listening for the watchdog
        self.assertTrue(self.call(tok, "next_events", {}).startswith("CHECK_TIMEOUT"))
        got = self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 5})
        self.assertIn("secret plan", got)
        self.assertEqual(self.call(tok, "next_events", {"wait_s": 1}), "NO ACTIONS")
        t.last_poll = 0.0; t.waker_poll = time.time()
        self.assertIn("Claude Duet listening", t.status())
        # a Claude Code router takes the bot over: the waker is told to stop
        self.move_here(tok, "session_B")
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("NOT_DUET "))

    def test_the_waker_raises_its_own_timeout_and_a_short_one_is_asked_again(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        check = self.call(tok, "wake_duet", {"project": "chan_D"})
        # the step itself is in the result (a waker that read an older description does it too): Claude Code's own
        # settings, never the environment card
        self.assertTrue(check.startswith("CHECK_TIMEOUT: run Bash `python3 -c "), check)
        self.assertIn("~/.claude/settings.json", check); self.assertIn("'MCP_TOOL_TIMEOUT']='2400000'", check)
        self.assertIn('"bot": "@bot4001"', check)
        self.assertNotIn("update_environment", check)
        tools = {x["name"]: x for x in T._mcp(self.base, tok, "tools/list")["result"]["tools"]}
        waker = tools["wake_duet"]["description"]
        self.assertNotIn("update_environment", waker); self.assertIn("timed out", waker)
        # a short timeout waits WAIT_SHORT, and is asked again once RECHECK_S has passed
        with t.R.state.editing("duet_waker.json") as w: w.update(ms=60000, at=time.time())
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "wake_duet", {})))
        th.start(); time.sleep(1.5); self.assertTrue(th.is_alive()); t.waker_gen += 1; th.join(5)
        self.assertTrue(box["out"].startswith("SUPERSEDED"), box["out"])   # short, but reported just now: it waits
        with t.R.state.editing("duet_waker.json") as w: w["at"] = time.time() - 3600
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("CHECK_TIMEOUT"))
        # a waker from before this step (no "at") with a short timeout is asked at once; a long one never
        with t.R.state.editing("duet_waker.json") as w: w.pop("at", None)
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("CHECK_TIMEOUT"))
        with t.R.state.editing("duet_waker.json") as w: w.update(ms=2400000); w.pop("at", None)
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "wake_duet", {})))
        th.start(); time.sleep(1.5); self.assertTrue(th.is_alive()); t.waker_gen += 1; th.join(5)
        self.assertTrue(box["out"].startswith("SUPERSEDED"), box["out"])
        # a new waker is asked, whatever the last one had: its machine may be on the 60 s default
        self.assertTrue(self.call(tok, "wake_duet", {"project": "chan_D"}).startswith("CHECK_TIMEOUT"))

    def waiting(self, tok, name, args):
        """A tool call waiting for messages, on its own thread: join() returns (its result, when it came)."""
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, name, args), at=time.time()))
        th.start(); time.sleep(0.5)
        def join():
            th.join(15); return box["out"], box["at"]
        return join

    def test_a_polling_session_gets_a_message_at_once(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "session_A"})
        self.call(tok, "next_events", {"mcp_tool_timeout": "2400000", "wait_s": 1})
        for n, text in enumerate(("hello", "can you fix it", "milk, eggs and")):   # however it ends: no guess that more is coming
            join = self.waiting(tok, "next_events", {"wait_s": 10})
            t0 = time.time(); self.dm(t, 10 + n, text)
            out, at = join()
            self.assertIn(text, out); self.assertLess(at - t0, 0.9, text)
        # an album: each photo is an update of its own, and they come together
        join = self.waiting(tok, "next_events", {"wait_s": 10})
        self.dm(t, 20, "photo one", media_group_id="g"); time.sleep(0.4); self.dm(t, 21, "photo two", media_group_id="g")
        out, _ = join()
        self.assertIn("photo one", out); self.assertIn("photo two", out)

    def test_a_message_sent_together_with_the_first_is_answered_with_it(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "session_A"})
        self.call(tok, "next_events", {"mcp_tool_timeout": "2400000", "wait_s": 1})
        sent = lambda: [p.get("text") or p.get("rich_message") for b, m, p in self.tg.calls if b == "4001" and m in ("sendMessage", "sendRichMessage")]
        def ask(n, text):
            join = self.waiting(tok, "next_events", {"wait_s": 10}); self.dm(t, n, text); return join()[0]
        reply = lambda text, chat=U: self.call(tok, "send", {"chat": str(chat), "text": text})
        # a comment, then the message it forwards: the comment's answer isn't sent, and both come back together
        self.assertIn("what language is this?", ask(30, "what language is this?"))
        self.dm(t, 31, "Bonjour tout le monde", forward_origin={"type": "hidden_user", "sender_user_name": "Bo"})
        before = len(sent()); out = reply("English")
        self.assertTrue(out.startswith("NOT_SENT: "), out); self.assertEqual(len(sent()), before)
        self.assertLess(out.index("what language is this?"), out.index("Bonjour tout le monde"))
        self.assertEqual((out.count("ANSWER\n"), out.count(f"\nCHAT {U} ")), (1, 1), out)
        self.assertIn("sent", reply("French")); self.assertEqual(len(sent()), before + 1)
        self.assertEqual(self.call(tok, "next_events", {"wait_s": 1}), "NO ACTIONS")   # both were handed over, once
        # once per batch: the person who keeps typing still gets an answer
        ask(40, "one"); self.dm(t, 41, "two"); self.assertTrue(reply("a").startswith("NOT_SENT: "))
        self.dm(t, 42, "three"); self.assertIn("sent", reply("a and b"))
        self.assertIn("three", self.call(tok, "next_events", {"wait_s": 5})); reply("c")
        # a message that came later than that is the next batch, and only a batch's first answer is held back
        ask(50, "write a story"); t.handed["at"] -= 60; self.dm(t, 51, "how is it going?"); self.assertIn("sent", reply("Once"))
        self.assertIn("how is it going?", self.call(tok, "next_events", {"wait_s": 5}))
        self.assertIn("sent", reply("on it")); self.dm(t, 52, "ok"); self.assertIn("sent", reply("done"))
        self.assertIn('"ok"', self.call(tok, "next_events", {"wait_s": 5})); self.call(tok, "skip", {"chat": str(U)})
        # /new sent right after: the old question's answer isn't sent
        ask(60, "old question"); self.dm(t, 61, "/new"); out = reply("old answer")
        self.assertTrue(out.startswith("NOT_SENT: "), out); self.assertIn(f"NEW {U}:", out); self.assertNotIn("old question", out)

    # ------------------------------------------------------------ set up, and no waker runs
    def set_up(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        T._until(lambda: self.said("⏳ Almost there: go back to your Claude Duet chat"))
        return tok, t

    def said(self, start):
        return [m["text"] for m in self.tg.by("4001", "sendMessage") if m["text"].startswith(start)]

    def typing(self):
        return len(self.tg.by("4001", "sendChatAction") + self.tg.by("4001", "sendMessageDraft"))

    def waker_calls(self, tok, t):
        """The waker's first call: Duet is woken from now on."""
        self.assertTrue(self.call(tok, "wake_duet", {"project": "chan_D"}).startswith("CHECK_TIMEOUT"))

    def waker_stopped(self, t, ago=600):
        t.waker_poll = min(t.waker_poll, time.time() - ago); t.watch = {"since": time.time() - ago}

    def test_without_a_waker_a_dm_is_told_so_and_nothing_shows_typing(self):
        tok, t = self.set_up(); note = "⏳ Almost there: go back to your Claude Duet chat"
        self.assertIn("No card there? Tell Claude Duet: restart Switchboard", self.said(note)[0])
        n = len(self.said(note)); self.dm(t, 1, "hello")
        self.assertEqual(len(self.said(note)), n)   # the setup note came just now
        t.away_told.clear(); self.dm(t, 2, "did it work?"); self.dm(t, 3, "hm")
        self.assertEqual(len(self.said(note)), n + 1)   # told again, once for messages in a row
        t.away_told.clear(); self.dm(t, 4, "still there?"); self.assertEqual(len(self.said(note)), n + 2)
        tick = lambda: (t.R.messenger._REFRESHED.clear(), t.R.messenger.activity_tick(str(U)))   # due now, whenever the last one was
        tick(); self.assertEqual(self.typing(), 0)
        self.assertEqual(t.status(), "Claude Duet connected, ⚠️ its waker isn't running")
        # someone the owner didn't let in gets no note
        self.tg.calls.clear(); t.away_told.clear()
        T._post(f"{self.base}/tg/4001/{t.webhook_path}", json.dumps({"update_id": 300, "message": {"message_id": 9, "date": int(time.time()),
                "chat": {"id": 77, "type": "private"}, "from": {"id": 77, "first_name": "Eve"}, "text": "hey"}}).encode(),
                {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        self.assertEqual(self.said(note), [])
        # nothing was lost, and Duet, reading because the person wrote to it, is asked to offer the card again
        self.call(tok, "next_events", {})   # CHECK_TIMEOUT
        out = self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 5})
        for text in ("hello", "did it work?", "hm", "still there?"): self.assertIn(text, out)
        self.assertNotIn("NO_WAKER", out)   # said once, when there is nothing left to answer
        self.assertTrue(self.call(tok, "send", {"chat": str(U), "text": "It did"}).startswith("sent"))
        out = self.call(tok, "next_events", {"wait_s": 1})
        self.assertTrue(out.startswith("NO ACTIONS\nNO_WAKER: "), out)
        self.assertIn("SWITCHBOARD WAKER. Bot: @bot4001. Claude Duet session: <your current session id>.", out)
        # the waker runs: typing is back, also for a message that came before it, and nobody is told anything is missing
        self.dm(t, 5, "one more"); tick(); self.assertEqual(self.typing(), 0)   # nor a fresh Thinking… under the reply
        self.waker_calls(tok, t); T._until(lambda: self.said("🟢 I'm ready"))
        tick(); self.assertGreater(self.typing(), 0)
        t.away_told.clear(); self.tg.calls.clear(); self.dm(t, 6, "and this")
        self.assertGreater(self.typing(), 0); self.assertEqual(self.said("⏳"), []); self.assertIn("listening", t.status())
        self.assertIn("one more", self.call(tok, "next_events", {"wait_s": 5}))
        self.assertEqual(self.call(tok, "next_events", {"wait_s": 1}), "NO ACTIONS")

    def test_one_reply_to_several_messages_ends_typing(self):
        """Duet and every other agent answer a chat's messages in one reply. It counted as an answer to only one of them, so
        "Still working…" stayed under the reply for up to 15 minutes, with nothing left to do."""
        tok, t = self.set_up(); M = t.R.messenger
        tick = lambda: (self.tg.calls.clear(), M._REFRESHED.clear(), M.activity_tick(str(U)))
        idle = lambda: not os.path.exists(f"{t.R.config.TYP}/{U}") and M.thinking_id(U) is None
        nxt = lambda: self.call(tok, "next_events", {"wait_s": 5}); send = lambda x: self.call(tok, "send", {"chat": str(U), "text": x})
        self.dm(t, 1, "hello"); self.dm(t, 2, "anyone there?")   # before the waker runs
        self.waker_calls(tok, t); self.call(tok, "next_events", {})   # CHECK_TIMEOUT
        self.assertIn("anyone there?", self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 5}))
        self.assertFalse(idle()); tick(); self.assertGreater(self.typing(), 0)   # Duet has them now
        self.assertTrue(send("Hi! Yes, I'm here.").startswith("sent")); self.assertTrue(idle())
        # a message that comes while Duet is answering is still open after that reply, and typing goes on for it
        self.dm(t, 3, "one"); self.dm(t, 4, "two"); self.assertIn('"two"', nxt())
        t.handed["at"] -= 60; self.dm(t, 5, "three"); self.assertTrue(send("one and two").startswith("sent"))
        self.assertFalse(idle()); tick(); self.assertGreater(self.typing(), 0)
        self.assertIn('"three"', nxt()); self.assertTrue(send("three").startswith("sent")); self.assertTrue(idle())
        # so it does while a batch waits for Duet to wake
        self.dm(t, 6, "four"); self.dm(t, 7, "five"); self.assertIn('"five"', nxt()); t.handed["at"] -= 60; self.dm(t, 8, "six")
        self.assertTrue(self.call(tok, "wake_duet", {"mcp_tool_timeout": "2400000"}).startswith("WAKE "))
        self.assertTrue(send("four and five").startswith("sent")); self.assertFalse(idle())
        # and while one is just coming in (its photo is downloading): it isn't in the inbox yet
        self.assertIn('"six"', nxt()); self.assertTrue(t.all_handed(str(U)))
        with t.update_lock: self.assertFalse(t.all_handed(str(U)))
        self.assertTrue(send("six").startswith("sent")); self.assertTrue(idle())
        # an agent with a run for each message: a reply answers one of them
        t.agent = "Grok Bot"; self.assertFalse(t.all_handed(str(U)))

    def test_after_one_reply_to_two_group_messages_the_next_quotes_its_own(self):
        tok, t = self.set_up(); self.waker_calls(tok, t); self.call(tok, "next_events", {})   # CHECK_TIMEOUT
        def says(n, text):
            T._post(f"{self.base}/tg/4001/{t.webhook_path}", json.dumps({"update_id": 500 + n, "message": {"message_id": n, "date": int(time.time()),
                    "chat": {"id": -57, "type": "group", "title": "Fam"}, "from": {"id": U, "first_name": "Ann"}, "text": f"@bot4001 {text}"}}).encode(),
                    {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        def reply(text):
            self.assertTrue(self.call(tok, "send", {"chat": "-57", "text": text}).startswith("sent"))
            m = [m for m in self.tg.by("4001", "sendMessage") if m["text"] == text][-1]
            return json.loads(m.get("reply_parameters") or "{}").get("message_id")
        says(1, "tea?"); says(2, "or coffee?")
        self.assertIn("or coffee?", self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 5})); self.assertEqual(reply("Tea"), 1)
        says(3, "sugar?"); self.assertIn("sugar?", self.call(tok, "next_events", {"wait_s": 5})); self.assertEqual(reply("No sugar"), 3)

    def test_a_waker_that_stopped_is_said_so_too(self):
        tok, t = self.set_up(); self.waker_calls(tok, t)
        self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 1})
        self.waker_stopped(t); self.tg.calls.clear(); t.away_told.clear()
        self.dm(t, 1, "hello"); self.assertEqual(len(self.said("⚠️ Claude Duet's waker stopped")), 1); self.assertEqual(self.typing(), 0)
        self.dm(t, 2, "/start"); self.assertIn("Claude Duet's waker stopped", reply_text(self.tg.by("4001", "reply")[-1]))
        self.assertIn("hello", self.call(tok, "next_events", {"wait_s": 5}))
        self.assertIn("NO_WAKER", self.call(tok, "next_events", {"wait_s": 1}))
        t.watch = {"since": time.time()}; t.waker_poll = 0.0; t.away_told.clear()   # a deploy: the waker gets time to call again
        n = len(self.said("⚠️")); self.dm(t, 3, "hi"); self.assertEqual(len(self.said("⚠️")), n)
        self.assertIn("hi", self.call(tok, "next_events", {"wait_s": 5})); self.assertEqual(self.call(tok, "next_events", {"wait_s": 1}), "NO ACTIONS")

    def test_the_owner_hears_that_the_waker_never_started_once_and_no_false_back(self):
        tok, t = self.set_up(); alerts = lambda: [x[:32] for x in self.said(("⚠️", "✅", "🟢"))]
        never, stopped, back = "⚠️ Claude Duet's waker hasn't started"[:32], "⚠️ Claude Duet stopped listening"[:32], "✅ Claude Duet is back and listening again."[:32]
        silent = lambda: (setattr(t, "last_poll", 0.0), self.waker_stopped(t, 9000), t._watchdog_tick())
        silent(); silent(); self.assertEqual(alerts(), [never])
        self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 1}); t._watchdog_tick()   # Duet reads, as the person wrote to it
        silent(); self.assertEqual(alerts(), [never])   # it isn't listening: no "back", and no second alert
        self.waker_calls(tok, t); T._until(lambda: self.said("🟢 I'm ready")); t._watchdog_tick()
        self.assertEqual(alerts()[1:], [self.said("🟢")[0][:32]])   # "I'm ready", and no "back" with it
        silent(); silent(); self.assertEqual(alerts()[2:], [stopped])   # it did run: its outage is told as one
        self.assertIn("Then tap Start on the waker card", self.said("⚠️ Claude Duet stopped")[0])
        self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 1}); t._watchdog_tick(); self.assertEqual(alerts()[2:], [stopped])
        self.waker_calls(tok, t); t._watchdog_tick(); self.assertEqual(alerts()[2:], [stopped, back])

    def test_a_bot_already_told_stopped_by_the_older_server_hears_no_false_back(self):
        tok, t = self.set_up()
        with t.R.state.editing(t.R.state.ROUTER) as r: r.update(down_alerted="duet", back_pending=True)   # as that server left it
        self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 1}); t._watchdog_tick()
        self.assertEqual(self.said("✅"), [])
        self.waker_calls(tok, t); T._until(lambda: self.said("🟢 I'm ready")); t._watchdog_tick(); self.assertEqual(self.said("✅"), [])

    def test_a_duet_from_before_the_waker_is_left_as_it_was(self):
        tok, t = self.set_up()   # it loops on next_events itself: its own calls are listening
        with t.R.state.editing("cloud_ready.json") as r: r.pop("waker_pending", None)
        os.remove(t.R.state.path("legacy_update.json")); self.waker_stopped(t, 9000); self.tg.calls.clear()
        self.assertFalse(t.no_waker()); t.last_poll = time.time() - 9000; t._watchdog_tick()
        self.assertTrue(self.said("⚠️ Claude Duet stopped listening")[0].endswith("tell Claude Duet: restart Switchboard"))
        self.assertEqual(self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 1}), "NO ACTIONS")
        t._watchdog_tick(); self.assertEqual(self.said("✅"), ["✅ Claude Duet is back and listening again."])
        self.dm(t, 1, "hello"); self.assertGreater(self.typing(), 0)

    def test_joining_a_group_without_a_waker_doesnt_claim_to_be_ready(self):
        tok, t = self.set_up()
        def join(gid):
            T._post(f"{self.base}/tg/4001/{t.webhook_path}", json.dumps({"update_id": 400 - gid, "my_chat_member": {"date": int(time.time()),
                    "chat": {"id": gid, "type": "group", "title": "Fam"}, "from": {"id": U, "first_name": "Ann"},
                    "old_chat_member": {"status": "left", "user": {"id": 4001}}, "new_chat_member": {"status": "member", "user": {"id": 4001}}}}).encode(),
                    {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
            T._until(lambda: len(self.said("✅ You added me")) == (1 if gid == -55 else 2))
            return self.said("✅ You added me")[-1]
        out = join(-55); self.assertIn("tap Start on the waker card", out); self.assertNotIn("ready there", out)
        self.waker_calls(tok, t); self.assertEqual(join(-56), "✅ You added me to “Fam”. I'm ready there.")

    def test_what_arrives_before_duet_fetches_joins_the_batch(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.call(tok, "wake_duet", {"project": "chan_D"})   # CHECK_TIMEOUT
        join = self.waiting(tok, "wake_duet", {"mcp_tool_timeout": "2400000"})
        t0 = time.time(); self.dm(t, 1, "look at this")
        out, at = join()
        self.assertTrue(out.startswith("WAKE "), out); self.assertLess(at - t0, 0.9)
        self.dm(t, 2, "the red one")   # sent while Duet is still waking
        self.call(tok, "next_events", {"wait_s": 1})   # CHECK_TIMEOUT
        out = self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 5})
        self.assertLess(out.index("look at this"), out.index("the red one"))
        self.assertEqual((out.count("ANSWER\n"), out.count(f"\nCHAT {U} "), out.count("look at this")), (1, 1, 1), out)
        self.assertEqual(self.call(tok, "next_events", {"wait_s": 1}), "NO ACTIONS")   # nothing left, nothing twice
        # /new while Duet is waking: what it hadn't seen yet belongs to the conversation the person dropped
        self.dm(t, 3, "old question"); self.assertTrue(self.call(tok, "wake_duet", {}).startswith("WAKE "))
        self.dm(t, 4, "/new"); self.dm(t, 5, "fresh question")
        out = self.call(tok, "next_events", {"wait_s": 5})
        self.assertNotIn("old question", out); self.assertIn(f"NEW {U}:", out); self.assertIn("fresh question", out)
        # after a restart only the held text is left: it's handed over, and what came since is the next batch
        self.dm(t, 6, "before restart"); self.assertTrue(self.call(tok, "wake_duet", {}).startswith("WAKE "))
        t.batch = t.held = (None, None)
        self.dm(t, 7, "after restart")
        out = self.call(tok, "next_events", {"wait_s": 5})
        self.assertIn("before restart", out); self.assertNotIn("after restart", out)
        self.assertIn("after restart", self.call(tok, "next_events", {"wait_s": 5}))

    def test_a_name_its_owner_chose_stays(self):
        self.tg.names = {"4001": "Jarvis"}   # renamed in Telegram's Create Bot dialog
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertEqual(t.agent, "Claude Duet")
        self.assertEqual(self.tg.by("4001", "setMyName"), [])   # neither Claude nor Claude Duet replaced it
        self.assertEqual(len(self.tg.by("4001", "setMyProfilePhoto")), 2)   # the picture still follows the agent

    def move_here(self, tok, sid):
        """router_setup from session sid for a bot live elsewhere: the person taps Move in the manager bot."""
        out = self.call(tok, "router_setup", {"session_id": sid})
        self.assertTrue(out.startswith("CHOOSE "), out)
        req = json.loads(out[7:])["request"]
        menu = self.tg.by("1000", "sendMessage")[-1]
        tap = json.loads(menu["reply_markup"])["inline_keyboard"][0][0]
        self.assertEqual(tap["text"], "↪️ Move @bot4001 here")
        self.mgr({"update_id": 9, "callback_query": {"id": "m", "data": tap["callback_data"], "from": {"id": U}, "message": {"chat": {"id": U}, "message_id": 4}}})
        return menu, self.call(tok, "router_setup", {"session_id": sid, "request": req})

    def test_a_claude_code_router_takes_over_from_duet(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        # Duet is listening: a Claude Code session gets the bot only once the person moves it, in Telegram
        menu, out = self.move_here(tok, "session_B")
        self.assertIn("https://claude.ai/code/session_B", menu["text"])
        self.assertFalse(t.duet())
        self.assertEqual(out.splitlines()[0], "RUNNING @bot4001")
        self.assertEqual(t.R.state.route(str(U))["id"], "session_B")   # every chat is the new session's now
        self.assertEqual(self.tg.by("4001", "setMyName")[-1]["name"], "Claude")   # and the bot is Claude's again
        self.assertEqual(t.agent, "Claude")

    def test_a_second_duet_chat_gets_no_second_waker_while_the_first_ones_runs(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"}).startswith("RUNNING @bot4001"))
        t.waker_poll = time.time()   # the first chat's waker is waiting for messages
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertEqual(out, "DUET_RUNNING @bot4001")   # every Duet chat is "duet": the bot is answered in the first one
        t.waker_poll = time.time() - 600   # that waker stopped: setting up again starts over, with a new waker
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"}).startswith("RUNNING @bot4001"))

    def test_duet_chooses_its_bot_in_telegram_too(self):
        tok = self.login()
        self.call(tok, "router_setup", {"session_id": "session_A"})   # a Claude Code session runs the bot
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertTrue(out.startswith("CHOOSE "), out)
        menu = self.tg.by("1000", "sendMessage")[-1]
        self.assertTrue(menu["text"].startswith("Claude Duet needs a bot for this session:\nClaude Duet"), menu["text"])
        rows = [r[0] for r in json.loads(menu["reply_markup"])["inline_keyboard"]]
        self.assertTrue(rows[-1]["url"].endswith("?name=Claude%20Duet"), rows[-1])   # a new bot is named for Duet

    def test_a_tap_during_the_wait_sets_the_bot_up_and_a_session_that_never_waited_gets_it_too(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "session_A"})
        menus = lambda: [m for m in self.tg.by("1000", "sendMessage") if "needs a bot" in m["text"]]
        # session B: router_setup sends the menu and waits; the tap comes during that wait, so it returns RUNNING
        self.app.bots.WAIT = 10
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "router_setup", {"session_id": "session_B"})))
        th.start(); T._until(lambda: menus())
        tap = json.loads(menus()[-1]["reply_markup"])["inline_keyboard"][0][0]
        self.mgr({"update_id": 11, "callback_query": {"id": "t1", "data": tap["callback_data"], "from": {"id": U}, "message": {"chat": {"id": U}, "message_id": 5}}})
        th.join(15)
        self.assertEqual(box["out"].splitlines()[0], "RUNNING @bot4001")
        self.assertEqual(t.R.router.config_()["session_id"], "session_B")
        # the same button again: expired, and nothing moves
        self.mgr({"update_id": 12, "callback_query": {"id": "t2", "data": tap["callback_data"], "from": {"id": U}, "message": {"chat": {"id": U}, "message_id": 5}}})
        self.assertIn("expired", self.tg.by("1000", "answerCallbackQuery")[-1].get("text", ""))
        # session C's wait ends before the tap (it shows the link): its next plain router_setup picks the choice up
        self.app.bots.WAIT = 1
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_C"}).startswith("CHOOSE "))
        tap = json.loads(menus()[-1]["reply_markup"])["inline_keyboard"][0][0]
        self.mgr({"update_id": 13, "callback_query": {"id": "t3", "data": tap["callback_data"], "from": {"id": U}, "message": {"chat": {"id": U}, "message_id": 6}}})
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_C"}).splitlines()[0], "RUNNING @bot4001")
        # and that choice moves the bot once: B asking again doesn't get it back
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_B"}).startswith("CHOOSE "))

    def test_status_is_answered_at_once_even_with_no_session_listening(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "session_A"})
        self.dm(t, 1, "/status")
        sent = lambda: [str(m.get("text") or m.get("rich_message")) for m in self.tg.by("4001", "sendMessage") + self.tg.by("4001", "sendRichMessage")]
        T._until(lambda: any("claude.ai/code/session_A" in x for x in sent()))
        self.assertFalse(any("Checking who answers" in x for x in sent()))

    def test_a_router_whose_bot_moved_away_is_told_so(self):
        tok = self.login()
        self.call(tok, "router_setup", {"session_id": "session_A"})
        self.call(tok, "next_events", {})   # the first call asks for the timeout
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 20})))
        th.start(); time.sleep(0.5)
        self.move_here(tok, "session_B")
        self.call(tok, "next_events", {"wait_s": 1})   # the new session starts listening
        th.join(10)
        self.assertTrue(box["out"].startswith("MOVED "), box["out"])
        self.assertEqual(json.loads(box["out"][6:].split("\n")[0]), {"bot": "@bot4001", "session": "https://claude.ai/code/session_B"})


    def test_the_session_sets_a_group_photo_from_base64_and_answers_only_its_chats(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "session_A"})
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
        r = self.call(tok, "set_group_photo", {"chat": "-5", "png_base64": png})
        self.assertIn("hasn't written to this bot", r)   # a group that never reached the bot
        t.R.state.set_route("-5", "session_A", "Team")
        self.assertEqual(self.call(tok, "set_group_photo", {"chat": "-5", "png_base64": "data:image/png;base64," + png}), "group photo set")
        self.assertEqual(len(self.tg.by("4001", "setChatPhoto")), 1)
        self.assertIn("not a PNG or JPEG", self.call(tok, "set_group_photo", {"chat": "-5", "png_base64": base64.b64encode(b"<svg/>").decode()}))
        self.assertEqual(self.call(tok, "skip", {"chat": str(U)}), "skipped")

if __name__ == "__main__":
    unittest.main()
