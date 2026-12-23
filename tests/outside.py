"""The server as its users meet it: server/app.py runs as its own process, and a test talks to it over HTTP only.

    with World() as w:
        s = w.start()                                   # this checkout's server; w.start(root=...) runs another one's
        me = w.sign_in("claude", user=60, bot=4001)     # a whole sign-in, as the app and the person do it
        w.call(me, "router_setup", session_id="cse_1")

Nothing here imports the server or knows its modules, so the same test runs any version of it. What the server reaches
is fake and local: Telegram and WhatsApp (their API addresses), and every https://<name>.test address: the database
(db.test), its own public address (cloud.test, which reaches whichever server is up, as on a deploy), a Grok Bot
routine and ChatGPT's callback.

It also keeps the record of what the outside gets (tests/data/outside), which the test_outside*.py files compare with
the server. After a change that's meant, this rewrites it, and the pull request shows what changed:

    python3 tests/outside.py --update

The child process gets a few changes, all to Python's own library: .test addresses
go to the test, any other host is refused, and the clock can start at another time (saved state is of its day)."""
import ast, base64, difflib, glob, hashlib, importlib, json, os, queue, re, secrets, shutil, signal, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fake_telegram import reply_text
from fake_whatsapp import FakeWhatsApp
from test_cloud import CB, GROK_CB, MGR, FakeTG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = "https://cloud.test"
SECRET = "made-up-key-secret-for-tests-only"   # CLOUD_KEY_SECRET: seals the made-up saved state
CALLBACKS = {"claude": CB, "chatgpt": "https://chatgpt.com/connector/oauth/made-up", "grokbot": GROK_CB,
             "muse": "https://muse.example/oauth/callback"}
CODEX = "openai-mcp/1.0.0 (Codex)"   # the MCP client of a ChatGPT Work chat

CHILD = r'''
import itertools, os, runpy, secrets, socket, socketserver, sys, threading, time, urllib.request
threading.Thread(target=lambda: os.read(0, 1) or os._exit(1), daemon=True).start()   # the test is gone: so is its server
root, net, at = sys.argv[1], sys.argv[2], float(sys.argv[3])
made_up = os.environ.pop("MADE_UP", "")
if made_up:   # state to commit: its tokens and ids say what they are, numbered from here
    count = itertools.count(int(made_up))
    secrets.token_urlsafe = lambda n=32: f"made-up-{next(count):03d}-".ljust(n * 4 // 3 + 1, "x")
if at:
    real, ahead = time.time, at - time.time()
    time.time = lambda: real() + ahead
lookup, opened, listen = socket.getaddrinfo, urllib.request.OpenerDirector.open, socketserver.TCPServer.server_activate
def local(host, *a, **k):
    if host not in ("127.0.0.1", "localhost", "0.0.0.0", None):
        print("OUTSIDE", host, flush=True); raise socket.gaierror(f"{host}: a test server reaches nothing outside")
    return lookup(host, *a, **k)
def reroute(self, req, *a, **k):
    if isinstance(req, str): req = urllib.request.Request(req)
    if req.type == "https" and req.host.endswith(".test"):
        req.add_unredirected_header("X-Test-Host", req.host)
        req.full_url = net + req.selector
    return opened(self, req, *a, **k)
def up(self): listen(self); print("LISTENING", self.server_address[1], flush=True)
socket.getaddrinfo, urllib.request.OpenerDirector.open, socketserver.TCPServer.server_activate = local, reroute, up
app = os.path.join(root, "server", "app.py")
sys.argv, sys.path[0] = [app, "0"], os.path.dirname(app)
runpy.run_path(app, run_name="__main__")
'''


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


def until(cond, what, timeout=20):
    end = time.time() + timeout
    while True:
        got = cond()
        if got: return got
        if time.time() > end: raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.03)


class _Net(ThreadingHTTPServer):
    """Every https://<name>.test address."""
    daemon_threads = True

    def handle_error(self, *a): pass


class _NetH(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        w, host = self.server.world, self.headers.get("X-Test-Host")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)); code, out = 200, b"{}"
        if host == "db.test": out = json.dumps(w.sql(**json.loads(body))).encode()
        elif host == "cloud.test":
            if w.up: code, _, out = http(w.up.base + self.path, body, {k: v for k, v in self.headers.items() if k.startswith(("X-S", "Content-T"))})
            else: code = 502
        else:
            if json.loads(body).get("type") == "verification": out = body   # ChatGPT's callback echoes the challenge
            else: w.posts.append((host, self.headers, body))
        self.send_response(code); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


class Server:
    """One running server process."""
    def __init__(self, world, root, at, env):
        self.world, self.dir, self.log = world, tempfile.mkdtemp(prefix="sb-outside-"), []
        clean = {k: v for k, v in os.environ.items() if not k.startswith(
            ("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_", "POSTHOG_", "SB_", "SIGNIN_", "MANAGER_", "PORT", "PYTHONPATH"))}
        clean.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{world.tg.server_address[1]}", WHATSAPP_API_BASE=world.wa.base, MANAGER_BOT_TOKEN=MGR,
                     CLOUD_STATE_DIR=self.dir, CLOUD_PUBLIC_URL=PUBLIC, DATABASE_URL="postgresql://db.test/made-up", CLOUD_KEY_SECRET=SECRET,
                     CLOUD_EVENTS_ALLOW_PRIVATE="1", CLOUD_WEBHOOK_HOSTS="grok.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                     RELAY_TIME_SCALE="0.05", PYTHONDONTWRITEBYTECODE="1", **env)
        self.p = subprocess.Popen([sys.executable, "-u", "-c", CHILD, root, f"http://127.0.0.1:{world.net.server_address[1]}", str(at or 0)],
                                  env=clean, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.ahead, port = (at - time.time() if at else 0), queue.Queue()
        self.reader = threading.Thread(target=self._read, args=(port,), daemon=True); self.reader.start()
        try: got = port.get(timeout=60)
        except queue.Empty: self.p.kill(); got = None
        if not got: raise AssertionError("the server didn't start:\n" + "".join(self.log[-30:]))
        self.base = f"http://127.0.0.1:{got}"

    def _read(self, port):
        for line in self.p.stdout:
            self.log.append(line)
            if line.startswith("LISTENING "): port.put(int(line.split()[1]))
        port.put(None)

    def now(self): return time.time() + self.ahead

    def stop(self):
        """SIGTERM, as a deploy does: the server saves its state, then ends."""
        if self.p.poll() is None: self.p.send_signal(signal.SIGTERM)
        try: code = self.p.wait(30)
        except subprocess.TimeoutExpired: self.p.kill(); code = self.p.wait()
        self.reader.join(5); self.p.stdin.close(); self.p.stdout.close(); shutil.rmtree(self.dir, ignore_errors=True)
        if self.world.up is self: self.world.up = None
        reached = {ln.split()[1] for ln in self.log if ln.startswith("OUTSIDE ")} - {"demo.test"}   # the demo's own connection
        if code or reached: raise AssertionError(f"the server ended with {code}, and tried to reach {sorted(reached)}:\n" + "".join(self.log[-30:]))


class World:
    """Everything around the server, and the people and apps that use it."""
    def __init__(self):
        self.tg, self.wa = FakeTG(), FakeWhatsApp(hold=0.3, rate_limits=False)
        self.rows, self.posts, self.up, self.servers, self.n = {}, [], None, [], 0   # posts: what Grok Bot and ChatGPT were sent
        self.net = _Net(("127.0.0.1", 0), _NetH); self.net.world = self
        threading.Thread(target=self.net.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def __enter__(self): return self

    def __exit__(self, kind, *_):
        try:
            for s in self.servers:
                try: s.stop()
                except AssertionError:
                    if kind is None: raise   # else the test's own failure says more
        finally:
            for x in (self.net, self.tg, self.wa): x.shutdown(); x.server_close()

    def start(self, root=ROOT, at=None, **env):
        """Start a server on the saved rows. One that is up already is replaced, as on a deploy: the new one asks it to
        save and stop taking requests, and only then is it ended."""
        old, s = self.up, Server(self, root, at, env)
        self.servers.append(s); self.up = s
        if old: self.servers.remove(old); old.stop()
        return s

    def sql(self, query, params):
        """The snapshots table."""
        verb = query.split()[0]
        if verb == "INSERT": self.rows[params[0]] = params[1]
        elif verb == "DELETE": self.rows.pop(params[0], None)
        elif query.startswith("SELECT id"): return {"rows": [{"id": k} for k in self.rows if k.startswith(params[0].rstrip("%"))]}
        elif query.startswith("SELECT data"): return {"rows": [{"data": self.rows[k]} for k in params if k in self.rows]}
        elif verb != "CREATE": raise AssertionError(f"unexpected query {query}")
        return {}

    # ------------------------------------------------------------ Telegram
    def update(self, bot, **u):
        """Telegram delivers an update to the address the bot's last setWebhook gave it."""
        hook = until(lambda: self.tg.by(bot, "setWebhook"), f"bot {bot}'s webhook")[-1]; self.n += 1
        code, _, _ = http(self.up.base + hook["url"][len(PUBLIC):], dict(u, update_id=self.n), {"X-Telegram-Bot-Api-Secret-Token": hook["secret_token"]})
        if code != 200: raise AssertionError(f"the server answered {code} to an update for bot {bot}")

    def say(self, bot, user, text, name="Ann", chat=None, title=None, **more):
        """Someone writes to a bot: in its DM, or in a group (chat, a negative id)."""
        self.n += 1
        where = {"id": chat, "type": "supergroup", "title": title} if chat else {"id": user, "type": "private"}
        self.update(bot, message={"message_id": self.n, "date": int(self.up.now()), "chat": where,
                                  "from": {"id": user, "first_name": name}, "text": text, **more})

    def told(self, bot, chat):
        """The texts a bot sent to a chat."""
        return [reply_text(p) or p.get("text", "") for b, m, p in list(self.tg.calls)
                if b == str(bot) and m.startswith("send") and m != "sendChatAction" and p.get("chat_id") == str(chat) and m != "sendMessageDraft"]

    # ------------------------------------------------------------ an app signs in
    def register(self, platform):
        return json.loads(http(self.up.base + "/register", {"redirect_uris": [CALLBACKS[platform]], "client_name": platform})[2])["client_id"]

    def open_sign_in(self, platform, client, **query):
        """The app sends the person to the sign-in page. What comes with it is what the app or the page then needs."""
        v = secrets.token_urlsafe(40)
        q = {"response_type": "code", "client_id": client, "redirect_uri": CALLBACKS[platform], "code_challenge_method": "S256", "state": "made-up",
             "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode(),
             **({"resource": PUBLIC + "/muse"} if platform == "muse" else {}), **query}
        code, head, body = http(self.up.base + "/authorize?" + urllib.parse.urlencode(q)); page = body.decode()
        got = {"platform": platform, "client": client, "verifier": v, "answer": (code, head, page)}
        if "start=login_" in page:
            wa = re.search(r"Send it <b>(\d{4} \d{4})</b> in WhatsApp", page)
            got.update(nonce=page.split("start=login_")[1].split('"')[0], page=page.split("p=")[1].split('"')[1], code=wa and wa.group(1))
        return got

    def poll(self, lg):
        return json.loads(http(self.up.base + f"/authorize/poll?nonce={lg['nonce']}&page={lg['page']}")[2])

    def token(self, **form):
        """POST /token -> (status, answer)."""
        code, _, body = http(self.up.base + "/token", urllib.parse.urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return code, json.loads(body)

    def approved(self, lg):
        """What the page hears once the sign-in is approved, and the code in it."""
        said = {}
        until(lambda: said.update(self.poll(lg)) or "go" in said, "the sign-in's approval")
        return said, urllib.parse.parse_qs(urllib.parse.urlsplit(said["go"]).query)["code"][0]

    def finish_sign_in(self, lg):
        """The page returns to the app, which trades the code for its tokens."""
        _, code = self.approved(lg)
        st, t = self.token(grant_type="authorization_code", code=code, client_id=lg["client"], redirect_uri=CALLBACKS[lg["platform"]],
                           code_verifier=lg["verifier"])
        if st != 200: raise AssertionError(f"/token answered {st} {t}")
        return {"platform": lg["platform"], "client": lg["client"], "access": t["access_token"], "refresh": t["refresh_token"]}

    def sign_in(self, platform, user, bot):
        """A sign-in on Telegram: the person opens the manager bot from the page and creates the bot there."""
        lg = self.open_sign_in(platform, self.register(platform))
        self.say(1000, user, f"/start login_{lg['nonce']}")
        self.update(1000, managed_bot={"user": {"id": user, "first_name": "Ann"}, "bot": {"id": bot, "username": f"bot{bot}"}})
        me = dict(self.finish_sign_in(lg), user=user, bot=str(bot))
        until(lambda: f'"@bot{bot}"' in self.bots(me), f"bot {bot} to start")   # Telegram has said its name
        return me

    def sign_in_whatsapp(self, platform, key):
        """A sign-in on WhatsApp: the person pastes their agent's key and says hi, then sends the page's code and "yes"."""
        page = json.loads(http(self.up.base + "/whatsapp/key", {"key": key})[2])["page"]
        self.write(key, "hi")
        until(lambda: json.loads(http(self.up.base + f"/whatsapp/poll?page={page}")[2])["status"] == "connected", "the WhatsApp agent")
        lg = self.open_sign_in(platform, self.register(platform))
        self.write(key, lg["code"]); until(lambda: any("This code connects" in t for t in self.wrote(key)), "the question about the code")
        self.write(key, "yes")
        return dict(self.finish_sign_in(lg), key=key, bot="wa" + self.wa.keys[key].id)

    # ------------------------------------------------------------ WhatsApp
    def write(self, key, text): self.wa.say(key, text, ts=self.up.now() + 1)   # whole seconds: never before the key was pasted

    def wrote(self, key): return [m["text"]["body"] for m in self.wa.sent(key) if m.get("type") == "text"]

    # ------------------------------------------------------------ the agent
    def refresh(self, me):
        """The app trades its refresh token, as it does every day. Returns the status and the answer."""
        st, t = self.token(grant_type="refresh_token", refresh_token=me["refresh"], client_id=me["client"])
        if st == 200: me.update(access=t["access_token"], refresh=t["refresh_token"])
        return st, t

    def mcp(self, token, method, **params):
        """One MCP request -> its JSON-RPC message."""
        code, _, body = http(self.up.base + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                             {"Authorization": f"Bearer {token}", "User-Agent": CODEX})
        text = body.decode()
        if code != 200: raise AssertionError(f"/mcp answered {code} to {method}: {text}")
        return json.loads(text if text.startswith("{") else [ln for ln in text.splitlines() if ln.startswith("data: ")][-1][6:])

    def call(self, me, tool, **args):
        """A tool call's text."""
        return self.mcp(me["access"], "tools/call", name=tool, arguments=args)["result"]["content"][0]["text"]

    def bots(self, me): return self.muse(me, "bots")["out"] if me["platform"] == "muse" else self.call(me, "bots")

    def muse(self, me, cmd, *args, **more):
        """One SB command, as Muse's script sends it."""
        code, _, body = http(self.up.base + "/muse/" + cmd, dict(more, args=list(args)), {"Authorization": f"Bearer {me['access']}"})
        if code != 200: raise AssertionError(f"/muse/{cmd} answered {code}: {body.decode()}")
        return json.loads(body)


# ---------------------------------------------------------------- the record of what the outside gets
RECORD = os.path.join(ROOT, "tests", "data", "outside")


def as_json(obj): return json.dumps(obj, indent=1, ensure_ascii=False) + "\n"


def lines(text):
    """A long text as its lines, so a changed line is a changed line in the record."""
    return text.split("\n") if "\n" in text else text


def check_record(test, got):
    """got ({file: text}) is what tests/data/outside holds."""
    for name, text in got.items():
        path = os.path.join(RECORD, name)
        want = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        with test.subTest(name):
            diff = "\n".join(ln[:300] for ln in list(difflib.unified_diff(want.split("\n"), text.split("\n"), "recorded", "now", lineterm="", n=2))[:60])
            if diff: test.fail(f"what the outside gets changed (tests/data/outside/{name}). If that's meant: python3 tests/outside.py --update\n{diff}")


def addresses():
    """Every address in the server's code: each text in it that looks like one. Most are something else (a chat command,
    a file), and those answer a plain 404."""
    out = set()
    for f in glob.glob(os.path.join(ROOT, "server", "**", "*.py"), recursive=True):
        with open(f, encoding="utf-8") as src: tree = ast.parse(src.read())
        out |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"(/[\w.-]+)+/?", n.value)}
    return sorted(out)


def answer(base, method, path, headers=None, body=b"{}"):
    """How an address answers, as the record holds it: a page by its title and heading, and anything short in full."""
    code, head, got = http(base + path, body if method == "POST" else None, {"Content-Type": "application/json", **(headers or {})}, method)
    out = {"status": code, **{k: v for k, v in head.items() if k not in ("Server", "Date", "Content-Length", "Connection")}}
    if "html" in out.get("Content-Type", ""): out["page"] = re.findall(r"<(?:title|h1)[^>]*>(.*?)</", got.decode(), re.S)
    elif len(got) > 1000: out["body"] = "(long)"
    elif got: out["body"] = json.loads(got) if got[:1] in b"{[" else got.decode()
    return out


def probe(base, paths):
    """{"GET /healthz": its answer}, for every path that isn't a plain 404 to someone who isn't signed in."""
    got = {f"{m} {p}": answer(base, m, p) for p in paths for m in ("GET", "POST")}
    return {k: v for k, v in got.items() if v["status"] != 404 or "body" in v}


def main():
    if sys.argv[1:] != ["--update"]: sys.exit("usage: python3 tests/outside.py --update")
    os.makedirs(RECORD, exist_ok=True)
    for f in sorted(glob.glob(os.path.join(ROOT, "tests", "test_outside*.py"))):
        for name, text in importlib.import_module(os.path.basename(f)[:-3]).record().items():
            with open(os.path.join(RECORD, name), "w", encoding="utf-8") as out: out.write(text)
            print("wrote", os.path.join("tests", "data", "outside", name))


if __name__ == "__main__": main()
