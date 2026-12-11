"""Switchboard Cloud with Grok Bot, offline: a bot created through the manager bot, Grok Bot's connector signing in
(it registers Cursor's OAuth callback), the server-issued routine keys, and signed wakes to fake routine webhooks.
Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, hmac, importlib.util, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _mcp, _post, load_app  # noqa: E402

GROK_CB = "https://www.cursor.com/agents/mcp/oauth/callback"


class Routine(ThreadingHTTPServer):
    """A fake Grok Bot routine webhook: records (Authorization, raw body)."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _RoutineH); self.posts = []; self.status = 200
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @property
    def url(self): return f"http://127.0.0.1:{self.server_address[1]}/automations/webhook/x"


class _RoutineH(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.posts.append((self.headers.get("Authorization"), body))
        self.send_response(self.server.status); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")


def signed_ok(auth, body, key):
    parts = dict(p.split("=", 1) for p in auth.split(","))
    want = hmac.new(key.encode(), parts["t"].encode() + b"." + body, hashlib.sha256).hexdigest()
    return abs(time.time() - int(parts["t"])) < 60 and hmac.compare_digest(parts["v1"], want)


def call(base, tok, tool, **args):
    r = _mcp(base, tok, "tools/call", {"name": tool, "arguments": args})["result"]
    return r["content"][0]["text"], r.get("isError", False)


def wait_for(pred, what):
    for _ in range(100):
        if pred(): return
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


class TestCloudGrokBot(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_grokbot_end_to_end(self):
        tg, router, chat_hook = FakeTG(), Routine(), Routine()
        d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", RELAY_DIRECT_ALLOW_HTTP="1")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_grok_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}

        # Ann (52) creates a bot through the manager bot
        upd = {"update_id": 1, "managed_bot": {"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}}}
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(upd).encode(), mh)
        wait_for(lambda: "3001" in app.TENANTS and app.TENANTS["3001"].username, "the tenant")
        t = app.TENANTS["3001"]
        hook_hdr = {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"}

        def to_bot(u): return _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(u).encode(), hook_hdr)[0]

        # Grok Bot's connector signs in: it registers Cursor's callback (and a localhost one, which is dropped)
        code, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [GROK_CB, "http://localhost:8787/callback"],
                                                              "client_name": "Cursor"}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": GROK_CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        self.assertIn("Connect Grok Bot to your Switchboard bot", page)
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps({"update_id": 2, "message": {"chat": {"id": 52, "type": "private"},
              "from": {"id": 52}, "text": f"/start login_{nonce}"}}).encode(), mh)
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Connect Grok Bot to your bot"))
        kb = json.loads(ask["reply_markup"])["inline_keyboard"]
        self.assertEqual(kb[0][0]["text"], "✅ Use @bot3001"); self.assertEqual(kb[1][0]["text"], "🤖 Create a new bot instead")   # their bot, not connected to anything yet
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps({"update_id": 3, "callback_query": {"id": "c", "data": kb[0][0]["callback_data"],
              "from": {"id": 52}, "message": {"chat": {"id": 52}, "message_id": 3}}}).encode(), mh)
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps({"update_id": 4, "callback_query": {"id": "c", "data": "go:" + kb[0][0]["callback_data"][3:],
              "from": {"id": 52}, "message": {"chat": {"id": 52}, "message_id": 3}}}).encode(), mh)   # confirmed
        go = json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        self.assertTrue(go.startswith(GROK_CB))
        code = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
        st, _, tok = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                                                                   "redirect_uri": GROK_CB, "code_verifier": v}).encode(),
                           {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200, tok)
        toks = json.loads(tok)
        self.assertEqual(app.AUTH.platform(f"Bearer {toks['access_token']}"), "grokbot")
        # approving names the bot GrokBot with Grok Bot's own mark, uploaded as it is (not a generated picture)
        for _ in range(100):
            if tg.by("3001", "setMyName") and tg.by("3001", "setMyProfilePhoto"): break
            time.sleep(0.1)
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "GrokBot")
        self.assertEqual(len(tg.by("3001", "setMyProfilePhoto")), 1)
        # a refreshed token is still Grok Bot's
        st, _, ref = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": toks["refresh_token"],
                                                                   "client_id": cid}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200, ref)
        tok = json.loads(ref)["access_token"]
        self.assertEqual(app.AUTH.platform(f"Bearer {tok}"), "grokbot")

        # Grok Bot sees the Grok instructions and tools, not Claude's router
        init = _mcp(base, tok, "initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
        self.assertIn("Grok Bot", init); self.assertNotIn("ROUTER:", init)
        tools = _mcp(base, tok, "tools/list")["result"]["tools"]; names = {x["name"] for x in tools}
        self.assertTrue(all(x.get("title") and "readOnlyHint" in x["annotations"] for x in tools))
        self.assertTrue({"send", "progress", "webhook_key", "set_router_webhook", "set_direct_webhook", "prompt"} <= names)
        self.assertFalse(names & {"next_events", "router_setup", "forward_worker_message", "start_polling"})
        self.assertTrue(call(base, tok, "next_events")[1])   # not a Grok Bot tool
        setup = call(base, tok, "prompt", name="setup")[0]
        self.assertIn("@bot3001", setup); self.assertIn("set_router_webhook", setup); self.assertNotIn("cli.py", setup)
        self.assertNotIn("{{", call(base, tok, "prompt", name="routine")[0])

        # the router routine: the server issues the key, the Bot sends back only the URL
        self.assertTrue(call(base, tok, "set_router_webhook", url=router.url)[1])   # no key issued yet
        out = call(base, tok, "webhook_key")[0]
        key = out.split()[1]; self.assertTrue(key.startswith("sbk_"))
        self.assertIn('"Authorization" header', out)   # named, so no Bot picks its own header
        self.assertTrue(call(base, tok, "set_router_webhook", url="https://evil.example/hook")[1])
        self.assertTrue(call(base, tok, "set_router_webhook", url="http://localhost/hook")[1])
        self.assertEqual(call(base, tok, "set_router_webhook", url=router.url), ("ok: Telegram events now wake that routine", False))
        ready = [m for m in tg.by("3001", "sendMessage") if m["text"] == "🟢 I'm ready. Grok Bot is listening: say hi!"]
        self.assertEqual(len(ready), 1)
        self.assertNotIn(key, json.dumps(_mcp(base, tok, "tools/list")))

        # Ann created the bot, so it's hers before she writes (no claim step to spend her first DM on). /start gets the
        # help text (handled in code, no wake); "hello" wakes the router, signed
        self.assertEqual(t.owner(), "52")
        self.assertFalse(any("You're now this bot's owner" in json.dumps(m) for m in tg.by("3001", "sendRichMessage")))
        dm = {"update_id": 5, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                          "from": {"id": 52, "first_name": "Ann"}, "text": "/start"}}
        self.assertEqual(to_bot(dm), 200); self.assertEqual(t.owner(), "52"); self.assertEqual(router.posts, [])
        self.assertEqual(to_bot(dict(dm, update_id=6, message=dict(dm["message"], message_id=2, text="hello"))), 200)
        wait_for(lambda: router.posts, "the router wake")
        auth, body = router.posts[0]
        self.assertFalse(auth.startswith("Bearer")); self.assertTrue(signed_ok(auth, body, key))
        b = json.loads(body)
        self.assertEqual(b["route"], {"kind": "owner_dm"}); self.assertEqual(b["event"]["text"], "hello")

        # a group's handoff names the connector tool for its direct route
        P = t.grok.P
        ev = {"chat_id": "-1009", "group": "Team", "from": "Ann", "text": "hi", "message_id": 7, "bot_title": ""}
        handoff = P.route_for(ev)["handoff"]
        self.assertIn('register: Switchboard set_direct_webhook {"chat_id": "-1009", "url": "<WEBHOOK_URL>", "bot_name": "Telegram: Team"', handoff)
        self.assertNotIn("cli.py", handoff)

        # the chat Bot gets its own key; the parent registers the URL; the group's events then go straight there
        self.assertTrue(call(base, tok, "set_direct_webhook", chat_id="-1009", url=chat_hook.url, bot_name="Telegram: Team")[1])
        ckey = call(base, tok, "webhook_key", chat_id="-1009")[0].split()[1]
        self.assertNotEqual(ckey, key)
        self.assertEqual(call(base, tok, "set_chat_bot", chat_id="-1009", bot_id="bot_abc", bot_name="Telegram: Team"), ("ok", False))
        self.assertEqual(call(base, tok, "set_direct_webhook", chat_id="-1009", url=chat_hook.url, bot_name="Telegram: Team",
                              notify="-1009"), ("ok", False))
        self.assertIn("Direct connection ready", tg.by("3001", "sendRichMessage")[-1]["rich_message"])
        self.assertEqual(P.target(ev), (chat_hook.url, ckey))
        self.assertEqual(call(base, tok, "chats")[0], "-1009\tTelegram: Team\tbot_abc\tdirect")
        P.deliver(ev, {"update_id": 9})
        auth, body = chat_hook.posts[-1]
        self.assertTrue(signed_ok(auth, body, ckey)); self.assertEqual(json.loads(body)["event"]["text"], "hi")

        # the routine refuses our signature (a Bot set it up with another header): the route is dropped, the group
        # is told, and the router gets a handoff that registers the webhook again
        chat_hook.status = 401; n_direct, n_router = len(chat_hook.posts), len(router.posts)
        P.deliver(dict(ev, text="still there?", message_id=8), {"update_id": 10})
        self.assertEqual(len(chat_hook.posts), n_direct + 1)   # one try: a 401 is never retried
        self.assertEqual(len(router.posts), n_router + 1)
        route = json.loads(router.posts[-1][1])["route"]
        self.assertEqual(route["direct"], "missing"); self.assertIn("register: Switchboard set_direct_webhook", route["handoff"])
        self.assertEqual(P.target(ev), (router.url, key))
        sent = [json.loads(m["rich_message"])["markdown"] for m in tg.by("3001", "sendRichMessage") if m["chat_id"] == "-1009"]
        self.assertTrue(sent[-1].startswith('⚙️ Lost my direct connection to "Telegram: Team". Reconnecting'), sent)
        # re-registering with a fresh key puts the group back on its direct route
        chat_hook.status = 200
        ckey2 = call(base, tok, "webhook_key", chat_id="-1009")[0].split()[1]
        self.assertEqual(call(base, tok, "set_direct_webhook", chat_id="-1009", url=chat_hook.url, bot_name="Telegram: Team"), ("ok", False))
        self.assertEqual(P.target(ev), (chat_hook.url, ckey2))

        # added to a new group: its setup starts at once (a handoff ending in SETUP, no event to pass on), quietly
        n_router, n_rich = len(router.posts), len(tg.by("3001", "sendRichMessage"))
        self.assertTrue(P.deliver({"group_added": "-2002", "group": "Ops", "added_by": "Ann"}, {"update_id": 11}))
        self.assertEqual(len(router.posts), n_router + 1)
        auth, body = router.posts[-1]; route = json.loads(body)["route"]
        self.assertTrue(signed_ok(auth, body, key))
        self.assertEqual((route["kind"], route["key"], route["bot_name"], route["direct"]), ("handoff", "-2002", "Telegram: Ops", "missing"))
        self.assertTrue(route["handoff"].endswith("\nSETUP")); self.assertIn("register: Switchboard set_direct_webhook", route["handoff"])
        self.assertEqual(len(tg.by("3001", "sendRichMessage")), n_rich)   # the relay's welcome is enough
        # a group that already has its direct route (added back after a migration, say) isn't set up again
        self.assertTrue(P.deliver({"group_added": "-1009", "group": "Team", "added_by": "Ann"}, {"update_id": 12}))
        self.assertEqual(len(router.posts), n_router + 1)
        # a router that's down only logs: the join is still handled (no Telegram retry, no second welcome)
        router.status = 400
        self.assertTrue(P.deliver({"group_added": "-2003", "group": "Dev", "added_by": "Ann"}, {"update_id": 13}))
        router.status = 200

        # after a restart, a tenant with a router webhook pushes to Grok Bot again
        t.R.events.set_emit(None)
        t.grok.start()
        self.assertIs(t.R.events.EMIT_SINK, P.deliver)
        srv.shutdown(); tg.shutdown(); router.shutdown(); chat_hook.shutdown()


if __name__ == "__main__":
    unittest.main()
