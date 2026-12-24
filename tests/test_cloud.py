"""Switchboard Cloud end to end, offline: two bots created through the manager bot, two owners, Telegram sign-in,
and MCP calls that must reach only the caller's own bot. Uses a fake Telegram API that accepts any token."""
import base64, hashlib, importlib.util, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_telegram import is_reply, reply_text  # noqa: E402,F401 (reply_text: for the tests that import it from here)
MGR = "1000:manager-token"
CB = "https://claude.ai/api/mcp/auth_callback"


class FakeTG(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeH); self.calls = []; self.mid = 1; self.lock = threading.Lock(); self.deleted = set()
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def handle_error(self, *a): pass

    def by(self, bot, method):
        """Calls of method to bot; "reply" is an agent's reply, rich or plain (see fake_telegram.is_reply)."""
        return [p for b, m, p in self.calls if b == str(bot) and (m == method or method == "reply" and is_reply(m, p))]


class FakeH(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        tok, method = self.path.split("/")[1:3]; bot = tok[3:].split(":")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        p = {} if self.headers.get("Content-Type", "").startswith("multipart/") else {k: v[0] for k, v in parse_qs(body.decode()).items()}
        with self.server.lock: self.server.calls.append((bot, method, p)); self.server.mid += 1; mid = self.server.mid
        res = True
        if method in getattr(self.server, "refuse", ()):   # a test makes Telegram turn this method down
            wait = getattr(self.server, "retry_after", None)   # with a wait: a 429 (Too Many Requests); else a 400 (refuse_why)
            out = json.dumps({"ok": False, "error_code": 429 if wait else 400, "description": "Too Many Requests" if wait else getattr(self.server, "refuse_why", "Bad Request"),
                              **({"parameters": {"retry_after": wait}} if wait else {})}).encode()
            self.send_response(429 if wait else 400); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if method == "getManagedBotToken" and p["user_id"] in self.server.deleted:
            out = json.dumps({"ok": False, "error_code": 403, "description": "Forbidden: user is deactivated"}).encode()
            self.send_response(403); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if method == "getMe": res = {"id": int(bot), "is_bot": True, "username": f"bot{bot}", "first_name": "Claude",
                                     "can_read_all_group_messages": any(m == "setMySettings" for b, m, _ in self.server.calls if b == bot)}
        elif method == "getManagedBotToken": res = f"{p['user_id']}:token-of-{p['user_id']}"
        elif method == "getMyName":   # the last name set, else the one the bot was created with
            set_ = [q["name"] for b, m, q in self.server.calls if b == bot and m == "setMyName"]
            res = {"name": set_[-1] if set_ else getattr(self.server, "names", {}).get(bot, "Claude")}
        elif method == "getChat":   # as Telegram: a bot sees only the chats in server.chats {(bot, chat_id): chat}
            res = getattr(self.server, "chats", {}).get((bot, p.get("chat_id")))
            if res is None:
                out = json.dumps({"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}).encode()
                self.send_response(400); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        elif method in ("getMyDescription",): res = {"description": ""}
        elif method in ("getMyShortDescription",): res = {"short_description": ""}
        elif method in ("sendMessage", "sendRichMessage", "sendDocument", "sendPhoto"): res = {"message_id": mid}
        out = json.dumps({"ok": True, "result": res}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


GROK_CB = "https://www.cursor.com/agents/mcp/oauth/callback"   # Grok Bot's connector registers Cursor's callback


def load_app(name):
    """server/app.py, freshly imported. cloud.* modules read the environment when imported (e.g. the Telegram API
    address), so drop any copy an earlier test in this process loaded, or it would still use that test's fake API."""
    sys.path.insert(0, ROOT)
    for m in [m for m in sys.modules if m == "server" or m.startswith("server.")]:
        del sys.modules[m]
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "server", "app.py"))
    app = importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
    return app


def _post(url, data=b"", headers=None, method="POST"):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e: return e.code, dict(e.headers), e.read()


def _mcp(base, token, method, params=None):
    code, _, body = _post(f"{base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                          {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    assert code == 200, (code, body)
    text = body.decode()
    if text.startswith("{"): return json.loads(text)
    return json.loads([l for l in text.splitlines() if l.startswith("data: ")][-1][6:])


class TestCloud(unittest.TestCase):   # a TestCase, so `unittest discover` (CI) runs it
    def test_cloud_multi_bot_end_to_end(self):
        saved = dict(os.environ)
        try: _run()
        finally: os.environ.clear(); os.environ.update(saved)

    def test_cloud_either_entry_point(self):
        saved = dict(os.environ)
        try: _run_entry()
        finally: os.environ.clear(); os.environ.update(saved)

    def test_cloud_forget_at_boot(self):
        saved = dict(os.environ)
        try: _run_forget()
        finally: os.environ.clear(); os.environ.update(saved)

    def test_cloud_boot_starts_bots_at_once(self):
        saved = dict(os.environ)
        try: _run_parallel_boot()
        finally: os.environ.clear(); os.environ.update(saved)


def _run():
    tg = FakeTG()
    d = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
    env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
               CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", CLOUD_LIST_TOKEN="list-only-test")
    os.environ.clear(); os.environ.update(env)
    app = load_app("cloud_app_under_test")
    os.makedirs(app.CLOUD_DIR, exist_ok=True)
    app.boot()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    assert app.BOTS == {}
    mhook_hdr = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}

    # two people create bots through the manager bot
    for bot, user in (("2001", 42), ("2002", 43)):
        upd = {"update_id": 1, "managed_bot": {"user": {"id": user, "first_name": "U"}, "bot": {"id": int(bot), "username": f"bot{bot}"}}}
        assert _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(upd).encode(), mhook_hdr)[0] == 200
    for _ in range(100):
        if len(app.BOTS) == 2 and all(t.username for t in app.BOTS.values()) and len(tg.by("1000", "sendMessage")) >= 2: break
        time.sleep(0.1)
    assert set(app.BOTS) == {"2001", "2002"}
    # the webhook comes before the slow setup (privacy, commands, profile): a new bot's first /start isn't missed
    slow = ("setMySettings", "setMyCommands")
    _until(lambda: all(m in [m for b, m, _ in tg.calls if b == "2001"] for m in slow + ("setWebhook",)))
    order = [m for b, m, _ in tg.calls if b == "2001"]
    assert order.index("setWebhook") < min(order.index(m) for m in slow), order
    assert tg.by("2001", "setWebhook")[0]["url"].startswith("https://cloud.test/tg/2001/")
    assert tg.by("2001", "setMySettings")[0]["can_read_all_group_messages"] == "true"   # privacy mode off, once
    assert tg.by("2001", "setMySettings")[0]["can_communicate_with_bots"] == "true"   # and it hears other bots in groups
    assert len(tg.by("2001", "setMySettings")) == 1
    onboard = {m["chat_id"]: m["text"] for m in tg.by("1000", "sendMessage")}
    assert "https://cloud.test/setup.md" in onboard["42"]

    # owner 42 messages their bot before any agent is set up: the bot says so and takes nothing. Each bot is its
    # creator's from the start (no claim step)
    t1, t2 = app.BOTS["2001"], app.BOTS["2002"]
    assert "ready to talk" in onboard["42"] and "Then message" not in onboard["42"]
    dm = {"update_id": 5, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 42, "type": "private"},
                                      "from": {"id": 42, "first_name": "Ann"}, "text": "/start"}}
    code, _, _ = _post(f"{base}/tg/2001/{t1.webhook_path}", json.dumps(dm).encode(),
                       {"X-Telegram-Bot-Api-Secret-Token": t1.webhook_secret, "Content-Type": "application/json"})
    assert code == 200 and t1.owner() == "42" and t2.owner() == "43"
    assert tg.by("2001", "sendMessage")[-1]["text"].startswith("⏳ I'm not set up yet")
    assert _post(f"{base}/tg/2001/{t1.webhook_path}", b"{}", {"X-Telegram-Bot-Api-Secret-Token": "wrong"})[0] == 403
    assert _post(f"{base}/tg/2001/wrong-path", b"{}")[0] == 404

    # sign in as each owner through the manager bot; each token is bound to that owner's bot
    def sign_in(uid):
        code, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        start = {"update_id": 9, "message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": f"/start login_{nonce}"}}
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(start).encode(), mhook_hdr)
        ask = tg.by("1000", "sendMessage")[-1]
        kb = json.loads(ask["reply_markup"])["inline_keyboard"]
        assert "Switch to A version" not in ask["text"]
        # their unconnected bot first (people who made a bot shouldn't end up with a second); a new bot as the alternative
        assert kb[0][0]["text"].startswith("✅ Use @bot") and kb[1][0]["url"].startswith("https://t.me/newbot/")
        cq = {"update_id": 10, "callback_query": {"id": "c", "data": kb[0][0]["callback_data"], "from": {"id": uid},
                                                  "message": {"chat": {"id": uid}, "message_id": 3}}}
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(cq).encode(), mhook_hdr)
        assert json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["status"] == "waiting_bot"
        confirm = tg.by("1000", "editMessageText")[-1]   # picking a bot first names the app it goes to, and asks again
        assert confirm["text"].startswith("Connect @bot") and "the app at claude.ai" in confirm["text"], confirm
        cq["callback_query"]["data"] = json.loads(confirm["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(cq).encode(), mhook_hdr)
        go = json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        # the same link tapped again: it went through, so it says so (not "expired"); to anyone else it's expired
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(start).encode(), mhook_hdr)
        again = tg.by("1000", "sendMessage")[-1]["text"]
        assert again.startswith("✅ Already done: Claude is connected to @bot") and "Go back to Claude" in again, again
        other = json.loads(json.dumps(start)); other["message"]["from"]["id"] = other["message"]["chat"]["id"] = uid + 500
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(other).encode(), mhook_hdr)
        assert tg.by("1000", "sendMessage")[-1]["text"].startswith("This sign-in link has expired")
        code = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
        st, _, tok = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                                                                  "redirect_uri": CB, "code_verifier": v}).encode(),
                           {"Content-Type": "application/x-www-form-urlencoded"})
        assert st == 200, tok
        return json.loads(tok)["access_token"], ask

    tok42, ask42 = sign_in(42)
    tok43, ask43 = sign_in(43)
    assert "@bot2001" in ask42["reply_markup"] and "@bot2002" in ask43["reply_markup"] and "@bot2002" not in ask42["reply_markup"]
    assert app.AUTH.check(f"Bearer {tok42}") == ("42", "2001") and app.AUTH.check(f"Bearer {tok43}") == ("43", "2002")
    # the menu made at start knew no agent: once Claude is named, its DMs offer /newavatar (Claude's pictures are generated)
    dm_menu = lambda: [json.loads(p["commands"]) for p in tg.by("2001", "setMyCommands") if "all_private_chats" in p.get("scope", "")]
    _until(lambda: any(c["command"] == "newavatar" for c in dm_menu()[-1]))
    t1 = app.BOTS["2001"]
    last = lambda: tg.by("2001", "setMyCommands")
    n = len(dm_menu()); t1.set_agent("Claude"); time.sleep(0.5)   # the same agent again (a setup retried): not sent again
    assert len(dm_menu()) == n, dm_menu()
    # an agent change sends the menu in the background (never on the setup's path). Telegram turns it down once:
    tg.refuse = {"setMyCommands"}; k = len(last()); t1.set_agent("Claude Duet"); _until(lambda: len(last()) > k); time.sleep(0.2)
    tg.refuse = set()
    n = len(dm_menu()); t1._retry_menu()   # so the 30-second loop sends it again, without another sign-in
    assert len(dm_menu()) > n, "a refused menu wasn't sent again"
    assert not any(c["command"] == "newavatar" for c in dm_menu()[-1]), dm_menu()[-1]   # Duet's own picture: no /newavatar
    n = len(dm_menu()); t1._retry_menu(); assert len(dm_menu()) == n   # taken: the loop makes no call
    # a 429: nothing is sent until its retry_after is over, then the loop sends it
    tg.refuse, tg.retry_after = {"setMyCommands"}, 2
    k = len(last()); t1.set_agent("Claude"); _until(lambda: len(last()) > k); time.sleep(0.2)
    tg.refuse, tg.retry_after = set(), None
    k = len(last()); t1._retry_menu(); assert len(last()) == k, "sent before Telegram's wait was over"
    time.sleep(2.1); t1._retry_menu()   # back to Claude: there again, and only the private-chat menu is sent
    assert dm_menu() and any(c["command"] == "newavatar" for c in dm_menu()[-1]), dm_menu()[-1]
    assert all("all_private_chats" in p.get("scope", "") for p in last()[k:])
    # a restart (a deploy): the first menu the bot sends is already its agent's, never one without /newavatar
    n = len(dm_menu()); t1.stop(); app.BOTS.pop("2001")
    tg.refuse = {"setMyCommands"}   # and Telegram turns its first menu down: the loop sends all of it, groups' too
    t1 = app.start_telegram_bot("2001")
    _until(lambda: len(dm_menu()) > n); tg.refuse = set()
    k = len(last()); t1._retry_menu()
    assert any("all_group_chats" in p.get("scope", "") for p in last()[k:]), last()[k:]
    assert all(any(c["command"] == "newavatar" for c in m) for m in dm_menu()[n:]), dm_menu()[n:]
    # approving the sign-in names the bot after its agent and sets its picture
    _until(lambda: tg.by("2001", "setMyName") and tg.by("2001", "setMyProfilePhoto"))
    assert tg.by("2001", "setMyName")[-1]["name"] == "Claude" and t1.agent == "Claude"

    # a stranger with no bot is asked to create one, and offered no one else's
    code, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [CB]}).encode(), {"Content-Type": "application/json"})
    q = urllib.parse.urlencode({"response_type": "code", "client_id": json.loads(reg)["client_id"], "redirect_uri": CB,
                                "code_challenge": "x" * 43, "code_challenge_method": "S256"})
    nonce = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode().split("start=login_")[1].split('"')[0]
    _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps({"update_id": 11, "message": {"chat": {"id": 77, "type": "private"},
          "from": {"id": 77}, "text": f"/start login_{nonce}"}}).encode(), mhook_hdr)
    last = tg.by("1000", "sendMessage")[-1]
    assert last["text"].startswith("Let's create a new Telegram bot for Claude") and len(json.loads(last["reply_markup"])["inline_keyboard"]) == 1

    # Claude sets up the router: the bot itself tells its creator it's ready, once (the manager stays quiet)
    n_ready = lambda: [m for m in tg.by("1000", "sendMessage") if m["chat_id"] == "42" and m["text"].startswith("🟢 @bot2001 is ready")]
    assert not n_ready()
    # one session answers every chat of the bot: setup names the bot, and the owner's DM is that session's from the start
    out = _mcp(base, tok42, "tools/call", {"name": "router_setup", "arguments": {"session_id": "session_A"}})["result"]["content"][0]["text"]
    head = out.split("\nENVIRONMENT ")[0]
    assert head == 'RUNNING @bot2001\nTITLE "Telegram Claude (@bot2001)"', out   # the session names itself
    assert "update_environment" in out and "\nAPP telegram: " in out, out   # then the environment card, and the bot's app
    ne = next(t for t in t1.tools() if t["name"] == "next_events")
    assert "you answer every chat of it yourself" in ne["description"] and "next_events" in app.INSTRUCTIONS
    assert len(app.INSTRUCTIONS) < 1500   # the instructions stay short: each role's guide is in its tool's description
    assert t1.R.state.route("42")["id"] == "session_A"
    again = _mcp(base, tok42, "tools/call", {"name": "router_setup", "arguments": {"session_id": "session_A"}})["result"]["content"][0]["text"]
    assert again.splitlines()[0] == "ALREADY_RUNNING @bot2001", again    # setup pasted again in the same session: nothing to create
    assert not n_ready()
    mine = [m["text"] for m in tg.by("2001", "sendMessage") if m["chat_id"] == "42"]
    assert mine[-1] == "🟢 I'm ready. Claude is listening: say hi!" and mine.count(mine[-1]) == 1

    # a stranger who finds the bot can't use it: it's its creator's (they get no answer, and no event)
    stranger = {"update_id": 4, "message": {"message_id": 9, "date": int(time.time()), "chat": {"id": 999, "type": "private"},
                                            "from": {"id": 999, "first_name": "Eve"}, "text": "/start"}}
    code, _, _ = _post(f"{base}/tg/2001/{t1.webhook_path}", json.dumps(stranger).encode(),
                       {"X-Telegram-Bot-Api-Secret-Token": t1.webhook_secret, "Content-Type": "application/json"})
    assert code == 200 and t1.owner() == "42"
    assert not [m for m in tg.by("2001", "sendMessage") if m["chat_id"] == "999"]
    # the owner's /start is only the help text (2002 sees nothing), and a normal DM becomes an event for its router
    code, _, _ = _post(f"{base}/tg/2001/{t1.webhook_path}", json.dumps(dm).encode(),
                       {"X-Telegram-Bot-Api-Secret-Token": t1.webhook_secret, "Content-Type": "application/json"})
    assert code == 200 and t1.owner() == "42" and t2.owner() == "43"
    start = [m["text"] for m in tg.by("2001", "sendMessage") if m["chat_id"] == "42"][-1]
    assert start == "🟢 Claude is listening: say hi!", start   # short, and names the agent
    hi = dict(dm, update_id=6, message=dict(dm["message"], message_id=2, text="hello"))
    _post(f"{base}/tg/2001/{t1.webhook_path}", json.dumps(hi).encode(),
          {"X-Telegram-Bot-Api-Secret-Token": t1.webhook_secret, "Content-Type": "application/json"})

    # MCP: each token reaches only its own bot
    assert _post(f"{base}/mcp", b"{}")[0] == 401
    init = _mcp(base, tok42, "initialize", {"protocolVersion": "2025-11-25"})
    assert "router" in init["result"]["instructions"] and "next_events" in init["result"]["instructions"]
    tools = _mcp(base, tok42, "tools/list")["result"]["tools"]; names = {t["name"] for t in tools}
    assert {"next_events", "send", "skip", "claim", "set_group_photo", "router_setup"} <= names
    assert not names & {"forward_worker_message", "route_set", "route_replace", "worker_lost", "size_check"}
    assert all(t.get("title") and all(h in t["annotations"] for h in ("readOnlyHint", "destructiveHint", "openWorldHint")) for t in tools), "every tool needs a title and all three hints"
    opens = {t["name"] for t in tools if t["annotations"]["openWorldHint"]}
    assert {"send", "react"} <= opens and not opens & {"next_events", "bots", "fetch_image"}, opens
    guide = next(t["description"] for t in tools if t["name"] == "next_events")   # "connect another agent": this server's link
    another = next(l for l in guide.splitlines() if "connect another agent" in l)
    assert "https://cloud.test/setup.md" in another and "mcp.useswitchboard.chat" not in another

    # the list-only token (directory health checks): initialize and the same tool list, nothing else
    info = _mcp(base, "list-only-test", "initialize", {"protocolVersion": "2025-11-25"})["result"]["serverInfo"]
    assert info["name"] == "switchboard" and info["icons"] == [{"src": "https://cloud.test/icon.png", "mimeType": "image/png", "sizes": ["256x256"]}]
    for icon_path in ("/icon.png", "/favicon.ico"):   # the connector's icon, where apps look for it
        r = urllib.request.urlopen(f"{base}{icon_path}")
        assert r.headers["Content-Type"] == "image/png" and r.read().startswith(b"\x89PNG\r\n\x1a\n"), icon_path
        h = urllib.request.urlopen(urllib.request.Request(f"{base}{icon_path}", method="HEAD"))   # directories check it with HEAD
        assert h.status == 200 and h.headers["Content-Type"] == "image/png" and h.headers["Content-Length"] == r.headers["Content-Length"] and not h.read(), icon_path
        for resp in (r, h):   # other sites load it, in CORS mode too (Claude's directory)
            assert resp.headers["Access-Control-Allow-Origin"] == "*" and resp.headers["Cross-Origin-Resource-Policy"] == "cross-origin", icon_path
    # the same tools (its bots guide covers every app: it has no sign-in's app)
    assert [t["name"] for t in _mcp(base, "list-only-test", "tools/list")["result"]["tools"]] == [t["name"] for t in tools]
    sends = len(tg.by("2001", "sendMessage"))
    refused = _mcp(base, "list-only-test", "tools/call", {"name": "reply", "arguments": {"chat_id": "42", "text": "hi"}})
    assert refused["error"]["message"] == "this token can only list tools" and len(tg.by("2001", "sendMessage")) == sends
    assert _mcp(base, "list-only-test", "resources/list")["error"]["code"] == -32001
    assert _post(f"{base}/mcp", b"{}", {"Authorization": "Bearer list-only-tes"})[0] == 401   # a near miss is just a bad token
    # the first call asks for the session's MCP_TOOL_TIMEOUT; without it, waits stay under Claude Code's 60 s cut
    first = _mcp(base, tok42, "tools/call", {"name": "next_events", "arguments": {}})["result"]["content"][0]["text"]
    assert first.startswith("CHECK_TIMEOUT") and "mcp_tool_timeout" in first, first
    # the command to run is in the connector's own text (instructions and next_events' description), never in a result
    assert "echo" not in first and "Bash" not in first, first
    ne = next(t for t in t1.tools() if t["name"] == "next_events")
    assert "echo ${MCP_TOOL_TIMEOUT:-0}" in ne["description"]
    tm = app.bot_mod if hasattr(app, "bot_mod") else sys.modules["server.bot"]
    t1.set_client_timeout("0")
    assert t1.wait_limit() == tm.WAIT_SHORT and not t1.needs_timeout_check()
    with t1.R.state.editing(tm.TIMEOUT_FILE) as x: x["at"] -= tm.RECHECK_S + 1
    assert t1.needs_timeout_check()            # short waits: asked again later, so a changed variable is picked up
    t1.set_client_timeout("2400000")
    assert t1.wait_limit() == tm.WAIT_MAX and not t1.needs_timeout_check()
    with t1.R.state.editing(tm.TIMEOUT_FILE) as x: x["at"] -= tm.RECHECK_S + 1
    assert not t1.needs_timeout_check()        # long waits: nothing to check
    t1.call_was_cut(61)                        # Claude Code ended a call early after all
    assert t1.needs_timeout_check() and t1.wait_limit() == tm.WAIT_SHORT
    r42 = _mcp(base, tok42, "tools/call", {"name": "next_events", "arguments": {"wait_s": 2, "mcp_tool_timeout": "2400000"}})["result"]["content"][0]["text"]
    r43 = _mcp(base, tok43, "tools/call", {"name": "next_events", "arguments": {"wait_s": 1, "mcp_tool_timeout": "2400000"}})["result"]["content"][0]["text"]
    assert r42.startswith('APP telegram: ') and '\nANSWER\nCHAT 42 ' in r42 and "hello" in r42, r42   # the bot's app, then the batch     # bot 2001 has the DM waiting for its session
    assert r43 == "NO ACTIONS", r43            # bot 2002 has nothing
    # a session answers only chats that reached its own bot
    bad = _mcp(base, tok43, "tools/call", {"name": "send", "arguments": {"chat": "42", "text": "x"}})["result"]
    assert bad.get("isError") and "hasn't written to this bot" in bad["content"][0]["text"], bad
    sent = _mcp(base, tok42, "tools/call", {"name": "send", "arguments": {"chat": "42", "text": "hi Ann"}})["result"]
    assert not sent.get("isError"), sent
    assert set(t1.R.state.read_json("routes.json", {})) == {"42"} and not t2.R.state.read_json("routes.json", {})

    # the watchdog tells the owner once per outage that the agent stopped, even across a restart (state, not memory),
    # and says once when it's back; a later outage of the same session is told again
    assert t1.R.state.read_json(t1.R.state.ROUTER, {}).get("session_id")
    def alerts(): return [m for m in tg.by("2001", "sendMessage") if m["chat_id"] == "42" and m["text"].startswith(("⚠️ Your Claude", "✅ Your Claude"))]
    saved_poll = t1.last_poll
    t1.last_poll = time.time() - 3600
    t1.R.messenger.mark_typing("42")   # a DM the agent never answered: typing and Thinking… are up
    assert os.listdir(t1.R.config.TYP)
    t1._watchdog_tick(); t1._watchdog_tick()
    assert [m["text"][:1] for m in alerts()] == ["⚠"]
    assert not os.listdir(t1.R.config.TYP)   # cleared before the alert: no "Still working…" over it
    t1.watch = {"since": time.time()}   # as after a restart
    t1._watchdog_tick()
    assert len(alerts()) == 1
    t1.last_poll = time.time(); t1._watchdog_tick(); t1._watchdog_tick()
    assert [m["text"][:1] for m in alerts()] == ["⚠", "✅"]
    t1.last_poll = time.time() - 3600; t1._watchdog_tick(); t1._watchdog_tick()
    assert [m["text"][:1] for m in alerts()] == ["⚠", "✅", "⚠"]
    t1.last_poll = saved_poll

    # the owner of bot 2002 deletes it in BotFather: the server forgets it, its token stops working, 2001 is untouched
    assert not app.AUTH.bot_deleted("2002")
    tg.deleted.add("2002")
    assert app.AUTH.bot_deleted("2002")
    app.forget_bot("2002")
    assert set(app.BOTS) == {"2001"} and "2002" not in app._registry() and t2.stopped
    assert app.AUTH.check(f"Bearer {tok43}") is None and app.AUTH.check(f"Bearer {tok42}") == ("42", "2001")
    assert app.AUTH.creator("2002") is None and not os.path.exists(t2.dir)
    assert _post(f"{base}/tg/2002/{t2.webhook_path}", b"{}")[0] == 404
    # an id that names a path outside bots/ never reaches the disk
    for bad in ("..", "../_cloud", "a/b", "", "wa/../.."):
        try: app._bot_dir(bad); raise AssertionError(bad)
        except ValueError: pass
    assert app.start_telegram_bot("..") is None and app.start_whatsapp_bot("wa/../..") is None
    app.forget_bot("../_cloud")
    assert os.path.isdir(app.CLOUD_DIR)
    assert _post(f"{base}/mcp", b"{}", {"Authorization": f"Bearer {tok43}"})[0] == 401
    srv.shutdown()


def _run_entry():
    tg = FakeTG(); d = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
    env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
               CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
    os.environ.clear(); os.environ.update(env)
    app = load_app("cloud_app_entry")
    os.makedirs(app.CLOUD_DIR, exist_ok=True); app.boot()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    hdr = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}
    mgr = lambda u: _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(u).encode(), hdr)
    sent = lambda: tg.by("1000", "sendMessage")

    # 1. someone opens the manager bot on its own: a Create button that opens Telegram's create dialog
    mgr({"update_id": 1, "message": {"chat": {"id": 50, "type": "private"}, "from": {"id": 50}, "text": "/start"}})
    btn = json.loads(sent()[-1]["reply_markup"])["inline_keyboard"][0][0]
    assert btn["url"].startswith("https://t.me/newbot/bot1000/switchboard_") and btn["url"].endswith("_bot?name=Switchboard")
    assert "Switch to A version" in sent()[-1]["text"]   # Telegram Web K can't open the button's link
    n = len(sent())
    mgr({"update_id": 2, "message": {"chat": {"id": 50, "type": "private"}, "from": {"id": 50}, "managed_bot_created": {}}})
    assert len(sent()) == n   # service messages get no reply

    # 2. connector first, no bot yet: the sign-in waits while they create one; creating it connects it, no Approve step
    code, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [CB]}).encode(), {"Content-Type": "application/json"})
    cid = json.loads(reg)["client_id"]
    v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": CB, "code_challenge": ch,
                                "code_challenge_method": "S256", "state": "s"})
    page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
    nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
    assert f'href="https://t.me/bot1000?start=login_{nonce}"' in page
    poll = lambda: json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())
    mgr({"update_id": 3, "message": {"chat": {"id": 50, "type": "private"}, "from": {"id": 50}, "text": f"/start login_{nonce}"}})
    assert sent()[-1]["text"].startswith("Let's create a new Telegram bot for Claude") and poll()["status"] == "waiting_bot"
    mgr({"update_id": 4, "managed_bot": {"user": {"id": 50}, "bot": {"id": 3001, "username": "bot3001"}}})
    _until(lambda: "3001" in app.BOTS)
    time.sleep(0.3)
    assert not [m["text"] for m in sent()[n:] if m["chat_id"] == "50" and not m["text"].startswith("Let's create")]   # the manager stays quiet
    assert not any("Approve" in m.get("reply_markup", "") for m in sent()[n:])   # no separate approval
    assert not any("add a custom connector" in m["text"] for m in sent()[n:])   # no "add the connector" step: it's under way
    # Telegram opens the new bot and sends /start: it says what's happening and where to go
    t3 = app.BOTS["3001"]
    _post(f"{base}/tg/3001/{t3.webhook_path}", json.dumps({"update_id": 1, "message": {"message_id": 1, "date": int(time.time()),
          "chat": {"id": 50, "type": "private"}, "from": {"id": 50}, "text": "/start"}}).encode(),
          {"X-Telegram-Bot-Api-Secret-Token": t3.webhook_secret, "Content-Type": "application/json"})
    hi = tg.by("3001", "sendMessage")[-1]["text"]
    assert hi == "⏳ Almost there: go back to Claude and say: done. I'll message you here when I'm ready.", hi
    # the bot said so on its own as soon as it was created (a /start sent before its webhook never reaches it): once
    assert [m["text"] for m in tg.by("3001", "sendMessage")].count(hi) == 1
    go = poll()["go"]
    c = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
    st, _, tok = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": c, "client_id": cid,
                                                              "redirect_uri": CB, "code_verifier": v}).encode(),
                       {"Content-Type": "application/x-www-form-urlencoded"})
    assert st == 200 and app.AUTH.check("Bearer " + json.loads(tok)["access_token"]) == ("50", "3001")

    assert not any("MCP_TOOL_TIMEOUT" in m["text"] or "To finish setting up" in m["text"] for m in sent())   # the bot said it, once

    # the setup page: one link to paste into either agent, with this server's connector URL and manager bot
    resp = urllib.request.urlopen(f"{base}/setup.md")
    md = resp.read().decode()
    assert resp.headers["Content-Type"].startswith("text/markdown") and resp.headers["X-Robots-Tag"] == "noindex"
    assert "`https://cloud.test/mcp`" in md and "@bot1000" in md and "{{" not in md
    assert "(https://cloud.test/claude)" in md and 'search for "Switchboard Chat"' in md and "customize/connectors" not in md   # Claude: the directory listing, through /claude
    import http.client
    c = http.client.HTTPConnection(base.split("//")[1]); c.request("GET", "/claude"); r = c.getresponse()
    # the directory's listing connects to the hosted server: this one (not hosted) shows its own address instead
    body = r.read().decode()
    assert r.status == 200 and "Add custom connector" in body and 'data-copy="https://cloud.test/mcp"' in body
    # an address the server doesn't have: a browser gets the website's 404 (the unplugged jack), anything else a bare 404
    c.request("GET", "/no-such-page", headers={"Accept": "text/html"}); r = c.getresponse(); body = r.read().decode()
    assert r.status == 404 and "Nothing is plugged in here" in body and "/assets/unplugged.js" in body
    c.request("GET", "/no-such-page"); r = c.getresponse(); assert r.status == 404 and r.read() == b""
    old, app.PUBLIC = app.PUBLIC, app.HOSTED   # the hosted server: Claude's connector directory
    try:
        c = http.client.HTTPConnection(base.split("//")[1]); c.request("GET", "/claude"); r = c.getresponse()
        assert r.status == 302 and r.getheader("Location") == app.CLAUDE_LISTING
        c = http.client.HTTPConnection(base.split("//")[1]); c.request("GET", "/duet"); r = c.getresponse()
        assert r.status == 302 and r.getheader("Location") == app.DUET_LISTING
    finally: app.PUBLIC = old
    # the short page: which agent, the connector, rules (the environment card comes with router_setup's result)
    assert "## 1. Which agent are you?" in md and "## 2. The connector" in md and "Grok Bot" in md and "update_environment" not in md

    # 3. with a bot, opening the manager bot again shows it and the connector URL
    mgr({"update_id": 6, "message": {"chat": {"id": 50, "type": "private"}, "from": {"id": 50}, "text": "hi"}})
    assert "@bot3001" in sent()[-1]["text"] and "https://cloud.test/mcp" in sent()[-1]["text"]

    # 3b. user 50 now has a Claude bot. Signing in from Grok Bot creates another bot: the Claude one isn't offered,
    #     and can't be taken with a forged tap. Signing in from Claude again offers it for reconnecting.
    def login(cb, uid, upd):
        _, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [cb]}).encode(), {"Content-Type": "application/json"})
        q = urllib.parse.urlencode({"response_type": "code", "client_id": json.loads(reg)["client_id"], "redirect_uri": cb,
                                    "code_challenge": ch, "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        mgr({"update_id": upd, "message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": f"/start login_{nonce}"}})
        return nonce, pg, sent()[-1]
    nonce, pg, msg = login(GROK_CB, 50, 20)
    assert msg["text"].startswith("Let's create a new Telegram bot for Grok Bot") and "bot3001" not in msg["reply_markup"]
    mgr({"update_id": 21, "callback_query": {"id": "c", "data": f"ok:{nonce}:3001", "from": {"id": 50}, "message": {"chat": {"id": 50}, "message_id": 9}}})
    assert json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["status"] == "waiting_bot"
    nonce, pg, msg = login(CB, 50, 22)
    assert msg["text"].startswith("Connect Claude to your bot") and json.loads(msg["reply_markup"])["inline_keyboard"][0][0]["text"] == "✅ Use @bot3001"
    assert "This sign-in is for the app at claude.ai. Do this only if you just started it from Claude yourself" in msg["text"]
    mgr({"update_id": 23, "callback_query": {"id": "c", "data": f"ok:{nonce}:3001", "from": {"id": 50}, "message": {"chat": {"id": 50}, "message_id": 9}}})
    assert json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["status"] == "waiting_bot"
    assert tg.by("1000", "editMessageText")[-1]["text"].startswith("Connect @bot3001 to the app at claude.ai?")
    mgr({"update_id": 24, "callback_query": {"id": "c", "data": f"go:{nonce}:3001", "from": {"id": 50}, "message": {"chat": {"id": 50}, "message_id": 9}}})
    assert json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["status"] == "approved"   # the second tap was the approval
    assert tg.by("1000", "editMessageText")[-1]["text"] == ("✅ Claude is connected to @bot3001.\n\nGo back to Claude "
        "to finish (if it's waiting, say: done). @bot3001 will message you when it's ready.")   # what's next

    # 4. the same from Grok Bot: its sign-in names Grok Bot, and there's no extra step to take
    code, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [GROK_CB]}).encode(), {"Content-Type": "application/json"})
    q = urllib.parse.urlencode({"response_type": "code", "client_id": json.loads(reg)["client_id"], "redirect_uri": GROK_CB,
                                "code_challenge": ch, "code_challenge_method": "S256", "state": "s"})
    page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
    assert "Plug the cord into <b>Telegram</b> to connect Grok Bot." in page
    # no button: Telegram in the scene is the link (plug the cord into it, or tap it)
    assert '<a id="tg-link" data-plug href="https://t.me/bot1000?start=login_' in page and 'class="btn"' not in page
    nonce = page.split("start=login_")[1].split('"')[0]
    # Telegram Desktop launched from closed opened without the bot's chat, no app, or t.me's "Open in Web" picked Web K
    # (it can't create bots): a hidden hint with the same link again first, then the sign-in in Telegram Web A
    web = "https://web.telegram.org/a/#?tgaddr=tg%3A%2F%2Fresolve%3Fdomain%3Dbot1000%26start%3Dlogin_" + nonce
    assert ("data-tg-web hidden><span data-tg-q>Didn't work?</span> <span data-tg-again>"
            f'<a href="https://t.me/bot1000?start=login_{nonce}" data-tg-app target="_blank" rel="noopener">Open again</a>'
            f' · </span><a href="{web}" data-tg-webl target="_blank" rel="noopener">Telegram Web</a></p>') in page
    mgr({"update_id": 7, "message": {"chat": {"id": 60, "type": "private"}, "from": {"id": 60}, "text": f"/start login_{nonce}"}})
    assert sent()[-1]["text"].startswith("Let's create a new Telegram bot for Grok Bot")
    btn = json.loads(sent()[-1]["reply_markup"])["inline_keyboard"][0][0]
    assert btn["url"].startswith("https://t.me/newbot/bot1000/grokbot_") and btn["url"].endswith("_bot?name=GrokBot")
    mgr({"update_id": 8, "managed_bot": {"user": {"id": 60}, "bot": {"id": 3002, "username": "bot3002"}}})
    _until(lambda: "3002" in app.BOTS)
    time.sleep(0.3)
    msgs = [m["text"] for m in sent() if m["chat_id"] == "60"]
    assert not msgs[-1].startswith("✅") and "Let's create" in msgs[-1]
    # the manager says nothing more: Telegram opens the new bot, and the bot itself says what's next
    assert not any("is created" in t or "To finish setting up" in t for t in msgs), msgs

    # 5. a bot created from Telegram alone: the next steps name every agent
    mgr({"update_id": 9, "managed_bot": {"user": {"id": 70}, "bot": {"id": 3003, "username": "bot3003"}}})
    _until(lambda: any(m["chat_id"] == "70" for m in sent()))
    ready = [m["text"] for m in sent() if m["chat_id"] == "70"][-1]
    assert ready.startswith("🤖 @bot3003 is created. Now connect it to your agent.") and "ready to talk" in ready
    for agent in ("Claude Code", "Claude Duet", "ChatGPT", "Codex", "Dots", "Grok Bot", "Grok Build", "Muse"): assert agent in ready, agent
    assert "\nSet up https://cloud.test/setup.md\n" in ready
    srv.shutdown()


def _until(cond):
    for _ in range(100):
        if cond(): return
        time.sleep(0.1)
    raise AssertionError("timed out")


def _run_forget():
    """CLOUD_FORGET deletes the named bots at boot (a Telegram bot and a WhatsApp agent) and keeps the rest."""
    tg = FakeTG(); d = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
    env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
               CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
               CLOUD_FORGET=" 3001, wa77 ,")
    os.environ.clear(); os.environ.update(env)
    app = load_app("cloud_app_forget")
    os.makedirs(app.CLOUD_DIR, exist_ok=True)
    for bid in ("3001", "3002", "wa77"):
        app._register(bid); os.makedirs(os.path.join(app.BASE, "bots", bid))
    app._wa_note("77", "wa77"); app._wa_note("78", "wa78")
    with open(app.AUTH.file, "w") as f:
        json.dump({"creators": {"3001": "5", "3002": "6"}, "agents": {"3001": "Claude", "wa77": "Claude"},
                   "tokens": {"h1": {"bot": "3001"}, "h2": {"bot": "3002"}, "h3": {"bot": "wa77"}}}, f)
    app.boot()
    try:
        assert set(app.BOTS) == {"3002"} and set(app._registry()) == {"3002"}
        assert app._wa_agents() == {"78": "wa78"}
        assert app.AUTH.creator("3001") is None and app.AUTH.creator("3002") == "6"
        # tokens from before grants were migrated: each now has a grant holding its bot, and only 3002's is left
        d_ = app.AUTH._load()
        assert {b for t in d_["tokens"].values() for b in d_["grants"][t["grant"]]["bots"]} == {"3002"}
        assert not os.path.exists(os.path.join(app.BASE, "bots", "3001")) and not os.path.exists(os.path.join(app.BASE, "bots", "wa77"))
    finally:
        for t in app.BOTS.values(): t.stop()



def _run_parallel_boot():
    """A deploy's boot checks and starts the bots BOOT_THREADS at a time, not one after another, and doesn't wait for
    their menus: the old server answers 503 until the new one is up, so a slow call per bot must not add up."""
    tg = FakeTG(); d = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
    env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
               CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", CLOUD_BOOT_THREADS="4")
    os.environ.clear(); os.environ.update(env)
    app = load_app("cloud_app_parallel_boot")
    os.makedirs(app.CLOUD_DIR, exist_ok=True)
    ids = [str(4001 + i) for i in range(8)]
    for bid in ids: app._register(bid)
    tg.deleted = {ids[-1]}   # its owner deleted it: forgotten, the rest started
    lock, now, most, calls = threading.Lock(), [0], {"token": 0}, []

    def slow(kind, fn):
        def call(bid):
            with lock: now[0] += 1; most[kind] = max(most[kind], now[0]); calls.append(bid)
            try: time.sleep(0.2); return fn(bid)
            finally:
                with lock: now[0] -= 1
        return call
    app.AUTH.managed_token = slow("token", app.AUTH.managed_token)
    menus = threading.Event()   # held: a bot's menus come after its webhook, and boot doesn't wait for them
    real_menu = app.TelegramBot._refresh_menu
    app.TelegramBot._refresh_menu = lambda self, force=False: (menus.wait(10), real_menu(self, force))
    t0 = time.time()
    app.boot()
    took = time.time() - t0
    try:
        assert set(app.BOTS) == set(ids[:-1]) and set(app._registry()) == set(ids[:-1]), (set(app.BOTS), app._registry())
        assert most == {"token": 4}, most   # 8 bots, 4 at a time
        assert sorted(calls) == ids, calls   # one token call a bot: it also says whether the bot was deleted
        assert took < 8 * 0.2, took   # one after another: 0.2 s for each token
        assert not [c for c in tg.calls if c[1] == "setMyCommands" and c[0] in ids]   # boot ended with every menu still to send
        menus.set()
        for t in app.BOTS.values(): t.setup_done.join(10)
        assert {c[0] for c in tg.calls if c[1] == "setMyCommands" and c[0] in ids} == set(ids[:-1])
        # a bot started twice at once is still one bot (its own lock)
        t = app.BOTS[ids[0]]
        app.forget_bot(ids[1])
        got = app._each(app.start_telegram_bot, [ids[0], ids[0], ids[1], ids[1]])
        assert got[ids[0]] is t and ids[1] in app.BOTS
        assert len({id(x) for x in app._each(lambda _: app.start_telegram_bot(ids[2]), range(4)).values()}) == 1
    finally:
        menus.set(); app.TelegramBot._refresh_menu = real_menu
        for t in app.BOTS.values(): t.stop()


if __name__ == "__main__":
    unittest.main()
