"""The WhatsApp Agent Platform (https://api.whatsapp.com/agent/v1), with the same functions the relay calls on
server/apps/telegram/api.py: send, send_file, progress, typing, stop, files. Built to Meta's developer manual (Version 1,
2026-08-25); section names in comments refer to it.

How it maps:
- Each agent (a chat in its creator's WhatsApp) has its own API key. Its numeric id (entry[].id) is the chat id
  and the session key, so each agent is its own chat. Only the creator can be messaged: replies go to the
  `from` of the latest message received, never a stored id ("Participant identifiers: Stability").
- No edits, no outgoing reactions, no buttons, no drafts: typing = read receipt + typing indicator (refreshed
  every 20 s, it lasts 25 s); progress = a few throttled "⏳" messages; BUTTONS / APPROVAL = a numbered list the
  person answers with a number or yes/no (handler.py turns that back into [button] / [approval] events).

State (in the state dir, mode 600 like every state file):
  wa_agents.json   {"<agent_id>": {"key": <sha256(key)[:16]>, "to": "user:<id>", "name": <profile name>,
                                   "last_in": <wamid>, "last_out": <wamid>}}
  wa_keys.json     {"<sha256(key)[:16]>": {"since": <unix time>, "offset": <next_offset>, "agent": "<agent_id>",
                                          "invalid": <why, when the key was rejected>}}
  wa/choices/<agent>, wa/msgs/<agent>, wa/progress/<agent>   pending numbered choices, recent message texts
                                                            (for reply_to), and the progress throttle
The keys themselves are never written anywhere: only their hashes.
"""
import sys, hashlib, json, mimetypes, os, random, threading, time, urllib.error, urllib.parse, urllib.request

from server import bigfiles, reports
from server.config import CTX, TIME_SCALE
from server.apps.access import cut
from server.apps.events import WrongFileId
from server.apps.format import normalize
from server.apps.replies import (STOPPED, TextNotSent, _key, _pending, _touch, _ttl, clear_quotes, clear_stopped,  # noqa: F401
                                      extract_files, late, mark_stopped, queue_quote, square_image,
                                      stopped_at, take_quote, _quotes)
from server.apps.whatsapp.format import numbered, split, to_whatsapp

AGENTS, KEYS, WA = "wa_agents.json", "wa_keys.json", "wa"
MAX_PARTS = 4             # a longer reply: the first parts, plus the whole text as a .md document
CHOICE_TTL = 1800         # a numbered choice can be answered for 30 min
TYPING_EVERY = 20 * TIME_SCALE   # the indicator lasts 25 s ("3. Read receipts and typing indicator")
STILL_WORKING_AFTER = 900 * TIME_SCALE        # a request pending with no news (no message, no PROGRESS) this long: stop refreshing typing
AFTER_REPLY = 90 * TIME_SCALE                 # a reply went out but requests are still counted as pending: refresh typing only this long,
                                 # unless something new happens (one reply often answers several quick messages)
PROGRESS_FIRST, PROGRESS_EVERY = 60 * TIME_SCALE, 180 * TIME_SCALE
IDLE_LOOK = 60                   # an idle bot's typing folder is looked at this often all the same (typing_loop)
LIMIT_PER_MIN = 12               # sends, statuses and each media method, per agent ("6. Rate limits")

# "Accepted media types". Anything else goes out as a document of type application/octet-stream.
IMAGE = {"image/jpeg": 5, "image/png": 5}
VIDEO = {"video/mp4", "video/3gpp"}
AUDIO = {"audio/aac", "audio/mp4", "audio/mpeg", "audio/amr", "audio/ogg", "audio/opus"}
DOCUMENT = {"application/pdf", "text/plain", "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/vnd.ms-excel",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/vnd.ms-powerpoint",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
MB = 1024 * 1024
MAX_FILE = 16 * MB
EXT_MIME = {".opus": "audio/opus", ".amr": "audio/amr", ".aac": "audio/aac", ".m4a": "audio/mp4", ".3gp": "video/3gpp",
            ".md": "text/plain", ".txt": "text/plain", ".csv": "text/plain", ".log": "text/plain", ".json": "text/plain"}


def _hide(key, s):
    """s without the agent key (an error's text may quote the request)."""
    return s.replace(key, "***").replace(urllib.parse.quote(key, safe=""), "***") if key else s


class WAError(Exception):
    """An error answer from the API: HTTP status, error.code, and the message/details as given."""

    def __init__(self, status, code=None, message="", details="", key=""):
        self.status, self.code, self.message, self.details = status, code, message, details
        super().__init__(_hide(key, f"WhatsApp {status}" + (f" (code {code})" if code is not None else "")
                                + (f": {message}" if message else "") + (f" - {details}" if details else "")))


def key_id(key):
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def key_by_id(R, kid):
    return next((k for k in R.config.WA_KEYS if key_id(k) == kid), None)


# ---------------------------------------------------------------- HTTP

def _multipart(fields, name, filename, data, mime):
    b = "----relay" + str(random.randint(10**9, 10**10)); body = b""
    for k, v in fields.items():
        body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    fn = filename.replace('"', "_").replace("\r", "").replace("\n", "")
    body += (f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{fn}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
             + data + f"\r\n--{b}--\r\n".encode())
    return body, f"multipart/form-data; boundary={b}"


def request(R, key, method, path, query=None, body=None, multipart=None, timeout=60, url=None, to=None):
    """One API call. Returns (status, parsed JSON or None; for a download by url: `to`, the path it was saved at).
    Raises WAError for 4xx/5xx answers; network errors (URLError, timeouts) propagate."""
    if not key: raise RuntimeError("WHATSAPP_AGENT_KEYS is not set")
    u = url or (R.config.WA_BASE + path + ("?" + urllib.parse.urlencode(query) if query else ""))
    headers = {"Authorization": f"Bearer {key}"}
    data = None
    if multipart is not None:
        data, headers["Content-Type"] = multipart
    elif body is not None:
        data = json.dumps(body).encode(); headers["Content-Type"] = "application/json"
    req = urllib.request.Request(u, data, headers, method=method)
    # for the report: the request's fields, never the key or a media download's signed URL
    sent = {"path": path if not url else "(media download)", **({"query": query} if query else {}),
            **({"body": body} if body is not None else {}), **({"file": True} if multipart is not None else {})}
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            if url: out = r.status, bigfiles.save(r, to)
            else: raw = r.read(); out = r.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as e:
        try: err = (json.loads(e.read() or b"{}") or {}).get("error") or {}
        except Exception: err = {}
        reports.outbound(R, "whatsapp", method, sent, {"status": e.code, "error": err})
        raise WAError(e.code, err.get("code"), str(err.get("message") or e.reason or ""),
                      str((err.get("error_data") or {}).get("details") or ""), key=key) from None
    except Exception as e:
        reports.outbound(R, "whatsapp", method, sent, {"error": f"{type(e).__name__}: {e}"[:300]}); raise
    reports.outbound(R, "whatsapp", method, sent, {"status": out[0], "bytes": os.path.getsize(to)} if url else {"status": out[0], "result": out[1]})
    return out


class _Limiter:
    """At most n calls per rolling 60 s for each (key, endpoint): waits instead of earning a 429."""

    def __init__(self, n): self.n, self.t, self.lock = n, {}, threading.Lock()

    def wait(self, name):
        while True:
            with self.lock:
                now = time.time(); q = [x for x in self.t.get(name, []) if now - x < 60 * TIME_SCALE]
                if len(q) < self.n:
                    q.append(now); self.t[name] = q; return
                delay = 60 * TIME_SCALE - (now - q[0]) + 0.01
            time.sleep(delay)


def _send_lock(R, agent):
    """One send at a time per agent: concurrent sends to one recipient may arrive out of order ("Send a message")."""
    with R.messenger._SL: return R.messenger._SEND_LOCKS.setdefault(str(agent), threading.Lock())


# ---------------------------------------------------------------- agents

def agents(R):
    return R.state.read_json(AGENTS, {})


def agent_info(R, agent):
    return R.messenger.agents().get(str(agent).split(":", 1)[0]) or {}


def note_agent(R, agent, kid, **kw):
    """Remember what the latest poll said about an agent (its key, the person to reply to, their name)."""
    with R.state.editing(AGENTS) as a:
        e = a.setdefault(str(agent), {})
        e["key"] = kid
        e.update({k: v for k, v in kw.items() if v})


def _target(R, agent):
    """(key, recipient) for an agent, or a clear error."""
    agent = str(agent).split(":", 1)[0]
    e = R.messenger.agent_info(agent)
    key = R.messenger.key_by_id(e.get("key", "")) if e else None
    if not e or not e.get("to"):
        raise RuntimeError(f"no WhatsApp agent {agent} here yet: it has to receive a message first")
    if not key:
        raise RuntimeError(f"the key of WhatsApp agent {agent} isn't in WHATSAPP_AGENT_KEYS any more")
    return key, e["to"]


def _wa_dir(R, sub):
    d = os.path.join(R.config.STATE, WA, sub); os.makedirs(d, exist_ok=True); return d


def _read(R, sub, agent, default):
    try: return json.load(open(os.path.join(R.config.STATE, WA, sub, str(agent))))
    except Exception: return default


def _write(R, sub, agent, data):
    d = R.messenger._wa_dir(sub); tmp = os.path.join(d, f".{agent}.tmp")
    with open(tmp, "w") as f: json.dump(data, f)
    os.replace(tmp, os.path.join(d, str(agent)))


def _drop(R, sub, agent):
    try: os.remove(os.path.join(R.config.STATE, WA, sub, str(agent)))
    except Exception: pass


def remember_text(R, agent, wamid, text):
    """Recent message texts by wamid, so a quoted message can be shown as reply_to: WhatsApp sends only its id. The last 200
    messages, 400,000 characters in all, as the file is written with every message."""
    if not wamid: return
    m = R.messenger._read("msgs", agent, {})
    m.pop(str(wamid), None); m[str(wamid)] = cut(text or "")
    size = sum(map(len, m.values()))
    while len(m) > 200 or size > 400_000: size -= len(m.pop(next(iter(m))))
    R.messenger._write("msgs", agent, m)


def text_of(R, agent, wamid):
    return R.messenger._read("msgs", agent, {}).get(str(wamid))


def set_choices(R, agent, options, approval):
    R.messenger._write("choices", agent, {"options": options, "approval": bool(approval), "t": time.time()})


def take_choice(R, agent, text):
    """If text answers the agent's latest numbered choice (a number, the option's text, or yes/no for an
    approval), the chosen option and whether it was an approval; else None. An answer uses up the choice."""
    c = R.messenger._read("choices", agent, None)
    if not c or time.time() - c.get("t", 0) > CHOICE_TTL: return None
    opts, t = c.get("options") or [], (text or "").strip().rstrip(".!").strip()
    low, pick = t.lower(), None
    if t.isdigit() and 1 <= int(t) <= len(opts): pick = opts[int(t) - 1]
    if pick is None: pick = next((o for o in opts if o.strip().lower() == low), None)
    if pick is None and c.get("approval") and len(opts) == 2:
        if low in ("yes", "y", "approve", "approved", "ok", "👍", "✅"): pick = opts[0]
        elif low in ("no", "n", "deny", "denied", "👎", "❌"): pick = opts[1]
    if pick is None: return None
    R.messenger._drop("choices", agent)
    return pick, bool(c.get("approval"))


# ---------------------------------------------------------------- sending

def _post_message(R, agent, payload, quote=None):
    """POST /messages with retries as the manual says ("Retrying a send"): 429 and 503/131016 are retried after a
    backoff; a 500 or a dropped connection isn't (it may have been sent: a retry could send it twice).
    A quote that isn't from this conversation is dropped and the message sent without it. Returns the wamid."""
    key, to = R.messenger._target(agent)
    body = {"messaging_product": "whatsapp", "to": to, **payload}
    if quote: body["context"] = {"message_id": str(quote)}
    with R.messenger._send_lock(agent):
        for attempt in range(6):
            R.messenger.LIMIT.wait(f"{key_id(key)}:messages")
            try:
                _, js = R.messenger.request(key, "POST", "/messages", body=body)
                wid = ((js or {}).get("messages") or [{}])[0].get("id")
                if wid:
                    with R.state.editing(AGENTS) as a: a.setdefault(str(agent), {})["last_out"] = wid
                return wid
            except WAError as e:
                if e.status == 429 or (e.status == 503 and e.code in (131016, None)):
                    time.sleep(min(60, 2 ** attempt) * TIME_SCALE); continue
                if e.status == 400 and "context" in body and ("context" in (e.message + e.details).lower() or "message_id" in (e.message + e.details)):
                    body.pop("context"); continue
                raise
        raise WAError(429, 130429, "still rate limited after retries")


def send_text(R, agent, text, quote=None):
    return R.messenger._post_message(agent, {"type": "text", "text": {"body": text[:4096]}}, quote)


def _mime(name, data=b""):
    ext = os.path.splitext(name)[1].lower()
    return EXT_MIME.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"


def kind_for(mime, size):
    """The message type a file goes out as, and the MIME type to declare ("Accepted media types")."""
    if mime in IMAGE and size <= IMAGE[mime] * MB: return "image", mime
    if mime in VIDEO: return "video", mime
    if mime in AUDIO: return "audio", mime
    if mime in DOCUMENT: return "document", mime
    return "document", "application/octet-stream"


def upload(R, agent, name, data, mime=None):
    """POST /media: returns (media id, message type, declared MIME)."""
    if len(data) > MAX_FILE:
        raise ValueError(f"{name} is {len(data) // MB} MB: WhatsApp takes at most 16 MB (5 MB for images)")
    key, _ = R.messenger._target(agent)
    kind, mime = kind_for(mime or _mime(name), len(data))
    R.messenger.LIMIT.wait(f"{key_id(key)}:media_post")
    _, js = R.messenger.request(key, "POST", "/media", multipart=_multipart({"messaging_product": "whatsapp", "type": mime}, "file",
                                                                  os.path.basename(name) or "file", data, mime), timeout=180)
    return (js or {})["id"], kind, mime


def send_media(R, agent, name, data, caption=None, quote=None, mime=None):
    """Send a file. A caption that WhatsApp can't show with it (too long, or a sound file's) comes after it, as messages."""
    mid, kind, _ = R.messenger.upload(agent, name, data, mime)
    obj = {"id": mid}
    fits = kind in ("image", "video", "document") and len(caption or "") <= 1024
    if caption and fits: obj["caption"] = caption
    if kind == "document": obj["filename"] = os.path.basename(name) or "file"
    wid = R.messenger._post_message(agent, {"type": kind, kind: obj}, quote)
    try:
        for part in split(caption) if caption and not fits else (): R.messenger.remember_text(agent, R.messenger.send_text(agent, part), part)
    except Exception as e: raise TextNotSent(R.config.describe(e)) from None
    return wid


def _quote_for(R, key, reply_to, claim_pending):
    """The message a reply quotes: the one named, else the oldest waiting one, but only when more than one
    request is waiting (in a one-to-one chat a single answer needs no quote)."""
    if not claim_pending: return str(reply_to) if reply_to else None
    several = len(R.replies._quotes(key)) > 1
    q = R.replies.take_quote(key, reply_to)
    if reply_to: return str(reply_to)
    return q if several else None


def send(R, chat, text, reply_to=None, parse_mode=None, claim_pending=True):
    """Send a reply (Markdown + BUTTONS / APPROVAL / EFFECT / FILE directives), as server/apps/telegram/api.py's send does.
    Returns the sent wamids; [] when the user stopped this work (see late)."""
    at = time.time(); key = str(chat).split(":", 1)[0]
    text, files = extract_files(text)
    markdown = not parse_mode or parse_mode.lower() not in ("none", "plain", "html", "markdownv2")
    text = normalize(text, markdown=markdown)
    lines = text.rstrip("\n").split("\n")
    lines = [ln for ln in lines if not ln.startswith("EFFECT:")]   # no message effects on WhatsApp
    approval = "APPROVAL" in [ln.strip() for ln in lines]
    lines = [ln for ln in lines if ln.strip() != "APPROVAL"]
    if approval and not (lines and lines[-1].startswith("BUTTONS:")): lines.append("BUTTONS: ✅ Approve | ❌ Deny")
    opts = None
    if lines and lines[-1].startswith("BUTTONS:"):
        opts = [o.strip() for o in lines[-1][8:].split("|") if o.strip()]; lines = lines[:-1]
    text = "\n".join(lines)
    if claim_pending and R.replies.late(key, reply_to): return []
    quote = R.messenger._quote_for(key, reply_to, claim_pending)
    if claim_pending: R.messenger.clear_progress(key)
    body = to_whatsapp(text) if markdown else text
    if opts:
        body = (body + "\n\n" if body.strip() else "") + numbered(opts, approval)
        R.messenger.set_choices(key, opts, approval)
    ids = []
    if body.strip() or not files:
        parts = split(body or " ")
        if len(parts) > MAX_PARTS:
            parts = parts[:MAX_PARTS - 1]
            parts[-1] += "\n\n_(The full reply is in the attached file.)_"
            files.append(("reply.md", text.encode()))
        for i, p in enumerate(parts):
            ids.append(R.messenger.send_text(key, p, quote if i == 0 else None))
            R.messenger.remember_text(key, ids[-1], p)
    for name, data in files:
        ids.append(R.messenger.send_media(key, name, data))
    if claim_pending: R.messenger.answered(key, at)
    return ids


def send_file(R, chat, path, caption=None, thread_id=None):
    """The send_file tool: a local file as an image, video, audio or document message."""
    at = time.time(); key = str(chat).split(":", 1)[0]
    if R.replies.late(key): return STOPPED
    quote = R.messenger._quote_for(key, None, True)
    try: wid = R.messenger.send_media(key, os.path.basename(path), open(path, "rb").read(), caption, quote)
    except TextNotSent: R.messenger.answered(key, at); raise
    R.messenger.answered(key, at)
    return f"sent file, message_id={wid}"


def edit_message(R, chat, message_id, text, buttons=None, approval=False, parse_mode=None):
    raise RuntimeError("not supported on WhatsApp: messages can't be edited. Send a new message instead.")


def react(R, chat, message_id, emoji):
    """WhatsApp agents can't send reactions (they only receive them)."""
    return "ok (WhatsApp agents can't react: nothing was sent)"


def claim(R, chat, message_id=None, typing=True, auto=False):
    """Smart mode is for groups, which WhatsApp agents don't have."""
    return False


def reply_thread(R, chat, agent=True):
    return ""


def set_group_photo(R, chat, data, name="group.png"):
    raise RuntimeError("not available on WhatsApp: agents have no groups")


def set_group_description(R, chat, text):
    raise RuntimeError("not available on WhatsApp: agents have no groups")


def can_change_info(R, chat):
    return False


# ---------------------------------------------------------------- typing, read receipts, progress



def _warn(R, *a):
    print("[whatsapp]", *(R.config.redact(str(x)) for x in a), file=sys.stderr, flush=True)


def mark_read(R, agent, wamid, typing=False):
    """POST /statuses: blue ticks on the person's message, and optionally the typing indicator (25 s). A 503 ("not
    accepted": "Retry it.") is retried once; anything refused is logged, so a missing indicator shows in the logs."""
    what = "read + typing" if typing else "read receipt"
    try:
        key, _ = R.messenger._target(agent)
    except Exception as e:
        R.messenger._warn(f"{what} for agent {agent} not sent: {e}"); return False
    body = {"messaging_product": "whatsapp", "status": "read", "message_id": str(wamid)}
    if typing: body["typing_indicator"] = {"type": "text"}
    for attempt in (1, 2):
        try:
            R.messenger.LIMIT.wait(f"{key_id(key)}:statuses")
            R.messenger.request(key, "POST", "/statuses", body=body)
            return True
        except WAError as e:
            if e.status == 503 and attempt == 1: time.sleep(1 * TIME_SCALE); continue
            R.messenger._warn(f"{what} for agent {agent} refused: HTTP {e.status} code {e.code}: {e.message}"); return False
        except Exception as e:
            R.messenger._warn(f"{what} for agent {agent} failed: {type(e).__name__}: {e}"); return False
    return False


def _last_in(R, key):
    return R.messenger.agent_info(key).get("last_in")


def mark_typing(R, chat, thread=None, message_id=None):
    """A request arrived that the agent will answer: one more pending request; read + typing at once."""
    key = str(chat).split(":", 1)[0]; os.makedirs(R.config.TYP, exist_ok=True)
    R.replies.clear_stopped(key)
    n = R.replies._pending(key) + 1
    open(f"{R.config.TYP}/{key}", "w").write(str(n))
    R.messenger._BUSY.set()   # typing_loop goes on from here
    p = R.messenger._read("progress", key, {})
    p.pop("after_reply", None)   # a new request: typing runs until it's answered
    p.setdefault("last", 0)
    if not p.get("since"): p["since"] = time.time()
    R.messenger._write("progress", key, p)
    R.messenger._REFRESHED[key] = time.time()
    wid = message_id or R.messenger._last_in(key)
    if wid: R.messenger.mark_read(key, wid, typing=not R.handler.AWAY_NOTE())   # no typing when nothing hands it to the agent


def typing_loop(R):
    """Every second while a request is pending; else it sleeps until one comes (server/apps/telegram/api.py typing_loop)."""
    while True:
        R.messenger._BUSY.clear()   # before looking: a request that comes in between is not missed
        files = sorted(os.listdir(R.config.TYP)) if os.path.isdir(R.config.TYP) else []
        for f in files:
            try: R.messenger.activity_tick(f)
            except Exception: pass
        if not files: R.messenger._BUSY.wait(IDLE_LOOK)
        time.sleep(TIME_SCALE)   # also for a new request: mark_typing shows its first "typing" itself


def activity_tick(R, key, now=None):
    """Refresh the typing indicator every 20 s while a request is pending and something happened in the last
    3 min; clear everything after RELAY_TYPING_TTL with no activity."""
    now = now or time.time(); fp = f"{R.config.TYP}/{key}"
    changed = os.path.getmtime(fp); idle = now - changed
    if idle > _ttl(): R.messenger.clear_activity(key); return
    if idle >= STILL_WORKING_AFTER or R.handler.AWAY_NOTE(): return
    after = R.messenger._read("progress", key, {}).get("after_reply")
    if after and changed <= after + 1 and now - after >= AFTER_REPLY: return   # nothing new since the last reply
    if now - R.messenger._REFRESHED.get(key, 0) >= TYPING_EVERY:
        R.messenger._REFRESHED[key] = now
        wid = R.messenger._last_in(key)
        if wid: R.messenger.mark_read(key, wid, typing=True)


def progress(R, chat, text, prefix="⏳ "):
    """A status update. Typing is refreshed; a message goes out only for the first update 60 s or more into a
    request, then at most every 3 min (no edits on WhatsApp, so every update would stay in the chat).
    prefix "" is the relay's own notice (e.g. "starting a new session"): sent at once.
    Returns False, sending nothing, when the user stopped this work."""
    key = str(chat).split(":", 1)[0]
    if R.replies.late(key): return False
    R.replies._touch(key)
    now = time.time()
    if now - R.messenger._REFRESHED.get(key, 0) >= 5 and R.replies._pending(key):
        R.messenger._REFRESHED[key] = now
        wid = R.messenger._last_in(key)
        if wid: R.messenger.mark_read(key, wid, typing=True)
    p = R.messenger._read("progress", key, {})
    since, last = p.get("since") or now, p.get("last") or 0
    if prefix == "" or (now - since >= PROGRESS_FIRST and now - last >= PROGRESS_EVERY):
        R.messenger.send_text(key, (prefix + text)[:4096])
        R.messenger._write("progress", key, {"since": since, "last": now})
    return True


def clear_progress(R, key):
    R.messenger._drop("progress", str(key).split(":", 1)[0])


def answered(R, key, at=None):
    """A reply went out (at: when it was started), or skip said that none comes (at None): it answers every message the agent
    was handed, else one request (STILL_OPEN). Typing goes on (refreshed) while others are pending."""
    key = str(key).split(":", 1)[0]
    n = R.replies.left_open(key, at)
    if n <= 0: R.messenger.clear_activity(key); return
    open(f"{R.config.TYP}/{key}", "w").write(str(n))
    R.messenger._write("progress", key, {"since": time.time(), "last": 0, "after_reply": time.time()})
    R.messenger._REFRESHED[key] = time.time()
    wid = R.messenger._last_in(key)
    if wid: R.messenger.mark_read(key, wid, typing=True)


def clear_activity(R, key):
    key = str(key).split(":", 1)[0]
    try: os.remove(f"{R.config.TYP}/{key}")
    except Exception: pass
    R.replies.clear_quotes(key)
    R.messenger._REFRESHED.pop(key, None)
    R.messenger.clear_progress(key)


# ---------------------------------------------------------------- media in

def fetch_by_id(R, fid, prefix="img", default_ext=".jpg"):
    """Download the media behind an event's image_file_id or file_id (a WhatsApp media id) into media/, checking
    its SHA-256. Media belongs to one agent: each key is tried until one owns it ("GET /agent/v1/media")."""
    fid = str(fid).strip()
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", fid):
        raise (WrongFileId if R.events.miscopied(fid) else ValueError)("that isn't a WhatsApp media id")
    last = None
    for key in R.config.WA_KEYS:
        try:
            R.messenger.LIMIT.wait(f"{key_id(key)}:media_get")
            _, meta = R.messenger.request(key, "GET", f"/media/{urllib.parse.quote(fid)}")
        except WAError as e:
            last = e
            if e.status in (400, 404): continue
            raise
        ext = mimetypes.guess_extension((meta.get("mime_type") or "").split(";")[0].strip()) or default_ext
        if ext == ".oga": ext = ".ogg"
        os.makedirs(f"{R.config.STATE}/media", exist_ok=True)
        out = f"{R.config.STATE}/media/{prefix}-" + hashlib.sha256(fid.encode()).hexdigest()[:16] + ext
        R.messenger.request(key, "GET", "", url=meta["url"], timeout=120, to=out)
        if meta.get("sha256") and bigfiles.sha256(out) != str(meta["sha256"]).lower():
            os.remove(out); raise RuntimeError("the downloaded media doesn't match its SHA-256")
        return out
    raise (WrongFileId if last and R.events.miscopied(fid) else RuntimeError)(f"no agent here has that media (it may have expired after 30 days){': ' + str(last) if last else ''}")


def per_bot(R):
    """This bot's own: its rate limiter, when typing was last refreshed per chat, whether a request came in (_BUSY, which
    typing_loop waits for), and its send locks per agent."""
    return {"LIMIT": _Limiter(LIMIT_PER_MIN), "_REFRESHED": {}, "_BUSY": threading.Event(), "_SEND_LOCKS": {}, "_SL": threading.Lock()}
