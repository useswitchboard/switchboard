"""Where events go. The platform's poller (or the MCP server) sets the sink; relay code calls emit()."""
import json, sys

EMIT_SINK = None


class DeliveryError(Exception):
    """The sink couldn't deliver an event: the poller retries the same update instead of advancing the offset."""


def set_emit(fn):
    """Route every event through fn(d, u): d is the event dict, u the raw Telegram update."""
    global EMIT_SINK
    EMIT_SINK = fn


def emit(d, u):
    """Returns the sink's result: True when the sink answered the event itself (e.g. a poller's /status)."""
    if EMIT_SINK is None:
        print("no event sink set; dropped event: " + json.dumps(d)[:200], file=sys.stderr, flush=True); return None
    return EMIT_SINK(d, u)
