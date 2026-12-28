"""python3 -m server setup: asks for the messaging app, the bot's token (or the WhatsApp agent's key), the agent and the server's
public address, writes config.json (folder.py), and says what to do next. Run again, Enter keeps an answer. The bot's owner and
chats aren't in config.json: they stay.

    python3 -m server setup --new-key   a new key, and nothing else

What it makes itself: the key, new again when the agent changes to another app's (the last one's connector must not get in), and
the claim code, new again when the bot changes. It shows the key only in what the person needs it for, and never the token.

On WhatsApp, the wait for the agent's first message is the hosted server's own (server/apps/whatsapp/onboard.py), without its
page. The agent's key is kept sealed, with a secret that's new for each key."""
import getpass, json, os, re, secrets, sys, time, urllib.error, urllib.request

from server import config
from server.agents.grokbuild import install_link
from server.apps.whatsapp import onboard
from server.selfhosted import folder
from server.storage import keybox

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
    "gemini": """Open this link, and connect the address it shows:
     https://gemini.google.com/customize/connectors?mcp_url={connector}
   Then say this in Gemini's Agent chat, https://gemini.google.com/agent""" + SAY,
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
        say(f"The server has a new key. The old one works until you stop the server and start it again: {command()}\n")
        return say(f"Then give {folder.NAMES[own['agent']]} the new one, in place of the old:\n\n   {connect(own)}")
    if argv: raise folder.Unusable("usage: python3 -m server setup [--new-key]")
    had = folder.kept()
    try: own, claim = answers(had, ask, secret, say)
    except (EOFError, KeyboardInterrupt): raise folder.Unusable("\nStopped. Nothing was changed.") from None
    folder.write(own); whatsapp = folder.app(own) == "whatsapp"
    steps = [*([claim] if claim else []), f"""Start the server, and leave it running (if it runs already, stop it first):
     {command()}""" + ("""
   Your agent then answers you in WhatsApp. If it doesn't, say hi to it again: your first message makes it yours.""" if whatsapp else ""), connect(own)]
    say(f"""
Saved in {folder.home()}, for you only.{" The server has a new key, so its last agent can't get in once you start it again." if had.get("key", own["key"]) != own["key"] else ""} Now:
""")
    for n, step in enumerate(steps, 1): say(f"{n}. {step}\n")
    say(f"The bot tells you in {folder.APPS[folder.app(own)]} when it's ready. Write to it after that: what you send before doesn't reach your agent.")


def command():
    """What starts the server where this setup said it is: at $PORT, if that's set."""
    return (f"PORT={os.environ['PORT']} " if os.environ.get("PORT") else "") + "python3 -m server"


def answers(had, ask, secret, say):
    """(what config.json is to hold, the step that makes the bot theirs, or None on WhatsApp)."""
    say("This sets up a Switchboard server of your own: one Telegram bot or WhatsApp agent, answered by your AI agent."
        + ("\nIt's set up already. Enter keeps an answer. The bot's owner and chats stay." if had else ""))
    say("\nThe messaging app you want to chat in.")
    app = choose(folder.APPS, folder.app(had), ask, say)
    if app == "whatsapp": bot, claim = ask_whatsapp(had, secret, say), None
    else:
        token, name = ask_token(had.get("token"), secret, say); same_bot = had.get("token", "").split(":")[0] == token.split(":")[0]
        bot = {"token": token, "claim": same_bot and had.get("claim") or secrets.token_urlsafe(16)}
        claim = ("Open this link, and tap Start if Telegram shows it. It makes the bot yours, and it answers nobody before that"
                 + (" (skip this if it's yours already)" if bot["claim"] == had.get("claim") else "") + f":\n     https://t.me/{name}?start=claim_{bot['claim']}")
    agent = ask_agent(app, had.get("agent"), ask, say)
    address = ask_address(agent, had.get("address"), ask, say)
    same_app = folder.AGENTS[had.get("agent", agent)] == folder.AGENTS[agent]
    return {"agent": agent, **bot, "key": same_app and had.get("key") or new_key(), "address": address}, claim


def choose(names, kept, ask, say):
    """One of names ({id: name}), by its number. kept: the id that Enter keeps, or None."""
    for n, name in enumerate(names.values(), 1): say(f"  {n}  {name}")
    while True:
        typed = ask(f"Which one? 1 to {len(names)}" + (f" (Enter keeps {names[kept]})" if kept in names else "") + ": ").strip()
        if kept in names and not typed: return kept
        if re.fullmatch(f"[1-{len(names)}]", typed): return list(names)[int(typed) - 1]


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


def ask_whatsapp(had, secret, say):
    """What config.json holds of a WhatsApp agent. Only WhatsApp knows which agent a key is for, and its first message says it."""
    say("\nThe agent in WhatsApp. To make one: Settings > Agents, and add an agent. Its key is in its chat: Chat info > API key.")
    key, found = folder.whatsapp_key(had), []
    works = onboard.check_key(key) if key else None
    if works == "invalid": say("WhatsApp doesn't accept the key you gave before any more."); key = None
    page = onboard.Onboarding(lambda key, agent, since, login, writer: found.append((agent, since)) or ("", "connected"), lambda *a: None, lambda key: None)
    while works != "unreachable":
        typed = secret("Another key (Enter keeps the agent you have): " if key else "Key (it doesn't show as you type): ").strip()
        if key and not typed: return {k: had[k] for k in folder.OF_WHATSAPP}
        code, got = page.submit(json.dumps({"key": typed}))
        if code == 200: break
        if code == 503: works = "unreachable"
        else: say("WhatsApp doesn't accept that key. Copy it again, the whole of it: Chat info > API key, in the agent's chat.")
    if works == "unreachable": raise folder.Unusable("WhatsApp can't be reached to check the key. Nothing was changed: try again in a while.")
    say("WhatsApp accepts it. Now say hi to your agent in WhatsApp: that tells this setup which agent it is. Waiting for it…")
    while not found:
        if page.poll("page=" + got["page"])["status"] not in ("waiting", "connected"):
            raise folder.Unusable(f"No message came, or WhatsApp stopped accepting the key. Nothing was changed. {folder.SETUP}")
        time.sleep(0.2)
    say("Got it. It answers you once the server runs.")
    new = secrets.token_urlsafe(32)
    return {"whatsapp": keybox.seal(typed, new), "secret": new, "bot": f"wa{found[0][0]}", "since": str(found[0][1])}


def ask_agent(app, agent, ask, say):
    say("\nThe AI agent that answers in it. Claude Code and Grok Build can run on this computer. In the cloud,\n"
        "they need this server to have a public address. So does every other agent.")
    return choose({a: name for a, name in folder.NAMES.items() if app != "whatsapp" or a in folder.ON_WHATSAPP}, agent, ask, say)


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
