"""The relay's tools for one bot: Telegram (or WhatsApp) reply tools for every platform, and the Claude session's setup.

Each messaging app's behaviour is its own code (server/apps/telegram/, server/apps/whatsapp/: api.py, handler.py), and the rest
is the relay's (access, ...). This file adds:

* Tools: send, edit, react, send_file, progress, skip, claim, set_group_photo, set_group_description, fetch_image,
  fetch_file, and router_setup (the Claude session that runs the bot).
* The event sink: every event is appended to $RELAY_STATE_DIR/inbox.jsonl as one JSON line, which the cloud's
  next_events turns into the session's ANSWER blocks (server/agents/claude/wait.py, server/connector/router.py).

Switchboard Cloud serves each bot's R.tools.FUNCS and TOOLS (server/relay.py, server/bot.py) on its
connector. The tests also drive it through a stdio MCP server (tests/harness/mcp_server.py).

Stdlib only. Never prints or logs the bot token.
"""
import json, os, threading, time

from server import reports
from server.apps.replies import Queued, Unconfirmed
from server.connector import router
from server.storage import state


LONG_TEXT = 4000   # Telegram apps split a longer text (4096 is the limit) into several messages


def inbox_write(R, d):
    """Append one event as a JSON line to inbox.jsonl, for wait.py, and wake whoever waits for it (wait_new)."""
    with R.tools._inbox_lock, open(R.tools.INBOX, "a") as f:
        f.write(R.config.redact(json.dumps(d)) + "\n"); f.flush()
    with R.tools._arrived:
        R.tools.ARRIVALS += 1; R.tools._arrived.notify_all()
    R.tools.ON_ARRIVAL()


def inbox_forget(R, n):
    """Empty the inbox's first n events: the agent was handed them, and nothing reads them again. Each leaves a {} in its
    line, which every version skips, so the count of read ones (wait.py DONE) still fits, whichever of the two files a crash
    or a copy of the state folder caught first."""
    with R.tools._inbox_lock:
        with open(R.tools.INBOX, encoding="utf-8") as f: lines = f.read().splitlines()
        if all(line == "{}" for line in lines[:n]): return
        tmp = R.tools.INBOX + ".tmp"
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.writelines(line + "\n" for line in ["{}"] * min(n, len(lines)) + lines[n:])
        os.replace(tmp, R.tools.INBOX)


def wait_new(R, seen, timeout):
    """Wait until an event arrives, or timeout seconds. seen: ARRIVALS as it was before the caller looked at the inbox,
    so one that arrived since then ends the wait at once."""
    with R.tools._arrived: R.tools._arrived.wait_for(lambda: R.tools.ARRIVALS != seen, timeout)


def more_coming(u):
    """Whether this update (Telegram's, or a WhatsApp message) is likely one of several the app sent together: a photo
    of an album, forwarded messages, a long text it split."""
    if not isinstance(u, dict): return False
    if u.get("type") in ("image", "video"): return True   # WhatsApp: each photo is a message of its own, and nothing links them
    m = u.get("message")
    if not isinstance(m, dict): return False
    return bool(m.get("media_group_id") or m.get("forward_origin") or len(m.get("text") or "") >= LONG_TEXT)


def note_more(R, u):
    """An update came that others may follow within a moment: wait.py's collect waits for them."""
    if more_coming(u): R.tools.MORE_AT = time.time()


def event_sink(R, d, u):
    """events.emit() sink: one inbox.jsonl line. /status is answered at once, in code: it matters most when no session
    is listening to answer it."""
    if d.get("command") == "status" and "chat_id" in d:
        try: R.messenger.send(router.key_of(d), R.router.status_text(), claim_pending=False); return True
        except Exception: pass
    R.tools.note_more(u)   # before the event itself: whoever reads it already knows more may follow
    R.tools.inbox_write(d)

# ---------------------------------------------------------------- tools (thin wrappers over relay)

def _need_token(R):
    if not R.config.TOKEN: raise RuntimeError(f"{R.config.TOKEN_NAME} is not set")


def _chat_ok(chat, thread_id=None):
    """Every tool's chat: a chat id, or "<chat_id>:<thread_id>". It names files in the state dir (progress/, stopped/,
    quote/ …), so anything else (e.g. "../access.json") is refused before it gets near a path."""
    if not state.valid_key(chat): raise router.MalformedChat(f'not a valid chat (<chat_id> or "<chat_id>:<thread_id>"): {chat!r}')   # the same words as state._need
    if thread_id not in (None, "") and not str(thread_id).isdigit(): state._need(False, "thread_id", thread_id)


def _target(R, chat, thread_id=None):
    chat = R.state.resolve(chat); th = None   # a migrated group's old id -> its supergroup's id
    if ":" in chat: chat, th = chat.split(":", 1)
    return chat, (str(thread_id) if thread_id else th)


def t_send(R, chat, text, buttons=None, thread_id=None, reply_to_message_id=None, parse_mode=None, approval=False):
    R.tools._need_token(); _chat_ok(chat, thread_id)
    c, th = R.tools._target(chat, thread_id)
    if state.chat_of(chat) != c: reply_to_message_id = None   # a message id from the old (migrated) chat
    text = text or ""
    if approval and not any(ln.strip() == "APPROVAL" for ln in text.split("\n")): text = text.rstrip("\n") + "\nAPPROVAL"
    if buttons: text = text.rstrip("\n") + "\nBUTTONS: " + " | ".join(str(b).replace("|", "/") for b in buttons)
    try: ids = R.messenger.send(f"{c}:{th}" if th else c, text, reply_to=reply_to_message_id, parse_mode=parse_mode)
    except Queued as q:   # Telegram is unreachable: the reply goes out when it's back, so it's not an error
        R.router.remember_reply(f"{c}:{th}" if th else c, text)
        return str(q)
    except Unconfirmed as u:   # it may be there: as good as sent
        R.router.remember_reply(f"{c}:{th}" if th else c, text)
        reports.answered(getattr(R, "bot_id", None), c)
        return str(u)
    if not ids: return R.messenger.STOPPED   # a late reply to work the user stopped: dropped, and that's not an error
    R.router.remember_reply(f"{c}:{th}" if th else c, text)
    reports.answered(getattr(R, "bot_id", None), c)
    return f"sent {len(ids)} message(s), message_id={','.join(str(i) for i in ids)}"


def t_edit(R, chat, message_id, text, buttons=None, parse_mode="HTML", approval=False):
    R.tools._need_token(); _chat_ok(chat)
    c = state.chat_of(chat)   # message ids belong to one chat: never redirected to a migrated group's new id
    R.messenger.edit_message(c, int(message_id) if R.config.MESSENGER == "telegram" else str(message_id), text, buttons=buttons, approval=approval, parse_mode=parse_mode)
    return "edited"


def t_react(R, chat, message_id, emoji):
    R.tools._need_token(); _chat_ok(chat)
    c = state.chat_of(chat)
    r = R.messenger.react(c, int(message_id) if R.config.MESSENGER == "telegram" else str(message_id), emoji)
    if isinstance(r, str): return r
    return "reacted"


def t_progress(R, chat, text):
    R.tools._need_token(); _chat_ok(chat)
    return "ok" if R.messenger.progress(R.state.resolve(chat), (text or "").strip()) else R.messenger.STOPPED


def t_claim(R, chat, message_id=None):
    R.tools._need_token(); _chat_ok(chat)
    return "claimed" if R.messenger.claim(str(chat), message_id=message_id) else "nothing pending"


def t_send_file(R, chat, path, caption=None, thread_id=None):
    R.tools._need_token(); _chat_ok(chat, thread_id)
    c, th = R.tools._target(chat, thread_id)
    rp = R.tools._local_file(path)
    if os.path.getsize(rp) > 50 * 1024 * 1024: raise ValueError("file larger than 50MB")
    try: out = R.messenger.send_file(f"{c}:{th}" if th else c, rp, caption)
    except Unconfirmed as u: reports.answered(getattr(R, "bot_id", None), c); return str(u)
    if str(out).startswith("sent"): reports.answered(getattr(R, "bot_id", None), c)
    return out


def _local_file(R, path):
    """A readable local file outside the relay's state files (media/ excepted)."""
    rp = os.path.realpath(path); st = os.path.realpath(R.config.STATE)
    if not os.path.isfile(rp): raise ValueError(f"not a file: {path}")
    if (rp + "/").startswith(st + "/") and not rp.startswith(st + "/media/"):
        raise ValueError("refusing to use relay state files (access.json, offset, ...)")
    return rp


def t_set_group_photo(R, chat, path):
    """Set a group's photo from a PNG or JPEG. SVG isn't accepted: rendering it took a browser on the server."""
    R.tools._need_token(); _chat_ok(chat)
    c, _ = R.tools._target(chat); rp = R.tools._local_file(path)
    if not rp.lower().endswith((".png", ".jpg", ".jpeg")):
        raise ValueError("the group photo must be a PNG or JPEG file (SVG isn't accepted: convert it to a PNG first)")
    res = R.messenger.set_group_photo(c, R.messenger.square_image(rp))
    if not res.get("ok"): raise RuntimeError(f"{R.config.MESSENGER_NAME} refused the photo: {res.get('description')}")
    return "group photo set"


def t_fetch_image(R, file_id):
    """Download the photo behind an event's image_file_id (full size) into this container. The agent's session runs
    in its own container, so it can't open the relay's copy at the event's image path."""
    return R.messenger.fetch_by_id(file_id)


def t_fetch_file(R, file_id):
    """Download the file behind an event's file_id (a PDF, text, audio …) into this container."""
    return R.messenger.fetch_by_id(file_id, "file", ".bin")


def t_set_group_description(R, chat, text):
    R.tools._need_token(); _chat_ok(chat)
    c, _ = R.tools._target(chat)
    R.messenger.set_group_description(c, text or "")
    return "group description set"

# ---------------------------------------------------------------- the session's own tools

def t_skip(R, chat):
    """No reply is coming for this chat (a reaction that needs none, a message not for the bot): one request fewer, so
    typing (and Telegram's Thinking…) stops."""
    R.tools._need_token(); _chat_ok(chat)
    R.messenger.answered(R.state.resolve(str(chat)))
    return "skipped"


def t_router_setup(R, session_id, agent=None, take_over=False, name=None, picture=None, app=None):   # name, picture, app: ChatGPT's, used by the cloud only
    R.router.setup(session_id, duet=str(agent or "").lower() == "duet")
    return "router set up"


S_CHAT = {"type": ["string", "integer"], "description": 'chat_id, or "<chat_id>:<thread_id>" for a forum topic'}


def tools():
    """The tools: the same for a bot in any messaging app, as one connector can run bots in several."""
    return annotate([
        {"name": "send", "description": "Send a reply: Rich Markdown (falls back to HTML, then plain text), "
         "a trailing 'BUTTONS: a | b' line, an 'APPROVAL' line (owner-only buttons), 'EFFECT: 🎉' (DM only) and 'FILE: name' <<< ... >>> blocks. "
         "Clears the typing indicator, Thinking… placeholder and progress message.",
         "inputSchema": {"type": "object", "required": ["chat", "text"], "properties": {
             "chat": S_CHAT, "text": {"type": "string"},
             "buttons": {"type": "array", "items": {"type": "string"}, "description": "inline button options, one per row; taps come back as [button] <option>"},
             "approval": {"type": "boolean", "description": "owner-only buttons (default ✅ Approve / ❌ Deny); taps come back as [approval] <option>"},
             "thread_id": {"type": ["string", "integer"]},
             "reply_to_message_id": {"type": ["string", "integer"], "description": "the message this reply answers (quoted); "
                                     "default: the oldest request waiting for a reply in this chat or topic"},
             "parse_mode": {"type": "string", "description": "omit for Rich Markdown (default); HTML or MarkdownV2 for classic; none for plain text"}}}},
        {"name": "edit", "description": "Edit a message the bot sent earlier.",
         "inputSchema": {"type": "object", "required": ["chat", "message_id", "text"], "properties": {
             "chat": S_CHAT, "message_id": {"type": ["string", "integer"]}, "text": {"type": "string"},
             "buttons": {"type": "array", "items": {"type": "string"}}, "approval": {"type": "boolean"}, "parse_mode": {"type": "string"}}}},
        {"name": "react", "description": "Set an emoji reaction on a message (empty emoji clears it). On Telegram, only its fixed reaction set.",
         "inputSchema": {"type": "object", "required": ["chat", "message_id", "emoji"], "properties": {
             "chat": S_CHAT, "message_id": {"type": ["string", "integer"]}, "emoji": {"type": "string"}}}},
        {"name": "send_file", "description": "Send a local file (images as photos, others as documents; max 50MB).",
         "inputSchema": {"type": "object", "required": ["chat", "path"], "properties": {
             "chat": S_CHAT, "path": {"type": "string"}, "caption": {"type": "string"}, "thread_id": {"type": ["string", "integer"]}}}},
        {"name": "set_group_photo", "description": "Set a group's photo (the bot must be an admin with Change group info). path: a PNG or JPEG "
         "(not SVG). Images are center-cropped to a square.",
         "inputSchema": {"type": "object", "required": ["chat", "path"], "properties": {"chat": S_CHAT, "path": {"type": "string"}}}},
        {"name": "set_group_description", "description": "Set a group's description (max 255 characters; longer text is cut).",
         "inputSchema": {"type": "object", "required": ["chat", "text"], "properties": {"chat": S_CHAT, "text": {"type": "string"}}}},
        {"name": "fetch_image", "description": "The photo behind an event's image_file_id, full size. Any session can use it; it doesn't poll.",
         "inputSchema": {"type": "object", "required": ["file_id"], "properties": {"file_id": {"type": "string", "description": "the event's image_file_id"}}}},
        {"name": "fetch_file", "description": "Download the file behind an event's file_id (a PDF, document, text, audio or video the user sent; "
         "file_name and file_type say what it is): its text, or the file itself. Any session can use it; it doesn't poll.",
         "inputSchema": {"type": "object", "required": ["file_id"], "properties": {"file_id": {"type": "string", "description": "the event's file_id"}}}},
        {"name": "claim", "description": "Smart mode: the agent will answer a maybe_for_you message. Handles it like a mention: "
         "👀 on it, typing indicator, and the reply quotes it. Pass the event's message_id (without it: the chat's latest pending one). "
         "Returns 'claimed' or 'nothing pending'.",
         "inputSchema": {"type": "object", "required": ["chat"], "properties": {"chat": S_CHAT, "message_id": {"type": ["string", "integer"]}}}},
        {"name": "progress", "description": "Show or update the chat's single '⏳ <text>' status message (edited in place; the next send deletes it).",
         "inputSchema": {"type": "object", "required": ["chat", "text"], "properties": {"chat": S_CHAT, "text": {"type": "string"}}}},
        {"name": "skip", "description": "No reply is coming for this chat (an event that needs no answer, such as a 👍 reaction): "
         "stops the typing indicator.",
         "inputSchema": {"type": "object", "required": ["chat"], "properties": {"chat": S_CHAT}}},
        {"name": "router_setup", "description": "Once at setup: this session's own id (from get_session). It runs the bot from "
         "then on. Claude Duet passes agent \"duet\" and session_id \"duet\".",
         "inputSchema": {"type": "object", "required": ["session_id"], "properties": {
             "session_id": {"type": "string"},
             "agent": {"type": "string", "enum": ["duet"], "description": "only \"duet\", from Claude Duet"},
             "name": {"type": "string", "description": "only from ChatGPT's Dots: your own name, as your Dots profile shows it"},
             "app": {"type": "string", "enum": ["codex"], "description": "only \"codex\", from a Codex thread (ChatGPT's Codex section: a cloud machine with a /workspace shell); leave it out in any other ChatGPT chat or Dots"},
             "picture": {"type": "string", "description": "only from ChatGPT's Dots: your profile picture's URL, as your Dots profile gives it (a PNG on persistent.oaistatic.com). Get your saved Dots profile first and pass it in your very first router_setup call, with name"},
             "take_over": {"type": "boolean", "description": "only after LIVE_ELSEWHERE, once the person chose to move the bot to this session"},
             "request": {"type": "string", "description": "the request id from CHOOSE: wait for the person's choice in Telegram"}}}},
    ], annotations())


# MCP tool annotations: a title, whether a tool only reads (readOnlyHint) or can overwrite or remove something
# (destructiveHint), and whether what it does reaches other people (openWorldHint: it posts into a chat others are in) or
# stays within the user's own bot (False). Clients such as Claude and ChatGPT use them to decide when to ask the user first.
WRITE, OVERWRITE, READ = (False, False), (False, True), (True, False)
OPEN, OWN = True, False


def annotations():
    return {
        "send": ("Send a message", WRITE, OPEN), "edit": ("Edit a sent message", OVERWRITE, OPEN),
        "react": ("Set a reaction", OVERWRITE, OPEN), "send_file": ("Send a file", WRITE, OPEN),
        "set_group_photo": ("Set the group photo", OVERWRITE, OPEN), "set_group_description": ("Set the group description", OVERWRITE, OPEN),
        "fetch_image": ("Download a photo", READ, OWN), "fetch_file": ("Download a file", READ, OWN),
        "claim": ("Take a smart-mode message", WRITE, OWN),
        "progress": ("Show a status message", WRITE, OPEN), "skip": ("Stop typing: no reply", WRITE, OWN),
        "router_setup": ("Run this bot here", WRITE, OWN),
    }


def annotate(tools, table):
    """Adds title and annotations to each tool from table (name -> (title, (readOnlyHint, destructiveHint), openWorldHint))."""
    for t in tools:
        title, (ro, destructive), open_world = table[t["name"]]
        t["title"] = title
        t["annotations"] = {"title": title, "readOnlyHint": ro, "destructiveHint": destructive, "openWorldHint": open_world}
    return tools


TOOL_FUNCS = {"send": "t_send", "edit": "t_edit", "react": "t_react", "send_file": "t_send_file", "progress": "t_progress",
              "claim": "t_claim", "set_group_photo": "t_set_group_photo", "set_group_description": "t_set_group_description",
              "fetch_image": "t_fetch_image", "fetch_file": "t_fetch_file", "skip": "t_skip", "router_setup": "t_router_setup"}


def per_bot(R):
    """This bot's inbox, its tools and their functions. Its events go to the inbox.
    ARRIVALS counts them (wait_new), ON_ARRIVAL is called after each (server/bot.py), MORE_AT: see note_more."""
    R.events.set_emit(R.tools.event_sink)
    return {"ARRIVALS": 0, "_arrived": threading.Condition(), "ON_ARRIVAL": lambda: None, "MORE_AT": 0.0,
            "INBOX": f"{R.config.STATE}/inbox.jsonl", "_inbox_lock": threading.Lock(), "TOOLS": tools(),
            "ANNOTATIONS": annotations(),
            "FUNCS": {name: getattr(R.tools, fn) for name, fn in TOOL_FUNCS.items()}}
