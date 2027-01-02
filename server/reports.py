"""Reports: what happened, said in one place. The core (bot.py, apps/, connector/, agents/) calls these functions and knows
nothing of who listens. Whoever starts the server says who does: the hosted service hands listen() its analytics and its plugins.
With no listener, a report does nothing.

A listener is a module or an object with a function of the same name for each report it wants. Its enabled(), when it has
one, says whether it listens right now.

A message never waits for a listener and never fails because of one. So a listener returns at once (it puts what it heard on
a queue of its own), and one that raises is logged and skipped.

What a report holds: ids, flags and counts, and what an app says of itself (its name, version and AI model). Never a token, a
person's name or anything someone wrote, so never a request's headers or address as they came. The first four are older than
that rule: they hold the update or the request itself, and a listener that passes them on takes the secrets out first."""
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


# ---------------------------------------------------------------- the update or the request itself

def inbound(bot_id, app, update):
    """An update reached a bot, as received."""
    _tell("inbound", bot_id, app, update)

def outbound(R, app, method, params, result):
    """A bot made an API request, and this is its answer."""
    _tell("outbound", R, app, method, params, result)

def event(bot_id, kind, data):
    """The server did something for a bot: "wake", "log" or "tool" (a tool call was answered)."""
    _tell("event", bot_id, kind, data)

def bot_event(R, kind, data):
    """What became of a message: "emitted" (the agent's side took it for the agent), "handled" (the agent's side dealt with it
    itself, so the agent wasn't given it: a /status the server answers, an edit that changed nothing. data["reason"] says why, where
    there is one), "skipped" (it wasn't for the agent), or "undelivered" (the agent's side didn't take it: data["error"] says why,
    and each try says so again)."""
    _tell("bot_event", R, kind, data)


# ---------------------------------------------------------------- ids, flags and counts

def message(bot_id, agent, owner, chat, private, from_owner, delivered, **flags):
    """A message reached a bot: delivered to the agent, or not. flags: smart_mode on one the agent may leave; on one that
    wasn't delivered: from_bot, reply, has_media and the reason."""
    _tell("message", bot_id, agent, owner, chat, private, from_owner, delivered, **flags)

def handed(bot_id):
    """The agent got messages that waited for this bot: it fetched them, or its wake carried them."""
    _tell("handed", bot_id)

def answered(bot_id, chat):
    """The agent's reply (a text or a file) reached a chat."""
    _tell("answered", bot_id, str(chat))

def ready_notice(creator, bot_id, ok, agent):
    """The agent became ready, and the bot told its creator so (ok), or couldn't."""
    _tell("ready_notice", creator, bot_id, ok, agent)

def runs_in(owner, bot_id, agent, place):
    """Where the Claude Code session that runs a bot is, once, when a new bot is first set up: "cloud", "terminal",
    "desktop", another app's own word for itself, or "computer" when it didn't say (server/agents/claude/computer.py place)."""
    _tell("runs_in", owner, bot_id, agent, place)

def muse_state(owner, bot_id, where, waited_s, **counts):
    """Where a Muse bot's messages are now (agents/muse/quiet.py where, or how the wait ended), and for how long someone has
    waited. counts: what its computer said last: pending, pending_s, processing, processing_s, used (percent)."""
    _tell("muse_state", owner, bot_id, where, waited_s, **counts)

def muse_computer(owner, bot_id, step, seconds, waiting, setup_age_s, used):
    """A Muse's computer went off and stayed off, which its own job should prevent (agents/muse/quiet.py GONE_S). step: "off", or "back"
    when it's on again; seconds: how long it was off by then. waiting: in how many chats someone waits. setup_age_s: how long ago the bot was
    set up last (setup adds that job, since 23 December 2026). used: percent of the Muse's usage limit when it was last on, or None."""
    _tell("muse_computer", owner, bot_id, step, seconds, waiting, setup_age_s, used)

def muse_job(owner, bot_id, step, ok):
    """A Muse bot from before its keep-awake job waited (agents/muse JOB). step: "ok", its Muse chat changed the job by itself; "failed",
    Muse wouldn't save it; "ignored", it was asked JOB_ASKS times and didn't answer; "told", its owner was told to run setup again (ok: whether that notice went, None for the other steps);
    "updated", they did, and setup gave it today's job."""
    _tell("muse_job", owner, bot_id, step, ok)

def subscription(owner, bot_id, agent, step, seconds):
    """A ChatGPT chat's (Dots', or an ordinary one's) subscription to its bot's messages. step: "ended": ChatGPT ended the bot's last one,
    after so many seconds. "told": Dots made no new one, so its owner was told, so long after that. "back": it made one after
    all, so long after the end. Without "told", it only replaced it. After "told", once at most, when it leaves somebody without an
    answer: "unheard", no event ever woke this Dots and what the last one brought still waits; "waits", a message that expects an answer does."""
    _tell("subscription", owner, bot_id, agent, step, seconds)

def onboard_step(uid, what, bot=None):
    """A step of someone's onboarding, in a fixed text."""
    _tell("onboard_step", uid, what, bot)

def telegram_unreachable(reason):
    """Calls to Telegram stopped getting through, for every bot. reason: the network's."""
    _tell("telegram_unreachable", reason)

def telegram_reachable(seconds, failed_calls):
    """They get through again: after how long, and how many failed."""
    _tell("telegram_reachable", seconds, failed_calls)


# ---------------------------------------------------------------- what the web server was asked

def setup_fetched(page, user_agent, referrer_host, utm_source, setup=None):
    """Someone, or their agent, read a setup page: "short" (/setup.md) or "muse" (/setup-muse.md). setup: the random id this
    copy of the page got (Muse's only), which its own sign-in then names."""
    _tell("setup_fetched", page, user_agent, referrer_host, utm_source, setup)

def connected(user, bot, app, app_version, **client):
    """An app connected to the connector (MCP's initialize), for this user and their first bot ("" if none). client, here and
    in tool_called: platform, session (the MCP session's id), protocol, version (this server's), user_agent and vendor (its
    X-Anthropic-Client)."""
    _tell("connected", user, bot, app, app_version, **client)

def tool_called(user, bot, tool, description, started, error, model, **client):
    """A tool call ended. bot: None for the account's own tools. error: None; "validation" when the agent sent
    arguments the tool doesn't have, left out a required one, wrote a chat in a form no chat has, copied a file id wrong, or
    reacted with an emoji Telegram doesn't take; "internal" for any other failure; "cancelled" when the app went
    away. model: (the AI model that called, how that's known), or None. For Muse, which has no tools but the SB commands
    (platform "muse"), only a command that failed is told: tool is its name, or "unknown", and description is None."""
    _tell("tool_called", user, bot, tool, description, started, error, model, **client)
