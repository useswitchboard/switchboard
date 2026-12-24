"""Reports: what happened, said in one place. The core (bot.py, apps/, connector/, agents/) calls these functions and knows
nothing of who listens. Whoever starts the server says who does: server/app.py hands listen() analytics.py and plugins.py.
With no listener, a report does nothing.

A listener is a module or an object with a function of the same name for each report it wants. Its enabled(), when it has
one, says whether it listens right now.

A message never waits for a listener and never fails because of one. So a listener returns at once (it puts what it heard on
a queue of its own, as analytics.py and plugins.py do), and one that raises is logged and skipped.

What a report holds: ids, flags and counts. Never a token, a name or anything someone wrote. The first four are older than that
rule: they hold what plugins get (plugins.py), the update or the request itself, and plugins.py takes the secrets out."""
import os, sys, traceback

_listeners = ()


def listen(*listeners):
    """From now on these hear every report, in this order, and nobody else does."""
    global _listeners
    _listeners = listeners


def heard(name):
    """Whether anyone hears this report now: ask before work that only the report needs."""
    return bool(_hearing(name))


def _hearing(name):
    """[(listener, its function for this report)]."""
    out = []
    for l in _listeners:
        fn = getattr(l, name, None)
        try:
            if fn and getattr(l, "enabled", lambda: True)(): out.append((l, fn))
        except Exception as e: _failed(l, "enabled", e)
    return out


def _tell(name, *a, **kw):
    for l, fn in _hearing(name):
        try: fn(*a, **kw)
        except Exception as e: _failed(l, name, e)


def _failed(listener, name, e):
    """What failed and where, never the error's own text: it may quote what the report held."""
    at = traceback.extract_tb(e.__traceback__)[-1]
    print(f"[reports] {getattr(listener, '__name__', type(listener).__name__)}.{name} failed: {type(e).__name__} "
          f"({os.path.basename(at.filename)}:{at.lineno})", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- what plugins get (plugins.py)

def inbound(bot_id, app, update):
    """An update reached a bot, as received."""
    _tell("inbound", bot_id, app, update)

def outbound(R, app, method, params, result):
    """A bot made an API request, and this is its answer."""
    _tell("outbound", R, app, method, params, result)

def event(bot_id, kind, data):
    """The server did something for a bot: "wake" or "log"."""
    _tell("event", bot_id, kind, data)

def bot_event(R, kind, data):
    """A message was "emitted" to the agent, or "skipped"."""
    _tell("bot_event", R, kind, data)


# ---------------------------------------------------------------- ids, flags and counts

def message(bot_id, agent, owner, chat, private, from_owner, delivered, **flags):
    """A message reached a bot: delivered to the agent, or not. flags: smart_mode on one the agent may leave; on one that
    wasn't delivered: from_bot, reply, has_media and the reason."""
    _tell("message", bot_id, agent, owner, chat, private, from_owner, delivered, **flags)

def ready_notice(creator, bot_id, ok, agent):
    """The agent became ready, and the bot told its creator so (ok), or couldn't."""
    _tell("ready_notice", creator, bot_id, ok, agent)

def onboard_step(uid, what, bot=None):
    """A step of someone's onboarding, in one of the fixed texts of analytics.py _STEPS."""
    _tell("onboard_step", uid, what, bot)

def telegram_unreachable(reason):
    """Calls to Telegram stopped getting through, for every bot. reason: the network's."""
    _tell("telegram_unreachable", reason)

def telegram_reachable(seconds, failed_calls):
    """They get through again: after how long, and how many failed."""
    _tell("telegram_reachable", seconds, failed_calls)
