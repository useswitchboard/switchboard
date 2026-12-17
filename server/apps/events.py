"""Where events go. Each bot's sink is set by the cloud (server/bot.py); relay code calls emit()."""
import sys

from server import plugins



def observe(R, kind, d):
    """Tell the observer what happened (kind: "emitted" or "skipped"), and the plugins. Never raises."""
    plugins.bot_event(R, kind, d)
    if R.events.OBSERVER is None: return
    try: R.events.OBSERVER(kind, d)
    except Exception: pass


class DeliveryError(Exception):
    """The sink couldn't deliver an event: the webhook answers an error, so Telegram sends the update again."""


def set_emit(R, fn):
    """Route every event through fn(d, u): d is the event dict, u the raw Telegram update."""
    R.events.EMIT_SINK = fn


def emit(R, d, u):
    """Returns the sink's result: True when the sink answered the event itself (e.g. a platform's /status)."""
    if R.events.EMIT_SINK is None:
        # what it was, never what it said: message text stays out of the logs
        print(f"no event sink set; dropped an event (chat {d.get('chat_id')}, fields: {', '.join(sorted(d))[:200]})",
              file=sys.stderr, flush=True); return None
    R.events.observe("emitted", d)
    return R.events.EMIT_SINK(d, u)


def per_bot(R):
    """EMIT_SINK: where this bot's events go. OBSERVER: the cloud's analytics (server/bot.py), observe(kind, d) for each
    event; it never changes delivery."""
    return {"EMIT_SINK": None, "OBSERVER": None}
