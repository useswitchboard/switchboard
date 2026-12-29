"""The bot's name and avatar, set once on first setup. Each platform's avatar generator is server/agents/<id>/avatar.py."""
import json, os, random, sys, time, urllib.error, urllib.request

from server.agents import avatar
from server.config import CTX


def call(R, method, **p):
    """The Telegram Bot API (the bot's profile is a Telegram feature). A WhatsApp bot has none: there the call fails,
    and its callers log it like any failed call."""
    return R.messenger.call(method, **p)

PLATFORM_NAMES = {"claude": "Claude", "duet": "Claude Duet", "grokbot": "GrokBot", "grokbuild": "Grok Build", "antigravity": "Antigravity", "muse": "Muse", "chatgpt": "ChatGPT", "codex": "Codex", "dot": "Dot"}

def platform(R):
    """The agent this relay answers for, from RELAY_PLATFORM (grok counts as grokbot), or None: no agent is the default
    (on Switchboard Cloud the service sets it per bot, once an agent connects)."""
    p = os.environ.get("RELAY_PLATFORM", "").strip().lower()
    return {"grok": "grokbot"}.get(p, p) or None

def own_avatar(R):
    """The platform's own picture: RELAY_AVATAR, else avatar.png in the relay's state dir (the repo, by default)."""
    av = os.environ.get("RELAY_AVATAR", "") or os.path.join(R.config.STATE, "avatar.png")
    return av if os.path.isfile(av) else ""

def own_name(R):
    """The bot's name: RELAY_BOT_NAME, else name.txt in the relay's state dir (an agent's own name, such as the one its
    owner gave a Muse), else the platform's name ("Claude", "ChatGPT", "GrokBot", "Muse")."""
    name = os.environ.get("RELAY_BOT_NAME", "").strip()
    if not name:
        try:
            with open(os.path.join(R.config.STATE, "name.txt"), encoding="utf-8") as f: name = f.readline().strip()
        except OSError: pass
    plat = R.identity.platform()
    return (name or PLATFORM_NAMES.get(plat) or (plat.title() if plat else "Switchboard"))[:64]   # Telegram's limit for a bot's name

def set_avatar(R, force_generate=False):
    """Set the bot's profile photo: the platform image (RELAY_AVATAR, fitted to the circular crop) or a freshly generated one.
    Returns the image bytes."""
    try:
        av = R.identity.own_avatar()
        if av and not force_generate:
            data, fname = open(av, "rb").read(), os.path.basename(av)
            fitted = avatar.fit_to_circle(data)   # black background, shape centered and scaled to the circular crop
            if fitted: data, fname = fitted, "avatar.png"
            else: print("RELAY_AVATAR couldn't be read for fitting; uploading it as it is", file=sys.stderr, flush=True)
        else:
            data, fname = avatar.avatar_for(R.identity.platform(), seed=str(random.random())), "avatar.png"   # server/agents/<id>/avatar.py
            if data is None: return None   # this platform has no generator and no image of its own
        b = "----relay" + str(random.randint(10**9, 10**10))
        body = (f'--{b}\r\nContent-Disposition: form-data; name="photo"\r\n\r\n' + json.dumps({"type": "static", "photo": "attach://pic"}) + "\r\n").encode()
        body += f'--{b}\r\nContent-Disposition: form-data; name="pic"; filename="{fname}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
        req = urllib.request.Request(R.config.API + "setMyProfilePhoto", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
        with urllib.request.urlopen(req, timeout=60, context=CTX) as r: r.read()
        return data
    except Exception as e:
        print(f"setMyProfilePhoto failed: {e}", file=sys.stderr, flush=True); return None

def generates_avatars(R):
    # platforms that supply their own image don't regenerate, nor do platforms without a generator
    return not R.identity.own_avatar() and avatar.has_avatar(R.identity.platform())

DEFAULT_NAMES = set(PLATFORM_NAMES.values()) | {"Switchboard", ""}   # names we gave, never the owner

def _named_by_owner(R, ours=""):
    """True when the bot's current name is one its owner chose (in Telegram's Create Bot dialog, or @BotFather): not one
    of our defaults, and not the last name we set (an agent's own, such as a Muse's or a Grok Bot's). Then no name
    replaces it. A failed read counts as ours (the old behavior)."""
    try: r = (R.identity.call("getMyName") or {}).get("result")
    except Exception: return False
    cur = str(r.get("name") or "").strip() if isinstance(r, dict) else ""
    return isinstance(r, dict) and cur not in DEFAULT_NAMES and cur != ours

def setup_identity(R, a, force=False):
    """Bot identity on first setup and when the agent changes: its name (see own_name) + avatar (platform image if
    given, else generated). The name follows the agent (its default, or its own, like a Muse its owner named) while the
    bot's name is one of ours: a name the owner chose always stays."""
    if a.get("identity_set") and not force: return
    name = R.identity.own_name()
    try:
        if R.identity._named_by_owner(a.get("name_set", "")): print("keeping the name its owner gave the bot", file=sys.stderr, flush=True)
        else: R.identity._set_name(a, name)
    except Exception as e: print(f"setMyName failed: {e}", file=sys.stderr, flush=True)
    R.identity.set_avatar()
    a["identity_set"] = True; R.access.save(a)


def _set_name(R, a, name):
    """setMyName. Telegram limits how often a bot is renamed: a 429 keeps the name in name_pending, with the time it may be
    tried again, for retry_name. Other errors go up, as before."""
    try: R.identity.call("setMyName", name=name)
    except urllib.error.HTTPError as e:
        if e.code != 429: raise
        try: wait = int(json.loads(e.read() or b"{}").get("parameters", {}).get("retry_after") or 60)
        except Exception: wait = 60
        a["name_pending"] = [name, time.time() + wait]
        print(f"setMyName: Telegram asks to wait {wait}s; the name is set then", file=sys.stderr, flush=True)
        return False
    a["name_set"] = name; a.pop("name_pending", None)
    return True

def retry_name(R, a):
    """A name Telegram turned down for now (429) is set once its wait is over. True when it was set now."""
    p = a.get("name_pending")
    if not p or time.time() < p[1]: return False
    try: ok = R.identity._set_name(a, p[0])
    except Exception as e:
        print(f"setMyName failed: {e}", file=sys.stderr, flush=True); a.pop("name_pending", None); ok = False
    R.access.save(a)
    if ok: print(f"the bot's name is set now: {p[0]}", file=sys.stderr, flush=True)
    return ok


def track_bot(R, bot_id):
    """Remember which bot this state belongs to. When the token is now a different bot's (the owner switched bots,
    keeping the state), that bot gets the platform's name and avatar too: an owner who claimed the old bot never
    sends the new one the /start that would set them. State from before bot_id was kept just records it."""
    a = R.access.load(); prev = a.get("bot_id")
    if prev == bot_id: return False
    a["bot_id"] = bot_id
    if prev is not None and a.get("owner"):
        print(f"the token is a different bot now ({prev} -> {bot_id}): setting its name and avatar", file=sys.stderr, flush=True)
        a["identity_set"] = False; R.access.save(a); R.identity.setup_identity(a); return True
    R.access.save(a); return False
