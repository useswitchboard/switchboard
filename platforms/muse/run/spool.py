"""Muse's event spool: where the poller leaves Telegram events for the Muse hooks to pick up.

Muse has no inbound webhook. A hook (a bash script Muse polls every 5 s) wakes an agent when a queue has new files:

    <state dir>/muse/q/<queue>/<ns time>.json      one event: {"event": {...}, "route": {...}}
    <state dir>/muse/done/<queue>/                 the last events taken (kept for debugging, capped)

<queue> is "switchboard" (the main chat: the owner's DM, and every chat without its own side chat yet) or the hook
id of a chat's side chat ("sb-<chat id>", "-" spelled "n"), which is also the name of that chat's hook. The poller
writes; `cli.py take <queue>` reads and moves; `run/hook.sh` only looks. Nothing here talks to Telegram.

/new in a chat that has a side chat holds that chat's messages until its new side chat exists, so none reaches the
old one meanwhile:
    <state dir>/muse/renewing/<chat>               written on /new; `cli.py route set` removes it (stale after RENEW_TTL)
    <state dir>/muse/q/hold-<chat>/                the held messages; no hook watches it, route set moves them over
"""
import json, os, re, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
MAIN = "switchboard"
KEEP_DONE = 50
RENEW_TTL = 900   # seconds: a /new the main chat never finished stops holding the chat's messages after this
HOOK_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def state_dir():
    return os.environ.get("RELAY_STATE_DIR", ROOT)


def base(*parts):
    return os.path.join(state_dir(), "muse", *parts)


def hook_id(chat):
    """The queue and hook id of a chat's side chat: sb-<chat id>, with the minus sign spelled n (hook ids are [a-z0-9_-])."""
    chat = str(chat).split(":", 1)[0].strip()
    if not re.fullmatch(r"-?\d+", chat): raise ValueError(f"not a chat id: {chat!r}")
    return "sb-" + chat.replace("-", "n")


def hold_id(chat):
    """The queue that holds a chat's messages between /new and its new side chat: hold-<chat id>."""
    return "hold-" + hook_id(chat)[3:]


def set_renewing(chat):
    p = base("renewing", str(chat)); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()


def renewing(chat):
    """True while a /new for this chat waits for its new side chat (route set clears it; it expires after RENEW_TTL)."""
    try: return time.time() - os.path.getmtime(base("renewing", str(chat))) < RENEW_TTL
    except OSError: return False


def clear_renewing(chat):
    try: os.remove(base("renewing", str(chat)))
    except FileNotFoundError: pass


def chat_of_queue(queue):
    """The chat id a side-chat queue serves, or None for the main queue."""
    if not queue.startswith("sb-"): return None
    return queue[3:].replace("n", "-")


def _check(queue):
    if not HOOK_ID.match(queue or ""): raise ValueError(f"bad queue name {queue!r}")
    return queue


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
    old = sorted(os.listdir(dst))[:-KEEP_DONE]
    for n in old:
        try: os.remove(os.path.join(dst, n))
        except OSError: pass


def move(src_queue, dst_queue, chat):
    """Move the waiting records of one chat from one queue to another (a new side chat takes over its events)."""
    moved = 0
    for n, rec in pending(src_queue):
        if str((rec.get("event") or {}).get("chat_id")) != str(chat): continue
        d = base("q", _check(dst_queue)); os.makedirs(d, exist_ok=True)
        os.replace(base("q", src_queue, n), os.path.join(d, n)); moved += 1
    return moved


def drop(queue):
    """Forget a queue and everything waiting in it (the chat was removed)."""
    import shutil
    for kind in ("q", "done"):
        shutil.rmtree(base(kind, _check(queue)), ignore_errors=True)
