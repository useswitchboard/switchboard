"""The self-hosted server's folder, ~/.switchboard or $SWITCHBOARD_HOME. Setup writes config.json, and the start reads it.

    config.json   {"agent":   which agent runs the bot, one of AGENTS,
                   "token":   the bot's token from @BotFather,
                   "key":     whoever has it may call, as the agent (32 characters or more),
                   "claim":   whoever opens t.me/<bot>?start=claim_<this> first owns the bot (16 to 58 characters),
                   "address": the server's public address, https://…, or "" without one}
    state/        what the server keeps while it runs. It makes this itself.

config.json holds secrets: one that other people on the computer can read isn't used."""
import json, os, re

# setup's agent (a folder in server/agents/) -> the platform it calls from
AGENTS = {"claude": "claude", "duet": "claude", "chatgpt": "chatgpt", "codex": "chatgpt", "dot": "chatgpt", "grokbot": "grokbot", "muse": "muse"}
SHAPES = {"agent": "|".join(AGENTS), "token": r"\d+:[\w-]+", "key": r"[\w-]{32,}", "claim": r"[\w-]{16,58}", "address": r"(https://[^/?#\s]+)?"}
SETUP = "Run: python3 -m server setup"


class Unusable(Exception):
    """The server can't start from this folder. Its text is one line for the person, and never holds a secret."""


def home(): return os.path.expanduser(os.environ.get("SWITCHBOARD_HOME") or "~/.switchboard")


def read():
    """What config.json holds. Raises Unusable."""
    path = os.path.join(home(), "config.json")
    try:
        with open(path, encoding="utf-8") as f:
            if os.fstat(f.fileno()).st_mode & 0o077: raise Unusable(f"{path} holds secrets, and others can read it. Run: chmod 600 {path}")
            got = json.load(f)
    except FileNotFoundError: raise Unusable(f"Switchboard isn't set up on this computer: there's no {path}. {SETUP}") from None
    except (OSError, ValueError) as e: raise Unusable(f"{path} can't be read ({type(e).__name__}). {SETUP}") from None
    got = {k: str(got.get(k, "")) if isinstance(got, dict) else "" for k in SHAPES}
    wrong = [k for k, shape in SHAPES.items() if not re.fullmatch(shape, got[k], re.ASCII)]
    if wrong: raise Unusable(f"{path}: {' and '.join(wrong)} missing or not valid. {SETUP}")
    return got
