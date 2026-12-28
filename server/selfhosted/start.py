"""The self-hosted server's start: one person's one bot, on Telegram or WhatsApp, on the web server (server/app.py). Whoever has the
key may call, where the hosted server has a sign-in. Messages come by polling, everything is kept in the server's folder
(folder.py), and nobody listens to the reports.

    python3 -m server               at port 8765, or $PORT

* POST /mcp/<key>        the connector. Any other key, and /mcp without one, is an address this server doesn't have.
* POST /muse/<command>   the Muse's, with the key as its Bearer token.
* Everything else is the web server's own. There are no sign-in addresses."""
import hashlib, hmac, json, os, re, signal, sys, urllib.error

from server.selfhosted import folder

OWN, STATE = folder.read(), os.path.join(folder.home(), "state")
# Before the rest of server/ is imported: some of it reads these as it's imported. Without a public address, only this
# computer reaches the server, at the port that run() listens on.
os.environ["CLOUD_STATE_DIR"] = STATE
os.environ["CLOUD_PUBLIC_URL"] = folder.address(OWN)
APP, WHATSAPP_KEY = folder.app(OWN), folder.whatsapp_key(OWN)
if WHATSAPP_KEY: os.environ["CLOUD_KEY_SECRET"] = OWN["secret"]   # the bot keeps the key in state/ too, sealed (apps/whatsapp/bot.py)
from server import app  # noqa: E402
from server.app import BOTS, PUBLIC, WebHandler, hand_in, log, muse_provider, run, start_telegram_bot, start_whatsapp_bot  # noqa: E402
from server.apps.telegram import poll  # noqa: E402
from server.apps.whatsapp.onboard import check_key  # noqa: E402
from server.connector import bot_tools, setup_page  # noqa: E402

BOT, PLATFORM = OWN["bot"] if WHATSAPP_KEY else OWN["token"].split(":")[0], folder.AGENTS[OWN["agent"]]
AGENT = {"claude": "Claude", "chatgpt": "ChatGPT", "grokbot": "Grok Bot", "grokbuild": "Grok Build", "gemini": "Gemini", "muse": "Muse"}[PLATFORM]
# The one caller. The id is made from the key, so a new key ends what the old one subscribed to (ChatGPT's events).
OWNER = {"id": hashlib.sha256(OWN["key"].encode()).hexdigest()[:16], "user": "owner", "bots": [BOT], "platform": PLATFORM, "app": APP}
# The setup page's words for the bot's app (SETUP.md)
WORDS = {"telegram": {"BOT": "Telegram bot", "MESSAGE": "Message @<bot>.", "SECRETS": "a bot token", "FIRST": ""},
         "whatsapp": {"BOT": "WhatsApp agent", "MESSAGE": "Message your agent in WhatsApp.", "SECRETS": "the WhatsApp agent's API key",
                      "FIRST": "\n\nOnly the person who made the WhatsApp agent can write to it, and their first message makes them its owner. They said hi to "
                               "it when they set the server up. If it hasn't answered them in WhatsApp, tell them to say hi to it again."}}[APP]


def is_key(text):
    """Whether text is the key. How long that takes never tells how much of it is right, or how long the key is."""
    return hmac.compare_digest(*(hashlib.sha256(x.encode()).digest() for x in (text, OWN["key"])))


class Accounts:
    """The answers to what the web server doesn't know itself (server/ARCHITECTURE.md has the questions), for one owner with one bot."""

    def caller(self, door, headers):
        kind, _, key = (headers.get("Authorization") or "").partition(" ")
        return OWNER if kind == "Bearer" and is_key(key.strip()) and (PLATFORM == "muse") == (door == "/muse") else None

    def refuse(self, h, path, body):
        if path != "/mcp": return h._send(401, b'{"error":"NEEDS_LOGIN"}', extra={"WWW-Authenticate": "Bearer"})
        h._send(403, b'{"error":"this server\'s agent is Muse: it works on /muse, not MCP"}')   # with the right key only (H)

    def which_bot(self, caller, name, args, session=None):
        if PLATFORM == "muse" and name in ("bots", "new-bot"):
            log(f"[account] muse {name}")
            if name == "new-bot": raise ValueError(one_bot())
            return None, bot_line()
        if PLATFORM != "muse" and name in bot_tools.ACCOUNT_TOOLS: return None, Account()
        return bot_tools.resolve(caller, args, None, BOTS, name)

    def still_theirs(self, caller_id, bid): return (caller_id, bid) == (OWNER["id"], BOT)

    def look_first(self, h, path, query, body=b""): return False

    def other_address(self, h, path, query, body=b""): return False

    def setup_words(self):
        """The pages are open to everyone, so they say where the key goes and never what it is."""
        return {"CONNECTOR": f"{PUBLIC}/mcp/<key>", "PROVIDER": muse_provider(PUBLIC, ""), "AGENT": folder.NAMES[OWN["agent"]], "APP": folder.APPS[APP], **WORDS}

    def start_bots(self):
        if WHATSAPP_KEY: start_whatsapp_bot(BOT, [WHATSAPP_KEY], int(OWN["since"]))
        else: start_telegram_bot(BOT, OWN["token"])

    def fit_out(self, t):
        """What it raises, nothing catches: without its one bot this server has nothing to do (main)."""
        (self.fit_whatsapp if WHATSAPP_KEY else self.fit_telegram)(t)
        a = t.R.access.load(); before = folder.AGENTS.get(a.get("identity_platform"))
        if before not in (None, PLATFORM): t.disconnect()   # setup named another agent since: the last one is let go
        if WHATSAPP_KEY and before != PLATFORM: a["identity_platform"] = PLATFORM; t.R.access.save(a)   # a Telegram bot notes it itself
        t.agent_fn = lambda: AGENT
        t.connect_note = (f"⏳ Almost there: now connect {folder.NAMES[OWN['agent']]} to me, as the last step in your terminal says. "
                          "I'll message you here when I'm ready.")

    def fit_telegram(self, t):
        t.poller.claim()   # raises Taken
        try: t.R.messenger.call("getMe")   # a token that Telegram refuses is no use. If Telegram can't be reached, the start goes on trying
        except urllib.error.HTTPError as e:
            if e.code in folder.REFUSED: raise folder.Unusable(f"Telegram doesn't accept the bot's token: it was replaced, or the bot was deleted. {folder.SETUP}") from None
        except Exception: pass
        t.creator_fn, t.claim_code = t.owner, OWN["claim"]
        if not t.owner(): log("the bot has no owner yet: open the claim link that setup gave you")

    def fit_whatsapp(self, t):
        if check_key(WHATSAPP_KEY) == "invalid":   # as above
            raise folder.Unusable(f"WhatsApp doesn't accept the agent's key: it was replaced, or the agent was deleted. {folder.SETUP}")
        if not t.owner(): log("the WhatsApp agent has no owner yet: your first message to it makes it yours")


class Saving:
    """The files in the folder are all there is: nothing to bring back, and nothing more to keep."""
    def restore(self, folder, name): return True
    def save_now(self, name): pass


class Account:
    """The tools `bots` and `add_bot`, answered as a bot answers its own (app.py tool_call)."""
    def call_tool(self, name, args, ping, platform):
        if name == "add_bot": raise ValueError(one_bot())
        return bot_line(args.get("session_id"))
    def tools(self, platform): return bot_tools.extra_tools(platform, None, OWNER["app"])
    def log(self, *a): log("[account]", *a)
    def describe(self, e): return str(e) if isinstance(e, ValueError) else type(e).__name__
    def redact(self, s): return s


def bot_line(session_id=None):
    t = BOTS[BOT]; state, where = t.router_state(session_id)
    return "BOT " + json.dumps({"bot": t.handle(), "state": state, **({"session": where} if where else {}), "connected": True})


def one_bot(): return f"ONE_BOT: this server runs one bot, {BOTS[BOT].handle()}. Another bot needs a server of its own."


class H(WebHandler):
    """The self-hosted server's requests. The key is taken out of the connector's address before anything else sees the
    request, so nothing can log, report or repeat it."""
    def parse_request(self):
        if not super().parse_request(): return False
        path = self.path.partition("?")[0]
        if path.startswith("/mcp/") and is_key(path[5:]):
            self.path = "/mcp"; del self.headers["Authorization"]; self.headers["Authorization"] = "Bearer " + OWN["key"]
        elif path in app.MCP_PATHS or path.startswith("/mcp/") or any(is_key(x) for x in re.findall(r"(?a)[\w-]{32,}", self.path)): self.path = "/nowhere"
        return True

    def send_error(self, code, message=None, explain=None): super().send_error(code)   # Python's own message may quote the address


app.TELEGRAM = "poll"
hand_in(Accounts(), Saving(), setup_md=setup_page.page(OWN["agent"]), muse_setup="muse/own_setup")


def main():
    """Runs until it's stopped (Ctrl-C, or SIGTERM)."""
    stopping = []
    def stop(*_):
        if not stopping: stopping.append(True); sys.exit(0)   # only the first signal: another one must not cut short what's done below
    def look(server):
        if stopping: sys.exit(0)
    for s in (signal.SIGINT, signal.SIGTERM): signal.signal(s, stop)
    # Python drops an exit that's raised while it clears an object away, as it does after each request. So the web server's loop
    # looks too, twice a second or more, from where nothing drops it.
    app.Server.service_actions = look
    os.makedirs(STATE, mode=0o700, exist_ok=True)   # what people write is in there
    try: run(H)
    except poll.Taken as e: sys.exit(str(e))
    finally:
        for t in list(BOTS.values()): t.stop()   # it finishes the message it's handling, so that one doesn't come again
