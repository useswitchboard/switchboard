"""Product analytics for Switchboard Cloud: what happens, never what anyone wrote.

    POSTHOG_PROJECT_TOKEN=phc_…            (unset = off: nothing is sent)
    POSTHOG_HOST=https://eu.i.posthog.com  (the default)

Events go to PostHog's capture API in batches from one background thread, so a request never waits for them and a
PostHog outage never changes what a user or an agent gets. Stdlib only, like the rest.

What is sent, and only this:
* sb_onboard_step      a step of someone's onboarding (the manager bot's "onboard <user> [<bot>]: <step>" log lines),
                       as a fixed key such as "bot_created", plus the agent platform when the step names one.
* sb_bot_onboarded     a new bot started.
* sb_message           a message reached a bot: delivered to the agent, or skipped (a group message that didn't
                       address the bot). Chat type, whether the sender is the bot's owner, the agent platform.
* sb_ready_notice      whether the bot could tell its creator "I'm ready" (they may never have started it).
* sb_setup_fetched     someone, or their agent, read /setup.md: which AI assistant fetched it (from its User-Agent),
                       the User-Agent itself, the referring site's host and any utm_source on the link. Anonymous: a
                       fresh id each time and no person profile.
* sb_heard_from        how someone heard about Switchboard, their answer to the manager bot's one-time question.
* $mcp_initialize, $mcp_tool_call   PostHog MCP Analytics' events, in its documented shape: tool name, duration,
                       error type, client name and version. No arguments, no results, no error text, no intent.
                       Not for next_events, unless it failed: a router calls it all day long to wait for messages,
                       and its client often hangs up mid-wait, so the rest is only noise.

People are "tg:<Telegram user id>": the bot's owner for bot events, the person onboarding for steps. No names,
usernames, message text, chat titles or file contents are ever sent.
"""
import hashlib, json, os, queue, re, threading, time, urllib.parse, urllib.request
from datetime import datetime, timezone

TOKEN = os.environ.get("POSTHOG_PROJECT_TOKEN", "").strip()
HOST = os.environ.get("POSTHOG_HOST", "https://eu.i.posthog.com").strip().rstrip("/")
SERVER_NAME = "switchboard"
BATCH, EVERY = 50, 3.0     # send when this many are waiting, or this often
_q = queue.Queue(maxsize=10000)
_thread = [None]
_lock = threading.Lock()
sent = None                # tests: set to a list to keep a copy of every batch sent

# onboarding step texts (cloud/oauth.py step, cloud/bot.py _first_steps, cloud/app.py on_ready) -> a fixed key
_STEPS = (("bot created", "bot_created"), ("picked an existing bot", "picked_existing_bot"),
          ("confirmed the existing bot", "confirmed_existing_bot"), ("opened /mybots", "opened_mybots"),
          ("opened a sign-in link that already went through", "signin_link_reused"),
          ("opened an expired sign-in link", "signin_link_expired"), ("opened a sign-in", "signin_opened"),
          ("connected to ", "agent_connected"), ("started the manager bot", "manager_started"),
          ("agent signed in", "agent_signed_in"), ("first message to the bot", "first_dm"),
          ("added the bot to a group", "first_group"))
_PLATFORMS = {"claude": "claude", "claude duet": "duet", "duet": "duet", "grok bot": "grokbot", "grokbot": "grokbot",
              "muse": "muse", "whatsapp": "whatsapp"}


# AI assistants' fetchers, by the name in their User-Agent (most specific first) -> one key each
_FETCHERS = (("chatgpt-user", "chatgpt"), ("oai-searchbot", "chatgpt_search"), ("gptbot", "openai_crawler"),
             ("claude-user", "claude"), ("claude-searchbot", "claude_search"), ("claudebot", "anthropic_crawler"),
             ("claude-code", "claude"), ("perplexity-user", "perplexity"), ("perplexitybot", "perplexity_search"),
             ("meta-externalfetcher", "meta"), ("meta-externalagent", "meta_crawler"), ("mistralai-user", "mistral"),
             ("duckassistbot", "duckduckgo"), ("grok", "grok"))
HEARD = (("ai", "🤖 An AI assistant"), ("search", "🔎 A search engine"), ("github", "🐙 GitHub"),
         ("social", "💬 X, Reddit or a forum"), ("friend", "👋 A friend"), ("other", "Something else"))


def enabled():
    return bool(TOKEN)


def person(uid):
    return f"tg:{uid}" if uid not in (None, "") else None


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


def capture(event, distinct_id, props=None, person_profile=True, timestamp=None):
    """Queue one event. Never raises, never blocks."""
    if not TOKEN or not distinct_id: return
    try:
        p = dict(props or {})
        if not person_profile: p["$process_person_profile"] = False
        ev = {"event": event, "distinct_id": str(distinct_id), "properties": p,
              "timestamp": datetime.fromtimestamp(timestamp or time.time(), timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
        _q.put_nowait(ev)
        _start()
    except Exception:
        pass


def onboard_step(uid, what, bot=None):
    key, plat, extra = step_key(what)
    props = {"step": key, **extra}
    if plat: props["platform"] = plat
    if bot: props["bot_id"] = str(bot)
    capture("sb_onboard_step", person(uid), props)


def fetcher_of(ua):
    """A User-Agent -> which AI assistant's fetcher it is, "browser" for a person's browser, or "other"."""
    u = str(ua or "").lower()
    for name, key in _FETCHERS:
        if name in u: return key
    return "browser" if u.startswith("mozilla/") and "bot" not in u else "other"


def setup_fetched(headers, query=""):
    """Someone, or their agent, read /setup.md. No person: a fresh id each time."""
    ua, ref = headers.get("User-Agent"), headers.get("Referer")
    p = {"fetcher": fetcher_of(ua)}
    if ua: p["user_agent"] = _clip(ua)
    try:
        host = urllib.parse.urlsplit(ref).hostname if ref else None
        if host: p["referrer_host"] = _clip(host)
        src = urllib.parse.parse_qs(query or "").get("utm_source")
        if src: p["utm_source"] = _clip(src[0], 64)
    except Exception:
        pass
    capture("sb_setup_fetched", "setup_" + os.urandom(8).hex(), p, person_profile=False)


def heard_from(uid, answer):
    if answer in dict(HEARD): capture("sb_heard_from", person(uid), {"source": answer})


def session_id(mcp_session_header):
    """MCP Analytics' $session_id: "ses_" + a hash of the Mcp-Session-Id the client echoes, or a fresh one per request."""
    if mcp_session_header:
        return "ses_" + hashlib.sha256(mcp_session_header.encode()).hexdigest()[:32]
    return "ses_" + os.urandom(16).hex()


def _clip(v, n=256):
    return str(v)[:n] if v is not None else None


def mcp_props(session, platform, headers, version, client=None, protocol=None):
    p = {"$mcp_source": "posthog_mcp_analytics", "$session_id": session, "$mcp_server_name": SERVER_NAME,
         "$mcp_server_version": _clip(version), "sb_platform": platform}
    ua, vendor = headers.get("User-Agent"), headers.get("X-Anthropic-Client")
    if ua: p["$mcp_client_user_agent"] = _clip(ua)
    if vendor: p["$mcp_vendor_client"] = _clip(vendor)
    if client:
        if client.get("name"): p["$mcp_client_name"] = _clip(client["name"])
        if client.get("version"): p["$mcp_client_version"] = _clip(client["version"])
    if protocol: p["$mcp_protocol_version"] = _clip(protocol)
    return p


def tool_call(distinct_id, base_props, tool, description, started, error_type=None, bot=None):
    if tool == "next_events" and error_type != "internal": return   # the router's long poll: noise, unless it broke
    p = dict(base_props)
    p.update({"$mcp_tool_name": _clip(tool), "$mcp_resource_name": _clip(tool),
              "$mcp_is_error": bool(error_type), "$mcp_duration_ms": round((time.time() - started) * 1000)})
    if description: p["$mcp_tool_description"] = str(description)[:2048]
    if error_type: p["$mcp_error_type"] = error_type
    if bot: p["bot_id"] = str(bot)
    capture("$mcp_tool_call", distinct_id, p, timestamp=started)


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
