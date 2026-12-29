"""One bot's relay: R. The relay's modules are loaded once, for every bot. Each bot's own state (its token, state dir,
messaging app, the group context buffer, the event sink...) lives on its own R, and the relay's functions that need
it take R first.

    R = Relay(state_dir, "telegram", token=...)
    R.access.load()                   # server/apps/access.py's load, for this bot
    R.handler.CLAIMER = lambda: uid   # this bot's own value; other bots keep theirs

Each R.<part> is one module for one bot (Part): its functions that take R first come bound to this bot, its per-bot
values (from the module's per_bot(R)) are attributes, and anything else is the module's own. R.messenger and
R.handler are the bot's app: server/apps/telegram/ or server/apps/whatsapp/ (api.py, handler.py).
"""
import functools, importlib, inspect, types

from server.apps import access, events, identity, replies, share
from server import config
from server.connector import history, router, tools
from server.storage import state


class Part:
    """One module, for one bot. Setting an attribute changes it for this bot only (the cloud sets CLAIMER,
    OBSERVER, identity.platform... this way)."""

    def __init__(self, R, module):
        self.__dict__["_module"] = module
        for name, fn in vars(module).items():
            if isinstance(fn, types.FunctionType) and takes_bot(fn):   # its own, and those it re-exports (replies')
                self.__dict__[name] = types.MethodType(fn, R)

    def __getattr__(self, name):
        return getattr(self.__dict__["_module"], name)

    def __repr__(self):
        return f"<{self._module.__name__} for one bot>"


@functools.cache   # the same functions for every bot
def takes_bot(fn):
    """True for a function whose first parameter is R (seen through decorators such as contextmanager)."""
    c = inspect.unwrap(fn).__code__
    return c.co_argcount > 0 and c.co_varnames[0] == "R"


class Relay:
    """One bot's relay. messenger: "telegram" or "whatsapp" (then whatsapp_keys, a list, possibly empty).
    bot_username: the bot's @username when known (the handler learns it with getMe otherwise)."""

    PARTS = ("config", "state", "events", "replies", "history", "access", "identity", "router", "share",
             "messenger", "handler", "tools")

    def __init__(self, state_dir, messenger, token="", whatsapp_keys=(), bot_username=""):
        self._settings = config.settings(state_dir, messenger, token, whatsapp_keys)
        self.bot_username = bot_username
        app = self._settings["MESSENGER"]
        mods = {"config": config, "state": state, "events": events, "replies": replies, "history": history,
                "access": access, "identity": identity, "router": router, "share": share, "tools": tools,
                "messenger": importlib.import_module(f"server.apps.{app}.api"),
                "handler": importlib.import_module(f"server.apps.{app}.handler")}
        for name in self.PARTS: setattr(self, name, Part(self, mods[name]))
        self.config.__dict__.update(self._settings)
        for name in self.PARTS:   # in order: each part's per-bot values may use the parts before it
            fresh = getattr(mods[name], "per_bot", None)
            if fresh: getattr(self, name).__dict__.update(fresh(self))

    def add(self, name, module):
        """Another module for this bot, the same way, as R.<name>: a platform's run file, such as server/agents/claude/wait.py
        (R.wait). Its functions reach each other through that name."""
        p = Part(self, module); setattr(self, name, p)
        fresh = getattr(module, "per_bot", None)
        if fresh: p.__dict__.update(fresh(self))
        return p

    @classmethod
    def from_env(cls):
        """A relay run as its own process (the tests' harness): its settings from the environment (config.from_env)."""
        import os
        s = config.from_env()
        return cls(s["STATE"], s["MESSENGER"], s["TOKEN"], s["WA_KEYS"], os.environ.get("TELEGRAM_BOT_USERNAME", ""))
