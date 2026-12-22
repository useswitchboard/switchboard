"""Muse's event spool: where the sink leaves Telegram events for the Muse hooks to pick up, and each chat's recent
conversation.

Muse has no inbound webhook. A hook (a bash script Muse polls every 5 s) starts a worker agent when its queue has new
files; the worker relays them (SB queue) to the bot's Muse chat, which answers on Telegram.
One bot is one agent: the bot has one lane (LANE), watched by one relay hook, for every chat of the bot.
A new Telegram chat needs no agent to set it up:

    <state dir>/muse/q/<lane>/<ns time>.json       one event: {"event": {...}}
    <state dir>/muse/busy/<lane>                   a worker is answering this lane: the hook doesn't start another
                                                   (stale after BUSY_TTL, so a worker that died is replaced)
    <state dir>/muse/active/<lane>                 the chats that worker took (their typing stops when it's done)
    <state dir>/muse/history/<chat>.jsonl          older setups only, whose workers answer and have no memory of the
                                                   chat: its recent messages and the bot's replies, for `take`. A bot
                                                   its Muse chat answers has none: the Muse remembers by itself

The sink writes events; `take` (cli.py) reads and moves them; the hooks' bell (server/agents/muse/__init__.py) only looks.
Nothing here talks to Telegram.
"""
import json, os, re, shutil, time

LANE = "switchboard-1"   # the bot's one lane (its hook's bell asks about it). Setups before one lane per bot had
LANES = [LANE]           # switchboard-2 and -3 too: their hooks now hear "no such lane", and old events move here
KEEP_HISTORY = 40          # entries kept per chat (older setups)
SHOW_HISTORY = 20          # entries `take` shows
SHOW_CHARS = 8000          # and at most this much text
BUSY_TTL = 180             # seconds
HOOK_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def state_dir(R):
    return R.config.STATE


def base(R, *parts):
    return os.path.join(R.spool.state_dir(), "muse", *parts)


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


# ---------------------------------------------------------------- the lane

def lane_of(chat):
    """The lane that answers a chat: the bot's one lane."""
    chat_key(chat)
    return LANE


def merge_old_lanes(R):
    """Events still waiting in a lane from before one lane per bot move to LANE. Returns how many."""
    n = 0
    try: old = [d for d in os.listdir(R.spool.base("q")) if d != LANE and HOOK_ID.match(d)]
    except FileNotFoundError: return 0
    for d in old:
        for name, rec in R.spool.pending(d):
            R.spool.put(LANE, rec)
            try: os.remove(R.spool.base("q", d, name)); n += 1
            except FileNotFoundError: pass
    try: os.remove(R.spool.base("lanes.json"))
    except FileNotFoundError: pass
    return n


# ---------------------------------------------------------------- queues

def put(R, queue, record):
    """Write one record to a queue, atomically (the hook never sees a half-written file)."""
    d = R.spool.base("q", _check(queue)); os.makedirs(d, exist_ok=True)
    name = f"{time.time_ns()}.json"
    tmp = os.path.join(d, "." + name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(record, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, name))
    return name


def pending(R, queue):
    """[(file name, record)] waiting in a queue, oldest first. An unreadable file is skipped (and left in place)."""
    d = R.spool.base("q", _check(queue)); out = []
    try: names = sorted(n for n in os.listdir(d) if n.endswith(".json") and not n.startswith("."))
    except FileNotFoundError: return out
    for n in names:
        try:
            with open(os.path.join(d, n), encoding="utf-8") as f: out.append((n, json.load(f)))
        except (OSError, ValueError): continue
    return out


def done(R, queue, names):
    """Delete taken files: the Muse has them now."""
    for n in names:
        try: os.remove(R.spool.base("q", _check(queue), n))
        except FileNotFoundError: pass


def drop_taken(R):
    """Delete the copies of taken events that were kept for debugging before."""
    shutil.rmtree(R.spool.base("done"), ignore_errors=True)


def drop_chat(R, chat):
    """Throw away a chat's waiting events (/stop, an older setup's /new, or the bot left it). Returns how many."""
    chat = chat_key(chat); n = 0
    for lane in LANES:
        for name, rec in R.spool.pending(lane):
            if str((rec.get("event") or {}).get("chat_id")) == chat:
                try: os.remove(R.spool.base("q", lane, name)); n += 1
                except FileNotFoundError: pass
    return n


def waiting_for(R, chat):
    chat = chat_key(chat)
    return any(str((rec.get("event") or {}).get("chat_id")) == chat for lane in LANES for _, rec in R.spool.pending(lane))


# ---------------------------------------------------------------- busy lanes

def set_busy(R, lane, chats):
    _write_json(R.spool.base("active", _check(lane)), sorted(set(chats) | set(R.spool.active(lane))))
    p = R.spool.base("busy", lane); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()


def active(R, lane):
    try:
        with open(R.spool.base("active", _check(lane)), encoding="utf-8") as f: return list(json.load(f))
    except (OSError, ValueError): return []


def clear_busy(R, lane):
    """The lane's worker is done. Returns the chats it had taken."""
    chats = R.spool.active(lane)
    for p in (R.spool.base("busy", _check(lane)), R.spool.base("active", lane)):
        try: os.remove(p)
        except FileNotFoundError: pass
    return chats


# ---------------------------------------------------------------- history

def _history_path(R, chat):
    return R.spool.base("history", chat_key(chat).replace("-", "n") + ".jsonl")


def remember(R, chat, who, text, **extra):
    """Add a message to a chat's recent conversation (who: the sender's name, or "you" for the bot)."""
    p = R.spool._history_path(chat); os.makedirs(os.path.dirname(p), exist_ok=True)
    entry = dict({"t": int(time.time()), "from": who, "text": str(text)[:2000]}, **{k: v for k, v in extra.items() if v})
    lines = []
    try:
        with open(p, encoding="utf-8") as f: lines = f.read().splitlines()
    except FileNotFoundError: pass
    lines = (lines + [json.dumps(entry, ensure_ascii=False)])[-KEEP_HISTORY:]
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write("\n".join(lines) + "\n")
    os.replace(tmp, p)


def history(R, chat):
    """The chat's recent conversation, oldest first: at most SHOW_HISTORY entries and SHOW_CHARS of text."""
    try:
        with open(R.spool._history_path(chat), encoding="utf-8") as f: rows = [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError): return []
    out, size = [], 0
    for e in reversed(rows[-SHOW_HISTORY:]):
        size += len(e.get("text", ""))
        if out and size > SHOW_CHARS: break
        out.append({k: v for k, v in e.items() if k != "t"})
    return out[::-1]


def forget_history(R, chat):
    try: os.remove(R.spool._history_path(chat))
    except FileNotFoundError: pass


def forget_all_history(R):
    """Every chat's history: the bot's Muse chat answers now, and remembers by itself."""
    shutil.rmtree(R.spool.base("history"), ignore_errors=True)
