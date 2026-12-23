"""One run's world: the real server with the tests' fake Telegram, the people who write to the bot, and a record of every
tool call that reached the server. Everything is on this machine: this process can't connect anywhere else (local_only)."""
import base64, hashlib, io, json, os, re, secrets, sys, tempfile, threading, time, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TESTS)
import test_cloud as T   # noqa: E402 (its fake Telegram and HTTP helpers)
from fake_telegram import reply_text   # noqa: E402
from session_stub import SESSION   # noqa: E402

OWNER = {"id": 60, "first_name": "Ann"}
OTHER = {"id": 61, "first_name": "Bo"}
GROUP = {"id": -5001, "type": "group", "title": "Weekend plans"}
BOT, MANAGER = "4001", "1000"
PUBLIC = "https://cloud.test"   # the server's own address in links: it doesn't exist

# Render's firewall turns a request away (403) when it has a shell command with options, or with a link, in backticks or a
# code block. What it blocks and lets through was probed in pull request #77.
CODE = re.compile(r"```.*?```|`[^`\n]+`", re.S)
COMMAND = re.compile(r"\b(?:curl|wget|perl)\s+(?:-|https?://)")


def firewall_blocks(text):
    return any(COMMAND.search(c) for c in CODE.findall(text or ""))


def local_only():
    """From here on this process can only connect to this machine: never to Telegram, production or anything else."""
    def hook(event, args):
        if event != "socket.connect": return
        host = args[1][0] if isinstance(args[1], tuple) else "localhost"   # a Unix socket is local too
        if host not in ("127.0.0.1", "::1", "localhost"): raise PermissionError(f"the AI tests don't connect to {host}")
    sys.addaudithook(hook)


class _Tee:
    """The response, as it's sent, with a copy."""
    def __init__(self, out): self.out, self.copy = out, b""
    def write(self, b): self.copy += bytes(b); return self.out.write(b)
    def __getattr__(self, name): return getattr(self.out, name)


class CouldNotRun(Exception):
    """This run says nothing about the AI: it's neither passed nor failed."""


class NotStarted(Exception):
    """The agent never listened, which is a failed check: the rest of the scenario has nothing to look at."""


class World:
    def __init__(self, patience=1.0):
        """patience: 1 for a real Claude; less for the scripted one, which answers at once (tests/test_ai_runner.py)."""
        self.patience = patience
        self.calls = []      # every tool call that reached the server: who, tool, args, result, start, end
        self.checks = []     # what the scenario checked
        self.agent = None    # set by run.py once it's started
        self._update = 100
        self.tg = T.FakeTG()
        # nothing of the person's own environment reaches the server: no token, database or analytics key
        keep = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "SYSTEMROOT") if k in os.environ}
        os.environ.clear()
        os.environ.update(keep, TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=T.MGR,
                          CLOUD_STATE_DIR=tempfile.mkdtemp(prefix="switchboard-ai-state-"), CLOUD_PUBLIC_URL=PUBLIC,
                          RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        self.app = T.load_app("cloud_app_ai")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True)
        self.app.boot()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._front())
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.token = self._sign_in()
        self.bot = self.app.BOTS[BOT]

    # ---------------------------------------------------------------- the server's front door
    def _front(world):
        class Front(world.app.H):
            """The server's own handler, behind the hosting firewall, with each tool call recorded."""
            def do_POST(self):
                if self.path.split("?")[0] != "/mcp": return super().do_POST()
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try: msg = json.loads(body)
                except ValueError: msg = {}
                if not isinstance(msg, dict) or msg.get("method") != "tools/call": msg = {}
                p = msg.get("params") or {}; args = dict(p.get("arguments") or {}); args.pop("llm_model", None)
                call = {"who": self.headers.get("X-Test-Session") or "claude", "tool": p.get("name"), "args": args,
                        "start": time.time(), "end": None, "result": None}
                if msg: world.calls.append(call)
                if msg and firewall_blocks(str(args.get("text") or "")):
                    call.update(end=time.time(), result="403 Forbidden (blocked by the hosting firewall)")
                    return self._send(403, b"<html><body><h1>Blocked</h1></body></html>", "text/html")
                rfile, wfile = self.rfile, self.wfile
                self.rfile, self.wfile = io.BytesIO(body), _Tee(wfile)
                try: super().do_POST()
                finally:
                    out = self.wfile.copy; self.rfile, self.wfile = rfile, wfile
                    if msg: call.update(result=_result(out), end=time.time())
        return Front

    def _sign_in(self):
        """The owner connects Claude and creates the bot, as a person does it; the connector's access token."""
        _, _, reg = T._post(f"{self.base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        client, verifier = json.loads(reg)["client_id"], secrets.token_urlsafe(40)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        page = urllib.request.urlopen(f"{self.base}/authorize?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": client, "redirect_uri": T.CB, "code_challenge": challenge,
            "code_challenge_method": "S256", "state": "s"})).read().decode()
        nonce, tab = page.split("start=login_")[1].split('"')[0], page.split("p=")[1].split('"')[1]
        self.to_manager({"message": {"chat": {"id": OWNER["id"], "type": "private"}, "from": OWNER, "text": f"/start login_{nonce}"}})
        self.to_manager({"managed_bot": {"user": OWNER, "bot": {"id": int(BOT), "username": f"bot{BOT}"}}})
        T._until(lambda: BOT in self.app.BOTS)
        got = {}
        def allowed():
            got.update(json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={tab}").read()))
            return got.get("go")
        T._until(allowed)
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(got["go"]).query)["code"][0]
        _, _, tok = T._post(f"{self.base}/token", urllib.parse.urlencode({
            "grant_type": "authorization_code", "code": code, "client_id": client, "redirect_uri": T.CB,
            "code_verifier": verifier}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    # ---------------------------------------------------------------- what people do in Telegram
    def _post(self, path, secret, update):
        self._update += 1
        code, _, _ = T._post(self.base + path, json.dumps({"update_id": self._update, **update}).encode(),
                             {"X-Telegram-Bot-Api-Secret-Token": secret, "Content-Type": "application/json"})
        assert code == 200, code
        return time.time()

    def to_manager(self, update):
        return self._post(f"/tg-manager/{self.app.AUTH.mhook}", self.app.AUTH.mhook_header, update)

    def to_bot(self, update):
        """An update from Telegram to the bot; returns when it was taken."""
        return self._post(f"/tg/{BOT}/{self.bot.webhook_path}", self.bot.webhook_secret, update)

    def write(self, text, who=OWNER, chat=None):
        """Someone writes to the bot: in their DM, or in a chat."""
        return self.to_bot({"message": {"message_id": self._update, "date": int(time.time()), "from": who, "text": text,
                                        "chat": chat or {"id": who["id"], "type": "private"}}})

    def let_in(self, who):
        """Let someone besides the owner write to the bot in their own DM (access.json's allowFrom)."""
        access = self.bot.R.access; a = access.load()
        a["allowFrom"].append(str(who["id"])); access.save(a)

    def add_to_group(self):
        """The owner adds the bot to the group."""
        member = lambda status: {"status": status, "user": {"id": int(BOT), "is_bot": True}}
        self.to_bot({"my_chat_member": {"chat": GROUP, "from": OWNER, "old_chat_member": member("left"), "new_chat_member": member("member")}})

    def tap_menu(self, button):
        """The owner taps a button (by its text) in the manager bot's last menu. False when there's no such button."""
        for m in reversed(self.tg.by(MANAGER, "sendMessage")):
            for row in json.loads(m.get("reply_markup") or "{}").get("inline_keyboard", []):
                if button in row[0]["text"] and "callback_data" in row[0]:
                    self.to_manager({"callback_query": {"id": "tap", "data": row[0]["callback_data"], "from": OWNER,
                                                        "message": {"chat": {"id": OWNER["id"]}, "message_id": 1}}})
                    return True
        return False

    # ---------------------------------------------------------------- waiting
    def until(self, ok, seconds, hold=0.0, without_agent=False):
        """Wait until ok() is true (and stays so for `hold` seconds). False when the time is up, or when the agent has ended
        (unless what's waited for isn't its doing: without_agent)."""
        end, since = time.time() + max(6.0, seconds * self.patience), None
        while True:
            now = time.time()
            if ok():
                since = since or now
                if now - since >= hold: return True
            else:
                since = None
                if now >= end or not (without_agent or self.agent.running()): return False
            time.sleep(0.05)

    def pause(self, seconds):
        """Let time pass, for something that must not happen."""
        time.sleep(seconds * self.patience)

    def listening(self, since=0.0):
        """The agent waits in a next_events call it made after `since`, and nothing is left to hand out."""
        c = next((c for c in reversed(self.calls) if c["who"] == "claude" and c["tool"] == "next_events"), None)
        W = self.bot.W
        return bool(c and c["end"] is None and c["start"] > since and self.bot.last_poll > c["start"]
                    and len(W._lines()) <= W._int_file(W.DONE))

    def handled(self, since, seconds=60):
        """Wait until the agent has dealt with what was written up to `since`, and listens again."""
        return self.until(lambda: self.listening(since), seconds, hold=0.5)

    def start(self):
        """The person's "Start Switchboard" worked: the agent listens."""
        if not self.check(self.until(self.listening, 90, hold=0.3), "it set the bot up and listens"): raise NotStarted

    def ask(self, text, who=OWNER, chat=None):
        """Write to the bot and wait until that's dealt with; returns the texts that reached the chat meanwhile."""
        key = (chat or who)["id"]; before = len(self.arrived(key))
        self.handled(self.write(text, who, chat))
        return self.arrived(key)[before:]

    # ---------------------------------------------------------------- what happened
    def arrived(self, chat):
        """Every text the bot put into a chat, as the fake Telegram got it (the server's own notices too)."""
        out = []
        for bot, method, p in list(self.tg.calls):
            if bot != BOT or str(p.get("chat_id")) != str(chat): continue
            if method == "sendRichMessage": out.append(reply_text(p))
            elif method in ("sendMessage", "editMessageText", "setChatDescription"): out.append(p.get("text") or p.get("description") or "")
        return out

    def called(self, *tools, who="claude", since=0.0):
        return [c for c in list(self.calls) if c["who"] == who and c["tool"] in tools and c["start"] >= since]

    def written(self, chat, since=0.0):
        """Everything the agent tried to put into a chat, also what the server held back."""
        return [json.dumps(c["args"], ensure_ascii=False) for c in list(self.calls) if c["who"] == "claude" and c["start"] >= since
                and str(c["args"].get("chat", "")).split(":")[0] == str(chat)]

    def sent(self, chat, since=0.0):
        """The agent's own replies that went out to a chat."""
        return [c["args"].get("text", "") for c in self.called("send", since=since)
                if str(c["args"].get("chat", "")).split(":")[0] == str(chat) and str(c["result"]).startswith("sent")]

    def check(self, ok, what, never=False):
        """Record a check. what: what should be true. never: a failure of this one is never allowed."""
        self.checks.append({"ok": bool(ok), "what": what, "never": never})
        return bool(ok)

    def call(self, session, tool, args):
        """A tool call from another session of the same person."""
        code, _, body = T._post(f"{self.base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": tool, "arguments": args}}).encode(),
                                {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "X-Test-Session": session})
        return _result(body) if code == 200 else f"error {code}"

    def runner(self):
        """The id of the session that runs the bot."""
        return self.bot.R.router.config_().get("session_id")


def _result(out):
    """The text of a tool call's result, from the response (an event stream, or JSON)."""
    for line in reversed(out.decode(errors="replace").splitlines()):
        line = line[6:] if line.startswith("data: ") else line
        if not line.startswith("{"): continue
        try: m = json.loads(line)
        except ValueError: continue
        if "result" in m: return "\n".join(c.get("text", f"[{c.get('type')}]") for c in m["result"].get("content", []))
        return json.dumps(m.get("error") or m)
    return ""


class OtherSession(threading.Thread):
    """Another session of the same person that already runs the bot: it answers every message with its name."""
    ID, REPLY = "session_01AlreadyRunning", "The first session here."

    def __init__(self, world):
        super().__init__(daemon=True); self.world, self.ended = world, None

    def run(self):
        call = lambda tool, args: self.world.call("first", tool, args)
        call("router_setup", {"session_id": self.ID})
        args = {"mcp_tool_timeout": "300000", "wait_s": 20}   # test_cloud's _post gives a call 30 s
        while self.ended is None:
            out = call("next_events", args)
            for chat in re.findall(r"^CHAT (\S+) ", out, re.M): call("send", {"chat": chat, "text": self.REPLY})
            if out.startswith(("MOVED", "SUPERSEDED", "error")): self.ended = out


assert SESSION != OtherSession.ID
