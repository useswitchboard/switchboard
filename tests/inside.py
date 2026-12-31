"""The server inside the test's own process: load_app imports the server afresh, and a test looks into it and reaches
it over HTTP. Around it are the fakes it talks to (Telegram, a Grok Bot routine). For a test that only needs what users
see, outside.py runs the server as a process of its own; for a bot with its agent set up, use setups.py."""
import importlib, json, os, socket, struct, sys, threading, time, urllib.error, urllib.request
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from fake_telegram import is_reply

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = "https://cloud.test"   # the server's own address in links: it doesn't exist


# ---------------------------------------------------------------- the fakes
class FakeTG(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128   # bots that start together call at once: with the default 5 a busy computer resets some of the calls

    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeH); self.calls = []; self.mids = {}; self.mid = 1; self.lock = threading.Lock(); self.deleted = set()
        self.closed = {}      # chat id -> why Telegram refuses everything sent there (403), as after a block
        self.meanwhile = {}   # method -> what happens elsewhere while Telegram handles that call: f(bot, its parameters)
        self.queue, self.polls, self.moved = {}, {}, threading.Condition()   # for a bot that polls: {bot: its updates}, {bot: its getUpdates calls}
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def handle_error(self, *a): pass

    def by(self, bot, method):
        """Calls of method to bot; "reply" is an agent's reply, rich or plain (see fake_telegram.is_reply)."""
        return [p for b, m, p in self.calls if b == str(bot) and (m == method or method == "reply" and is_reply(m, p))]

    def chat(self, bot, chat):
        """What the person sees in their chat with a bot: {message id: its text and buttons, as last edited}."""
        out = {}
        for b, m, p in list(self.calls):
            if b == str(bot) and p.get("chat_id") == str(chat) and m in ("sendMessage", "editMessageText"):
                out[self.mids[id(p)] if m == "sendMessage" else int(p["message_id"])] = p
            elif b == str(bot) and p.get("chat_id") == str(chat) and m == "editMessageReplyMarkup" and int(p["message_id"]) in out:
                out[int(p["message_id"])] = {**out[int(p["message_id"])], "reply_markup": p.get("reply_markup") or '{"inline_keyboard": []}'}
            elif b == str(bot) and p.get("chat_id") == str(chat) and m == "deleteMessage": out.pop(int(p["message_id"]), None)
        return out

    def push(self, bot, *updates):
        """Updates for a bot that polls. Kept, as Telegram does, until it asks for a later one."""
        with self.moved: self.queue.setdefault(str(bot), []).extend(updates); self.moved.notify_all()

    def get_updates(self, bot, p):
        """(the updates from offset on, None), waiting up to timeout seconds for one; the ones before it are gone. Or, as Telegram, (None, why not): while
        a webhook is set, and when the next getUpdates or a setWebhook comes while this one is open."""
        hooked = lambda: [m for b, m, _ in list(self.calls) if b == bot and m in ("setWebhook", "deleteWebhook")][-1:] == ["setWebhook"]
        with self.moved:
            if hooked(): return None, "Conflict: can't use getUpdates method while webhook is active; use deleteWebhook to delete the webhook first"
            mine = self.polls[bot] = self.polls.get(bot, 0) + 1; self.moved.notify_all()
            new = lambda: [u for u in self.queue.get(bot, []) if u["update_id"] >= int(p.get("offset") or 0)]
            self.queue[bot] = new(); self.moved.wait_for(lambda: new() or self.polls[bot] != mine or hooked(), float(p.get("timeout") or 0))
            if hooked(): return None, "Conflict: terminated by setWebhook request"
            if self.polls[bot] != mine: return None, "Conflict: terminated by other getUpdates request; make sure that only one bot instance is running"
            return new()[:100], None


class FakeH(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        tok, method = self.path.split("/")[1:3]; bot = tok[3:].split(":")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        p = {} if self.headers.get("Content-Type", "").startswith("multipart/") else {k: v[0] for k, v in parse_qs(body.decode()).items()}
        with self.server.lock: self.server.mid += 1; mid = self.server.mid; self.server.mids[id(p)] = mid; self.server.calls.append((bot, method, p))
        self.server.meanwhile.get(method, lambda *a: None)(bot, p)
        res = True
        if method in getattr(self.server, "refuse", ()):   # a test makes Telegram turn this method down
            wait = getattr(self.server, "retry_after", None)   # with a wait: a 429 (Too Many Requests); else a 400 (refuse_why)
            out = json.dumps({"ok": False, "error_code": 429 if wait else 400, "description": "Too Many Requests" if wait else getattr(self.server, "refuse_why", "Bad Request"),
                              **({"parameters": {"retry_after": wait}} if wait else {})}).encode()
            self.send_response(429 if wait else 400); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if p.get("chat_id") in self.server.closed:
            out = json.dumps({"ok": False, "error_code": 403, "description": self.server.closed[p["chat_id"]]}).encode()
            self.send_response(403); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if method == "getManagedBotToken" and p["user_id"] in self.server.deleted:
            out = json.dumps({"ok": False, "error_code": 403, "description": "Forbidden: user is deactivated"}).encode()
            self.send_response(403); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if method == "setWebhook":
            with self.server.moved: self.server.moved.notify_all()
        if method == "getUpdates":
            res, why = self.server.get_updates(bot, p)
            if why:
                out = json.dumps({"ok": False, "error_code": 409, "description": why}).encode()
                self.send_response(409); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if method == "getMe": res = {"id": int(bot), "is_bot": True, "username": f"bot{bot}", "first_name": "Claude",
                                     "can_read_all_group_messages": any(m == "setMySettings" for b, m, _ in self.server.calls if b == bot)}
        elif method == "getWebhookInfo":
            last = next((p.get("url", "") for b, m, p in reversed(self.server.calls) if b == bot and m in ("setWebhook", "deleteWebhook")), "")
            res = {"url": last, "has_custom_certificate": False, "pending_update_count": 0}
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


class Routine(ThreadingHTTPServer):
    """A fake Grok Bot routine webhook: records (Authorization, raw body). checks: what came to check the setup, apart from
    the messages (Grok.check). says: its answer's body. refuses: a text whose messages it answers with a 400."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _RoutineH); self.posts = []; self.checks = []; self.status = 200; self.says = b"{}"; self.refuses = None
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @property
    def url(self): return f"http://127.0.0.1:{self.server_address[1]}/automations/webhook/x"


class _RoutineH(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        (self.server.checks if b"A check of the setup of" in body else self.server.posts).append((self.headers.get("Authorization"), body))
        srv = self.server; no = srv.refuses and srv.refuses.encode() in body
        self.send_response(400 if no else srv.status); self.send_header("Content-Length", str(len(srv.says))); self.end_headers(); self.wfile.write(srv.says)


# ---------------------------------------------------------------- the server, and calling it
class App:
    """The server, its two files as one: a start (server/selfhosted/start.py, or another) and the web server it starts
    (server/app.py). A name is the start's, else the web server's; setting it sets it in each file that has it."""
    __slots__ = ("name", "files")
    def __init__(self, name, *files): object.__setattr__(self, "name", name); object.__setattr__(self, "files", files)
    def __repr__(self): return f"<App {self.name}>"
    def __getattr__(self, name):
        try: return self.__dict__[name]
        except KeyError: raise AttributeError(f"the server has no {name}") from None

    def __setattr__(self, name, value):
        for m in [m for m in self.files if name in vars(m)] or self.files[:1]: setattr(m, name, value)

    @property
    def __dict__(self): return {k: v for m in reversed(self.files) for k, v in vars(m).items()}   # where mock.patch.object looks


def load_app(name, start="server.app"):
    """The web server alone, or with a start, freshly imported. server.* modules read the environment when imported (e.g. the Telegram API
    address), so drop any copy an earlier test in this process loaded, or it would still use that test's fake API."""
    sys.path.insert(0, ROOT)
    for m in [m for m in sys.modules if m == "server" or m.startswith("server.")]:
        del sys.modules[m]
    return App(name, *dict.fromkeys((importlib.import_module(start), sys.modules["server.app"])))


class Clock:
    """The time, for one module of the server: later than it is (ahead, in seconds), and with a loop that waits for turn().
    by_hand: how long that loop sleeps between its turns. Every load_app starts with the real time again."""
    def __init__(self, module, by_hand=None):
        self._real, self.ahead, self._by_hand, self._turns = module.time, 0, by_hand, threading.Semaphore(0); module.time = self

    def __getattr__(self, name): return getattr(self._real, name)
    def time(self): return self._real.time() + self.ahead
    def sleep(self, s): self._turns.acquire() if s == self._by_hand else self._real.sleep(s)
    def turn(self): self._turns.release()


def _post(url, data=b"", headers=None, method="POST"):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e: return e.code, dict(e.headers), e.read()


def _mcp(base, token, method, params=None, at="/mcp", ua=None):
    """One MCP request -> its JSON-RPC message. at: the connector's address (the self-hosted server's holds the key). ua: the app's User-Agent."""
    code, _, body = _post(base + at, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                          {"Authorization": f"Bearer {token}", "Content-Type": "application/json", **({"User-Agent": ua} if ua else {})})
    assert code == 200, (code, body)
    text = body.decode()
    if text.startswith("{"): return json.loads(text)
    return json.loads([l for l in text.splitlines() if l.startswith("data: ")][-1][6:])


def call(base, tok, tool, **args):
    r = _mcp(base, tok, "tools/call", {"name": tool, "arguments": args})["result"]
    return r["content"][0]["text"], r.get("isError", False)


class OpenCall:
    """A tool call that waits, as its app has it: the open answer. pings: how often the server said it's still there; answer:
    the call's text, once it came; text() waits for it."""
    def __init__(self, base, token, tool, at="/mcp", **args):
        c = HTTPConnection(base.split("//")[1], timeout=60)
        c.request("POST", at, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}),
                  {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        self.pings, self.answer, self._sock, self._got = 0, None, c.sock, c.getresponse(); self.headers = self._got.headers
        self._reader = threading.Thread(target=self._read, daemon=True); self._reader.start()

    def _read(self):
        for line in self._got:
            if line == b": ping\n": self.pings += 1
            elif line.startswith(b"data: "): self.answer = json.loads(line[6:])["result"]["content"][0]["text"]

    def text(self): return wait_for(lambda: self.answer, "the call's answer")

    def cut(self):
        """The app goes away, without a goodbye."""
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self._sock.shutdown(socket.SHUT_RDWR); self._reader.join(5); self._got.close(); self._sock.close()


def http(url, data=None, headers=None, method=None, timeout=30):
    """(status, headers, body) of one request; redirects are answers, not followed. A tool that waits keeps its call
    alive, so the whole answer has timeout seconds, too."""
    if isinstance(data, (dict, list)): data, headers = json.dumps(data).encode(), {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data, headers or {}, method=method)
    try:
        with _OPEN.open(req, timeout=timeout) as r:
            got, end = [], time.time() + timeout
            while not got or got[-1]:
                if time.time() > end: raise AssertionError(f"no answer from {url} in {timeout} s")
                got.append(r.read1(65536))
            return r.status, r.headers, b"".join(got)
    except urllib.error.HTTPError as e:
        with e: return e.code, e.headers, e.read()


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


_OPEN = urllib.request.build_opener(_Stay, urllib.request.ProxyHandler({}))


# ---------------------------------------------------------------- waiting
def wait_for(cond, what="it", timeout=10):
    """What cond returns once it's true."""
    for _ in range(timeout * 10):
        got = cond()
        if got: return got
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


_until = wait_for


def busy(seconds=0.4):
    """How much of a processor core this process uses over the next moment. A loop that forgot to wait uses all of it."""
    t, cpu = time.perf_counter(), time.process_time(); time.sleep(seconds)
    return (time.process_time() - cpu) / (time.perf_counter() - t)


def wait(cond, timeout=15, step=0.05):
    """What cond returns once it's true, or false when the time is up: for the test to assert."""
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v: return v
        time.sleep(step)
    return cond()
