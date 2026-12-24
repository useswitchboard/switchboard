"""Standalone reviewer sandbox. Never imported by the production server."""
import html
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from transport import BOT, MANAGER, OWNER, Chat

HERE = Path(__file__).resolve().parent
CALLBACK = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]+")
SESSION_SECONDS = 24 * 3600
TOOLS = {"router_setup", "bots", "next_events", "fetch_image", "fetch_file", "send", "progress", "skip"}


def start():
    public = os.environ.get("REVIEW_URL", "").rstrip("/")
    port = int(os.environ.get("PORT", "8766"))
    local = public == f"http://127.0.0.1:{port}"
    if not local and (not re.fullmatch(r"https://[a-z0-9.-]+", public) or
                      urlsplit(public).hostname in ("mcp.useswitchboard.chat", "useswitchboard.chat")):
        sys.exit("Set REVIEW_URL to the isolated HTTPS origin or http://127.0.0.1:8766")
    password = os.environ.get("REVIEW_PASSWORD", "").encode()
    if len(password) < 24:
        sys.exit("Set a unique random REVIEW_PASSWORD of at least 24 characters")
    bridge = os.environ.get("REVIEW_GATEWAY_KEY", "")
    if bridge and (not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", bridge) or bridge.encode() == password):
        sys.exit("Set a separate random REVIEW_GATEWAY_KEY")
    if "server.app" in sys.modules or any(k.startswith(("CLOUD_", "DATABASE_", "TELEGRAM_", "RELAY_", "MANAGER_BOT_"))
                                          for k in os.environ):
        sys.exit("Refusing shared server configuration. Run in a dedicated environment.")
    os.umask(0o077)
    # Exit via the context managers on normal service shutdown.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    chat = Chat()
    state = tempfile.TemporaryDirectory(prefix="switchboard-review-", dir="/tmp")
    db = os.environ.get("REVIEW_DATABASE_URL", "")
    key = os.environ.get("REVIEW_SNAPSHOT_KEY", "")
    if db or key:
        uri = urlsplit(db)
        if not (bridge and len(key) >= 32 and key != bridge and key.encode() != password
                and uri.scheme == "postgresql" and (uri.hostname or "").endswith(".neon.tech")
                and uri.username == "review_owner" and uri.path == "/switchboard_review"
                and parse_qs(uri.query).get("sslmode") == ["require"]):
            sys.exit("Expected isolated review database, gateway and independent snapshot key")
        # The manager token also authenticates a deployment handover.
        for n in chat.tokens:
            chat.tokens[n] = f"{n}:" + hmac.digest(key.encode(), f"review-bot:{n}".encode(), "sha256").hex()
        chat.seq = time.time_ns() // 1_000_000
    os.environ.clear()
    if db:
        os.environ.update(DATABASE_URL=db, CLOUD_KEY_SECRET=key)
    os.environ.update(CLOUD_STATE_DIR=state.name, CLOUD_PUBLIC_URL=public, RELAY_SHARE="0",
                      TELEGRAM_API_BASE=f"http://127.0.0.1:{chat.server_port}",
                      MANAGER_BOT_TOKEN=chat.tokens[MANAGER])
    sys.path.insert(0, str(HERE.parent))
    from server import app as web
    from server.hosted import start as app

    threading.Thread(target=chat.serve_forever, daemon=True).start()
    os.makedirs(app.CLOUD_DIR, exist_ok=True)
    app.boot()
    auth = app.AUTH
    if str(BOT) not in app.BOTS:
        auth.manager_update({"X-Telegram-Bot-Api-Secret-Token": auth.mhook_header},
                            {"update_id": 1, "managed_bot": {"user": {"id": OWNER, "first_name": "Reviewer"},
                                                            "bot": {"id": BOT, "username": f"bot{BOT}"}}})
    for _ in range(200):
        bot = app.BOTS.get(str(BOT))
        if bot and bot.username and str(bot.owner()) == str(OWNER):
            break
        time.sleep(.05)
    else:
        sys.exit("Synthetic bot did not start")
    # Only this process holds the synthetic bot's grant. The gateway never receives its tokens.
    if bridge:
        if not bot.ready():
            bot.set_agent("ChatGPT")
        # Event subscriptions belong to a grant. Issue fresh tokens for the same grant on boot.
        ref = Path(app.CLOUD_DIR) / "review-grant"
        grant = ref.read_text() if ref.exists() else None
        if grant and auth.grant_bots(grant) != [str(BOT)]:
            sys.exit("Review grant no longer valid. Reset the review database.")
        sandbox = auth._issue("demo-gateway", str(OWNER), "chatgpt", bot=str(BOT), grant=grant)
        if db:
            ref.write_text(auth.grant("Bearer " + sandbox["access_token"])["id"])
            app.persist.save("cloud", force=True)
            print("Review restored live subscriptions:", len(web.EVENTS.live(str(BOT))), flush=True)
    session_file = Path(app.CLOUD_DIR) / "review-sessions.json"
    sessions = json.loads(session_file.read_text()) if db and session_file.exists() else {}

    def session_id(token):
        return hmac.digest(password, b"review-session:" + token.encode(), "sha256").hex()

    def save_sessions():
        if db:
            tmp = session_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(sessions))
            tmp.replace(session_file)
            app.persist.save("cloud", force=True)

    lock = threading.Lock()
    cookie = "review" if local else "__Host-review"
    page = (HERE / "chat.html").read_text()
    script = (HERE / "chat.js").read_bytes()

    class Handler(app.H):
        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; connect-src 'self'; "
                             "style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            super().end_headers()

        def session(self):
            for item in self.headers.get("Cookie", "").split(";"):
                name, _, key = item.strip().partition("=")
                if name == cookie:
                    digest = session_id(key)
                    if sessions.get(digest, 0) > time.time():
                        return digest

        def render(self, body, status=200):
            self._send(status, page.replace("{{BODY}}", body).encode(), "text/html; charset=utf-8")

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path in ("/healthz", "/icon.png", "/mcp") or path.startswith("/.well-known/oauth-"):
                return super().do_GET()
            if path == "/chat.js":
                return self._send(200, script, "text/javascript")
            if path == "/messages":
                if not self.session():
                    return self._send(401)
                with chat.lock:
                    data = list(chat.messages)
                return self._json(dict(ready=bot.ready(), messages=data))
            if path == "/" and self.session():
                return self.render((HERE / "conversation.html").read_text())
            if path not in ("/", "/authorize") or (bridge and path == "/authorize"):
                return self._send(404)
            connecting = path == "/authorize"
            if connecting and not CALLBACK.fullmatch(parse_qs(query).get("redirect_uri", [""])[0]):
                return self._send(400, b"Unsupported ChatGPT callback", "text/plain")
            title = "Connect this demo bot to ChatGPT" if connecting else "Sign in to the demo"
            self.render(f"""<h2>{title}</h2>
              <form method="post" action="{html.escape(self.path, quote=True)}">
              <label>Username<input name="username" autocomplete="username" required></label>
              <label>Password<input type="password" name="password" autocomplete="current-password" required></label>
              <button>{title}</button></form>""")

        def do_POST(self):
            path, _, query = self.path.partition("?")
            if db and path == "/_handover":
                return super().do_POST()
            if app.HANDED_OVER.is_set():
                self.close_connection = True
                return self._send(503)
            if bridge and path in ("/register", "/token", "/authorize"):
                self.close_connection = True
                return self._send(404)
            if bridge and path == "/mcp":
                if not secrets.compare_digest(self.headers.get("Authorization", "").encode(),
                                              ("Bearer " + bridge).encode()):
                    self.close_connection = True
                    return self._send(401)
                with lock:
                    if not auth.grant("Bearer " + sandbox["access_token"]):
                        status, renewed = auth.token(json.dumps(dict(grant_type="refresh_token",
                            refresh_token=sandbox["refresh_token"])).encode(), "application/json")
                        if status != 200:
                            self.close_connection = True
                            return self._send(503)
                        sandbox.update(renewed)
                    del self.headers["Authorization"]
                    self.headers["Authorization"] = "Bearer " + sandbox["access_token"]
            if path in ("/mcp", "/register", "/token"):
                return super().do_POST()
            self.close_connection = True
            if path not in ("/", "/authorize", "/send", "/logout"):
                return self._send(404)
            if self.headers.get("Origin") != public:
                return self._send(403)
            limit = 3000000 if path == "/send" else 4096
            size = self.headers.get("Content-Length", "")
            if not size.isdecimal() or len(size) > 8 or int(size) > limit:
                return self._send(413)
            if path in ("/send", "/logout"):
                key = self.session()
                if not key:
                    return self._send(401)
                if path == "/logout":
                    with lock:
                        sessions.pop(key, None)
                        save_sessions()
                    clear = f"{cookie}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
                    return self._send(303, extra={"Location": "/", "Set-Cookie": clear if local else clear + "; Secure"})
                try:
                    body = json.loads(self.rfile.read(int(size)))
                    if not isinstance(body, dict):
                        return self._send(400)
                    status = chat.deliver(bot, body.get("text"), body.get("file"))
                except ValueError:
                    status = 400
                return self._send(status)
            fields = parse_qs(self.rfile.read(int(size)).decode("utf-8", "replace"))
            if not secrets.compare_digest(fields.get("password", [""])[0].encode(), password) or fields.get("username") != ["reviewer"]:
                time.sleep(.5)
                return self.render("<p>Sign-in failed. Go back and try again.</p>", 403)
            location = "/"
            with lock:
                if path == "/authorize":
                    location = self.connect(query)
                    if not location:
                        return self.render("<p>Restart the connection from ChatGPT.</p>", 400)
                now = time.time()
                for k in list(sessions):
                    if sessions[k] <= now:
                        sessions.pop(k, None)
                if len(sessions) >= 32:
                    sessions.pop(next(iter(sessions)), None)
                token = secrets.token_urlsafe(32)
                sessions[session_id(token)] = now + SESSION_SECONDS
                save_sessions()
            value = f"{cookie}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_SECONDS}"
            self._send(303, extra={"Location": location, "Set-Cookie": value if local else value + "; Secure"})

        def connect(self, query):
            # Preserve production client registration, PKCE checks and the one-use code exchange.
            if not CALLBACK.fullmatch(parse_qs(query).get("redirect_uri", [""])[0]):
                return None
            # connect() is serialized. Only this handler creates pending sign-ins.
            existing = set(auth.logins)
            status, _, _ = auth.authorize(query)
            created = set(auth.logins) - existing
            if status != 200 or len(created) != 1:
                return None
            nonce = created.pop()
            secret = auth.logins[nonce]["page"]
            if auth.logins[nonce]["platform"] != "chatgpt":
                return None
            if not auth.approve_bot(nonce, secret, str(BOT), OWNER):
                return None
            bot.set_agent("ChatGPT")
            return auth.poll(urlencode({"nonce": nonce, "page": secret})).get("go")

        def call(self, grant, mid, p, platform):
            if p.get("name") not in TOOLS or grant["bots"] != [str(BOT)]:
                return self._json({"jsonrpc": "2.0", "id": mid, "error": {
                    "code": -32602, "message": "Unavailable in this single-chat demo"}})
            if p["name"] == "router_setup":
                # No external avatar fetches or Telegram account picker in a one-bot simulation.
                args = dict(p.get("arguments") or {})
                for key in ("picture", "request", "take_over"):
                    args.pop(key, None)
                p = dict(p, arguments=args)
                sid = web.chatgpt_session(args.get("session_id"))
                if bot.router_state(sid)[0] == "live":
                    return self._json({"jsonrpc": "2.0", "id": mid, "result": {
                        "isError": True, "content": [{"type": "text", "text": "Use the original demo conversation."}]}})
            return super().call(grant, mid, p, platform)

        def _json(self, obj, extra=None):
            result = obj.get("result") if isinstance(obj, dict) else None
            if isinstance(result, dict) and "tools" in result:
                result["tools"] = [dict(t) for t in result["tools"] if t["name"] in TOOLS]
                for tool in result["tools"]:
                    if tool["name"] == "router_setup":
                        tool["description"] = "Telegram simulation. " + tool["description"]
            super()._json(obj, extra)

    # Keep downloaded attachment copies only for the demo window.
    def expire():
        while True:
            time.sleep(300)
            for path in Path(state.name).glob("bots/*/media/*"):
                try:
                    if path.is_file() and time.time() - path.stat().st_mtime > 3600:
                        path.unlink(missing_ok=True)
                except FileNotFoundError:
                    pass
            with chat.lock:
                for fid, (added, _) in list(chat.files.items()):
                    if time.monotonic() - added > 3600:
                        del chat.files[fid]

    threading.Thread(target=expire, daemon=True).start()
    with state, chat, web.Server(("127.0.0.1" if local else "0.0.0.0", port), Handler) as server:
        print("Review sandbox ready", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    start()
