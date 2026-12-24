"""Plugins: modules named in CLOUD_PLUGINS (comma-separated), loaded into the server at boot. Off when it's unset: nothing
loads, every hook returns at once, and the server is what it is without them. A hosted deployment uses this for code it
keeps private (a support viewer); the server itself stays standard-library only.

Each module has setup(api), where api is an Api: it registers its hooks and routes there.

    def setup(api):
        api.on_inbound(lambda bot_id, app, update: ...)                     # every update that reached a bot, as received
        api.on_outbound(lambda bot_id, app, method, params, result: ...)    # every API request a bot made, and its answer
        api.on_event(lambda bot_id, kind, data: ...)                        # what the server did: the kinds below
        api.route("/support/", lambda req: (200, {"Content-Type": "text/plain"}, b"hi"))   # HTTP under that prefix
        api.bots()                       # the running bots: [{"id", "app", "username", "agent", "owner"}]
        api.fetch_file(bot_id, file_id)  # a file's bytes, through that bot (a plugin never holds a token)
        api.bot_profile(bot_id)          # {"name", "photo"}: its display name and profile picture (bytes), from the app
        api.chat_info(bot_id, chat_id)   # {"name", "username", "type"}: a user's or group's public name, through that bot
        api.bot_groups(bot_id)           # {"mode", "groups"}: its group mode, and each group's mode and other bots

The manager bot (the one that creates bots and signs people in) comes through on_inbound and on_outbound too, as
bot_id MANAGER ("manager"): every update it receives, and the requests of its chats (MANAGER_METHODS) with their answers.
Its other requests (getManagedBotToken, whose answer is a bot's token; its webhook, profile and getChat) never reach a plugin.

Event kinds: "emitted" (a message delivered to the agent), "skipped" (one that wasn't, and why, with its message_id), "tool" (a tool call:
name, platform, seconds, ok, and its chat when it names one), "wake" (an MCP event POSTed to ChatGPT, and its HTTP status), "log" (a bot's log line).

Safety. The hooks put an item on a bounded queue and return; one thread hands it to the plugins. A full queue drops the
item and counts it: delivery never waits for a plugin. Every call into a plugin is caught and logged, never raised into
the server. Plugin routes are looked at only after all of the server's own, and can't take its prefixes. The hooks'
data and the Api are a contract: fields are only added; a change of meaning gets a new name. No hook's data holds a
token or an API key: outbound params are the request's fields, never its URL or headers.
"""
import importlib, os, queue, sys, threading, time, traceback

QUEUE_MAX = int(os.environ.get("CLOUD_PLUGINS_QUEUE", "10000"))
RESERVED = ("/tg", "/tg-manager", "/mcp", "/grok-build", "/antigravity", "/muse", "/muse-bell", "/authorize", "/token", "/register", "/.well-known",
            "/setup", "/claude", "/duet", "/whatsapp", "/add", "/healthz", "/assets", "/_handover", "/grok-avatar", "/dot-avatar",
            "/icon.png", "/favicon.ico")

ACTIVE = False   # any plugin loaded: the hooks' one check
_inbound, _outbound, _event, _routes = [], [], [], []
_q, _thread, _log = None, None, None
_dropped = [0, 0.0]   # items dropped on a full queue, and when that was last logged
_api = None


def _say(*a):
    (_log or (lambda *x: print(*x, file=sys.stderr, flush=True)))("[plugins]", *a)


class Api:
    """What a plugin's setup(api) gets. bots and fetch_file come from the server (hosted/start.py)."""

    def __init__(self, bots=None, fetch_file=None, bot_profile=None, chat_info=None, bot_groups=None):
        self._bots, self._fetch, self._profile, self._chat, self._groups = bots, fetch_file, bot_profile, chat_info, bot_groups

    def on_inbound(self, fn): _inbound.append(fn)
    def on_outbound(self, fn): _outbound.append(fn)
    def on_event(self, fn): _event.append(fn)

    def route(self, prefix, fn):
        """fn(req) -> (status, headers dict, body bytes) for any GET or POST under prefix. req: {"method", "path", "query",
        "headers", "body"}. A prefix must start and end with "/" and stay clear of the server's own paths."""
        if not (isinstance(prefix, str) and prefix.startswith("/") and prefix.endswith("/") and len(prefix) > 2):
            raise ValueError(f"a plugin route needs a prefix like /name/, not {prefix!r}")
        p = prefix.rstrip("/")
        if any(p == r or p.startswith(r + "/") or r.startswith(p + "/") for r in RESERVED):
            raise ValueError(f"{prefix} is the server's own")
        _routes.append((prefix, fn))

    def bots(self):
        return self._bots() if self._bots else []

    def fetch_file(self, bot_id, file_id):
        if not self._fetch: raise RuntimeError("no server to fetch files through")
        return self._fetch(str(bot_id), str(file_id))

    def bot_profile(self, bot_id):
        """{"name", "photo"}: the bot's display name and its profile picture's bytes, as the app shows them (None when
        it has none). Asks the app each time: cache it."""
        if not self._profile: raise RuntimeError("no server to ask")
        return self._profile(str(bot_id))

    def chat_info(self, bot_id, chat_id):
        """{"name", "username", "type"}: a user's or group's public name, as that bot sees it (the bot's owner, if the bot
        has never seen them, as the manager bot does). Asks the app: cache it. Raises when the app can't say."""
        if not self._chat: raise RuntimeError("no server to ask")
        return self._chat(str(bot_id), str(chat_id))

    def bot_groups(self, bot_id):
        """{"mode", "groups": {chat_id: {"mode", "bots", "title"}}}: the bot's default group mode, and each group it's in."""
        if not self._groups: raise RuntimeError("no server to ask")
        return self._groups(str(bot_id))


def load(names, log=None, bots=None, fetch_file=None, bot_profile=None, chat_info=None, bot_groups=None):
    """Load each module in names (CLOUD_PLUGINS) and run its setup(api). A module that isn't installed, or whose setup
    fails, is logged and skipped: the server starts anyway. Returns the names that loaded."""
    global ACTIVE, _q, _thread, _log, _api
    _log = log
    _inbound.clear(); _outbound.clear(); _event.clear(); _routes.clear(); ACTIVE = False
    names = [n.strip() for n in (names or "").split(",") if n.strip()]
    if not names: return []
    # CLOUD_PLUGINS_PATH: folders to import them from (a checkout, for a local run); else they are installed packages
    for d in reversed([d for d in os.environ.get("CLOUD_PLUGINS_PATH", "").split(os.pathsep) if d.strip()]):
        if d not in sys.path: sys.path.insert(0, d)
    _api = Api(bots, fetch_file, bot_profile, chat_info, bot_groups); loaded = []
    for name in names:
        try:
            mod = importlib.import_module(name)
            mod.setup(_api); loaded.append(name)
        except Exception as e:
            _say(f"{name} not loaded: {type(e).__name__}: {str(e)[:200]}")
    ACTIVE = bool(_inbound or _outbound or _event or _routes)
    if ACTIVE and _thread is None:
        _q = queue.Queue(maxsize=QUEUE_MAX)
        _thread = threading.Thread(target=_worker, name="plugins", daemon=True); _thread.start()
    if loaded: _say("loaded:", ", ".join(loaded))
    return loaded


def _put(fns, args):
    if not fns: return
    try: _q.put_nowait((fns, args))
    except queue.Full:
        _dropped[0] += 1
        if time.time() - _dropped[1] > 60:
            _dropped[1] = time.time(); _say(f"queue full: {_dropped[0]} item(s) dropped so far")


def _worker():
    while True:
        fns, args = _q.get()
        for fn in list(fns):
            try: fn(*args)
            except Exception: _say("a hook failed:", traceback.format_exc(limit=2).strip().splitlines()[-1][:300])


def _bot_id(R):
    return getattr(R, "bot_id", None)


# ---------------------------------------------------------------- the hooks (the core's reports, server/reports.py, come here)

def enabled(): return ACTIVE

def inbound(bot_id, app, update):
    if ACTIVE: _put(_inbound, (str(bot_id), app, update))

MANAGER = "manager"   # the manager bot's bot_id in the hooks
MANAGER_METHODS = {"sendMessage", "editMessageText", "editMessageReplyMarkup", "answerCallbackQuery", "deleteMessage"}

SECRET_PARAMS = {"secret_token"}   # setWebhook's: it would let anyone post updates as Telegram
SECRET_URL_METHODS = {"setWebhook"}   # its url holds the webhook's secret path


def _scrub(R, method, params, red=None):
    """A request's fields for a plugin: secrets out, and every string through the bot's own redactor (its token)."""
    red = red or getattr(getattr(R, "config", None), "redact", None)
    out = {}
    for k, v in dict(params or {}).items():
        if k in SECRET_PARAMS or (k == "url" and method in SECRET_URL_METHODS): v = "[redacted]"
        elif isinstance(v, str) and red: v = red(v)
        out[k] = v
    return out


def outbound(R, app, method, params, result):
    if ACTIVE: _put(_outbound, (_bot_id(R), app, method, _scrub(R, method, params), result))

def manager_inbound(update):
    if ACTIVE: _put(_inbound, (MANAGER, "telegram", update))

def manager_outbound(token, method, params, result):
    """One of the manager bot's requests: only its chats' (MANAGER_METHODS), never a token's or its setup's."""
    if not ACTIVE or method not in MANAGER_METHODS: return
    red = (lambda s: s.replace(token, "[redacted]")) if token else None
    _put(_outbound, (MANAGER, "telegram", method, _scrub(None, method, params, red), result))

def event(bot_id, kind, data):
    if ACTIVE: _put(_event, (None if bot_id is None else str(bot_id), kind, data))

def bot_event(R, kind, data):
    if ACTIVE: _put(_event, (_bot_id(R), kind, data))


def http(method, path, query, headers, body):
    """A plugin's answer to a request no server route took: (status, headers, body), or None when no plugin has the path."""
    if not ACTIVE: return None
    for prefix, fn in list(_routes):
        if path.startswith(prefix):
            try:
                status, hdrs, out = fn({"method": method, "path": path, "query": query, "headers": dict(headers or {}), "body": body})
                return int(status), dict(hdrs or {}), out if isinstance(out, bytes) else str(out or "").encode()
            except Exception:
                _say(f"route {prefix} failed:", traceback.format_exc(limit=2).strip().splitlines()[-1][:300])
                return 500, {"Content-Type": "text/plain"}, b"plugin error\n"
    return None
