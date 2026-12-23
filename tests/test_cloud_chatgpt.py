"""Switchboard Cloud with ChatGPT (a Work chat, a Codex thread or Dots), offline: ChatGPT's custom connector signs in (it registers
a chatgpt.com callback), its token is ChatGPT's, a chat sets the bot up with an id it made up, and next_events never
asks it for MCP_TOOL_TIMEOUT. Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, json, os, re, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _mcp, _post, load_app  # noqa: E402
from test_cloud_grokbot import call, wait_for  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.account import bots
from server.connector import guides  # noqa: E402

CHATGPT_CB = "https://chatgpt.com/connector/oauth/TLp7SMa5DhYK"
CODEX_UA, DOT_UA = "openai-mcp/1.0.0 (Codex)", "openai-mcp/1.0.0"   # a Work chat's MCP client, and Dots'


def ucall(base, tok, ua, tool, **args):
    """A tool call as one ChatGPT client makes it (its User-Agent says Codex or not)."""
    code, _, body = _post(f"{base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": tool, "arguments": args}}).encode(),
                          {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": ua})
    assert code == 200, (code, body)
    text = body.decode()
    r = json.loads(text if text.startswith("{") else [l for l in text.splitlines() if l.startswith("data: ")][-1][6:])["result"]
    return r["content"][0]["text"], r.get("isError", False)


class TestChatGPTPieces(unittest.TestCase):
    def test_session_where_names_a_chatgpt_chat_not_a_claude_link(self):
        self.assertEqual(bots.session_where("chatgpt:k7f3qz"), "a ChatGPT chat (k7f3qz)")
        self.assertEqual(bots.session_where("cse_1"), "https://claude.ai/code/cse_1")
        self.assertEqual(bots.session_where("duet", duet=True), "Claude Duet")

    def test_a_chatgpt_grant_is_chatgpts_agent(self):
        self.assertEqual(bots.agent_of_grant({"platform": "chatgpt"}), "ChatGPT")
        self.assertEqual(bots.agent_of_grant({"platform": "claude"}), "Claude")
        self.assertIsNone(bots.agent_of_grant({}))   # no agent is the default

    def test_the_guide_tells_chatgpt_to_keep_its_loop_in_the_turn(self):
        answer = guides.build(guides.ANSWER_PARTS, layered=True)   # next_events' guide when the agent isn't known
        self.assertIn("Setup (ChatGPT", answer)
        self.assertIn("Loop (Codex)", answer); self.assertIn("Loop (Dots)", answer)
        self.assertIn("keep the loop going after an answer or NO ACTIONS", answer)
        self.assertIn("Just tell your agent: `Set up ", guides.build(guides.BOTS_PARTS, layered=True))


class TestCloudChatGPT(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_chatgpt_end_to_end(self):
        tg = FakeTG()
        d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_chatgpt_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}

        # Ann (52) creates a bot through the manager bot
        upd = {"update_id": 1, "managed_bot": {"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}}}
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(upd).encode(), mh)
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the tenant")

        # ChatGPT's connector signs in: it registers a chatgpt.com callback, as client "ChatGPT"
        _, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [CHATGPT_CB], "client_name": "ChatGPT"}).encode(),
                          {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": CHATGPT_CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        self.assertIn("to connect ChatGPT.", page)
        self.assertIn("chatgpt-mark.svg", page)
        self.assertEqual(urllib.request.urlopen(f"{base}/assets/chatgpt-mark.svg").status, 200)
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps({"update_id": 2, "message": {"chat": {"id": 52, "type": "private"},
              "from": {"id": 52}, "text": f"/start login_{nonce}"}}).encode(), mh)
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Connect ChatGPT to your bot"), ask["text"])
        self.assertIn("chatgpt.com", ask["text"])
        kb = json.loads(ask["reply_markup"])["inline_keyboard"]
        self.assertEqual(kb[0][0]["text"], "✅ Use @bot3001")
        self.assertIn("name=ChatGPT", kb[1][0]["url"])   # a new bot from here is named for ChatGPT
        for i, data in ((3, kb[0][0]["callback_data"]), (4, "go:" + kb[0][0]["callback_data"][3:])):
            _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps({"update_id": i, "callback_query": {"id": "c", "data": data,
                  "from": {"id": 52}, "message": {"chat": {"id": 52}, "message_id": 3}}}).encode(), mh)
        go = json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        self.assertTrue(go.startswith(CHATGPT_CB))
        code = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
        st, _, tok = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                                                                   "redirect_uri": CHATGPT_CB, "code_verifier": v}).encode(),
                           {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200, tok)
        tok = json.loads(tok)["access_token"]
        self.assertEqual(app.AUTH.platform(f"Bearer {tok}"), "chatgpt")
        self.assertEqual(app.AUTH.agent_of("3001"), "ChatGPT")
        wait_for(lambda: tg.by("3001", "setMyName"), "the bot's name")
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "ChatGPT")
        wait_for(lambda: tg.by("3001", "setMyProfilePhoto"), "the bot's picture")   # ChatGPT's mark, not a generated one

        # ChatGPT gets the session tools, and the instructions point it at the connector itself (no setup link)
        init = _mcp(base, tok, "initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
        self.assertIn("If you are ChatGPT", init)
        listed = _mcp(base, tok, "tools/list")["result"]["tools"]
        names = {x["name"] for x in listed}
        # Compare the same bot after OpenAI discovery to catch changes to shared annotations.
        original = {x["name"]: x["annotations"] for x in app.BOTS["3001"].tools("claude", "claude")}
        changed = {"send", "progress", "router_setup"}
        self.assertTrue(changed <= names)
        self.assertNotIn("batch", str([x["inputSchema"] for x in app.BOTS["3001"].tools("claude", "claude")]))   # ChatGPT's only
        for name in changed:
            self.assertIs(original[name]["destructiveHint"], False)
        for tool in listed:
            name = tool["name"]
            self.assertEqual("batch" in tool["inputSchema"]["properties"],
                             name in ("send", "progress", "claim", "skip", "next_events"), name)
            expected = dict(original[name])
            if name in changed:
                expected["destructiveHint"] = True
            self.assertEqual(tool["annotations"], expected, name)
        self.assertTrue({"router_setup", "next_events", "send", "bots", "add_bot"} <= names, names)
        # ChatGPT lists the tools once, at sign-in (a plain User-Agent from the Plugins page, "(Codex)" from a Codex
        # thread), and every chat on the connector keeps that list: it holds every ChatGPT chat's loop either way
        def guide(ua):
            code, _, body = _post(f"{base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(),
                                  {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": ua})
            text = body.decode()
            msg = json.loads(text if text.startswith("{") else [l for l in text.splitlines() if l.startswith("data: ")][-1][6:])
            return next(x for x in msg["result"]["tools"] if x["name"] == "next_events")["description"]
        plain, codex = guide(DOT_UA), guide(CODEX_UA)
        for loop in ("Loop (Codex)", "Loop (Dots)", "Setup (ChatGPT"): self.assertIn(loop, plain)
        self.assertEqual(codex, plain)
        for other in ("Loop (Claude Code)", "CHECK_TIMEOUT:", "get_session and router_setup again"):
            self.assertNotIn(other, plain)   # no Claude ways, and ChatGPT's own wording

        # a chat sets the bot up with the id it made up: no session title, and its session is a ChatGPT chat's
        out, err = ucall(base, tok, CODEX_UA, "router_setup", session_id="k7f3qz", name="Not Codex")
        self.assertFalse(err, out)
        head, listen = out.split("\n")[:2]
        self.assertIn("\nAPP telegram: ", out)   # then the bot's app
        self.assertEqual(head, "RUNNING @bot3001")
        # a Codex chat subscribes to the bot's messages, with the prompt that fetches them: no loop holds its turn
        self.assertTrue(listen.startswith("LISTEN: this connector has an event, bot.inbox."), listen)
        self.assertIn('prompt: "New messages to @bot3001 arrived. If the event has an answer field', listen)
        self.assertIn("older bot.message event", listen)   # a connector whose event list is older than bot.inbox
        t = app.BOTS["3001"]
        self.assertEqual(t.R.router.config_().get("session_id"), "chatgpt:k7f3qz")
        self.assertEqual(t.router_state("chatgpt:k7f3qz"), ("this", "a ChatGPT chat (k7f3qz)"))
        out, _ = ucall(base, tok, CODEX_UA, "router_setup", session_id="k7f3qz")
        self.assertEqual(out.split("\n")[0], "ALREADY_RUNNING @bot3001")
        lines = call(base, tok, "bots", session_id="k7f3qz")[0]
        self.assertEqual(json.loads(lines.split("\n")[0][4:])["state"], "this")

        # next_events never asks ChatGPT for MCP_TOOL_TIMEOUT, and caps its wait under ChatGPT's ~120 s cut
        t0 = time.time()
        out, err = call(base, tok, "next_events", bot="@bot3001", wait_s=1)
        self.assertFalse(err, out)
        self.assertTrue(out.startswith("NO ACTIONS"), out)
        self.assertLess(time.time() - t0, 10)
        self.assertLess(app.Bot.__init__.__globals__["CHATGPT_WAIT"], 120)
        # a Work chat makes the bot ChatGPT's: its name (a name passed in is Dots' only) and the ChatGPT mark
        self.assertEqual(t.chatgpt_kind(), "codex"); self.assertEqual(t.agent, "ChatGPT")
        wait_for(lambda: tg.by("3001", "setMyName")[-1]["name"] == "ChatGPT", "the ChatGPT name")
        self.assertIn("ChatGPT", t.status())
        st = t.R.router.status_text()
        self.assertIn("ChatGPT Work chat (k7f3qz)", st)
        # a Codex thread says so (the server can't tell it from a Work chat): the bot becomes Codex, with the Codex mark
        ucall(base, tok, CODEX_UA, "router_setup", session_id="k7f3qz", app="codex")
        self.assertEqual(t.agent, "Codex"); self.assertIn("Codex thread (k7f3qz)", t.R.router.status_text())
        wait_for(lambda: tg.by("3001", "setMyName")[-1]["name"] == "Codex", "the Codex name")
        # the watchdog names the Codex thread both when it stops listening and when it's back
        def says(): return [m["text"] for m in tg.by("3001", "sendMessage") if m["text"].startswith(("⚠️", "✅"))]
        saved = t.last_poll; t.last_poll = time.time() - 3600; t._watchdog_tick()
        self.assertTrue(says()[-1].startswith("⚠️ Codex stopped listening"), says())
        t.last_poll = time.time(); t._watchdog_tick()
        self.assertEqual(says()[-1], "✅ Codex is back and listening again.")
        t.last_poll = saved
        ucall(base, tok, CODEX_UA, "router_setup", session_id="k7f3qz")   # a Work chat again: ChatGPT
        self.assertEqual(t.agent, "ChatGPT")
        wait_for(lambda: tg.by("3001", "setMyName")[-1]["name"] == "ChatGPT", "the ChatGPT name again"); self.assertNotIn("claude.ai", st)

        # Dots takes the bot over: Dots' own name and picture, and /status says Dots
        photos = len(tg.by("3001", "setMyProfilePhoto"))
        self.assertEqual(app.chatgpt_kind(DOT_UA), "dot"); self.assertEqual(app.chatgpt_kind(CODEX_UA), "codex")
        out = t.t_router_setup("chatgpt:dot", agent="dot", take_over=True, name="Pip")   # as their Move tap does
        self.assertTrue(out.startswith("RUNNING @bot3001"), out)
        self.assertEqual(t.chatgpt_kind(), "dot"); self.assertEqual(t.agent, "Dots")
        self.assertEqual(t.R.handler.AGENT(), "Pip")   # /start and the ready note name Dots by its own name
        # Dots doesn't loop in its own chat: router_setup tells it to subscribe to the bot.message event
        self.assertIn("\nLISTEN: ", out); self.assertNotIn("WAITER", out); self.assertNotIn("wait_dot", out)
        self.assertNotIn("wait_dot", {x["name"] for x in _mcp(base, tok, "tools/list")["result"]["tools"]})
        # and a one-time link for its own look: uploaded, framed for the round crop, and the bot's picture
        line = [l for l in out.splitlines() if l.startswith("PICTURE ")][0]
        self.assertIn('"picture"', line)   # its profile picture's URL, first; the upload link only with a file
        self.assertIn("Do this first", line)   # Dots skipped it when it came after the events step
        self.assertLess(out.index("\nPICTURE "), out.index("\nLISTEN: "))
        url = re.search(r"'(https://cloud\.test/dot-avatar/3001/[^']+)'", line).group(1)
        path = url[len("https://cloud.test"):]
        from server.agents import avatar as A
        png = A._png(4, 4, [[200, 200, 0] * 4] * 4)
        photos = len(tg.by("3001", "setMyProfilePhoto"))
        code, _, body = _post(base + path, png, {"Content-Type": "application/octet-stream"})
        self.assertEqual((code, body.strip()), (200, b"picture set"))
        wait_for(lambda: len(tg.by("3001", "setMyProfilePhoto")) > photos, "Dots' own picture")
        with open(os.path.join(t.dir, "avatar.png"), "rb") as f: self.assertEqual(A._decode_png(f.read())[0], 6)   # 4 px, with room around it
        self.assertEqual(_post(base + path, png, {})[0], 404)   # the link works once

        # or its profile picture's URL in router_setup: fetched from OpenAI's image host only, once per URL
        out = t.t_router_setup("chatgpt:dot", agent="dot", picture="https://evil.example/p.png")
        self.assertIn("PICTURE (not set: the URL must be https on persistent.oaistatic.com, not https://evil.example)", out)
        got = []
        class R:
            def __init__(s, d): s.d = d
            def read(s, n=-1): return s.d
            def __enter__(s): return s
            def __exit__(s, *a): return False
        class O:
            def open(s, req, timeout=None): got.append(req.full_url); return R(png)
        photos = len(tg.by("3001", "setMyProfilePhoto"))
        pic = "https://persistent.oaistatic.com/dot/p1.png"
        with mock.patch("urllib.request.build_opener", lambda *a: O()):
            out = t.t_router_setup("chatgpt:dot", agent="dot", picture=pic)
            self.assertIn("\nPICTURE_SET ", out); self.assertNotIn("dot-avatar", out)
            self.assertIn("PICTURE_SET", t.t_router_setup("chatgpt:dot", agent="dot", picture=pic))
        self.assertEqual(got, [pic])   # the same URL again isn't fetched again
        wait_for(lambda: len(tg.by("3001", "setMyProfilePhoto")) > photos, "Dots' picture from its URL")

        hook = {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"}
        def dm(n, text):
            u = {"update_id": 500 + n, "message": {"message_id": n, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                                   "from": {"id": 52, "first_name": "Ann"}, "text": text}}
            self.assertEqual(_post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(u).encode(), hook)[0], 200)
        # not subscribed yet: next_events never holds Dots up, and tells it to subscribe
        t0 = time.time()
        out, err = ucall(base, tok, DOT_UA, "next_events", bot="@bot3001")
        self.assertFalse(err, out); self.assertTrue(out.startswith("NO ACTIONS"), out); self.assertLess(time.time() - t0, 5)
        self.assertIn("NOT_SUBSCRIBED", out)
        # a waiter task from before events retires at once
        self.assertTrue(ucall(base, tok, CODEX_UA, "wait_dot", bot="@bot3001")[0].startswith("EVENTS"))

        # MCP events: ChatGPT subscribes to the bot's messages, and each new batch is a signed webhook (no waiter)
        import hmac as _h
        posts, echo = [], {"ok": True}
        def poster(url, secret, sid, msg_id, body, timeout=10):
            b = json.loads(body); posts.append((url, secret, sid, msg_id, body, b))
            if b.get("type") == "verification":
                return 200, json.dumps({"challenge": b["challenge"] if echo["ok"] else "nope"}).encode()
            return 200, b"{}"
        app.EVENTS.post = poster
        init = _mcp(base, tok, "initialize", {"protocolVersion": "2025-03-26"})["result"]
        self.assertIn("events", init["capabilities"])
        self.assertEqual([e["name"] for e in _mcp(base, tok, "events/list")["result"]["events"]], ["bot.inbox", "bot.message"])
        sec = "whsec_" + base64.b64encode(os.urandom(32)).decode()
        sub = {"name": "bot.message", "arguments": {"bot": "@bot3001"},
               "delivery": {"mode": "webhook", "url": "https://8.8.8.8/hook", "secret": sec}, "cursor": None}
        r = _mcp(base, tok, "events/subscribe", sub)["result"]
        self.assertTrue(r["id"].startswith("sub_"), r); self.assertIsNone(r["cursor"]); self.assertTrue(r["refreshBefore"].endswith("Z"))
        self.assertEqual(len([x for x in posts if x[5].get("type") == "verification"]), 1)
        self.assertEqual(_mcp(base, tok, "events/subscribe", sub)["result"]["id"], r["id"])   # a refresh: same subscription
        self.assertEqual(len([x for x in posts if x[5].get("type") == "verification"]), 1)   # its callback was verified already
        bad = _mcp(base, tok, "events/subscribe", dict(sub, arguments={"bot": "@someone_else"}))
        self.assertEqual(bad["error"]["code"], -32602)   # only the account's own bots
        echo["ok"] = False
        bad = _mcp(base, tok, "events/subscribe", dict(sub, delivery=dict(sub["delivery"], url="https://8.8.4.4/hook")))
        self.assertEqual((bad["error"]["code"], bad["error"]["data"]["reason"]), (-32015, "challenge_failed"))
        echo["ok"] = True
        t0 = time.time()
        dm(2, "event me FIG-9")
        wait_for(lambda: any(x[5].get("name") == "bot.message" for x in posts), "the event")
        self.assertLess(time.time() - t0, 0.9)   # sent as the message arrives: no batching wait, not even the 1 s tick
        dm(3, "and the FIG-10 one")   # before Dots wakes: it joins the held batch, with no event of its own
        url, secret, sid, msg_id, body, ev = [x for x in posts if x[5].get("name") == "bot.message"][0]
        self.assertEqual((url, sid, msg_id, ev["data"]["bot"]), ("https://8.8.8.8/hook", r["id"], ev["eventId"], "@bot3001"))
        self.assertIn("FIG-9", ev["data"]["preview"]); self.assertIsNone(ev["cursor"])
        from server.connector import mcp_events as E   # Standard Webhooks: HMAC-SHA256 of "<id>.<ts>.<body>" with the key after whsec_
        mac = _h.new(base64.b64decode(sec[6:]), f"{msg_id}.123.".encode() + body, hashlib.sha256).digest()
        self.assertEqual(E.sign(sec, msg_id, "123", body), "v1," + base64.b64encode(mac).decode())
        # Dots wasn't woken (best effort): the owner hears so, once for this wake
        def missed(): return [m for m in tg.by("3001", "sendMessage") if "didn't pick up new messages" in m["text"]]
        t._watchdog_tick(); self.assertEqual(missed(), [])   # not yet
        t.wake_at -= sys.modules["server.bot"].DOT_MISSED_S + 1
        t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(len(missed()), 1); self.assertIn("send: continue", missed()[0]["text"])
        out, _ = ucall(base, tok, DOT_UA, "next_events", bot="@bot3001")
        self.assertIn("FIG-9", out); self.assertNotIn("NOT_SUBSCRIBED", out)
        self.assertIn("FIG-10", out); self.assertEqual(out.count("\nCHAT 52 "), 1)
        self.assertEqual(len([x for x in posts if x[5].get("name") == "bot.message"]), 1)
        t._watchdog_tick(); self.assertEqual(len(missed()), 1)   # fetched: nothing more to say
        # a batch held while Dots was still answering: its send says so, so Dots fetches it before its turn ends
        out, err = ucall(base, tok, DOT_UA, "send", bot="@bot3001", chat="52", text="on it")
        self.assertFalse(err, out); self.assertNotIn("MORE_WAITING", out)   # nothing held
        with t.inbox_lock, open(t._held_path(), "w") as f: f.write("held while busy")
        out, err = ucall(base, tok, DOT_UA, "send", bot="@bot3001", chat="52", text="done")
        self.assertFalse(err, out); self.assertTrue(out.startswith("sent"), out)
        self.assertIn('MORE_WAITING: new messages to @bot3001 arrived while you worked. Call next_events with {"bot": "@bot3001"}', out)
        self.assertIn("MORE_WAITING", ucall(base, tok, DOT_UA, "skip", bot="@bot3001", chat="52")[0])
        self.assertEqual(ucall(base, tok, DOT_UA, "next_events", bot="@bot3001")[0], "held while busy")
        self.assertNotIn("MORE_WAITING", ucall(base, tok, DOT_UA, "send", bot="@bot3001", chat="52", text="all done")[0])
        # a new batch is held with its own wake's time already set, so a watchdog looking in between never pairs it
        # with the last wake's (stale) time: that once alerted a second before the event even went out
        t.wake_at -= sys.modules["server.bot"].DOT_MISSED_S + 1
        ages, real, batch = [], t.inbox_lock, ["held text"]
        class Spy:   # inbox_lock: how old wake_at is each time the held batch is read or written
            def __enter__(s): ages.append(time.time() - t.wake_at); return real.__enter__()
            def __exit__(s, *a): return real.__exit__(*a)
        with mock.patch.object(t, "_take_batch", lambda **k: batch.pop() if batch else None), \
                mock.patch.object(app.EVENTS, "fire", lambda *a: None):
            t.linger_due = 0.0   # the reply above asked for one more call: don't leave the batch to it
            t.inbox_lock = Spy()
            try: t.event_tick()
            finally: t.inbox_lock = real
        self.assertLess(ages[-1], 1)   # written: wake_at was already this wake's
        t._watchdog_tick(); self.assertEqual(len(missed()), 1)
        t._take_held()
        self.assertGreater(t.seen(), time.time() - 30)   # the event tick counts as listening (the watchdog stays quiet)
        n = len(posts); time.sleep(2); self.assertEqual(len(posts), n)   # fetched: not sent again
        self.assertEqual(_mcp(base, tok, "events/unsubscribe", {k: sub[k] for k in ("name", "arguments")} |
                              {"delivery": {"mode": "webhook", "url": "https://8.8.8.8/hook"}})["result"], {})
        self.assertFalse(app.EVENTS.has("3001"))
        wait_for(lambda: tg.by("3001", "setMyName")[-1]["name"] == "Pip", "Dots' own name")
        wait_for(lambda: len(tg.by("3001", "setMyProfilePhoto")) > photos, "Dots' picture")
        self.assertIn("Dots answers every chat", t.R.router.status_text())
        self.assertIn("Dots", t.status())

        # a loop set up before Codex and Dots were told apart: its next poll names the bot after the chat that runs it
        with t.R.state.editing(t.R.state.ROUTER) as r: r.pop("chatgpt", None)
        ucall(base, tok, CODEX_UA, "next_events", bot="@bot3001", wait_s=1)
        self.assertEqual(t.chatgpt_kind(), "codex"); self.assertEqual(t.agent, "ChatGPT")
        ucall(base, tok, DOT_UA, "next_events", bot="@bot3001", wait_s=1)
        self.assertEqual(t.chatgpt_kind(), "codex")   # only once: set up, it stays until the next router_setup

        # Codex with events: a DM is an event, and the Codex chat's next_events returns it at once (no 90 s wait)
        self.assertTrue(_mcp(base, tok, "events/subscribe", sub)["result"]["id"].startswith("sub_"))
        self.assertTrue(t.events_on())
        n = len(posts); dm(3, "codex event PLUM-5")
        end = time.time() + 30   # a batch goes out after the inbox's quiet window (~5 s), slower when the suite runs
        while not any(x[5].get("name") == "bot.message" and "PLUM-5" in x[5]["data"]["preview"] for x in posts[n:]):
            self.assertLess(time.time(), end, "Codex's event"); time.sleep(0.2)
        t0 = time.time(); out, _ = ucall(base, tok, CODEX_UA, "next_events", bot="@bot3001")
        self.assertIn("PLUM-5", out); self.assertLess(time.time() - t0, 5)
        t0 = time.time(); out, _ = ucall(base, tok, CODEX_UA, "next_events", bot="@bot3001")
        self.assertTrue(out.startswith("NO ACTIONS"), out); self.assertLess(time.time() - t0, 5)   # nothing waits: the turn can end

        # the bot moves to another chat: the old chat's subscription ends, and its refresh is refused; the new chat's works
        t.t_router_setup("chatgpt:q7m4xk", agent="codex", take_over=True)
        self.assertFalse(t.events_on())
        self.assertIn("now runs in another chat", _mcp(base, tok, "events/subscribe", sub)["error"]["message"])
        other = dict(sub, delivery=dict(sub["delivery"], url="https://8.8.8.8/hook2"))
        self.assertTrue(_mcp(base, tok, "events/subscribe", other)["result"]["id"].startswith("sub_"))
        self.assertTrue(t.events_on())
        self.assertTrue(json.load(open(app.EVENTS.path))["_revoked"]["3001"])   # kept across restarts

        # ------------------------------------------------ bot.inbox: the event carries the messages
        B = sys.modules["server.bot"]
        def use(tool, **a): return ucall(base, tok, CODEX_UA, tool, bot="@bot3001", **a)[0]
        def inbox(word):
            """The bot.inbox events that carry word."""
            return [x[5]["data"] for x in posts if x[5].get("name") == "bot.inbox" and word in x[5]["data"].get("answer", "")]
        def olds(): return len([1 for x in posts if x[5].get("name") == "bot.message"])
        def texts(): return [m.get("text") or str(m) for m in tg.by("3001", "sendMessage") + tg.by("3001", "sendRichMessage")]
        new = dict(other, name="bot.inbox")
        self.assertTrue(_mcp(base, tok, "events/subscribe", new)["result"]["id"].startswith("sub_"))
        use("next_events"); n_old = olds()
        dm(20, "full text LIME-1 " + "x" * 3000)   # longer than bot.message's preview
        wait_for(lambda: inbox("LIME-1"), "the event with its message")
        ev = inbox("LIME-1")[0]
        self.assertIn("x" * 3000, ev["answer"]); self.assertIn("CHAT 52 ", ev["answer"]); self.assertIn(ev["batch"], ev["summary"])
        self.assertEqual(olds(), n_old)   # subscribed to both: only bot.inbox, or it would answer twice
        # a call without the batch (an earlier answer, still being written) doesn't count as having seen it
        self.assertIn("MORE_WAITING", use("send", chat="52", text="late answer"))
        self.assertIn("LIME-1", t._held_answer())
        # the first call that names the batch picks it up: no next_events, and the owner hears no "didn't pick up"
        self.assertEqual(use("progress", chat="52", text="🔍 looking", batch=ev["batch"]), "ok")
        self.assertEqual(t._held_answer(), "")
        out = use("send", chat="52", text="the LIME answer", batch=ev["batch"])   # the same event's next call goes through
        self.assertTrue(out.startswith("sent"), out)
        self.assertIn('NEXT: once every chat is answered, call next_events with {"bot": "@bot3001", "wait_s": 30}', out)
        # that call: a quick follow-up comes back in it, with no event
        n = len(posts); got = []
        th = threading.Thread(target=lambda: got.append(use("next_events", wait_s=30))); th.start()
        wait_for(lambda: t.lingering, "the open call"); time.sleep(1.2)
        t0 = time.time(); dm(21, "follow-up LIME-2"); th.join(10)
        self.assertIn("LIME-2", got[0]); self.assertLess(time.time() - t0, 2)
        time.sleep(1.5); self.assertEqual(len(posts), n); self.assertEqual(t.lingering, 0)
        with mock.patch.object(B, "LINGER_S", 3):   # nothing came: it says to end the turn, and events wake the chat again
            t0 = time.time(); out = use("next_events", wait_s=30)
        self.assertTrue(out.startswith("NO ACTIONS\nEnd your turn now"), out); self.assertLess(time.time() - t0, 6)
        # a follow-up that beats the open call by a moment waits for it, instead of starting a second run
        use("send", chat="52", text="ok"); n = len(posts); dm(26, "early LIME-7"); time.sleep(1.5)
        self.assertEqual(len(posts), n); self.assertIn("LIME-7", use("next_events", wait_s=30)); self.assertEqual(len(posts), n)
        use("send", chat="52", text="ok"); dm(27, "no call LIME-8")   # that call never comes: the event goes out after all
        wait_for(lambda: inbox("LIME-8"), "the event"); use("skip", chat="52", batch=inbox("LIME-8")[0]["batch"])
        # "fix it", then "wait, don't" while the chat is waking: the first answer isn't sent, both are answered together
        dm(28, "fix it LIME-9"); wait_for(lambda: inbox("LIME-9"), "the event"); ev = inbox("LIME-9")[0]; n = len(posts)
        dm(29, "wait, do not LIME-10"); out = use("send", chat="52", text="STALE", batch=ev["batch"])
        self.assertTrue(out.startswith("NOT_SENT"), out); self.assertIn("LIME-9", out); self.assertIn("LIME-10", out)
        self.assertNotIn("NEXT:", out)
        self.assertTrue(use("send", chat="52", text="both", batch=ev["batch"]).startswith("sent"))
        time.sleep(1.2); self.assertEqual(len(posts), n)   # the newer message starts no run of its own
        self.assertFalse([x for x in texts() if "STALE" in x])
        # next_events took the batch first (MORE_WAITING): the event's own run comes later and must not answer again
        dm(22, "raced LIME-3"); wait_for(lambda: inbox("LIME-3"), "the event"); ev = inbox("LIME-3")[0]
        self.assertIn("LIME-3", use("next_events"))
        self.assertTrue(use("send", chat="52", text="once").startswith("sent"))
        self.assertTrue(use("send", chat="52", text="TWICE", batch=ev["batch"]).startswith("ALREADY_HANDLED"))
        # sent again because nobody picked it up: two runs for the same messages, and only the first one answers
        dm(23, "again LIME-4"); wait_for(lambda: inbox("LIME-4"), "the event")
        t.wake_at -= B.REWAKE_S + 1; wait_for(lambda: len(inbox("LIME-4")) == 2, "the event again")
        a, b = (x["batch"] for x in inbox("LIME-4")); self.assertNotEqual(a, b)
        self.assertTrue(use("send", chat="52", text="first run", batch=b).startswith("sent"))
        self.assertTrue(use("send", chat="52", text="TWICE", batch=a).startswith("ALREADY_HANDLED"))
        self.assertFalse([x for x in texts() if "TWICE" in x])
        # nothing in it needs an answer: skip picks it up. After a restart the id still matches the held text
        dm(24, "thanks LIME-5"); wait_for(lambda: inbox("LIME-5"), "the event"); ev = inbox("LIME-5")[0]
        t.batches.clear(); t.held = (None, None)
        self.assertTrue(use("skip", chat="52", batch=ev["batch"]).startswith("skipped")); self.assertEqual(t._held_answer(), "")
        # too long for an event: it says to fetch instead
        n = len(posts)
        with mock.patch.object(E, "ANSWER_MAX", 10):
            dm(25, "long LIME-6"); wait_for(lambda: len(posts) > n, "the event")
        self.assertEqual(set(posts[n][5]["data"]), {"bot", "summary"}); self.assertIn("call next_events", posts[n][5]["data"]["summary"])
        self.assertIn("LIME-6", use("next_events"))


if __name__ == "__main__":
    unittest.main()
