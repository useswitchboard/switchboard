"""Switchboard Cloud, offline: one connector runs several bots, one per agent session. A sign-in's grant holds a set of
bots; add_bot adds one without signing in again (a new bot from a t.me/newbot link, or one of the person's own once
they confirm it in Telegram); each call names its bot, or the cloud picks it (server/hosted/account/bots.py)."""
import json, os, sys, tempfile, threading, unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402

U = 61


class TestBots(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = T.FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=signin.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        self.app = hosted_setups.load_app("cloud_app_bots"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.app.bots.WAIT = 2
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    def tap(self, uid, data): signin.tap(self.base, self.tg, uid, data)

    def create(self, bot):
        """The person creates a bot through the manager bot (from a link)."""
        signin.create_bot(self.base, self.tg, U, bot)
        T._until(lambda: bot in self.app.BOTS and self.app.BOTS[bot].username)

    def login(self):
        """A sign-in from claude.ai that creates bot 5001. Returns the app's tokens."""
        t = signin.sign_in(self.base, self.tg, U, "5001")
        T._until(lambda: "5001" in self.app.BOTS and self.app.BOTS["5001"].username)
        return t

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
        tok = self.login()["access"]
        out = self.call(tok, "add_bot", {"agent": "duet"})
        self.assertTrue(out.startswith("ADD "), out)
        self.assertEqual(self.app.AUTH.adds[json.loads(out[4:])["request"]]["bot_name"], "Claude Duet")

    def test_one_connector_runs_a_bot_per_session(self):
        app, t = self, self.login()
        tok = t["access"]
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
        self.tap(U + 1, rows[0]["callback_data"])
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_B", "request": req["request"]}).startswith("WAITING"))
        # the person creates a new bot from the menu: B runs it, A keeps its own
        self.create("5002")
        out = self.call(tok, "router_setup", {"session_id": "session_B", "request": req["request"], "bot": "@bot5001"}, sid="mcp-new")   # the choice counts
        self.assertEqual(out.split("\nENVIRONMENT ")[0], 'RUNNING @bot5002\nTITLE "Telegram Claude (@bot5002)"')
        self.assertTrue(self.call(tok, "next_events", {}, sid="mcp-new").startswith("CHECK_TIMEOUT"))   # its MCP session's calls go to that bot, unnamed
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
        req, db = json.loads(out[7:]), hosted_setups.FakeDB().attach(self.app)
        rows = [r[0] for r in json.loads(self.tg.by("1000", "sendMessage")[-1]["reply_markup"])["inline_keyboard"]]
        self.assertEqual([r["text"] for r in rows], ["↪️ Move @bot5001 here", "↪️ Move @bot5002 here", "🤖 Create a new bot"])
        self.tap(U, rows[0]["callback_data"])
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_C", "request": req["request"]}).splitlines()[0], "RUNNING @bot5001")
        self.assertTrue(db.has_all(self.app, "cloud"))
        self.assertTrue(self.tg.by("1000", "editMessageText")[-1]["text"].startswith("✅ @bot5001 now runs in that Claude session."))
        self.assertEqual(self.app.BOTS["5001"].R.router.config_()["session_id"], "session_C")
        self.assertTrue(self.call(tok, "next_events", {}).startswith("WHICH_BOT"))
        b = self.bot_lines(self.call(tok, "next_events", {"session_id": "session_B"}))   # it lists them, and which one this session runs
        self.assertEqual((b["@bot5001"]["state"], b["@bot5002"]["state"]), ("live", "this"))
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
        self.tap(U + 1, cb)
        self.assertTrue(self.call(tok, "add_bot", {"request": req["request"]}).startswith("WAITING"))
        self.tap(U, cb)
        self.assertEqual(self.call(tok, "add_bot", {"request": req["request"]}), "ADDED @bot5003")
        self.assertTrue(self.tg.by("1000", "editMessageText")[-1]["text"].startswith("✅ Claude is connected to @bot5003"))
        with open(os.path.join(self.app.CLOUD_DIR, "oauth.json")) as f: self.assertEqual(json.load(f)["agents"]["5003"], "Claude")   # for when the sign-in is over

        # a refreshed token keeps every bot of its grant
        self.assertEqual(signin.refresh(self.base, t)[0], 200)
        tok2 = t["access"]
        self.assertEqual(self.app.AUTH.grant(f"Bearer {tok2}")["bots"], ["5001", "5002", "5003"])

        # deleting one bot's data takes it out of the grant; the token keeps working for the others
        self.app.forget_bot("5003")
        self.assertEqual(self.app.AUTH.grant(f"Bearer {tok2}")["bots"], ["5001", "5002"])
        self.assertTrue(self.call(tok2, "next_events", {"bot": "@bot5001", "wait_s": 1}))

    def test_a_new_bot_needs_no_sign_in_and_only_its_creator_counts(self):
        tok = self.login()["access"]
        req = json.loads(self.call(tok, "add_bot", {})[4:])   # ADD {"link", "request"}
        # another person creating a bot at the same time doesn't land in this connector
        signin.create_bot(self.base, self.tg, U + 5, "5009")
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
        tok = self.login()["access"]; self.call(tok, "router_setup", {"session_id": "session_A"})
        with mock.patch.object(self.app.bots, "choose", return_value=None):
            for bot in ({}, {"bot": "@bot5001"}):
                out = self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True, **bot})
                self.assertEqual(out, "LIVE_ELSEWHERE " + json.dumps({"bot": "@bot5001", "session": "https://claude.ai/code/session_A"}))
        b = self.bot_lines(self.call(tok, "bots", {"session_id": "session_A"})); self.assertEqual(b["@bot5001"]["state"], "this")
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_B", "take_over": True}).startswith("CHOOSE "))   # the menu again
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_B", "bot": "@nobody"}), 'NOT_CONNECTED {"bot": "@nobody"}')   # no menu for a bot that isn't theirs

    def test_a_sessions_last_bot_is_that_sign_ins(self):
        """A call that names no bot is for the one its MCP session used last. Another sign-in with the same session id has its own."""
        tok, other = self.login()["access"], signin.sign_in(self.base, self.tg, U + 1, "5009")["access"]
        self.create("5002"); self.app.AUTH.add_to_grant(self.app.AUTH.grant(f"Bearer {tok}")["id"], "5002", "Claude")
        asked = []
        with mock.patch.object(self.app.TelegramBot, "call_tool", lambda t, *a: asked.append(t.id) or "ok"):
            self.call(tok, "react", {"bot": "@bot5002"}, sid="s"); self.call(other, "react", {}, sid="s"); self.call(tok, "react", {}, sid="s")
            self.assertTrue(self.call(tok, "react", {}, sid="new").startswith("WHICH_BOT\n"))
        self.assertEqual(asked, ["5002", "5009", "5002"])

    def test_a_bot_that_is_not_running(self):
        """It didn't start (Telegram gave no token, say): 503, so the app tries again. `bots` still lists it."""
        tok = self.login()["access"]; muse = signin.sign_in(self.base, self.tg, U + 1, "5009", "muse")["access"]
        T._until(lambda: "5009" in self.app.BOTS)
        gone = {b: self.app.BOTS.pop(b) for b in ("5001", "5009")}
        try:
            for path, body, who in (("/mcp", {"id": 1, "method": "tools/call", "params": {"name": "react"}}, tok), ("/muse/status", {}, muse)):
                with self.subTest(path):
                    code, _, out = T.http(self.base + path, body, headers={"Authorization": f"Bearer {who}"})
                    self.assertEqual((code, out), (503, b'{"error":"bot not running"}'))
            self.assertEqual(self.bot_lines(self.call(tok, "bots", {}))["5001"]["connected"], True)
        finally: self.app.BOTS.update(gone)

    def test_a_muse_that_names_no_bot_means_its_first(self):
        me = signin.sign_in(self.base, self.tg, U, "5001", "muse")["access"]
        self.create("5002"); self.app.AUTH.add_to_grant(self.app.AUTH.grant(f"Bearer {me}")["id"], "5002", "Muse")
        for named, bot in (({}, "bot5001"), ({"bot": "@bot5002"}, "bot5002")):
            out = T.http(self.base + "/muse/status", named, headers={"Authorization": f"Bearer {me}"})[2]
            self.assertIn(json.dumps({"username": bot}), json.loads(out)["out"])

    def test_grok_bot_has_no_session_to_choose_for(self):
        """router_setup is an agent session's. Grok Bot's bot answers a call of it itself, by saying it has no such tool."""
        tok = signin.sign_in(self.base, self.tg, U, "5001", "grokbot")["access"]
        T._until(lambda: "5001" in self.app.BOTS)
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "s", "request": "p_made_up"}), "error: unknown tool router_setup")
        self.assertEqual([p for p in self.tg.by("1000", "sendMessage") if "needs a bot for this session" in p["text"]], [])

    def test_a_muse_hears_why_it_gets_no_new_bot(self):
        muse = {"Authorization": "Bearer " + signin.sign_in(self.base, self.tg, U, "5001", "muse")["access"]}
        T._until(lambda: "5001" in self.app.BOTS); logs = []
        with mock.patch.object(sys.modules["server.hosted.account.oauth"], "MAX_LOGINS", 0), \
                mock.patch.object(self.app.BOTS["5001"], "log", lambda *a: logs.append(" ".join(map(str, a)))):
            code, _, out = T.http(self.base + "/muse/new-bot", {}, headers=muse)
        self.assertEqual((code, json.loads(out)), (200, {"error": "too many bots are being added right now: try again in a few minutes"}))
        self.assertIn("muse new-bot: too many bots are being added right now: try again in a few minutes", logs)
        asked = json.loads(json.loads(T.http(self.base + "/muse/new-bot", {}, headers=muse)[2])["out"][4:])["request"]
        self.assertEqual(json.loads(T.http(self.base + "/muse/new-bot", {"args": [asked]}, headers=muse)[2])["out"],
                         "WAITING " + json.dumps({"request": asked}))   # and it waits for the one it asked for


if __name__ == "__main__":
    unittest.main()
