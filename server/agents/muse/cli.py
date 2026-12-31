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
import fcntl, json, os, re

from server import reports
from server.agents.muse import spool


# For a Muse set up before prompts/handling.md said this: it goes with a chat's newest message, as sink.py's STOP_NOTE does.
UPDATES_NOTE = ("The person sees only this chat, not your work. When it takes minutes without a word they think the bot got stuck, so they "
                "need a short update about every 3 minutes until the answer (SB progress), and one before anything that waits for a "
                "permission in the Muse app. If this needs no answer, run  SB status skip <target>  instead of a send, so nobody waits for one.")
# For a Muse with the old keep-awake job (agents/muse old_job): a Muse that knows HANDLING.md doesn't read it again by itself.
JOB_NOTE = ("From Switchboard, not from the chat: HANDLING.md changed. It now ends its first part with ONE UPDATE, ONCE. Read HANDLING.md again now, "
            "answer this request first, then do that update.")


def _j(v):
    """v on one line. SB on the Muse, also one from an older version, takes these characters for a line's end: it gets them escaped."""
    return re.sub("[\u2028\u2029\x85]", lambda m: f"\\u{ord(m[0]):04x}", json.dumps(v, ensure_ascii=False))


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


def take(R, lane=None, own_memory=False, note=False, got=None):
    """got: the keys of the events its last take brought, now saved on the Muse. Only then are they deleted here, so an answer that
    gets lost on the way comes again. None: an SB from before that, whose events are deleted as they're handed over.
    own_memory: the bot's Muse chat answers (`SB queue`), so no history is kept or sent. note: a text to add to each chat's newest
    message (UPDATES_NOTE, JOB_NOTE)."""
    lane = lane or spool.LANE   # older worker prompts name it
    if lane not in spool.LANES: raise ValueError(f"not a lane: {lane}")
    os.makedirs(R.spool.base(), exist_ok=True)
    with open(R.spool.base(f".{lane}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)   # two workers of one lane never take the same event
        out = []
        if got: R.spool.done(lane, [f"{k}.json" for k in got if re.fullmatch(r"\d+", str(k))])
        items = [(n, rec if got is None or "event" not in rec else dict(rec, event=dict(rec["event"], key=n[:-len(".json")]))) for n, rec in R.spool.pending(lane)]
        chats, owner = {}, R.state.owner_chat(R.muse_sink._access())
        for name, rec in items:
            ev = rec.get("event") or {}
            if "chat_id" in ev: chats.setdefault(str(ev["chat_id"]), []).append(ev)
        for chat, evs in chats.items():
            mine = {"owner": True} if own_memory and chat == owner else {}
            out.append("CHAT " + _j({"chat": chat, "name": _name(evs[0]), **mine}))
            past = [] if own_memory else R.spool.history(chat)
            if past: out.append("HISTORY " + _j({"messages": past}))
            if note and "note" not in evs[-1] and not evs[-1].get("maybe_for_you"): evs[-1] = dict(evs[-1], note=note)
            for ev in evs:
                out.append("EVENT " + _j(ev))
                if not own_memory: R.spool.remember(chat, ev.get("from") or "?", ev.get("text") or f"/{ev.get('command', '')}", thread_id=ev.get("thread_id"),
                                                  edited=ev.get("edited"))
        if got is None: R.spool.done(lane, [n for n, _ in items])
        if chats: R.spool.set_busy(lane, chats); reports.handed(getattr(R, "bot_id", None))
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

