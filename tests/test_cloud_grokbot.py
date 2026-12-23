"""Switchboard Cloud with Grok Bot, offline: a bot created through the manager bot, Grok Bot's connector signing in
(it registers Cursor's OAuth callback), the server-issued routine keys, and signed wakes to fake routine webhooks.
Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, hmac, importlib.util, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _mcp, _post, load_app, reply_text  # noqa: E402

GROK_CB = "https://www.cursor.com/agents/mcp/oauth/callback"


def _rgba_png(w, h, rows):
    import struct, zlib
    raw = b"".join(b"\x00" + bytes(c for p in r for c in p) for r in rows)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


PNG = _rgba_png(2, 1, [[(0, 0, 0, 0), (255, 160, 0, 255)]])   # a transparent pixel and an orange one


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
        tg, router = FakeTG(), Routine()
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
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the tenant")
        t = app.BOTS["3001"]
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
        self.assertIn("Plug the cord into <b>Telegram</b> to connect Grok Bot.", page)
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
        self.assertTrue(all(x.get("title") and all(h in x["annotations"] for h in ("readOnlyHint", "destructiveHint", "openWorldHint")) for x in tools))
        self.assertEqual(names, {"send", "progress", "skip", "claim", "edit", "react", "fetch_image", "fetch_file",
                                 "set_group_description", "prompt", "webhook_key", "set_router_webhook", "identity", "bots", "add_bot",
                                 "automation", "wait_for_more"})   # the last two: Grok Build, on this same connector
        self.assertTrue(all("bot" in x["inputSchema"]["properties"] for x in tools if x["name"] not in ("bots", "add_bot")))
        # setup starts by picking this Bot's bot: the connector's one bot, free (no routine answers it yet)
        self.assertEqual(call(base, tok, "bots")[0], 'BOT {"bot": "@bot3001", "state": "free", "session": "Grok Bot", "connected": true}')
        self.assertTrue(call(base, tok, "next_events")[1])   # not a Grok Bot tool
        setup = call(base, tok, "prompt", name="setup")[0]
        self.assertIn("Switchboard bots", setup); self.assertIn("add_bot", setup); self.assertIn("set_router_webhook", setup); self.assertNotIn("cli.py", setup)
        routine = call(base, tok, "prompt", name="routine")[0]
        another = next(l for l in routine.splitlines() if "connect another agent" in l)   # this server's link, not production's
        self.assertIn("https://cloud.test/setup.md", another); self.assertNotIn("mcp.useswitchboard.chat", another)
        self.assertNotIn("{{", routine); self.assertIn('"bot": "@bot3001"', routine); self.assertIn("OWNER", routine)

        # the bot takes the Bot's own name, and its own picture from a one-time link (curl from the Bot's computer)
        self.assertIn("Switchboard identity", setup)
        photos = len(tg.by("3001", "setMyProfilePhoto"))
        out, err = call(base, tok, "identity", name="  SB   Grok A ")
        self.assertFalse(err, out)
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "SB Grok A")
        self.assertEqual(len(tg.by("3001", "setMyProfilePhoto")), photos + 1)   # Grok Bot's mark until the picture comes
        link = next(l.split()[1] for l in out.splitlines() if l.startswith("UPLOAD "))
        self.assertTrue(link.startswith("https://cloud.test/grok-avatar/3001/"), link)
        up = lambda path, data: _post(f"{base}{path}", data, {"Content-Type": "application/octet-stream"})
        path = urllib.parse.urlsplit(link).path
        self.assertEqual(up("/grok-avatar/3001/wrong", PNG)[0], 404)
        self.assertEqual(up(path, b"not a picture")[0], 415)   # spends the link
        self.assertEqual(up(path, PNG)[0], 404)
        path = urllib.parse.urlsplit(next(l.split()[1] for l in call(base, tok, "identity", name="SB Grok A")[0].splitlines()
                                          if l.startswith("UPLOAD "))).path
        n = len(tg.by("3001", "setMyProfilePhoto"))
        code, _, body = up(path, PNG)
        self.assertEqual((code, body.strip()), (200, b"picture set"))
        self.assertEqual(len(tg.by("3001", "setMyProfilePhoto")), n + 1)
        saved = open(os.path.join(t.dir, "avatar.png"), "rb").read()
        from server.agents import avatar as A
        self.assertEqual(A._decode_png(saved)[2][0][0], (255, 255, 255, 255))   # transparent became white
        self.assertEqual(up(path, PNG)[0], 404)   # once
        self.assertTrue(call(base, tok, "identity", name=" ")[1])
        # a name an agent set is ours to change (another Bot takes the bot over); a name the owner chose always stays
        call(base, tok, "identity", name="SB Grok B")
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "SB Grok B")
        with tg.lock: tg.calls.append(("3001", "setMyName", {"name": "Ann's helper"}))   # Ann renames it in @BotFather
        n = len(tg.by("3001", "setMyName"))
        call(base, tok, "identity", name="SB Grok C")
        self.assertEqual(len(tg.by("3001", "setMyName")), n)   # kept

        # the router routine: the server issues the key, the Bot sends back only the URL
        self.assertTrue(call(base, tok, "set_router_webhook", url=router.url)[1])   # no key issued yet
        out = call(base, tok, "webhook_key")[0]
        key = out.split()[1]; self.assertTrue(key.startswith("sbk_"))
        self.assertIn('"Authorization" header', out)   # named, so no Bot picks its own header
        self.assertTrue(call(base, tok, "set_router_webhook", url="https://evil.example/hook")[1])
        self.assertTrue(call(base, tok, "set_router_webhook", url="http://localhost/hook")[1])
        self.assertEqual(call(base, tok, "set_router_webhook", url=router.url), ("ok: Telegram events now wake that routine", False))
        ready = [m for m in tg.by("3001", "sendMessage") if m["text"] == "🟢 I'm ready. SB Grok C is listening: say hi!"]   # the Bot's own name
        self.assertEqual(len(ready), 1)
        self.assertNotIn(key, json.dumps(_mcp(base, tok, "tools/list")))

        # a second Grok Bot on the same connector sees the bot live, so it gets a new one instead of taking it over
        self.assertIn('"state": "live"', call(base, tok, "bots")[0])
        out = call(base, tok, "add_bot")[0]
        self.assertTrue(out.startswith("ADD "), out); self.assertIn("https://cloud.test/add?r=", out)

        # Ann created the bot, so it's hers before she writes (no claim step to spend her first DM on). /start gets the
        # help text (handled in code, no wake); "hello" wakes the router, signed
        self.assertEqual(t.owner(), "52")
        self.assertFalse(any("You're now this bot's owner" in json.dumps(m) for m in tg.by("3001", "reply")))
        dm = {"update_id": 5, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                          "from": {"id": 52, "first_name": "Ann"}, "text": "/start"}}
        self.assertEqual(to_bot(dm), 200); self.assertEqual(t.owner(), "52"); self.assertEqual(router.posts, [])
        self.assertEqual(to_bot(dict(dm, update_id=6, message=dict(dm["message"], message_id=2, text="hello"))), 200)
        wait_for(lambda: router.posts, "the router wake")
        auth, body = router.posts[0]
        self.assertFalse(auth.startswith("Bearer")); self.assertTrue(signed_ok(auth, body, key))
        b = json.loads(body)
        self.assertEqual((set(b), b["bot"]), ({"bot", "answer"}, "@bot3001"))
        lines = b["answer"].splitlines()
        self.assertEqual(lines[:2], ["ANSWER", 'CHAT 52 "Ann" OWNER'])
        self.assertEqual(json.loads(lines[2][len("EVENT "):])["text"], "hello")

        # the routine answers with send; the reply joins the chat's history, which the next wake carries (a routine
        # run starts fresh every time)
        self.assertTrue(call(base, tok, "send", bot="@bot3001", chat="52", text="Hi Ann!")[0].startswith("sent"))
        self.assertEqual(to_bot(dict(dm, update_id=7, message=dict(dm["message"], message_id=3, text="and again"))), 200)
        wait_for(lambda: len(router.posts) == 2, "the second wake")
        lines = json.loads(router.posts[1][1])["answer"].splitlines()
        self.assertEqual(json.loads(lines[2][len("HISTORY "):]), [{"from": "Ann", "text": "hello"}, {"from": "you", "text": "Hi Ann!"}])

        # the same routine answers a group: its own CHAT, no OWNER; it can't send to a chat that never wrote
        P = t.grok.P
        self.assertTrue(call(base, tok, "send", chat="-1009", text="hi")[1])   # not yet
        P.deliver({"chat_id": "-1009", "group": "Team", "from": "Ann", "text": "hi all", "message_id": 7}, {"update_id": 9})
        lines = json.loads(router.posts[-1][1])["answer"].splitlines()
        self.assertEqual(lines[1], 'CHAT -1009 "Team"')
        self.assertTrue(call(base, tok, "send", chat="-1009", text="Hi team")[0].startswith("sent"))

        # handled in code, no routine run: joining and leaving a group, /status, /new and /stop
        n = len(router.posts)
        self.assertIsNone(P.deliver({"group_added": "-2002", "group": "Ops", "added_by": "Ann"}, {"update_id": 10}))
        self.assertTrue(P.deliver({"chat_id": "-1009", "group": "Team", "command": "status"}, {"update_id": 11}))
        self.assertIn("One Grok Bot answers every chat", reply_text(tg.by("3001", "reply")[-1]))
        P.deliver({"chat_id": "-1009", "group": "Team", "command": "new"}, {"update_id": 12})
        P.deliver({"chat_id": "-1009", "group": "Team", "command": "stop"}, {"update_id": 13})
        P.deliver({"group_removed": "-1009"}, {"update_id": 14})
        self.assertEqual(len(router.posts), n)
        self.assertTrue(call(base, tok, "send", chat="-1009", text="hi")[1])   # it left the group: no more replies there

        # after a restart, a tenant with a routine webhook pushes to Grok Bot again
        t.R.events.set_emit(None)
        t.grok.start()
        self.assertIs(t.R.events.EMIT_SINK, P.deliver)

        # a routine set up before one routine answered every chat: its owner is asked once to paste the setup link again
        with t.grok._edit() as g: g["v"] = 1
        n = len(tg.by("3001", "reply"))
        t.grok.start(); t.grok.start()
        sent = tg.by("3001", "reply")[n:]
        self.assertEqual(len(sent), 1); self.assertIn("https://cloud.test/setup.md", reply_text(sent[0]))
        self.assertEqual(sent[0]["chat_id"], "52"); self.assertIn("Messages wait", reply_text(sent[0])); self.assertIn("```", reply_text(sent[0]))
        # Telegram's refusal says why, in the error and in the log; a refusal for good (the owner can't get the bot's
        # messages) isn't asked again at every start, and one that may pass is
        tg.refuse, tg.refuse_why = {"sendRichMessage", "sendMessage"}, "Bad Request: chat not found"
        with self.assertRaises(urllib.error.HTTPError) as cm: t.R.messenger.call("sendMessage", chat_id="52", text="x")
        self.assertIn("chat not found", str(cm.exception)); self.assertEqual(cm.exception.code, 400)
        self.assertEqual(json.loads(cm.exception.read())["error_code"], 400)   # the body is still there for retry_after
        self.assertTrue(t.R.config.unreachable(cm.exception))
        with t.grok._edit() as g: g.pop("update_sent")
        n = len(tg.calls); t.grok.start(); tried = len(tg.calls) - n
        self.assertGreater(tried, 0); self.assertEqual(t.grok._load()["update_sent"], "unreachable")
        n = len(tg.calls); t.grok.start(); self.assertEqual(len(tg.calls), n)   # not asked again
        tg.refuse_why = "Bad Request: message is too long"   # not about the owner: tried again at the next start
        with t.grok._edit() as g: g.pop("update_sent")
        t.grok.start(); self.assertNotIn("update_sent", t.grok._load())
        n = len(tg.calls); t.grok.start(); self.assertGreater(len(tg.calls), n)
        tg.refuse = ()
        t.grok.start(); self.assertIs(t.grok._load()["update_sent"], True)
        # its old routine can't read today's events: they wait, and go to the new routine once it's set up
        self.assertIsNot(t.R.events.EMIT_SINK, P.deliver)
        n = len(router.posts)
        self.assertEqual(to_bot({"update_id": 40, "message": {"message_id": 40, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                                            "from": {"id": 52, "first_name": "Ann"}, "text": "are you there?"}}), 200)
        time.sleep(0.3); self.assertEqual(len(router.posts), n)
        key2 = call(base, tok, "webhook_key")[0].split()[1]
        self.assertEqual(call(base, tok, "set_router_webhook", url=router.url)[1], False)
        self.assertEqual(t.grok._load()["v"], 2); self.assertNotIn("held_from", t.grok._load())
        wait_for(lambda: len(router.posts) > n, "the held message")
        auth, body = router.posts[-1]
        self.assertTrue(signed_ok(auth, body, key2)); self.assertIn("are you there?", json.loads(body)["answer"])
        self.assertIs(t.R.events.EMIT_SINK, P.deliver)

        # Ann signs a new Bot in and picks this bot in the manager bot (its old routine is gone). Her pick counts,
        # though the old routine is still on record: the bot shows free, so the new Bot sets it up instead of asking
        # for a new bot
        app.on_connected("3001", "Grok Bot")
        wait_for(lambda: t.reconnecting(), "the reconnect")
        self.assertIn('"state": "free"', call(base, tok, "bots")[0])
        # its new routine makes it live again
        call(base, tok, "webhook_key")
        self.assertEqual(call(base, tok, "set_router_webhook", url=router.url)[1], False)
        self.assertFalse(t.reconnecting()); self.assertIn('"state": "live"', call(base, tok, "bots")[0])
        srv.shutdown(); tg.shutdown(); router.shutdown()


if __name__ == "__main__":
    unittest.main()
