"""The server as its users meet it: server/app.py runs as its own process, and a test talks to it over HTTP only. So does the
self-hosted one, python3 -m server, with one owner and one bot (w.start_own).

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
import ast, base64, difflib, glob, hashlib, hmac, importlib, json, os, queue, re, shutil, signal, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fake_telegram import reply_text
from fake_whatsapp import FakeWhatsApp
from inside import MGR, FakeTG, http
from signin import PUBLIC
import setups, signin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET = "made-up-key-secret-for-tests-only"   # CLOUD_KEY_SECRET: seals the made-up saved state
CODEX, DOTS = "openai-mcp/1.0.0 (Codex)", "openai-mcp/1.0.0"   # the MCP client of a ChatGPT Work chat, and Dots'
EVENT = {"name": "bot.inbox", "arguments": {"bot": "@bot4003"}, "delivery": {"mode": "webhook", "url": "https://chatgpt.test/callback",
         "secret": "whsec_" + "made/up/" * 4}}
SENT = {"chatgpt": "chatgpt.test", "grokbot": "grok.test", "dots": "dots.test"}   # who is sent each message at once, and where; the others ask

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
def say(*a): os.write(1, ("\n" + " ".join(map(str, a)) + "\n").encode())   # a line of its own, whatever other threads print meanwhile
lookup, opened, listen = socket.getaddrinfo, urllib.request.OpenerDirector.open, socketserver.TCPServer.server_activate
def local(host, *a, **k):
    if host not in ("127.0.0.1", "localhost", "0.0.0.0", None):
        say("OUTSIDE", host); raise socket.gaierror(f"{host}: a test server reaches nothing outside")
    return lookup(host, *a, **k)
def reroute(self, req, *a, **k):
    if isinstance(req, str): req = urllib.request.Request(req)
    if req.type == "https" and req.host.endswith(".test"):
        req.add_unredirected_header("X-Test-Host", req.host)
        req.full_url = net + req.selector
    return opened(self, req, *a, **k)
def up(self): listen(self); say("LISTENING", self.server_address[1])
socket.getaddrinfo, urllib.request.OpenerDirector.open, socketserver.TCPServer.server_activate = local, reroute, up
if sys.argv[4:] == ["own"]:   # python3 -m server, which has one port unless $PORT is set: any free one here
    bind = socketserver.TCPServer.server_bind
    def anywhere(self): self.server_address = (self.server_address[0], 0); bind(self)
    socketserver.TCPServer.server_bind, sys.argv, sys.path[0] = anywhere, ["server"], root
    runpy.run_module("server", run_name="__main__", alter_sys=True)
else:
    app = os.path.join(root, "server", "app.py")
    sys.argv, sys.path[0] = [app, "0"], os.path.dirname(app)
    runpy.run_path(app, run_name="__main__")
'''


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
    """One running server process. own: the folder of a self-hosted one, else it's the hosted server."""
    def __init__(self, world, root, at, env, own=None):
        self.world, self.dir, self.log, self.own = world, tempfile.mkdtemp(prefix="sb-outside-"), [], own
        clean = {k: v for k, v in os.environ.items() if not k.startswith(
            ("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_", "POSTHOG_", "SB_", "SIGNIN_", "MANAGER_", "PORT", "PYTHONPATH", "SWITCHBOARD_"))}
        clean.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{world.tg.server_address[1]}",
                     CLOUD_EVENTS_ALLOW_PRIVATE="1", CLOUD_WEBHOOK_HOSTS="grok.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                     RELAY_TIME_SCALE="0.05", PYTHONDONTWRITEBYTECODE="1", **env)
        clean["WHATSAPP_API_BASE"] = world.wa.base
        clean.update({"SWITCHBOARD_HOME": own} if own else dict(
            MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=self.dir, CLOUD_PUBLIC_URL=PUBLIC,
            DATABASE_URL="postgresql://db.test/made-up", CLOUD_KEY_SECRET=SECRET))
        self.p = subprocess.Popen([sys.executable, "-u", "-c", CHILD, root, f"http://127.0.0.1:{world.net.server_address[1]}", str(at or 0), *(["own"] if own else [])],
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


def command(home, *args, api="http://127.0.0.1:9", **more):
    """python3 -m server …, with no terminal and nothing typed -> (how it ended, what it said)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SWITCHBOARD_", "CLOUD_", "PORT", "TELEGRAM_"))}
    env.update(SWITCHBOARD_HOME=home, TELEGRAM_API_BASE=api, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-W", "ignore", "-m", "server", *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=60, start_new_session=True, **more)
    return p.returncode, p.stdout


class World:
    """Everything around the server, and the people and apps that use it."""
    def __init__(self):
        self.tg, self.wa = FakeTG(), FakeWhatsApp(hold=0.3, rate_limits=False)
        self.rows, self.posts, self.up, self.servers, self.n = {}, [], None, [], 0   # posts: what Grok Bot, ChatGPT and PostHog were sent
        self.home = tempfile.mkdtemp(prefix="sb-own-")   # the self-hosted server's folder (start_own)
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
            shutil.rmtree(self.home, ignore_errors=True)

    def start(self, root=ROOT, at=None, **env):
        """Start a server on the saved rows. One that is up already is replaced, as on a deploy: the new one asks it to
        save and stop taking requests, and only then is it ended."""
        old, s = self.up, Server(self, root, at, env)
        self.servers.append(s); self.up = s
        if old: self.servers.remove(old); old.stop()
        return s

    def start_own(self, name, user=60, **config):
        """Start the self-hosted server for this agent, on the folder as setup leaves it, with what the last one kept there. One
        that's up already is stopped first. Returns what sign_in does: "access" is the key."""
        got = setups.own_folder(self.home, name, **config); self.start_on_folder()
        return {"platform": name, "access": got["key"], "user": user, "bot": got["token"].split(":")[0], "claim": got["claim"],
                "agent": DOTS if name == "dot" else CODEX}

    def start_on_folder(self, **env):
        """Start the self-hosted server on its folder as it is. One that's up already is stopped first."""
        if self.up: self.servers.remove(self.up); self.up.stop()
        self.up = Server(self, ROOT, None, env, self.home); self.servers.append(self.up)
        return self.up

    def claim(self, me):
        """The owner of a self-hosted bot opens its claim link."""
        self.say(me["bot"], me["user"], "/start claim_" + me["claim"]); until(lambda: self.told(me["bot"], me["user"]), "the bot to answer its owner")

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
        """Telegram delivers an update to the address the bot's last setWebhook gave it. The self-hosted server's bot asks for it."""
        if self.up.own: self.n += 1; self.tg.push(bot, dict(u, update_id=self.n)); return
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

    # ------------------------------------------------------------ an app signs in (signin.py has the steps)
    def sign_in(self, platform, user, bot):
        """A sign-in on Telegram: the person opens the manager bot from the page and creates the bot there."""
        lg = signin.open_page(self.up.base, platform, signin.register(self.up.base, platform, platform))
        self.say(1000, user, f"/start login_{lg['nonce']}")
        self.update(1000, managed_bot={"user": {"id": user, "first_name": "Ann"}, "bot": {"id": bot, "username": f"bot{bot}"}})
        me = dict(signin.finish(self.up.base, lg), user=user, bot=str(bot))
        until(lambda: f'"@bot{bot}"' in self.bots(me), f"bot {bot} to start")   # Telegram has said its name
        return me

    def sign_in_whatsapp(self, platform, key):
        """A sign-in on WhatsApp: the person pastes their agent's key and says hi, then sends the page's code and "yes"."""
        page = json.loads(http(self.up.base + "/whatsapp/key", {"key": key})[2])["page"]
        self.write(key, "hi")
        until(lambda: json.loads(http(self.up.base + f"/whatsapp/poll?page={page}")[2])["status"] == "connected", "the WhatsApp agent")
        lg = signin.open_page(self.up.base, platform, signin.register(self.up.base, platform, platform))
        self.write(key, lg["code"]); until(lambda: any("This code connects" in t for t in self.wrote(key)), "the question about the code")
        self.write(key, "yes")
        return dict(signin.finish(self.up.base, lg), key=key, bot="wa" + self.wa.keys[key].id)

    # ------------------------------------------------------------ WhatsApp
    def write(self, key, text): self.wa.say(key, text, ts=self.up.now() + 1)   # whole seconds: never before the key was pasted

    def wrote(self, key): return [m["text"]["body"] for m in self.wa.sent(key) if m.get("type") == "text"]

    # ------------------------------------------------------------ the agent
    def mcp(self, token, method, agent=CODEX, **params):
        """One MCP request -> its JSON-RPC message. agent: the User-Agent. The self-hosted server's key is in the address."""
        at, sent = ("/mcp/" + token, {}) if self.up.own else ("/mcp", {"Authorization": f"Bearer {token}"})
        code, _, body = http(self.up.base + at, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, dict(sent, **{"User-Agent": agent}))
        text = body.decode()
        if code != 200: raise AssertionError(f"/mcp answered {code} to {method}: {text}")
        return json.loads(text if text.startswith("{") else [ln for ln in text.splitlines() if ln.startswith("data: ")][-1][6:])

    def call(self, me, tool, **args):
        """A tool call's text. With several bots on the sign-in (me["several"]), it names the one it's for."""
        if me.get("several") and tool not in ("bots", "add_bot"): args.setdefault("bot", me["bot"])
        return self.mcp(me["access"], "tools/call", me.get("agent", CODEX), name=tool, arguments=args)["result"]["content"][0]["text"]

    def bots(self, me): return self.muse(me, "bots")["out"] if me["platform"] == "muse" else self.call(me, "bots")

    def muse(self, me, cmd, *args, **more):
        """One SB command, as Muse's script sends it."""
        code, _, body = http(self.up.base + "/muse/" + cmd, dict(more, args=list(args)), {"Authorization": f"Bearer {me['access']}"})
        if code != 200: raise AssertionError(f"/muse/{cmd} answered {code}: {body.decode()}")
        return json.loads(body)


# ---------------------------------------------------------------- a message and its answer
def said(text, start):
    if not text.startswith(start): raise AssertionError(f"expected {start!r}, got: {text[:600]}")
    return text


def take(w, me):
    """Muse's worker takes what waits, until nothing does."""
    out = [""]
    while out[-1] != "NOTHING": out.append(w.muse(me, "take", own_memory=True)["out"])
    return "\n".join(out[1:-1])


def write(w, me, text):
    """The owner writes to their bot."""
    w.write(me["key"], text) if me["bot"].startswith("wa") else w.say(me["bot"], me["user"], text)


def hear(w, name, me, text):
    """The agent gets a message the way that agent does. Returns what it was given, and the batch it then answers."""
    if name == "muse":
        until(lambda: http(f"{w.up.base}/muse-bell/{me['bell']}/{me['lane']}?dry=1")[2].startswith(b"wake"), "Muse's bell")
        return take(w, me), None
    if name == "grokbuild":
        until(lambda: http(w.up.base + me["bell"])[2].endswith(b"wake\n"), "Grok Build's bell")
        return w.call(me, "messages"), None
    if name not in SENT: return w.call(me, "next_events", wait_s=15), None
    # sent to it, signed with the key it was given: to Grok Bot's routine, or to ChatGPT or Dots as an event
    post = until(lambda: next((p for p in w.posts if p[0] == SENT[name] and text in p[2].decode()), None), f"{name} to be sent {text!r}")
    w.posts.remove(post); _, head, body = post; d = json.loads(body); mac = lambda key, over: hmac.new(key, over.encode() + body, "sha256")
    if name == "grokbot":
        t, sig = re.fullmatch(r"t=(\d+),v1=(\w+)", head["Authorization"]).groups()
        if sig != mac(me["key"].encode(), f"{t}.").hexdigest(): raise AssertionError("not signed with the routine's key")
        return d["answer"], None
    sig = mac(base64.b64decode(EVENT["delivery"]["secret"][6:]), f"{head['webhook-id']}.{head['webhook-timestamp']}.").digest()
    if head["webhook-signature"] != "v1," + base64.b64encode(sig).decode(): raise AssertionError("not signed with the event's secret")
    return d["data"]["answer"], d["data"]["batch"]


def chat_of(me): return me["bot"][2:] if me["bot"].startswith("wa") else str(me["user"])


def told(w, me): return w.wrote(me["key"]) if me["bot"].startswith("wa") else w.told(me["bot"], chat_of(me))


def talk(w, name, me, text, reply, wrote=False):
    """The owner writes (or wrote, before the update), the agent gets it as the owner's, and its answer reaches the chat."""
    if not wrote: write(w, me, text)
    got, batch = hear(w, name, me, text)
    owner = "owner" in got.lower()   # Muse's says so since 78fc610
    if text not in got or me.setdefault("as_owner", owner) and not owner: raise AssertionError(f"{name}: the owner's {text!r} isn't in what the agent got: {got[:900]}")
    if name == "muse": said(w.muse(me, "send", chat_of(me), stdin=reply)["out"], "sent")
    else: said(w.call(me, "send", chat=chat_of(me), text=reply, **({"batch": batch} if batch else {})), "sent")
    until(lambda: any(reply in t for t in told(w, me)), f"{name}'s answer in the chat")
    me["last"] = reply
    return got


# ---------------------------------------------------------------- the record of what the outside gets
RECORD = os.path.join(ROOT, "tests", "data", "outside")
GREETING = "in about 5 minutes: paste `Set up "   # the greeting's setup link (connector/templates/greeting.md)
GUIDES = os.path.join(ROOT, "tests", "data", "guides")
# Addresses that hold an id or a secret, and other methods: recorded whatever they answer
MORE = ("GET /nowhere", "POST /nowhere", "GET /assets/signin.js", "GET /muse-bell/x/telegram", "POST /muse/take", "POST /tg/4001/x", "POST /tg-manager/x",
        "POST /grok-avatar/4001/x", "POST /dot-avatar/4001/x", "POST /_handover", "HEAD /icon.png", "HEAD /setup.md", "DELETE /mcp",
        "DELETE /nowhere", "PUT /mcp", "OPTIONS /mcp")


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


def as_hosted(text, before):
    """text with the hosted server's setup link where the test server put its own after `before`: the record holds what
    the hosted server says (test_own_address.py checks that another server says its own)."""
    return text.replace(before + PUBLIC + "/setup.md", before + "https://mcp.useswitchboard.chat/setup.md")


def guide_names():
    """{hash: name} of the guides tests/data/guides holds."""
    with open(os.path.join(GUIDES, "layered.json"), encoding="utf-8") as f: out = {h: k for k, h in sorted(json.load(f).items(), reverse=True)}
    for name in ("duet", "waker"):
        with open(os.path.join(GUIDES, name + ".txt"), encoding="utf-8") as f: out[hashlib.sha256(f.read().encode()).hexdigest()[:16]] = name + ".txt"
    return out


def tool(t, guides):
    """A tool as the record holds it: all of it, with the guide in its description by name."""
    what, _, guide = t["description"].partition("\n\n")
    if not guide: return t
    h = hashlib.sha256(guide.replace(PUBLIC + "/setup.md", "https://mcp.useswitchboard.chat/setup.md").encode()).hexdigest()[:16]
    if h not in guides: raise AssertionError(f"{t['name']}'s guide isn't in tests/data/guides. If it changed on purpose, update that first: "
                                             "python3 -I tests/test_guide_layers.py --update (duet.txt and waker.txt: by hand)")
    return dict(t, description=what, guide=guides[h])


def agent(w, token, guides):
    """What an agent on /mcp is told when it connects, and its tools."""
    hello = w.mcp(token, "initialize", protocolVersion="2025-06-18")["result"]
    if not hello["serverInfo"].pop("version"): raise AssertionError("the server names no version")   # a release changes it
    return {"initialize": dict(hello, instructions=lines(as_hosted(hello["instructions"], "Setting it up: "))),
            "tools": {t["name"]: tool(t, guides) for t in w.mcp(token, "tools/list")["result"]["tools"]}}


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
    sys.path.append(os.path.join(ROOT, "tests", "hosted"))
    for f in sorted(glob.glob(os.path.join(ROOT, "tests", "**", "test_outside*.py"), recursive=True), key=os.path.basename):
        for name, text in importlib.import_module(os.path.basename(f)[:-3]).record().items():
            with open(os.path.join(RECORD, name), "w", encoding="utf-8") as out: out.write(text)
            print("wrote", os.path.join("tests", "data", "outside", name))


if __name__ == "__main__": main()
