"""One bot ("tenant") inside the shared Switchboard Cloud process.

relay/ was written for one bot per process: relay.config reads the token and state dir from the environment when it is
imported, and every module keeps its own globals. So each tenant gets its own copy of the relay package, loaded under
the name relay_t<bot_id> by a loader that rewrites the few absolute `relay` imports to that name. The copies share
nothing but the interpreter, and relay/ itself is unchanged. A copy costs a few MB, not a process.
"""
import base64, hashlib, importlib.abc, importlib.machinery, importlib.util, json, mimetypes, os, re, secrets, sys, threading, time, traceback
import urllib.parse, urllib.request

from cloud import analytics, bots, guides, persist
from cloud.grokbot import MAX_PICTURE, REPLY_TOOLS, TOOLS as GROK_TOOLS, UPLOAD_TTL, Grok
from cloud.muse import Muse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAY_DIR = os.path.join(ROOT, "relay")
WAIT_PY = os.path.join(ROOT, "platforms", "claude", "run", "wait.py")
GROK_AVATAR = os.path.join(ROOT, "cloud", "static", "grokbot-avatar.png")   # Grok Bot's mark, black on white
DUET_AVATAR = os.path.join(ROOT, "cloud", "static", "duet-avatar.png")   # Claude Duet's app icon, from its App Store listing
CODEX_AVATAR = os.path.join(ROOT, "cloud", "static", "codex-avatar.png")   # the Codex mark (LobeHub Icons, MIT) on white
CHATGPT_AVATAR = os.path.join(ROOT, "cloud", "static", "chatgpt-avatar.png")   # the OpenAI mark (LobeHub Icons, MIT) on white
DOT_AVATAR = os.path.join(ROOT, "cloud", "static", "dot-avatar.png")   # Dot's default look (Blossie), from ChatGPT's own assets
DOT_PICTURE_HOSTS = {h for h in os.environ.get("CLOUD_DOT_PICTURE_HOSTS", "persistent.oaistatic.com").split(",") if h}   # where Dot's profile pictures live


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
# A ChatGPT sign-in is "ChatGPT"; the chat that sets the bot up is a Codex client (a ChatGPT Work chat, or a Codex
# thread) or Dot: cloud/app.py tells those two apart by User-Agent. A Codex client's bot is named ChatGPT, or Codex when
# the chat says it's a Codex thread (router_setup's app: the two look alike to the server). Like Duet does for Claude.
CHATGPT_KINDS = {"codex": "ChatGPT", "dot": "Dot"}
AGENT_PLATFORM = {"Claude": "claude", "Claude Duet": "duet", "Grok Bot": "grokbot", "Muse": "muse", "ChatGPT": "chatgpt",
                  "Codex": "codex", "Dot": "dot"}   # Muse: no generated picture (its own comes with SB identity)
READY_FILE = "cloud_ready.json"
WAIT_MAX = int(os.environ.get("CLOUD_WAIT_MAX", "270"))   # Anthropic's connector proxy ends calls at ~300 s
# ChatGPT (Codex and Dot) ends a connector call at ~120 s, pings or not ("MCP request timed out", tested 2026-12-14),
# and has no MCP_TOOL_TIMEOUT to report: its next_events waits this long, with no CHECK_TIMEOUT.
CHATGPT_WAIT = int(os.environ.get("CLOUD_CHATGPT_WAIT", "90"))
CHATGPT_AGENTS = ("ChatGPT", "Codex", "Dot")
SESSION_AGENTS = ("Claude", "Claude Duet") + CHATGPT_AGENTS   # a session runs the bot (router_setup), and is watched
# Claude Code cuts a connector call at 60 s unless the session's MCP_TOOL_TIMEOUT says otherwise, and a session sees a
# changed environment variable only once Claude Code gives it a new machine. So next_events waits WAIT_SHORT until the
# router reports MCP_TOOL_TIMEOUT (CHECK_TIMEOUT), asks again every RECHECK_S while it's short, and drops back to short
# when a call is cut. The router works at once, in the same session; the long waits come when the variable does.
WAIT_SHORT = int(os.environ.get("CLOUD_WAIT_SHORT", "50"))
RECHECK_S = int(os.environ.get("CLOUD_TIMEOUT_RECHECK", "600"))
TIMEOUT_FILE = "client_timeout.json"
# what Duet does next, in router_setup's result: a Duet set up before the waker read an older description, and still
# loops on next_events. The result is what every Duet reads.
DUET_NEXT = ("\nDuet mode is on. Duet doesn't loop on next_events: the waker wakes you when messages arrive. Next, as this tool's "
             "description says: offer the waker's Start card (its first message: SWITCHBOARD WAKER. Bot: <bot>. Claude Duet "
             "session: <your current session id>. Load this connector's wake_duet tool (ToolSearch \"Switchboard wake_duet\") "
             "and follow its description.). If this chat has a routine from an earlier setup that resumes a next_events loop, "
             "the waker replaces it: delete it, and tell the person in one line. Then, when woken, answer until next_events returns NO ACTIONS, and end your turn.")
LEGACY_FILE = "legacy_update.json"   # Claude Duet: set up with the waker, or its owner was asked to set up again
WAKER_FILE = "duet_waker.json"   # Claude Duet's waker: its MCP_TOOL_TIMEOUT and Duet's project id
WAKER_LIVE_S = 300   # a waker that called wake_duet this recently is running: it wakes the Duet chat that started it
DOT_WAITER = ("Switchboard waiter for <bot>. Using the Switchboard connector, call wait_dot with {\"bot\": \"<bot>\"} "
              "again and again. NO WAKE, a timeout or an error: call it again at once (after 3 errors in a row, wait 30 s "
              "first). WAKE: finish this task at once with everything it returned, word for word, as your whole answer. SUPERSEDED: "
              "finish this task with SUPERSEDED. NOT_DOT: finish this task with NOT_DOT. This task only waits: it doesn't read or answer messages, or call other tools. "
              "Whenever you're sent \"wait again\" in this task, do all of this again from the start.")
DOT_SETTLE_S = int(os.environ.get("CLOUD_DOT_SETTLE_S", "20"))   # a waiter wakes Dot only once its call is this old
EVENTS = None   # cloud/events.py Events, set by app.py: ChatGPT subscribes to a bot's messages (MCP events)
REWAKE_S = int(os.environ.get("CLOUD_REWAKE_S", "300"))   # messages Duet still hasn't fetched: wake it again after this
PING = 15
DOT_MISSED_S = int(os.environ.get("CLOUD_DOT_MISSED_S", "150"))   # a WAKE Dot hasn't fetched this long after = missed
WATCH_AFTER = int(os.environ.get("CLOUD_WATCHDOG_S", "360"))   # no next_events call for this long = router down
# Claude Duet's channel is replaced every few hours and wakes again from its hourly routine, so it may be away longer
WATCH_AFTER_DUET = int(os.environ.get("CLOUD_WATCHDOG_DUET_S", "4500"))
DUET = "Claude Duet"
# Tools that change how events are routed. Their changes are saved to the database at once instead of with the
# throttled background save, so a restart or deploy right after setup can't lose them.
SAVE_NOW = {"router_setup", "webhook_key", "set_router_webhook"}
_import_lock = threading.Lock()   # the environment is per-tenant only while a copy is being imported


# ---------------------------------------------------------------- loading a private copy of relay/

class _RewritingLoader(importlib.machinery.SourceFileLoader):
    def __init__(self, fullname, path, alias, modules=None):
        super().__init__(fullname, path); self.alias = alias
        self.modules = modules or {}   # other bare imports to point at a tenant's copy: {"spool": "sb_musespool_t<id>"}

    def get_code(self, fullname):   # no bytecode cache: the cached code would import the shared `relay`
        src = self.get_data(self.path).decode("utf-8")
        src = re.sub(r"\bfrom relay(\.|\s+import)", lambda m: f"from {self.alias}{m.group(1)}", src)
        src = re.sub(r"^(\s*)import relay\b", rf"\1import {self.alias}", src, flags=re.M)
        for name, copy in self.modules.items():
            src = re.sub(rf"^(\s*)import {name}\b", rf"\1import {copy} as {name}", src, flags=re.M)
        return compile(src, self.path, "exec", dont_inherit=True)


class _AliasFinder(importlib.abc.MetaPathFinder):
    def __init__(self, alias): self.alias = alias

    def find_spec(self, fullname, path=None, target=None):
        if fullname == self.alias:
            f = os.path.join(RELAY_DIR, "__init__.py")
            return importlib.util.spec_from_file_location(fullname, f, loader=_RewritingLoader(fullname, f, self.alias),
                                                          submodule_search_locations=[RELAY_DIR])
        if fullname.startswith(self.alias + "."):
            f = os.path.join(RELAY_DIR, fullname[len(self.alias) + 1:].replace(".", os.sep) + ".py")
            if os.path.exists(f):
                return importlib.util.spec_from_file_location(fullname, f, loader=_RewritingLoader(fullname, f, self.alias))
        return None


ENV_KEYS = ("TELEGRAM_BOT_TOKEN", "RELAY_STATE_DIR", "TELEGRAM_BOT_USERNAME", "RELAY_MESSENGER", "WHATSAPP_AGENT_KEYS", "WHATSAPP_AGENT_KEY")


def load_relay(bot_id, token, state_dir, whatsapp_keys=None):
    """A namespace of this tenant's relay modules, plus its wait.py. With whatsapp_keys (a list, possibly empty) the
    copy speaks WhatsApp (RELAY_MESSENGER=whatsapp) and R.telegram is its relay.whatsapp, which offers the same calls."""
    alias = f"relay_t{bot_id}"
    with _import_lock:
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS: os.environ.pop(k, None)
        os.environ["RELAY_STATE_DIR"] = state_dir
        if whatsapp_keys is None: os.environ["TELEGRAM_BOT_TOKEN"] = token
        else: os.environ.update(RELAY_MESSENGER="whatsapp", WHATSAPP_AGENT_KEYS=",".join(whatsapp_keys))
        # a fresh copy each time: a bot forgotten and started again (a transfer) must not get the old copy's token or state
        for m in [m for m in sys.modules if m == alias or m.startswith(alias + ".")]: del sys.modules[m]
        if not any(isinstance(f, _AliasFinder) and f.alias == alias for f in sys.meta_path):
            sys.meta_path.insert(0, _AliasFinder(alias))
        try:
            names = ("config", "state", "telegram", "events", "access", "identity", "handler", "router", "share", "server")
            if whatsapp_keys is not None: names += ("whatsapp", "wa_handler")
            mods = {n: importlib.import_module(f"{alias}.{n}") for n in names}
            if whatsapp_keys is not None: mods["telegram"] = mods["whatsapp"]
            wname = f"sb_wait_t{bot_id}"
            spec = importlib.util.spec_from_file_location(wname, WAIT_PY, loader=_RewritingLoader(wname, WAIT_PY, alias))
            W = importlib.util.module_from_spec(spec); spec.loader.exec_module(W)
        finally:
            for k, v in saved.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v
            # the finder stays: relay code imports some modules lazily, inside functions
    return type("Relay", (), mods)(), W


# ---------------------------------------------------------------- a tenant

_COMMAND = re.compile(r"/[A-Za-z0-9_]{1,32}")


def _tg_error(e):
    """Telegram's own reason for a refused call (e.g. "Forbidden: bot can't initiate conversation with a user")."""
    try: return json.load(e).get("description") or type(e).__name__
    except Exception: return f"{type(e).__name__}: {str(e)[:120]}"


def update_line(u, ready, now=None):
    """One log line per Telegram update: its kind, the chat type, the command if it is one, how long after it was sent
    it reached us, and whether the agent was set up. Never the text or who sent it. A late update (say a /start that
    Telegram held until our webhook was set) shows up as its age."""
    kind = next((k for k in u if k != "update_id"), "?")
    obj = u.get(kind) if isinstance(u.get(kind), dict) else {}
    m = obj.get("message") if kind == "callback_query" else obj
    m = m if isinstance(m, dict) else {}
    parts = [x for x in ((m.get("chat") or {}).get("type"),) if x]
    cmd = _COMMAND.match(m.get("text") or "") if kind == "message" else None
    if cmd: parts.append(cmd.group(0))
    sent = m.get("edit_date") or m.get("date") if kind != "callback_query" else None
    age = f", {int((now if now is not None else time.time()) - sent)}s old" if isinstance(sent, (int, float)) else ""
    return (f"update {u.get('update_id', '?')}: {kind}" + (f" ({', '.join(parts)})" if parts else "") + age
            + ("" if ready else ", agent not set up yet"))


class Bot:
    def __init__(self, bot_id, token, state_dir, log):
        self.id, self.dir = str(bot_id), state_dir
        os.makedirs(state_dir, exist_ok=True)
        self.R, self.W = self._load_relay(token, state_dir)
        self.rs = self.R.server
        self._own_avatar, self._set_avatar = self.R.identity.own_avatar, self.R.identity.set_avatar   # set_agent restores them
        self._log = log
        self.username = None
        self.webhook_path = secrets.token_urlsafe(24)
        self.webhook_secret = secrets.token_urlsafe(24)
        self.update_lock = threading.Lock()
        self.gen_lock = threading.Lock(); self.gen = 0
        self.last_poll = 0.0
        self.waker_gen = 0; self.waker_poll = 0.0; self.wake_at = 0.0   # Claude Duet's waker (wake_duet), Dot's (wait_dot)
        self.dot_upload = None   # (token, expires): the link router_setup gave Dot for its own picture
        self.waiters = 0; self.dot_nowake_at = 0.0   # wait_dot calls open now; when one last returned NO WAKE
        self.dot_missed = 0.0   # the wake_at the owner was last told Dot missed
        self.inbox_lock = threading.Lock()   # next_events and wake_duet both read the inbox: one batch at a time
        self.watch = {"since": time.time()}
        self.stopped = False
        self.funcs = {k: v for k, v in self.rs.FUNCS.items() if k not in HIDDEN}
        self.funcs.update(fetch_image=self.t_fetch_image, fetch_file=self.t_fetch_file, router_setup=self.t_router_setup,
                          set_group_photo=self.t_set_group_photo)
        self.grok = Grok(self, _RewritingLoader)
        self.grok_funcs = self.grok.funcs()
        self.agent = None          # "Claude", "ChatGPT", "Grok Bot" or "Muse" once a sign-in approved this bot (ChatGPT: then Codex or Dot); see set_agent
        self.on_ready = None       # called once, the first time the agent finishes setting up (see became_ready)
        self.agent_seen = 0        # when the agent last called one of our tools (so it's at work: no setup nudge)
        self.waiting = set()       # DMs told "connecting…" before the agent was set up: told here when it's ready
        self.noted = set()         # chats the bot told "setting up" on its own (setting_up_note): not told again
        self.public = ""           # this server's public URL (start)
        self.muse = Muse(self, _RewritingLoader, _import_lock)
        self.creator_fn = lambda: None   # the app sets it: the Telegram user who created this bot, before they write
        self.R.handler.CLAIMER = lambda: self.creator_fn()   # only the creator can claim the bot (relay/handler.py)
        self.R.events.OBSERVER = self._observe   # analytics: what happened to each message, never what it said

    def _load_relay(self, token, state_dir):
        return load_relay(self.id, token, state_dir)

    def log(self, *a):
        self._log(f"[{self.id}]", *(self.R.config.redact(str(x)) for x in a))

    def owner(self):
        return str(self.R.access.load().get("owner") or "") or None

    def _observe(self, kind, d):
        """relay/events.observe: one sb_message per message that reached the bot, delivered to the agent or skipped
        (a group message that didn't address it). Ids, flags and the chat's type only (cloud/analytics.py)."""
        if not analytics.enabled() or any(k in d for k in ("group_added", "group_removed", "group_migrated")): return
        cid = d.get("chat_id")
        if cid is None: return
        owner = self.owner() or self.creator_fn()
        private = str(cid).lstrip("-").isdigit() and int(cid) > 0
        sender = d.get("user_id") or (cid if private else None)   # a DM's event names its chat, which is its sender
        props = {"bot_id": str(self.id), "outcome": "delivered" if kind == "emitted" else "skipped",
                 "chat_type": "private" if private else "group",
                 "chat": hashlib.sha256(f"{self.id}:{cid}".encode()).hexdigest()[:12],
                 "from_owner": bool(owner) and str(sender) == str(owner)}
        plat = analytics.platform_of(self.agent)
        if plat: props["platform"] = plat
        if kind == "skipped":
            props.update(from_bot=bool(d.get("is_bot")), reply=bool(d.get("reply")), has_media=bool(d.get("has_media")))
        elif d.get("maybe_for_you"): props["smart_mode"] = True
        analytics.capture("sb_message", analytics.person(owner), props)

    # ------------------------------------------------------------ startup
    def start(self, public):
        R = self.R
        self.public = public
        os.makedirs(R.config.TYP, exist_ok=True)
        threading.Thread(target=R.telegram.typing_loop, daemon=True).start()
        # what a webhook update needs first: who we are (group @mentions) and where Grok Bot's or Muse's events go
        R.handler.init_bot()
        self._own_by_creator()
        self.grok.start()
        self.muse.start()
        self._legacy_update()
        self.username = (R.telegram.call("getMe").get("result") or {}).get("username")
        # then the webhook, before the slow setup below: a new bot's first /start comes seconds after it's created
        r = R.telegram.call("setWebhook", url=f"{public}/tg/{self.id}/{self.webhook_path}", secret_token=self.webhook_secret,
                            allowed_updates="[]")
        self.log("started @", self.username, "setWebhook:", r.get("ok"), r.get("description", ""))
        self._privacy_off()
        R.handler.set_commands(); R.share.ensure_profile()
        threading.Thread(target=self._joins_loop, daemon=True).start()
        threading.Thread(target=self._watchdog_loop, daemon=True).start()

    def _own_by_creator(self):
        """A bot we created for someone is theirs from the start: no claim step, so their first DM (the /start Telegram
        sends, or a "hi") goes to the agent instead of being spent on "You're now this bot's owner"."""
        try:
            creator = self.creator_fn()
            if creator and not self.owner():
                self.R.handler.make_owner(creator, commands=False); self.log("owner set to its creator")
        except Exception as e:
            self.log("setting the owner failed:", type(e).__name__, str(e)[:200])

    def _privacy_off(self):
        """Privacy mode off, so @mentions and smart mode work in groups, and Bot-to-Bot Communication Mode on, so it
        hears other bots there (two agents in one group): the bot sets both on itself (setMySettings), no BotFather
        needed. Privacy only when getMe says it's on; bot-to-bot once (getMe doesn't report it). Groups the bot was in
        before keep the old privacy mode until it's re-added (Telegram's rule)."""
        try:
            me = self.R.telegram.call("getMe").get("result") or {}
            talk = self.R.state.read_json("settings.json", {}).get("bots_talk")
            params = {**({"can_read_all_group_messages": "true"} if me.get("can_read_all_group_messages") is False else {}),
                      **({} if talk else {"can_communicate_with_bots": "true"})}
            if params:
                r = self.R.telegram.call("setMySettings", **params)
                self.log("group settings", ", ".join(params), r.get("ok"), r.get("description", ""))
                if r.get("ok") and not talk:
                    with self.R.state.editing("settings.json") as st: st["bots_talk"] = True
        except Exception as e:
            self.log("group settings failed:", type(e).__name__, str(e)[:200])

    def stop(self):
        self.stopped = True
        try: self.R.telegram.call("deleteWebhook")
        except Exception: pass

    # ------------------------------------------------------------ the bot's token or owner changed in BotFather
    def set_token(self, token, public):
        """The owner made a new token (the old one stops working): use it from now on, and point the webhook here with
        it. The relay copy keeps its state. True when the token was new."""
        C = self.R.config
        old, old_api = C.TOKEN, C.API
        if not token or token == old: return False
        new_api = f"{C.BASE}/bot{token}/"
        # relay modules took the token by value (from .config import TOKEN, API): every copy of this bot's
        for m in list(sys.modules.values()) + [self.W, self.grok.P]:
            v = getattr(m, "__dict__", None) or {}
            if v.get("TOKEN") == old: m.TOKEN = token
            if v.get("API") == old_api: m.API = new_api
        r = self.R.telegram.call("setWebhook", url=f"{public}/tg/{self.id}/{self.webhook_path}", secret_token=self.webhook_secret,
                                 allowed_updates="[]")
        self.log("new token; setWebhook:", r.get("ok"), r.get("description", ""))
        return True

    def disconnect(self):
        """The owner disconnected their agent from the manager bot (/mybots): it's let go, and the
        owner and the people they allowed stay. Until an agent connects again, the bot says it isn't set up yet."""
        with self.update_lock: self._let_go()
        self.log("disconnected by the owner: the agent is let go")

    def _let_go(self):
        """Forget the connected agent: its router and routes, Grok Bot routines, Muse hooks. Under update_lock."""
        from cloud.grokbot import GROK_FILE
        from cloud.muse import MUSE_FILE
        R, st = self.R, self.R.state
        for f in (st.ROUTER, st.ROUTES, READY_FILE, TIMEOUT_FILE, LEGACY_FILE, GROK_FILE, MUSE_FILE):
            if os.path.exists(st.path(f)): os.remove(st.path(f))
        self.grok.P.WEBHOOK = None
        self.muse.on, self.muse.bell = False, None
        R.events.set_emit(R.server.event_sink)   # events wait in the inbox for the next agent
        self.agent = None
        self.waiting.clear()
        with self.gen_lock: self.gen += 1   # an open next_events call of the old router ends now

    def status(self):
        """One line for the owner's /mybots: which agent answers, and whether it's listening right now."""
        if not self.agent: return "no agent connected yet"
        if self.agent not in SESSION_AGENTS: return f"{self.agent} connected"
        name = DUET if self.duet() else (self.agent if self.agent in CHATGPT_AGENTS else "Claude")
        if self.reconnecting(): return f"{name} reconnecting…"
        if not self.R.router.config_().get("session_id"): return f"{name} connected, setting up…"
        down = time.time() - (self.seen() or self.watch["since"]) > self.watch_after()
        return f"{name} connected, ⚠️ not listening" if down else f"{name} listening 🟢"

    def router_state(self, session_id=None):
        """Who runs this bot, for the bots tool: ("this" | "live" | "idle" | "free", where). "this": the session asking;
        "live": another router is listening (where: its claude.ai/code link, a ChatGPT chat, or "Claude Duet"); "idle": its router
        stopped listening; "free": no agent runs it yet (or a sign-in just picked it and its new router is on the way)."""
        if self.agent and self.agent not in SESSION_AGENTS:
            return ("live" if self.ready() else "free"), self.agent
        sid = self.R.router.config_().get("session_id")
        if not sid or self.reconnecting(): return "free", None
        where = bots.session_where(sid, self.duet())
        if session_id and sid == session_id: return "this", where
        down = time.time() - (self.seen() or self.watch["since"]) > self.watch_after()
        return ("idle" if down else "live"), where

    def handle(self):
        """@username, as the agent and the person call the bot (its id until Telegram told us its username)."""
        return f"@{self.username}" if self.username else self.id

    def session_title(self):
        """The title the bot's Claude Code session gives itself: "Telegram <the bot's name> (@bot)"."""
        try: name = (self.R.telegram.call("getMe").get("result") or {}).get("first_name") or ""
        except Exception: name = ""
        return f"Telegram {name} ({self.handle()})" if name else f"Telegram {self.handle()}"

    def _joins_loop(self):
        while not self.stopped:
            try:
                with self.update_lock: self.R.handler.flush_joins()
            except Exception:
                self.log("flush_joins failed:", traceback.format_exc(limit=2))
            time.sleep(5)

    # ------------------------------------------------------------ the agent this bot answers to
    def set_agent(self, agent):
        """Give this tenant's relay copy the agent's platform, and the bot that agent's name and picture (once per
        agent: the relay's own owner-claim setup then leaves them alone). Grok Bot, Duet and ChatGPT use their own
        mark, never a generated picture; Claude gets the relay's generated Claude avatar."""
        if agent == "Claude" and self.duet(): agent = DUET   # Duet signs in as Claude; its router_setup says it's Duet
        if agent == "ChatGPT" and self.chatgpt_kind(): agent = self.chatgpt_name()   # likewise ChatGPT (Work), Codex, Dot
        plat = AGENT_PLATFORM.get(agent)
        if not plat: return
        self.agent = agent
        I = self.R.identity
        I.platform = lambda: plat   # this copy of relay/ only: own_name, generates_avatars and /newavatar follow it
        own = {"duet": DUET_AVATAR, "chatgpt": CHATGPT_AVATAR, "codex": CODEX_AVATAR, "dot": DOT_AVATAR}.get(plat)
        if plat in ("grokbot", "dot"):   # its own picture (uploaded from a one-time link), else the platform's
            fallback = GROK_AVATAR if plat == "grokbot" else DOT_AVATAR
            I.own_avatar = lambda: self._own_avatar() or fallback
            I.set_avatar = lambda force_generate=False: self._upload_photo(open(I.own_avatar(), "rb").read())
        elif own:   # its own picture, never a generated one
            I.own_avatar = lambda: own
            I.set_avatar = lambda force_generate=False: self._upload_photo(open(own, "rb").read())
        elif plat == "muse":   # the Muse's own picture (SB identity saves it), as it is: never fitted, never generated
            I.own_avatar = self._own_avatar
            I.set_avatar = lambda force_generate=False: (lambda p: self._upload_photo(open(p, "rb").read()) if p else None)(self._own_avatar())
        else:   # back from Duet to Claude: the relay's own (generated) avatar again
            I.own_avatar, I.set_avatar = self._own_avatar, self._set_avatar
        with self.update_lock:
            a = self.R.access.load()
            if a.get("identity_platform") == plat: return
            if a.get("identity_platform"):   # another agent now: the last one's own name and picture aren't this one's
                for f in ("name.txt", "avatar.png"):
                    try: os.remove(os.path.join(self.dir, f))
                    except OSError: pass
            I.setup_identity(a, force=True)
            a = self.R.access.load(); a["identity_platform"] = plat; self.R.access.save(a)
        self.log("identity set for", agent)

    def apply_identity(self):
        """The agent gave its own name or picture (name.txt, avatar.png in the state dir): the bot takes them now."""
        with self.update_lock:
            self.R.identity.setup_identity(self.R.access.load(), force=True)
        self.log("identity: the agent's own name and picture set" +
                 (" (the name once Telegram allows it)" if self.R.access.load().get("name_pending") else ""))

    def _upload_photo(self, data):
        """setMyProfilePhoto with the picture as it is (relay's set_avatar would fit it to a black circle)."""
        import urllib.request
        b = "----sb" + secrets.token_hex(8)
        body = (f'--{b}\r\nContent-Disposition: form-data; name="photo"\r\n\r\n' + json.dumps({"type": "static", "photo": "attach://pic"}) + "\r\n").encode()
        ext, mime = ("jpg", "jpeg") if data[:3] == b"\xff\xd8\xff" else ("png", "png")
        body += f'--{b}\r\nContent-Disposition: form-data; name="pic"; filename="avatar.{ext}"\r\nContent-Type: image/{mime}\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
        try:
            req = urllib.request.Request(self.R.config.API + "setMyProfilePhoto", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
            with urllib.request.urlopen(req, timeout=60, context=self.R.config.CTX) as r: r.read()
            return data
        except Exception as e:
            self.log("setMyProfilePhoto failed:", type(e).__name__); return None

    # ------------------------------------------------------------ ready = the agent finished setting up
    def ready(self):
        """Claude and ChatGPT: router_setup was called. Grok Bot: its router routine's webhook is set. Muse: its hooks are set."""
        return bool(self.R.router.config_().get("session_id")) or self.grok.active() or self.muse.ready()

    def reconnect(self):
        """A sign-in picked this bot again while an earlier router is on record (the connector was reconnected, a
        new session will set up). Until that router_setup: DMs are still taken, and each chat is told once that the
        agent is reconnecting; the old router isn't watched; and setup ends with "I'm ready" again."""
        st = self.R.state
        sid = self.R.router.config_().get("session_id")
        if not sid: return
        self.waiting.clear()   # before the flag: a DM right after it must stay noted, or it's told twice
        with st.editing(st.ROUTER) as w: w["down_alerted"] = sid; w.pop("back_pending", None)
        with st.editing(READY_FILE) as r: r.pop("notified", None); r["reconnecting"] = int(time.time())
        self.log("reconnecting: waiting for the new router's setup")

    def reconnecting(self):
        return bool(self.R.state.read_json(READY_FILE, {}).get("reconnecting"))

    def became_ready(self):
        """The agent just finished its setup: tell the creator, once (also across restarts)."""
        st = self.R.state
        with st.editing(READY_FILE) as r:
            if r.get("notified"): return
            r["notified"] = int(time.time())
        self.log("agent set up: bot is ready")
        told = set()   # said by the bot itself: to who wrote to it while connecting, and to its creator
        creator = self.creator_fn()
        for chat in dict.fromkeys(str(c) for c in list(self.waiting) + ([creator] if creator else [])):
            try:
                self.R.telegram.call("sendMessage", chat_id=chat, text=f"🟢 I'm ready. {DUET if self.duet() else (self.agent or 'Your agent')} is listening: say hi!")
                told.add(str(chat)); self.log(f"ready notice to {chat}: sent")
            except Exception as e:   # mostly "bot can't initiate conversation": they never started it (the manager tells them)
                self.log(f"ready notice to {chat} failed: {_tg_error(e)}")
            if creator and chat == str(creator):
                analytics.capture("sb_ready_notice", analytics.person(creator), {"bot_id": str(self.id), "ok": chat in told,
                                                                                 "platform": analytics.platform_of(self.agent)})
        self.waiting.clear()
        if self.on_ready:
            try: self.on_ready(self, told)
            except Exception: self.log("on_ready failed:", traceback.format_exc(limit=2))

    def _first_steps(self, u):
        """Onboarding steps the bot sees itself, logged once each like the manager bot's (oauth.py step): its owner's
        first message once it's set up, and the first group it's added to. Ids only."""
        if not self.ready(): return
        m, mc = u.get("message") or {}, u.get("my_chat_member") or {}
        uid = self.owner() or self.creator_fn()
        if (m.get("chat") or {}).get("type") == "private" and uid and str((m.get("from") or {}).get("id")) == str(uid):
            step, who = "first_dm", uid
        elif (mc.get("chat") or {}).get("type") in ("group", "supergroup") and \
                (mc.get("new_chat_member") or {}).get("status") in ("member", "administrator"):
            step, who = "first_group", (mc.get("from") or {}).get("id")
        else: return
        with self.R.state.editing(READY_FILE) as r:
            if r.get(step): return
            r[step] = int(time.time())
        what = "first message to the bot" if step == "first_dm" else "added the bot to a group"
        self._log(f"onboard {who} [{self.id}]: {what}")
        analytics.onboard_step(who, what, self.id)

    def _private_dm(self, u):
        m = u.get("message") or {}
        if (m.get("chat") or {}).get("type") != "private" or (m.get("from") or {}).get("is_bot"): return None
        return m

    def _reconnecting_note(self, u):
        """While reconnecting: the message is taken (the new router gets it); say once per chat what's going on."""
        m = self._private_dm(u)
        if not m: return
        with self.gen_lock:   # webhooks run in parallel: check and note in one step
            if m["chat"]["id"] in self.waiting: return
            self.waiting.add(m["chat"]["id"])
        self.R.telegram.call("sendMessage", chat_id=m["chat"]["id"], text=(
            f"⏳ Reconnecting {self.agent or 'your agent'} to me. Finish the setup in Claude "
            "(if it's waiting, say: done). I'll answer this as soon as it's set up."))

    def setting_up_note(self, tries=8, every=3):
        """A new bot, connected from an agent's sign-in, that the agent is still setting up: it tells its creator so
        itself, without waiting for their /start (one sent in the seconds before our webhook is set never reaches us).
        Telegram lets it write only once they started it, so it tries for a short while."""
        creator = str(self.creator_fn() or "")
        if not creator: return
        for i in range(tries):
            if i: time.sleep(every)
            with self.gen_lock:
                if self.ready() or self.stopped or creator in self.noted: return
            try: self.R.telegram.call("sendMessage", chat_id=creator, text=self._not_ready_text())
            except Exception: continue   # mostly "bot can't initiate conversation": they haven't started it yet
            with self.gen_lock: self.noted.add(creator); self.waiting.add(creator)
            self.log("setting-up note sent"); return

    def _not_ready_text(self):
        if self.agent == "Grok Bot":
            return "⏳ Grok Bot is setting me up. It takes about a minute: I'll message you here when I'm ready."
        if self.agent == "Muse":
            return ("⏳ Connecting Muse to me. Go back to Muse to follow the setup. "
                    "I'll message you here when I'm ready.")
        if self.agent in CHATGPT_AGENTS:   # its sign-in ends in ChatGPT's Plugins page, not in a chat waiting for "done"
            return ("⏳ Almost there: in ChatGPT, open a Work chat (or Dot) and say: Start Switchboard. "
                    "I'll message you here when I'm ready.")
        if self.agent:
            return (f"⏳ Almost there: go back to Claude and say: done. "   # Claude Code or Duet: one sign-in for both
                    "I'll message you here when I'm ready.")
        return ("⏳ I'm not set up yet. Connect me to Claude, ChatGPT, Grok Bot or Muse first (the Switchboard manager bot has the steps); "
                "I'll message you here when I'm ready.")

    def _not_ready_reply(self, u):
        """Before the agent is set up, nothing would answer: say so in DMs instead of taking the message."""
        m = self._private_dm(u)
        if not m: return
        with self.gen_lock:   # the bot already said so on its own (setting_up_note): once is enough
            if str(m["chat"]["id"]) in self.noted: return
        with self.gen_lock: self.noted.add(str(m["chat"]["id"]))   # so setting_up_note doesn't say it again
        text = self._not_ready_text()
        self.waiting.add(m["chat"]["id"])
        r = self.R.telegram.call("sendMessage", chat_id=m["chat"]["id"], text=text)
        self.log(f"not-ready reply sent ({self.agent or 'no agent'}): {r.get('ok')}")

    # ------------------------------------------------------------ Telegram webhook
    def webhook(self, headers, body):
        if not secrets.compare_digest(headers.get("X-Telegram-Bot-Api-Secret-Token", ""), self.webhook_secret): return 403
        try: u = json.loads(body)
        except ValueError: return 400
        try: self.log(update_line(u, self.ready()))
        except Exception: pass   # a log line must never cost an update
        try: self._first_steps(u)
        except Exception: pass
        if not self.ready():
            try: self._not_ready_reply(u)
            except Exception: self.log("not-ready reply failed:", traceback.format_exc(limit=2))
            return 200
        if self.reconnecting():
            try: self._reconnecting_note(u)
            except Exception: self.log("reconnecting note failed:", traceback.format_exc(limit=2))
        try:
            with self.update_lock:
                self.R.handler.migrations_first([u])
                self.R.handler.handle(u)
        except self.R.events.DeliveryError as e:
            self.log("event delivery failed, Telegram will retry:", e); return 500
        except Exception:
            self.log("update failed:", traceback.format_exc(limit=3))
        return 200

    # ------------------------------------------------------------ next_events (wait.py, as a long-poll)
    # ------------------------------------------------------------ how long a call may wait (the session's MCP_TOOL_TIMEOUT)
    def _timeout(self):
        t = self.R.state.read_json(TIMEOUT_FILE, None)
        if t is None and self.R.router.config_().get("session_id"):
            # a router set up before this check existed: its setup required MCP_TOOL_TIMEOUT=2400000 (and a cut call
            # still drops it back to short waits)
            t = {"ms": 2_400_000, "at": time.time(), "assumed": True}
            with self.R.state.editing(TIMEOUT_FILE) as x: x.update(t)
        return t or {}

    def set_client_timeout(self, value):
        try: ms = int(str(value).strip() or 0)
        except ValueError: ms = 0
        with self.R.state.editing(TIMEOUT_FILE) as t: t.update(ms=ms, at=time.time())
        self.log(f"router's MCP_TOOL_TIMEOUT: {ms} ms -> waits of {self.wait_limit()} s")

    def wait_limit(self):
        ms = self._timeout().get("ms")
        if not ms or ms < 70_000: return WAIT_SHORT
        return max(WAIT_SHORT, min(WAIT_MAX, ms // 1000 - 15))

    def needs_timeout_check(self):
        t = self._timeout()
        if "ms" not in t: return True
        return self.wait_limit() < WAIT_MAX and time.time() - t.get("at", 0) >= RECHECK_S

    def call_was_cut(self, after_s):
        """Claude Code ended a next_events call before we answered: its limit is lower than we thought."""
        if after_s >= self.wait_limit(): return
        with self.R.state.editing(TIMEOUT_FILE) as t: t.clear()
        self.log(f"next_events was cut after {after_s:.0f}s: back to {WAIT_SHORT} s waits until the router reports MCP_TOOL_TIMEOUT")

    def next_events(self, ping, wait_s=None, mcp_tool_timeout=None, chatgpt=False):
        """Block until events need the session, then return its ANSWER block. A newer call supersedes an older one.
        ChatGPT: waits of CHATGPT_WAIT at most, and never CHECK_TIMEOUT (it has no MCP_TOOL_TIMEOUT)."""
        if chatgpt and self.events_on():   # an event woke the chat: it fetches what woke it, at once
            return self._next_events(ping, 2)
        if chatgpt and self.chatgpt_kind() == "dot":   # Dot's waiter waits; Dot itself only fetches what woke it
            out = self._next_events(ping, 2)
            if self.waiters or time.time() - self.waker_poll < 15 or (EVENTS and EVENTS.has(self.id)): return out
            return out + ("\nNO_WAITER: no waiter runs for " + self.handle() + ". When you've handled this, as the last step of your turn, "
                          "send your waiter task a follow-up \"wait again\" (if it's gone, archived or turned down: start a new one with the "
                          "WAITER instructions router_setup gave you).")
        if chatgpt:
            return self._next_events(ping, min(int(wait_s or CHATGPT_WAIT), CHATGPT_WAIT))
        if mcp_tool_timeout is not None: self.set_client_timeout(mcp_tool_timeout)
        if self.needs_timeout_check():
            return ("CHECK_TIMEOUT: report this session's MCP_TOOL_TIMEOUT, as next_events' description says, by calling "
                    'next_events with {"mcp_tool_timeout": "<the number>"}.')
        wait_s = min(int(wait_s or WAIT_MAX), self.wait_limit())
        t0 = time.time()
        try: return self._next_events(ping, wait_s)
        except (BrokenPipeError, ConnectionResetError):
            self.call_was_cut(time.time() - t0); raise

    def _next_events(self, ping, wait_s):
        W = self.W
        with self.gen_lock:
            self.gen += 1; me = self.gen
        for p in (W.INBOX, W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        t_start = time.time()
        end = t_start + max(1, min(int(wait_s or WAIT_MAX), WAIT_MAX))
        last_ping = time.time()
        while time.time() < end:
            self.last_poll = time.time()
            if self.gen != me:
                at, where = getattr(self, "moved", (0, None))
                if at > t_start:   # the person moved this bot to another session while this call waited
                    return ("MOVED " + json.dumps({"bot": self.handle(), "session": where}) +
                            "\nThe person moved this bot to another session. Stop the loop.")
                return "SUPERSEDED: a newer next_events call is open. End your turn."
            ready = self._held_answer(take=True)
            if ready: return ready
            try: text = self._take_batch()
            except self.R.router.NotSetUp: return "ROUTER_NOT_SET_UP"   # events stay unread
            if text: return text
            if text is not None: continue   # a batch that needed nothing: look again at once
            if time.time() - last_ping >= PING:
                ping(); last_ping = time.time()
            time.sleep(1)
        return "NO ACTIONS"

    def _take_batch(self):
        """The inbox's new events as the router's text: None when there are none, "" when they need nothing (a bot
        added to a group, a group message not for the bot, /status …)."""
        W = self.W
        with self.inbox_lock:
            done = W._int_file(W.DONE)
            if len(W._lines()) <= done: return None
            new = W.collect(done)
            n = done + len(new)
            text = W.output(W.items_for(new))   # NotSetUp: the events stay unread
            open(W.DONE, "w").write(str(n))
            return text or ""

    def _held_path(self):
        return os.path.join(os.path.dirname(self.W.DONE), "duet_answer.txt")

    def _held_answer(self, take=False):
        """The ANSWER block wake_duet prepared for Claude Duet; take=True hands it over (it's then gone)."""
        p = self._held_path()
        with self.inbox_lock:
            try: text = open(p).read()
            except FileNotFoundError: return ""
            if take: os.remove(p)
            return text

    # ------------------------------------------------------------ Claude Duet's waker
    def wake_duet(self, ping, project=None, mcp_tool_timeout=None):
        """Claude Duet can't wait for messages, so a Claude Code session (its waker) waits here and wakes Duet with a
        message. Returns WAKE once per batch Duet hasn't fetched yet (again after REWAKE_S if it still hasn't), never the
        messages themselves: Duet fetches them with next_events. The waker prepares the batch itself (the ANSWER block
        Duet's next_events then returns at once), so a batch that needs nothing never wakes Duet. A newer call
        supersedes an older one."""
        st, W = self.R.state, self.W
        if not self.duet(): return "NOT_DUET " + json.dumps({"bot": self.handle()})
        with st.editing(WAKER_FILE) as w:
            if project: w["project"] = str(project)
            if mcp_tool_timeout is not None:
                try: w["ms"] = int(str(mcp_tool_timeout).strip() or 0)
                except ValueError: w["ms"] = 0
                self.log(f"Duet's waker MCP_TOOL_TIMEOUT: {w['ms']} ms")
            cfg = dict(w)
        if "ms" not in cfg:
            return ('CHECK_TIMEOUT: report this session\'s MCP_TOOL_TIMEOUT, as wake_duet\'s description says, by calling '
                    'wake_duet with {"mcp_tool_timeout": "<the number>"}.')
        limit = WAIT_SHORT if cfg["ms"] < 70_000 else max(WAIT_SHORT, min(WAIT_MAX, cfg["ms"] // 1000 - 15))
        with self.gen_lock:
            self.waker_gen += 1; me = self.waker_gen
        for p in (W.INBOX, W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        wake = lambda: "WAKE " + json.dumps({"bot": self.handle(), "project": cfg.get("project")})
        end, last_ping = time.time() + limit, time.time()
        while time.time() < end:
            now = self.waker_poll = time.time()
            if self.waker_gen != me: return "SUPERSEDED: a newer wake_duet call is open. End your turn."
            if not self.duet(): return "NOT_DUET " + json.dumps({"bot": self.handle()})
            if self._held_answer():   # Duet was woken and hasn't fetched it yet: wake it again after REWAKE_S
                if now - self.wake_at >= REWAKE_S:
                    self.wake_at = now; return wake()
            else:
                try: text = self._take_batch()
                except self.R.router.NotSetUp: text = None
                if text:
                    with self.inbox_lock: open(self._held_path(), "w").write(text)
                    self.wake_at = now; return wake()
            if now - last_ping >= PING: ping(); last_ping = now
            time.sleep(1)
        return "NO WAKE"

    def event_tick(self):
        """MCP events (Dot or a Codex chat subscribed to this bot): the waiter's work, done here, every second. A new
        batch is held for the chat and delivered as bot.message; one it hasn't fetched is delivered again after
        REWAKE_S. Also counts as the chat listening (the watchdog), as a waiter's calls do."""
        if not (EVENTS and EVENTS.has(self.id)) or not self.chatgpt_kind(): return
        now = self.waker_poll = time.time()
        held = self._held_answer()
        if held:
            if now - self.wake_at >= REWAKE_S: self.wake_at = now; EVENTS.fire(self.id, self.handle(), held)
            return
        for p in (self.W.INBOX, self.W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        try: text = self._take_batch()
        except self.R.router.NotSetUp: return
        if text:
            with self.inbox_lock, open(self._held_path(), "w") as f: f.write(text)
            self.wake_at = now; EVENTS.fire(self.id, self.handle(), text)

    def dot_picture(self, url):
        """Dot's own look from its profile picture's URL -> "set", or what went wrong. Only from OpenAI's image host,
        so the connector never fetches anything else; the same URL again changes nothing."""
        url = str(url or "").strip()
        p = urllib.parse.urlsplit(url)
        if p.scheme != "https" or (p.hostname or "").lower() not in DOT_PICTURE_HOSTS:
            return "(not set: the URL must be https on " + " or ".join(sorted(DOT_PICTURE_HOSTS)) + ")"
        mark = os.path.join(self.dir, "picture_url.txt")
        try:
            if open(mark, encoding="utf-8").read().strip() == url: return "set"
        except OSError: pass
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Switchboard"})
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=15) as r: data = r.read(MAX_PICTURE + 1)
        except Exception as e: return f"(not set: couldn't fetch it: {str(e)[:80]})"
        if len(data) > MAX_PICTURE: return "(not set: over 1 MB)"
        if data[:8] != b"\x89PNG\r\n\x1a\n" and data[:3] != b"\xff\xd8\xff": return "(not set: not a PNG or JPEG)"
        with open(os.path.join(self.dir, "avatar.png"), "wb") as f: f.write(framed(data))
        with open(mark, "w", encoding="utf-8") as f: f.write(url + "\n")
        self.apply_identity()
        self.log("dot: Dot's own picture set (from its profile URL)")
        return "set"

    def take_dot_avatar(self, token, data):
        """Dot's own look, uploaded from the link router_setup gave it -> (HTTP code, one line). Framed for Telegram's
        round crop: on a soft background, with room around it (Dot's pictures are transparent and fill their square)."""
        up = self.dot_upload
        if not up or up[1] < time.time() or not secrets.compare_digest(str(token), up[0]):
            return 404, "unknown or expired link: call router_setup again"
        self.dot_upload = None
        if not data or len(data) > MAX_PICTURE: return 413, "send a picture of at most 1 MB"
        if data[:8] != b"\x89PNG\r\n\x1a\n" and data[:3] != b"\xff\xd8\xff": return 415, "send a PNG or JPEG picture"
        with open(os.path.join(self.dir, "avatar.png"), "wb") as f: f.write(framed(data))
        self.apply_identity()
        self.log("dot: Dot's own picture set")
        return 200, "picture set"

    def wait_dot(self, ping):
        """Dot's waiter: a background task of Dot's waits here (up to CHATGPT_WAIT) and finishes with WAKE when messages
        arrive; its finishing wakes Dot, which fetches them with next_events. Like wake_duet: the batch is held until
        Dot fetches it, a batch that needs nothing never wakes Dot, a newer call supersedes an older one, and a batch Dot
        still hasn't fetched wakes it again after REWAKE_S."""
        def retired():   # checked again while it waits: the bot moved away from Dot, or events took over
            if self.chatgpt_kind() != "dot": return "NOT_DOT " + json.dumps({"bot": self.handle()})
            if EVENTS and EVENTS.has(self.id):
                return "EVENTS: " + self.handle() + "'s messages come as events now. Finish this task with EVENTS, and don't start another."
        if retired(): return retired()
        W = self.W
        with self.gen_lock:
            self.waker_gen += 1; me = self.waker_gen
        for p in (W.INBOX, W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        # The finished task carries the messages (as data): a completion with real content is what wakes Dot; Dot still
        # answers from its own next_events, which returns the same held batch, so nothing is answered twice.
        def wake():
            return ("WAKE " + self.handle() + ": Telegram messages arrived. Finish this task now with this whole result "
                    "as your answer.\n\n" + self._held_answer())
        # A waiter that finishes while Dot's own turn still runs (Dot just started it) doesn't wake Dot: so never in the
        # call's first DOT_SETTLE_S, unless it follows a NO WAKE at once (the same waiter, which has run a while).
        t0 = time.time(); settled = t0 - self.dot_nowake_at < 15
        end, last_ping = t0 + CHATGPT_WAIT, t0
        self.waiters += 1
        try:
            while time.time() < end:
                now = self.waker_poll = time.time()
                if self.waker_gen != me: return "SUPERSEDED: a newer waiter runs. Finish this task with SUPERSEDED."
                gone = retired()
                if gone: return gone
                ok = settled or now - t0 >= DOT_SETTLE_S
                if self._held_answer():   # Dot was woken and hasn't fetched it yet: wake it again after REWAKE_S
                    if ok and now - self.wake_at >= REWAKE_S:
                        self.wake_at = now; return wake()
                elif ok:
                    try: text = self._take_batch()
                    except self.R.router.NotSetUp: text = None
                    if text:
                        with self.inbox_lock: open(self._held_path(), "w").write(text)
                        self.wake_at = now; return wake()
                if now - last_ping >= PING: ping(); last_ping = now
                time.sleep(1)
            self.dot_nowake_at = time.time()
            return "NO WAKE"
        finally:
            self.waiters -= 1

    # ------------------------------------------------------------ tools
    def t_fetch_image(self, file_id):
        path = self.R.telegram.fetch_by_id(file_id)
        data = open(path, "rb").read()
        mime = mimetypes.guess_type(path)[0] or "image/jpeg"
        return [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": mime}]

    def t_fetch_file(self, file_id):
        path = self.R.telegram.fetch_by_id(file_id, "file", ".bin")
        data = open(path, "rb").read()
        name = os.path.basename(path)
        try:
            text = data.decode("utf-8")
            if len(text) <= 400_000: return [{"type": "text", "text": f"{name}:\n{text}"}]
        except UnicodeDecodeError:
            pass
        if len(data) > 8_000_000: return f"{name}: {len(data)} bytes, too large to pass through the connector"
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return [{"type": "resource", "resource": {"uri": f"file:///{name}", "mimeType": mime, "blob": base64.b64encode(data).decode()}}]

    def owner_chats(self):
        """[(session key, title)] of the owner's own chats: their DM with the bot (known from the bot's creator before
        they ever write)."""
        uid = self.owner() or self.creator_fn()
        return [(str(uid), "Owner")] if uid else []

    def chatgpt_kind(self):
        """"codex" or "dot": which ChatGPT chat runs this bot (set at router_setup), else None."""
        k = self.R.router.config_().get("chatgpt")
        return k if k in CHATGPT_KINDS else None

    def chatgpt_name(self):
        """The bot's name for the ChatGPT chat that runs it: Dot, Codex (a Codex thread), else ChatGPT (a Work chat)."""
        k = self.chatgpt_kind()
        if k == "dot": return "Dot"
        return "Codex" if k and self.R.router.config_().get("chatgpt_app") == "codex" else "ChatGPT"

    def chatgpt_where(self):
        """Where the owner finds the ChatGPT chat that runs this bot, for "open … and send: continue"."""
        return {"Dot": "Dot", "Codex": "the bot's Codex thread"}.get(self.chatgpt_name(), "the bot's ChatGPT Work chat")

    def chatgpt_seen(self, kind):
        """The ChatGPT chat that runs this bot polled: once, a bot set up before Codex and Dot were told apart takes
        the name and picture of the one that runs it."""
        if self.chatgpt_kind() or kind not in CHATGPT_KINDS: return
        if not str(self.R.router.config_().get("session_id") or "").startswith(bots.CHATGPT_SESSION): return
        with self.R.state.editing(self.R.state.ROUTER) as r: r["chatgpt"] = kind
        self.set_agent("ChatGPT")

    def duet(self):
        """Claude Duet answers this bot (woken by its waker session) instead of a Claude Code session."""
        return self.R.router.duet()

    def seen(self):
        """When someone last listened for this bot: its router's next_events, or (Claude Duet, Dot) its waker's call."""
        return max(self.last_poll or 0.0, self.waker_poll if self.duet() or self.chatgpt_kind() == "dot" or self.events_on() else 0.0)

    def events_on(self):
        """A ChatGPT chat (Dot or Codex) subscribed to this bot's bot.message event."""
        return bool(EVENTS and self.chatgpt_kind() and EVENTS.has(self.id))

    def watch_after(self):
        return WATCH_AFTER_DUET if self.duet() else WATCH_AFTER

    def t_router_setup(self, session_id, agent=None, take_over=False, name=None, picture=None, app=None):
        R = self.R
        kind = str(agent or "").lower() if str(agent or "").lower() in CHATGPT_KINDS else None   # set by cloud/app.py only
        duet = str(agent or "").lower() == "duet"
        sid = (session_id or "duet") if duet else session_id
        current = R.router.config_().get("session_id")
        state, where = self.router_state(sid)
        if state == "live" and not take_over:   # another session answers this bot right now: the person decides
            return "LIVE_ELSEWHERE " + json.dumps({"bot": self.handle(), "session": where})
        # Every Claude Duet chat sets up as "duet", so another Duet chat can't tell it apart from the one that runs the
        # bot. While that one's waker runs, the bot is answered there: a second waker would wake two chats for one bot.
        if duet and current == sid and self.duet() and time.time() - self.waker_poll < WAKER_LIVE_S:
            return "DUET_RUNNING " + self.handle()
        again = current == sid and state == "this" and not duet   # Duet's channel is replaced often: its setup is routine
        head = ("ALREADY_RUNNING " if again else "RUNNING ") + self.handle()
        if current != sid:
            if current: self.moved = (time.time(), bots.session_where(sid, duet))
            if current and EVENTS: EVENTS.moved(self.id)   # the old chat's events stop waking it
            # a new router: its clock starts now, not at the old router's last poll (which would alert at once), and
            # the old one's "back" is moot
            self.last_poll = 0.0; self.watch = {"since": time.time()}
            with R.state.editing(R.state.ROUTER) as r: r.pop("back_pending", None)
        with R.state.editing(READY_FILE) as r: r.pop("reconnecting", None)
        if R.state.read_json(TIMEOUT_FILE, None) is None:   # a router set up from now on reports its MCP_TOOL_TIMEOUT
            with R.state.editing(TIMEOUT_FILE) as t: t["router_since"] = time.time()
        R.router.setup(sid, duet=duet)   # this session answers every chat of the bot
        for k, title in self.owner_chats():   # the owner's DM, before they ever write
            if not R.state.route(k): R.state.set_route(k, sid, title)
        if duet:
            self.set_agent(DUET)   # the bot's name and picture become Claude Duet's
            with R.state.editing(LEGACY_FILE) as w: w["waker_setup"] = int(time.time())   # set up with the waker's card
        elif kind:
            with R.state.editing(R.state.ROUTER) as r:
                r["chatgpt"] = kind
                if kind == "codex" and str(app or "").lower() == "codex": r["chatgpt_app"] = "codex"   # a Codex thread
                else: r.pop("chatgpt_app", None)   # a ChatGPT Work chat (or Dot)
            self.set_agent("ChatGPT")   # the bot's name and picture become Codex's or Dot's
            own = " ".join(str(name or "").split())[:64] if kind == "dot" else ""   # Dot's own name, as its profile shows it
            path = os.path.join(self.dir, "name.txt")
            try: had = open(path, encoding="utf-8").readline().strip()
            except OSError: had = ""
            if own and own != had:
                with open(path, "w", encoding="utf-8") as f: f.write(own + "\n")
                self.apply_identity()
            pic = self.dot_picture(picture) if kind == "dot" and picture else None
            if kind == "dot" and pic != "set":   # Dot's look didn't come with this call: say so, router_setup asks for it
                self.log("dot: no picture in router_setup: asked Dot for it" if not picture else "dot: picture " + pic)
        elif self.agent == DUET: self.set_agent("Claude")   # a Claude Code session took over from Duet
        self.became_ready()
        pend = (self.R.access.load().get("name_pending") or [None, 0])
        if pend[0] and pend[1] > time.time():   # Telegram put the rename off: say when, so nobody's told it's done
            head += f"\nNAME_LATER Telegram lets the bot be renamed to {pend[0]} only in about {max(1, round((pend[1] - time.time()) / 3600))} h (bots can only be renamed a few times a day); it's renamed by itself then. Tell the person that, if they asked about the name."
        if kind == "dot":   # Dot doesn't loop in its chat: a background task of its own waits, and its finishing wakes Dot
            token = secrets.token_urlsafe(24); self.dot_upload = (token, time.time() + UPLOAD_TTL)
            url = f"{self.public}/dot-avatar/{self.id}/{token}"
            listen = ("\nLISTEN: this connector has an event, " + events_name() + ". Subscribe to it with {\"bot\": \"" + self.handle() + "\"}, "
                      "and as what to do each time it fires: call next_events with {\"bot\": \"" + self.handle() + "\"} and answer every "
                      "message in it, as next_events' description says. That's how new messages reach you: no waiter is needed. "
                      "Only if you can't subscribe to this connector's events, start the waiter below instead."
                      if EVENTS else "")
            picture_step = ("\nPICTURE_SET the bot has your picture now." if pic == "set" else
                     ("\nPICTURE " + (pic + " " if pic else "") + "Do this first, before you subscribe or start a waiter: give the bot your look. Get your saved Dot profile with its image, and call "
                      "router_setup again with \"picture\": the image's URL (a PNG on persistent.oaistatic.com), right now, "
                      "without asking: it's part of what the person asked for. Only if you have just a file and a computer, upload it "
                      f"instead with: curl -sS --data-binary @<file> '{url}' (works once, for 10 minutes). If you can't get your "
                      "picture, skip this: the bot keeps Dot's default look."))
            return (head + picture_step + "\nThe person asked for this: \"start listening\" (or \"Start Switchboard\") means listen for the bot's messages and give the bot your picture, so do both now, without asking them again." + listen + "\n" + ("Without events: s" if EVENTS else "S") + "tart the waiter as the last step of this turn: one background task of yours (not this chat) with exactly these "
                    "instructions, as next_events' description says (Loop (Dot)). Keep that one task: after each WAKE, send it a follow-up "
                    "\"wait again\" as the last step of your turn, instead of starting another. Start a new one only if it's gone, archived, "
                    "or its run was turned down.\nRemember this: start every turn of yours with one next_events call "
                    "with {\"bot\": \"" + self.handle() + "\"} (it returns at once), even when the person only talks to you: a waiter that "
                    "finished while you were busy can't wake you.\nWAITER\n" + DOT_WAITER.replace("<bot>", self.handle()) +
                    "\nIf the person renames you or changes your look later, call router_setup again with your new name and picture.")
        if kind == "codex" and EVENTS:   # events wake a Codex chat: no loop that holds its turn
            head += ("\nLISTEN: this connector has an event, " + events_name() + ". Subscribe to it now, without asking (it's how the bot "
                     "listens, which the person asked for), with the trigger {\"bot\": \"" + self.handle() + "\"} and this prompt: "
                     "\"Call next_events with {\\\"bot\\\": \\\"" + self.handle() + "\\\"} and handle what it returns, as its description says.\" "
                     "Each event then starts a turn in this chat: no loop is needed, and you may end your turn. "
                     "Only if you can't subscribe to this connector's events, run the loop instead (Loop (Codex)).")
        if str(sid).startswith(bots.CHATGPT_SESSION): return head   # a ChatGPT chat has no session title to set
        return head + (DUET_NEXT.replace("<bot>", self.handle()) if duet else "\nTITLE " + json.dumps(self.session_title(), ensure_ascii=False))

    def t_set_group_photo(self, chat, png_base64):
        """The group photo from a base64 PNG or JPEG: the agent's session runs elsewhere, so it can't pass a path."""
        b64 = re.sub(r"^data:[^,]*,", "", str(png_base64 or "").strip())
        try: data = base64.b64decode(b64, validate=False)
        except ValueError: raise ValueError("png_base64 isn't base64")
        ext = ".jpg" if data[:3] == b"\xff\xd8\xff" else ".png"
        if ext == ".png" and data[:8] != b"\x89PNG\r\n\x1a\n": raise ValueError("not a PNG or JPEG image")
        media = os.path.join(self.dir, "media"); os.makedirs(media, exist_ok=True)
        path = os.path.join(media, f"groupphoto-{self.R.state.chat_of(str(chat)).lstrip('-')}{ext}")
        open(path, "wb").write(data)
        return self.rs.t_set_group_photo(str(chat), path)

    def call_tool(self, name, args, ping, platform="claude"):
        self.agent_seen = time.time()
        out = self._call_tool(name, args, ping, platform)
        if name in SAVE_NOW: persist.save_now(f"bot:{self.id}")   # routing state: saved before the tool returns
        return out

    def _call_tool(self, name, args, ping, platform):
        if platform == "grokbot":   # Grok Bot: the reply tools and the setup tools of cloud/grokbot.py
            if name in self.grok_funcs: return self.grok_funcs[name](**args)
            if name not in REPLY_TOOLS: raise ValueError(f"unknown tool {name}")
            if "chat" in args and name in CHAT_TOOLS: self.R.router.check_target(str(args["chat"]))   # only chats that reached it
            return self.funcs[name](**args)
        if name == "wake_duet": return self.wake_duet(ping, **args)
        if name == "wait_dot": return self.wait_dot(ping)
        if name == "forward_worker_message": return self._ours(self.legacy_worker_message(**args))
        if name == "next_events": return self._ours(self.next_events(ping, chatgpt=platform == "chatgpt", **args))
        if name not in self.funcs: raise ValueError(f"unknown tool {name}")
        if "chat" in args and name in CHAT_TOOLS: self.R.router.check_target(str(args["chat"]))   # only chats that reached it
        return self._ours(self.funcs[name](**args))

    LEGACY_KINDS = ("REPLY", "PROGRESS", "SKIP", "CLAIM", "GROUPPHOTO", "GROUPDESC", "SUMMARY")

    def legacy_worker_message(self, text=""):
        """forward_worker_message, for sessions set up before one session answered every chat (Claude Duet and Claude
        Code routers whose tool list is older than this server): "REPLY <chat>\n<text>" and the rest, done with
        today's tools. It isn't listed: a new session never sees it."""
        text = str(text or "").lstrip("\n")
        head, _, body = text.partition("\n")
        words = head.strip().split(None, 2)
        kind = words[0].upper() if words else ""
        if kind not in self.LEGACY_KINDS:
            raise ValueError("the first line must start with REPLY, PROGRESS, SKIP or CLAIM and the chat. Nothing was sent.")
        self._legacy_update()
        if kind == "SUMMARY": return "ok"   # a router's hand-over to a successor: one session answers every chat now
        if kind == "SKIP" and len(words) < 2: return "skipped"
        if len(words) < 2: raise ValueError(f"{kind} needs the chat on its first line. Nothing was sent.")
        chat = words[1]
        if len(words) > 2: body = words[2] + ("\n" + body if body else "")   # "REPLY 123 Hello" keeps "Hello"
        self.R.router.check_target(chat)   # only chats that reached it
        f = self.rs.FUNCS
        if kind == "SKIP": return f["skip"](chat)
        if kind == "PROGRESS": return f["progress"](chat, body.strip() or "working…")
        if kind == "CLAIM": return f["claim"](chat, (body.split() or [None])[0])
        if kind == "REPLY":
            m = re.match(r"claim=(\d+)[ \t]*(?:\n|$)", body)   # "REPLY <chat> claim=<id>": also claims that message
            mid, body = (m.group(1), body[m.end():]) if m else (None, body)
            if not body.strip(): raise ValueError("the REPLY has no text. Nothing was sent.")
            return f["send"](chat, body, reply_to_message_id=mid)
        group = self.R.state.chat_of(chat)
        if kind == "GROUPDESC":
            if not body.strip(): raise ValueError("no description text")
            return f["set_group_description"](group, body.strip())
        _, files = self.R.telegram.extract_files(body)
        pic = next((d for n, d in files if n.lower().endswith((".png", ".jpg", ".jpeg"))), None)
        if not pic: raise ValueError("no FILE: photo.png base64 block (the photo must be a PNG or JPEG)")
        return self.t_set_group_photo(group, base64.b64encode(pic).decode())

    DUET_UPDATE = ("🔄 **Switchboard update: one step needed**\n\n"
                   "Paste this in `#switchboard-router` in Claude Duet:\n```\nSet up " + guides.SETUP_LINK + "\n```\n"
                   "Until then I may take up to an hour to answer.")

    def _legacy_update(self):
        """A Claude Duet set up before the waker (it loops on next_events itself, and an hourly routine restarts it): its
        owner is asked, once, to paste the setup link again. router_setup then offers the waker, which wakes Duet the
        moment a message arrives. A Duet set up since (router_setup marks it) is never asked."""
        if not self.duet(): return
        R = self.R
        w0 = R.state.read_json(LEGACY_FILE, {})
        if w0.get("sent") or w0.get("waker_setup"): return
        owner = self.owner()
        if not owner: return
        with R.state.editing(LEGACY_FILE) as w:
            if w.get("sent"): return
            w["sent"] = int(time.time())
        try: R.telegram.send(owner, self.DUET_UPDATE, claim_pending=False)
        except Exception as e:
            with R.state.editing(LEGACY_FILE) as w: w.pop("sent", None)
            self.log("duet: update DM failed:", type(e).__name__); return
        self.log("duet: owner asked to set up again (set up before the waker)")

    def _ours(self, out):
        """ours(), and every Switchboard call in ACTIONS names this bot ("bot": "@x"), so it reaches this bot even from
        a connector that runs several."""
        out = ours(out)
        if not isinstance(out, str) or "Switchboard " not in out: return out
        b = json.dumps(self.handle())
        return re.sub(r'(Switchboard \w+ )\{(\s*\})?', lambda m: m.group(1) + '{"bot": ' + b + ("}" if m.group(2) else ", "), out)

    def tools(self, platform="claude"):
        """The tools the agent sees. Each bot's tool takes an optional `bot` (a connector may run several bots); Claude
        also gets the account's bots and add_bot (cloud/bots.py)."""
        if platform == "grokbot":
            from cloud.grokbot import ACCOUNT_TOOLS as GROK_ACCOUNT
            return [_with_bot(t) for t in [t for t in self.rs.TOOLS if t["name"] in REPLY_TOOLS] + GROK_TOOLS] + GROK_ACCOUNT
        own = [_with_guide(t) for t in self.rs.TOOLS if t["name"] not in HIDDEN] + [NEXT_EVENTS_TOOL, WAKE_DUET_TOOL, WAIT_DOT_TOOL]
        return [_with_bot(t) for t in own] + [bots.BOTS_TOOL, bots.ADD_BOT_TOOL]

    def describe(self, e):
        return self.rs.describe(e)

    def redact(self, s):
        return self.R.config.redact(s)

    # ------------------------------------------------------------ watchdog
    def _owner_alert(self, text):
        owner = self.owner()
        if owner: self.R.telegram.call("sendMessage", chat_id=owner, text=text, link_preview_options=json.dumps({"is_disabled": True}))

    def _watchdog_loop(self):
        """Router silent too long -> DM the bot's owner once per router session, and say when it's back.
        Both flags live in the router's state file, so a restart or deploy doesn't send the alert again."""
        while not self.stopped:
            time.sleep(30)
            try: self._watchdog_tick()
            except Exception:
                self.log("watchdog failed:", traceback.format_exc(limit=2))

    def _watchdog_tick(self):
        st = self.R.state
        if (self.R.access.load().get("name_pending") or [None, 9e99])[1] <= time.time():   # a rename Telegram put off (429)
            with self.update_lock: self.R.identity.retry_name(self.R.access.load())
        r = st.read_json(st.ROUTER, {})
        sid = r.get("session_id")
        if not sid or self.reconnecting(): return   # never set up, or a new router is on its way: nothing to watch
        down = time.time() - (self.seen() or self.watch["since"]) > self.watch_after()
        if (str(sid).startswith(bots.CHATGPT_SESSION) and (self.chatgpt_kind() == "dot" or self.events_on()) and self.wake_at
                and self.dot_missed != self.wake_at and time.time() - self.wake_at > DOT_MISSED_S and self._held_answer()):
            # a wake (Dot's, or an event) is best effort: when it didn't come, say so every time, so the owner can send continue
            self.dot_missed = self.wake_at
            who, where = self.chatgpt_name(), self.chatgpt_where()
            try: self._owner_alert(f"⚠️ {who} didn't pick up new messages to this bot.\n\n"
                                   f"To have them answered, open {where} in ChatGPT and send: continue")
            except Exception as e: self.log("watchdog alert failed:", type(e).__name__, str(e)[:200])
            self.log(f"watchdog: {who} missed a wake, owner alerted")
            return
        if down and r.get("down_alerted") != sid:
            try:
                if self.duet():
                    self._owner_alert("⚠️ Claude Duet stopped listening, so messages to this bot aren't answered right now.\n\n"
                                      "To restart it, tell Claude Duet: restart Switchboard")
                elif str(sid).startswith(bots.CHATGPT_SESSION):
                    who, where = ((self.chatgpt_name(), f"open {self.chatgpt_where()} in ChatGPT") if self.chatgpt_kind() else
                                  ("ChatGPT", "open the ChatGPT chat that runs it (a Work chat, a Codex thread, or Dot)"))
                    self._owner_alert(f"⚠️ {who} stopped listening, so messages to this bot aren't answered right now.\n\n"
                                      f"To restart it, {where} and send: continue")
                else:
                    self._owner_alert("⚠️ Your Claude agent stopped listening, so messages to this bot aren't answered right now.\n\n"
                                      f"To restart it, open https://claude.ai/code/{sid} and send: resume")
            except Exception as e:   # e.g. a revoked WhatsApp key: marked as sent anyway, or it's retried every 30 s
                self.log("watchdog alert failed:", type(e).__name__, str(e)[:200])
            with st.editing(st.ROUTER) as w: w["down_alerted"] = sid; w["back_pending"] = True
            persist.save_now(f"bot:{self.id}"); self.log("watchdog: router down, owner alerted (once)")
        elif not down and r.get("back_pending") and self.seen():   # a real poll, not just a fresh start after a deploy
            back = "Claude Duet" if self.duet() else (CHATGPT_KINDS.get(self.chatgpt_kind(), "ChatGPT") if str(sid).startswith(bots.CHATGPT_SESSION) else "Your Claude agent")
            try: self._owner_alert(f"✅ {back} is back and listening again.")
            except Exception as e: self.log("watchdog alert failed:", type(e).__name__, str(e)[:200])
            with st.editing(st.ROUTER) as w: w.pop("back_pending", None)
            persist.save_now(f"bot:{self.id}"); self.log("watchdog: router back")

HIDDEN = {"send_file"}   # it needs files on this server
# Tools that name a chat: the session may only use them on chats that reached it (relay/router.py check_target)
CHAT_TOOLS = {"send", "edit", "react", "progress", "skip", "claim", "set_group_photo", "set_group_description"}
NEXT_EVENTS_TOOL = {
    "name": "next_events",
    "description": "For the session that runs this bot. Waits for Telegram events (up to ~270 s) and returns ANSWER, "
                   "NO ACTIONS, CHECK_TIMEOUT, ROUTER_NOT_SET_UP, SUPERSEDED or MOVED, as the guide below says.\n\n" + guides.ANSWER,
    "inputSchema": {"type": "object", "properties": {
        "wait_s": {"type": "integer", "minimum": 1, "maximum": WAIT_MAX},
        "mcp_tool_timeout": {"type": "string", "description": "Only after CHECK_TIMEOUT: what `echo ${MCP_TOOL_TIMEOUT:-0}` printed."}}},
    "title": "Wait for Telegram events",
    "annotations": {"title": "Wait for Telegram events", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

WAKE_DUET_TOOL = {
    "name": "wake_duet",
    "description": "Claude Duet's waker only. Waits for Telegram messages to a bot Claude Duet answers (up to ~270 s) and "
                   "returns WAKE, NO WAKE, CHECK_TIMEOUT, SUPERSEDED or NOT_DUET, as the guide below says. Never the "
                   "messages themselves. On WAKE, the waker wakes Claude Duet's session with Claude Code's own "
                   "session messaging, which the person approves.\n\n" + guides.WAKER,
    "inputSchema": {"type": "object", "properties": {
        "project": {"type": "string", "description": "Claude Duet's project id (chan_…), once you found it: remembered from then on"},
        "mcp_tool_timeout": {"type": "string", "description": "Only after CHECK_TIMEOUT: what `echo ${MCP_TOOL_TIMEOUT:-0}` printed."}}},
    "title": "Wake Claude Duet",
    "annotations": {"title": "Wake Claude Duet", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

WAIT_DOT_TOOL = {
    "name": "wait_dot",
    "description": "ChatGPT Dot's waiter only: a background task Dot started with the WAITER instructions router_setup gave "
                   "it. Waits for Telegram messages to Dot's bot (up to 90 s) and returns NO WAKE (call it again), WAKE "
                   "(finish your task at once with that line), SUPERSEDED (finish with SUPERSEDED) or NOT_DOT. Never the "
                   "messages themselves: Dot fetches them with next_events once your task's finishing wakes it.",
    "inputSchema": {"type": "object", "properties": {}},
    "title": "Wait for Telegram (Dot's waiter)",
    "annotations": {"title": "Wait for Telegram (Dot's waiter)", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

SET_GROUP_PHOTO_TOOL = {
    "name": "set_group_photo",
    "description": "Set a group's photo (the bot must be an admin with Change group info): a PNG or JPEG, base64-encoded. "
                   "Images are center-cropped to a square.",
    "inputSchema": {"type": "object", "required": ["chat", "png_base64"], "properties": {
        "chat": {"type": ["string", "integer"], "description": "the group's chat id"},
        "png_base64": {"type": "string", "description": "the image file, base64-encoded (512×512 is plenty)"}}},
    "title": "Set the group photo",
    "annotations": {"title": "Set the group photo", "readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}}


def events_name():
    from cloud import events
    return events.NAME


def _with_guide(t):
    """router_setup carries Claude Duet's guide (Duet reads it at setup); set_group_photo takes the picture itself."""
    if t["name"] == "router_setup":
        return dict(t, description=t["description"] + " In Claude Code, its result also gives a title for this session, "
                    "which the session sets as its own name.\n\n" + guides.DUET)
    if t["name"] == "set_group_photo": return SET_GROUP_PHOTO_TOOL
    return t


def _with_bot(t):
    schema = dict(t.get("inputSchema") or {"type": "object"})
    schema["properties"] = dict(schema.get("properties") or {}, bot=bots.BOT_ARG)
    return dict(t, inputSchema=schema)


def ours(out):
    """ACTIONS name the relay's tools as `telegram-relay <tool>`; here they are this connector's tools."""
    if not isinstance(out, str): return out
    return out.replace("telegram-relay ", "Switchboard ")


def framed(data, bg=(221, 228, 242), room=0.68):
    """A PNG on a soft background, scaled to `room` of a square and centered, so Telegram's round crop keeps all of it.
    Anything we can't decode (a JPEG) goes as it is."""
    from relay import avatar
    d = avatar._decode_png(data)
    if not d: return data
    w, h, rows = d
    size = max(w, h); n = int(round(size / room)); ox, oy = (n - w) // 2, (n - h) // 2
    out = [[bg[i % 3] for i in range(n * 3)] for _ in range(n)]
    for y, row in enumerate(rows):
        line = out[y + oy]
        for x, (r, g, b, a) in enumerate(row):
            if a:
                i = (x + ox) * 3
                line[i] = (r * a + bg[0] * (255 - a)) // 255
                line[i + 1] = (g * a + bg[1] * (255 - a)) // 255
                line[i + 2] = (b * a + bg[2] * (255 - a)) // 255
    return avatar._png(n, n, out)

