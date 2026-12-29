"""Each chat's recent conversation, for the one session that answers every chat of a bot (server/connector/router.py). It serves
every chat at once, and its own context gets compacted (or, in Claude Duet, replaced every few hours), so it has no
reliable history per chat of its own: next_events hands it this. Not for an agent that keeps the chats itself: a Grok Bot that answers
from its own conversation (server/agents/grokbot/sink.py) turns it off for its bot (KEPT).

    <state dir>/history/<key>.jsonl     one line per message: {"t", "from", "text"}; "you" is the bot
"""
import json, os, time

from server.storage import state

KEEP = 40          # entries kept per chat
SHOW = 20          # entries shown
SHOW_CHARS = 8000  # and at most this much text


def _path(R, key):
    if not state.valid_key(key): raise ValueError(f"not a chat key: {key!r}")
    return R.state.path(os.path.join("history", str(key).replace("-", "n").replace(":", "_") + ".jsonl"))


def per_bot(R):
    """KEPT: whether this bot's chats are kept here, and handed to its agent."""
    return {"KEPT": True}


def remember(R, key, who, text):
    """Add a message to a chat's recent conversation (who: the sender's name, or "you" for the bot)."""
    if not R.history.KEPT: return
    p = R.history._path(key); os.makedirs(os.path.dirname(p), exist_ok=True)
    entry = {"t": int(time.time()), "from": str(who), "text": str(text)[:2000]}
    try:
        with open(p, encoding="utf-8") as f: lines = f.read().splitlines()
    except FileNotFoundError: lines = []
    _write(p, (lines + [json.dumps(entry, ensure_ascii=False)])[-KEEP:])


def _write(p, lines):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write("".join(l + "\n" for l in lines))
    os.replace(tmp, p)


def take_back(R, key, who, text):
    """Undo remember: that message didn't reach the agent. The newest one that says this goes."""
    if not R.history.KEPT: return
    p = R.history._path(key)
    try:
        with open(p, encoding="utf-8") as f: lines = f.read().splitlines()
        i = next(i for i in range(len(lines) - 1, -1, -1) if (e := json.loads(lines[i])).get("from") == str(who) and e.get("text") == str(text)[:2000])
    except (OSError, ValueError, StopIteration): return
    _write(p, lines[:i] + lines[i + 1:])


def recent(R, key):
    """The chat's recent conversation, oldest first: at most SHOW entries and SHOW_CHARS of text."""
    try:
        with open(R.history._path(key), encoding="utf-8") as f: rows = [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError): return []
    out, size = [], 0
    for e in reversed(rows[-SHOW:]):
        size += len(e.get("text", ""))
        if out and size > SHOW_CHARS: break
        out.append({"from": e.get("from"), "text": e.get("text")})
    return out[::-1]


def forget(R, key):
    try: os.remove(R.history._path(key))
    except (FileNotFoundError, ValueError): pass


def forget_chat(R, chat):
    """Every history of a chat: its own and its topics'."""
    d = R.state.path("history")
    prefix = str(chat).replace("-", "n")
    try: names = os.listdir(d)
    except FileNotFoundError: return
    for n in names:
        if n == prefix + ".jsonl" or n.startswith(prefix + "_"):
            try: os.remove(os.path.join(d, n))
            except FileNotFoundError: pass


def move_chat(R, old, new):
    """A group became a supergroup: its history (topics included) carries on under the new chat id."""
    folder = R.state.path("history")
    o, n = (str(x).replace("-", "n") for x in (old, new))
    for f in (os.listdir(folder) if os.path.isdir(folder) else []):
        if not (f == o + ".jsonl" or f.startswith(o + "_")): continue
        dst = os.path.join(folder, n + f[len(o):])
        try:
            if not os.path.exists(dst): os.replace(os.path.join(folder, f), dst)
        except OSError: pass
