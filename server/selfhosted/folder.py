"""The self-hosted server's folder, ~/.switchboard or $SWITCHBOARD_HOME. Setup writes config.json, and the start reads it.

    config.json   {"agent":    which agent runs the bot, one of AGENTS,
                   "key":      whoever has it may call, as the agent (32 characters or more),
                   "address":  the server's public address, https://…, or "" without one,
                  and for a Telegram bot:
                   "token":    the bot's token from @BotFather,
                   "claim":    whoever opens t.me/<bot>?start=claim_<this> first owns the bot (16 to 58 characters),
                  or for a WhatsApp agent:
                   "whatsapp": the agent's API key, sealed (server/storage/keybox.py),
                   "secret":   what seals it, here and in state/,
                   "bot":      the bot's id, wa<agent id>,
                   "since":    when the key was given (unix time): what was written before that isn't answered}
    state/        what the server keeps while it runs. It makes this itself.

config.json holds secrets: one that other people on the computer can read isn't used."""
import json, os, re, tempfile

from server.storage import keybox

# setup's agent (a folder in server/agents/) -> the platform it calls from
AGENTS = {"claude": "claude", "duet": "claude", "chatgpt": "chatgpt", "codex": "chatgpt", "dot": "chatgpt", "grokbot": "grokbot",
          "grokbuild": "grokbuild", "gemini": "gemini", "muse": "muse"}
NAMES = {"claude": "Claude Code", "duet": "Claude Duet", "chatgpt": "ChatGPT", "codex": "Codex", "dot": "Dots", "grokbot": "Grok Bot",
         "grokbuild": "Grok Build", "gemini": "Gemini", "muse": "Muse"}
APPS = {"telegram": "Telegram", "whatsapp": "WhatsApp"}
SHAPES = {"agent": "|".join(AGENTS), "token": r"\d+:[\w-]+", "key": r"[\w-]{32,}", "claim": r"[\w-]{16,58}", "address": r"(https://[^/?#\s]+)?"}
OF_WHATSAPP = {"whatsapp": r"v1\.[\w=-]+", "secret": r"[\w-]{32,}", "bot": r"wa\d+", "since": r"\d+"}   # in place of token and claim
ON_WHATSAPP = [a for a in AGENTS if a != "muse"]   # a Muse can't run a WhatsApp agent, here or on the hosted server
SETUP = "Run: python3 -m server setup"
REFUSED = (401, 404)   # Telegram's answers to a token that no bot has


class Unusable(Exception):
    """The server can't start from this folder. Its text is one line for the person, and never holds a secret."""


def home(): return os.path.expanduser(os.environ.get("SWITCHBOARD_HOME") or "~/.switchboard")


def address(own):
    """Where agents reach the server: its public address, or this computer's own at its port, which only $PORT changes."""
    return own["address"] or f"http://localhost:{os.environ.get('PORT') or '8765'}"


def good(name, value): return bool(re.fullmatch({**SHAPES, **OF_WHATSAPP}[name], value, re.ASCII))


def names(own):
    """What config.json has to hold: a Telegram bot's, or a WhatsApp agent's if it has the key of one."""
    return ["agent", *OF_WHATSAPP, "key", "address"] if "whatsapp" in own else list(SHAPES)


def app(own): return "whatsapp" if "whatsapp" in own else "telegram" if "token" in own else None


def whatsapp_key(own):
    """The WhatsApp agent's key, or None: there's none, or something of it is missing or damaged."""
    return keybox.open_(own["whatsapp"], own["secret"]) if all(own.get(k) for k in OF_WHATSAPP) else None


def write(own):
    """Keep config.json, for this user only. One that's there is replaced in one step, so a server never reads half of it."""
    os.makedirs(home(), mode=0o700, exist_ok=True)
    fd, new = tempfile.mkstemp(dir=home(), suffix=".tmp")   # it makes the file with mode 600
    with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(own, f, indent=1)
    os.replace(new, os.path.join(home(), "config.json"))


def kept():
    """What's still good in config.json, for setup: a file with a mistake in it loses only that."""
    try:
        with open(os.path.join(home(), "config.json"), encoding="utf-8") as f: got = json.load(f)
    except (OSError, ValueError): return {}
    return {k: v for k, v in got.items() if k in names(got) and isinstance(v, str) and good(k, v)} if isinstance(got, dict) else {}


def read():
    """What config.json holds. Raises Unusable."""
    path = os.path.join(home(), "config.json")
    try:
        with open(path, encoding="utf-8") as f:
            if os.fstat(f.fileno()).st_mode & 0o077: raise Unusable(f"{path} holds secrets, and others can read it. Run: chmod 600 {path}")
            got = json.load(f)
    except FileNotFoundError: raise Unusable(f"Switchboard isn't set up on this computer: there's no {path}. {SETUP}") from None
    except (OSError, ValueError) as e: raise Unusable(f"{path} can't be read ({type(e).__name__}). {SETUP}") from None
    got = got if isinstance(got, dict) else {}; got = {k: str(got.get(k, "")) for k in names(got)}
    wrong = [k for k in got if not good(k, got[k]) or k == "agent" and app(got) == "whatsapp" and got[k] not in ON_WHATSAPP]
    if not wrong and app(got) == "whatsapp" and not whatsapp_key(got): wrong = ["whatsapp"]   # it isn't sealed with this secret
    if wrong: raise Unusable(f"{path}: {' and '.join(wrong)} missing or not valid. {SETUP}")
    return got
