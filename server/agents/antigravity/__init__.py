"""Antigravity (Google's agent platform) on Switchboard Cloud: one of its chats runs the bot, and listens for it.

It works like Grok Build (server/agents/grokbuild/, whose bell and tools it shares), with one difference: the chat starts
the waiting command in the background and ends its turn. When the command ends, Antigravity wakes the chat. Waiting costs no
model calls.

* The command runs as a daemon (run_command's IsDaemon). Antigravity stops other background commands after about 10 minutes
  (tested 2026-12-23).
* Its sign-in is told by its callback (server/account/oauth.py _platform_of), so it uses the connector's usual address, /mcp.

State, in the tenant's state dir: antigravity.json = {"bell"}, and router.json's session_id, "antigravity:<chat id>".
"""
import json

from server.account import bots
from server.agents import grokbuild

NO_ID = "NO_CHAT_ID: nothing was changed. Call listen again with chat_id: a short random word you make up once for this chat, and keep."


class Antigravity(grokbuild.GrokBuild):
    """One tenant's Antigravity side."""
    AGENT, SESSION, FILE = "Antigravity", bots.ANTIGRAVITY_SESSION, "antigravity.json"
    BELL, PROMPTS = "/antigravity/bell/", "antigravity"

    def refuse(self, chat):
        return None if chat else NO_ID


def _own(tool):
    """A Grok Build tool, for Antigravity."""
    schema = json.loads(json.dumps(tool["inputSchema"]))
    p = schema["properties"]
    p.pop("agent", None)
    if "chat_id" in p: p["chat_id"]["description"] = "this chat's own id: a short random word you make up once, and keep"
    return dict(tool, inputSchema=schema, description=tool["description"].replace("Grok Build", "Antigravity"))


TOOLS = [_own(t) for t in grokbuild.TOOLS]
NAMES = tuple(t["name"] for t in TOOLS)
ACCOUNT_TOOLS = [_own(t) for t in grokbuild.ACCOUNT_TOOLS]
INSTRUCTIONS = grokbuild.INSTRUCTIONS.replace("Grok Build", "Antigravity")
