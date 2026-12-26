"""Antigravity (Google's agent platform) on Switchboard Cloud: one of its chats, on the person's computer, runs the bot and listens for it.

It works like Grok Build (server/agents/grokbuild/, whose bell and tools it shares), with one difference: the waiting command
runs in the background, and its end wakes the chat. Waiting makes no model calls.

* It answers while the computer is on and awake, with Antigravity open: the person chooses that knowingly (ON_COMPUTER).
* A cloud chat can't run a bot: its computer has a daily allowance of time, which a waiting command uses up, and nothing else
  wakes it (ARCHITECTURE.md has the tests). The setup and the script say so, and set up nothing.
* A chat can't add a connector by itself: that ends with a code to paste. So the setup saves a script, sb.py, on the
  computer. It signs in (on the hosted service) and calls the connector's tools. A chat that has the connector uses that.
* The hosted service tells its sign-in by its callback, so it uses the connector's usual address, /mcp.

State, in the tenant's state dir: antigravity.json = {"bell"}, and router.json's session_id, "antigravity:<chat id>" (the
chats make up their ids themselves).
"""
import json, os, re, urllib.parse

from server.agents import grokbuild
from server.connector import prompts

CLOUD_CHAT = prompts.source("antigravity/cloud_chat")   # what a cloud chat tells its person
NO_ID = "NO_CHAT_ID: nothing was changed. Call listen again with chat_id: a short random word you make up once for this chat, and keep."
ON_COMPUTER = ("ON_COMPUTER: nothing was changed. If this is a cloud chat (its home folder is /home/antigravity), it can't run the bot. "
               "Tell the person: \"" + CLOUD_CHAT + "\" Otherwise it runs on their computer. Unless they already chose that, ask them: \"" +
               prompts.source("antigravity/ask") + "\" On any kind of yes (yes, go, sure), call listen again with \"on_computer\": true.")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sb.py"), encoding="utf-8") as _f:
    SB = _f.read().replace("{{CLOUD_CHAT}}", CLOUD_CHAT)   # served at /antigravity/sb
SESSION = "antigravity:"   # a chat's session id, as the server stores it: this and the chat's own id


def session_id(chat_id):
    """A chat's session id, as the server stores it, or None without a chat id."""
    chat = grokbuild.clean(chat_id)
    return SESSION + chat if chat else None


def folder(public):
    """Where a chat keeps the script for this server (a computer can have bots on several)."""
    return "~/.switchboard-cloud/" + re.sub(r"[^a-z0-9.-]", "", (urllib.parse.urlsplit(public).hostname or "cloud").lower())


class Antigravity(grokbuild.GrokBuild):
    """One tenant's Antigravity side."""
    AGENT, SESSION, FILE = "Antigravity", SESSION, "antigravity.json"
    BELL, PROMPTS = "/antigravity/bell/", "antigravity"

    TELLS_FIRST = False   # its turn ends while it waits: the last line of its first one says that the bot is ready (cloud_listen.md)
    LASTING, APPROVE, OLD = False, "", "replaced"   # a chat may start the command twice: no reason for it to stop

    def waiting(self, cloud, bell):
        return {"COMMAND": grokbuild.command(bell)}

    def values(self):
        return {"SB": folder(self.t.public) + "/sb"}

    def in_cloud(self, chat):
        return False

    def refuse(self, chat, on_computer):
        return NO_ID if not chat else None if on_computer else ON_COMPUTER


def _own(tool):
    """A Grok Build tool, for Antigravity: its setup picks the bot itself, so it has no CHOOSE."""
    schema = json.loads(json.dumps(tool["inputSchema"]))
    p = schema["properties"]
    p.pop("agent", None)
    if tool["name"] == "listen": p.pop("request")
    if "on_computer" in p: p["on_computer"]["description"] = "only after the user chose to run the bot in a chat on their computer"
    if "chat_id" in p: p["chat_id"]["description"] = "this chat's own id: a short random word you make up once, and keep"
    return dict(tool, inputSchema=schema, description=tool["description"].replace(grokbuild.CHOOSE, "").replace("Grok Build", "Antigravity"))


TOOLS = [_own(t) for t in grokbuild.TOOLS]
NAMES = tuple(t["name"] for t in TOOLS)
ACCOUNT_TOOLS = [_own(t) for t in grokbuild.ACCOUNT_TOOLS]
INSTRUCTIONS = grokbuild.INSTRUCTIONS.replace("Grok Build", "Antigravity")
