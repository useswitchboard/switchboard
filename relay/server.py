"""The relay's tools for one bot: Telegram (or WhatsApp) reply tools for every platform, and the Claude router's tools.

All Telegram behaviour is the relay package's own code (handler, telegram, access, ...). This file adds:

* Tools: send, edit, react, send_file, progress, claim, set_group_photo, set_group_description, fetch_image, fetch_file,
  and the Claude router's forward_worker_message, route_set, route_replace, worker_lost, router_setup and size_check.
* The event sink: every event is appended to $RELAY_STATE_DIR/inbox.jsonl as one JSON line, which the cloud's
  next_events turns into the router's tool calls (platforms/claude/run/wait.py).

Switchboard Cloud loads one copy of this module per bot (cloud/tenant.py) and serves its FUNCS and TOOLS on its
connector. The tests also drive it through a stdio MCP server (tests/harness/server.py).

Stdlib only. Never prints or logs the bot token.
"""
import json, os, threading

from relay import events, router, state
from relay.config import MESSENGER, TOKEN_NAME
from relay.messenger import M, NAME  # (relay.telegram, or relay.whatsapp with RELAY_MESSENGER=whatsapp)
from relay.config import STATE, TOKEN, describe, redact as red

INBOX = f"{STATE}/inbox.jsonl"
_inbox_lock = threading.Lock()


def inbox_write(d):
    """Append one event as a JSON line to inbox.jsonl, for wait.py."""
    with _inbox_lock, open(INBOX, "a") as f:
        f.write(red(json.dumps(d)) + "\n"); f.flush()


def event_sink(d, u):
    """events.emit() sink: one inbox.jsonl line."""
    inbox_write(d)

# ---------------------------------------------------------------- tools (thin wrappers over relay)

def _need_token():
    if not TOKEN: raise RuntimeError(f"{TOKEN_NAME} is not set")


def _chat_ok(chat, thread_id=None):
    """Every tool's chat: a chat id, or "<chat_id>:<thread_id>". It names files in the state dir (progress/, stopped/,
    quote/ …), so anything else (e.g. "../access.json") is refused before it gets near a path."""
    state._need(state.valid_key(chat), 'chat (<chat_id> or "<chat_id>:<thread_id>")', chat)
    if thread_id not in (None, "") and not str(thread_id).isdigit(): state._need(False, "thread_id", thread_id)


def _target(chat, thread_id=None):
    chat = state.resolve(chat); th = None   # a migrated group's old id -> its supergroup's id
    if ":" in chat: chat, th = chat.split(":", 1)
    return chat, (str(thread_id) if thread_id else th)


def t_send(chat, text, buttons=None, thread_id=None, reply_to_message_id=None, parse_mode=None, approval=False):
    _need_token(); _chat_ok(chat, thread_id)
    c, th = _target(chat, thread_id)
    if state.chat_of(chat) != c: reply_to_message_id = None   # a message id from the old (migrated) chat
    text = text or ""
    if approval and not any(ln.strip() == "APPROVAL" for ln in text.split("\n")): text = text.rstrip("\n") + "\nAPPROVAL"
    if buttons: text = text.rstrip("\n") + "\nBUTTONS: " + " | ".join(str(b).replace("|", "/") for b in buttons)
    ids = M.send(f"{c}:{th}" if th else c, text, reply_to=reply_to_message_id, parse_mode=parse_mode)
    if not ids: return M.STOPPED   # a late reply to work the user stopped: dropped, and that's not an error
    router.remember_reply(f"{c}:{th}" if th else c, text)
    return f"sent {len(ids)} message(s), message_id={','.join(str(i) for i in ids)}"


def t_edit(chat, message_id, text, buttons=None, parse_mode="HTML", approval=False):
    _need_token(); _chat_ok(chat)
    c = state.chat_of(chat)   # message ids belong to one chat: never redirected to a migrated group's new id
    M.edit_message(c, int(message_id) if MESSENGER == "telegram" else str(message_id), text, buttons=buttons, approval=approval, parse_mode=parse_mode)
    return "edited"


def t_react(chat, message_id, emoji):
    _need_token(); _chat_ok(chat)
    c = state.chat_of(chat)
    r = M.react(c, int(message_id) if MESSENGER == "telegram" else str(message_id), emoji)
    if isinstance(r, str): return r
    return "reacted"


def t_progress(chat, text):
    _need_token(); _chat_ok(chat)
    return "ok" if M.progress(state.resolve(chat), (text or "").strip()) else M.STOPPED


def t_claim(chat, message_id=None):
    _need_token(); _chat_ok(chat)
    return "claimed" if M.claim(str(chat), message_id=message_id) else "nothing pending"


def t_send_file(chat, path, caption=None, thread_id=None):
    _need_token(); _chat_ok(chat, thread_id)
    c, th = _target(chat, thread_id)
    rp = _local_file(path)
    if os.path.getsize(rp) > 50 * 1024 * 1024: raise ValueError("file larger than 50MB")
    return M.send_file(f"{c}:{th}" if th else c, rp, caption)


def _local_file(path):
    """A readable local file outside the relay's state files (media/ excepted)."""
    rp = os.path.realpath(path); st = os.path.realpath(STATE)
    if not os.path.isfile(rp): raise ValueError(f"not a file: {path}")
    if (rp + "/").startswith(st + "/") and not rp.startswith(st + "/media/"):
        raise ValueError("refusing to use relay state files (access.json, offset, ...)")
    return rp


def t_set_group_photo(chat, path):
    """Set a group's photo from a PNG or JPEG. SVG isn't accepted: rendering it took a browser on the server."""
    _need_token(); _chat_ok(chat)
    c, _ = _target(chat); rp = _local_file(path)
    if not rp.lower().endswith((".png", ".jpg", ".jpeg")):
        raise ValueError("the group photo must be a PNG or JPEG file (SVG isn't accepted: convert it to a PNG first)")
    res = M.set_group_photo(c, M.square_image(rp))
    if not res.get("ok"): raise RuntimeError(f"{NAME} refused the photo: {res.get('description')}")
    return "group photo set"


def t_fetch_image(file_id):
    """Download the photo behind an event's image_file_id (full size) into this container. Worker sessions run in
    their own containers, so they can't open the router's copy at the event's image path."""
    return M.fetch_by_id(file_id)


def t_fetch_file(file_id):
    """Download the file behind an event's file_id (a PDF, text, audio …) into this container."""
    return M.fetch_by_id(file_id, "file", ".bin")


def t_set_group_description(chat, text):
    _need_token(); _chat_ok(chat)
    c, _ = _target(chat)
    M.set_group_description(c, text or "")
    return "group description set"

# ---------------------------------------------------------------- the Claude router's tools (decisions live in relay/router.py)

def t_forward_worker_message(text):
    """A worker's whole message, unchanged: REPLY/PROGRESS go to the chat, CLAIM claims a smart-mode message, SKIP
    does nothing, SUMMARY starts a successor, GROUPPHOTO/GROUPDESC are applied. Only chats with a route can be answered."""
    _need_token()
    kind, arg, body = router.parse_worker_message(text)
    if kind == "SKIP":
        if arg:   # no reply is coming: one request fewer, so typing (and Telegram's Thinking…) stops
            try: M.answered(router.check_target(arg))
            except Exception: pass
        return "skipped"
    if kind == "SUMMARY": return router.render(router.successor(arg, body))
    target = router.check_target(arg)
    moved = state.chat_of(target) != state.chat_of(arg)   # the group was migrated: old message ids don't apply
    if kind == "REPLY":
        mid, body = router.split_claim(body)
        if moved: mid = None
        if not body.strip(): raise ValueError("the REPLY has no text. Nothing was sent.")
        return t_send(target, body, reply_to_message_id=mid)
    if kind == "PROGRESS":
        return t_progress(target, body.strip() or "working…")
    if kind == "CLAIM":
        return "nothing pending" if moved else t_claim(target, (body.split() or [None])[0])
    chat = state.chat_of(target)
    try:
        if kind == "GROUPPHOTO":
            _, files = M.extract_files(body)
            pic = next(((n, d) for n, d in files if n.lower().endswith((".png", ".jpg", ".jpeg"))), None)
            if not pic: raise ValueError("no FILE: photo.png base64 block (the photo must be a PNG or JPEG)")
            os.makedirs(f"{STATE}/media", exist_ok=True)
            path = f"{STATE}/media/groupphoto-{chat}{os.path.splitext(pic[0])[1].lower()}"
            open(path, "wb").write(pic[1])
            t_set_group_photo(chat, path)
            M.send(target, "🖼️ New group photo set.", claim_pending=False)
            return "group photo set"
        desc = body.strip()
        if not desc: raise ValueError("no description text")
        t_set_group_description(chat, desc)
        M.send(target, "📝 New group description set.", claim_pending=False)
        return "group description set"
    except Exception as e:
        what = "group photo" if kind == "GROUPPHOTO" else "group description"
        M.send(target, f"Couldn't set the {what}: {describe(e)[:150]}", claim_pending=False)
        return f"failed, and the group was told: {describe(e)}"


def t_route_set(key, session_id, title=""):
    state.set_route(key, session_id, title)
    return f"route {key} -> {session_id}"


def t_route_replace(old, new):
    keys = state.replace_id(old, new)
    return f"moved {len(keys)} route(s) to {new}" if keys else f"no route used {old}"


def t_worker_lost(session_id, message=None):
    acts = router.worker_lost(session_id, message)
    return router.render(acts) if acts else "dropped its routes; the chat's next message starts a fresh worker"


def t_router_setup(session_id, agent=None, take_over=False):
    acts = router.setup(session_id, solo=str(agent or "").lower() == "duet")
    return router.render(acts) if acts else "router set up"


def t_size_check(results):
    return router.render(router.size_check(results))


S_CHAT = {"type": ["string", "integer"], "description": 'chat_id, or "<chat_id>:<thread_id>" for a forum topic'}
TOOLS = [
    {"name": "send", "description": f"Send a {NAME} reply: Rich Markdown (falls back to HTML, then plain text), "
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
    # The Claude router's tools: the router runs what wait.py prints; these keep the decisions and the route file in code.
    {"name": "forward_worker_message", "description": "Router only. Pass a worker session's whole message, unchanged. REPLY <target> and PROGRESS <target> "
     f"go to {NAME} (only chats with a route), SKIP sends nothing, GROUPPHOTO/GROUPDESC are applied to the group, and SUMMARY returns ACTIONS (routing data, as from next_events).",
     "inputSchema": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string", "description": "the worker's message, exactly as received"}}}},
    {"name": "route_set", "description": "Router only. Save the worker session for a chat key, after create_session (wait.py prints this call).",
     "inputSchema": {"type": "object", "required": ["key", "session_id"], "properties": {
         "key": {"type": "string"}, "session_id": {"type": "string"}, "title": {"type": "string"}}}},
    {"name": "route_replace", "description": "Router only. Point every chat that used worker `old` at worker `new` (after a size check).",
     "inputSchema": {"type": "object", "required": ["old", "new"], "properties": {"old": {"type": "string"}, "new": {"type": "string"}}}},
    {"name": "worker_lost", "description": "Router only. A send_message to a worker failed (archived or gone): drops its routes and, "
     "given the message that failed, returns ACTIONS that create a fresh worker with it.",
     "inputSchema": {"type": "object", "required": ["session_id"], "properties": {"session_id": {"type": "string"}, "message": {"type": "string"}}}},
    {"name": "router_setup", "description": "Router only, once at setup: this router's own session id (from get_session). "
     "May return ACTIONS (after a handoff: tell the workers their new router). Claude Duet passes agent \"duet\" and "
     "session_id \"duet\": it answers every chat itself.",
     "inputSchema": {"type": "object", "required": ["session_id"], "properties": {
         "session_id": {"type": "string"},
         "agent": {"type": "string", "enum": ["duet"], "description": "only \"duet\", from Claude Duet: no worker sessions"},
         "take_over": {"type": "boolean", "description": "only after LIVE_ELSEWHERE, once the person chose to move the bot to this session"}}}},
    {"name": "size_check", "description": "Router only. The get_session results for the workers wait.py listed, unchanged. Returns ACTIONS: "
     "summary requests for idle workers whose context is too large.",
     "inputSchema": {"type": "object", "required": ["results"], "properties": {"results": {"type": "array", "items": {}}}}},
]
# MCP tool annotations: a title, and whether a tool only reads (readOnlyHint) or can overwrite or remove something
# (destructiveHint). Clients such as Claude use them to decide when to ask the user first.
WRITE, OVERWRITE, READ = (False, False), (False, True), (True, False)
ANNOTATIONS = {
    "send": (f"Send a {NAME} message", WRITE), "edit": ("Edit a sent message", OVERWRITE),
    "react": ("Set a reaction", OVERWRITE), "send_file": ("Send a file", WRITE),
    "set_group_photo": ("Set the group photo", OVERWRITE), "set_group_description": ("Set the group description", OVERWRITE),
    "fetch_image": ("Download a photo", READ), "fetch_file": ("Download a file", READ),
    "claim": ("Take a smart-mode message", WRITE),
    "progress": ("Show a status message", WRITE), "forward_worker_message": ("Pass on a worker's message", WRITE),
    "route_set": ("Save a chat's worker", WRITE), "route_replace": ("Move chats to another worker", OVERWRITE),
    "worker_lost": ("Drop a lost worker", OVERWRITE), "router_setup": ("Set up the router", WRITE),
    "size_check": ("Check worker sizes", READ),
}


def annotate(tools, table):
    """Adds title and annotations to each tool from table (name -> (title, (readOnlyHint, destructiveHint)))."""
    for t in tools:
        title, (ro, destructive) = table[t["name"]]
        t["title"] = title
        t["annotations"] = {"title": title, "readOnlyHint": ro} if ro else {"title": title, "readOnlyHint": False, "destructiveHint": destructive}
    return tools


annotate(TOOLS, ANNOTATIONS)
FUNCS = {"send": t_send, "edit": t_edit, "react": t_react, "send_file": t_send_file, "progress": t_progress, "claim": t_claim,
         "set_group_photo": t_set_group_photo, "set_group_description": t_set_group_description, "fetch_image": t_fetch_image, "fetch_file": t_fetch_file,
         "forward_worker_message": t_forward_worker_message,
         "route_set": t_route_set, "route_replace": t_route_replace, "worker_lost": t_worker_lost, "router_setup": t_router_setup, "size_check": t_size_check}


events.set_emit(event_sink)
