"""Settings from the environment, and where the relay keeps its state."""
import os, ssl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repo
STATE = os.environ.get("RELAY_STATE_DIR", ROOT)
BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")   # tests point this at a fake API
# The messenger: "telegram" or "whatsapp" (WhatsApp Agent Platform: one API key per agent chat), from RELAY_MESSENGER.
# No default: unset, it's None, and relay/messenger.py refuses to start (whoever runs the relay names its app).
MESSENGERS = {"telegram": "Telegram", "whatsapp": "WhatsApp"}   # each messenger's id -> its name
MESSENGER = os.environ.get("RELAY_MESSENGER", "").strip().lower() or None
if MESSENGER is not None and MESSENGER not in MESSENGERS:
    raise ValueError(f"RELAY_MESSENGER is {MESSENGER!r}: it's one of {', '.join(MESSENGERS)}")
WA_BASE = os.environ.get("WHATSAPP_API_BASE", "https://api.whatsapp.com").rstrip("/") + "/agent/v1"   # tests point this at a fake API
WA_KEYS = [k.strip() for k in (os.environ.get("WHATSAPP_AGENT_KEYS") or os.environ.get("WHATSAPP_AGENT_KEY") or "").split(",") if k.strip()]
TOKEN_NAME = {"telegram": "TELEGRAM_BOT_TOKEN", "whatsapp": "WHATSAPP_AGENT_KEYS"}.get(MESSENGER)
TOKEN = {"telegram": os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),   # importable without a token: calls fail clearly
         "whatsapp": WA_KEYS[0] if WA_KEYS else ""}.get(MESSENGER, "")   # whatsapp.py picks the key per agent
API = f"{BASE}/bot{TOKEN}/"
CA = os.environ.get("RELAY_CA_BUNDLE", "/root/.ccr/ca-bundle.crt")
CTX = ssl.create_default_context(cafile=CA) if os.path.exists(CA) else None
ACC = f"{STATE}/access.json"
TYP = f"{STATE}/typing"
# Tests only: shrinks the relay's fixed waits (a supergroup join's welcome hold, typing refresh, delivery retries).
TIME_SCALE = float(os.environ.get("RELAY_TIME_SCALE") or 1)
EFFECTS = {"🔥": "5104841245755180586", "👍": "5107584321108051014", "👎": "5104858069142078462",
           "❤️": "5159385139981059251", "🎉": "5046509860389126442", "💩": "5046589136895476101"}


def redact(s):
    """Text with the bot token removed (for logs, errors and status notices)."""
    s = str(s)
    import urllib.parse
    for t in ([TOKEN] if TOKEN else []) + (WA_KEYS if MESSENGER == "whatsapp" else []):
        s = s.replace(t, "***").replace(urllib.parse.quote(t, safe=""), "***")
    return s


def describe(e):
    """Readable, redacted error text (includes Telegram's description for HTTP errors)."""
    import json, urllib.error
    if isinstance(e, urllib.error.HTTPError):
        try: desc = json.load(e).get("description")
        except Exception: desc = None
        return redact(f"Telegram {e.code}: {desc or e.reason}")
    if isinstance(e, urllib.error.URLError): return redact(f"network error: {e.reason}")
    return redact(e)
