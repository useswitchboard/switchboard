"""Muse's event spool: where the sink leaves Telegram events for the Muse hooks to pick up, and each chat's recent
conversation.

Muse has no inbound webhook. A hook (a bash script Muse polls every 5 s) starts a worker agent when its queue has new
files, and the worker answers on Telegram itself, then ends silently (nothing is posted in the user's Muse chats).
The hooks are a fixed set of lanes, made once at setup, so a new Telegram chat needs no agent to set it up:

    <state dir>/muse/lanes.json                    {chat id: lane}: each chat keeps one lane (fewest chats first)
    <state dir>/muse/q/<lane>/<ns time>.json       one event: {"event": {...}}
    <state dir>/muse/done/<lane>/                  the last events taken (kept for debugging, capped)
    <state dir>/muse/busy/<lane>                   a worker is answering this lane: the hook doesn't start another
                                                   (stale after BUSY_TTL, so a worker that died is replaced)
    <state dir>/muse/active/<lane>                 the chats that worker took (their typing stops when it's done)
    <state dir>/muse/history/<chat>.jsonl          the chat's recent messages and the bot's replies: the workers have no
                                                   chat history of their own, so `take` hands them this

The sink writes events; `take` (run/cli.py) reads and moves them; the hooks' bell (cloud/muse.py) only looks.
Nothing here talks to Telegram.
"""
import json, os, re, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
LANES = [f"switchboard-{i}" for i in range(1, max(1, int(os.environ.get("RELAY_MUSE_LANES", "3"))) + 1)]
KEEP_DONE = 50
KEEP_HISTORY = 40          # entries kept per chat
SHOW_HISTORY = 20          # entries `take` shows
SHOW_CHARS = 8000          # and at most this much text
BUSY_TTL = 180             # seconds
HOOK_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def state_dir():
    return os.environ.get("RELAY_STATE_DIR", ROOT)


def base(*parts):
    return os.path.join(state_dir(), "muse", *parts)


def _check(queue):
    if not HOOK_ID.match(queue or ""): raise ValueError(f"bad queue name {queue!r}")
    return queue


def chat_key(chat):
    """The chat id alone (a topic "<chat>:<thread>" shares its chat's lane and history)."""
    chat = str(chat).split(":", 1)[0].strip()
    if not re.fullmatch(r"-?\d+", chat): raise ValueError(f"not a chat id: {chat!r}")
    return chat


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(value, f, ensure_ascii=False)
    os.replace(tmp, path)


# ---------------------------------------------------------------- lanes

def lanes():
    try:
        with open(base("lanes.json"), encoding="utf-8") as f: v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError): return {}


def lane_of(chat):
    """The lane that answers a chat: the one it already has, else the lane with the fewest chats."""
    chat = chat_key(chat); m = lanes()
    if m.get(chat) in LANES: return m[chat]
    load = {l: 0 for l in LANES}
    for l in m.values():
        if l in load: load[l] += 1
    m[chat] = min(LANES, key=lambda l: (load[l], LANES.index(l)))
    _write_json(base("lanes.json"), m)
    return m[chat]


def forget_lane(chat):
    m = lanes()
    if m.pop(chat_key(chat), None) is not None: _write_json(base("lanes.json"), m)


# ---------------------------------------------------------------- queues

def put(queue, record):
    """Write one record to a queue, atomically (the hook never sees a half-written file)."""
    d = base("q", _check(queue)); os.makedirs(d, exist_ok=True)
    name = f"{time.time_ns()}.json"
    tmp = os.path.join(d, "." + name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(record, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, name))
    return name


def pending(queue):
    """[(file name, record)] waiting in a queue, oldest first. An unreadable file is skipped (and left in place)."""
    d = base("q", _check(queue)); out = []
    try: names = sorted(n for n in os.listdir(d) if n.endswith(".json") and not n.startswith("."))
    except FileNotFoundError: return out
    for n in names:
        try:
            with open(os.path.join(d, n), encoding="utf-8") as f: out.append((n, json.load(f)))
        except (OSError, ValueError): continue
    return out


def done(queue, names):
    """Move taken files to done/<queue>/, keeping only the last KEEP_DONE."""
    src, dst = base("q", _check(queue)), base("done", queue); os.makedirs(dst, exist_ok=True)
    for n in names:
        try: os.replace(os.path.join(src, n), os.path.join(dst, n))
        except FileNotFoundError: pass
    for n in sorted(os.listdir(dst))[:-KEEP_DONE]:
        try: os.remove(os.path.join(dst, n))
        except OSError: pass


def drop_chat(chat):
    """Throw away a chat's waiting events (/stop, /new, or the bot left it). Returns how many."""
    chat = chat_key(chat); n = 0
    for lane in LANES:
        for name, rec in pending(lane):
            if str((rec.get("event") or {}).get("chat_id")) == chat:
                try: os.remove(base("q", lane, name)); n += 1
                except FileNotFoundError: pass
    return n


def waiting_for(chat):
    chat = chat_key(chat)
    return any(str((rec.get("event") or {}).get("chat_id")) == chat for lane in LANES for _, rec in pending(lane))


# ---------------------------------------------------------------- busy lanes

def set_busy(lane, chats):
    _write_json(base("active", _check(lane)), sorted(set(chats) | set(active(lane))))
    p = base("busy", lane); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()


def active(lane):
    try:
        with open(base("active", _check(lane)), encoding="utf-8") as f: return list(json.load(f))
    except (OSError, ValueError): return []


def clear_busy(lane):
    """The lane's worker is done. Returns the chats it had taken."""
    chats = active(lane)
    for p in (base("busy", _check(lane)), base("active", lane)):
        try: os.remove(p)
        except FileNotFoundError: pass
    return chats


# ---------------------------------------------------------------- history

def _history_path(chat):
    return base("history", chat_key(chat).replace("-", "n") + ".jsonl")


def remember(chat, who, text, **extra):
    """Add a message to a chat's recent conversation (who: the sender's name, or "you" for the bot)."""
    p = _history_path(chat); os.makedirs(os.path.dirname(p), exist_ok=True)
    entry = dict({"t": int(time.time()), "from": who, "text": str(text)[:2000]}, **{k: v for k, v in extra.items() if v})
    lines = []
    try:
        with open(p, encoding="utf-8") as f: lines = f.read().splitlines()
    except FileNotFoundError: pass
    lines = (lines + [json.dumps(entry, ensure_ascii=False)])[-KEEP_HISTORY:]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write("\n".join(lines) + "\n")
    os.replace(tmp, p)


def history(chat):
    """The chat's recent conversation, oldest first: at most SHOW_HISTORY entries and SHOW_CHARS of text."""
    try:
        with open(_history_path(chat), encoding="utf-8") as f: rows = [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError): return []
    out, size = [], 0
    for e in reversed(rows[-SHOW_HISTORY:]):
        size += len(e.get("text", ""))
        if out and size > SHOW_CHARS: break
        out.append({k: v for k, v in e.items() if k != "t"})
    return out[::-1]


def forget_history(chat):
    try: os.remove(_history_path(chat))
    except FileNotFoundError: pass
