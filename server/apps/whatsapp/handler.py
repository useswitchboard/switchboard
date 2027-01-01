"""WhatsApp in: one long-poll loop per agent key (GET /updates), and each message turned into the same events
the Telegram handler emits, so every platform (Claude, ChatGPT, GrokBot, Muse) works unchanged.

Event fields on WhatsApp: chat_id = the agent's numeric id, from = the person's profile name, text, message_id =
the wamid, messenger = "whatsapp". Media: image_file_id (photos, stickers) or file_id + file_name + file_type +
file_size (everything else; a voice note also has voice: true), downloaded with fetch_image / fetch_file.
reply_to = the quoted message's text when the person replied to one. There are no groups, topics or smart mode.
"""
import sys, threading, time, traceback

from server import reports
from server.agents import avatar
from server.config import TIME_SCALE
from server.apps.events import DeliveryError

POLL_TIMEOUT, POLL_LIMIT = 25, 50   # "GET /agent/v1/updates": timeout 0-25 s, limit <= 100
SEEN_MAX = 500
RETRY_S, RETRY_MAX_S = 5, 60   # messages the agent couldn't be handed are tried again: first after this, then less and less often
GIVE_UP_S = 24 * 3600   # as Telegram does

HELP_TEXT = """*Hi! I'm an AI agent on WhatsApp.*

Send me anything: text, photos, files or voice notes. When I offer choices, answer with the number.

*Commands*
- /new: start this chat over
- /stop: stop the current task
- /status: who answers this chat
- /newavatar: a profile picture you can set for me
- /help: this message"""


def help_text(R):
    support = R.handler.SUPPORT()
    return "\n".join(l for l in HELP_TEXT.split("\n") if not (l.startswith("- /new:") and R.handler.NO_NEW())) + (f"\n\n💬 I need help: {support}" if support else "")


GROUP_ONLY = ("/mode", "/groupphoto", "/groupdesc", "/refreshgroup", "/send")


def _log(R, *a):
    print("[whatsapp]", *(R.config.redact(x) for x in a), file=sys.stderr, flush=True)


def say(R, agent, text):
    """The relay's own replies (commands, notices)."""
    return R.messenger.send(agent, text, claim_pending=False)


# ---------------------------------------------------------------- per-key state

def key_state(R, kid):
    return R.state.read_json(R.messenger.KEYS, {}).get(kid) or {}


def set_key_state(R, kid, **kw):
    with R.state.editing(R.messenger.KEYS) as k:
        e = k.setdefault(kid, {})
        for a, b in kw.items():
            if b is None: e.pop(a, None)
            else: e[a] = b


def _seen(R, agent, wamid):
    """True if this message was handled before (polls don't consume entries, so a retried batch repeats them)."""
    s = R.messenger._read("seen", agent, [])
    if wamid in s: return True
    R.messenger._write("seen", agent, (s + [wamid])[-SEEN_MAX:])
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


def handle_change(R, kid, agent, value):
    """One entry's change from GET /updates: contacts (names), messages, and statuses (ignored)."""
    agent = str(agent)
    reports.inbound(R.bot_id if hasattr(R, "bot_id") else agent, "whatsapp", {"agent": agent, "value": value})
    names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts") or [] if c.get("wa_id")}
    since = R.handler.key_state(kid).get("since") or 0
    for msg in value.get("messages") or []:
        wamid, frm = msg.get("id"), msg.get("from")
        if not wamid or not frm or R.handler._seen(agent, wamid): continue
        try: ts = float(msg.get("timestamp") or 0)
        except ValueError: ts = 0
        R.messenger.note_agent(agent, kid, to=frm, name=names.get(frm), last_in=wamid)
        if ts and ts < since: continue   # sent before this key was added: not answered
        try: R.handler.handle_message(agent, msg, names.get(frm) or R.messenger.agent_info(agent).get("name") or "")
        except Exception: R.handler._log("a message failed:", traceback.format_exc(limit=3))   # the batch's next ones still count


def hand_over(R, agent, d, msg):
    """Give the agent a message. One that can't reach it now (only an agent that's posted to: Grok Bot) waits in the state, and
    later ones wait behind it, until send_unsent gets them through. Only the delivery is tried again: the rest, like using up a
    choice, was done. Commands and sign-in codes don't wait."""
    q = R.messenger._read("unsent", agent, [])
    if not q:
        try: R.events.emit(d, msg); return
        except DeliveryError as e: R.handler._log("event delivery failed, will retry:", e)
    R.messenger._write("unsent", agent, q + [{"d": d, "msg": msg, "at": time.time()}])


def send_unsent(R, agent):
    """Hand over the messages that wait, oldest first. True if some still wait."""
    while True:
        q = R.messenger._read("unsent", agent, [])
        if not q: return False
        x = q[0]
        try:
            if time.time() - x["at"] > GIVE_UP_S: R.handler._log("a message couldn't be delivered for a day: given up")
            else:
                with R.handler.COMING_IN: R.events.emit(x["d"], x["msg"])
        except DeliveryError: return True
        except Exception: R.handler._log("a waiting message failed:", traceback.format_exc(limit=3))
        if q[1:]: R.messenger._write("unsent", agent, q[1:])
        else: R.messenger._drop("unsent", agent)


def _owner(R, agent, frm, name):
    """The first message ever makes its sender the owner (only an agent's creator can write to it)."""
    a = R.access.load()
    if a.get("owner"): return False
    a["allowFrom"] = [frm]; a["owner"] = frm; a["owner_chat"] = agent; a["dmPolicy"] = "allowlist"; a.setdefault("pending", {}); R.access.save(a)
    R.handler.say(agent, f"👋 Hi {name or 'there'}! I'm connected. Send me anything to get started, or /help.")
    R.events.emit({"owner_claimed": frm, "chat_id": int(agent), "from": name, "messenger": "whatsapp"}, {})
    return True


def command(R, agent, msg, text, name):
    """Commands typed as text. Returns True if handled."""
    cmd = text.split()[0].lower() if text.startswith("/") else ""
    if not cmd: return False
    R.messenger.mark_read(agent, msg["id"])
    if cmd in ("/help", "/start"):
        R.handler.say(agent, help_text(R) if cmd == "/help" else R.handler.AWAY_NOTE() or
                      f"🟢 {R.handler.AGENT() or 'Your agent'} is listening: say hi!"); return True
    if cmd in GROUP_ONLY:
        R.handler.say(agent, f"{cmd} isn't available on WhatsApp: agents here have no groups."); return True
    if cmd == "/new" and R.handler.NO_NEW():
        R.handler.say(agent, R.handler.NO_NEW()); return True
    if cmd in ("/new", "/stop", "/status"):
        ev = {"command": cmd[1:], "chat_id": int(agent), "from": name, "messenger": "whatsapp"}
        if cmd in ("/new", "/stop"): R.messenger.clear_activity(agent); R.messenger._drop("unsent", agent)   # what still waits is over too
        if cmd == "/stop": R.messenger.mark_stopped(agent)
        handled = R.events.emit(ev, msg) is True
        if cmd == "/status" and handled: return True
        R.handler.say(agent, {"/new": "🆕 Starting this chat over…", "/status": "📊 Checking who answers…",
                    "/stop": "⏹ Stopped."}[cmd])
        return True
    if cmd == "/newavatar":
        # no API sets an agent's picture: send it, the person sets it themselves
        try:
            own = R.identity.own_avatar()
            data = (avatar.fit_to_circle(open(own, "rb").read()) or open(own, "rb").read()) if own else \
                avatar.avatar_for(R.identity.platform(), seed=str(time.time()))
        except Exception: data = None
        if data:
            R.messenger.send_media(agent, "avatar.png", data, caption="🎲 A profile picture for me: save it, then set it in this chat's info.")
        else:
            R.handler.say(agent, "There's no generated picture for this agent: set any picture you like in this chat's info.")
        return True
    if cmd == "/settings":
        R.handler.say(agent, "Only you can talk to me here: WhatsApp agents only talk to the person who created them."); return True
    return False


# A host embedding the relay (Switchboard Cloud) may look at each message first: INTERCEPT(agent, msg, name) returns
# True when it handled the message itself (a sign-in code, or "not set up yet"), and the relay then does nothing more.


def handle_message(R, agent, msg, name):
    frm, t = msg["from"], msg.get("type")
    if R.handler.INTERCEPT and R.handler.INTERCEPT(agent, msg, name): return
    if R.handler._owner(agent, frm, name): return
    if t == "reaction":
        r = msg.get("reaction") or {}
        if r.get("emoji") and r.get("message_id") == R.messenger.agent_info(agent).get("last_out"):
            text, extra = f"[reaction] {r['emoji']}", {}
        else: return
    else:
        extra, placeholder = _media_fields(msg)
        body = (msg.get("text") or {}).get("body") if t == "text" else (msg.get(t) or {}).get("caption")
        text = (body or "").strip() or placeholder or "[non-text message]"
        if t == "text" and R.handler.command(agent, msg, text, name): return
    R.messenger.remember_text(agent, msg["id"], text)
    choice = R.messenger.take_choice(agent, text) if t == "text" else None
    d = {"chat_id": int(agent), "from": name, "text": text, "message_id": msg["id"], "messenger": "whatsapp", **extra}
    if choice:
        opt, approval = choice
        d["text"] = ("[approval] " if approval else "[button] ") + opt
        if approval: d["by_owner"] = True
    ctx = msg.get("context") or {}
    if ctx.get("id"):
        d["reply_to"] = R.messenger.text_of(agent, ctx["id"]) or "[an earlier message]"
    if t == "reaction":   # usually needs no answer (the agent skips it): blue ticks, but no typing and no pending request
        R.messenger.mark_read(agent, msg["id"])
    else:
        with R.handler.COMING_IN:   # a reply that goes out meanwhile doesn't answer this one
            R.messenger.queue_quote(agent, None, msg["id"])
            R.messenger.mark_typing(agent, message_id=msg["id"])
            R.handler.hand_over(agent, d, msg)
        return
    R.handler.hand_over(agent, d, msg)


# ---------------------------------------------------------------- polling

def poll_once(R, key, kid, offset, hold=POLL_TIMEOUT):
    """One GET /updates. Returns (entries, next_offset); ([], offset) on 204."""
    R.messenger.LIMIT.wait(f"{kid}:updates_floor")   # never more than 12 polls a minute from here (15 allowed)
    st, js = R.messenger.request(key, "GET", "/updates", query={"offset": offset, "limit": POLL_LIMIT, "timeout": hold},
                       timeout=POLL_TIMEOUT + 30)
    if st == 204 or not js: return [], offset
    return js.get("entry") or [], js.get("next_offset", offset)


def process(R, kid, entries):
    for e in entries:
        agent = str(e.get("id") or "")
        if not agent: continue
        if R.handler.key_state(kid).get("agent") != agent: R.handler.set_key_state(kid, agent=agent)
        for ch in e.get("changes") or []:
            if ch.get("field") == "messages": R.handler.handle_change(kid, agent, ch.get("value") or {})


def loop(R, key, n, status, stop=None, accepted=None):
    """Poll one agent key until it's rejected, another poller keeps taking it, or stop() says so.
    accepted(), if given, is called once, at the first poll WhatsApp answers."""
    kid = R.messenger.key_id(key)
    ks = R.handler.key_state(kid)
    if not ks.get("since"): R.handler.set_key_state(kid, since=int(time.time()), invalid=None)
    elif ks.get("invalid"): R.handler.set_key_state(kid, invalid=None)   # restarted: try the key again
    # First start: offset=0 replays what's retained, and messages older than `since` are skipped; an offset-less
    # loop could miss messages written between one poll's answer and the next ("Starting a new agent").
    offset = R.handler.key_state(kid).get("offset") or 0
    label = f"WhatsApp agent key #{n}"
    err_since, reported, conflicts = None, False, 0
    again, wait = 0, RETRY_S   # when the messages that wait for the agent are tried next
    while not (stop and stop()):
        agent = R.handler.key_state(kid).get("agent"); waiting = bool(agent and R.messenger._read("unsent", agent, []))
        if waiting and time.time() >= again:
            waiting = R.handler.send_unsent(agent)
            again, wait = time.time() + wait * TIME_SCALE, min(RETRY_MAX_S, wait * 2) if waiting else RETRY_S
        try:
            entries, nxt = R.handler.poll_once(key, kid, offset, RETRY_S if waiting else POLL_TIMEOUT)
        except R.messenger.WAError as e:
            if e.status == 409:
                conflicts += 1
                if conflicts >= 3:
                    status(f"{label}: another poller uses this key (409). Polling it stopped; stop the other poller, then start this one again.")
                    return "conflict"
                time.sleep(30 * TIME_SCALE); continue
            if e.status == 401 or (e.status == 400 and e.code in (100, 190)):
                R.handler.set_key_state(kid, invalid=f"{e.status} {e.code}: {e.message}"[:200])
                status(f"{label} was rejected ({e.status}): it was rotated or revoked in WhatsApp. "
                       "Switchboard needs the agent's new key (Chat info → API key).")
                return "invalid"
            err = e
        except Exception as e:   # network
            err = e
        else:
            if reported: status(f"{label}: receiving messages again")
            if accepted: accepted(); accepted = None
            err_since, reported, conflicts = None, False, 0
            try: R.handler.process(kid, entries)
            except Exception: R.handler._log("update failed:", traceback.format_exc(limit=3))
            if nxt != offset:
                offset = nxt; R.handler.set_key_state(kid, offset=offset)
            continue
        err_since = err_since or time.time()
        if not reported and time.time() - err_since > 120:
            status(f"{label}: poll error for 2+ min: {R.config.redact(err)} (still retrying)"); reported = True
        time.sleep(min(60, 5 + 5 * (time.time() - err_since) // 30) * TIME_SCALE)


def per_bot(R):
    """INTERCEPT: the cloud's hook for a message before it becomes an event (Switchboard Cloud sets it), or None."""
    return {"INTERCEPT": None, "AGENT": lambda: None,   # AGENT: the agent's name for /start
            "AWAY_NOTE": lambda chat=None: None,   # what to say while nothing hands the agent its messages (Claude Duet without its waker), else None
            "STILL_OPEN": lambda key, n, at: n - 1,   # how many of a chat's n open messages a reply started at `at` (None: skip) leaves open: the bot sets it
            "COMING_IN": threading.Lock(),   # held from counting a message until the agent is handed it: the bot's own update_lock there
            "SUPPORT": lambda: None,   # the link to the server's support for this agent, or None: the bot sets it
            "NO_NEW": lambda: None}   # for an agent without /new: what to answer when someone types it
