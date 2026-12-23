"""Antigravity (Google's agent platform) on Switchboard Cloud: one of its chats runs the bot, and listens for it.

It works like Grok Build (server/agents/grokbuild/, whose bell and tools it shares), with one difference: the chat starts
the waiting command in the background and ends its turn. When the command ends, Antigravity wakes the chat, with every tab
and app closed.

* The command ends by itself within 10 minutes, and the chat starts it again (WAIT_S). Antigravity stops a longer one, and
  its cloud computers freeze about 11 minutes after a turn ends. A daemon command (IsDaemon) isn't stopped, but its end
  doesn't wake the chat (all tested 2026-12-23).
* A chat in the cloud answers all the time. One on the person's computer answers while the computer is on and awake: the
  person chooses that knowingly (ON_COMPUTER). Its id gets a "pc-" (chat ids here are made up by the chats themselves).
* Its sign-in is told by its callback (server/account/oauth.py _platform_of), so it uses the connector's usual address, /mcp.

State, in the tenant's state dir: antigravity.json = {"bell"}, and router.json's session_id, "antigravity:<chat id>".
"""
import json

from server.account import bots
from server.agents import grokbuild

NO_ID = "NO_CHAT_ID: nothing was changed. Call listen again with chat_id: a short random word you make up once for this chat, and keep."
WAIT_S = 500   # its last request takes up to HOLD + 20 seconds more: under Antigravity's 10 minutes
PC = "pc-"     # what the id of a chat on the person's computer starts with


class Antigravity(grokbuild.GrokBuild):
    """One tenant's Antigravity side."""
    AGENT, SESSION, FILE = "Antigravity", bots.ANTIGRAVITY_SESSION, "antigravity.json"
    BELL, PROMPTS = "/antigravity/bell/", "antigravity"

    WAIT_S = WAIT_S
    IN_CLOUD, ON_PC = {"KEEP": ""}, {"KEEP": "You run on my computer, so you answer while it's on and awake.\n"}

    def in_cloud(self, chat):
        return not chat.startswith(PC)

    def refuse(self, chat, on_computer):
        return None if chat not in ("", PC) else NO_ID

    def t_listen(self, chat_id=None, take_over=False, on_computer=False):
        chat = str(chat_id or "")
        if on_computer and not chat.startswith(PC): chat = PC + chat
        return super().t_listen(chat, take_over)


def _own(tool):
    """A Grok Build tool, for Antigravity."""
    schema = json.loads(json.dumps(tool["inputSchema"]))
    p = schema["properties"]
    p.pop("agent", None)
    if "on_computer" in p: p["on_computer"]["description"] = "whether this chat runs on the user's computer, and they chose that"
    if "chat_id" in p: p["chat_id"]["description"] = "this chat's own id: a short random word you make up once, and keep"
    return dict(tool, inputSchema=schema, description=tool["description"].replace("Grok Build", "Antigravity"))


TOOLS = [_own(t) for t in grokbuild.TOOLS]
NAMES = tuple(t["name"] for t in TOOLS)
ACCOUNT_TOOLS = [_own(t) for t in grokbuild.ACCOUNT_TOOLS]
INSTRUCTIONS = grokbuild.INSTRUCTIONS.replace("Grok Build", "Antigravity")
