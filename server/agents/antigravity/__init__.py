"""Antigravity (Google's agent platform) on Switchboard Cloud: one of its chats runs the bot, and listens for it.

It works like Grok Build (server/agents/grokbuild/, whose bell and tools it shares), with one difference: the waiting command
runs in the background, and its end wakes the chat, with every tab and app closed.

* In the cloud a command is stopped after 10 minutes, so it ends by itself before that (WAIT_S) and is started again. Each
  start is a model call, so a small helper on Antigravity's lightest model does it, and wakes the chat only for a message:
  the chat doing it itself used about half of a week's limit (ARCHITECTURE.md has the tests and the costs).
* The helper's own context grows with every start, so after RENEW_S without a message the bell wakes the chat anyway, which
  starts a new one.
* On the person's computer a command isn't stopped: the chat waits with one, and no helper.
* A chat in the cloud answers all the time. One on the person's computer answers while the computer is on and awake, with Antigravity open: the
  person chooses that knowingly (ON_COMPUTER). Its id gets a "pc-" (chat ids here are made up by the chats themselves).
* A chat can't add a connector by itself: a cloud chat not at all, and one on the computer ends with a code to paste. So the
  setup saves a script, sb.py, in the chat's computer. It signs in (on the hosted service) and calls the
  connector's tools. A chat that has the connector uses that.
* The hosted service tells its sign-in by its callback, so it uses the connector's usual address, /mcp.

State, in the tenant's state dir: antigravity.json = {"bell"}, and router.json's session_id, "antigravity:<chat id>".
"""
import json, os, re, urllib.parse

from server.agents import grokbuild
from server.connector import prompts

NO_ID = "NO_CHAT_ID: nothing was changed. Call listen again with chat_id: a short random word you make up once for this chat, and keep."
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sb.py"), encoding="utf-8") as _f: SB = _f.read()   # served at /antigravity/sb
WAIT_S = 500   # in the cloud: it starts no request after this, and the last one ends within a minute: under Antigravity's 10 minutes
RENEW_S = 12 * 3600   # about 80 starts of the command
SESSION = "antigravity:"   # a chat's session id, as the server stores it: this and the chat's own id
PC = "pc-"     # what the id of a chat on the person's computer starts with


def own_id(chat_id, on_computer=False):
    """A chat's id, which says whether it runs on the person's computer (PC)."""
    chat = grokbuild.clean(chat_id)
    return PC + chat if on_computer and not chat.startswith(PC) else chat


def session_id(chat_id, on_computer=False):
    """A chat's session id, as the server stores it, or None without a chat id."""
    chat = grokbuild.clean(own_id(chat_id, on_computer))
    return SESSION + chat if chat not in ("", PC) else None


def on_computer(session_id):
    """Whether the bot's chat runs on the owner's own computer."""
    return str(session_id).startswith(SESSION + PC)


def folder(public):
    """Where a chat keeps the script for this server (a computer can have bots on several)."""
    return "~/.switchboard-cloud/" + re.sub(r"[^a-z0-9.-]", "", (urllib.parse.urlsplit(public).hostname or "cloud").lower())


class Antigravity(grokbuild.GrokBuild):
    """One tenant's Antigravity side."""
    AGENT, SESSION, FILE = "Antigravity", SESSION, "antigravity.json"
    BELL, PROMPTS = "/antigravity/bell/", "antigravity"

    TIMER = False         # no timer of its own: RENEW_S below wakes it
    TELLS_FIRST = False   # its turn ends while it waits: the last line of its first one says that the bot is ready (loop_*.md)
    LASTING, APPROVE, OLD = False, "", "replaced"   # a helper may start the command twice: no reason for the chat to stop

    @property
    def RENEW_S(self):
        return RENEW_S if self.in_cloud((self._session() or "")[len(self.SESSION):]) else None

    def waiting(self, cloud, bell):
        return {"LOOP": prompts.render("antigravity/loop_" + ("cloud" if cloud else "computer"), BOT=self.t.handle(),
                                       COMMAND=grokbuild.command(bell, WAIT_S if cloud else None))}

    def values(self):
        return {"SB": folder(self.t.public) + "/sb"}

    def in_cloud(self, chat):
        return not chat.startswith(PC)

    def refuse(self, chat, on_computer):
        return None if chat not in ("", PC) else NO_ID

    def t_listen(self, chat_id=None, take_over=False, on_computer=False):
        return super().t_listen(own_id(chat_id, on_computer), take_over)


def _own(tool):
    """A Grok Build tool, for Antigravity: its setup picks the bot itself, so it has no CHOOSE."""
    schema = json.loads(json.dumps(tool["inputSchema"]))
    p = schema["properties"]
    p.pop("agent", None)
    if tool["name"] == "listen": p.pop("request")
    if "on_computer" in p: p["on_computer"]["description"] = "whether this chat runs on the user's computer, and they chose that"
    if "chat_id" in p: p["chat_id"]["description"] = "this chat's own id: a short random word you make up once, and keep"
    return dict(tool, inputSchema=schema, description=tool["description"].replace(grokbuild.CHOOSE, "").replace("Grok Build", "Antigravity"))


TOOLS = [_own(t) for t in grokbuild.TOOLS]
NAMES = tuple(t["name"] for t in TOOLS)
ACCOUNT_TOOLS = [_own(t) for t in grokbuild.ACCOUNT_TOOLS]
INSTRUCTIONS = grokbuild.INSTRUCTIONS.replace("Grok Build", "Antigravity")
