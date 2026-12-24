"""Switchboard Cloud, offline: one connector runs several bots, one per agent session. A sign-in's grant holds a set of
bots; add_bot adds one without signing in again (a new bot from a t.me/newbot link, or one of the person's own once
they confirm it in Telegram); each call names its bot, or the cloud picks it (server/account/bots.py)."""
import base64, hashlib, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402

U = 61


class TestBots(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = T.FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=T.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        self.app = T.load_app("cloud_app_bots"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.app.bots.WAIT = 2
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    def mgr(self, u):
        T._post(f"{self.base}/tg-manager/{self.app.AUTH.mhook}", json.dumps(u).encode(),
                {"X-Telegram-Bot-Api-Secret-Token": self.app.AUTH.mhook_header, "Content-Type": "application/json"})

    def create(self, bot):
        """The person creates a bot through the manager bot (from a link)."""
        self.mgr({"update_id": 3, "managed_bot": {"user": {"id": U}, "bot": {"id": int(bot), "username": f"bot{bot}"}}})
        T._until(lambda: bot in self.app.BOTS and self.app.BOTS[bot].username)

    def login(self):
        """A sign-in from claude.ai that creates bot 5001. Returns the token response."""
        base = self.base
        _, _, reg = T._post(f"{base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]; v = secrets.token_urlsafe(40)
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.mgr({"update_id": 1, "message": {"chat": {"id": U, "type": "private"}, "from": {"id": U}, "text": f"/start login_{nonce}"}})
        self.create("5001")
        poll = lambda: json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())
        got = {}
        T._until(lambda: got.update(poll()) or got.get("go"))
        c = parse_qs(urllib.parse.urlsplit(got["go"]).query)["code"][0]
        _, _, tok = T._post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": c, "client_id": cid,
                            "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return dict(json.loads(tok), client_id=cid)

    def call(self, tok, name, args, sid=None):
        h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        if sid: h["Mcp-Session-Id"] = sid
        code, _, body = T._post(f"{self.base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                                "params": {"name": name, "arguments": args}}).encode(), h)
        self.assertEqual(code, 200, body)
        text = body.decode()
        msg = json.loads(text) if text.startswith("{") else json.loads([l for l in text.splitlines() if l.startswith("data: ")][-1][6:])
        return msg["result"]["content"][0]["text"]

    def bot_lines(self, out):
        return {json.loads(l[4:])["bot"]: json.loads(l[4:]) for l in out.splitlines() if l.startswith("BOT ")}

    def test_claude_duets_new_bot_is_named_for_it(self):
        tok = self.login()["access_token"]
        out = self.call(tok, "add_bot", {"agent": "duet"})
        self.assertTrue(out.startswith("ADD "), out)
        self.assertEqual(self.app.AUTH.adds[json.loads(out[4:])["request"]]["bot_name"], "Claude Duet")

    def test_one_connector_runs_a_bot_per_session(self):
        app, t = self, self.login()
        tok = t["access_token"]
        tools = {x["name"]: x for x in T._mcp(self.base, tok, "tools/list")["result"]["tools"]}
        self.assertIn("bots", tools); self.assertIn("add_bot", tools)
        self.assertIn("Bots: one bot is one agent", tools["bots"]["description"])   # the guide travels in the description
        self.assertIn("bot", tools["send"]["inputSchema"]["properties"])                # every bot's tool can name its bot
        self.assertNotIn("bot", tools["add_bot"]["inputSchema"].get("required", []))

        # session A runs the sign-in's bot
        out = self.call(tok, "router_setup", {"session_id": "session_A"})
        self.assertEqual(out.split("\nENVIRONMENT ")[0], 'RUNNING @bot5001\nTITLE "Telegram Claude (@bot5001)"')
        b = self.bot_lines(self.call(tok, "bots", {"session_id": "session_A"}))
        self.assertEqual(b["@bot5001"], {"bot": "@bot5001", "state": "this", "session": "https://claude.ai/code/session_A", "connected": True})
        # setup pasted again in the same session
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_A"}).splitlines()[0], "ALREADY_RUNNING @bot5001")

        # session B, same connector: the bot is live in A, so the person chooses in Telegram, never the agent
        out = self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True})   # take_over alone moves nothing
        self.assertTrue(out.startswith("CHOOSE "), out)
        req = json.loads(out[7:]); self.assertEqual(req["link"], f"https://t.me/bot1000?start=pick_{req['request']}")
        menu = self.tg.by("1000", "sendMessage")[-1]
        self.assertIn("needs a bot for this session:\nhttps://claude.ai/code/session_B", menu["text"])
        rows = [r[0] for r in json.loads(menu["reply_markup"])["inline_keyboard"]]
        self.assertEqual([r["text"] for r in rows], ["↪️ Move @bot5001 here", "🤖 Create a new bot"])
        self.assertTrue(rows[1]["url"].startswith("https://t.me/newbot/") and rows[1]["url"].endswith("?name=Claude"))
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_B", "request": req["request"]}),
                         "WAITING " + json.dumps({"request": req["request"]}))
        # someone else's tap does nothing
        self.mgr({"update_id": 5, "callback_query": {"id": "z", "data": rows[0]["callback_data"], "from": {"id": U + 1}, "message": {"chat": {"id": U + 1}, "message_id": 1}}})
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_B", "request": req["request"]}).startswith("WAITING"))
        # the person creates a new bot from the menu: B runs it, A keeps its own
        self.create("5002")
        out = self.call(tok, "router_setup", {"session_id": "session_B", "request": req["request"]})
        self.assertEqual(out.split("\nENVIRONMENT ")[0], 'RUNNING @bot5002\nTITLE "Telegram Claude (@bot5002)"')
        self.assertEqual(self.app.BOTS["5002"].agent, "Claude")   # it answers to Claude, as a sign-in's bot would
        self.assertEqual(self.app.AUTH.grant(f"Bearer {tok}")["bots"], ["5001", "5002"])
        self.assertEqual(self.app.BOTS["5001"].R.router.config_()["session_id"], "session_A")
        # the same request again (a wait cut after the tap, say) just finds the bot running here
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_B", "request": req["request"]}).splitlines()[0], "ALREADY_RUNNING @bot5002")
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_B", "request": "p_nope"}), "EXPIRED")

        # each session's router_setup finds its own bot (after compaction, say)
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_A"}).splitlines()[0], "ALREADY_RUNNING @bot5001")
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_B"}).splitlines()[0], "ALREADY_RUNNING @bot5002")
        # session C: both bots are live, so both can be moved; the person moves @bot5001 there
        out = self.call(tok, "router_setup", {"session_id": "session_C"})
        req = json.loads(out[7:])
        rows = [r[0] for r in json.loads(self.tg.by("1000", "sendMessage")[-1]["reply_markup"])["inline_keyboard"]]
        self.assertEqual([r["text"] for r in rows], ["↪️ Move @bot5001 here", "↪️ Move @bot5002 here", "🤖 Create a new bot"])
        self.mgr({"update_id": 6, "callback_query": {"id": "w", "data": rows[0]["callback_data"], "from": {"id": U}, "message": {"chat": {"id": U}, "message_id": 3}}})
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_C", "request": req["request"]}).splitlines()[0], "RUNNING @bot5001")
        self.assertTrue(self.tg.by("1000", "editMessageText")[-1]["text"].startswith("✅ @bot5001 now runs in that Claude session."))
        self.assertEqual(self.app.BOTS["5001"].R.router.config_()["session_id"], "session_C")
        self.assertTrue(self.call(tok, "next_events", {}).startswith("WHICH_BOT"))
        self.assertTrue(self.call(tok, "next_events", {"bot": "@bot5002"}).startswith("CHECK_TIMEOUT"))
        self.assertTrue(self.call(tok, "next_events", {"bot": "bot5001"}).startswith("CHECK_TIMEOUT"))   # "@" optional
        # an MCP session that named its bot keeps it for calls that don't
        self.call(tok, "next_events", {"bot": "@bot5002", "mcp_tool_timeout": "0", "wait_s": 1}, sid="mcp-B")
        self.assertIn(self.call(tok, "next_events", {"wait_s": 1}, sid="mcp-B"), ("NO ACTIONS", "CHECK_TIMEOUT"))
        self.assertEqual(self.app.BOTS["5002"].last_poll > 0, True)

        # a bot of theirs this connector can't use yet: listed, but needs their confirmation in Telegram
        self.create("5003")
        self.assertEqual(self.call(tok, "next_events", {"bot": "@bot5003"}), 'NOT_CONNECTED {"bot": "@bot5003"}')
        b = self.bot_lines(self.call(tok, "bots", {}))
        self.assertEqual((b["@bot5003"]["state"], b["@bot5003"]["connected"]), ("free", False))
        out = self.call(tok, "add_bot", {"bot": "@bot5003"})
        req = json.loads(out[len("CONFIRM "):]); self.assertEqual(req["bot"], "@bot5003")
        ask = self.tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Connect @bot5003 to the Claude app at claude.ai?"), ask["text"])
        cb = json.loads(ask["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        # someone else's tap does nothing
        self.mgr({"update_id": 7, "callback_query": {"id": "x", "data": cb, "from": {"id": U + 1}, "message": {"chat": {"id": U + 1}, "message_id": 1}}})
        self.assertTrue(self.call(tok, "add_bot", {"request": req["request"]}).startswith("WAITING"))
        self.mgr({"update_id": 8, "callback_query": {"id": "y", "data": cb, "from": {"id": U}, "message": {"chat": {"id": U}, "message_id": 2}}})
        self.assertEqual(self.call(tok, "add_bot", {"request": req["request"]}), "ADDED @bot5003")
        self.assertTrue(self.tg.by("1000", "editMessageText")[-1]["text"].startswith("✅ Claude is connected to @bot5003"))

        # a refreshed token keeps every bot of its grant
        _, _, r = T._post(f"{self.base}/token", urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": t["refresh_token"],
                          "client_id": t["client_id"]}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        tok2 = json.loads(r)["access_token"]
        self.assertEqual(self.app.AUTH.grant(f"Bearer {tok2}")["bots"], ["5001", "5002", "5003"])

        # deleting one bot's data takes it out of the grant; the token keeps working for the others
        self.app.forget_bot("5003")
        self.assertEqual(self.app.AUTH.grant(f"Bearer {tok2}")["bots"], ["5001", "5002"])
        self.assertTrue(self.call(tok2, "next_events", {"bot": "@bot5001", "wait_s": 1}))

    def test_a_new_bot_needs_no_sign_in_and_only_its_creator_counts(self):
        tok = self.login()["access_token"]
        req = json.loads(self.call(tok, "add_bot", {})[4:])   # ADD {"link", "request"}
        # another person creating a bot at the same time doesn't land in this connector
        self.mgr({"update_id": 4, "managed_bot": {"user": {"id": U + 5}, "bot": {"id": 5009, "username": "bot5009"}}})
        T._until(lambda: "5009" in self.app.BOTS)
        self.assertTrue(self.call(tok, "add_bot", {"request": req["request"]}).startswith("WAITING"))
        self.assertNotIn("5009", self.app.AUTH.grant(f"Bearer {tok}")["bots"])
        # a request id from another grant is unknown here
        self.assertEqual(self.call(tok, "add_bot", {"request": "r_nope"}), "EXPIRED")
        # someone else's bot can't be added
        out = self.call(tok, "add_bot", {"bot": "@bot5009"})
        self.assertIn("isn't one of your bots", out)

    def test_a_live_bot_moves_only_after_a_tap(self):
        """Also when the menu in Telegram can't be shown: the agent hears that the bot is live elsewhere, and it stays there."""
        tok = self.login()["access_token"]; self.call(tok, "router_setup", {"session_id": "session_A"})
        with mock.patch.object(self.app.bots, "choose", return_value=None):
            for bot in ({}, {"bot": "@bot5001"}):
                out = self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True, **bot})
                self.assertEqual(out, "LIVE_ELSEWHERE " + json.dumps({"bot": "@bot5001", "session": "https://claude.ai/code/session_A"}))
        b = self.bot_lines(self.call(tok, "bots", {"session_id": "session_A"})); self.assertEqual(b["@bot5001"]["state"], "this")
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True}).startswith("CHOOSE "))   # the menu again


if __name__ == "__main__":
    unittest.main()
