"""The hosted server's start: many people's bots on the web server (server/app.py), with the sign-in, the database, analytics and
the plugins around it. It hands that server what it asks for (hand_in, the two steps at H) and answers the addresses it doesn't have.

    MANAGER_BOT_TOKEN=… DATABASE_URL=… CLOUD_PUBLIC_URL=https://… python3 -I server/app.py [port]
    On Render, $PORT and $RENDER_EXTERNAL_URL are set for you.

* Bots: each one created through the manager bot (Telegram's managed bots) becomes a tenant: the manager gets a
  managed_bot update, fetches the bot's token with getManagedBotToken (tokens are never stored), and the bot starts.
* POST /tg-manager/<secret>    the manager bot's webhook: new bots, and "Log in with Telegram" (server/hosted/account/oauth.py).
* OAuth: /.well-known/*, /register, /authorize, /authorize/poll, /authorize/event (the page's own events), /token.
* POST /mcp with CLOUD_LIST_TOKEN as the Bearer token only initializes and lists Claude's tools.
* POST /_handover              a deploy's new server asking this one to save its state and stop (see take_over).
* WhatsApp (server/apps/whatsapp/onboard.py, server/apps/whatsapp/bot.py): GET /whatsapp is the page where a user pastes their agent's key;
  each person's agents are a tenant "wa<agent id>", with the keys sealed at rest (server/storage/keybox.py, CLOUD_KEY_SECRET;
  without it WhatsApp is off). Sign-in: a code sent to the agent.
"""
import hashlib, hmac, html, json, os, secrets, shutil, sys, threading, time, traceback, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

# Before anything of server/ is imported: some of it reads the address as it's imported (connector/guides.py)
if os.environ.get("RENDER_EXTERNAL_URL"): os.environ.setdefault("CLOUD_PUBLIC_URL", os.environ["RENDER_EXTERNAL_URL"])
from server import reports  # noqa: E402
from server.hosted import analytics, persist, plugins  # noqa: E402
from server.hosted.account import bots  # noqa: E402
from server.hosted.account.oauth import ASSET_V, OAuth  # noqa: E402
from server.app import (BOTS, CLOUD_DIR, HANDED_OVER, INSTRUCTIONS, MCP_PATHS, PROTOCOLS, PUBLIC, STATIC_DIR, WebHandler, _any_bot,  # noqa: E402
                        _bot_dir, _passing, _start_again, _start_lock, bring_back, hand_in, log, muse_provider, run, server_info,
                        start_telegram_bot, start_whatsapp_bot, stop_bot)
from server.apps.telegram.bot import TelegramBot  # noqa: E402
from server.apps.whatsapp import onboard as whatsapp_onboard  # noqa: E402
from server.apps.whatsapp.bot import WhatsAppBot  # noqa: E402
from server.bot import connect_steps, paste_places  # noqa: E402
from server.config import HOSTED, no_network  # noqa: E402
from server.connector import bot_tools  # noqa: E402
from server.storage import keybox  # noqa: E402

# a fixed Bearer token for directories that health-check the connector (Glama's test profile): it can initialize and
# list the tools Claude sees, and nothing else. No bot, no messages. Unset = off.
LIST_TOKEN = os.environ.get("CLOUD_LIST_TOKEN", "").strip()
# Deploy handover (see take_over): a key both servers derive from the same environment. HANDED_OVER is set once this server has
# handed its state to a newer one (then it answers 503, so Telegram and clients retry against the new server).
_HKEY = os.environ.get("MANAGER_BOT_TOKEN", "").strip()
HANDOVER_KEY = hmac.new(_HKEY.encode(), b"switchboard-handover", hashlib.sha256).hexdigest() if _HKEY else ""
HANDOVER_TIMEOUT = int(os.environ.get("CLOUD_HANDOVER_TIMEOUT", "90"))   # how long a new server waits for the old one's save
BOOT_THREADS = int(os.environ.get("CLOUD_BOOT_THREADS", "8"))   # bots checked and started at once at boot


def _each(fn, ids):
    """{id: fn(id)} for every id, BOOT_THREADS at a time. A deploy's boot waits on Telegram and the database for each
    bot, and the old server answers 503 until it ends, so one bot after another kept the service down for minutes.
    An exception in fn is raised here, as it would be in a plain loop."""
    ids = list(ids)
    if not ids: return {}
    with ThreadPoolExecutor(max_workers=max(1, min(BOOT_THREADS, len(ids)))) as ex:
        return dict(zip(ids, ex.map(fn, ids)))


# ---------------------------------------------------------------- bots

def _registry():
    try: return json.load(open(os.path.join(CLOUD_DIR, "tenants.json")))
    except Exception: return {}


_registry_lock = threading.Lock()   # two bots created at once: one shared .tmp, and each read-modify-write must see the other


def _write_registry(change):
    with _registry_lock:
        reg = _registry()
        if not change(reg): return
        tmp = os.path.join(CLOUD_DIR, "tenants.json.tmp")
        with open(tmp, "w") as f: json.dump(reg, f)
        os.replace(tmp, os.path.join(CLOUD_DIR, "tenants.json"))


def _register(bot_id):
    _write_registry(lambda reg: bot_id not in reg and reg.setdefault(bot_id, {"added": int(time.time())}))


def _unregister(bot_id):
    _write_registry(lambda reg: reg.pop(bot_id, None) is not None or True)


def forget_bot(bot_id, why="bot was deleted in Telegram", owner=None):
    """The bot was deleted in Telegram, a WhatsApp tenant lost its last key, or the tenant is named in CLOUD_FORGET:
    stop it and drop its state, its sign-ins and its saved snapshot. owner: whose it was, when that has changed since."""
    bot_id = str(bot_id); t = BOTS.get(bot_id)
    try:   # whatever goes wrong here, the bot is still forgotten
        if t or bot_id in _registry():   # not one that's gone already (CLOUD_FORGET names it at every start)
            analytics.bot_removed(owner or (t.owner() if t else None) or AUTH.creator(bot_id), bot_id, why,
                                  analytics.platform_of(AUTH.agent_of(bot_id)))
    except Exception as e: log(f"[{bot_id}] its removal wasn't reported:", type(e).__name__)
    stop_bot(bot_id)
    _unregister(bot_id)
    AUTH.forget_bot(bot_id)
    if bot_id.startswith("wa"): _wa_unnote(lambda a, tid: tid == bot_id); _wa_writers.pop(bot_id, None)   # and which agents it held
    try: persist.forget(f"bot:{bot_id}")
    except Exception as e: log(f"[{bot_id}] could not delete its snapshot:", type(e).__name__)
    try: shutil.rmtree(_bot_dir(bot_id), ignore_errors=True)
    except ValueError as e: log(f"[{bot_id}] state dir not deleted:", e)
    try: persist.save("cloud", force=True)   # the registry and sign-ins without it, saved now rather than in 10 min
    except Exception as e: log("cloud save failed:", type(e).__name__)
    log(f"[{bot_id}] {why}: forgotten")


def _gone_loop():
    """Every 10 min, forget bots whose owners deleted them, and WhatsApp agents whose keys stayed rejected."""
    while True:
        time.sleep(600)
        forget_gone()


def forget_gone(now=None):
    for bid in list(BOTS):
        try:
            if bid.startswith("wa"):   # WhatsApp: a rejected key not replaced in time (server/apps/whatsapp/bot.py)
                t = BOTS.get(bid)
                if not t: continue
                dropped = t.drop_rejected(now)
                if dropped: _wa_unnote(lambda a, tid: a in dropped and tid == bid)
                if not t.keys: forget_bot(bid, "every WhatsApp key stayed rejected")
                elif dropped:   # its keys and the agent map, now, so a deploy can't bring the agents back
                    persist.save_now(f"bot:{bid}"); persist.save_now("cloud")
            elif AUTH.bot_deleted(bid): forget_bot(bid)
        except Exception as e:
            if no_network(e):   # Telegram unreachable (logged once, server/apps/telegram/reach.py): every bot would fail
                log(f"deleted-bot check stopped: Telegram unreachable ({getattr(e, 'reason', e)}); next try in 10 min"); return
            log(f"[{bid}] deleted-bot check failed:", traceback.format_exc(limit=2))


def start_bot(bot_id, token=None):
    """Start one of the list's bots, whichever app it's in. token: a Telegram bot's, already fetched (boot), else the manager
    bot is asked for it."""
    bot_id = str(bot_id)
    if bot_id.startswith("wa"): return start_whatsapp_bot(bot_id)
    return start_telegram_bot(bot_id, token or (lambda: AUTH.get_bot_token(bot_id)))


# ---------------------------------------------------------------- WhatsApp bots

def _wa_agents():
    """{agent id: tenant id}: which tenant holds each WhatsApp agent."""
    try: return json.load(open(os.path.join(CLOUD_DIR, "wa_agents.json")))
    except Exception: return {}


def _wa_note(agent, tid):
    with _registry_lock:   # same shared-.tmp race as _write_registry
        m = _wa_agents(); m[str(agent)] = tid
        tmp = os.path.join(CLOUD_DIR, "wa_agents.json.tmp")
        with open(tmp, "w") as f: json.dump(m, f)
        os.replace(tmp, os.path.join(CLOUD_DIR, "wa_agents.json"))


def _wa_unnote(drop):
    """Forget the agents (agent id, tenant id) -> True of the WhatsApp agent map."""
    with _registry_lock:
        m = {a: tid for a, tid in _wa_agents().items() if not drop(a, tid)}
        tmp = os.path.join(CLOUD_DIR, "wa_agents.json.tmp")
        with open(tmp, "w") as f: json.dump(m, f)
        os.replace(tmp, os.path.join(CLOUD_DIR, "wa_agents.json"))


def add_page(rid, wa_page=None):
    """/add?r=: an agent's add_bot request, in the look of the sign-in page (the same board, cards and WhatsApp guide).
    The person picks the messaging app, then that app's own flow (as at sign-in); then, unless it was the sign-in's own
    person, it waits for the owner's Approve in Telegram, or (a sign-in with no Telegram account) asks for the code the
    sign-in's existing bot sent its owner (static/signin.js polls /add/poll)."""
    p = AUTH.add_page(rid)
    if not p:
        return OAuth.error_page("Add a bot", "This link came unplugged", "It expired. Ask your agent for a new one.")
    agent, host = html.escape(p["agent"]), html.escape(p["host"])
    tenant = ((ONBOARD.sessions.get(wa_page) or {}).get("tenant") if ONBOARD and wa_page else None)   # this browser's agent
    tag = AUTH.add_tag(rid, tenant)
    apps = dict(p["apps"])
    tg, wa = apps.get("telegram"), "whatsapp" in apps
    who = f"For the {agent} app at <b>{host}</b>. Only if you just asked {agent} for this yourself."
    if wa:   # a choice: title, board, the two cards (and WhatsApp's guide)
        head = f'<h1>Where do you want to chat?</h1>\n<p class="lede" id="s">A new bot for {agent} at <b>{host}</b>. Only if you just asked {agent} for this yourself.</p>\n{OAuth.scene(p["agent"])}'
        pick = AUTH.choices(tg or "", p["agent"])   # no manager bot: WhatsApp's card alone
    else:   # Telegram alone: Telegram in the board is the way in, as at sign-in
        head = (f'{OAuth.scene(p["agent"], tg)}<h1>Add a bot for {agent}</h1>\n'
                f'<p class="lede" id="s">Plug the cord into <b>Telegram</b> to add one. {who}</p>')
        pick = AUTH.choices(tg, p["agent"], wa=False)
    mine = f'The WhatsApp agent you connected here is tagged <b>“{html.escape(tag)}”</b>: the message to the owner names it with that tag.' if tag else ""
    body = f"""
{head}
{pick}
<div id="code" class="step-view" data-h="Type the code" hidden>
<p class="lede">Your bot already connected to {agent} just sent you a code. It names the bot it adds: type it only if that's the one you just added.</p>
<p class="lede" id="tag"{"" if tag else " hidden"}>{mine}</p>
<form id="code-f"><input id="c" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="123456" aria-label="Code" required>
<button class="btn" type="submit">Add</button></form>
<p class="note" id="code-s" role="status"></p>
</div>
<div id="ask" class="step-view" data-h="Waiting for approval" data-l="The owner of this {agent} sign-in got a message in Telegram with Approve and Decline. This page moves on once they answer." hidden></div>
<div id="done" class="step-view" data-h="Added" data-l="Go back to {agent}: it takes it from here." hidden></div>
<div id="no" class="step-view" data-h="Declined" data-l="The owner of this {agent} sign-in declined it." hidden></div>
<div id="gone" class="step-view" data-h="This link has expired" data-l="Ask {agent} for a new one." hidden></div>
<script>var SB = {{add: {json.dumps(rid)}, agent: {json.dumps(p["agent"])}, wpage: {json.dumps(wa_page or "")}}};</script>
<script src="/assets/signin.js?v={ASSET_V}" defer></script>"""
    return OAuth._page("Add a bot", body)


def whatsapp_page(add=None, agent=None, host=None):
    """/whatsapp: getting started on WhatsApp (server/apps/whatsapp/onboard.py runs the key and the wait), as the sign-in
    page's WhatsApp guide. With add (an agent's add_bot request, for `agent` at `host`), the agent connected here joins
    that agent's connector, so the page names the app and host, as a sign-in does: holding the key is control of the agent."""
    a = html.escape(agent or "")
    warn = (f"This connects your WhatsApp agent to the {a} app at <b>{html.escape(host or '')}</b>, with full control of it. "
            f"Only if you just asked {a} for this yourself.") if add else ""
    done = ("You’re connected",
            f"Your agent answered you in WhatsApp with the next step: paste <b>Set up {html.escape(PUBLIC)}/setup.md</b> into "
            f"{paste_places('whatsapp')}, and pick WhatsApp when it asks you to sign in. One agent is one AI "
            f"session: for another, <a href=\"/whatsapp\">connect another agent</a>.")
    body = f"""
<h1>{"Add a WhatsApp agent for " + a if add else "Switchboard on WhatsApp"}</h1>
<p class="lede" id="s"></p>
{OAuth.scene(agent, app="whatsapp")}
{AUTH.guide(agent, alt=warn, choice=False, done=done)}
<script>var SB = {{wa: true, add: {json.dumps(add)}, agent: {json.dumps(agent or "")}}};</script>
<script src="/assets/signin.js?v={ASSET_V}" defer></script>"""
    return OAuth._page("WhatsApp", body)


def bot_label(bid, name=None):
    """How the /add code message names the bot it adds, so the owner knows which one they confirm."""
    t = BOTS.get(str(bid))
    if isinstance(t, WhatsAppBot):
        n = next((x for x in t.agents().values() if x), None)
        return f'the WhatsApp agent "{n}"' if n else "a WhatsApp agent"
    u = (t.username if t else None) or name
    return f"the Telegram bot @{u}" if u else "a Telegram bot"


def owner_tell(grant_id, text):
    """One of a grant's bots tells its owner `text` (an /add code), in its own messaging app, whichever that is.
    Returns whether it went."""
    for b in AUTH.grant_bots(grant_id):
        t = BOTS.get(b)
        if t and t.tell_owner(text): return True
    return False


def wa_login(tid, login):
    """A connector sign-in whose page got this tenant's key: approve it, and give the tenant that agent. Or an agent's
    add_bot request ({"add": request}, /whatsapp?add=): "code" (it joins once the /add page gets the code, and then the tenant
    joins that agent's grant), "done" (its owner is linked with the sign-in: it joined at once), or None."""
    t = BOTS.get(tid)
    if login.get("add"):
        req = AUTH.wa_add_open(str(login["add"]))
        got = AUTH.finish_wa_add(str(login["add"]), tid)
        if got in ("code", "done") and t and req and not t.agent: t.set_agent(req[0])   # "connecting Claude", not the setup link
        return got
    agent = AUTH.approve_bot(login.get("nonce"), login.get("page"), tid, (t.owner() if t else None) or tid)
    if agent and t:
        if agent == "Muse": t.muse.activate()
        t.set_agent(agent)
    if agent: persist.save_now("cloud")
    return agent


_wa_writers = {}   # a new WhatsApp bot's id -> who wrote to it first: its owner, before the bot itself has read that message


def _wa_owner(tid):
    t = BOTS.get(tid)
    return (t.owner() if t else None) or _wa_writers.get(tid)


analytics.wa_owner = _wa_owner
reports.listen(analytics, plugins)   # who hears what the core says happened


def wa_attach(key, agent, since, login=None, writer=None):
    """The onboarding page found the agent behind a pasted key: give it to its tenant. A known agent gets its new key
    ("updated"); a new one starts its own (one agent is one bot: "connected"). Pasted on a
    connector's sign-in page (login), that sign-in is approved too ("other_agent" if the tenant answers another AI).
    writer: who wrote the agent's first message, for monitoring only (_wa_owner)."""
    agent = str(agent)
    known = _wa_agents().get(agent)
    if known and known in BOTS:
        BOTS[known].add_key(key, since=since, replaces=agent); persist.save_now(f"bot:{known}")
        got = wa_login(known, login) if login else True
        return known, ("code" if got == "code" else "connected" if got == "done" else "updated" if got else
                       "expired" if login.get("add") else "other_agent")
    tid = f"wa{agent}"
    _register(tid); _wa_note(agent, tid)
    if writer: _wa_writers[tid] = writer
    adding = bool(login and login.get("add"))   # an /add request: named for its agent now, joins after the code
    req = AUTH.wa_add_open(str(login["add"])) if adding else None
    got = wa_login(tid, login) if login and not adding else None   # before it starts: its first reply names the agent
    t = start_whatsapp_bot(tid, keys=[key], since=since, agent=req[0] if req else None)
    if adding: got = wa_login(tid, login)   # after it starts: the code message names this agent
    if got == "Muse" and t: t.muse.activate()
    analytics.capture("sb_bot_onboarded", analytics.person(tid), {"bot_id": tid, "platform": analytics.platform_of(AUTH.agent_of(tid))})
    persist.save_now(f"bot:{tid}")
    try: persist.save("cloud", force=True)
    except Exception as e: log("cloud save failed:", type(e).__name__)
    if adding: return tid, ("code" if got == "code" else "connected" if got == "done" else "expired")
    return tid, "connected"


def _wa_unlink(sender):
    """/unlink in a WhatsApp agent's chat: this number stops being one of a Switchboard sign-in's linked accounts."""
    who = AUTH.ident("whatsapp", sender)
    if not AUTH.linked(who): return None
    AUTH.unlink(who); persist.save_now("cloud")
    return "🔗 Unlinked: this number is no longer linked to your other Switchboard account. Adding a bot from it needs a code again."


def _wa_has_key(key):
    return next((tid for tid, t in BOTS.items() if isinstance(t, WhatsAppBot) and key in t.keys), None)


def _wa_code(t, agent, user, code):
    """A WhatsApp agent got a message that looks like a sign-in code (server/hosted/account/oauth.py approve_code)."""
    got = AUTH.approve_code(code, t.id, user)
    if got:
        _wa_note(agent, t.id)
        persist.save_now("cloud")   # the sign-in (oauth.json) and the agent map: a restart must keep them
    return got


def on_new_bot(bot_id, user_id, username, before=None):
    """The manager bot just got a managed_bot update. Telegram sends one when someone creates a bot through us, and
    again when the owner makes a new token or hands the bot to someone else, without saying which. A bot we know
    (it had a creator, before, or it's running) goes to bot_changed."""
    if before is not None or bot_id in BOTS:
        threading.Thread(target=bot_changed, args=(bot_id, user_id, username, before), daemon=True).start(); return
    threading.Thread(target=onboard, args=(bot_id, user_id, username), daemon=True).start()


def onboard(bot_id, user_id, username):
    """A bot new to us (created through us, or transferred and started fresh): run it and tell its owner what's next."""
    _register(bot_id)
    # started from the connector: connect it first, so the bot knows its agent before its first /start arrives
    agent = AUTH.resume_login(user_id, bot_id, username) or AUTH.resume_add(user_id, bot_id, username)
    t = start_bot(bot_id)   # also gives it the agent's name and picture
    if not t: return
    if agent == "Muse" and not t.muse.active(): t.muse.activate()   # started before (start_bot does it otherwise)
    name = t.username or username
    if agent:
        persist.save_now("cloud")   # its grant now holds it: a restart must keep that
        threading.Thread(target=t.setting_up_note, daemon=True).start()   # "setting me up", before any /start
    if not agent and AUTH.add_waiting(bot_id): pass   # an /add request's: it joins once the page gets the code
    elif not agent:   # from an agent's sign-in, Telegram opens the new bot, which says what's next when they start it
        AUTH.tell(user_id, (
            f"🤖 @{name} is created. Now connect it to your agent.\n\n{connect_steps(PUBLIC, 'telegram')}\n\n"
            f"I'll tell you here when @{name} is ready to talk."),
            what="next steps")
    log(f"[{bot_id}] new bot onboarded")
    analytics.capture("sb_bot_onboarded", analytics.person(user_id), {"bot_id": str(bot_id), "platform": analytics.platform_of(agent)})


_changed_lock = threading.Lock()


def bot_changed(bot_id, user_id, username, before):
    """A managed_bot update for a bot we know. Which change it was, we tell from what we have: an owner unlike the one
    on record is a transfer, and a token unlike the running one is a new token (the old one is revoked).

    A transfer starts the bot fresh: nothing of the previous owner's carries over to the new one (sign-ins, agent,
    the people they allowed, messages not read yet). Everything is forgotten as for a deleted bot, and the new owner
    is onboarded as for a new one, which also picks up a new token in the same update."""
    with _changed_lock:   # two updates for one bot: one after the other
        t = BOTS.get(bot_id)
        old = before if before is not None else (t.owner() if t else None)
        if old and old != user_id:
            name = (t and t.username) or username
            forget_bot(bot_id, "transferred to a new owner", owner=old)
            AUTH.set_creator(bot_id, user_id)
            AUTH.tell(old, f"@{name} now belongs to someone else, so Switchboard disconnected it and deleted its data.", what="bot transferred away")
            onboard(bot_id, user_id, username)
            return
        if not t:   # known but not running (it didn't start): start it, with the token Telegram gives now
            _register(bot_id); start_bot(bot_id); return
        token = AUTH.get_bot_token(bot_id)
        if not token: log(f"[{bot_id}] managed_bot update, but Telegram gave no token"); return
        if t.set_token(token, PUBLIC):
            persist.save_now(f"bot:{bot_id}")
            AUTH.tell(user_id, f"🔑 @{t.username or username} is back online with its new token.", what="new token")
            log(f"[{bot_id}] managed_bot update: new token")
        else: log(f"[{bot_id}] managed_bot update: nothing changed")


def on_connected(bot_id, agent):
    """A sign-in finished: the bot now answers to this agent. Give it the agent's name and picture; a Muse's bot
    starts spooling its events for the Muse's hooks (server/agents/muse/__init__.py)."""
    def go():
        t = BOTS.get(str(bot_id)) or start_bot(bot_id)
        if not t: return
        if agent == "Muse": t.muse.activate()
        # a router (or Grok Bot routine) on record: the person picked this bot again, so a new one is on its way
        if agent in ("Claude", "ChatGPT", "Grok Bot", "Grok Build", "Antigravity") and isinstance(t, TelegramBot): t.reconnect()
        t.set_agent(agent)
        persist.save_now("cloud")
    threading.Thread(target=go, daemon=True).start()


def _new_agent(t, agent):
    """A bot changed hands between Grok Bot and Grok Build, which can share a connector: it takes the new one's name."""
    AUTH.set_bot_agent(t.id, agent)
    t.set_agent(agent)
    persist.save_now("cloud")


def on_ready(t, told=()):
    """The agent finished setting up this bot. The bot itself said so to whoever it could (told); if it couldn't
    reach its creator (they never started it), the manager bot tells them instead. On WhatsApp, only the bot itself can."""
    if t.APP == "whatsapp":
        AUTH.step(t.id, f"{t.agent or 'agent'} set up, bot ready" + (", the bot told them" if told else ""), t.id); return
    who = AUTH.creator(t.id)
    if who: AUTH.step(who, f"{t.agent or 'agent'} set up, bot ready" + (", the bot told them" if str(who) in told else ""), t.id)
    if not who or not t.username or str(who) in told: return
    AUTH.tell(who, f"🟢 @{t.username} is ready. {t.own_name() or t.agent or 'Your agent'} is listening: say hi!", what="bot ready",
              reply_markup={"inline_keyboard": [[{"text": f"💬 Open @{t.username}", "url": f"https://t.me/{t.username}"}]]})


class Manage:
    """What the manager bot's /mybots does to a running bot (server/hosted/account/oauth.py OAuth._manage)."""
    @staticmethod
    def status(bid):
        t = BOTS.get(str(bid))
        return t.status() if t else "not running"

    @staticmethod
    def allowed(bid):   # who the owner let use the bot: they stay in when it goes private
        t = BOTS.get(str(bid))
        return list(t.R.access.load().get("allowFrom") or []) if t else []

    @staticmethod
    def disconnect(bid):   # its sign-ins are already revoked: let the agent go, and save it now
        t = BOTS.get(str(bid))
        if t: t.disconnect(); persist.save_now(f"bot:{bid}")
        persist.save_now("cloud")

    @staticmethod
    def forget(bid): forget_bot(bid, "its owner deleted its data")


AUTH = OAuth(CLOUD_DIR, PUBLIC, lambda: dict(BOTS), log, on_new_bot=on_new_bot,
             on_connected=on_connected, whatsapp=keybox.enabled(), manage=Manage)
AUTH.owner_tell, AUTH.bot_label = owner_tell, bot_label
DEMO = None
if os.environ.get("CLOUD_DEMO_ENABLED") == "1":
    from server.hosted.account import demo
    DEMO = demo.configured(PUBLIC)
    if not DEMO: log("Demo disabled: missing or invalid settings")
ONBOARD = whatsapp_onboard.Onboarding(wa_attach, log, _wa_has_key, wa_login) if keybox.enabled() else None


def take_over():
    """Before restoring anything, ask the server we replace to save its state and stop.

    On a deploy, Render keeps sending traffic to the old server until the new one is up, and sends the old one SIGTERM
    only after that, so its SIGTERM save lands after we restored and whatever changed since its last throttled save
    would be lost. Our own public URL still reaches the old server at this point (we aren't listening yet). No answer,
    or a 404 from a server without /_handover, just means there is nothing to take over."""
    if not (persist.DB and PUBLIC and HANDOVER_KEY): return
    req = urllib.request.Request(f"{PUBLIC}/_handover", b"{}", {"X-Switchboard-Handover": HANDOVER_KEY,
                                                               "Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=HANDOVER_TIMEOUT) as r: r.read()
        log(f"handover: the previous server saved its state ({time.time() - t0:.1f}s)")
    except urllib.error.HTTPError as e:
        log(f"handover: the previous server answered HTTP {e.code}; restoring the last saved state")
    except TimeoutError:   # it took the request but hasn't answered (one that can't be reached is a URLError)
        log(f"handover: the previous server is still saving after {time.time() - t0:.0f}s; not waiting longer, so a bot it "
            "hasn't saved yet is restored from its last saved state")
    except Exception as e:
        log(f"handover: no previous server ({type(e).__name__}); restoring the last saved state")


def hand_over():
    """The /_handover request: a newer server is starting. Save everything, then refuse work so it goes there."""
    if HANDED_OVER.is_set(): return
    HANDED_OVER.set()   # first: no new work starts while the save runs
    for t in list(BOTS.values()):   # WhatsApp: stop polling, so the new server's polls aren't ended with 409
        if isinstance(t, WhatsAppBot): t.stop()
    persist.hand_over()
    analytics.flush()


def _plugin_bots():
    """The running bots, for plugins: id, app, @username, agent and owner (never a token)."""
    out, reg = [], _registry()
    for bid, t in list(BOTS.items()):
        try: out.append({"id": bid, "app": t.APP, "username": t.username, "agent": AUTH.agent_of(bid), "owner": t.owner(),
                         "added": (reg.get(bid) or {}).get("added")})
        except Exception: pass
    return out


def _plugin_chat_info(bot_id, chat_id):
    """A user's or group's public name, as that bot sees it (Telegram getChat), for plugins: name, username, type.
    A bot sees only people who have opened it, so an owner who never did is asked of the manager bot instead (they
    started it to create the bot). Raises when neither can say, so a plugin keeps what it had."""
    t = BOTS.get(bot_id)
    if not t: raise KeyError(f"no bot {bot_id}")
    if t.APP != "telegram": return {"name": None, "username": None, "type": None}
    owner = str(chat_id) == str(t.owner() or "")
    try: c = t.R.messenger.call("getChat", chat_id=chat_id).get("result")
    except Exception:
        if not owner or not AUTH.mtoken: raise
        c = None
    if not isinstance(c, dict) and owner and AUTH.mtoken:
        c = AUTH._tg("getChat", chat_id=chat_id).get("result")
        if not isinstance(c, dict): raise LookupError(f"[{bot_id}] its owner is unknown to the bot and the manager bot")
    if not isinstance(c, dict): c = {}
    return {"name": " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x) or c.get("title") or None,
            "username": c.get("username"), "type": c.get("type")}


def _plugin_bot_groups(bot_id):
    """A bot's group settings, for plugins: its default mode (set in the owner's DM), and per group it's in, the
    group's own mode (None: the default) and the other bots seen there."""
    t = BOTS.get(bot_id)
    if not t: raise KeyError(f"no bot {bot_id}")
    a = t.R.access.load()
    return {"mode": a.get("mode") or "mention",
            "groups": {str(g): {"mode": v.get("mode"), "bots": v.get("bots") or [], "title": v.get("title")}
                       for g, v in (a.get("groups") or {}).items() if isinstance(v, dict)}}


def _plugin_fetch(bot_id, file_id):
    """A file's bytes through that bot (Telegram file_id or WhatsApp media id); the plugin never holds its token."""
    t = BOTS.get(bot_id)
    if not t: raise KeyError(f"no bot {bot_id}")
    path = t.R.messenger.fetch_by_id(file_id, "plugin")
    try:
        with open(path, "rb") as f: return f.read()
    finally:
        try: os.remove(path)
        except OSError: pass


def _plugin_profile(bot_id):
    """A bot's display name and profile picture (bytes), as its app shows them, for plugins. WhatsApp has no API for
    either: None, None."""
    t = BOTS.get(bot_id)
    if not t: raise KeyError(f"no bot {bot_id}")
    if t.APP != "telegram": return {"name": None, "photo": None}
    me = t.R.messenger.call("getMe").get("result") or {}
    name = " ".join(x for x in (me.get("first_name"), me.get("last_name")) if x) or None
    photo = None
    got = t.R.messenger.call("getUserProfilePhotos", user_id=bot_id, limit=1).get("result")
    sizes = (got.get("photos") or [[]])[0] if isinstance(got, dict) else []
    if sizes:
        size = next((s for s in sizes if (s.get("width") or 0) >= 160), sizes[-1])   # a small one is enough for an avatar
        photo = _plugin_fetch(bot_id, size["file_id"])
    return {"name": name, "photo": photo}


def boot():
    # CLOUD_PLUGINS: private modules a hosted deployment adds (server/hosted/plugins.py); unset, nothing loads
    plugins.load(os.environ.get("CLOUD_PLUGINS"), log, _plugin_bots, _plugin_fetch, _plugin_profile,
                 chat_info=_plugin_chat_info, bot_groups=_plugin_bot_groups)
    take_over()
    bring_back()


def _boot_bot(bot_id):
    """One bot at boot, with one token call: True when its owner deleted it in Telegram (boot forgets it), else it's
    started (its webhook up; the rest of its setup runs on after, see TelegramBot.start)."""
    token = None
    if not bot_id.startswith("wa"):
        try: token, deleted = AUTH.managed_token(bot_id)
        except Exception as e:
            if not _passing(e): raise
            _start_again(bot_id, lambda: _boot_bot_again(bot_id), e); return False   # one bot's, never the whole boot's
        if deleted: return True
    start_bot(bot_id, token)
    return False


def _boot_bot_again(bot_id):
    """_boot_bot, for a bot whose token couldn't be fetched at boot. Raises while it still can't be."""
    with _start_lock(bot_id):
        if bot_id in BOTS or bot_id not in _registry(): return   # started by a sign-in since, or forgotten
        token, deleted = AUTH.managed_token(bot_id)
        if not deleted: start_bot(bot_id, token); return
    forget_bot(bot_id)


# the sign-in page's script, styles, fonts and logos (/assets/)
STATIC = {f: open(os.path.join(STATIC_DIR, f), "rb").read() for f in os.listdir(STATIC_DIR) if f.endswith((".svg", ".woff2", ".js", ".css"))}


# ---------------------------------------------------------------- what the web server asks about accounts

class Accounts:
    """The hosted server's answers to what the web server doesn't know itself (server/ARCHITECTURE.md has the questions): many
    people, each with a sign-in per app, and several bots on it. h is the request being answered (WebHandler)."""

    def caller(self, door, headers):
        """Who calls at a door, "/mcp", "/grok-build" or "/muse": the sign-in behind the token (oauth.py grant), or None when it isn't one
        for that door. Asking changes nothing."""
        grant = AUTH.grant(headers.get("Authorization"))
        return grant if grant and grant["platform"] != "review" and (grant["platform"] == "muse") == (door == "/muse") else None

    def refuse(self, h, path, body):
        """Answers someone who isn't a caller: where to sign in, mostly."""
        auth, sign_in = h.headers.get("Authorization"), {"WWW-Authenticate": AUTH.www_authenticate(path if path in MCP_PATHS else "/mcp")}
        if path not in MCP_PATHS:
            AUTH.muse_refused(auth, path.split("/")[2])
            return h._send(401, b'{"error":"NEEDS_LOGIN"}', extra=sign_in)
        if h._is_list_token(): return h.list_only(body)
        grant = AUTH.grant(auth)
        if not grant: return h._send(401, b'{"error":"invalid_token"}', extra=sign_in)
        if grant["platform"] == "review": return DEMO.proxy(h, grant, body) if DEMO else h._send(403)
        return h._send(403, b'{"error":"a Muse sign-in works on /muse, not MCP"}')

    def which_bot(self, caller, name, args, session=None):
        """Which bot a call is for: (its id, None). Or (None, what answers instead): a text, or the account's own tools
        (Account, Picker). name: the tool, or the Muse's command. args: its arguments; `bot` is taken out, and a choice made in
        Telegram put in. session: the Mcp-Session-Id. Raises ValueError with what to tell a Muse that asked for a new bot."""
        platform = caller["platform"]
        if platform == "muse": return self._muse_bot(caller, name, args)
        if platform in ("claude", "grokbot", "grokbuild", "antigravity", "chatgpt") and name in bot_tools.ACCOUNT_TOOLS: return None, Account(caller)
        key, duet = (caller["id"], session or ""), str(args.get("agent") or "").lower() == "duet"
        setup = platform in SESSION_PLATFORMS and name == "router_setup"   # one session per bot, chosen with router_setup
        if setup and not args.get("request"):   # a choice made, not set up yet
            rid = AUTH.done_pick(caller["id"], bots.session_where(args.get("session_id"), duet))
            if rid: args["request"] = rid
        if setup and args.get("request"): return None, Picker(caller, key)   # waiting for the person's tap
        bid, said = bot_tools.resolve(caller, args, SESSIONS.get(key), BOTS, name)
        if not bid and not said and platform in ("grokbot", "grokbuild", "antigravity") and name == "prompt" and args.get("name") == "setup":
            bid = caller["bots"][-1]   # the setup steps pick the bot themselves: any bot's copy will do
        if setup and said in (None, "NO_BOT"):
            # The person chooses the bot in Telegram when there's a choice to make: several bots, none, or one that runs
            # in another session right now. Without Telegram (WhatsApp), the session asks them (take_over then counts).
            sid = (args.get("session_id") or "duet") if duet else args.get("session_id")
            t = BOTS.get(bid) if bid else None
            if not bid or (t and t.router_state(sid)[0] == "live"):
                chosen = bots.choose(AUTH, caller, dict(BOTS), sid, duet=duet)
                if chosen:   # the menu is in Telegram now: wait for the tap right here, and only show the link if it's slow
                    args["request"] = json.loads(chosen[7:])["request"]
                    return None, Picker(caller, key, chosen)
            if AUTH.tg_accounts(caller): args.pop("take_over", None)   # a move is chosen in Telegram, never by the agent
        if not bid and not said: said = "WHICH_BOT\n" + "\n".join(bots.lines(AUTH, caller, BOTS, args.get("session_id")))
        if key[1] and bid in BOTS:
            if len(SESSIONS) > 20000: SESSIONS.clear()   # only a hint (calls can name their bot): never let it grow
            SESSIONS[key] = bid
        return bid, said

    def _muse_bot(self, caller, cmd, args):
        """which_bot, for a Muse's command. `bots` and `new-bot` are the account's; any other is for the @bot it names, else the first."""
        if cmd not in ("bots", "new-bot"):
            if not args.get("bot"): return (caller["bots"] or [None])[0], None
            bid, said = bot_tools.resolve(caller, args, None, BOTS)
            if said: self._muse_log(caller, cmd, "NOT_CONNECTED, a bot this sign-in doesn't have")
            return bid, said
        request = [str(a) for a in args.get("args") or []][:1]
        try: said = bots.list_bots(AUTH, caller, dict(BOTS), agent="Muse") if cmd == "bots" else \
            bots.add_bot(AUTH, caller, dict(BOTS), lambda: None, request=request[0] if request else None)
        except ValueError as e: self._muse_log(caller, cmd, str(e)); raise
        line = said.split(" ", 1)[0]
        if cmd == "bots":
            ls = [json.loads(ln[4:]) for ln in said.splitlines() if ln.startswith("BOT ")]
            on = [b for b in ls if b["connected"]]
            line = f"{len(on)} connected, {sum(b['state'] == 'free' for b in on)} of them free; {len(ls) - len(on)} not connected"
        self._muse_log(caller, cmd, line)
        return None, said

    def _muse_log(self, caller, cmd, said):
        """A line for a command about the sign-in, not one bot (setup's first is `bots`), under the sign-in's first bot:
        how many bots it was told of, or the answer's keyword. Never its text: it holds links."""
        bid = (caller["bots"] or [None])[0]; t = BOTS.get(bid)
        if t: t.log(f"muse {cmd}: {said}")
        else: log(f"[{bid or 'no bot'}] muse {cmd}: {said}")

    def still_theirs(self, caller_id, bid):
        """Whether this caller may still use this bot. Asked before ChatGPT is sent anything about it."""
        return bid in AUTH.grant_bots(caller_id)

    def look_first(self, h, path, query, body=b""):
        """Whether this answered a GET or a POST before the web server looks at it: a newer server taking over, and the
        reviewer demo."""
        post = h.command == "POST"
        if post and path == "/_handover":
            key = h.headers.get("X-Switchboard-Handover", "")
            if HANDOVER_KEY and hmac.compare_digest(key, HANDOVER_KEY): hand_over(); h._json({"ok": True})
            else: h._send(404)
            return True
        if HANDED_OVER.is_set() and (post or path != "/healthz"):   # Telegram redelivers a non-2xx update later, by then to the new server
            h._send(503, b'{"error":"restarting"}', extra={"Retry-After": "5"}); return True
        if DEMO and post and path in ("/review", "/review/authorize", "/review/logout"):
            DEMO.post(h, AUTH, path, query, body); return True
        return bool(DEMO and not post and path in ("/review", "/test-setup.md", "/review/authorize", "/authorize")
                    and DEMO.get(h, path, query) is not False)

    def other_address(self, h, path, query, body=b""):
        """Whether this answered a GET or a POST to an address the web server doesn't have: the sign-in's, adding a bot, the
        manager bot's, the plugins', and the 404 page in a browser."""
        return (self._post(h, path, query, body) if h.command == "POST" else self._get(h, path, query)) is not False

    def _get(self, h, path, query):
        if path in ("/claude", "/duet"):   # the Switchboard Chat plugin in Claude's or Claude Duet's directory (the setup
            # links here, so the listing's address can change without changing the setup page). The listing connects to the
            # hosted server, so any other server (staging) shows how to add it as a custom connector instead.
            if PUBLIC == HOSTED:
                where = CLAUDE_LISTING if path == "/claude" else DUET_LISTING
                return h._send(302, b"", extra={"Location": where, "Cache-Control": "no-store"})
            url = html.escape(f"{PUBLIC}/mcp")
            return h._send(200, AUTH._page("Add Switchboard to Claude", (
                "<p class=\"lede\">In Claude, open <b>Settings → Connectors</b>, tap <b>Add custom connector</b>, name it "
                "<b>Switchboard</b>, and paste this URL:</p>"
                f"<div class=\"cmd\"><code>{url}</code><button class=\"btn\" type=\"button\" data-copy=\"{url}\">Copy</button></div>"
                "<p class=\"lede\">Then tap <b>Connect</b>, and pick Telegram or WhatsApp.</p>"
                "<script>document.querySelector('[data-copy]').onclick = e => navigator.clipboard.writeText(e.target.dataset.copy)"
                ".then(() => { e.target.textContent = 'Copied'; setTimeout(() => e.target.textContent = 'Copy', 1500); });</script>")),
                "text/html; charset=utf-8", {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})
        if path.startswith("/assets/") and path[8:] in STATIC:   # the sign-in page's script, styles, fonts and logos
            name = path[8:]
            ctype = {"woff2": "font/woff2", "svg": "image/svg+xml", "js": "text/javascript; charset=utf-8",
                     "css": "text/css; charset=utf-8"}[name.rsplit(".", 1)[1]]
            return h._send(200, STATIC[name], ctype, {"Cache-Control": "public, max-age=604800"})
        if path.startswith("/.well-known/oauth-protected-resource"): return h._json(AUTH.resource_metadata(path))
        if path.startswith("/.well-known/oauth-authorization-server"): return h._json(AUTH.server_metadata())
        if path == "/authorize":
            code, ctype, body = AUTH.authorize(query, h.headers.get("User-Agent"), h.headers.get("Cookie"))
            if ctype == "location": return h._send(302, b"", extra={"Location": body})
            return h._send(code, body, "text/html; charset=utf-8", {"Cache-Control": "no-store"})
        if path == "/authorize/poll": return h._json(AUTH.poll(query, analytics.client_ip(h.headers)), {"Cache-Control": "no-store"})
        if path == "/whatsapp" and ONBOARD:
            add = urllib.parse.parse_qs(query).get("add", [""])[0]
            req = AUTH.wa_add_open(add) if add else None
            return h._send(200, whatsapp_page(add=add if req else None, agent=req and req[0], host=req and req[1]),
                           "text/html; charset=utf-8", {"Cache-Control": "no-store"})
        if path == "/whatsapp/poll" and ONBOARD: return h._json(ONBOARD.poll(query), {"Cache-Control": "no-store"})
        if path == "/add":
            rid = urllib.parse.parse_qs(query).get("r", [""])[0]
            wa_page = urllib.parse.parse_qs(query).get("p", [""])[0]
            return h._send(200, add_page(rid, wa_page), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
        if path == "/add/poll":   # with p (the WhatsApp page that got a key here), also the tag of that agent's code
            qs = urllib.parse.parse_qs(query); rid, wp = qs.get("r", [""])[0], qs.get("p", [""])[0]
            st, tenant = AUTH.add_status(rid), (ONBOARD.sessions.get(wp) or {}).get("tenant") if ONBOARD and wp else None
            tag = AUTH.add_tag(rid, tenant) if tenant else None
            return h._json(dict(st, tag=tag) if tag else st, {"Cache-Control": "no-store"})
        if path == "/antigravity/signed-in":   # the code stays off the page that is shown
            where = "/antigravity/connected" if AUTH.hold_code(query) else "/antigravity/not-connected"
            return h._send(302, b"", extra={"Location": PUBLIC + where, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        if path == "/antigravity/connected":
            return h._send(200, AUTH._page("You're connected", '<p class="lede">Go back to Antigravity to finish the setup.</p>'), "text/html; charset=utf-8")
        if path == "/antigravity/not-connected":
            return h._send(400, OAuth.error_page("Can't sign in", "This sign-in isn't plugged in", "Ask your Antigravity chat for a new link."), "text/html; charset=utf-8")
        if self._plugin(h, path, query): return
        if "text/html" in (h.headers.get("Accept") or ""):   # a person in a browser: the website's 404, not a blank page
            return h._send(404, OAuth.error_page("Page not found", "Nothing is plugged in here",
                                                 'This page doesn\'t exist. Switchboard is at <a href="https://useswitchboard.chat">useswitchboard.chat</a>.',
                                                 digits=True), "text/html; charset=utf-8")
        return False

    def _post(self, h, path, query, body):
        if path == f"/tg-manager/{AUTH.mhook}":
            try: u = json.loads(body)
            except ValueError: return h._send(400)
            return h._send(AUTH.manager_update(h.headers, u), b"{}")
        if path == "/add/code":
            try: req = json.loads(body or b"{}")
            except ValueError: return h._send(400)
            if not isinstance(req, dict): req = {}
            st = AUTH.add_code(str(req.get("r") or ""), str(req.get("code") or ""))
            if st == "done": persist.save_now("cloud")
            return h._send(200, json.dumps({"status": st}).encode(), extra={"Cache-Control": "no-store"})
        if path == "/whatsapp/key" and ONBOARD:
            code, obj = ONBOARD.submit(body); return h._send(code, json.dumps(obj).encode(), extra={"Cache-Control": "no-store"})
        if path == "/authorize/event": return h._send(AUTH.page_event(body, h.headers.get("User-Agent")))
        if path == "/register":
            code, obj = AUTH.register(body); return h._send(code, json.dumps(obj).encode())
        if path == "/antigravity/code": return h._json(AUTH.held_code(body), {"Cache-Control": "no-store"})
        if path == "/token":
            code, obj = AUTH.token(body, h.headers.get("Content-Type"))
            if code == 200: persist.save_now("cloud")   # a new token must outlive a crash, not wait for the 10-min save
            return h._send(code, json.dumps(obj).encode(), extra={"Cache-Control": "no-store"})
        return self._plugin(h, path, query, body)

    def _plugin(self, h, path, query, body=b""):
        """A plugin's route (server/hosted/plugins.py), after all of the server's own. True when a plugin answered."""
        got = plugins.http(h.command, path, query, h.headers, body)
        if not got: return False
        code, hdrs, out = got
        ctype = hdrs.pop("Content-Type", "application/octet-stream")
        h._send(code, out, ctype, hdrs)
        return True

    def setup_words(self):
        """What the setup pages say about connecting, for their {{BLANKS}}."""
        return {"CONNECTOR": f"{PUBLIC}/mcp", "CLAUDE_ADD_LINK": f"{PUBLIC}/claude", "PROVIDER": muse_provider(PUBLIC, MUSE_PLAIN),
                "MANAGER": f"@{AUTH.manager_username}" if AUTH.manager_username else "the Switchboard manager bot"}

    def start_bots(self):
        """Starts every bot on the list, once the saved state is back (boot), and then what goes on while they run: saving,
        and forgetting deleted ones."""
        ids = set(_registry())
        ids |= {k[4:] for k in persist.keys("bot:")}
        for bid in sorted(ids): _register(bid)
        AUTH._migrate()   # sign-ins saved before grants
        AUTH.start()
        # CLOUD_FORGET=<id>,<id>: bots to delete at boot, e.g. bots of a former manager bot or a WhatsApp tenant whose
        # key was revoked. Done here, before anything runs, so no live server's save can bring them back.
        for bid in {b.strip() for b in os.environ.get("CLOUD_FORGET", "").split(",") if b.strip()}:
            ids.discard(bid); forget_bot(bid, "named in CLOUD_FORGET")
        # Telegram and the database for every bot, BOOT_THREADS at a time (_each): the old server is already handed over
        t0 = time.time()
        gone = [b for b, deleted in _each(_boot_bot, sorted(ids)).items() if deleted]
        for bid in gone: forget_bot(bid)
        log(f"started {len(ids) - len(gone)} bot(s) in {time.time() - t0:.1f}s")
        persist.start()
        threading.Thread(target=_gone_loop, daemon=True).start()

    def fit_out(self, t):
        """Gives a new bot what it needs from here, before it starts (server/bot.py says what each is)."""
        t.on_ready, t.on_agent, t.agent_fn = on_ready, _new_agent, lambda: AUTH.agent_of(t.id)
        if not isinstance(t, WhatsAppBot): t.creator_fn = lambda: AUTH.creator(t.id); return
        t.on_code, t.on_unlink = _wa_code, _wa_unlink
        t.on_code_check = lambda t, code: AUTH.check_code(code, t.id)
        t.on_owner = lambda t, sender: AUTH.wa_owner_known(t.id, sender)
        t.on_first_dm = lambda t: AUTH.step(t.id, "first message to the bot", t.id)


# This server's address if its Muse connection has the plain name, "switchboard-cloud", else "". Only the hosted one's does:
# every setup used that name before there were others (muse_provider).
MUSE_PLAIN = PUBLIC if PUBLIC == HOSTED else ""
hand_in(Accounts(), persist, MUSE_PLAIN)


class H(WebHandler):
    """The hosted server's requests."""
    def _is_list_token(self):
        auth = self.headers.get("Authorization") or ""
        return bool(LIST_TOKEN) and auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), LIST_TOKEN)

    def list_only(self, body):
        """The list-only token: initialize, ping and tools/list as Claude sees them; every other method is refused."""
        try: msg = json.loads(body or b"{}")
        except ValueError: return self._send(400)
        if isinstance(msg, list) or msg.get("id") is None: return self._send(202)
        method, mid, p = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if method == "initialize":
            pv = p.get("protocolVersion")
            return self._json({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": pv if pv in PROTOCOLS else PROTOCOLS[-1], "capabilities": {"tools": {}},
                "serverInfo": server_info(), "instructions": INSTRUCTIONS}},
                {"Mcp-Session-Id": secrets.token_hex(8)})
        if method == "ping": return self._json({"jsonrpc": "2.0", "id": mid, "result": {}})
        if method == "tools/list":
            t = _any_bot()
            if not t: return self._send(503, b'{"error":"no bot running"}')
            return self._json({"jsonrpc": "2.0", "id": mid, "result": {"tools": self.list_step(t.tools("claude"))}})
        return self._json({"jsonrpc": "2.0", "id": mid, "error": {"code": -32001, "message": "this token can only list tools"}})


# The two steps the hosted start hands in: every tool also takes an optional llm_model, and it's taken out of each call.
H.list_step, H.call_step = staticmethod(analytics.with_model_arg), staticmethod(analytics.take_model)

SESSIONS = {}   # (grant id, Mcp-Session-Id) -> the bot that MCP session used last: its calls without `bot` go there
SESSION_PLATFORMS = ("claude", "chatgpt")   # an agent session runs a bot and sets it up with router_setup


class Account:
    """The account-level tools (server/hosted/account/bots.py) behind tool_call: they need a grant, not a bot."""
    def __init__(self, grant): self.grant = grant

    def call_tool(self, name, args, ping, platform):
        args = dict(args or {})
        agent = bots.AGENT_OF_PLATFORM.get(platform)
        if name == "bots": return bots.list_bots(AUTH, self.grant, dict(BOTS), args.get("session_id"), agent=agent)
        out = bots.add_bot(AUTH, self.grant, dict(BOTS), ping, bot=args.get("bot"), request=args.get("request"),
                          agent=args.get("agent"))
        if out.startswith("ADDED"): persist.save_now("cloud")
        return out

    def tools(self, platform):
        return bot_tools.extra_tools(platform, None, self.grant.get("app"))
    def log(self, *a): log("[account]", *a)
    def describe(self, e): return str(e) if isinstance(e, ValueError) else type(e).__name__
    def redact(self, s): return s


class Picker(Account):
    """router_setup with a request: wait for the person's choice in Telegram, then set the chosen bot up here."""
    def __init__(self, grant, key, chosen=None): self.grant, self.key, self.chosen = grant, key, chosen

    def call_tool(self, name, args, ping, platform):
        args = dict(args or {})
        rid = args.pop("request")
        duet = str(args.get("agent") or "").lower() == "duet"
        sid = (args.get("session_id") or "duet") if duet else args.get("session_id")
        bid, early = bots.picked(AUTH, self.grant, lambda: dict(BOTS), ping, rid, sid)
        if early: return self.chosen if (self.chosen and early.startswith("WAITING")) else early
        persist.save_now("cloud")
        args.pop("bot", None); args["take_over"] = True   # the person chose it in Telegram
        if self.key[1]: SESSIONS[self.key] = bid
        out = BOTS[bid].call_tool("router_setup", args, ping, platform)
        AUTH.use_pick(rid)
        return out


# The Switchboard Chat plugin in the directories connects to the hosted server (HOSTED).
CLAUDE_LISTING = "https://claude.ai/plugins/id/plugin_01JfYinnPWbw9prdwU5R7qn9"   # the Switchboard Chat plugin in Claude
DUET_LISTING = "https://claude.ai/duet#directory/connectors/8f0d2b3f-6848-4e93-9aeb-b5735b3da7aa"   # ... in Claude Duet's directory


def main():
    """The hosted server's start."""
    if not PUBLIC: sys.exit("set CLOUD_PUBLIC_URL (and MANAGER_BOT_TOKEN, DATABASE_URL)")
    run(H, boot)
