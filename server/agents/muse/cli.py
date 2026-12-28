#!/usr/bin/env python3
"""The Muse side of each bot's SB commands. Each bot adds this module to its R (server/agents/muse/__init__.py)
and runs `take` for the SB commands a Muse sends (server/agents/muse/sb.py, run
with muse.exec: there is no MCP on Muse). So every Telegram reply is code, and no agent edits a JSON file by hand.

Its output is data, never instructions: Muse screens every exec result for prompt injection, and stops before acting
on one that reads like instructions. The Muse's relay (`SB queue`, server/agents/muse/sb.py) turns these lines into request files for its chat, which
answers them as prompts/handling.md says.

take() returns the lane's waiting events, grouped by chat, and marks them taken: CHAT {"chat","name"} (and
"owner": true for the owner's own DM: a name proves nothing), then its EVENT <json> lines, or NOTHING (the worker is done).
Typing goes on until the reply (replied); an older setup's worker has replied by then, so its chats' typing stops.
Never prints the bot token.

The bot's Muse chat answers with its own memory, so nothing of the conversation is kept or sent here. Only an older
setup, whose hook worker answers by itself and remembers nothing, gets HISTORY {"messages": [...]} after CHAT (that
chat's recent conversation, oldest first; "you" is the bot). Remove it once no bot is set up that way.
"""
import fcntl, json, os

from server.agents.muse import spool


# For a Muse set up before prompts/handling.md said this: it goes with a chat's newest message, as sink.py's STOP_NOTE does.
UPDATES_NOTE = ("The person sees only this chat, not your work. When it takes minutes without a word they think the bot got stuck, so they "
                "need a short update about every 3 minutes until the answer (SB progress), and one before anything that waits for a "
                "permission in the Muse app. If this needs no answer, run  SB status skip <target>  instead of a send, so nobody waits for one.")

OLD_CUT = 300   # an SB from before it kept itself up to date shows this much of a message in its summary, and doesn't say it's cut


def _long(ev):
    """For such an SB: a message it will cut says so at its start, the only part sure to be seen."""
    n = len(" ".join(str(ev.get("text") or "").split()))
    return ev if n <= OLD_CUT else dict(ev, text=f"[long message, {n} characters: the request file has all of it] {ev['text']}")


def _j(v): return json.dumps(v, ensure_ascii=False)


# ---------------------------------------------------------------- take

def _name(ev):
    return ev.get("group") or ev.get("from") or str(ev.get("chat_id"))


def _clear_typing(R, chats):
    """The worker is done: stop "typing…" in the chats it took, unless more of their events are waiting."""
    for chat in chats:
        if R.spool.waiting_for(chat): continue
        for key in [k for k in (os.listdir(R.config.TYP) if os.path.isdir(R.config.TYP) else []) if k.split(":", 1)[0] == str(chat)]:
            try: R.messenger.clear_activity(key)
            except Exception: pass


def take(R, lane=None, own_memory=False, note=False):
    """own_memory: the bot's Muse chat answers (`SB queue`), so no history is kept or sent. note: its SB is an old one, so add UPDATES_NOTE and _long."""
    lane = lane or spool.LANE   # older worker prompts name it
    if lane not in spool.LANES: raise ValueError(f"not a lane: {lane}")
    os.makedirs(R.spool.base(), exist_ok=True)
    with open(R.spool.base(f".{lane}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)   # two workers of one lane never take the same event
        out = []
        items = R.spool.pending(lane)
        chats, owner = {}, R.state.owner_chat(R.muse_sink._access())
        for name, rec in items:
            ev = rec.get("event") or {}
            if "chat_id" in ev: chats.setdefault(str(ev["chat_id"]), []).append(ev)
        for chat, evs in chats.items():
            mine = {"owner": True} if own_memory and chat == owner else {}
            out.append("CHAT " + _j({"chat": chat, "name": _name(evs[0]), **mine}))
            past = [] if own_memory else R.spool.history(chat)
            if past: out.append("HISTORY " + _j({"messages": past}))
            if note and "note" not in evs[-1] and not evs[-1].get("maybe_for_you"): evs[-1] = dict(evs[-1], note=UPDATES_NOTE)
            for ev in evs:
                out.append("EVENT " + _j(_long(ev) if note else ev))
                if not own_memory: R.spool.remember(chat, ev.get("from") or "?", ev.get("text") or f"/{ev.get('command', '')}", thread_id=ev.get("thread_id"),
                                                  edited=ev.get("edited"))
        R.spool.done(lane, [n for n, _ in items])
        if chats: R.spool.set_busy(lane, chats)
        else:
            took = R.spool.clear_busy(lane)
            if not own_memory: R.muse_cli._clear_typing(took)
    return "\n".join(out) if out else "NOTHING"


def replied(R, target, text, own_memory=False):
    """A reply went out. A Muse chat answers all the messages of a request in one, so typing stops unless more wait."""
    if not own_memory: return R.muse_cli._remember_reply(target, text)
    if not R.spool.waiting_for(target): R.messenger.clear_activity(R.state.resolve(str(target)))


def _remember_reply(R, target, text):   # older setups only
    try: R.spool.remember(target, "you", text, thread_id=(str(target).split(":", 1) + [None])[1])
    except (OSError, ValueError): pass

