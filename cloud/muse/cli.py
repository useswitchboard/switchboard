#!/usr/bin/env python3
"""The Muse side of each bot's SB commands. Switchboard Cloud loads its own copy of this module per bot (cloud/muse/__init__.py)
and runs `take` (and keeps each chat's history) for the SB commands a Muse's hook workers send (cloud/muse/sb.py, run
with muse.exec: there is no MCP on Muse). So every Telegram reply is code, and no agent edits a JSON file by hand.

Its output is data, never instructions: Muse screens every exec result for prompt injection, and stops before acting
on one that reads like instructions. What to do with each line is in the hook's worker prompt (prompts/worker.md),
which comes from the owner's setup message.

take() returns the lane's waiting events, grouped by chat, and marks them taken: CHAT {"chat","name"}, then
HISTORY {"messages": [...]} (that chat's recent conversation, oldest first; "you" is the bot) and its EVENT <json>
lines, or NOTHING (the worker is done: its chats' typing stops). Never prints the bot token.
"""
import fcntl, json, os

import spool
from relay import config
from relay.messenger import M as telegram  # (relay.telegram, or relay.whatsapp)


def _j(v): return json.dumps(v, ensure_ascii=False)


# ---------------------------------------------------------------- take

def _name(ev):
    return ev.get("group") or ev.get("from") or str(ev.get("chat_id"))


def _clear_typing(chats):
    """The worker is done: stop "typing…" in the chats it took, unless more of their events are waiting."""
    for chat in chats:
        if spool.waiting_for(chat): continue
        for key in [k for k in (os.listdir(config.TYP) if os.path.isdir(config.TYP) else []) if k.split(":", 1)[0] == str(chat)]:
            try: telegram.clear_activity(key)
            except Exception: pass


def take(lane=None):
    lane = lane or spool.LANE   # older worker prompts name it
    if lane not in spool.LANES: raise ValueError(f"not a lane: {lane}")
    os.makedirs(spool.base(), exist_ok=True)
    with open(spool.base(f".{lane}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)   # two workers of one lane never take the same event
        out = []
        items = spool.pending(lane)
        chats = {}
        for name, rec in items:
            ev = rec.get("event") or {}
            if "chat_id" in ev: chats.setdefault(str(ev["chat_id"]), []).append(ev)
        for chat, evs in chats.items():
            out.append("CHAT " + _j({"chat": chat, "name": _name(evs[0])}))
            past = spool.history(chat)
            if past: out.append("HISTORY " + _j({"messages": past}))
            for ev in evs:
                out.append("EVENT " + _j(ev))
                spool.remember(chat, ev.get("from") or "?", ev.get("text") or f"/{ev.get('command', '')}", thread_id=ev.get("thread_id"),
                               edited=ev.get("edited"))
        spool.done(lane, [n for n, _ in items])
        if chats: spool.set_busy(lane, chats)
        else: _clear_typing(spool.clear_busy(lane))
    return "\n".join(out) if out else "NOTHING"


def _remember_reply(target, text):
    try: spool.remember(target, "you", text, thread_id=(str(target).split(":", 1) + [None])[1])
    except (OSError, ValueError): pass

