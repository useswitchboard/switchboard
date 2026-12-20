"""Whether this server reaches Telegram's Bot API right now. Every bot calls the same api.telegram.org, so this is one
state for the whole server: one log line (and one PostHog event) when calls stop getting through, one when they get
through again, instead of a traceback for every failed call. A Telegram answer, even an error, means it's reachable."""
import sys, threading, time

from server import analytics

_lock = threading.Lock()
_down = {"since": None, "fails": 0}


def _log(*a): print(*a, file=sys.stderr, flush=True)


def failed(e):
    """A call that never reached Telegram (server.config.no_network)."""
    with _lock:
        first = _down["since"] is None
        if first: _down["since"] = time.time()
        _down["fails"] += 1
    if first:
        _log(f"Telegram unreachable: {getattr(e, 'reason', e)}. Agent replies wait in their bots' outboxes")
        analytics.capture("sb_telegram_unreachable", "switchboard-server", {"reason": str(getattr(e, "reason", e))[:200]},
                          person_profile=False)


def ok():
    """Telegram answered a call."""
    if _down["since"] is None: return   # the usual case, without the lock
    with _lock:
        since, fails = _down["since"], _down["fails"]
        if since is None: return
        _down["since"] = None; _down["fails"] = 0
    secs = round(time.time() - since)
    _log(f"Telegram reachable again after {secs // 60}m {secs % 60}s ({fails} calls failed)")
    analytics.capture("sb_telegram_reachable", "switchboard-server", {"seconds": secs, "failed_calls": fails},
                      person_profile=False)


def down_since():
    """When calls stopped getting through, or None while Telegram is reachable."""
    return _down["since"]
