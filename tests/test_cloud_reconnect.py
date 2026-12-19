"""Switchboard Cloud, offline: a bot that already worked with Claude, reconnected through a new sign-in that picks it
(the connector was removed and added again, the old router is gone), then a new router session. Also the watchdog
around it: a new router isn't reported down before its first poll, and a restart isn't reported as "back"."""
import base64, hashlib, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402

U = 50


class TestReconnect(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = T.FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=T.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        self.app = T.load_app("cloud_app_reconnect"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.n = 100

    def tearDown(self):
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    # ------------------------------------------------------------ helpers
    def mgr(self, u):
        T._post(f"{self.base}/tg-manager/{self.app.AUTH.mhook}", json.dumps(u).encode(),
                {"X-Telegram-Bot-Api-Secret-Token": self.app.AUTH.mhook_header, "Content-Type": "application/json"})

    def login(self, pick=None):
        """A Claude sign-in: a new bot (3001) is created, or `pick` is tapped. Returns the access token."""
        base = self.base
        _, _, reg = T._post(f"{base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]; v = secrets.token_urlsafe(40)
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.mgr({"update_id": 1, "message": {"chat": {"id": U, "type": "private"}, "from": {"id": U}, "text": f"/start login_{nonce}"}})
        if pick:
            for verb in ("ok", "go"):   # pick the bot, then confirm
                self.mgr({"update_id": 2, "callback_query": {"id": "c", "data": f"{verb}:{nonce}:{pick}", "from": {"id": U},
                                                             "message": {"chat": {"id": U}, "message_id": 9}}})
        else:
            self.mgr({"update_id": 3, "managed_bot": {"user": {"id": U}, "bot": {"id": 3001, "username": "bot3001"}}})
            T._until(lambda: "3001" in self.app.BOTS)
        poll = lambda: json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())
        got = {}
        T._until(lambda: got.update(poll()) or got.get("go"))   # the page gets its redirect once
        c = parse_qs(urllib.parse.urlsplit(got["go"]).query)["code"][0]
        _, _, tok = T._post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": c, "client_id": cid,
                            "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    def call(self, tok, name, **a):
        return T._mcp(self.base, tok, "tools/call", {"name": name, "arguments": a})["result"]["content"][0]["text"]

    def dm(self, text):
        t = self.app.BOTS["3001"]; self.n += 1
        T._post(f"{self.base}/tg/3001/{t.webhook_path}", json.dumps({"update_id": self.n, "message": {
            "message_id": self.n, "date": int(time.time()), "chat": {"id": U, "type": "private"},
            "from": {"id": U, "first_name": "Ann"}, "text": text}}).encode(),
            {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})

    def bot_says(self):
        return [p["text"] for p in self.tg.by("3001", "sendMessage") if p["chat_id"] == str(U)]

    def set_up_day_one(self):
        """A new bot and its session (session_A), chatting; then the session dies."""
        tok = self.login(); self.dm("/start")
        self.call(tok, "router_setup", session_id="session_A")
        self.dm("hello")
        self.assertIn("ANSWER", self.call(tok, "next_events", wait_s=2, mcp_tool_timeout="2400000"))
        t = self.app.BOTS["3001"]
        self.assertEqual(self.bot_says().count("🟢 I'm ready. Claude is listening: say hi!"), 1)
        return t

    # ------------------------------------------------------------ tests
    def test_reconnect_existing_bot(self):
        t = self.set_up_day_one()
        t.last_poll = time.time() - 3600   # the old router is gone (its connector was removed)

        # a new sign-in picks the bot: the manager says where the setup goes on
        tok = self.login(pick="3001")
        edit = self.tg.by("1000", "editMessageText")[-1]["text"]
        self.assertTrue(edit.startswith("✅ Claude is connected to @bot3001.\n\nGo back to Claude to finish"), edit)
        T._until(lambda: t.reconnecting())

        # the old router isn't reported down while a new one is on its way
        t._watchdog_tick()
        self.assertFalse(any(m.startswith("⚠️") for m in self.bot_says()))

        # DMs meanwhile: taken (not lost), and the chat is told once what's going on
        before = len(self.bot_says())
        self.dm("are you there?"); self.dm("hi again")
        said = self.bot_says()[before:]
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].startswith("⏳ Reconnecting Claude to me."), said)

        # the new router: setup says "I'm ready" again (to the chat that wrote, once), no down/back pair, and the
        # messages from the gap reach it
        self.call(tok, "router_setup", session_id="session_B")
        self.assertFalse(t.reconnecting())
        said = self.bot_says()[before:]
        self.assertEqual(said[-1], "🟢 I'm ready. Claude is listening: say hi!")
        self.assertEqual(said.count(said[-1]), 1, said)
        t._watchdog_tick()   # straight after setup, before its first poll: not "down"
        out = self.call(tok, "next_events", wait_s=2, mcp_tool_timeout="2400000")
        self.assertIn("are you there?", out); self.assertIn("hi again", out)
        t._watchdog_tick()
        self.assertFalse(any(m.startswith(("⚠️", "✅ Your Claude")) for m in self.bot_says()), self.bot_says())

        # and the new router is watched as usual
        t.last_poll = time.time() - 3600; t._watchdog_tick()
        self.assertIn("https://claude.ai/code/session_B", self.bot_says()[-1])

    def test_new_router_session_not_alerted_before_its_first_poll(self):
        """Without a reconnect too (say, the old session was archived and a new one set up with the same token)."""
        t = self.set_up_day_one()
        tok = self.login(pick="3001")
        T._until(lambda: t.reconnecting())
        with t.R.state.editing("cloud_ready.json") as r: r.pop("reconnecting", None)   # as before this fix
        t.last_poll = time.time() - 3600
        self.call(tok, "router_setup", session_id="session_C")
        t._watchdog_tick()
        self.assertFalse(any(m.startswith("⚠️") for m in self.bot_says()), self.bot_says())

    def test_restart_is_not_back(self):
        t = self.set_up_day_one()
        t.last_poll = time.time() - 3600; t._watchdog_tick()
        self.assertTrue(self.bot_says()[-1].startswith("⚠️"))
        t.last_poll = 0.0; t.watch = {"since": time.time()}   # a deploy: nothing has polled this server yet
        t._watchdog_tick()
        self.assertFalse(self.bot_says()[-1].startswith("✅"), self.bot_says()[-1])
        t.last_poll = time.time(); t._watchdog_tick()           # the router really polls
        self.assertEqual(self.bot_says()[-1], "✅ Your Claude agent is back and listening again.")

    def test_each_outage_is_told(self):
        """Once per outage, not once per session: back, then down again, the owner hears it again."""
        t = self.set_up_day_one()
        def alerts(): return ["down" if m.startswith("⚠️") else "back" for m in self.bot_says() if m.startswith(("⚠️", "✅"))]
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down"])   # one outage: told once
        t.last_poll = time.time(); t._watchdog_tick()
        self.assertEqual(alerts()[-1], "back")
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(alerts(), ["down", "back", "down"])   # the same session down again: told again

    def test_failed_alert_is_not_retried(self):
        t = self.set_up_day_one()
        tries = []
        def fail(text): tries.append(text); raise RuntimeError("WhatsApp 400: Invalid or missing Authorization Bearer token")
        t._owner_alert = fail
        t.last_poll = time.time() - 3600
        t._watchdog_tick(); t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(len(tries), 1)


if __name__ == "__main__":
    unittest.main()
