"""OAuth 2.1 for the claude.ai connector, with "Log in with Telegram" through the manager bot.

claude.ai's connector flow (MCP authorization spec):
  1. POST /mcp without a token -> 401 + WWW-Authenticate pointing at /.well-known/oauth-protected-resource.
  2. It reads /.well-known/oauth-authorization-server, registers itself at /register (dynamic client registration),
     and opens /authorize in the browser with PKCE (S256).
  3. Our /authorize page shows "Open Telegram": t.me/<manager>?start=login_<nonce>. The manager bot gets
     /start login_<nonce> from the user and offers to create a new bot (or reuse one of theirs), naming the app that
     asked. Creating the bot is the approval; picking an existing one asks again ("Connect @x to the app at <host>?")
     and that second tap is. A link someone else sends can't quietly connect their app to your bot.
  4. The page polls /authorize/poll with its own page secret; once approved it goes to redirect_uri?code=…&state=….
  5. claude.ai trades the code at /token (PKCE checked) for an access token and a refresh token.

Which bots: one server runs many bots, and one bot answers to one agent. A person may connect a bot they own (the
relay's access.json "owner") or, before anyone has claimed it, one they created through the manager bot. With several,
the manager bot asks which. A sign-in is a grant: its access and refresh tokens share it, and it holds a set of bots.
The sign-in's bot is the first; the agent adds more without signing in again (add_bot, server/account/bots.py): a bot created
from the link it shows joins the grant, and one of the person's other bots joins once they confirm it in Telegram.
So one connector per account runs several bots, one per agent session. Tokens are random, stored as SHA-256 hashes
in <cloud state>/oauth.json.

Which agent: Grok Bot's connector registers Cursor's callback, and ChatGPT's (Codex and Dots) a chatgpt.com one. Muse has no MCP, but its connections do OAuth with
dynamic registration; its setup prompt names the resource <public>/muse, so its tokens are marked "muse" and work on
the /muse endpoints (server/agents/muse/__init__.py). A refreshed token keeps its agent.

Log in with WhatsApp (Claude, ChatGPT and Grok Bot; Muse is built into WhatsApp): WhatsApp has no manager bot, so the page also
shows an 8-digit code. Sent to your agent in WhatsApp, the agent names the app and its host, and the owner's "yes" reply
is the approval (server/apps/whatsapp/bot.py). It binds the token to that agent's tenant.
Only an agent's creator can write to it, so the code's sender owns the agent. A tenant gets a few wrong codes per
10 minutes (approve_code); the code works once and for 10 minutes.

Env: MANAGER_BOT_TOKEN (the manager bot, with management mode on).
"""
import base64, hashlib, html, json, os, re, secrets, ssl, threading, time, urllib.parse, urllib.request

from server import analytics, plugins
from server.account.bots import AGENT_OF_PLATFORM
from server.apps.telegram import reach

ACCESS_TTL = 24 * 3600
REFRESH_TTL = 90 * 24 * 3600
LOGIN_TTL = 600
ASK_COOLDOWN = 3600   # after a Decline, the same account can't ask that sign-in again this long
MAX_ASKS = 3          # approval requests open at once per sign-in: a leaked link can't flood its owner
CLIENT_UNUSED_TTL = 3600   # an app that got no token this long after registering is dropped
MAX_UNUSED_CLIENTS = int(os.environ.get("CLOUD_MAX_UNUSED_CLIENTS", "1000"))   # apps waiting for their first sign-in
REFUSED_GONE_LOG_S = 86400   # a refused refresh from an app with no sign-in left is logged once a day
MAX_REDIRECT_URIS, MAX_URI_LEN = 5, 512
# Grok Build and Grok Bot register the first for their cloud and website, together with the second, which is where the
# desktop app signs in: on the person's own computer. register keeps https addresses only, so _returns_to allows it.
CURSOR_CALLBACK, CURSOR_DESKTOP_CALLBACK = "https://www.cursor.com/agents/mcp/oauth/callback", "http://localhost:8787/callback"
MAX_LOGINS = int(os.environ.get("CLOUD_MAX_LOGINS", "2000"))   # sign-ins waiting at once (kept in memory for LOGIN_TTL)
MAX_STATE_LEN = 1024
PICKABLE = ("claude", "chatgpt", "grokbot", "grokbuild", "antigravity", "muse")   # the agents a person can name at sign-in (OWN_URL ones usually come by it)
# agents with an address of their own, <public>/<path>: the sign-in's resource names it. Grok Build's callback is the same as Grok Bot's
ANTIGRAVITY_BACK = "/antigravity/signed-in"   # where the sign-in of an Antigravity chat's script returns (hold_code)
OWN_URL = {"muse": "muse", "grok-build": "grokbuild"}
# the sign-in's "Which AI?" cards: every AI Switchboard runs, each with the platform its sign-in is for (Claude Duet signs
# in as Claude, Codex and Dots as ChatGPT), its logo and its color
AI_CARDS = (("Claude", "claude", "claude-mark.svg", "#d97757"), ("Claude Duet", "claude", "duet-mark.svg", "#d97757"),
            ("ChatGPT", "chatgpt", "chatgpt-mark.svg", "#10a37f"), ("Codex", "chatgpt", "codex-mark.svg", "#7a6cf0"),
            ("Dots", "chatgpt", "dot-mark.svg", "#10a37f"), ("Grok Bot", "grokbot", "grokbot-mark.svg", "#8b9aa0"),
            ("Grok Build", "grokbuild", "grokbuild-mark.svg", "#8b9aa0"),
            ("Antigravity", "antigravity", "antigravity-mark.svg", "#3186ff"),
            ("Muse", "muse", "muse-mark.svg", "#1877f2"))
AGENTS = AGENT_OF_PLATFORM   # a token's platform -> the agent's name (every platform is named: no default)


def bot_app(bot_id):
    """The messaging app a bot is in, by how each app names its bots: a Telegram bot by its numeric id, a WhatsApp
    agent's tenant by "wa" and the agent's id. None for anything else: no app is the default."""
    b = str(bot_id or "")
    if b.isdigit(): return "telegram"
    if b.startswith("wa") and b[2:].isdigit(): return "whatsapp"
    return None
CODE_TTL = 120
POLL_GAP = 10   # the sign-in page asks every 1.5 s: a longer silence means it was in the background, or gone
# what the sign-in page may report about itself (static/signin.js, page_event): fixed names, nothing it shows or holds
PAGE_EVENTS = ("viewed", "telegram_opened", "hidden", "visible", "open_again_shown", "open_again_clicked",
               "open_again_app_clicked", "poll_failed",
               "going_back", "expired_shown", "left")
PAGE_STATUSES = ("new", "waiting_bot", "approved", "expired")
MAX_PAGE_EVENTS = 60   # per sign-in page
# session replay on every page the server serves (static/replay.js, OAuth._page): on whenever server analytics are
# (POSTHOG_PROJECT_TOKEN), through the website's PostHog proxy; SIGNIN_REPLAY=off turns it off
REPLAY_API = os.environ.get("POSTHOG_BROWSER_HOST", "https://e.useswitchboard.chat").strip().rstrip("/")
REPLAY = os.environ.get("SIGNIN_REPLAY", "on").strip().lower() not in ("off", "0", "false", "no")
PAGE_KEEP = 300        # a page's events are taken this long past its sign-in's end: going back and leaving come after it
WA_TRIES = 5   # wrong sign-in codes a WhatsApp tenant may send per LOGIN_TTL
CTX = ssl.create_default_context()
_lock = threading.Lock()

# the manager bot's profile (OAuth._profile): description <= 512, short description <= 120
MANAGER_DESCRIPTION = ("Switchboard gives you your own Telegram bot, answered by Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse.\n\n"
                       "Tap Start and I'll help you create it. The bot is yours: you own it in Telegram and can delete it "
                       "any time from @BotFather.")
MANAGER_SHORT = "Your own Telegram bot, answered by Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse."
MANAGER_COMMANDS = [{"command": "start", "description": "Create your bot, or see the ones you have"},
                    {"command": "mybots", "description": "Your bots: status, disconnect, privacy, delete data"}]


_STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
# a version for the sign-in page's script and styles, so a new deploy is never served a stale copy
ASSET_V = hashlib.sha256(b"".join(open(os.path.join(_STATIC, f), "rb").read()   # the pages' scripts and styles: a new version is a new URL
                                  for f in sorted(os.listdir(_STATIC)) if f.endswith((".js", ".css")))).hexdigest()[:10]


class OAuth:
    def __init__(self, state_dir, public_url, bots_fn, log, manager_token=None, default_bot=None, on_new_bot=None, on_connected=None,
                 whatsapp=False, manage=None):
        self.file = os.path.join(state_dir, "oauth.json")
        self.public, self.bots_fn, self.log = public_url, bots_fn, log
        self.default_bot = str(default_bot) if default_bot else None   # for tokens issued before tokens named a bot
        self.on_new_bot = on_new_bot
        self.on_connected = on_connected
        self.owner_tell = None   # the app sets it: (grant id, text) -> whether one of the grant's bots told its owner
        self.bot_label = None   # the app sets it: (bot id, name) -> how a code message names the bot it adds
        self._add_lock = threading.Lock()
        self.manage = manage   # the app's side of /mybots: status(bid), allowed(bid), disconnect(bid), forget(bid)
        self.mtoken = (manager_token or os.environ.get("MANAGER_BOT_TOKEN", "")).strip()
        self.mhook = secrets.token_urlsafe(24)       # path secret for the manager webhook
        self.mhook_header = secrets.token_urlsafe(24)
        self.manager_username = None
        self.logins = {}   # nonce -> {page, client_id, redirect_uri, challenge, state, exp, user, status}
        self.held = {}     # a chat's sign-in, by its state's hash -> {code or error, exp} (hold_code)
        self.codes = {}    # code -> {client_id, redirect_uri, challenge, user, exp, sid, at}
        self.used = {}     # code hash -> {sid, platform, exp}: codes already traded, so a second try is told apart from a wrong code
        self.pages = {}    # nonce -> {page, sid, platform, user, n, exp}: who may report a sign-in page's own events
        self.done = {}     # nonce -> {agent, name, user, exp}: sign-ins that went through, so tapping the link again says so
        self.whatsapp = whatsapp   # offer "Log in with WhatsApp" (a code sent to the agent)
        self.wa_tries = {}         # tenant id -> [times of wrong codes]
        self.adds = {}             # request id -> a bot being added to a grant (start_add); kept in memory for LOGIN_TTL
        self.refused = {}          # (client id, reason) -> [last logged, refusals since]: a client retrying is logged once a minute
        self.asks = {}             # ask id -> an account asking to use a sign-in, waiting for Approve or Decline (_ask_link)
        self.declined = {}         # (grant id, identity) -> until when that account can't ask that sign-in again
        self._migrate()

    # ------------------------------------------------------------ storage
    def _load(self):
        try: return json.load(open(self.file))
        except Exception: return {"clients": {}, "tokens": {}, "creators": {}, "grants": {}}

    def _migrate(self):
        """Tokens from before grants named one bot each: give each sign-in (its access and refresh tokens, which share
        app, person, bot and agent) a grant holding that bot."""
        with _lock:
            d = self._load(); grants = d.setdefault("grants", {}); made = {}
            for t in d["tokens"].values():
                if t.get("grant"): continue
                bot = t.get("bot") or self.default_bot
                k = (t.get("client_id"), t.get("user"), bot, t.get("platform"))
                if k not in made:
                    made[k] = "g_" + secrets.token_urlsafe(12)
                    grants[made[k]] = {"user": t.get("user"), "client_id": t.get("client_id"), "platform": t.get("platform"),
                                       "bots": [bot] if bot else []}
                t["grant"] = made[k]; t.pop("bot", None)
            # Records from before each sign-in named its agent and app: Claude was the only agent then, and a grant's
            # app is its sign-in's bot's. Written once here, so nothing at run time falls back to a default.
            fixed = False
            for r in list(d["tokens"].values()) + list(grants.values()):
                if not r.get("platform"): r["platform"] = "claude"; fixed = True
            for g in grants.values():
                if not g.get("app") and bot_app((g.get("bots") or [None])[0]):
                    g["app"] = bot_app(g["bots"][0]); fixed = True
            # Everyone who ever created a bot through us, kept when they delete it (forget_bot drops its creator), so a
            # second bot isn't counted as a new owner's first. Seeded once from the creators on record when it began.
            if "owners" not in d and os.path.exists(self.file):
                d["owners"] = sorted(set(d.get("creators", {}).values())); fixed = True
            if made or fixed: self._save(d)

    def _bots(self, d, t):
        """The bots a token's grant holds, oldest first."""
        return list((d.get("grants", {}).get(t.get("grant")) or {}).get("bots") or [])

    def _save(self, d):
        tmp = self.file + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f: json.dump(d, f)
        os.replace(tmp, self.file)

    @staticmethod
    def _h(tok): return hashlib.sha256(tok.encode()).hexdigest()

    # ------------------------------------------------------------ manager bot
    def _tg(self, method, **params):
        data = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list, bool)) else v) for k, v in params.items()}).encode()
        api = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")   # tests point this at a fake API
        req = urllib.request.Request(f"{api}/bot{self.mtoken}/{method}", data=data)
        try:
            with urllib.request.urlopen(req, timeout=30, context=CTX) as r: out = json.load(r)
        except urllib.error.HTTPError as e:
            try: out = json.load(e)
            except Exception: out = {"ok": False, "description": f"HTTP {e.code}"}
        except urllib.error.URLError as e:
            reach.failed(e); raise
        reach.ok()
        plugins.manager_outbound(self.mtoken, method, params, out)
        return out

    def creator(self, bot_id):
        return self._load()["creators"].get(str(bot_id))

    def bots_for(self, uid):
        """(bot_id, username) of the bots this Telegram user may connect."""
        out = []
        for bid, t in self.bots_fn().items():
            owner = t.owner()
            if owner == uid or (not owner and self.creator(bid) == uid): out.append((bid, t.username or bid))
        return out

    def agent_of(self, bot_id):
        """"Claude", "ChatGPT", "Grok Bot", "Grok Build" or "Muse": the agent a bot was connected to (its tokens say so), or None if never."""
        bot_id, d = str(bot_id), self._load()
        if d.get("agents", {}).get(bot_id): return d["agents"][bot_id]
        for g in d.get("grants", {}).values():
            if bot_id in (g.get("bots") or []): return AGENTS.get(g.get("platform"))
        return None

    def set_bot_agent(self, bot_id, agent):
        """This bot answers to another agent now (Grok Bot and Grok Build on one connector)."""
        with _lock:
            d = self._load(); d.setdefault("agents", {})[str(bot_id)] = agent; self._save(d)

    def managed_token(self, bot_id):
        """(token or None, deleted), from one getManagedBotToken. deleted only when Telegram says the bot no longer
        exists (its owner deleted it): other errors are not proof."""
        r = self._tg("getManagedBotToken", user_id=bot_id)
        if r.get("ok"): return r.get("result"), False
        return None, "deactivated" in str(r.get("description", "")).lower()

    def get_bot_token(self, bot_id):
        return self.managed_token(bot_id)[0]

    def bot_deleted(self, bot_id):
        return self.managed_token(bot_id)[1]

    def forget_bot(self, bot_id):
        """Drop everything kept for a bot we no longer run: its creator, and every token and sign-in bound to it."""
        self.revoke_bot(bot_id)
        with _lock:
            d = self._load(); d["creators"].pop(str(bot_id), None); self._save(d)

    def set_creator(self, bot_id, user_id):
        with _lock:
            d = self._load(); d["creators"][str(bot_id)] = str(user_id); self._save(d)

    def revoke_bot(self, bot_id):
        """Take this bot out of every grant, and forget which agent it answers to. A grant left with no bot is revoked
        (its tokens stop working); codes and sign-ins on the way for this bot are dropped. Returns how many tokens
        stopped working."""
        bot_id = str(bot_id)
        for k, c in list(self.codes.items()):
            if c.get("bot") == bot_id: self.codes.pop(k, None)
        for k, lg in list(self.logins.items()):
            if lg.get("bot") == bot_id: self.logins.pop(k, None)
        for k, a in list(self.adds.items()):
            if a.get("bot") == bot_id: self.adds.pop(k, None)
        with _lock:
            d = self._load(); n = len(d["tokens"]); grants = d.setdefault("grants", {})
            for gid, g in list(grants.items()):
                if bot_id not in (g.get("bots") or []): continue
                g["bots"] = [b for b in g["bots"] if b != bot_id]
                if not g["bots"]: grants.pop(gid)
            d["tokens"] = {h: t for h, t in d["tokens"].items() if t.get("grant") in grants}
            d.get("agents", {}).pop(bot_id, None)
            self._save(d)
        return n - len(d["tokens"])

    def tell(self, chat_id, text, what="message", **kw):
        """Send from the manager bot, and log whether Telegram took it, by what it was (never its text): someone who
        never started the manager bot, or blocked it, gets nothing, and the log says so."""
        r = self._tg("sendMessage", chat_id=chat_id, text=text, link_preview_options={"is_disabled": True}, **kw)
        self.log(f"manager → {chat_id} {what}: " + ("sent" if r.get("ok") else f"failed: {r.get('description', 'no answer')}"))
        return r

    def step(self, uid, what, bot=None):
        """One line per onboarding step, so the log shows where each person got to: "onboard <user> [<bot>]: <step>".
        Ids and step names only, never anything they wrote."""
        self.log(f"onboard {uid}" + (f" [{bot}]" if bot else "") + f": {what}")
        analytics.onboard_step(uid, what, bot)

    def start(self):
        if not self.mtoken: self.log("oauth: no MANAGER_BOT_TOKEN, Telegram login is off"); return
        me = self._tg("getMe").get("result") or {}
        self.manager_username = me.get("username")
        r = self._tg("setWebhook", url=f"{self.public}/tg-manager/{self.mhook}", secret_token=self.mhook_header,
                     allowed_updates=["message", "callback_query", "managed_bot"])
        self.log("oauth: manager", self.manager_username, "setWebhook:", r.get("ok"), r.get("description", ""))
        threading.Thread(target=self._profile, args=(me,), daemon=True).start()

    def _profile(self, me):
        """The manager bot's own profile, from the code: what people see before they tap Start, its menu, and no groups.
        Set at every start, so a new manager bot (or a changed text) needs no BotFather step; only what differs is sent."""
        try:
            for get, put, key, text in (("getMyDescription", "setMyDescription", "description", MANAGER_DESCRIPTION),
                                        ("getMyShortDescription", "setMyShortDescription", "short_description", MANAGER_SHORT)):
                cur = self._tg(get).get("result")
                if (cur.get(key) if isinstance(cur, dict) else None) != text: self._tg(put, **{key: text})
            if self._tg("getMyCommands").get("result") != MANAGER_COMMANDS: self._tg("setMyCommands", commands=MANAGER_COMMANDS)
            if me.get("can_join_groups") is not False: self._tg("setMySettings", can_join_groups="false")   # as tenant.py sends its own
        except Exception as e:
            self.log("oauth: manager profile failed:", type(e).__name__, str(e)[:200])

    def manager_update(self, headers, u):
        if not secrets.compare_digest(headers.get("X-Telegram-Bot-Api-Secret-Token", ""), self.mhook_header): return 403
        plugins.manager_inbound(u)
        try: self._manager_update(u)
        except Exception as e: self.log("oauth: manager update failed:", type(e).__name__, str(e)[:200])
        return 200

    def _manager_update(self, u):
        if "managed_bot" in u:   # a bot was created through us, or its token or its owner changed: it doesn't say which
            mb = u["managed_bot"]; bot, user = mb.get("bot") or {}, mb.get("user") or {}
            bid, uid = str(bot.get("id")), str(user.get("id"))
            created = bid not in self.bots_fn()   # a bot we run, with no creator on record, is a change, not a new bot
            with _lock:   # remember who owns it (for the first login); the app compares with who did before
                d = self._load(); before = d["creators"].get(bid)
                d["creators"][bid] = uid
                created = created and before is None
                owners = d.setdefault("owners", [])
                first = created and uid not in owners
                if first: owners.append(uid)
                self._save(d)
            if before is None: self.step(user.get("id"), "bot created", bot.get("id"))
            if created: analytics.bot_created(uid, bid, first, sum(1 for c in d["creators"].values() if c == uid),
                                              self.waiting_platform(uid))
            if self.on_new_bot: self.on_new_bot(bid, uid, bot.get("username"), before)
            return
        if "callback_query" in u:
            cq = u["callback_query"]; data = cq.get("data") or ""; uid = str(cq["from"]["id"])
            if data.startswith("m:"): return self._manage(cq, uid, data)
            if data.startswith("add:"): return self._confirm_add(cq, uid, data[4:])
            if data.startswith("pick:"): return self._picked(cq, uid, data[5:])
            if data.startswith("ad:"): return self._tg_add_picked(cq, uid, data[3:])
            if data.startswith("lk:"): return self._ask_answered(cq, uid, data[3:])
            verb, _, rest = data.partition(":")
            nonce, _, bid = rest.partition(":")
            lg = self.logins.get(nonce)
            msg = cq.get("message") or {}
            if not lg or lg["exp"] < time.time() or lg["status"] != "waiting_bot" or lg["user"] != uid:
                self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="This sign-in has expired. Start again from " + ((lg or {}).get("agent") or "your AI app") + ".")
                return
            mine = dict(self.bots_for(uid))
            if verb not in ("ok", "go") or bid not in mine:
                self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That bot isn't yours to connect."); return
            agent = lg["agent"]
            if self.agent_of(bid) not in (None, agent):
                self._tg("answerCallbackQuery", callback_query_id=cq["id"], text=f"That bot is connected to {self.agent_of(bid)}."); return
            self._tg("answerCallbackQuery", callback_query_id=cq["id"])
            self.step(uid, "picked an existing bot" if verb == "ok" else "confirmed the existing bot", bid)
            if verb == "ok":   # picking an existing bot hands it over at once: first say who gets it, and ask again
                self._tg("editMessageText", chat_id=msg.get("chat", {}).get("id"), message_id=msg.get("message_id"),
                         text=f"Connect @{mine[bid]} to the app at {self.app_host(lg)}? It gets full control of the bot.\n\n"
                              f"Only if you just started this sign-in from {agent} yourself.",
                         reply_markup={"inline_keyboard": [[{"text": f"✅ Connect @{mine[bid]}", "callback_data": f"go:{nonce}:{bid}"}]]})
                return
            self._connect(nonce, lg, bid, mine[bid], msg)
            return
        m = u.get("message") or {}
        text = (m.get("text") or "").strip()
        if m.get("chat", {}).get("type") != "private" or "from" not in m or m["from"].get("is_bot"): return
        if not text: return   # service messages (e.g. managed_bot_created) and media
        if text.split("@")[0] in ("/mybots", "/disconnect"):
            self.step(m["from"]["id"], "opened /mybots")
            text, kw = self._mybots_view(str(m["from"]["id"]))
            return self.tell(m["chat"]["id"], text, what="bot list", **kw)
        if text.startswith("/start add_"):   # /add's Telegram half: an agent asked for a new bot
            return self._tg_add_menu(text[len("/start add_"):], str(m["from"]["id"]), m["chat"]["id"])
        if text.startswith("/start pick_"):   # the link an agent showed: the choice, again (or for the first time)
            return self._pick_menu(text[len("/start pick_"):], str(m["from"]["id"]))
        if not text.startswith("/start login_"):   # someone found the manager bot on its own: offer a bot
            return self._welcome(m["chat"]["id"], str(m["from"]["id"]))
        nonce, uid = text[len("/start login_"):], str(m["from"]["id"])
        lg, done = self.logins.get(nonce), self.done.get(nonce)
        if done and done["user"] == uid and done["exp"] > time.time():   # the same link tapped again after it went through
            self.step(uid, "opened a sign-in link that already went through", done["bot"])
            self.tell(m["chat"]["id"], f"✅ Already done: {done['agent']} is connected to @{done['name']}. "
                      f"Go back to {done['agent']} to finish the setup.", what="already connected")
            return
        if not lg or lg["exp"] < time.time() or lg["status"] not in ("new", "waiting_bot") or lg["user"] not in (None, uid):
            self.step(uid, "opened an expired sign-in link")
            self.tell(m["chat"]["id"], "This sign-in link has expired. Start again from Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse.", what="sign-in expired")
            return
        lg["user"], lg["chat"] = uid, m["chat"]["id"]
        # A bot this agent already uses, or one not connected yet, comes first: people who already made a bot should
        # get it, not a second one. Creating a new bot stays below. Another agent's bot is never offered.
        agent = lg["agent"]
        reuse = [(bid, name) for bid, name in self.bots_for(uid) if self.agent_of(bid) in (None, agent)]
        lg["status"] = "waiting_bot"
        rows = [[{"text": f"✅ Use @{name}", "callback_data": f"ok:{nonce}:{bid}"}] for bid, name in reuse]
        rows += [[{"text": "🤖 Create a new bot instead" if reuse else "🤖 Create a new bot", "url": self.create_link(agent)}]]
        self.step(uid, f"opened a sign-in from {agent}" + (f", {len(reuse)} bot(s) of theirs offered" if reuse else ""))
        ask = (f"Connect {agent} to your bot: tap it below. Or create a new bot for {agent}." if reuse else
               f"Let's create a new Telegram bot for {agent}. Tap the button, then Create, and {agent} is connected to it.")
        self.tell(m["chat"]["id"], ask +
                  f"\n\nThis sign-in is for the app at {self.app_host(lg)}. Do this only if you just started it from {agent} yourself.",
                  what="create-a-bot button", reply_markup={"inline_keyboard": rows})
        self.log(f"oauth: sign-in {lg.get('sid', '?')} at the manager bot, waiting for a bot to be created or picked")
        if nonce in self.pages: self.pages[nonce]["user"] = uid
        self._track(lg, "at_manager_bot")

    def _connect(self, nonce, lg, bid, name, msg=None, hook=True, notify=True):
        """Finish a sign-in with this bot: creating it, or picking it, was the approval."""
        agent = lg["agent"]
        lg["status"], lg["bot"] = "approved", str(bid)
        if lg.get("user"):
            self.done[nonce] = {"agent": agent, "name": name, "bot": str(bid), "user": lg["user"], "exp": time.time() + LOGIN_TTL}
        with _lock:   # one bot answers to one agent: remember which
            d = self._load(); d.setdefault("agents", {})[str(bid)] = agent; self._save(d)
        text = f"✅ {agent} is connected to @{name}."
        if msg:   # an existing bot was picked: Telegram opens nothing, so say where the setup goes on
            text += "\n\n" + {"Grok Bot": "",   # Grok Bot goes on with the setup by itself
                                "Grok Build": "Go back to Grok Build to finish the setup. ",
                                "Antigravity": "Go back to Antigravity to finish the setup. ",
                                "Muse": "Go back to Muse to finish the setup. ",
                                "ChatGPT": "In ChatGPT, open a Work chat (or Dots) and say: Start Switchboard. "}.get(
                agent, "Go back to Claude to finish (if it's waiting, say: done). ") + \
                f"@{name} will message you when it's ready."
        if not notify: pass
        elif msg: self._tg("editMessageText", chat_id=msg.get("chat", {}).get("id"), message_id=msg.get("message_id"), text=text)
        else: self.tell(lg["chat"], text, what="connected")
        lg["approved_at"] = time.time()
        if nonce in self.pages: self.pages[nonce]["user"] = lg.get("user")   # the page's later events name the person too
        self.log(f"oauth: sign-in {lg.get('sid', '?')} approved ({lg.get('platform') or agent}), {self._page_seen(lg)}")
        self._track(lg, "approved", page_last_asked_s=None if lg.get("polled") is None else round(time.time() - lg["polled"]))
        self.step(lg.get("user"), f"connected to {agent}", bid)
        if hook and self.on_connected: self.on_connected(str(bid), agent)

    def app_host(self, lg):
        """Where this sign-in's token goes: the host of its redirect address (e.g. claude.ai), as people should see it
        before they approve. Anyone can register an app, under any name, so the name alone proves nothing."""
        if lg.get("redirect_uri") == CURSOR_DESKTOP_CALLBACK: return "localhost (your computer)"
        if lg.get("redirect_uri") == self.public + ANTIGRAVITY_BACK: return "your Antigravity chat's computer"
        return (urllib.parse.urlsplit(lg.get("redirect_uri") or "").hostname or "an unknown address").lower()

    def waiting_platform(self, uid):
        """The agent platform ("muse", "claude" …) the bot uid is creating right now is for: their sign-in that waits
        for a bot (resume_login), else an agent's request for a new bot of theirs (resume_add). None when neither
        waits: they came to the manager bot by themselves. For analytics only, so it never raises."""
        try:
            now, uid = time.time(), str(uid)
            for lg in list(self.logins.values()):
                if lg["status"] == "waiting_bot" and lg["user"] == uid and lg["exp"] > now: return lg.get("platform")
            waiting = self._waiting_adds(uid, now)
            return analytics.platform_of(max(waiting, key=lambda a: a["exp"])["agent"]) if waiting else None
        except Exception:
            return None

    def resume_login(self, uid, bot_id, username):
        """A bot was just created by uid: if a sign-in from the connector was waiting for it, connect it now.
        Returns the agent that sign-in is for ("Claude" or "Grok Bot"), else None."""
        now = time.time()
        for nonce, lg in list(self.logins.items()):
            if lg["status"] == "waiting_bot" and lg["user"] == uid and lg["exp"] > now:
                # the caller starts the bot with it; the manager stays quiet: Telegram opens the new bot, which says what's next
                self._connect(nonce, lg, bot_id, username or str(bot_id), hook=False, notify=False)
                return lg["agent"]
        return None

    # ------------------------------------------------------------ adding a bot to a grant, without signing in again
    def start_add(self, grant, bot):
        """The agent behind `grant` asks for one of the person's own bots, not in the grant (server/account/bots.py
        add_bot; a new bot is start_add_any): the manager bot asks the account of theirs that owns it (the sign-in's, or
        a linked one) to confirm, naming the app and its host, as a sign-in does. Returns {"id", "bot"}; raises ValueError with what to tell the person."""
        agent = AGENTS[grant["platform"]]
        uid = next((u for u in self.tg_accounts(grant) if bot in dict(self.bots_for(u))), None)   # the account that owns it
        if not self.manager_username or not self.tg_accounts(grant):
            raise ValueError("adding a Telegram bot needs a Telegram account: this connector was signed in with WhatsApp")
        now = time.time()
        self.adds = {k: a for k, a in self.adds.items() if a["exp"] > now}
        if len(self.adds) >= MAX_LOGINS: raise ValueError("too many bots are being added right now: try again in a few minutes")
        rid = "r_" + secrets.token_urlsafe(9)
        a = {"grant": grant["id"], "user": uid, "agent": agent, "host": grant["host"], "exp": now + LOGIN_TTL, "status": "waiting"}
        mine = dict(self.bots_for(uid)) if uid else {}
        if bot not in mine: raise ValueError(f"{bot} isn't one of your bots")
        if self.agent_of(bot) not in (None, agent): raise ValueError(f"@{mine[bot]} is connected to {self.agent_of(bot)}")
        a.update(kind="existing", bot=bot, name=mine[bot])
        self.adds[rid] = a
        r = self.tell(uid, f"Connect @{mine[bot]} to the {agent} app at {grant['host']}? It gets full control of the bot.\n\n"
                           f"Only if you just asked {agent} for this yourself.", what="add-a-bot confirmation",
                      reply_markup={"inline_keyboard": [[{"text": f"✅ Connect @{mine[bot]}", "callback_data": f"add:{rid}"}]]})
        if not r.get("ok"): self.adds.pop(rid, None); raise ValueError("the Switchboard manager bot couldn't message you: open it in Telegram, tap Start, and try again")
        self.step(uid, f"asked {agent} to connect an existing bot", bot)
        return {"id": rid, "bot": bot}

    def _new_request(self, prefix, a):
        now = time.time()
        self.adds = {k: x for k, x in self.adds.items() if x["exp"] > now}
        if len(self.adds) >= MAX_LOGINS: raise ValueError("too many bots are being added right now: try again in a few minutes")
        rid = prefix + secrets.token_urlsafe(9)
        self.adds[rid] = dict(a, exp=now + LOGIN_TTL, status="waiting", rid=rid)
        return rid

    # ------------------------------------------------------------ a new bot in any messaging app: /add?r=
    def start_add_any(self, grant, duet=False, agent=None):
        """The agent behind `grant` asks for a new bot: the link opens /add, where the person picks the
        messaging app, then that app's own flow, as at sign-in (Telegram: the manager bot, to create or pick a bot;
        WhatsApp: paste the agent's key and say hi). No app hands off to another. The link works for whoever opens
        it, so the bot joins the grant at once only when its app shows it's the sign-in's own person (a Telegram
        sign-in's user, in Telegram); otherwise once the page gets the code the sign-in's existing bot sends its owner
        (owner_tell), in whatever app that bot is. agent: who it's for, when it isn't the one that signed in (Grok Build on
        Grok Bot's connector). Returns {"id", "link"}."""
        agent = agent or AGENTS[grant["platform"]]
        rid = self._new_request("a_", {"kind": "any", "grant": grant["id"], "user": None, "openers": [], "cands": {}, "tries": 0,
                                       "owner": str(grant["user"]),
                                       "agent": agent, "host": grant["host"], "suggested": None,
                                       "bot_name": "Claude Duet" if duet and agent == "Claude" else agent})
        self.step(str(grant["user"]), f"asked {agent} for another bot")
        return {"id": rid, "link": f"{self.public}/add?r={rid}"}

    def _any(self, rid):
        a = self.adds.get(rid) if isinstance(rid, str) else None
        return a if a and a["kind"] == "any" and a["status"] == "waiting" and a["exp"] > time.time() else None

    def add_page(self, rid):
        """What /add?r= offers: {"agent", "host", "apps": [(app, link)]}, or None once the request is gone."""
        a = self._any(rid)
        if not a: return None
        apps = []
        if self.manager_username: apps.append(("telegram", f"https://t.me/{self.manager_username}?start=add_{rid}"))
        if self.whatsapp and a["agent"] != "Muse": apps.append(("whatsapp", f"{self.public}/whatsapp?add={rid}"))
        return {"agent": a["agent"], "host": a["host"], "apps": apps}

    def add_status(self, rid):
        """For the page: {"status": "waiting" | "ask" | "code" | "done" | "declined" | "expired"} ("ask": a bot waits for
        the owner's Approve; "code": for its code). Nothing about the sign-in's bots: the page is for whoever holds the link."""
        a = self.adds.get(rid) if isinstance(rid, str) else None
        if not a or a["kind"] != "any": return {"status": "expired"}
        if a["status"] == "waiting" and a["exp"] < time.time(): a["status"] = "expired"
        if a["status"] != "waiting" or not a["cands"]: return {"status": a["status"]}
        return {"status": "code" if any(not k.startswith("ask:") for k in a["cands"]) else "ask"}

    def add_waiting(self, bot_id):
        """Whether this bot waits for an /add code."""
        return any(a["kind"] == "any" and a["status"] == "waiting" and any(c[0] == str(bot_id) for c in a["cands"].values())
                   for a in list(self.adds.values()))

    TAG_WORDS = ("amber", "birch", "cedar", "coral", "dune", "ember", "fern", "frost", "harbor", "indigo", "jade", "lark",
                 "maple", "meadow", "mint", "moss", "ocean", "olive", "pearl", "pine", "plum", "quartz", "raven", "reef",
                 "river", "saffron", "sage", "slate", "spruce", "storm", "tide", "willow", "badger", "bison", "crane",
                 "falcon", "fox", "heron", "ibis", "koala", "lynx", "marten", "moose", "otter", "panda", "puffin",
                 "quail", "robin", "seal", "swift", "tapir", "tern", "tiger", "trout", "viper", "walrus", "wren", "yak",
                 "zebra", "orca", "gecko", "egret", "finch", "hare")

    def add_tag(self, rid, bot_id):
        """The tag of a bot waiting for its /add code (a WhatsApp agent has no name the owner would know it by)."""
        a = self.adds.get(rid) if isinstance(rid, str) else None
        if not a or a["kind"] != "any" or not bot_id: return None
        return next((c[2] for c in a["cands"].values() if c[0] == str(bot_id)), None)

    def _add_ready(self, a, bot_id, name, who=None):
        """A bot is ready for the request: it joins now when its app showed it's the sign-in's own person, or an
        account linked with it (who: the identity that added it). Else the sign-in's Telegram accounts get Approve and
        Decline for it (_ask_link), naming who asks and the bot, so the owner confirms that bot and not another one
        someone with the link added meanwhile; approved, `who` is linked too. A sign-in with no Telegram account (WhatsApp
        only) gets a code from its existing bot instead, typed on the page (add_code), which links `who` the same way.
        Up to three bots can wait; three wrong codes in all end the request.
        Returns "done", "ask", "code", "declined", "full" or "expired"."""
        if self.same_person(a["grant"], who): return "done" if self._finish_add(a, bot_id, name) else "expired"
        waiting = next((k for k, c in a["cands"].items() if c[0] == str(bot_id)), None)
        if waiting: return "ask" if waiting.startswith("ask:") else "code"
        if len(a["cands"]) >= 3: return "full"
        label = self.bot_label(bot_id, name) if self.bot_label else str(name)
        tag = None
        if str(bot_id).startswith("wa"):   # no name to know it by: a tag, shown on the page where its key was pasted
            tag = " ".join(secrets.choice(self.TAG_WORDS) for _ in range(2)); label += f' tagged "{tag}"'
        if self.tg_accounts(a["grant"]):
            st, aid = self._ask_link(a["grant"], who, {"kind": "add", "rid": a["rid"], "bot": str(bot_id), "name": name,
                                                       "label": label},
                                     what=f"to add {label} to {a['agent']} ({a['host']})")
            if st == "asked": a["cands"]["ask:" + aid] = (str(bot_id), name, tag, who); return "ask"
            return {"declined": "declined", "busy": "full"}.get(st, "expired")
        code = f"{secrets.randbelow(10 ** 6):06d}"
        while code in a["cands"]: code = f"{secrets.randbelow(10 ** 6):06d}"
        links = (f" and links the account that added it to your Switchboard sign-in, so it won't need a code again. "
                 f"Type it on the Switchboard page only if that's you." if who else
                 f". Type it on the Switchboard page only if that's the one you just added.")
        a["cands"][code] = (str(bot_id), name, tag, who)   # before it's sent: it can be typed while the send still runs
        if not (self.owner_tell and self.owner_tell(a["grant"], (
                f"🔐 {code} adds {label} to {a['agent']} ({a['host']}){links} Not yours? Ignore this message."))):
            a["cands"].pop(code, None); return "expired"
        self.step(a["owner"], "sent an add code")
        return "code"

    def add_code(self, rid, code):
        """The page sends a code: "done", "wrong" or "expired"."""
        with self._add_lock:   # tries are counted one at a time: parallel guesses don't get past three
            a = self._any(rid)
            if not a or not a["cands"]: return "expired"
            hit = next((c for k, c in a["cands"].items()
                        if not k.startswith("ask:") and secrets.compare_digest(k.encode(), str(code).strip().encode())), None)
            if not hit:
                a["tries"] += 1
                if a["tries"] >= 3: a["status"] = "expired"; return "expired"
                return "wrong"
            bid, name, _, who = hit
            if not self._finish_add(a, bid, name): return "expired"
        if who: self._linked(a["grant"], who, bid)
        if self.on_connected: self.on_connected(bid, a["agent"])
        return "done"

    def _linked(self, grant_id, who, bot=None, approved=False):
        """Link `who` to the sign-in (an /add code typed for a bot it added, or its request approved), and tell both
        sides: the owner only for a code (an approval's own message already says so)."""
        left = self.link(grant_id, who)
        if left is None: return
        me = self.grant_identity(self._grant(grant_id))
        self.step(str((self._grant(grant_id) or {}).get("user", "?")), "linked another " + ("Telegram" if who.startswith("tg:") else "WhatsApp") + " account"
                  + (" (approved)" if approved else " (code)"))
        if not approved:
            note = "Another of your accounts is now linked to your Switchboard sign-in: it adds bots without asking, and can choose bots for your agents."
            if me and me.startswith("tg:"): note += " See /mybots to unlink it."
            else: note += " Send /unlink from it to undo that."
            if me and not self.tell_identity(me, note, what="account linked") and self.owner_tell: self.owner_tell(grant_id, note)
        self.tell_identity(who, ("✅ Approved. " if approved else "") +
                           "This account is now linked to a Switchboard sign-in: links from your agents work here too. "
                           + ("Unlink it in /mybots." if who.startswith("tg:") else "Send /unlink to undo that."),
                           what="account linked", bot=bot if who.startswith("wa:") else None)
        for o in left:   # it left another group: tell what's left of it
            self.tell_identity(o, "One of the accounts linked with yours was linked to another Switchboard sign-in instead.", what="account moved")

    def _tg_add_menu(self, rid, uid, chat):
        """/start add_<request>: the Telegram half of /add, the same menu as at sign-in: one of their bots, or a new one."""
        a = self._any(rid)   # opening it claims nothing: several people may hold the link, and only a code decides
        if not a: return self.tell(chat, "This request has expired. Ask your agent again.", what="add expired")
        if uid not in a["openers"]: a["openers"].append(uid)
        agent, have = a["agent"], set(self.grant_bots(a["grant"]))
        new = self.create_link(a["bot_name"]); a["suggested"] = new.split("/")[-1].split("?")[0].lower()
        reuse = [(b, n) for b, n in self.bots_for(uid) if b not in have and self.agent_of(b) in (None, agent)]
        rows = [[{"text": f"✅ Use @{n}", "callback_data": f"ad:{rid}:{b}"}] for b, n in reuse]
        rows.append([{"text": "🤖 Create a new bot", "url": new}])
        return self.tell(chat, f"{agent} asked for a Telegram bot. Which one should it run?\n\nFor the {agent} app at "
                               f"{a['host']}. Only if you just asked for this yourself.", what="add menu",
                         reply_markup={"inline_keyboard": rows})

    def _tg_add_said(self, a, st, name):
        if (a["status"], a.get("name")) == ("done", name): st = "done"   # answered while the question was still being sent
        if st == "done": return f"✅ {a['agent']} is connected to @{name}. Go back to {a['agent']} to finish."
        if st == "code": return (f"Last step: the bot already connected to {a['agent']} just sent its owner a code for "
                                 f"@{name}. Type it on the Switchboard page.")
        if st == "ask": return self.ASKED
        if st == "declined": return self.DECLINED
        if st == "full": return "Too many bots are waiting for this request. Ask your agent again."
        return "This request has expired. Ask your agent again."

    def _tg_add_picked(self, cq, uid, rest):
        rid, _, bid = rest.partition(":")
        a, msg = self._any(rid), cq.get("message") or {}
        if not (a and uid in a["openers"]):
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="This request has expired. Ask your agent again."); return
        mine = dict(self.bots_for(uid))
        if bid not in mine or self.agent_of(bid) not in (None, a["agent"]):
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That bot isn't yours to connect."); return
        self._tg("answerCallbackQuery", callback_query_id=cq["id"])
        st = self._add_ready(a, bid, mine[bid], who=self.ident("telegram", uid))
        self._tg("editMessageText", chat_id=(msg.get("chat") or {}).get("id"), message_id=msg.get("message_id"),
                 text=self._tg_add_said(a, st, mine[bid]))
        if st == "done" and self.on_connected: self.on_connected(bid, a["agent"])

    def wa_owner_known(self, tenant, owner):
        """A WhatsApp agent waiting for its /add code just learned its owner (their first message): when that number is
        the sign-in's person or linked with them, it joins now, with no code. Else typing the code links that number."""
        who, joined = self.ident("whatsapp", owner), []
        with self._add_lock:
            for a in list(self.adds.values()):
                if a["kind"] != "any" or a["status"] != "waiting" or a["exp"] < time.time(): continue
                for code, c in list(a["cands"].items()):
                    if c[0] != str(tenant): continue
                    ask = self.asks.get(code[4:]) if code.startswith("ask:") else None
                    if not self.same_person(a["grant"], who):
                        if c[3] == who: continue   # known already: nothing new to show
                        a["cands"][code] = (c[0], c[1], c[2], who)
                        if ask and ask["status"] == "waiting": ask["who"] = who; self._ask_show(ask)   # it names the number now
                        continue
                    a["cands"].pop(code)
                    if ask: self._ask_settled(ask, "done", None, "✅ Added: it came from one of your own linked accounts.")
                    if self._finish_add(a, c[0], c[1]): joined.append(a["agent"])
        for agent in joined:
            if self.on_connected: self.on_connected(str(tenant), agent)

    def wa_add_open(self, rid):
        """(agent, app host) of an /add request while it waits, for its WhatsApp half (/whatsapp?add=), else None."""
        a = self._any(rid)
        return (a["agent"], a["host"]) if a and a["agent"] != "Muse" else None

    def finish_wa_add(self, rid, tenant):
        """The WhatsApp half of /add connected this agent's tenant: "code" (it joins once the owner approves, or the page
        gets the code: the /add page shows which), "done"
        (its owner is the sign-in's person or linked with them: it joined at once), or None (expired, another agent's, or the request already has its bot)."""
        a = self._any(rid)
        if not a or a["agent"] == "Muse" or self.agent_of(tenant) not in (None, a["agent"]): return None
        t = self.bots_fn().get(str(tenant))
        who = self.ident("whatsapp", t.owner() if t else None)   # None until its owner said hi: then no link, only the bot
        st = self._add_ready(a, str(tenant), str(tenant), who=who)
        if st in ("ask", "code") and not who and t and t.owner():
            # its first message was handled while the sign-in's owner was being asked: wa_owner_known found nothing waiting
            self.wa_owner_known(str(tenant), t.owner())
            if a["status"] == "done" and a["bot"] == str(tenant): return "done"
        if st == "done" and self.on_connected: self.on_connected(str(tenant), a["agent"])   # a linked number: no code
        return "code" if st == "ask" else st if st in ("code", "done") else None   # "code": on to /add, which shows the wait

    def add_state(self, rid, grant_id):
        """A request start_add made for this grant: {"status": "waiting"|"done"|"expired", "bot"}, or None."""
        a = self.adds.get(rid or "")
        if not a or a["grant"] != grant_id: return None
        if a["status"] == "waiting" and a["exp"] < time.time(): a["status"] = "expired"
        return {"status": a["status"], "bot": a.get("bot")}

    def unshown_link(self, rid, grant_id):
        """Once per request of Grok Build's or Antigravity's: the link its person may not have seen yet, else None. Its chat tends to wait
        for the bot before it writes the link, so the person saw it only after the first wait (50 s)."""
        a = self._any(rid)
        if not a or a["grant"] != grant_id or a["agent"] not in ("Grok Build", "Antigravity") or a.get("shown"): return None
        a["shown"] = True
        return f"{self.public}/add?r={rid}"

    def use_pick(self, rid):
        """The choice's bot is set up in its session: it doesn't move the bot again."""
        a = self.adds.get(rid or "")
        if a and a["kind"] == "pick" and a["status"] == "done": a["status"] = "used"

    def done_pick(self, grant_id, session):
        """The newest choice the person made for this session that hasn't set its bot up yet (its wait was cut, or the
        session never waited), else None."""
        now = time.time()
        done = [(a["exp"], rid) for rid, a in self.adds.items() if a["kind"] == "pick" and a["grant"] == grant_id
                and a["session"] == session and a["status"] == "done" and a["exp"] > now]
        return max(done)[1] if done else None

    def _finish_add(self, a, bot_id, name):
        if self.agent_of(bot_id) not in (None, a["agent"]): a["status"] = "expired"; return False   # taken meanwhile
        if not self.add_to_grant(a["grant"], bot_id, a["agent"]): a["status"] = "expired"; return False
        a.update(status="done", bot=str(bot_id), name=name)
        self.step(a["user"], f"added a bot to {a['agent']}", bot_id)
        return True

    def _waiting_adds(self, uid, now):
        """The agents' requests for a new bot that wait for uid (a Telegram user id, as a string) to create or pick one."""
        me = self.ident("telegram", uid)
        return [a for a in self.adds.values() if a["kind"] in ("new", "pick", "any") and a["status"] == "waiting" and a["exp"] > now
                and (uid in a["openers"] if a["kind"] == "any" else self.same_person(a["grant"], me))]

    def resume_add(self, uid, bot_id, username):
        """A bot was just created by uid: if an agent is waiting for a new bot from this person, it joins that grant.
        The request whose suggested username it kept wins, else the newest. Returns the agent, else None."""
        now, uid = time.time(), str(uid)
        me = self.ident("telegram", uid)
        waiting = self._waiting_adds(uid, now)
        if not waiting: return None
        a = next((a for a in waiting if a["suggested"] == str(username or "").lower()), max(waiting, key=lambda a: a["exp"]))
        if a["kind"] == "any":   # /add's Telegram half: at once for the sign-in's own user, else after the code
            st = self._add_ready(a, bot_id, username or str(bot_id), who=me)
            if st != "done": self.tell(uid, self._tg_add_said(a, st, username), what="add " + st); return None
            return a["agent"]
        if not self._finish_add(a, bot_id, username or str(bot_id)): return None
        if a["kind"] == "pick": self._pick_settled(a, uid, f"✅ @{username or bot_id} now runs in that {a['label']} session.")
        return a["agent"]

    OTHER_ACCOUNT = "This is for another Switchboard sign-in."
    ASKED = ("Asked the owner of this Switchboard sign-in to let this account use it: they got a message with Approve and "
             "Decline. You'll hear here once they answer.")
    DECLINED = "The owner of this Switchboard sign-in declined this account's request. Try again later."
    ASK_FAILED = "Couldn't ask the owner of this Switchboard sign-in right now. Try again in a few minutes."

    def _refuse(self, a, uid, cq=None):
        """A request that's alive, opened or tapped by an account that isn't the sign-in's person: a choice asks the
        sign-in's accounts to approve this one (and shows it the menu once they do); anything else just says it's
        another sign-in's. Says nothing of who that is. True if this account can't go on now."""
        who = self.ident("telegram", uid)
        if self.same_person(a["grant"], who): return False
        self.step(a["user"], "a choice was opened from an account that isn't linked")
        if a["kind"] == "pick":
            st, _ = self._ask_link(a["grant"], who, {"kind": "pick", "rid": a["rid"]},
                                   what=f"to choose a bot for a {a['label']} session ({a['host']})")
            text = {"asked": self.ASKED, "declined": self.DECLINED}.get(st, self.ASK_FAILED)
        else: text = self.OTHER_ACCOUNT
        if cq: self._tg("answerCallbackQuery", callback_query_id=cq["id"], text=text, show_alert=True)
        else: self.tell(uid, text, what="pick other account")
        return True

    # ------------------------------------------------------------ an account asks to use a sign-in: Approve / Decline
    def _ask_link(self, grant_id, who, then, what):
        """Ask the sign-in's Telegram accounts whether `who` may use it, naming who asks and `what` for: Approve links it
        (when known) and does `then` ({"kind": "pick", "rid"}: show it that choice; {"kind": "add", "rid", "bot", "name"}: add
        that bot); Decline tells it so, and it can't ask that sign-in again for ASK_COOLDOWN. The same request asked
        again sends nothing new; MAX_ASKS at once per sign-in. Returns (status, ask id): "asked", "declined", "busy"
        or "failed" (no Telegram account to ask, or none could be messaged)."""
        now = time.time()
        self.asks = {k: x for k, x in self.asks.items() if x["exp"] > now}
        self.declined = {k: t for k, t in self.declined.items() if t > now}
        uids = self.tg_accounts(grant_id)
        if not uids or not self.manager_username: return "failed", None
        if who and (grant_id, who) in self.declined: return "declined", None
        for aid, x in self.asks.items():
            if x["status"] == "waiting" and x["grant"] == grant_id and x["who"] == who and x["then"] == then: return "asked", aid
        if sum(x["status"] == "waiting" and x["grant"] == grant_id for x in self.asks.values()) >= MAX_ASKS \
                or len(self.asks) >= MAX_LOGINS: return "busy", None
        aid = secrets.token_urlsafe(9)
        ask = self.asks[aid] = {"id": aid, "grant": grant_id, "who": who, "then": then, "what": what, "exp": now + LOGIN_TTL,
                                "status": "waiting", "msgs": {}}
        self._ask_show(ask, uids)
        if not ask["msgs"]: self.asks.pop(aid, None); return "failed", None
        self.step(uids[0], "an account asked to use the sign-in" if who else "someone with an add link asked to add a bot")
        return "asked", aid

    def _ask_text(self, ask):
        who = ask["who"]
        if who and who.startswith("tg:"):   # read now, never kept
            c = self._tg("getChat", chat_id=who[3:]).get("result")
            c = c if isinstance(c, dict) else {}
            name = " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x) or "A Telegram account"
            asker = f"{name} (@{c['username']})" if c.get("username") else f"{name} (no @username)"
        elif who: asker = f"The WhatsApp number ending {who[-4:]}"
        else: asker = "Someone with your agent's link"
        use = (", and to use your Switchboard sign-in: from then on that account adds and chooses bots for your agents "
               "without asking" if who else "")
        return (f"👤 {asker} wants {ask['what']}{use}.\n\nApprove only if that's you, or someone you trust with your agents."
                + ("" if not who or who.startswith("wa:") or c.get("username") else
                   " No @username: names are easy to copy, so check it's really that person."))

    def _ask_show(self, ask, uids=None):
        """Send the request to each of the sign-in's Telegram accounts (uids), or show its new text where it already is."""
        text = self._ask_text(ask)
        kb = {"inline_keyboard": [[{"text": "✅ Approve", "callback_data": f"lk:{ask['id']}:y"},
                                   {"text": "❌ Decline", "callback_data": f"lk:{ask['id']}:n"}]]}
        if uids is None:
            for uid, mid in ask["msgs"].items(): self._tg("editMessageText", chat_id=uid, message_id=mid, text=text, reply_markup=kb)
            return
        for uid in uids:
            m = self.tell(uid, text, what="link request", reply_markup=kb).get("result")
            if isinstance(m, dict) and m.get("message_id"): ask["msgs"][uid] = m["message_id"]

    def _ask_settled(self, ask, status, by, text):
        """The request is answered (by: the account that tapped) or moot: every copy of it says so, with no buttons."""
        ask["status"] = status
        for uid, mid in ask["msgs"].items():
            t = text if by is None or uid == by else text.replace(": ", " from another of your accounts: ", 1)
            self._tg("editMessageText", chat_id=uid, message_id=mid, text=t)

    def _ask_answered(self, cq, uid, rest):
        aid, _, verdict = rest.partition(":")
        ask = self.asks.get(aid)
        if ask and not self.same_person(ask["grant"], self.ident("telegram", uid)):
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That isn't yours to answer."); return
        with self._add_lock:   # two of their accounts tapping at once: the first one decides
            live = ask and ask["status"] == "waiting" and ask["exp"] > time.time()
            if live: ask["status"] = "answering"
        if not live:
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="This request has expired."); return
        self._tg("answerCallbackQuery", callback_query_id=cq["id"])
        who, t = ask["who"], ask["then"]
        a = self.adds.get(t.get("rid") or "")
        live = a and a["status"] == "waiting" and a["exp"] > time.time()
        named = (self._who(who) if who else "that request")
        if verdict != "y":
            self._ask_settled(ask, "declined", uid, f"❌ Declined: {named} " + ("can't ask again for an hour." if who else "wasn't added."))
            if who: self.declined[(ask["grant"], who)] = time.time() + ASK_COOLDOWN
            self.step(uid, "declined an account's request")
            if t["kind"] == "add" and live:
                a["cands"] = {k: c for k, c in a["cands"].items() if k != "ask:" + aid}
                if not a["cands"]: a["status"] = "declined"
            if who: self.tell_identity(who, self.DECLINED, what="link declined", bot=t.get("bot") if who.startswith("wa:") else None)
            return
        self.step(uid, "approved an account's request")
        if who: self._linked(ask["grant"], who, t.get("bot"), approved=True)
        if t["kind"] == "pick":
            self._ask_settled(ask, "approved", uid, f"✅ Approved: {named} is linked to your Switchboard sign-in. See /mybots to unlink it.")
            if live: self._pick_menu(a["rid"], who[3:])
            else: self.tell(who[3:], "That choice is no longer waiting: ask your agent again.", what="pick expired")
            return
        if live: a["cands"].pop("ask:" + aid, None)   # not there yet when another of their accounts is still being asked
        added = bool(live) and self._finish_add(a, t["bot"], t["name"])
        self._ask_settled(ask, "approved", uid, (f"✅ Approved: {t['label']} is added" if added else
                                                f"✅ Approved: the request had expired, so {t['label']} wasn't added")
                          + (f", and {named} is linked to your Switchboard sign-in. See /mybots to unlink it." if who else "."))
        if added:
            if who and who.startswith("tg:"): self.tell(who[3:], self._tg_add_said(a, "done", t["name"]), what="add done")
            if self.on_connected: self.on_connected(t["bot"], a["agent"])

    def _confirm_add(self, cq, uid, rid):
        a, msg = self.adds.get(rid), cq.get("message") or {}
        ok = a and a["kind"] == "existing" and a["status"] == "waiting" and a["exp"] > time.time()
        if not ok:
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="This request has expired. Ask your agent again."); return
        if self._refuse(a, uid, cq): return
        if a["bot"] not in dict(self.bots_of_people(a["grant"])) or self.agent_of(a["bot"]) not in (None, a["agent"]):
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That bot isn't yours to connect."); return
        self._tg("answerCallbackQuery", callback_query_id=cq["id"])
        if not self._finish_add(a, a["bot"], a["name"]): return
        self._tg("editMessageText", chat_id=(msg.get("chat") or {}).get("id"), message_id=msg.get("message_id"),
                 text=f"✅ {a['agent']} is connected to @{a['name']}. Go back to {a['agent']} to finish.")
        if self.on_connected: self.on_connected(a["bot"], a["agent"])

    # ------------------------------------------------------------ choosing a session's bot, in Telegram
    def start_pick(self, grant, session, options, duet=False):
        """An agent session needs a bot and the person has to choose (server/account/bots.py choose): which of their bots it runs
        (moving one from another session, or one not running), or a new one. The choice is theirs, in the manager bot,
        so no agent can take a bot over by itself. The menu goes to every Telegram account of theirs (the sign-in's and
        each linked one), and the first tap counts. While a choice for this session waits, asking again gets the same
        one: no second menu, and the link the agent showed keeps working. options: [(bot id, @name, "move" | "use")].
        Returns {"id", "link"} (the link opens the menu again, from any of their accounts); raises ValueError when
        there's no Telegram to ask in."""
        uids, agent = self.tg_accounts(grant), AGENTS[grant["platform"]]
        if not self.manager_username or not uids:
            raise ValueError("choosing a bot in Telegram needs a Telegram account")
        now = time.time()
        for rid, a in self.adds.items():
            if a["kind"] == "pick" and a["grant"] == grant["id"] and a["session"] == session and a["status"] == "waiting":
                if a["exp"] > now: return {"id": rid, "link": self._pick_link(rid)}   # the same choice, still waiting
                a["status"] = "expired"; self._pick_settled(a, None, "This choice expired: a newer one is below.")
        self.adds = {k: a for k, a in self.adds.items() if a["exp"] > now}
        if len(self.adds) >= MAX_LOGINS: raise ValueError("too many bots are being added right now: try again in a few minutes")
        rid = "p_" + secrets.token_urlsafe(9)
        label = "Claude Duet" if duet and agent == "Claude" else agent
        new = self.create_link(label)
        self.adds[rid] = {"kind": "pick", "rid": rid, "grant": grant["id"], "user": uids[0], "agent": agent, "label": label,
                          "host": grant["host"], "exp": now + LOGIN_TTL, "status": "waiting", "session": session,
                          "options": {str(b): [n, k] for b, n, k in options}, "new": new, "menus": {},
                          "suggested": new.split("/")[-1].split("?")[0].lower()}
        for uid in uids: self._pick_menu(rid, uid)
        self.step(uids[0], f"asked to choose a bot for {agent} ({len(options)} of theirs offered"
                           + (f", menu in {len(uids)} accounts)" if len(uids) > 1 else ")"))
        return {"id": rid, "link": self._pick_link(rid)}

    def _pick_link(self, rid):
        return f"https://t.me/{self.manager_username}?start=pick_{rid}"

    def _pick_menu(self, rid, uid):
        a = self.adds.get(rid or "")
        if not a or a["kind"] != "pick" or a["status"] != "waiting" or a["exp"] < time.time():
            return self.tell(uid, "This request has expired. Ask your agent again.", what="pick expired")
        if self._refuse(a, uid): return None
        rows = [[{"text": (f"↪️ Move @{n} here" if k == "move" else f"✅ Use @{n}"), "callback_data": f"pick:{rid}:{b}"}]
                for b, (n, k) in a["options"].items()]
        rows.append([{"text": "🤖 Create a new bot", "url": a["new"]}])
        moving = [f"@{n}" for n, k in a["options"].values() if k == "move"]
        text = (f"{a['label']} needs a bot for this session:\n{a['session']}\n\nWhich bot should it run?"
                + (f"\n\nMoving {', '.join(moving)} here makes the session that runs it now stop answering it." if moving else "")
                + f"\n\nFor the {a['agent']} app at {a['host']}. Only if you just set it up yourself.")
        r = self.tell(uid, text, what="choose-a-bot menu", reply_markup={"inline_keyboard": rows})
        m = r.get("result") if isinstance(r.get("result"), dict) else None
        if m and m.get("message_id"): a.setdefault("menus", {}).setdefault(uid, []).append(m["message_id"])
        return r

    def _pick_settled(self, a, by, text, tapped=None):
        """The choice is made (by: the account whose tap or new bot made it) or void (by None): every menu of it now
        says so, and offers nothing more. `tapped` (the menu tapped) already says it itself."""
        for uid, ids in (a.get("menus") or {}).items():
            for mid in ids:
                if mid == tapped and uid == by: continue
                t = text if by is None or uid == by else "✅ Chosen from another of your accounts: " + text.removeprefix("✅ ")
                self._tg("editMessageText", chat_id=uid, message_id=mid, text=t)
        a["menus"] = {}

    def _picked(self, cq, uid, rest):
        rid, _, bid = rest.partition(":")
        a, msg = self.adds.get(rid), cq.get("message") or {}
        ok = a and a["kind"] == "pick" and a["status"] == "waiting" and a["exp"] > time.time()
        if not ok:
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="This request has expired. Ask your agent again."); return
        if self._refuse(a, uid, cq): return
        agent = a["agent"]
        if bid not in a["options"] or (bid not in dict(self.bots_of_people(a["grant"])) and bid not in self.grant_bots(a["grant"])) \
                or self.agent_of(bid) not in (None, agent):
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That bot isn't yours to connect."); return
        self._tg("answerCallbackQuery", callback_query_id=cq["id"])
        name, kind = a["options"][bid]
        if not self.add_to_grant(a["grant"], bid, agent): a["status"] = "expired"; return
        a.update(status="done", bot=bid, name=name)
        self.step(uid, ("moved a bot to a session of " if kind == "move" else "picked a bot for ") + a["label"]
                  + ("" if uid == a["user"] else ", from a linked account"), bid)
        said = f"✅ @{name} now runs in that {a['label']} session." + (" Its other session stops answering it." if kind == "move" else "")
        self._tg("editMessageText", chat_id=(msg.get("chat") or {}).get("id"), message_id=msg.get("message_id"), text=said)
        self._pick_settled(a, uid, said, tapped=msg.get("message_id"))

    # Telegram Web K (web.telegram.org/k/) can't open t.me/newbot links (it shows a t.me page instead); Web A and the apps can
    @staticmethod
    def web_link(link):
        """A t.me/<bot>?start=<x> link, opened straight in Telegram Web A (t.me's own "Open in Web" may pick Web K)."""
        u = urllib.parse.urlsplit(link)
        tg = "tg://resolve?" + urllib.parse.urlencode({"domain": u.path.strip("/"), **dict(urllib.parse.parse_qsl(u.query))})
        return "https://web.telegram.org/a/#?tgaddr=" + urllib.parse.quote(tg, safe="")

    WEB_K_HINT = "\n\nOn web.telegram.org/k? Switch to version A first (☰ menu → Switch to A version)."

    def create_link(self, agent=None):
        """t.me link that opens Telegram's Create Bot dialog, managed by our manager bot, with a free-to-edit suggestion
        named after the agent the bot is for (Switchboard when no sign-in is waiting for it)."""
        name, user = {"Grok Bot": ("GrokBot", "grokbot"), "Grok Build": ("Grok Build", "grokbuild"), "Antigravity": ("Antigravity", "antigravity"), "Claude": ("Claude", "claude"), "Claude Duet": ("Claude Duet", "duet"),
                      "Muse": ("Muse", "muse"), "ChatGPT": ("ChatGPT", "chatgpt")}.get(agent, ("Switchboard", "switchboard"))
        return (f"https://t.me/newbot/{self.manager_username}/{user}_{secrets.token_hex(3)}_bot?"
                + urllib.parse.urlencode({"name": name}, quote_via=urllib.parse.quote))

    def _welcome(self, chat, uid):
        bots = self.bots_for(uid)
        if bots:
            names = ", ".join("@" + n for _, n in bots)
            text = (f"Your Switchboard bot: {names}.\n\nTo connect it to Claude, add Switchboard Chat from Claude's connector "
                    f"directory:\n{self.public}/claude\nTap Connect, and log in with Telegram when it asks.\n\n"
                    f"For ChatGPT (Codex or Dots), add a custom MCP server in ChatGPT's Plugins with this URL:\n{self.public}/mcp\n"
                    f"and log in with Telegram when it asks. Then tell it: Start Switchboard\n\n"
                    f"For Grok Bot, add a custom connector with this URL:\n{self.public}/mcp\nand log in with Telegram when it asks.\n\n"
                    f"For Grok Build, paste {self.public}/setup.md into a new Grok Build chat.\n\n"
                    f"For Muse, paste {self.public}/setup.md into a new Muse chat." + self.WEB_K_HINT)
            self.step(uid, f"started the manager bot, has {len(bots)} bot(s)")
            return self.tell(chat, text, what="welcome back", reply_markup={"inline_keyboard": [[{"text": "⚙️ Manage your bots", "callback_data": "m:list:"}],
                                                                       [{"text": "🤖 Create another bot", "url": self.create_link()}]]})
        self.step(uid, "started the manager bot, no bot yet")
        self.tell(chat, "Hi! I set up Switchboard: your own Telegram bot, answered by Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse.\n\n"
                  "Tap the button, then Create. I'll send you the next steps right after." + self.WEB_K_HINT,
                  what="welcome", reply_markup={"inline_keyboard": [[{"text": "🤖 Create your bot", "url": self.create_link()}]]})

    # ------------------------------------------------------------ /mybots: the owner manages their bots
    def _my(self, uid):
        """{bot_id: username} of the Telegram bots this user owns (or created, while unclaimed)."""
        return {b: n for b, n in self.bots_for(uid) if not str(b).startswith("wa")}

    def _mybots_view(self, uid):
        bots = self._my(uid)
        links = [[{"text": "🔗 Linked accounts", "callback_data": "m:links:"}]] if self.linked(self.ident("telegram", uid)) else []
        if not bots:
            return ("You have no Switchboard bots yet. Tap the button, then Create.",
                    {"reply_markup": {"inline_keyboard": [[{"text": "🤖 Create your bot", "url": self.create_link()}]] + links}})
        lines = [f"@{n}: {self._status(b)}" for b, n in bots.items()]
        rows = [[{"text": f"⚙️ @{n}", "callback_data": f"m:bot:{b}"}] for b, n in bots.items()]
        rows.append([{"text": "🤖 Create another bot", "url": self.create_link()}])
        return "Your bots:\n\n" + "\n".join(lines) + "\n\nTap one to manage it.", {"reply_markup": {"inline_keyboard": rows + links}}

    def _who(self, ident):
        """How /mybots names a linked account: a Telegram account by its name, read now and never kept; a WhatsApp
        number by its last digits."""
        if ident.startswith("wa:"): return f"WhatsApp …{ident[-4:]}"
        c = self._tg("getChat", chat_id=ident[3:]).get("result")
        c = c if isinstance(c, dict) else {}
        name = " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x)
        return (f"@{c['username']}" if c.get("username") else name) or "a Telegram account"

    def _links_view(self, uid, note=""):
        me = self.ident("telegram", uid); others = self.linked(me)
        if not others:
            return (note + "\n\n" if note else "") + "This account isn't linked to any other account.", \
                {"inline_keyboard": [[{"text": "« All bots", "callback_data": "m:list:"}]]}
        text = ((note + "\n\n" if note else "") + "Linked with this account (one person, one Switchboard sign-in):\n\n"
                + "\n".join("• " + self._who(o) for o in others)
                + "\n\nEach one adds bots without a code and can choose bots for your agents.")
        rows = [[{"text": f"Unlink {self._who(o)}", "callback_data": f"m:unl:{o}"}] for o in others]
        rows.append([{"text": "Unlink this account", "callback_data": f"m:unl:{me}"}])
        rows.append([{"text": "« All bots", "callback_data": "m:list:"}])
        return text, {"inline_keyboard": rows}

    def _status(self, bid):
        try: return self.manage.status(bid) if self.manage else ""
        except Exception: return "status unknown"

    def _private(self, bid):
        r = self._tg("getManagedBotAccessSettings", user_id=bid).get("result")
        return isinstance(r, dict) and bool(r.get("is_access_restricted"))

    def _bot_view(self, bid, name, note=""):
        private, agent = self._private(bid), self.agent_of(bid)
        text = (note + "\n\n" if note else "") + f"@{name}\n{self._status(bid)}\n" + \
            ("🔒 Private: only you and the people you allowed can open it." if private else "🔓 Anyone can open it.")
        rows = []
        if agent: rows.append([{"text": f"🔌 Disconnect {agent}", "callback_data": f"m:dis:{bid}"}])
        rows.append([{"text": "🔓 Open to everyone" if private else "🔒 Make private", "callback_data": f"m:{'pub' if private else 'priv'}:{bid}"}])
        rows.append([{"text": "🗑 Delete my data", "callback_data": f"m:del:{bid}"}])
        rows.append([{"text": "« All bots", "callback_data": "m:list:"}])
        return text, {"inline_keyboard": rows}

    def _manage(self, cq, uid, data):
        _, verb, bid = (data.split(":", 2) + ["", ""])[:3]
        msg = cq.get("message") or {}
        def show(text, markup=None):
            self._tg("editMessageText", chat_id=(msg.get("chat") or {}).get("id"), message_id=msg.get("message_id"), text=text,
                     link_preview_options={"is_disabled": True}, **({"reply_markup": markup} if markup else {}))
        if verb == "list":
            self._tg("answerCallbackQuery", callback_query_id=cq["id"])
            text, kw = self._mybots_view(uid); return show(text, kw["reply_markup"])
        if verb == "links":
            self._tg("answerCallbackQuery", callback_query_id=cq["id"]); return show(*self._links_view(uid))
        if verb == "unl":   # an account unlinks itself, or one linked with it (they're one person)
            me = self.ident("telegram", uid)
            if bid != me and bid not in self.linked(me):
                self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That account isn't linked with this one."); return
            self._tg("answerCallbackQuery", callback_query_id=cq["id"])
            who = self._who(bid) if bid != me else "This account"
            self.unlink(bid)
            self.step(uid, "unlinked an account")
            return show(*self._links_view(uid, f"🔗 {who} is unlinked: from now on it needs a code again to add a bot."))
        mine = self._my(uid)
        if bid not in mine:   # only the owner (or, while unclaimed, the creator) manages a bot
            self._tg("answerCallbackQuery", callback_query_id=cq["id"], text="That bot isn't yours."); return
        name, agent = mine[bid], self.agent_of(bid)
        self._tg("answerCallbackQuery", callback_query_id=cq["id"])
        if verb == "bot": return show(*self._bot_view(bid, name))
        if verb == "dis" and agent:
            return show(f"Disconnect {agent} from @{name}?\n\nIts sign-ins stop working right away, and @{name} stops "
                        f"answering until you connect an agent again (paste {self.public}/setup.md into it).",
                        {"inline_keyboard": [[{"text": "🔌 Yes, disconnect", "callback_data": f"m:dis!:{bid}"}],
                                             [{"text": "Cancel", "callback_data": f"m:bot:{bid}"}]]})
        if verb == "dis!":
            n = self.revoke_bot(bid)
            if self.manage: self.manage.disconnect(bid)
            self.log(f"oauth: [{bid}] disconnected by its owner, {n} token(s) revoked")
            return show(*self._bot_view(bid, name, f"🔌 {agent or 'The agent'} is disconnected from @{name}."))
        if verb in ("priv", "pub"):
            allowed = [int(u) for u in (self.manage.allowed(bid) if self.manage else []) if str(u).isdigit() and str(u) != uid][:10]
            params = {"is_access_restricted": verb == "priv"}
            if verb == "priv" and allowed: params["added_user_ids"] = allowed
            r = self._tg("setManagedBotAccessSettings", user_id=bid, **params)
            if not r.get("ok"):
                return show(*self._bot_view(bid, name, f"Couldn't change that: {r.get('description', 'Telegram said no')}."))
            note = (f"🔒 @{name} is private: Telegram turns away everyone but you" +
                    (f" and the {len(allowed)} people you allowed." if allowed else ".")) if verb == "priv" else \
                   f"🔓 @{name} is open again: anyone can open it, and it answers whoever you've allowed."
            return show(*self._bot_view(bid, name, note))
        if verb == "del":
            return show(f"Delete everything Switchboard keeps for @{name}?\n\nIts settings, messages still waiting, and sign-ins "
                        "are deleted, and Switchboard stops running it for good. The bot itself stays yours in Telegram: "
                        "to delete it too, use @BotFather → /deletebot.",
                        {"inline_keyboard": [[{"text": "🗑 Yes, delete my data", "callback_data": f"m:del!:{bid}"}],
                                             [{"text": "Cancel", "callback_data": f"m:bot:{bid}"}]]})
        if verb == "del!":
            if self.manage: self.manage.forget(bid)
            else: self.forget_bot(bid)
            self.log(f"oauth: [{bid}] data deleted by its owner")
            return show(f"🗑 Done: Switchboard no longer keeps anything for @{name}, and it won't answer here again. "
                        "The bot is still yours in Telegram: delete it in @BotFather → /deletebot if you like. "
                        "Want Switchboard again? Create a new bot any time.",
                        {"inline_keyboard": [[{"text": "« All bots", "callback_data": "m:list:"}]]})
        return show(*self._bot_view(bid, name))   # e.g. "Disconnect" on an old message, with no agent connected any more

    # ------------------------------------------------------------ metadata
    def resource_metadata(self, path=""):
        own = path.rstrip("/").rsplit("/", 1)[-1]   # /.well-known/oauth-protected-resource/muse
        res = own if own in OWN_URL else "mcp"
        return {"resource": f"{self.public}/{res}", "authorization_servers": [self.public],
                "bearer_methods_supported": ["header"], "resource_name": "Switchboard"}

    def server_metadata(self):
        p = self.public
        return {"issuer": p, "authorization_endpoint": f"{p}/authorize", "token_endpoint": f"{p}/token",
                "registration_endpoint": f"{p}/register", "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
                "scopes_supported": ["switchboard"]}

    def www_authenticate(self, path=""):
        own = path if path.strip("/") in OWN_URL else ""
        return f'Bearer resource_metadata="{self.public}/.well-known/oauth-protected-resource{own}"'

    # ------------------------------------------------------------ endpoints
    def register(self, body):
        try: req = json.loads(body or b"{}")
        except ValueError: return 400, {"error": "invalid_client_metadata"}
        if not isinstance(req, dict): return 400, {"error": "invalid_client_metadata"}
        raw = req.get("redirect_uris") or []
        if not isinstance(raw, list) or len(raw) > MAX_REDIRECT_URIS: return 400, {"error": "invalid_redirect_uri"}
        uris = [u for u in raw if isinstance(u, str) and u.startswith("https://") and len(u) <= MAX_URI_LEN
                and not any(ord(ch) < 33 or ord(ch) == 127 for ch in u)]   # https, no spaces or CR/LF; others (Grok Bot's localhost one) are dropped
        if not uris: return 400, {"error": "invalid_redirect_uri"}
        cid, now = "c_" + secrets.token_urlsafe(16), int(time.time())
        with _lock:
            d = self._load()
            # apps that never finished a sign-in are dropped after an hour, and only so many may wait at once:
            # anyone can register, and every app is saved, so this keeps the saved state small
            live = {v.get("client_id") for v in d["tokens"].values() if v["exp"] > now}   # apps saved before "used" existed
            d["clients"] = {k: c for k, c in d["clients"].items()
                            if c.get("used") or k in live or c.get("at", 0) > now - CLIENT_UNUSED_TTL}
            if sum(1 for c in d["clients"].values() if not c.get("used")) >= MAX_UNUSED_CLIENTS:
                self._save(d); return 429, {"error": "temporarily_unavailable"}
            d["clients"][cid] = {"redirect_uris": uris, "name": str(req.get("client_name", ""))[:80], "at": now}
            self._save(d)
        return 201, {"client_id": cid, "client_id_issued_at": int(time.time()), "redirect_uris": uris,
                     "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"],
                     "response_types": ["code"], "client_name": req.get("client_name", "")}

    @staticmethod
    def _returns_to(client, uri):
        """May this app's sign-in go back to uri? Only to an address it registered, or Grok Build's desktop one."""
        return uri in client["redirect_uris"] or (uri == CURSOR_DESKTOP_CALLBACK and CURSOR_CALLBACK in client["redirect_uris"])

    @staticmethod
    def _origin(uri):
        """A return address for the log: where it points, without its path or anything secret in it."""
        try: u = urllib.parse.urlsplit(uri or ""); return f"{u.scheme}://{u.hostname}"[:80].encode("ascii", "replace").decode()
        except ValueError: return "not an address"

    def authorize(self, query, user_agent=None, cookie=None, *, demo_user=None):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        client = self._load()["clients"].get(q.get("client_id", ""))
        if not client or not self._returns_to(client, q.get("redirect_uri")):
            self.log("oauth: sign-in refused: " + ("unknown app" if not client else
                                                   f"a return address the app didn't register ({self._origin(q.get('redirect_uri'))})"))
            return 400, "text/html", self.error_page("Can't sign in", "This sign-in isn't plugged in", "The link isn't valid. Start again from the app you came from.")
        if (q.get("response_type") != "code" or q.get("code_challenge_method") != "S256" or not q.get("code_challenge")
                or not 43 <= len(q["code_challenge"]) <= 128 or len(q.get("state") or "") > MAX_STATE_LEN):
            self.log("oauth: sign-in refused: not a code request with an S256 PKCE challenge")
            if demo_user is not None: return 400, "text/plain", b"Invalid request"
            return 302, "location", self._redirect(q["redirect_uri"], error="invalid_request", state=q.get("state"))
        platform = next((p for path, p in OWN_URL.items() if q.get("resource", "").rstrip("/") == f"{self.public}/{path}"), None) \
            or self._platform_of(q["client_id"])
        if demo_user is not None:
            # Only the authenticated demo handler can supply this argument. No real bot is attached.
            if platform != "chatgpt": return 400, "text/plain", b"Unsupported client"
            self._prune()
            code = secrets.token_urlsafe(24)
            self.codes[code] = dict(client_id=q["client_id"], redirect_uri=q["redirect_uri"],
                                    challenge=q["code_challenge"], user=demo_user, bot=None, platform="review",
                                    exp=time.time() + CODE_TTL, sid=secrets.token_hex(3), at=time.time())
            return 302, "location", self._redirect(q["redirect_uri"], code=code, state=q.get("state"))
        if not platform:   # an app we can't tell: the person says which AI it is, as they pick the app
            platform = q.get("agent") if q.get("agent") in PICKABLE else None
            analytics.signin_picker(q["client_id"], client, "picked" if platform else "shown", platform)
            if not platform: return 200, "text/html", self._agent_picker(query)
        wa = self.whatsapp and platform != "muse"   # Muse is built into WhatsApp: it connects on Telegram only
        if not self.manager_username and not wa:
            return 503, "text/html", self.error_page("Sign-in unavailable", "Sign-in isn't wired up here", "This server has no sign-in set up.")
        nonce, page = secrets.token_urlsafe(16), secrets.token_urlsafe(24)
        self._prune()
        if len(self.logins) >= MAX_LOGINS:   # anyone can open this page: only so many sign-ins wait at once
            self.log("oauth: sign-in refused: too many waiting")
            return 503, "text/html", self.error_page("Sign-in busy", "Every line is busy", "Too many sign-ins right now. Try again in a few minutes.")
        self.logins[nonce] = {"page": page, "client_id": q["client_id"], "redirect_uri": q["redirect_uri"],
                              "challenge": q["code_challenge"], "state": q.get("state"), "exp": time.time() + LOGIN_TTL,
                              "user": None, "bot": None, "chat": None, "status": "new", "platform": platform,
                              "agent": AGENTS[platform], "wa_code": self._new_wa_code() if wa else None,
                              "sid": secrets.token_hex(3),   # names this sign-in in the log, and nothing else
                              "site": analytics.site_visitor(cookie)}   # the website's id for this browser, if it came
        lg = self.logins[nonce]
        self.pages[nonce] = {"page": page, "sid": lg["sid"], "platform": platform, "user": None, "n": 0,
                             "exp": lg["exp"] + PAGE_KEEP}
        self.log(f"oauth: sign-in {lg['sid']} opened ({platform})")
        self._track(lg, "opened", ua=user_agent, site_cookie=bool(lg["site"]))
        link = f"https://t.me/{self.manager_username}?start=login_{nonce}"
        agent = self.logins[nonce]["agent"]
        SCENE = self.scene(agent, None if wa else link)
        c = self.logins[nonce].get("wa_code")
        body = f"""
{"" if wa else SCENE}<h1>{"Where do you want to chat?" if wa else "Log in with Telegram"}</h1>
<p class="lede" id="s">{"" if wa else f"Plug the cord into <b>Telegram</b> to connect {html.escape(agent)}."}</p>
{SCENE if wa else ""}{self.choices(link, agent, wa=bool(c), alt=(
    f'Agent already connected to Switchboard? Send it <b>{c[:4]} {c[4:]}</b> in WhatsApp instead. Do this only if you started this sign-in yourself.') if c else "")}
<div id="gone" class="step-view" data-h="This sign-in expired" data-l="Start again from {html.escape(agent)}." hidden></div>
<script>const n={json.dumps(nonce)}, p={json.dumps(page)}; var SB={{nonce: n, page: p, agent: {json.dumps(agent)}}};</script>
<script src="/assets/signin.js?v={ASSET_V}" defer></script>"""
        return 200, "text/html", self._page("Sign in" if wa else "Log in with Telegram", body, replay=lg)

    # ------------------------------------------------------------ WhatsApp
    def _new_wa_code(self):
        live = {lg.get("wa_code") for lg in self.logins.values()}
        while True:
            c = f"{secrets.randbelow(10**8):08d}"
            if c not in live: return c

    @staticmethod
    def scene(agent, tg_link=None, app="telegram"):
        """The patch bay above the sign-in's choice (static/signin.js wires it): the agent (Switchboard itself when there's
        none yet), the Switchboard board, and the messaging app the cord goes to. With tg_link (Telegram is the only way
        in), Telegram in the scene is that link."""
        mark = {"Grok Bot": "grokbot-mark.svg", "Grok Build": "grokbuild-mark.svg", "Antigravity": "antigravity-mark.svg", "Muse": "muse-mark.svg", "ChatGPT": "chatgpt-mark.svg", None: "switchboard.svg"}.get(agent, "claude-mark.svg")
        mg = f'<g id="mg" class="mg"><circle class="avbg" cx="336" cy="56" r="26"/><image id="msgr" href="/assets/{app}.svg" x="309" y="29" width="54" height="54"/></g>'
        if tg_link:   # Telegram alone: Telegram in the scene is the way in (plug the cord into it, or tap it), so it's a link
            mg = (f'<a id="tg-link" data-plug href="{html.escape(tg_link)}" target="_blank" rel="noopener" aria-label="Open Telegram">{mg}'
                  f'<rect class="hitbox" x="300" y="22" width="72" height="104" rx="14"/></a>')
        return f"""<svg class="scene" id="scene" viewBox="0 0 380 180"{'' if tg_link else ' aria-hidden="true"'}>
  <g aria-hidden="true"><circle class="avbg" cx="44" cy="56" r="26"/><image href="/assets/{mark}" x="28" y="40" width="32" height="32"/></g>
  {mg}
  <g class="panel" aria-hidden="true"><svg id="kg" x="135" y="4" width="110" height="110" viewBox="0 0 120 120"></svg></g>
</svg>
"""

    def choices(self, link, agent, wa=True, alt=""):
        """Telegram (the manager bot creates or picks a bot; link opens it) or WhatsApp (paste the agent's key here), as
        two cards, for a sign-in or an agent's /add request. The page's poll takes it from there. WhatsApp opens a
        step-by-step guide with a phone that acts out each step (static/wa-guide.js); alt is a line under its steps."""
        # shown a few seconds after the Telegram button while no bot is picked or created. First: the same link again.
        # Telegram Desktop launched from closed (often on Windows) may open without the manager bot's chat, and the
        # second tap, with Telegram running, gets there. Then: the same sign-in straight in Telegram Web A (no app, or
        # Telegram Web K, which can't create bots). signin.js words it per stage: at the manager bot, only Web A is left.
        # One line, so it stays short.
        def again(button):   # button: the page already has its own "Open Telegram again" button for the app
            app = "" if button else (f'<span data-tg-again><a href="{html.escape(link)}" data-tg-app target="_blank" '
                                     f'rel="noopener">Open again</a> · </span>')
            return (f'<p class="hint" data-tg-web hidden><span data-tg-q>Didn\'t work?</span> {app}<a href="'
                    f'{html.escape(self.web_link(link))}" data-tg-webl target="_blank" rel="noopener">'
                    f'{"Try Telegram Web" if button else "Telegram Web"}</a></p>') if self.manager_username else ""
        if not wa:   # Telegram alone: no button, Telegram in the scene opens it (signin.js)
            return again(False)
        tg_card = f"""
<a class="card tg" id="tg-pick" href="{html.escape(link)}" target="_blank" rel="noopener">
  <i class="jack" aria-hidden="true"></i><span class="logo"><img src="/assets/telegram.svg" alt=""></span>
  <span class="name">Telegram</span>
</a>""" if self.manager_username else ""
        tg_wait = f"""
<div id="tg" class="step-view" hidden>
  <a class="btn" data-plug href="{html.escape(link)}" target="_blank" rel="noopener"><img src="/assets/telegram.svg" alt="">Open Telegram again</a>
  {again(True)}
  <button class="back" type="button" data-back>← Choose again</button>
</div>""" if self.manager_username else ""
        return f"""
<div class="cards{' one' if not self.manager_username else ''}" id="pick">{tg_card}
<button class="card wa" type="button" id="wa-pick">
  <i class="jack" aria-hidden="true"></i><span class="logo"><img src="/assets/whatsapp.svg" alt=""></span>
  <span class="name">WhatsApp</span>
</button>
</div>{tg_wait}
{self.guide(agent, alt, choice=True)}"""

    def guide(self, agent, alt="", choice=True, done=None):
        """WhatsApp's step-by-step guide: a phone that acts out each step next to the steps, the key field in step 3
        (static/wa-guide.js). choice: it opens from the WhatsApp card (choices), else it's the page (/whatsapp). done:
        (heading, line in HTML) the page says once the agent is connected."""
        a = html.escape(agent or "My agent")   # the name the phone shows for the agent
        # the connected line is markup (a link, bold): a template the script clones, never an attribute it parses as HTML
        done = (f'<template id="wa-done" data-h="{html.escape(done[0])}">{done[1]}</template>' if done else "")
        return f"""{done}<div id="wa" class="guide"{' hidden' if choice else ''} data-agent="{a}">
  <div class="phone-fit" id="phone-fit"><div class="phone" id="phone" aria-hidden="true"></div></div>
  <div class="steps">
    <ol id="wa-steps">
      <li><button type="button"><b>Add an agent</b></button>
        <div class="body"><p>In WhatsApp: <b>Settings → Agents → Add agent</b>.</p>
        <p class="hint">No Agents yet? <a href="https://faq.whatsapp.com/1022679690578731" target="_blank" rel="noopener">Still rolling out</a>{', try <a href="#" id="to-tg">Telegram</a>' if self.manager_username and choice else ''}.</p></div></li>
      <li><button type="button"><b>Copy its API key</b></button>
        <div class="body"><p>In the new agent's chat, tap <b>View API key</b>, then <b>Copy</b>.</p></div></li>
      <li><button type="button"><b>Paste it here</b></button>
        <div class="body"><p>Only here, never in a chat.</p>
        <form id="wa-f"><input id="wa-k" type="password" autocomplete="off" spellcheck="false" placeholder="Paste API key" aria-label="Agent API key">
        <button class="btn" type="submit">Connect</button></form>
        <p class="note" id="wa-s" role="status"></p></div></li>
      <li><button type="button"><b>Say hi to it</b></button></li>
    </ol>
    {'<div class="nav"><button class="back" type="button" data-back>← Choose again</button></div>' if choice else ''}
    {f'<p class="alt">{alt}</p>' if alt else ""}
  </div>
</div>
<script src="/assets/wa-guide.js?v={ASSET_V}" defer></script>"""

    def approve_bot(self, nonce, page, bot_id, user):
        """The sign-in page's WhatsApp key was pasted and its agent connected: approve that sign-in for this tenant
        (holding the key is full control of the agent). Returns the agent, or None (expired, or another agent's)."""
        lg = self.logins.get(nonce or "")
        if not lg or not secrets.compare_digest(lg["page"], page or "") or lg["exp"] < time.time(): return None
        if lg["status"] not in ("new", "waiting_bot"): return None
        agent = lg["agent"]
        if self.agent_of(bot_id) not in (None, agent): return None
        lg["user"], lg["chat"] = str(user), None
        self._connect(nonce, lg, str(bot_id), str(bot_id), hook=False, notify=False)
        return agent

    def check_code(self, code, bot_id):
        """A WhatsApp agent got a sign-in code: (agent, app host) of the sign-in it belongs to, to ask before approving,
        or None. A wrong code counts toward the tenant's tries."""
        now, bot_id = time.time(), str(bot_id)
        tries = [t for t in self.wa_tries.get(bot_id, []) if t > now - LOGIN_TTL]
        if len(tries) >= WA_TRIES: self.wa_tries[bot_id] = tries; return None
        for lg in list(self.logins.values()):
            if lg.get("wa_code") == code and lg["exp"] > now and lg["status"] in ("new", "waiting_bot"):
                return lg["agent"], self.app_host(lg)
        self.wa_tries[bot_id] = tries + [now]
        return None

    def approve_code(self, code, bot_id, user):
        """A WhatsApp agent's creator sent a sign-in code to it: approve that sign-in for this tenant. Returns the agent
        ("Claude", "ChatGPT", "Grok Bot", "Grok Build", "Muse") the sign-in was for, or None (no such code, too many wrong ones, or this tenant
        already answers another agent)."""
        now, bot_id = time.time(), str(bot_id)
        tries = [t for t in self.wa_tries.get(bot_id, []) if t > now - LOGIN_TTL]
        if len(tries) >= WA_TRIES: self.wa_tries[bot_id] = tries; return None
        for nonce, lg in list(self.logins.items()):
            if lg.get("wa_code") == code and lg["exp"] > now and lg["status"] in ("new", "waiting_bot"):
                agent = lg["agent"]
                if self.agent_of(bot_id) not in (None, agent): return None
                lg["user"], lg["chat"] = str(user), None
                self._connect(nonce, lg, bot_id, bot_id, notify=False)
                return agent
        self.wa_tries[bot_id] = tries + [now]
        return None

    def poll(self, query, ip=None):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        self._prune()   # an expired sign-in goes here, and the log says how far it got
        lg = self.logins.get(q.get("nonce", ""))
        if not lg or not secrets.compare_digest(lg["page"], q.get("page", "")):
            self.log("oauth: a sign-in page asked about a sign-in that's gone (expired, or its code already handed out)")
            return {"status": "expired"}
        now = time.time()
        last, lg["polled"] = lg.get("polled"), now
        if last is None:
            self.log(f"oauth: sign-in {lg.get('sid', '?')}: its page is asking ({lg['status']})")
            self._track(lg, "page_asking", status=lg["status"])
        elif now - last > POLL_GAP:
            self.log(f"oauth: sign-in {lg.get('sid', '?')}: its page is asking again after {now - last:.0f}s ({lg['status']})")
            self._track(lg, "page_asking_again", status=lg["status"], silent_s=round(now - last))
        if lg["status"] != "approved": return {"status": lg["status"]}
        code = secrets.token_urlsafe(24)
        self.codes[code] = {"client_id": lg["client_id"], "redirect_uri": lg["redirect_uri"], "challenge": lg["challenge"],
                            "user": lg["user"], "bot": lg["bot"], "platform": lg.get("platform"), "exp": now + CODE_TTL,
                            "sid": lg.get("sid", "?"), "at": now, "site": lg.get("site"), "linked": lg.get("linked")}
        del self.logins[q["nonce"]]
        self.log(f"oauth: sign-in {lg.get('sid', '?')} ({lg.get('platform')}): code handed to its page "
                 f"{now - lg.get('approved_at', now):.0f}s after approval, the page now goes back to the app")
        self._track(lg, "code_handed", ip=ip, after_approval_s=round(now - lg.get("approved_at", now)))
        return {"status": "approved", "go": self._redirect(lg["redirect_uri"], code=code, state=lg["state"])}

    def token(self, body, ctype):
        if "json" in (ctype or ""):
            try: f = json.loads(body or b"{}")
            except ValueError: f = {}
        else:
            f = {k: v[0] for k, v in urllib.parse.parse_qs((body or b"").decode()).items()}
        gt = f.get("grant_type")
        if gt == "authorization_code":
            self._prune()
            code = f.get("code", "")
            c = self.codes.pop(code, None)
            if not c:
                u = self.used.get(self._h(code)) if code else None
                self.log("oauth: code refused: " + (f"sign-in {u['sid']}'s code was already traded ({u['platform']})" if u
                                                    else "no such code (wrong, or expired a while ago)"))
                if u: self._track(u, "code_refused", reason="already_traded")
                return 400, {"error": "invalid_grant"}
            self.used[self._h(code)] = {"sid": c.get("sid", "?"), "platform": c.get("platform"), "user": c.get("user"),
                                        "exp": time.time() + LOGIN_TTL}
            age = time.time() - c.get("at", time.time())
            verifier = f.get("code_verifier", "")
            calc = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            why = (("expired", "expired") if c["exp"] < time.time() else
                   ("client_id", "a different app's client_id") if c["client_id"] != f.get("client_id") else
                   ("redirect_uri", "a different return address than the sign-in's") if c["redirect_uri"] != f.get("redirect_uri") else
                   ("no_verifier", "no PKCE verifier") if not verifier else
                   ("verifier", "a PKCE verifier that doesn't match") if not secrets.compare_digest(calc, c["challenge"]) else None)
            if why:
                self.log(f"oauth: sign-in {c.get('sid', '?')} ({c.get('platform')}): code refused, {why[1]}, {age:.0f}s after its page got it")
                self._track(c, "code_refused", reason=why[0], after_handed_s=round(age))
                return 400, {"error": "invalid_grant"}
            self.log(f"oauth: sign-in {c.get('sid', '?')} ({c.get('platform')}): code traded {age:.0f}s after its page got it")
            self._track(c, "code_traded", after_handed_s=round(age))
            self.step(c["user"], f"agent signed in ({c.get('platform') or self._platform_of(c['client_id'])})", c["bot"])
            return 200, self._issue(c["client_id"], c["user"], c.get("platform"), bot=c["bot"])
        if gt == "refresh_token":
            rt = f.get("refresh_token", "")
            if not self._load()["tokens"].get(self._h(rt), {}).get("grant", True): self._migrate()
            with _lock:
                d = self._load(); t = d["tokens"].get(self._h(rt))
                why = ("no such token (wrong, already rotated, or expired a while ago)" if not t else
                       "not a refresh token" if t["kind"] != "refresh" else "expired" if t["exp"] < time.time() else
                       "a different app's client_id" if f.get("client_id") and f["client_id"] != t["client_id"] else
                       "its sign-in is gone (disconnected, or replaced)" if t.get("grant") not in d.get("grants", {}) else None)
                if why:
                    # an app with no sign-in left at all is told its client is done (RFC 6749 5.2), so it drops its
                    # registration too and stops refreshing; invalid_grant only drops its tokens, and some apps (Muse)
                    # keep retrying those. The registration stays: an app that reconnects with it still can.
                    cid, now = f.get("client_id", ""), time.time()
                    gone = bool(cid) and not any(v.get("client_id") == cid and v["exp"] > now and v.get("grant") in d.get("grants", {})
                                                 for v in d["tokens"].values())
                    self._refused(cid, t, why, gone)
                    return (401, {"error": "invalid_client"}) if gone else (400, {"error": "invalid_grant"})
                del d["tokens"][self._h(rt)]; self._save(d)   # rotate
            return 200, self._issue(t["client_id"], t["user"], t.get("platform"), grant=t["grant"])
        return 400, {"error": "unsupported_grant_type"}

    def check(self, auth_header):
        """(Telegram user id, its first bot id) behind a valid access token, or None."""
        g = self.grant(auth_header)
        return (g["user"], (g["bots"] or [None])[0]) if g else None

    def grant(self, auth_header):
        """{"id", "user", "bots", "platform", "host"} behind a valid access token, or None. "bots" are the bots it may
        drive, oldest first; "host" is where its sign-in went (e.g. claude.ai), as the manager bot names it."""
        if not (auth_header or "").startswith("Bearer "): return None
        h = self._h(auth_header[7:].strip())
        d = self._load(); t = d["tokens"].get(h)
        if t and not t.get("grant"):   # saved before grants (a snapshot restored after start): migrate it now
            self._migrate(); d = self._load(); t = d["tokens"].get(h)
        if not t or t["kind"] != "access" or t["exp"] < time.time(): return None
        g = d.get("grants", {}).get(t.get("grant"))
        if not g: return None
        uris = (d["clients"].get(t.get("client_id")) or {}).get("redirect_uris") or []
        host = self.app_host({"redirect_uri": uris[0]}) if uris else ""
        return {"id": t["grant"], "user": t["user"], "bots": list(g.get("bots") or []),
                "platform": t.get("platform"), "host": host or "an unknown address", "app": g.get("app")}

    @staticmethod
    def tg_user(grant):
        """The Telegram user behind a grant (a sign-in made in Telegram), else None."""
        return str(grant["user"]) if (grant or {}).get("app") == "telegram" else None

    def grant_bots(self, grant_id):
        """The bots a grant may drive now ([] once it's gone: disconnected, or its sign-in replaced)."""
        return list((self._load().get("grants", {}).get(grant_id) or {}).get("bots") or [])

    # ------------------------------------------------------------ linked accounts: one person, several accounts
    # An identity is an app and its id there: "tg:<Telegram user id>" or "wa:<WhatsApp sender id>" (both are digits,
    # so the prefix keeps them apart). The person who signed in may link any number of their other accounts, in either
    # app, to it: a group is a set of identities that are one person (oauth.json "people": {group id: [identity, …]}).
    # A link is only made when the sign-in's own accounts say so: Approve on the request the manager bot sent them
    # (_ask_link), or, for a sign-in with no Telegram account, an /add code its bot sent and someone typed (add_code).
    # Every place that asks "is this the person who signed in?" asks same_person, so a linked account adds bots without a code and answers the choose-a-bot menu.
    @staticmethod
    def ident(app, uid):
        """The identity of a Telegram user id or a WhatsApp sender id, or None without an id."""
        return f"{'tg' if app == 'telegram' else 'wa'}:{uid}" if uid not in (None, "") else None

    def grant_identity(self, grant):
        """The identity that made a sign-in. A WhatsApp sign-in made before its agent's owner was known holds the
        tenant id: its owner, once known, is the identity."""
        if not grant: return None
        g = grant if "user" in grant else (self._load().get("grants", {}).get(grant.get("id")) or {})
        user, app = str(g.get("user") or ""), g.get("app")
        if app == "telegram": return self.ident("telegram", user)
        if app == "whatsapp":
            if bot_app(user) == "whatsapp":
                t = self.bots_fn().get(user)
                user = (t.owner() if t else None) or user
            return self.ident("whatsapp", user)
        return None

    def _grant(self, grant_id):
        g = self._load().get("grants", {}).get(grant_id)
        return dict(g, id=grant_id) if g else None

    def _group_of(self, d, who):
        return next((k for k, m in (d.get("people") or {}).items() if who in m), None)

    def people(self, grant):
        """The identities that are the person behind this sign-in: its own, first, then every linked one."""
        me = self.grant_identity(grant if isinstance(grant, dict) else self._grant(grant))
        if not me: return []
        d = self._load(); k = self._group_of(d, me)
        return [me] + [i for i in (d["people"][k] if k else []) if i != me]

    def linked(self, who):
        """The other identities in this identity's group (the accounts linked with it), else []."""
        d = self._load(); k = self._group_of(d, who)
        return [i for i in (d["people"][k] if k else []) if i != who]

    def same_person(self, grant, who):
        return bool(who) and who in self.people(grant)

    def tg_accounts(self, grant):
        """The Telegram user ids among the person's identities, the sign-in's own first."""
        return [i[3:] for i in self.people(grant) if i.startswith("tg:")]

    def bots_of_people(self, grant):
        """(bot id, name) of the bots every one of the person's accounts may connect: Telegram bots each account owns
        (or created, while unclaimed), and WhatsApp tenants whose owner is one of their WhatsApp identities."""
        ids, out = self.people(grant), []
        wa = {i[3:] for i in ids if i.startswith("wa:")}
        for uid in (i[3:] for i in ids if i.startswith("tg:")): out += [(b, n) for b, n in self.bots_for(uid) if bot_app(b) != "whatsapp"]
        if wa:
            for bid, t in self.bots_fn().items():
                if bot_app(bid) == "whatsapp" and str(t.owner() or "") in wa: out.append((bid, getattr(t, "username", None) or bid))
        seen = set()
        return [(b, n) for b, n in out if not (b in seen or seen.add(b))]

    def link(self, grant, who):
        """Link identity `who` to the person who made `grant`. Returns the identities of the group it left (it moves:
        one identity is one person), [] if it was in none, or None when nothing changed (already linked, or no)."""
        me = self.grant_identity(grant if isinstance(grant, dict) else self._grant(grant))
        if not me or not who or who == me: return None
        with _lock:
            d = self._load(); people = d.setdefault("people", {})
            mine, theirs = self._group_of(d, me), self._group_of(d, who)
            if mine and mine == theirs: return None
            left = []
            if theirs:
                people[theirs].remove(who); left = list(people[theirs])
                if len(people[theirs]) < 2: people.pop(theirs)
            if not mine: mine = "p_" + secrets.token_urlsafe(9); people[mine] = [me]
            people[mine].append(who)
            self._save(d)
        return left

    def unlink(self, who):
        """Take identity `who` out of its group. Returns the identities it was linked with ([] if none)."""
        with _lock:
            d = self._load(); people = d.setdefault("people", {}); k = self._group_of(d, who)
            if not k: return []
            people[k].remove(who); left = list(people[k])
            if len(people[k]) < 2: people.pop(k)
            self._save(d)
        return left

    def tell_identity(self, who, text, what="message", bot=None):
        """Tell one identity something: a Telegram account from the manager bot, a WhatsApp one through `bot` (one of
        its agents' tenants), or the first of its tenants that can reach it."""
        if not who: return False
        if who.startswith("tg:"): return bool(self.tell(who[3:], text, what=what).get("ok"))
        tenants = [bot] if bot else [b for b, t in self.bots_fn().items() if bot_app(b) == "whatsapp" and str(t.owner() or "") == who[3:]]
        for b in tenants:
            t = self.bots_fn().get(b)
            if t and t.tell_owner(text): return True
        return False

    def platform(self, auth_header):
        """The platform ("claude", "chatgpt", "grokbot", "grokbuild" or "muse") the token went to, or None (no such token)."""
        t = self._load()["tokens"].get(self._h((auth_header or "")[7:].strip()))
        return (t or {}).get("platform")

    def _agent_picker(self, query):
        """The sign-in came from an app we can't tell by its callback: the person says which AI it is. The sign-in's board,
        with a card (and a socket) for every AI: the cord hanging from the board plugs into the one they pick (signin.js)."""
        q = urllib.parse.parse_qsl(query)
        cards = "".join(f'<a class="card" style="--c: {c}" href="/authorize?{html.escape(urllib.parse.urlencode(q + [("agent", p)]))}">'
                        f'<i class="jack" aria-hidden="true"></i><span class="logo"><img src="/assets/{logo}" alt=""></span>'
                        f'<span class="name">{html.escape(name)}</span></a>' for name, p, logo, c in AI_CARDS)
        return self._page("Sign in", f"""<h1>Which AI are you connecting?</h1>
<p class="lede" id="s">Plug the cord into the one you started this sign-in from.</p>
{self.scene(None)}<div class="cards ports" id="pick">{cards}</div>
<script>var SB = {{pickAI: true}};</script><script src="/assets/signin.js?v={ASSET_V}" defer></script>""")

    def _platform_of(self, client_id):
        """The agent behind a client, by the OAuth callback it registered, or None (an app we can't tell): Claude's
        connectors register https://claude.ai/api/mcp/auth_callback; Grok Bot's and Grok Build's Cursor's
        (https://www.cursor.com/agents/mcp/oauth/callback; Grok Build signs in for its own address, OWN_URL); ChatGPT's custom connectors (Codex and Dots)
        https://chatgpt.com/connector/oauth/<id>; Antigravity's https://antigravity.google/oauth-callback on the person's computer
        and https://antigravity.google.com/oauth/callback in its cloud chats, or our own address (hold_code)."""
        uris = (self._load()["clients"].get(client_id) or {}).get("redirect_uris") or []
        hosts = {(urllib.parse.urlsplit(u).hostname or "").lower() for u in uris}
        def on(domain): return any(h == domain or h.endswith("." + domain) for h in hosts)
        if self.public + ANTIGRAVITY_BACK in uris: return "antigravity"   # the chat's own script
        if on("cursor.com"): return "grokbot"
        if on("chatgpt.com"): return "chatgpt"
        if on("antigravity.google") or on("antigravity.google.com"): return "antigravity"   # chats on the computer; cloud chats
        if on("claude.ai") or on("claude.com"): return "claude"
        return None

    def _client(self, client_id):
        """Which app a client is, for a log line: its agent, the name it registered with and its id's start. A client id
        names an app's registration, never a person."""
        if not client_id: return "no client_id"
        c = self._load()["clients"].get(client_id)
        if not c: return f"unregistered client {client_id[:8]}"
        return f"{self._platform_of(client_id) or '?'}, app {c.get('name') or '?'!r}, client {client_id[:8]}"

    def _refused(self, client_id, t, why, gone=False):
        """Log a refused refresh, once a minute per client and reason: a client that keeps retrying a dead token is
        told apart (by its app) without a line every few seconds. `gone`: the app has no sign-in left, and was told
        invalid_client; some apps (Muse) retry such a token forever whatever they're told, so that is logged once a
        day."""
        again = self._again((client_id, why), REFUSED_GONE_LOG_S if gone else 60)
        if again is None: return
        self.log(f"oauth: refresh refused ({(t or {}).get('platform') or '?'}; {self._client(client_id)}): {why}"
                 f"{'; the app has no sign-in left (invalid_client)' if gone else ''}{again}")

    def _again(self, k, every):
        """A refusal's log line at most once per `every` seconds: None (don't log this one), or what to end the line
        with: how many there were since the last line."""
        now = time.time()
        last = self.refused.setdefault(k, [0, 0])
        last[1] += 1
        if now - last[0] < every: return None
        took = now - last[0]
        again = (f", {last[1]} refusals in " + (f"{took / 3600:.0f}h" if took >= 3600 else f"{took:.0f}s")
                 if last[0] and last[1] > 1 else "")
        self.refused[k] = [now, 0]
        if len(self.refused) > 1000:   # a client that went quiet: forgotten after a day
            self.refused = {key: v for key, v in self.refused.items() if now - v[0] < REFUSED_GONE_LOG_S}
        return again

    def muse_refused(self, auth_header, cmd):
        """Log an SB command turned away as not signed in (NEEDS_LOGIN): why, and the app and its bots when the token still
        names them, so a setup that stops there can be told from a Muse that never came back. Anyone can post to this
        address: once a minute per reason, app and bots, and never the token or an unknown command's text."""
        d = self._load()
        key = auth_header[7:].strip() if (auth_header or "").startswith("Bearer ") else ""
        t = d["tokens"].get(self._h(key)) if key else None
        grant = d.get("grants", {}).get((t or {}).get("grant"))
        why = ("no token sent" if not key else "no such token (wrong, already rotated, or expired a while ago)" if not t else
               "not an access token" if t["kind"] != "access" else "expired" if t["exp"] < time.time() else
               "its sign-in is gone" if not grant else f"a {t.get('platform') or '?'} token, not Muse's")
        who = f" ({self._client(t.get('client_id'))}; bots {', '.join(map(str, (grant or {}).get('bots') or [])) or 'none'})" if t else ""
        again = self._again(("muse", why, who), 60)
        if again is None: return
        self.log(f"oauth: muse {cmd if re.fullmatch('[a-z-]{1,20}', cmd) else '?'} refused, NEEDS_LOGIN{who}: {why}{again}")

    # ------------------------------------------------------------ helpers
    def _prune(self):
        """Drop sign-ins, codes and finished links past their time. A sign-in that stops partway leaves no other trace,
        so each dropped one says how far it got."""
        now = time.time()
        for k, lg in list(self.logins.items()):
            if lg["exp"] < now:
                self.logins.pop(k, None)
                self.log(f"oauth: sign-in {lg.get('sid', '?')} expired ({lg.get('platform')}): {self._how_far(lg)}")
                self._track(lg, "expired", stopped_at={"new": "before_manager_bot", "waiting_bot": "no_bot_picked",
                                                       "approved": "page_never_came_back"}.get(lg.get("status"), "other"),
                            page_asked=lg.get("polled") is not None)
        for k, c in list(self.codes.items()):
            if c["exp"] < now:
                self.codes.pop(k, None)
                self.log(f"oauth: sign-in {c.get('sid', '?')} ({c.get('platform')}): its page went back to the app with "
                         f"the code, and the app never traded it")
                self._track(c, "code_never_traded")
        self.done = {k: v for k, v in self.done.items() if v["exp"] > now}
        self.used = {k: v for k, v in self.used.items() if v["exp"] > now}
        self.pages = {k: v for k, v in self.pages.items() if v["exp"] > now}

    @staticmethod
    def _replay(signin=None):
        """Session replay for a page (static/replay.js), when PostHog is on: the project's public key (send-only) and
        the proxy it goes through, and for a sign-in page its id and agent, so its recording is the sign-in's. Empty
        otherwise."""
        if not (REPLAY and analytics.TOKEN): return ""
        cfg = {"token": analytics.TOKEN, "api": REPLAY_API}
        if signin: cfg.update(sid=signin["sid"], platform=signin["platform"])
        return (f'<script>var SB_PH={json.dumps(cfg)};</script>'
                f'<script src="/assets/replay.js?v={ASSET_V}" async></script>')

    def _track(self, rec, step, ua=None, ip=None, **props):
        """One sign-in step to PostHog (sb_signin): its id, its agent and the step, as the log has it. The person once
        Telegram named them, else the sign-in alone (no person profile). Never the nonce, page secret, code or state.
        The first step that names them also joins "signin_<id>" and the browser's website visitor id to them (link).
        `ip`, the person's browser's (only at "code_handed"), places the person, and only once they're named."""
        user = rec.get("user")
        if user and not rec.get("linked"):   # Telegram just named them: the sign-in, and the browser's website visits, are theirs
            rec["linked"] = True
            analytics.link(analytics.person(user), f"signin_{rec.get('sid')}", rec.get("site"))
        p = {"step": step, "signin_id": rec.get("sid"), "platform": rec.get("platform"),
             **{k: v for k, v in props.items() if v is not None}}
        if ua: p["$raw_user_agent"] = str(ua)[:256]
        analytics.capture("sb_signin", analytics.person(user) if user else f"signin_{rec.get('sid')}", p,
                          person_profile=bool(user), ip=ip if user else None)

    def page_event(self, body, user_agent=None):
        """What happened to a sign-in page in the browser (static/signin.js): a name from PAGE_EVENTS, the seconds since
        it loaded and the status it last saw, nothing else. Only the page itself may say (its nonce and page secret).
        Logged under the sign-in's id, and sent to PostHog as sb_signin_page. Returns the HTTP status."""
        try: r = json.loads(body or b"{}")
        except ValueError: return 400
        if not isinstance(r, dict) or r.get("e") not in PAGE_EVENTS: return 400
        pg = self.pages.get(str(r.get("nonce") or ""))
        if not pg or pg["exp"] < time.time() or not secrets.compare_digest(pg["page"], str(r.get("page") or "")): return 404
        pg["n"] += 1
        if pg["n"] > MAX_PAGE_EVENTS: return 429
        t = r.get("t")
        t = round(float(t), 1) if isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= t < 86400 else None
        props = {"action": r["e"], "t": t, "status": r.get("status") if r.get("status") in PAGE_STATUSES else None}
        if r["e"] == "left": props["persisted"] = r.get("persisted") is True   # kept in the back/forward cache
        self.log(f"oauth: sign-in {pg['sid']}: page {r['e'].replace('_', ' ')}" + (f" at {t:.0f}s" if t is not None else "")
                 + (f" ({props['status']})" if props["status"] else ""))
        props = {k: v for k, v in props.items() if v is not None}
        if user_agent: props["$raw_user_agent"] = str(user_agent)[:256]
        props.update(signin_id=pg["sid"], platform=pg["platform"])
        analytics.capture("sb_signin_page", analytics.person(pg["user"]) if pg["user"] else f"signin_{pg['sid']}", props,
                          person_profile=bool(pg["user"]))
        return 204

    @staticmethod
    def _page_seen(lg):
        """Whether the sign-in page is still there to take the approval back to the app: when it last asked."""
        if lg.get("polled") is None: return "its page never asked"
        return f"its page last asked {time.time() - lg['polled']:.0f}s ago"

    def _how_far(self, lg):
        st = lg.get("status")
        if st == "new": return "never reached the manager bot, " + self._page_seen(lg)
        if st == "waiting_bot": return "reached the manager bot, but no bot was created or picked"
        if st == "approved":
            return (f"approved, but its page never came back for the code ({self._page_seen(lg)}, "
                    f"approved {time.time() - lg.get('approved_at', time.time()):.0f}s before)")
        return f"stopped at {st}"

    def _issue(self, client_id, user, platform=None, bot=None, grant=None):
        """An access and a refresh token for a new grant holding `bot` (a sign-in), or for an existing grant (a refresh)."""
        at, rt, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), time.time()
        platform = platform or self._platform_of(client_id)
        if not platform: raise ValueError("a sign-in names its agent")
        with _lock:
            d = self._load(); grants = d.setdefault("grants", {})
            d["tokens"] = {k: v for k, v in d["tokens"].items() if v["exp"] > now}
            if not grant:
                grant = "g_" + secrets.token_urlsafe(12)
                grants[grant] = {"user": user, "client_id": client_id, "platform": platform, "bots": [str(bot)] if bot else [],
                                 "app": bot_app(bot)}   # the app it was made in: its bot's
            live = {v.get("grant") for v in d["tokens"].values()}   # a grant whose tokens all expired is gone
            d["grants"] = {k: g for k, g in grants.items() if k in live or k == grant}
            if client_id in d["clients"]: d["clients"][client_id]["used"] = int(now)   # kept: it signed someone in
            for tok, kind, ttl in ((at, "access", ACCESS_TTL), (rt, "refresh", REFRESH_TTL)):
                d["tokens"][self._h(tok)] = {"kind": kind, "client_id": client_id, "user": user, "grant": grant,
                                             "platform": platform, "exp": now + ttl}
            self._save(d)
        self.log(f"oauth: tokens issued ({platform})")
        return {"access_token": at, "token_type": "Bearer", "expires_in": ACCESS_TTL, "refresh_token": rt, "scope": "switchboard"}

    def add_to_grant(self, grant_id, bot_id, agent):
        """Put a bot in a grant (it's added last) and note that it answers to this agent. False if the grant is gone."""
        with _lock:
            d = self._load(); g = d.get("grants", {}).get(grant_id)
            if not g: return False
            if str(bot_id) not in g["bots"]: g["bots"].append(str(bot_id))
            d.setdefault("agents", {})[str(bot_id)] = agent
            self._save(d)
        return True

    def hold_code(self, query):
        """An Antigravity chat signs in with a script (server/agents/antigravity/sb.py), which has no address of its own to
        come back to: the browser comes here, and the script fetches the code by its state, a secret only it and this
        sign-in's link know. Without the script's PKCE verifier the code is worth nothing."""
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        state, now = q.get("state") or "", time.time()
        with _lock:
            self.held = {k: v for k, v in self.held.items() if v["exp"] > now}
            c = self.codes.get(q.get("code") or "")
            ok = bool(c) and c["redirect_uri"] == self.public + ANTIGRAVITY_BACK and len(state) >= 32
            if ok or (q.get("error") and len(state) >= 32 and len(self.held) < MAX_LOGINS):
                self.held[self._h(state)] = {"code": q["code"]} if ok else {"error": "refused"}
                self.held[self._h(state)]["exp"] = now + CODE_TTL
        return ok

    def held_code(self, body):
        """The script's question: {"code"} once, {"error"} once, or {} (not yet)."""
        try: state = str(json.loads(body or b"{}").get("state") or "")
        except (ValueError, AttributeError): return {}
        with _lock: got = self.held.pop(self._h(state), None)
        return {k: v for k, v in (got or {}).items() if k != "exp"} if got and got["exp"] > time.time() else {}

    @staticmethod
    def _redirect(uri, **params):
        params = {k: v for k, v in params.items() if v is not None}
        return uri + ("&" if "?" in uri else "?") + urllib.parse.urlencode(params)

    @staticmethod
    def _page(title, body, replay=None):
        """A page in the look of useswitchboard.chat (static/signin.css). Every page the server serves comes through
        here, so every one is recorded with session replay when PostHog is on (_replay); `replay`, a sign-in, files a
        sign-in page's recording under that sign-in."""
        if "<h1>" not in body: body = f"<h1>{html.escape(title)}</h1>" + body
        return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{html.escape(title)} · Switchboard</title>
<link rel="icon" href="/assets/switchboard.svg" type="image/svg+xml"><link rel="stylesheet" href="/assets/signin.css?v={ASSET_V}">
{OAuth._replay(replay)}</head><body><main>{body}</main>
<footer><a class="mark" id="mark" href="https://useswitchboard.chat" target="_blank" rel="noopener" aria-label="Switchboard"><span class="word">Switchboard</span><svg class="cords" aria-hidden="true"></svg></a></footer>
<script src="/assets/mark.js?v={ASSET_V}" defer></script>
</body></html>""".encode()

    @staticmethod
    def error_page(title, heading, line, digits=False):
        """An error, in the look of the website's 404 (static/unplugged.js): an empty jack, its patch cord unplugged, the
        heading and one line under it. With digits, the jack is the 0 of a 404."""
        art = f"""<svg class="nf-art{' nf-404' if digits else ''}" viewBox="{'0 0 460 350' if digits else '60 0 340 350'}" aria-hidden="true">
  <defs><linearGradient id="nf-fade" gradientUnits="userSpaceOnUse" x1="181" y1="0" x2="40" y2="0">
    <stop offset="0" style="stop-color: var(--red)"/><stop offset="1" style="stop-color: var(--red); stop-opacity: 0"/></linearGradient></defs>
  {'<text class="nf-digit" x="92" y="186">4</text><text class="nf-digit" x="368" y="186">4</text>' if digits else ''}
  <circle class="nf-ring" cx="230" cy="120" r="62"/><circle class="nf-hole" cx="230" cy="120" r="17"/><circle class="nf-lamp" cx="286" cy="62" r="8"/>
  <path class="nf-cord" d="M181 332 C166 352 110 356 40 330"/>
  <g class="nf-plug" transform="translate(196 286) rotate(18)">
    <rect class="nf-tip" x="-7" y="-74" width="14" height="30" rx="5"/><rect class="nf-body" x="-20" y="-48" width="40" height="96" rx="20"/>
    <rect class="nf-grip" x="-20" y="-14" width="40" height="5"/><rect class="nf-grip" x="-20" y="-4" width="40" height="5"/>
  </g>
</svg>"""
        return OAuth._page(title, f"""<div class="nf">{art}
<h1>{html.escape(heading)}</h1>
<p class="lede">{line}</p></div>
<script src="/assets/unplugged.js?v={ASSET_V}" defer></script>""")
