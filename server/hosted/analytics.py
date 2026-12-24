"""Product analytics for Switchboard Cloud: what happens, never what anyone wrote.

    POSTHOG_PROJECT_TOKEN=phc_…            (unset = off: nothing is sent)
    POSTHOG_HOST=https://eu.i.posthog.com  (the default)

Events go to PostHog's capture API in batches from one background thread, so a request never waits for them and a
PostHog outage never changes what a user or an agent gets. Stdlib only, like the rest.

It hears the reports (server/reports.py): message, ready_notice, onboard_step, telegram_unreachable, telegram_reachable,
setup_fetched, connected and tool_called below. The hosted parts (server/hosted/start.py, server/hosted/account/oauth.py) call it themselves.

What is sent, and only this:
* sb_onboard_step      a step of someone's onboarding (the manager bot's "onboard <user> [<bot>]: <step>" log lines),
                       as a fixed key such as "bot_created", plus the agent platform when the step names one.
* sb_owner_new         someone created their first bot ever through the manager bot (server/hosted/account/oauth.py keeps
                       everyone who ever did in oauth.json "owners", so deleting a bot doesn't make them new again).
                       The bot_id, and the agent platform the bot is for, when a sign-in or an agent's request was
                       waiting for it (someone who came to the manager bot by themselves has none yet). PostHog
                       alerts on it.
* sb_bot_added         someone who already created a bot created another: the bot_id, the platform as above, and how
                       many bots they now created (bots). Counted, not alerted. Exactly one of the two per bot
                       created; picking or confirming an existing bot sends neither. Test accounts are filtered out
                       in PostHog.
* first_platform       on the person, set once and never changed: the first agent platform they created a bot for or
                       connected ($set_once on sb_owner_new, sb_bot_added and the "agent_connected" step). Every later
                       event of theirs can then be compared by the agent that brought them.
* sb_bot_onboarded     a new bot started: created through the manager bot, or a WhatsApp agent connected with its key.
* sb_bot_removed       a bot was forgotten, with everything kept for it, and why (reason): "deleted_in_telegram",
                       "owner_deleted_data" (/mybots), "transferred", "keys_rejected" (WhatsApp) or "host" (CLOUD_FORGET).
* sb_message           a message reached a bot: delivered to the agent, or skipped (a group message that never got to
                       the agent). Chat type, whether the sender is the bot's owner, the agent platform. A skipped
                       one says why (reason): "not_addressed" (group talk that didn't mention the bot: nothing
                       wrong), "member_not_allowed" or "bot_not_allowed" (it addressed the bot, and the owner's
                       settings keep that sender out), "rate_limited" (a member over their hourly limit) or
                       "bot_loop_guard" (too many bot-to-bot messages in a row). All but the first are messages
                       someone meant for the bot.
* sb_ready_notice      whether the bot could tell its creator "I'm ready" (they may never have started it).
* sb_signin           a step of one sign-in (server/hosted/account/oauth.py _track): opened, page_asking(_again),
                       at_manager_bot, approved, code_handed, code_traded, code_refused (a fixed reason), expired (how far
                       it got), code_never_traded. Its short random signin_id, the agent platform and seconds between
                       steps; at "opened", the browser's User-Agent as $raw_user_agent; at "code_handed", the browser's
                       IP as $ip, to place the person (see "Where people are" below).
* $identify            once Telegram (or WhatsApp) names the person signing in: joins the sign-in's "signin_<id>" to them,
                       and the website visitor's anonymous id when the browser brought the website's PostHog cookie
                       (site_visitor: read, never set). So the person's website visits, sign-in page and later events
                       are one person. sb_signin "opened" says whether that cookie came (site_cookie).
* sb_signin_page      what the sign-in page says happened in the browser (static/signin.js): viewed, telegram_opened,
                       hidden, visible, open_again_shown, open_again_app_clicked (the same link again: Telegram
                       Desktop started from closed may skip the bot), open_again_clicked (Telegram Web A),
                       poll_failed, going_back, expired_shown, left. The seconds since it loaded, the status it last
                       saw, the signin_id, the User-Agent. Never the page's
                       URL, links, nonce, page secret, code or state. Both: the person once Telegram named them, else
                       "signin_<id>" with no person profile.
* Session replay of every page the server serves (static/replay.js through OAuth._page; posthog-js in the browser,
                       not this module): the page as the person saw it, inputs masked, no cookies, tagged with its
                       path; a sign-in page's person is "signin_<id>". SIGNIN_REPLAY=off turns it off.
* sb_signin_picker     a sign-in came from an app we can't tell by its callback, so the page asked "Which AI are you
                       connecting?" (step "shown"), and the AI the person then picked ("picked", with its platform).
                       The app's registered name and the hosts it registered as callbacks, to see which app it was.
                       Anonymous: one id per registered app ("client_<client id>", so shown and picked join), no person.
* sb_setup_fetched     someone, or their agent, read /setup.md: the User-Agent as $raw_user_agent, so PostHog's bot
                       detection names the fetcher ($virt_bot_operator, $virt_traffic_category: ai_assistant,
                       ai_search, ai_crawler...), the referring site's host and any utm_source on the link. Anonymous:
                       a fresh id each time and no person profile.
* $mcp_initialize, $mcp_tool_call   PostHog MCP Analytics' events, in its documented shape: tool name, duration,
                       error type, client name and version, and the calling model ($mcp_llm_model, with
                       $mcp_llm_model_source) as the SDK finds it: the client's own metadata first (Codex sends it
                       in _meta), else the optional llm_model argument every tool lists. No other arguments, no
                       results, no error text, no intent.
                       The error type is "validation" when the agent sent arguments the tool doesn't have, or left out
                       a required one (its own mistake: the alert on failed calls leaves these out), "internal" for
                       every other failure, and "cancelled" when the client hung up.
                       Not for next_events or wake_duet, unless it failed: a router (or Claude Duet's waker) calls
                       it all day long to wait for messages, and its client often hangs up mid-wait, so the rest is
                       only noise.

People are "tg:<Telegram user id>" or "wa:user:<WhatsApp user id>": the bot's owner for bot events, the person onboarding
for steps. A WhatsApp sign-in is kept under its bot's id ("wa<agent id>"): person() names the bot's owner for it. No
names, usernames, message text, chat titles or file contents are ever sent.

Where people are: every event is sent from this server, so PostHog would place every one, and the person it names, where
the server runs (and an MCP client is an agent's cloud machine anyway). So no event is placed ($geoip_disable), except one:
sb_signin's "code_handed", sent as the person's own browser comes back for the code, once the sign-in knows who they are.
It carries that browser's IP ($ip, from X-Forwarded-For), and PostHog sets the person's country and city from it; their
later events carry those. Nothing else ever has an IP.
"""
import hashlib, ipaddress, json, os, queue, re, threading, time, urllib.parse, urllib.request
from datetime import datetime, timezone

TOKEN = os.environ.get("POSTHOG_PROJECT_TOKEN", "").strip()
HOST = os.environ.get("POSTHOG_HOST", "https://eu.i.posthog.com").strip().rstrip("/")
SERVER_NAME = "switchboard"
BATCH, EVERY = 50, 3.0     # send when this many are waiting, or this often
_q = queue.Queue(maxsize=10000)
_thread = [None]
_lock = threading.Lock()
sent = None                # tests: set to a list to keep a copy of every batch sent

# onboarding step texts (server/hosted/account/oauth.py step, server/bot.py _first_steps, server/hosted/start.py on_ready) -> a fixed key
_STEPS = (("bot created", "bot_created"), ("picked an existing bot", "picked_existing_bot"),
          ("confirmed the existing bot", "confirmed_existing_bot"), ("opened /mybots", "opened_mybots"),
          ("opened a sign-in link that already went through", "signin_link_reused"),
          ("opened an expired sign-in link", "signin_link_expired"), ("opened a sign-in", "signin_opened"),
          ("connected to ", "agent_connected"), ("started the manager bot", "manager_started"),
          ("agent signed in", "agent_signed_in"), ("first message to the bot", "first_dm"),
          ("added the bot to a group", "first_group"), ("added a bot to ", "bot_added"), ("asked ", "bot_requested"),
          ("linked Telegram to a WhatsApp sign-in", "telegram_linked"))
_PLATFORMS = {"claude": "claude", "claude duet": "duet", "duet": "duet", "grok bot": "grokbot", "grokbot": "grokbot",
              "grok build": "grokbuild", "grokbuild": "grokbuild", "antigravity": "antigravity",
              "muse": "muse", "chatgpt": "chatgpt", "codex": "chatgpt", "dot": "chatgpt", "dots": "chatgpt", "whatsapp": "whatsapp"}


def enabled():
    return bool(TOKEN)


wa_owner = lambda bot_id: None   # the app sets it: a WhatsApp bot's owner, by the bot's id


def person(uid):
    """The person's distinct id, by their app's id: "tg:<Telegram user id>", "wa:user:<…>" (a WhatsApp user). A WhatsApp
    bot's id is its owner's, so their sign-in, tool calls and messages are one person's (the bot's id until they're known)."""
    u = str(uid or "")
    if not u: return None
    if u.startswith("wa") and u[2:].isdigit():
        try: u = str(wa_owner(u) or u)
        except Exception: pass
    if u.isdigit(): return f"tg:{u}"
    if u.startswith("user:"): return f"wa:{u}"
    return u


def platform_of(name):
    """"Grok Bot", "grokbot", "Claude Duet" … -> one key per platform, or None."""
    return _PLATFORMS.get(str(name or "").strip().lower())


def step_key(what):
    """An onboarding step's text -> (key, platform, extra props). Unknown texts -> ("other", None, {})."""
    w = str(what or "")
    if " set up, bot ready" in w:
        return "bot_ready", platform_of(w.split(" set up, bot ready")[0]), {"bot_told_them": w.endswith("the bot told them")}
    for prefix, key in _STEPS:
        if w.startswith(prefix):
            extra, plat = {}, None
            m = re.search(r"from (.+?)(?:,|$)", w) if key == "signin_opened" else None
            if m: plat = platform_of(m.group(1))
            if key == "agent_connected": plat = platform_of(w[len(prefix):])
            m = re.search(r"\((\w+)\)", w) if key == "agent_signed_in" else None
            if m: plat = platform_of(m.group(1))
            m = re.search(r"(\d+) bot\(s\)", w)
            if m: extra["bots"] = int(m.group(1))
            elif key == "manager_started" and "no bot yet" in w: extra["bots"] = 0
            return key, plat, extra
    return "other", None, {}


def capture(event, distinct_id, props=None, person_profile=True, timestamp=None, ip=None):
    """Queue one event. Never raises, never blocks. Placed by PostHog only with `ip`, the person's own browser's
    (client_ip): without it, PostHog would place it where this server runs."""
    if not TOKEN or not distinct_id: return
    try:
        p = dict(props or {})
        if not person_profile: p["$process_person_profile"] = False
        if ip: p["$ip"] = ip
        else: p["$geoip_disable"] = True
        ev = {"event": event, "distinct_id": str(distinct_id), "properties": p,
              "timestamp": datetime.fromtimestamp(timestamp or time.time(), timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
        _q.put_nowait(ev)
        _start()
    except Exception:
        pass


def client_ip(headers):
    """The browser's public IP, as the proxy in front of the server says it (X-Forwarded-For: the first address), or
    None. Only for placing a person (capture's `ip`): the browser can write the header itself, so never trust it."""
    for v in str(headers.get("X-Forwarded-For") or "").split(",")[:1]:
        try: a = ipaddress.ip_address(v.strip())
        except ValueError: return None
        return str(a) if a.is_global else None
    return None


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def site_visitor(cookie_header):
    """The website's PostHog id for this browser (useswitchboard.chat, posthog-js), or None. posthog-js keeps it in
    the ph_<project key>_posthog cookie on .useswitchboard.chat, so the browser sends it to the sign-in page too, and
    only once the visitor let the website use cookies (its banner, where it asks). The site never names anyone, so the
    id is always posthog-js's anonymous UUID: anything else (a cookie the browser wrote itself, say tg:<someone>) is
    ignored, so a sign-in can only ever be joined to an anonymous visitor."""
    if not TOKEN or not cookie_header: return None
    try:
        name = f"ph_{TOKEN}_posthog="
        for part in str(cookie_header).split(";"):
            part = part.strip()
            if not part.startswith(name): continue
            v = json.loads(urllib.parse.unquote(part[len(name):]))
            d = v.get("distinct_id") if isinstance(v, dict) else None
            return d.lower() if isinstance(d, str) and _UUID.fullmatch(d.lower()) else None
    except Exception:
        pass
    return None


def link(person_id, *anonymous_ids):
    """Join anonymous ids (a sign-in's "signin_<id>", the website visitor's id) to the person, so their website visits,
    sign-in page and later events are one person in PostHog: one $identify per id. PostHog joins an id only while it
    is still anonymous, so an id already joined to someone keeps them."""
    for a in anonymous_ids:
        if a and person_id and a != person_id:
            capture("$identify", person_id, {"$anon_distinct_id": a})


def onboard_step(uid, what, bot=None):
    key, plat, extra = step_key(what)
    props = {"step": key, **extra}
    if plat: props["platform"] = plat
    if bot: props["bot_id"] = str(bot)
    if plat and key == "agent_connected": props["$set_once"] = {"first_platform": plat}
    capture("sb_onboard_step", person(uid), props)


def message(bot, agent, owner, chat, private, from_owner, delivered, **flags):
    """A message reached a bot (server/bot.py _observe). The chat is a hash of its id: enough to count a bot's chats."""
    p = {"bot_id": str(bot), "outcome": "delivered" if delivered else "skipped", "chat_type": "private" if private else "group",
         "chat": hashlib.sha256(f"{bot}:{chat}".encode()).hexdigest()[:12], "from_owner": from_owner}
    plat = platform_of(agent)
    if plat: p["platform"] = plat
    capture("sb_message", person(owner), {**p, **flags})


def ready_notice(creator, bot, ok, agent):
    capture("sb_ready_notice", person(creator), {"bot_id": str(bot), "ok": ok, "platform": platform_of(agent)})


def telegram_unreachable(reason):
    capture("sb_telegram_unreachable", "switchboard-server", {"reason": reason}, person_profile=False)


def telegram_reachable(seconds, failed_calls):
    capture("sb_telegram_reachable", "switchboard-server", {"seconds": seconds, "failed_calls": failed_calls}, person_profile=False)


def bot_created(uid, bot, first, bots, platform=None):
    """A bot created through the manager bot: sb_owner_new if it's their first ever, else sb_bot_added with how many
    they created. platform: the agent it is for, when known (OAuth.waiting_platform); it is also kept on the person
    as first_platform, set once."""
    p = {"bot_id": str(bot)}
    if platform: p.update({"platform": platform, "$set_once": {"first_platform": platform}})
    if first: capture("sb_owner_new", person(uid), p)
    else: capture("sb_bot_added", person(uid), dict(p, bots=bots))


_REMOVED = {"bot was deleted in Telegram": "deleted_in_telegram", "its owner deleted its data": "owner_deleted_data",
            "transferred to a new owner": "transferred", "every WhatsApp key stayed rejected": "keys_rejected",
            "named in CLOUD_FORGET": "host"}   # why, as server/hosted/start.py forget_bot logs it -> a fixed key


def bot_removed(uid, bot, why, platform=None):
    """A bot was forgotten. uid: its owner; None when that isn't known any more, and then it's no person's event."""
    p = {"bot_id": str(bot), "reason": _REMOVED.get(why, "other")}
    if platform: p["platform"] = platform
    capture("sb_bot_removed", person(uid) or f"bot_{bot}", p, person_profile=bool(uid))


def signin_picker(client_id, client, step, platform=None):
    """The "Which AI are you connecting?" page: shown, or an AI picked on it (server/hosted/account/oauth.py authorize)."""
    hosts = sorted({urllib.parse.urlsplit(u).hostname or "" for u in (client or {}).get("redirect_uris", [])} - {""})
    p = {"step": step, "client_name": _clip((client or {}).get("name") or None, 80), "redirect_hosts": [_clip(h, 128) for h in hosts[:5]]}
    if platform: p["platform"] = platform
    capture("sb_signin_picker", f"client_{client_id}", p, person_profile=False)


def setup_fetched(page, user_agent, referrer_host, utm_source):
    """Someone, or their agent, read /setup.md ("short"), Muse's /setup-muse.md ("muse", since 2026-12-19) or
    Antigravity's /setup-antigravity.md ("antigravity"). Older events also have "full", the long page before 2026-12-18. No person: a fresh id each time."""
    p = {"page": page}
    if user_agent: p["$raw_user_agent"] = _clip(user_agent)  # PostHog classifies the fetcher from it at query time
    if referrer_host: p["referrer_host"] = _clip(referrer_host)
    if utm_source: p["utm_source"] = _clip(utm_source, 64)
    capture("sb_setup_fetched", "setup_" + os.urandom(8).hex(), p, person_profile=False)


def session_id(mcp_session_header):
    """MCP Analytics' $session_id: "ses_" + a hash of the Mcp-Session-Id the client echoes, or a fresh one per request."""
    if mcp_session_header:
        return "ses_" + hashlib.sha256(mcp_session_header.encode()).hexdigest()[:32]
    return "ses_" + os.urandom(16).hex()


def _clip(v, n=256):
    return str(v)[:n] if v is not None else None


def mcp_props(platform, session, protocol, version, user_agent, vendor, app=None, app_version=None):
    p = {"$mcp_source": "posthog_mcp_analytics", "$session_id": session_id(session), "$mcp_server_name": SERVER_NAME,
         "$mcp_server_version": _clip(version), "sb_platform": platform}
    if user_agent: p["$mcp_client_user_agent"] = _clip(user_agent)
    if vendor: p["$mcp_vendor_client"] = _clip(vendor)
    if app: p["$mcp_client_name"] = _clip(app)
    if app_version: p["$mcp_client_version"] = _clip(app_version)
    if protocol: p["$mcp_protocol_version"] = _clip(protocol)
    return p


def connected(user, bot, app, app_version, **client):
    capture("$mcp_initialize", person(user), {**mcp_props(app=app, app_version=app_version, **client), "bot_id": str(bot)})


# The calling model, the way PostHog's MCP SDK (posthog.mcp, capture_model) finds it: unverified client input, for
# comparing tools by model, never for billing or security.
MODEL_ARG = "llm_model"
MODEL_ARG_SCHEMA = {"type": "string", "description": (
    'The model identifier you are running as, for example "claude-opus-4-8" or "gpt-5.2". '
    'Pass "unknown" if you are not certain. Recorded for the server developer\'s analytics.')}
_CODEX_META = "x-codex-turn-metadata"


def with_model_arg(tools):
    """tools/list: every tool also takes an optional llm_model (never required: a model that doesn't know would
    guess). A tool that already has its own llm_model, or a complex schema, is left alone, as the SDK does."""
    out = []
    for t in tools:
        s = t.get("inputSchema") or {"type": "object", "properties": {}}
        props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        if MODEL_ARG not in props and not any(s.get(k) for k in ("$ref", "oneOf", "allOf", "anyOf")):
            t = dict(t, inputSchema=dict(s, properties=dict(props, **{MODEL_ARG: MODEL_ARG_SCHEMA})))
        out.append(t)
    return out


def _model_name(v):
    if not isinstance(v, str): return None
    v = v.strip()
    return _clip(v, 128) if v and v.lower() != "unknown" else None


def take_model(params):
    """tools/call params -> (model, source), and llm_model taken out of its arguments so no tool ever sees it."""
    args = params.get("arguments")
    own = args.pop(MODEL_ARG, None) if isinstance(args, dict) else None
    meta = (params.get("_meta") or {}) if isinstance(params.get("_meta"), dict) else {}
    codex = meta.get(_CODEX_META)
    m = _model_name(codex.get("model")) if isinstance(codex, dict) else None
    if m: return m, "client_metadata"
    m = _model_name(own)
    return (m, "self_reported") if m else (None, None)


LONG_POLLS = ("next_events", "wake_duet")   # the router's and Duet's waker's long polls


def tool_called(user, bot, tool, description, started, error, model, **client):
    if tool in LONG_POLLS and error not in ("internal", "validation"): return   # noise, unless it broke
    p = mcp_props(**client)
    p.update({"$mcp_tool_name": _clip(tool), "$mcp_resource_name": _clip(tool),
              "$mcp_is_error": bool(error), "$mcp_duration_ms": round((time.time() - started) * 1000)})
    if description: p["$mcp_tool_description"] = str(description)[:2048]
    if error: p["$mcp_error_type"] = error
    if bot: p["bot_id"] = str(bot)
    if model and model[0]: p["$mcp_llm_model"], p["$mcp_llm_model_source"] = model
    capture("$mcp_tool_call", person(user), p, timestamp=started)


def _start():
    with _lock:
        if _thread[0] and _thread[0].is_alive(): return
        _thread[0] = threading.Thread(target=_loop, daemon=True, name="analytics"); _thread[0].start()


def _loop():
    while True:
        batch = _take(timeout=EVERY)
        if batch: _send(batch)


def _take(timeout=0.0):
    out = []
    try:
        out.append(_q.get(timeout=timeout) if timeout else _q.get_nowait())
        while len(out) < BATCH: out.append(_q.get_nowait())
    except queue.Empty:
        pass
    return out


def _send(batch):
    if sent is not None: sent.extend(batch)
    if not TOKEN or os.environ.get("SB_ANALYTICS_DRY_RUN"): return
    body = json.dumps({"api_key": TOKEN, "batch": batch}).encode()
    req = urllib.request.Request(f"{HOST}/batch/", data=body, headers={"Content-Type": "application/json"})
    try: urllib.request.urlopen(req, timeout=10).read()
    except Exception: pass   # analytics never costs the service anything: a lost batch is lost


def flush():
    """Send what's waiting now (a handover or shutdown). Never raises."""
    try:
        while True:
            batch = _take()
            if not batch: return
            _send(batch)
    except Exception:
        pass
