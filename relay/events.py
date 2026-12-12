"""Where events go. Each bot's sink is set by the cloud (cloud/tenant.py); relay code calls emit()."""
import json, sys

EMIT_SINK = None
OBSERVER = None   # the cloud's analytics (cloud/tenant.py): observe(kind, d) for each event, never changes delivery


def observe(kind, d):
    """Tell the observer what happened (kind: "emitted" or "skipped"). Never raises."""
    if OBSERVER is None: return
    try: OBSERVER(kind, d)
    except Exception: pass


class DeliveryError(Exception):
    """The sink couldn't deliver an event: the webhook answers an error, so Telegram sends the update again."""


def set_emit(fn):
    """Route every event through fn(d, u): d is the event dict, u the raw Telegram update."""
    global EMIT_SINK
    EMIT_SINK = fn


def emit(d, u):
    """Returns the sink's result: True when the sink answered the event itself (e.g. a platform's /status)."""
    if EMIT_SINK is None:
        # what it was, never what it said: message text stays out of the logs
        print(f"no event sink set; dropped an event (chat {d.get('chat_id')}, fields: {', '.join(sorted(d))[:200]})",
              file=sys.stderr, flush=True); return None
    observe("emitted", d)
    return EMIT_SINK(d, u)
