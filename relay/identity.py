"""The bot's name and avatar, set once on first setup. Each platform's avatar generator is platforms/<id>/avatar.py."""
import json, os, random, sys, urllib.request

from . import avatar
from .access import save
from .config import API, CTX, STATE
from .telegram import call


PLATFORM_NAMES = {"claude": "Claude", "grokbot": "GrokBot", "muse": "Muse"}

def platform():
    return os.environ.get("RELAY_PLATFORM", "claude").lower().replace("grok", "grokbot").replace("grokbotbot", "grokbot")

def own_avatar():
    """The platform's own picture: RELAY_AVATAR, else avatar.png in the relay's state dir (the repo, by default)."""
    av = os.environ.get("RELAY_AVATAR", "") or os.path.join(STATE, "avatar.png")
    return av if os.path.isfile(av) else ""

def set_avatar(force_generate=False):
    """Set the bot's profile photo: the platform image (RELAY_AVATAR, fitted to the circular crop) or a freshly generated one.
    Returns the image bytes."""
    try:
        av = own_avatar()
        if av and not force_generate:
            data, fname = open(av, "rb").read(), os.path.basename(av)
            fitted = avatar.fit_to_circle(data)   # black background, shape centered and scaled to the circular crop
            if fitted: data, fname = fitted, "avatar.png"
            else: print("RELAY_AVATAR couldn't be read for fitting; uploading it as it is", file=sys.stderr, flush=True)
        else:
            data, fname = avatar.avatar_for(platform(), seed=str(random.random())), "avatar.png"   # platforms/<id>/avatar.py
            if data is None: return None   # this platform has no generator and no image of its own
        b = "----relay" + str(random.randint(10**9, 10**10))
        body = (f'--{b}\r\nContent-Disposition: form-data; name="photo"\r\n\r\n' + json.dumps({"type": "static", "photo": "attach://pic"}) + "\r\n").encode()
        body += f'--{b}\r\nContent-Disposition: form-data; name="pic"; filename="{fname}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
        req = urllib.request.Request(API + "setMyProfilePhoto", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
        with urllib.request.urlopen(req, timeout=60, context=CTX) as r: r.read()
        return data
    except Exception as e:
        print(f"setMyProfilePhoto failed: {e}", file=sys.stderr, flush=True); return None

def generates_avatars():
    # platforms that supply their own image don't regenerate, nor do platforms without a generator
    return not own_avatar() and avatar.has_avatar(platform())

def setup_identity(a):
    """One-time bot identity on first setup: platform name + avatar (platform image if given, else generated)."""
    if a.get("identity_set"): return
    plat = platform()
    name = os.environ.get("RELAY_BOT_NAME") or PLATFORM_NAMES.get(plat, plat.title())
    try: call("setMyName", name=name)
    except Exception as e: print(f"setMyName failed: {e}", file=sys.stderr, flush=True)
    set_avatar()
    a["identity_set"] = True; save(a)
