"""Where events go, and the file ids they carried. Each bot's sink is set by the cloud (server/bot.py); relay code calls emit()."""
import collections, difflib, sys

from server import reports
from server.apps import replies


def observe(R, kind, d, u=None):
    """Tell the observer what happened (kind: "emitted", "handled", "skipped" or "undelivered"), and report it. Never raises. u: the Telegram
    update, so the report has the message's id (which message reached the agent); the agent's event stays as it is."""
    pd = d
    if u and "message_id" not in d and reports.heard("bot_event"):
        m = u.get("message") or u.get("edited_message") or (u.get("callback_query") or {}).get("message") or {}
        if m.get("message_id") is not None: pd = dict(d, message_id=m["message_id"])
    reports.bot_event(R, kind, pd)
    if R.events.OBSERVER is None: return
    try: R.events.OBSERVER(kind, d)
    except Exception: pass


class WrongFileId(ValueError):
    """The agent asked for a file by an id it copied wrong: its own mistake (server/app.py tool_call)."""


def handed_out(R, fid):
    """The agent is given this file id (an event's image_file_id or file_id, or one in its context lines)."""
    if fid: R.events.FILE_IDS.append(str(fid))


def miscopied(R, fid):
    """Whether fid is one of the ids the agent was given, with a mistake in it: cut short, or a tenth of it different at
    most. Two files' ids differ by far more (Telegram's: 22 of 70 characters, the closest of 7,600 pairs). Any other id
    isn't called a mistake: it can be from before a restart, or a wrong one of ours."""
    ids = list(R.events.FILE_IDS)
    start = fid.rstrip(".…")   # cut short, "…" and all
    if not start or fid in ids: return False
    def near(own):
        if own.startswith(start): return True
        same = sum(b.size for b in difflib.SequenceMatcher(None, own, fid, False).get_matching_blocks())
        return max(len(own), len(fid)) - same <= len(own) // 10
    return any(near(own) for own in ids)


class DeliveryError(Exception):
    """The sink couldn't deliver an event: the webhook answers an error, so Telegram sends the update again."""


class Waits:
    """What a sink returns for an event that it keeps, as the agent's side doesn't take it now: the update needn't come again.
    The sink says "emitted" itself once the agent has it (server/agents/grokbot/kept.py)."""
    def __init__(self, why): self.why = why


UNDELIVERED_MAX = 100


def set_emit(R, fn):
    """Route every event through fn(d, u): d is the event dict, u the raw Telegram update."""
    R.events.EMIT_SINK = fn


def emit(R, d, u):
    """Returns True when the sink dealt with the event itself (e.g. a platform's /status), so the agent isn't given it. What became
    of the event is said once the sink is done with it: "emitted" when it took it for the agent, "handled" when it dealt with it
    itself, "undelivered" and why each time it couldn't take it. A sink that leaves an event out answers with the reason, in a word
    ("unchanged_edit"), or with True. An event the sink couldn't deliver is remembered: when Telegram sends its update again, it
    goes out as it was (server/apps/telegram/handler.py handle)."""
    if R.events.EMIT_SINK is None:
        # what it was, never what it said: message text stays out of the logs
        print(f"no event sink set; dropped an event (chat {d.get('chat_id')}, fields: {', '.join(sorted(d))[:200]})",
              file=sys.stderr, flush=True); return None
    for k in ("image_file_id", "file_id"): R.events.handed_out(d.get(k))
    failed, uid = R.events.UNDELIVERED, (u or {}).get("update_id")
    try: out = R.events.EMIT_SINK(d, u)
    except Exception as e:
        # a DeliveryError says why in words of ours. Any other error can quote the message, so only its kind is said
        why = R.config.redact(str(e))[:300] if isinstance(e, DeliveryError) else type(e).__name__
        R.events.observe("undelivered", dict(d, error=why), u)
        if isinstance(e, DeliveryError):
            if uid is not None:
                failed[uid] = d
                if replies.counted(d): R.replies.not_handed(replies._key(d["chat_id"], d.get("thread_id")))   # counted again when it comes again
            while len(failed) > UNDELIVERED_MAX: failed.pop(next(iter(failed)))
        raise
    failed.pop(uid, None)
    if isinstance(out, Waits): R.events.observe("undelivered", dict(d, error=R.config.redact(out.why)[:300]), u); return None
    if out is True or isinstance(out, str):
        R.events.observe("handled", dict(d, reason=out) if isinstance(out, str) else d, u); return True
    R.events.observe("emitted", d, u)
    return out


def per_bot(R):
    """EMIT_SINK: where this bot's events go. OBSERVER: the bot's own (server/bot.py _observe), observe(kind, d) for each
    event; it never changes delivery. FILE_IDS: the last file ids its agent was given, in memory only. UNDELIVERED: update id ->
    the event that couldn't be delivered, until its update comes again; in memory only."""
    return {"EMIT_SINK": None, "OBSERVER": None, "UNDELIVERED": {}, "FILE_IDS": collections.deque(maxlen=200)}
