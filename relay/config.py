"""Settings from the environment, and where the relay keeps its state."""
import os, ssl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repo
STATE = os.environ.get("RELAY_STATE_DIR", ROOT)
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()   # importable without a token; calls fail clearly without one
BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")   # tests point this at a fake API
API = f"{BASE}/bot{TOKEN}/"
CA = os.environ.get("RELAY_CA_BUNDLE", "/root/.ccr/ca-bundle.crt")
CTX = ssl.create_default_context(cafile=CA) if os.path.exists(CA) else None
ACC = f"{STATE}/access.json"
TYP = f"{STATE}/typing"
DEV_MODE = os.environ.get("RELAY_DEV_MODE", "0").strip().lower() in ("1", "true", "yes", "on")   # owner DMs (messages and button taps) carry "dev": true
EFFECTS = {"🔥": "5104841245755180586", "👍": "5107584321108051014", "👎": "5104858069142078462",
           "❤️": "5159385139981059251", "🎉": "5046509860389126442", "💩": "5046589136895476101"}


def redact(s):
    """Text with the bot token removed (for logs, errors and status notices)."""
    s = str(s)
    return s.replace(TOKEN, "***") if TOKEN else s
