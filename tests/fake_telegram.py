"""A fake Telegram Bot API for tests (stdlib HTTP server). Never talks to the real API."""
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

FAKE_TOKEN = f"123456:FAKE-test-token-{os.getpid()}"   # its own in each process: harness/poller.py looks on the whole computer for another poller of its token
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo root


TIME_SCALE = 0.1   # the relay's fixed waits (JOIN_WAIT, typing refresh, retries) run 10x faster under test: RELAY_TIME_SCALE


def clean_env(**extra):
    """os.environ without any real Telegram/relay settings, plus a FAKE token and `extra`."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_"))}
    env.update(TELEGRAM_BOT_TOKEN=FAKE_TOKEN, RELAY_MESSENGER="telegram", RELAY_PLATFORM="claude",   # named: no defaults
               RELAY_CA_BUNDLE="/nonexistent", RELAY_TIME_SCALE=str(TIME_SCALE))
    env.update(extra)
    return env


class FakeTelegram(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls = []; self.updates = []; self.mid = 1000; self.lock = threading.Lock()
        self.last_pushed = 0    # the highest update_id pushed so far (see Proc.no_channel)
        self.fail = {}          # method -> (http_code, description): always fail that method
        self.rich = True        # False: sendRichMessage is rejected (exercise the HTML fallback)
        self.profile = {"description": "", "short_description": ""}   # what getMyDescription / getMyShortDescription return
        self.me = {}            # extra getMe fields, e.g. {"can_read_all_group_messages": False} for privacy mode on
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @property
    def base(self): return f"http://127.0.0.1:{self.server_address[1]}"

    def handle_error(self, request, client_address): pass  # clients killed mid-poll (broken pipe) are expected

    def find(self, method):
        """Calls of method; "reply" is an agent's reply, rich or (with no Markdown in it) plain."""
        return [p for m, p in self.calls if m == method or method == "reply" and is_reply(m, p)]

    def methods(self): return [m for m, _ in self.calls]

    def first(self, method):
        """Where the first call of method is in self.calls (method "reply": see find)."""
        return next(i for i, (m, p) in enumerate(self.calls) if m == method or method == "reply" and is_reply(m, p))

    def push(self, *updates):
        with self.lock:
            self.updates.extend(updates)
            self.last_pushed = max([self.last_pushed] + [u.get("update_id", 0) for u in updates])

    def wait_for(self, method, n=1, timeout=8):
        end = time.time() + timeout
        while len(self.find(method)) < n and time.time() < end: time.sleep(0.05)
        return self.find(method)


def is_reply(method, p):
    """An agent's reply: sendRichMessage, or a sendMessage with no parse_mode (a reply with no Markdown in it)."""
    return method == "sendRichMessage" or method == "sendMessage" and not p.get("parse_mode")


def reply_text(p):
    """A reply's text: a rich message's Markdown, or a plain message's text."""
    return json.loads(p["rich_message"])["markdown"] if "rich_message" in p else p["text"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, code, obj=None, raw=None):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def err(self, code, desc):
        return self.reply(code, {"ok": False, "error_code": code, "description": desc})

    def do_GET(self):
        assert self.path.startswith(f"/file/bot{FAKE_TOKEN}/"), self.path
        self.reply(200, raw=b"\xff\xd8fakejpeg")

    def do_POST(self):
        srv = self.server; tok, method = self.path.split("/")[1:3]
        assert tok == f"bot{FAKE_TOKEN}", self.path
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.headers.get("Content-Type", "").startswith("multipart/"):
            p = {"_multipart": body}
        else:
            p = {k: v[0] for k, v in parse_qs(body.decode(), keep_blank_values=True).items()}
        with srv.lock: srv.calls.append((method, p))
        if method in srv.fail:
            return self.err(*srv.fail[method])
        if method == "getUpdates":
            with srv.lock: ups, srv.updates = srv.updates, []
            if not ups: time.sleep(0.2)
            return self.reply(200, {"ok": True, "result": ups})
        if method == "getMe": return self.reply(200, {"ok": True, "result": {"id": 999, "is_bot": True, "username": "testbot", **srv.me}})
        if method == "getChatMember": return self.reply(200, {"ok": True, "result": {"status": "administrator", "custom_title": "Helper", "can_change_info": True}})
        if method == "getMyDescription": return self.reply(200, {"ok": True, "result": {"description": srv.profile["description"]}})
        if method == "getMyShortDescription": return self.reply(200, {"ok": True, "result": {"short_description": srv.profile["short_description"]}})
        if method == "getFile": return self.reply(200, {"ok": True, "result": {"file_path": "photos/x.jpg"}})
        if method == "sendRichMessage" and not srv.rich:
            return self.err(400, "Bad Request: method not supported")
        if method in ("sendMessage", "editMessageText") and p.get("parse_mode") == "HTML" and "<b" in p.get("text", "") and "</b>" not in p.get("text", ""):
            return self.err(400, "Bad Request: can't parse entities")
        if method == "sendMessage" and len(p.get("text", "")) > 4096:
            return self.err(400, "Bad Request: message is too long")
        if method in ("sendMessage", "sendRichMessage", "sendPhoto", "sendDocument"):
            with srv.lock: srv.mid += 1; mid = srv.mid
            return self.reply(200, {"ok": True, "result": {"message_id": mid}})
        return self.reply(200, {"ok": True, "result": True})
