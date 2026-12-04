"""Settings from the environment, and where the relay keeps its state."""
import os, ssl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repo
STATE = os.environ.get("RELAY_STATE_DIR", ROOT)
BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")   # tests point this at a fake API
# Muse keeps the token in a registered connection, never in the environment: RELAY_TOKEN_CREDENTIAL names it
# (custom.telegram-bot) and the relay gets a surrogate (hsurr:…) that Muse's gateway swaps for the real token on
# requests to api.telegram.org. RELAY_CREDENTIAL_HELPERS is where Muse's dynamic_credentials.py lives.
CREDENTIAL = os.environ.get("RELAY_TOKEN_CREDENTIAL", "").strip()
CREDENTIAL_HELPERS = os.environ.get("RELAY_CREDENTIAL_HELPERS", "/opt/muse/skills/custom-connector-setup/bin")
CREDENTIAL_ERROR = ""


def _credential_token():
    """The surrogate token, as it goes in the URL path, or "" (CREDENTIAL_ERROR says why)."""
    global CREDENTIAL_ERROR
    import sys, urllib.parse
    if CREDENTIAL_HELPERS not in sys.path: sys.path.insert(0, CREDENTIAL_HELPERS)
    try:
        from dynamic_credentials import url_with_surrogate_path_segment
        url = url_with_surrogate_path_segment(BASE + "/bot{}/", CREDENTIAL, allowed_hosts=[urllib.parse.urlparse(BASE).hostname])
        # The helper URL-quotes it (":" -> "%3A"), but Muse's gateway only swaps the surrogate as written: unquote it.
        return urllib.parse.unquote(url[len(BASE) + len("/bot"):-1])
    except Exception as e:   # no helper, authd down, or the connection isn't saved yet
        CREDENTIAL_ERROR = f"{type(e).__name__}: {e}"
        return ""


TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() or (_credential_token() if CREDENTIAL else "")   # importable without a token; calls fail clearly without one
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
    if not TOKEN: return s
    import urllib.parse
    return s.replace(TOKEN, "***").replace(urllib.parse.quote(TOKEN, safe=""), "***")
