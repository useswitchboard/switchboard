"""Settings: the relay's own, from the environment, and each bot's (settings(): its state dir, messaging app and
token), which server/relay.py keeps as R.config."""
import os, ssl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repo
HOSTED = "https://mcp.useswitchboard.chat"   # the hosted server's address. A server's own texts take CLOUD_PUBLIC_URL, never this
MESSENGERS = {"telegram": "Telegram", "whatsapp": "WhatsApp"}   # each messenger's id -> its name
CA = os.environ.get("RELAY_CA_BUNDLE", "/root/.ccr/ca-bundle.crt")
CTX = ssl.create_default_context(cafile=CA) if os.path.exists(CA) else None
# Tests only: shrinks the relay's fixed waits (a supergroup join's welcome hold, typing refresh, delivery retries).
TIME_SCALE = float(os.environ.get("RELAY_TIME_SCALE") or 1)
EFFECTS = {"🔥": "5104841245755180586", "👍": "5107584321108051014", "👎": "5104858069142078462",
           "❤️": "5159385139981059251", "🎉": "5046509860389126442", "💩": "5046589136895476101"}
# The only emoji a bot can react with: core.telegram.org/bots/api#reactiontypeemoji
REACTIONS = ("❤ 👍 👎 🔥 🥰 👏 😁 🤔 🤯 😱 🤬 😢 🎉 🤩 🤮 💩 🙏 👌 🕊 🤡 🥱 🥴 😍 🐳 ❤‍🔥 "
             "🌚 🌭 💯 🤣 ⚡ 🍌 🏆 💔 🤨 😐 🍓 🍾 💋 🖕 😈 😴 😭 🤓 👻 👨‍💻 👀 🎃 🙈 😇 😨 "
             "🤝 ✍ 🤗 🫡 🎅 🎄 ☃ 💅 🤪 🗿 🆒 💘 🙉 🦄 😘 💊 🙊 😎 👾 🤷‍♂ 🤷 🤷‍♀ 😡")


def redact(R, s):
    """Text with the bot token removed (for logs, errors and status notices)."""
    s = str(s)
    import urllib.parse
    for t in ([R.config.TOKEN] if R.config.TOKEN else []) + (R.config.WA_KEYS if R.config.MESSENGER == "whatsapp" else []):
        s = s.replace(t, "***").replace(urllib.parse.quote(t, safe=""), "***")
    return s


def describe(R, e):
    """Readable, redacted error text (includes Telegram's description for HTTP errors)."""
    import json, urllib.error
    if isinstance(e, urllib.error.HTTPError):
        try: desc = json.load(e).get("description")
        except Exception: desc = None
        return R.config.redact(f"Telegram {e.code}: {desc or e.reason}")
    if isinstance(e, urllib.error.URLError): return R.config.redact(f"network error: {e.reason}")
    return R.config.redact(e)


def unreachable(e):
    """True when Telegram refused because this person can't get the bot's messages at all (they blocked it, deleted
    their account, or never opened a chat with it), so sending again later fails the same way."""
    import urllib.error
    if not isinstance(e, urllib.error.HTTPError): return False
    desc = (getattr(e, "description", "") or str(e)).lower()
    return e.code == 403 or (e.code == 400 and any(s in desc for s in ("chat not found", "user not found", "user is deactivated")))


def never_opened(e):
    """True when Telegram refused because this person never opened a chat with the bot. Not when they blocked it: they
    chose to hear nothing from it."""
    import urllib.error
    if not isinstance(e, urllib.error.HTTPError): return False
    desc = (getattr(e, "description", "") or str(e)).lower()
    return (e.code == 403 and "can't initiate conversation" in desc) or (e.code == 400 and "chat not found" in desc)


def no_network(e):
    """True when a call never reached the API: no route, refused, DNS, or a TLS handshake that timed out (urllib
    raises URLError for those, before the request goes out). Nothing was sent, so sending again later is safe.
    HTTPError is an answer from the API, and a timeout while reading the answer is not proof nothing was sent."""
    import urllib.error
    return isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError)


def settings(state_dir, messenger, token="", whatsapp_keys=()):
    """One bot's settings (R.config): where its state lives, its messaging app ("telegram" or "whatsapp": the
    WhatsApp Agent Platform, one API key per agent chat) and its token or keys."""
    if messenger not in MESSENGERS:
        raise ValueError(f"the messenger is {messenger!r}: it's one of {', '.join(MESSENGERS)}")
    keys = [k.strip() for k in whatsapp_keys or () if k and k.strip()]
    token = (token or "").strip() if messenger == "telegram" else (keys[0] if keys else "")   # whatsapp picks the key per agent
    # the apps' API addresses, read when the bot is made: tests point each bot at a fake API
    base = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
    wa_base = os.environ.get("WHATSAPP_API_BASE", "https://api.whatsapp.com").rstrip("/") + "/agent/v1"
    return {"BASE": base, "WA_BASE": wa_base,"STATE": state_dir, "MESSENGER": messenger, "MESSENGER_NAME": MESSENGERS[messenger],
            "WA_KEYS": keys if messenger == "whatsapp" else [],
            "TOKEN_NAME": {"telegram": "TELEGRAM_BOT_TOKEN", "whatsapp": "WHATSAPP_AGENT_KEYS"}[messenger],
            "TOKEN": token, "API": f"{base}/bot{token}/",
            "ACC": f"{state_dir}/access.json", "TYP": f"{state_dir}/typing"}


def from_env():
    """settings() from the environment, for a relay run as its own process (the tests' harness): RELAY_STATE_DIR,
    RELAY_MESSENGER (no default: whoever runs the relay names its app), TELEGRAM_BOT_TOKEN, WHATSAPP_AGENT_KEYS."""
    messenger = os.environ.get("RELAY_MESSENGER", "").strip().lower()
    if not messenger:
        raise RuntimeError("RELAY_MESSENGER isn't set: set it to " + " or ".join(MESSENGERS) + ", the app this relay talks to")
    keys = (os.environ.get("WHATSAPP_AGENT_KEYS") or os.environ.get("WHATSAPP_AGENT_KEY") or "").split(",")
    return settings(os.environ.get("RELAY_STATE_DIR", ROOT), messenger, os.environ.get("TELEGRAM_BOT_TOKEN", ""), keys)
