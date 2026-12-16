"""Who may use the bot (access.json), member rate limits, bot-to-bot loop guards, and the group context buffer."""
import json, os, re, time

from . import state
from .config import ACC, STATE


def load():
    try: return json.load(open(ACC))
    except Exception: return {"dmPolicy": "pairing", "allowFrom": [], "pending": {}}

def save(a):
    # atomic: a reader (a CLI, another thread or process) never sees a half-written file, which load() would
    # take for an empty access list
    state.write_json("access.json", a)

BOTRUN = {}; BOT_MAX = int(os.environ.get("RELAY_BOT_MAX", "5"))

def _load_context():
    """The context buffer is kept on disk, so a relay restart doesn't lose it (bots can't fetch chat history)."""
    try: return {k: [tuple(x) for x in v] for k, v in json.load(open(f"{STATE}/context.json")).items()}
    except Exception: return {}

def _save_context():
    try:
        tmp = f"{STATE}/context.json.tmp"; json.dump(CONTEXT, open(tmp, "w")); os.replace(tmp, f"{STATE}/context.json")
    except Exception: pass

CONTEXT = _load_context()

def _ctx_key(m):
    return str(m["chat"]["id"]) + (f":{m['message_thread_id']}" if m.get("is_topic_message") and m.get("message_thread_id") else "")

CHATTER = re.compile(r"^(ok(ay)?|k|kk|cool|nice|noice|great|thanks|thank you|thx|ty|lol|lmao|haha+|hehe+|wow|yes|yeah|yep|no|nope|got it|gotcha|sure|right|true|same|bravo|תודה|סבבה|אחלה|יופי|חח+|לול)[\s!.?]*$", re.I)

def is_chatter(t):
    """Smart-mode pre-filter: short acknowledgements and emoji-only messages never wake the model."""
    t = t.strip()
    return bool(CHATTER.match(t)) or not re.search(r"\w", t)

def remember_context(m, text):
    """Keep recent untriggered group messages, so the agent knows what was said since it was last addressed.
    It never triggers a reply. RELAY_CONTEXT = how many to keep (default 15, 0 = off)."""
    n = int(os.environ.get("RELAY_CONTEXT", "15"))
    if n <= 0: return
    f = m.get("from", {}); who = f.get("first_name", "") + (" [bot]" if f.get("is_bot") else "")
    body = (text or ("[photo]" if m.get("photo") else "[non-text]"))[:300]
    q = CONTEXT.setdefault(_ctx_key(m), []); q.append((f"{who}: {body}", m if m.get("photo") else None)); del q[:-n]
    _save_context()

def take_context(m):
    """Return the context lines; photos are downloaded now (only when the bot is actually addressed). The group context
    is Telegram's (WhatsApp has no groups), so its photo helpers load when used."""
    from .telegram.api import fetch_image, image_file_id
    out = []
    items = CONTEXT.pop(_ctx_key(m), []); _save_context()
    for line, pm in items:
        fid = image_file_id(pm) if pm else None
        img = fetch_image(pm) if pm else None
        tag = ", ".join(x for x in (img, fid and f"image_file_id {fid}") if x)
        out.append(line.replace("[photo]", f"[photo: {tag}]") if tag else line)
    return out

BOTSEEN = {}

def bot_guard(cid, uid, text):
    """Telegram's loop-prevention requirements: dedupe repeats, min interval per bot, and an exchange timeout."""
    now = time.time(); key = (cid, uid)
    h = hash(text.strip().lower()); seen = BOTSEEN.setdefault(key, {"last": 0, "hashes": {}, "start": now})
    seen["hashes"] = {k: v for k, v in seen["hashes"].items() if now - v < 600}
    if h in seen["hashes"]: return False                                  # duplicate within 10 min
    if now - seen["last"] < float(os.environ.get("RELAY_BOT_MIN_INTERVAL", "5")): return False   # too fast
    if BOTRUN.get(cid, 0) == 0: seen["start"] = now                       # new exchange after a human posted
    if now - seen["start"] > float(os.environ.get("RELAY_BOT_TIMEOUT", "900")): return False     # exchange too long
    seen["hashes"][h] = now; seen["last"] = now; return True

RATE = {}

def rate_ok(cid, uid):
    """Sliding-window limit for non-owner group members (RELAY_MEMBER_RATE per hour, default 20)."""
    lim = int(os.environ.get("RELAY_MEMBER_RATE", "20")); now = time.time()
    q = [t for t in RATE.get((cid, uid), []) if now - t < 3600]
    if len(q) >= lim: RATE[(cid, uid)] = q; return False, int(3600 - (now - q[0])) // 60 + 1
    q.append(now); RATE[(cid, uid)] = q; return True, 0
