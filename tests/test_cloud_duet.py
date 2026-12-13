"""Switchboard Cloud, offline: Claude Duet as a bot's agent. Duet can't create sessions, so router_setup with
agent "duet" turns on solo mode: next_events returns ANSWER blocks (the events per chat, with each chat's recent
conversation), and Duet replies itself with the send tool."""
import base64, hashlib, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402

U = 60


class TestDuet(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = T.FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=T.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                   RELAY_BATCH_SECS="0.2", RELAY_UNFINISHED_SECS="0.2")
        os.environ.clear(); os.environ.update(env)
        self.app = T.load_app("cloud_app_duet"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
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
        T._until(lambda: "4001" in self.app.TENANTS)
        poll = lambda: json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())
        got = {}
        T._until(lambda: got.update(poll()) or got.get("go"))
        c = parse_qs(urllib.parse.urlsplit(got["go"]).query)["code"][0]
        _, _, tok = T._post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": c, "client_id": cid,
                            "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    def call(self, tok, name, args):
        return T._mcp(self.base, tok, "tools/call", {"name": name, "arguments": args})["result"]["content"][0]["text"]

    def dm(self, t, n, text):
        u = {"update_id": 100 + n, "message": {"message_id": n, "date": int(time.time()), "chat": {"id": U, "type": "private"},
                                               "from": {"id": U, "first_name": "Ann"}, "text": text}}
        code, _, _ = T._post(f"{self.base}/tg/4001/{t.webhook_path}", json.dumps(u).encode(),
                             {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        self.assertEqual(code, 200)

    def test_duet_answers_the_owner_itself_with_history(self):
        tok = self.login(); t = self.app.TENANTS["4001"]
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
        T._until(lambda: any(m["text"].startswith("🟢 I'm ready. Claude Duet is listening") for m in self.tg.by("4001", "sendMessage")))

        self.assertTrue(self.call(tok, "next_events", {}).startswith("CHECK_TIMEOUT"))
        self.dm(t, 1, "what's 2+2?")
        first = self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 20})
        self.assertTrue(first.startswith("ANSWER\n"), first)
        self.assertNotIn("You are Claude Duet", first)   # ANSWER carries only the chats' data
        self.assertNotIn("Answer each chat", first)
        self.assertIn(f'CHAT {U} "Ann" OWNER', first); self.assertIn("what's 2+2?", first)   # OWNER: Duet answers without asking

        sent = self.call(tok, "send", {"chat": str(U), "text": "4"})
        self.assertTrue(sent.startswith("sent"), sent)
        self.assertEqual(json.loads(self.tg.by("4001", "sendRichMessage")[-1]["rich_message"])["markdown"], "4")

        self.dm(t, 2, "double it")
        second = self.call(tok, "next_events", {"wait_s": 20})
        self.assertIn('HISTORY [{"from": "Ann", "text": "what\'s 2+2?"}, {"from": "you", "text": "4"}]', second)
        self.assertIn("Claude Duet listening", t.status())

    def test_the_waker_wakes_duet_once_per_batch_and_never_sees_messages(self):
        tok = self.login(); t = self.app.TENANTS["4001"]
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
        self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True})
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("NOT_DUET "))

    def test_a_name_its_owner_chose_stays(self):
        self.tg.names = {"4001": "Jarvis"}   # renamed in Telegram's Create Bot dialog
        tok = self.login(); t = self.app.TENANTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertEqual(t.agent, "Claude Duet")
        self.assertEqual(self.tg.by("4001", "setMyName"), [])   # neither Claude nor Claude Duet replaced it
        self.assertEqual(len(self.tg.by("4001", "setMyProfilePhoto")), 2)   # the picture still follows the agent

    def test_a_claude_code_router_takes_over_from_duet(self):
        tok = self.login(); t = self.app.TENANTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        # Duet is listening: a Claude Code session asks first, and moves the bot only once the person chose to
        out = self.call(tok, "router_setup", {"session_id": "session_B"})
        self.assertTrue(out.startswith("LIVE_ELSEWHERE ") and json.loads(out[15:]) == {"bot": "@bot4001", "session": "Claude Duet"}, out)
        self.assertTrue(t.duet())
        out = self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True})
        self.assertFalse(t.duet())
        self.assertEqual(out, "RUNNING @bot4001")
        self.assertEqual(t.R.state.route(str(U))["id"], "session_B")   # every chat is the new session's now
        self.assertEqual(self.tg.by("4001", "setMyName")[-1]["name"], "Claude")   # and the bot is Claude's again
        self.assertEqual(t.agent, "Claude")

    def test_a_router_whose_bot_moved_away_is_told_so(self):
        tok = self.login()
        self.call(tok, "router_setup", {"session_id": "session_A"})
        self.call(tok, "next_events", {})   # the first call asks for the timeout
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 20})))
        th.start(); time.sleep(0.5)
        self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True})
        self.call(tok, "next_events", {"wait_s": 1})   # the new session starts listening
        th.join(10)
        self.assertTrue(box["out"].startswith("MOVED "), box["out"])
        self.assertEqual(json.loads(box["out"][6:].split("\n")[0]), {"bot": "@bot4001", "session": "https://claude.ai/code/session_B"})


    def test_a_router_from_before_moves_to_one_session(self):
        """A router set up with a worker session per chat: its next next_events starts the bot's one session (its old
        guide still runs ACTIONS), which takes the bot over; then it archives the workers and is told MOVED."""
        tok = self.login(); t = self.app.TENANTS["4001"]
        st = t.R.state
        st.write_json(st.ROUTER, {"session_id": "session_OLD"})   # as set up before
        st.set_route(str(U), "session_W1", "Ann"); st.set_route("-5", "session_W2", "Team"); st.set_route("-5:3", "session_W2", "Team / t")
        self.dm(t, 1, "hi")
        out = self.call(tok, "next_events", {})
        self.assertTrue(out.startswith('ACTIONS\n1. create_session {"title": "Telegram: @bot4001"'), out)
        self.assertIn("SWITCHBOARD BOT @bot4001\n", out)
        self.assertIn('call router_setup with "bot": "@bot4001" and "take_over": true', out)
        self.assertIn('then: archive_session {"session_id": "session_W1"}\n   then: archive_session {"session_id": "session_W2"}', out)
        self.assertIn("if it fails: tell_user", out)
        self.assertNotIn("hi", out.split("<<<")[0])   # no message text in it
        # the old router waits (the message stays for the new session) until that session takes the bot over
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "next_events", {"wait_s": 20})))
        th.start(); time.sleep(1.5)
        self.assertTrue(th.is_alive())
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_NEW", "bot": "@bot4001", "take_over": True}), "RUNNING @bot4001")
        got = self.call(tok, "next_events", {"wait_s": 5})   # (a router from before had its timeout assumed)
        th.join(10)
        self.assertTrue(box["out"].startswith("MOVED "), box["out"])
        self.assertTrue(got.startswith(f'ANSWER\nCHAT {U} "Ann" OWNER'), got); self.assertIn('"text": "hi"', got)
        self.assertEqual({e["id"] for e in st.routes().values()}, {"session_NEW"})

    def test_the_session_sets_a_group_photo_from_base64_and_answers_only_its_chats(self):
        tok = self.login(); t = self.app.TENANTS["4001"]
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
