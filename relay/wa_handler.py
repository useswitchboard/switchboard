"""WhatsApp in: one long-poll loop per agent key (GET /updates), and each message turned into the same events
the Telegram handler emits, so every platform (Claude, GrokBot, Muse) works unchanged.

Event fields on WhatsApp: chat_id = the agent's numeric id, from = the person's profile name, text, message_id =
the wamid, messenger = "whatsapp". Media: image_file_id (photos, stickers) or file_id + file_name + file_type +
file_size (everything else; a voice note also has voice: true), downloaded with fetch_image / fetch_file.
reply_to = the quoted message's text when the person replied to one. There are no groups, topics or smart mode.
"""
import sys, time, traceback

from . import access, state, whatsapp as W
from .config import TIME_SCALE, redact
from .events import DeliveryError, emit

POLL_TIMEOUT, POLL_LIMIT = 25, 50   # "GET /agent/v1/updates": timeout 0-25 s, limit <= 100
SEEN_MAX = 500

HELP_TEXT = """*Hi! I'm an AI agent on WhatsApp.*

Send me anything: text, photos, files or voice notes. When I offer choices, answer with the number.

*Commands*
- /new: fresh conversation (new session)
- /stop: stop the current task
- /status: what my sessions are doing
- /newavatar: a profile picture you can set for me
- /help: this message"""

GROUP_ONLY = ("/mode", "/groupphoto", "/groupdesc", "/refreshgroup", "/send")


def _log(*a):
    print("[whatsapp]", *(redact(x) for x in a), file=sys.stderr, flush=True)


def say(agent, text):
    """The relay's own replies (commands, notices)."""
    return W.send(agent, text, claim_pending=False)


# ---------------------------------------------------------------- per-key state

def key_state(kid):
    return state.read_json(W.KEYS, {}).get(kid) or {}


def set_key_state(kid, **kw):
    with state.editing(W.KEYS) as k:
        e = k.setdefault(kid, {})
        for a, b in kw.items():
            if b is None: e.pop(a, None)
            else: e[a] = b


def _seen(agent, wamid):
    """True if this message was handled before (polls don't consume entries, so a retried batch repeats them)."""
    s = W._read("seen", agent, [])
    if wamid in s: return True
    W._write("seen", agent, (s + [wamid])[-SEEN_MAX:])
    return False


# ---------------------------------------------------------------- one update

def _media_fields(msg):
    """Event fields for a message's media, and the text to show without a caption."""
    t = msg.get("type"); m = msg.get(t) if isinstance(msg.get(t), dict) else {}
    if t in ("image", "sticker"):
        return {"image_file_id": m.get("id")}, "[sticker]" if t == "sticker" else "[image]"
    if t in ("audio", "video", "document"):
        mime = str(m.get("mime_type") or "")
        voice = t == "audio" and m.get("voice") is True
        ext = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac", "audio/amr": ".amr",
               "video/mp4": ".mp4", "video/3gpp": ".3gp"}.get(mime.split(";")[0].strip(), "")
        name = m.get("filename") or ("voice-note" + (ext or ".ogg") if voice else f"{t}{ext}")
        d = {"file_id": m.get("id"), "file_name": str(name), "file_type": mime}
        if voice: d["voice"] = True
        return {k: v for k, v in d.items() if v not in (None, "")}, "[voice note]" if voice else f"[file: {name}]"
    return {}, ""


def handle_change(kid, agent, value):
    """One entry's change from GET /updates: contacts (names), messages, and statuses (ignored)."""
    agent = str(agent)
    names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts") or [] if c.get("wa_id")}
    since = key_state(kid).get("since") or 0
    for msg in value.get("messages") or []:
        wamid, frm = msg.get("id"), msg.get("from")
        if not wamid or not frm or _seen(agent, wamid): continue
        try: ts = float(msg.get("timestamp") or 0)
        except ValueError: ts = 0
        W.note_agent(agent, kid, to=frm, name=names.get(frm), last_in=wamid)
        if ts and ts < since: continue   # sent before this key was added: not answered
        handle_message(agent, msg, names.get(frm) or W.agent_info(agent).get("name") or "")


def _owner(agent, frm, name):
    """The first message ever makes its sender the owner (only an agent's creator can write to it)."""
    a = access.load()
    if a.get("owner"): return False
    a["allowFrom"] = [frm]; a["owner"] = frm; a["owner_chat"] = agent; a["dmPolicy"] = "allowlist"; a.setdefault("pending", {}); access.save(a)
    say(agent, f"👋 Hi {name or 'there'}! I'm connected. Send me anything to get started, or /help.")
    emit({"owner_claimed": frm, "chat_id": int(agent), "from": name, "messenger": "whatsapp"}, {})
    return True


def command(agent, msg, text, name):
    """Commands typed as text. Returns True if handled."""
    cmd = text.split()[0].lower() if text.startswith("/") else ""
    if not cmd: return False
    W.mark_read(agent, msg["id"])
    if cmd in ("/help", "/start"):
        say(agent, HELP_TEXT); return True
    if cmd in GROUP_ONLY:
        say(agent, f"{cmd} isn't available on WhatsApp: agents here have no groups."); return True
    if cmd in ("/new", "/stop", "/status"):
        ev = {"command": cmd[1:], "chat_id": int(agent), "from": name, "messenger": "whatsapp"}
        if cmd in ("/new", "/stop"): W.clear_activity(agent)
        if cmd == "/stop": W.mark_stopped(agent)
        handled = emit(ev, msg) is True
        if cmd == "/status" and handled: return True
        say(agent, {"/new": "🆕 Starting a fresh session for this chat…", "/status": "📊 Checking sessions…",
                    "/stop": "⏹ Stopped."}[cmd])
        return True
    if cmd == "/newavatar":
        from . import avatar, identity   # no API sets an agent's picture: send it, the person sets it themselves
        try:
            own = identity.own_avatar()
            data = (avatar.fit_to_circle(open(own, "rb").read()) or open(own, "rb").read()) if own else \
                avatar.avatar_for(identity.platform(), seed=str(time.time()))
        except Exception: data = None
        if data:
            W.send_media(agent, "avatar.png", data, caption="🎲 A profile picture for me: save it, then set it in this chat's info.")
        else:
            say(agent, "There's no generated picture for this agent: set any picture you like in this chat's info.")
        return True
    if cmd == "/settings":
        say(agent, "Only you can talk to me here: WhatsApp agents only talk to the person who created them."); return True
    return False


# A host embedding the relay (Switchboard Cloud) may look at each message first: INTERCEPT(agent, msg, name) returns
# True when it handled the message itself (a sign-in code, or "not set up yet"), and the relay then does nothing more.
INTERCEPT = None


def handle_message(agent, msg, name):
    frm, t = msg["from"], msg.get("type")
    if INTERCEPT and INTERCEPT(agent, msg, name): return
    if _owner(agent, frm, name): return
    if t == "reaction":
        r = msg.get("reaction") or {}
        if r.get("emoji") and r.get("message_id") == W.agent_info(agent).get("last_out"):
            text, extra = f"[reaction] {r['emoji']}", {}
        else: return
    else:
        extra, placeholder = _media_fields(msg)
        body = (msg.get("text") or {}).get("body") if t == "text" else (msg.get(t) or {}).get("caption")
        text = (body or "").strip() or placeholder or "[non-text message]"
        if t == "text" and command(agent, msg, text, name): return
    W.remember_text(agent, msg["id"], text)
    choice = W.take_choice(agent, text) if t == "text" else None
    d = {"chat_id": int(agent), "from": name, "text": text, "message_id": msg["id"], "messenger": "whatsapp", **extra}
    if choice:
        opt, approval = choice
        d["text"] = ("[approval] " if approval else "[button] ") + opt
        if approval: d["by_owner"] = True
    ctx = msg.get("context") or {}
    if ctx.get("id"):
        d["reply_to"] = (W.text_of(agent, ctx["id"]) or "[an earlier message]")[:500]
    if t == "reaction":   # usually needs no answer (the worker SKIPs it): blue ticks, but no typing and no pending request
        W.mark_read(agent, msg["id"])
    else:
        W.queue_quote(agent, None, msg["id"])
        W.mark_typing(agent, message_id=msg["id"])
    emit(d, msg)


# ---------------------------------------------------------------- polling

def poll_once(key, kid, offset):
    """One GET /updates. Returns (entries, next_offset); ([], offset) on 204."""
    W.LIMIT.wait(f"{kid}:updates_floor")   # never more than 12 polls a minute from here (15 allowed)
    st, js = W.request(key, "GET", "/updates", query={"offset": offset, "limit": POLL_LIMIT, "timeout": POLL_TIMEOUT},
                       timeout=POLL_TIMEOUT + 30)
    if st == 204 or not js: return [], offset
    return js.get("entry") or [], js.get("next_offset", offset)


def process(kid, entries):
    for e in entries:
        agent = str(e.get("id") or "")
        if not agent: continue
        if key_state(kid).get("agent") != agent: set_key_state(kid, agent=agent)
        for ch in e.get("changes") or []:
            if ch.get("field") == "messages": handle_change(kid, agent, ch.get("value") or {})


def loop(key, n, status, stop=None, accepted=None):
    """Poll one agent key until it's rejected, another poller keeps taking it, or stop() says so.
    accepted(), if given, is called once, at the first poll WhatsApp answers."""
    kid = W.key_id(key)
    ks = key_state(kid)
    if not ks.get("since"): set_key_state(kid, since=int(time.time()), invalid=None)
    elif ks.get("invalid"): set_key_state(kid, invalid=None)   # restarted: try the key again
    # First start: offset=0 replays what's retained, and messages older than `since` are skipped; an offset-less
    # loop could miss messages written between one poll's answer and the next ("Starting a new agent").
    offset = key_state(kid).get("offset") or 0
    label = f"WhatsApp agent key #{n}"
    err_since, reported, conflicts = None, False, 0
    while not (stop and stop()):
        try:
            entries, nxt = poll_once(key, kid, offset)
        except W.WAError as e:
            if e.status == 409:
                conflicts += 1
                if conflicts >= 3:
                    status(f"{label}: another poller uses this key (409). Polling it stopped; stop the other poller, then start this one again.")
                    return "conflict"
                time.sleep(30 * TIME_SCALE); continue
            if e.status == 401 or (e.status == 400 and e.code in (100, 190)):
                set_key_state(kid, invalid=f"{e.status} {e.code}: {e.message}"[:200])
                status(f"{label} was rejected ({e.status}): it was rotated or revoked in WhatsApp. "
                       "Copy the agent's new key (Chat info → API key) into WHATSAPP_AGENT_KEYS and start again.")
                return "invalid"
            err = e
        except Exception as e:   # network
            err = e
        else:
            if reported: status(f"{label}: receiving messages again")
            if accepted: accepted(); accepted = None
            err_since, reported, conflicts = None, False, 0
            try: process(kid, entries)
            except DeliveryError as e:   # keep the offset: the batch is fetched again (handled ones are skipped)
                _log("event delivery failed, will retry:", e); time.sleep(5 * TIME_SCALE); continue
            except Exception: _log("update failed:", traceback.format_exc(limit=3))
            if nxt != offset:
                offset = nxt; set_key_state(kid, offset=offset)
            continue
        err_since = err_since or time.time()
        if not reported and time.time() - err_since > 120:
            status(f"{label}: poll error for 2+ min: {redact(err)} (still retrying)"); reported = True
        time.sleep(min(60, 5 + 5 * (time.time() - err_since) // 30) * TIME_SCALE)
