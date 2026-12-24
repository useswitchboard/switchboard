"""python3 -m server setup: asks for the bot's token, the agent and the server's public address, writes config.json (folder.py),
and says what to do next. Run again, Enter keeps an answer. The bot's owner and chats aren't in config.json: they stay.

    python3 -m server setup --new-key   a new key, and nothing else

What it makes itself: the key, new again when the agent changes to another app's (the last one's connector must not get in), and
the claim code, new again when the bot changes. It shows the key only in what the person needs it for, and never the token."""
import getpass, json, re, secrets, sys, urllib.error, urllib.request

from server import config
from server.agents.grokbuild import install_link
from server.selfhosted import folder

CLAUDE = """In https://claude.ai/settings/connectors, tap "Add custom connector":
     Name: Switchboard Chat
     URL:  {connector}
"""
CHATGPT = """In https://chatgpt.com/plugins, tap Add, then "Add custom MCP server":
     Name:           Switchboard Chat
     Server URL:     {connector}
     Authentication: No authentication
"""
SAY = """:
     Set up {page}"""
# What the person does last: their agent gets the connector's address (a Muse the key), and is told to set itself up
CONNECT = {
    "claude": CLAUDE + "   Then say this in a new session at https://claude.ai/code" + SAY,
    "duet": CLAUDE + "   Then say this to Claude Duet" + SAY,
    "chatgpt": CHATGPT + "   Then say this in a Work chat" + SAY,
    "codex": CHATGPT + "   Then say this in a Codex thread" + SAY,
    "dot": CHATGPT + "   Then say this to Dots" + SAY,
    "grokbot": """In Grok Bot's connectors, add a custom connector:
     Name:   Switchboard
     URL:    {connector}
     Run on: Grok Bot's computer
   Then say this to Grok Bot""" + SAY,
    "grokbuild": """In https://grok.com/dashboard/plugins?mcp=add, add a server:
     Name: Switchboard
     URL:  {connector}
   Then say this in a new Grok Build chat, with Cloud selected""" + SAY,
    "muse": "Say this to Muse" + SAY + """
   It shows a card that asks for a key. Type this one there, never into the chat:
     {key}""",
}
# The same without a public address, for the agents that can run on this computer
ON_THIS_COMPUTER = {
    "claude": """In a terminal, add the connector to Claude Code:
     claude mcp add --transport http --scope user switchboard {connector}
   If it says there's one already, remove that first:
     claude mcp remove --scope user switchboard
   Then start Claude Code and say this""" + SAY,
    "grokbuild": """In a terminal, add the connector to Grok Build, and click Install in the window that opens:
     {open} "{install}"
   Then say this in a new Grok Build chat, with This Mac or this computer selected""" + SAY,
}


def main(argv, ask=input, secret=getpass.getpass, say=print):
    """ask and secret ask a question and return what was typed; secret doesn't show it. Raises folder.Unusable."""
    if argv == ["--new-key"]:
        own = dict(folder.read(), key=new_key()); folder.write(own)
        say("The server has a new key. The old one works until you stop the server and start it again: python3 -m server\n")
        return say(f"Then give {folder.NAMES[own['agent']]} the new one, in place of the old:\n\n   {connect(own)}")
    if argv: raise folder.Unusable("usage: python3 -m server setup [--new-key]")
    had = folder.kept()
    try: own, bot = answers(had, ask, secret, say)
    except (EOFError, KeyboardInterrupt): raise folder.Unusable("\nStopped. Nothing was changed.") from None
    folder.write(own)
    say(f"""
Saved in {folder.home()}, for you only.{" The server has a new key, so its last agent can't get in once you start it again." if had.get("key", own["key"]) != own["key"] else ""} Now:

1. Open this link, and tap Start if Telegram shows it. It makes the bot yours, and it answers nobody before that{" (skip this if it's yours already)" if own["claim"] == had.get("claim") else ""}:
     https://t.me/{bot}?start=claim_{own["claim"]}

2. Start the server, and leave it running (if it runs already, stop it first):
     python3 -m server

3. {connect(own)}

The bot tells you in Telegram when it's ready. Write to it after that: what you send before doesn't reach your agent.""")


def answers(had, ask, secret, say):
    """(what config.json is to hold, the bot's @username)."""
    say("This sets up a Switchboard server of your own: one Telegram bot, answered by your agent."
        + ("\nIt's set up already. Enter keeps an answer. The bot's owner and chats stay." if had else ""))
    token, bot = ask_token(had.get("token"), secret, say)
    agent = ask_agent(had.get("agent"), ask, say)
    address = ask_address(agent, had.get("address"), ask, say)
    same_app = folder.AGENTS[had.get("agent", agent)] == folder.AGENTS[agent]
    same_bot = had.get("token", "").split(":")[0] == token.split(":")[0]
    return {"agent": agent, "token": token, "key": same_app and had.get("key") or new_key(),
            "claim": same_bot and had.get("claim") or secrets.token_urlsafe(16), "address": address}, bot


def new_key(): return secrets.token_urlsafe(32)


def ask_token(token, secret, say):
    """The bot's token, and the @username that Telegram says it has."""
    say("\nThe bot. To make one, write /newbot to @BotFather in Telegram. It gives you the bot's token.")
    bot = token and username(token)
    if token and not bot: say("Telegram doesn't accept the token you gave before any more.")
    while True:
        typed = secret(f"Another token (Enter keeps @{bot}): " if bot else "Token (it doesn't show as you type): ").strip()
        if bot and not typed: return token, bot
        got = folder.good("token", typed) and username(typed)
        if got: say(f"That's @{got}."); return typed, got
        say("Telegram doesn't accept that token. Copy it again from @BotFather.")


def username(token):
    """The @username of the token's bot, or None if Telegram refuses the token. Raises folder.Unusable when it can't say."""
    try:
        with urllib.request.urlopen(config.settings("", "telegram", token)["API"] + "getMe", b"", timeout=20, context=config.CTX) as r: return json.load(r)["result"]["username"]
    except Exception as e:   # its text may hold the address, and the token with it
        if isinstance(e, urllib.error.HTTPError) and e.code in folder.REFUSED: return None
        raise folder.Unusable("Telegram can't be reached to check the token. Nothing was changed: try again in a while.") from None


def ask_agent(agent, ask, say):
    say("\nThe agent that answers in it. Claude Code and Grok Build can run on this computer. In the cloud,\n"
        "they need this server to have a public address. So does every other agent.")
    names = list(folder.NAMES)
    for n, name in enumerate(names, 1): say(f"  {n}  {folder.NAMES[name]}")
    while True:
        typed = ask(f"Which one? 1 to {len(names)}" + (f" (Enter keeps {folder.NAMES[agent]})" if agent else "") + ": ").strip()
        if agent and not typed: return agent
        if re.fullmatch(f"[1-{len(names)}]", typed): return names[int(typed) - 1]


def ask_address(agent, address, ask, say):
    """https://… with nothing after the host, or "" where the agent runs on this computer."""
    say("\nThe server's public address, such as a tunnel's to " + folder.address({"address": ""}) + ". "
        + (f"Only for {folder.NAMES[agent]} in the cloud: on this computer it needs none." if agent in ON_THIS_COMPUTER else f"{folder.NAMES[agent]} needs one."))
    keeps = f" (Enter keeps {address}" + (", - removes it)" if agent in ON_THIS_COMPUTER else ")") if address else " (Enter for none)" if agent in ON_THIS_COMPUTER else ""
    while True:
        typed = ask(f"https://…{keeps}: ").strip().rstrip("/")
        if address and not typed: return address
        if agent in ON_THIS_COMPUTER and typed in ("", "-"): return ""
        if typed and folder.good("address", typed): return typed
        say("It starts with https:// and has nothing after the name, like https://switchboard.example.com")


def connect(own):
    """The last step, for this server's agent."""
    at = folder.address(own); connector = f"{at}/mcp/{own['key']}"
    return (CONNECT if own["address"] else ON_THIS_COMPUTER)[own["agent"]].format(
        connector=connector, key=own["key"], page=at + "/setup.md", install=install_link(connector), open="open" if sys.platform == "darwin" else "xdg-open")
