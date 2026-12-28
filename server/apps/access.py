"""Who may use the bot (access.json), member rate limits, bot-to-bot loop guards, and the group context buffer."""
import json, os, re, time



def load(R):
    try: return json.load(open(R.config.ACC))
    except Exception: return {"dmPolicy": "pairing", "allowFrom": [], "pending": {}}

def save(R, a):
    # atomic: a reader (a CLI, another thread or process) never sees a half-written file, which load() would
    # take for an empty access list
    R.state.write_json("access.json", a)

BOT_MAX = int(os.environ.get("RELAY_BOT_MAX", "5"))

def _load_context(R):
    """The context buffer is kept on disk, so a relay restart doesn't lose it (bots can't fetch chat history)."""
    try: return {k: [tuple(x) for x in v] for k, v in json.load(open(f"{R.config.STATE}/context.json")).items()}
    except Exception: return {}

def _save_context(R):
    try:
        tmp = f"{R.config.STATE}/context.json.tmp"; json.dump(R.access.CONTEXT, open(tmp, "w")); os.replace(tmp, f"{R.config.STATE}/context.json")
    except Exception: pass

def _ctx_key(m):
    return str(m["chat"]["id"]) + (f":{m['message_thread_id']}" if m.get("is_topic_message") and m.get("message_thread_id") else "")

CHATTER = re.compile(r"^(ok(ay)?|k|kk|cool|nice|noice|great|thanks|thank you|thx|ty|lol|lmao|haha+|hehe+|wow|yes|yeah|yep|no|nope|got it|gotcha|sure|right|true|same|bravo|תודה|סבבה|אחלה|יופי|חח+|לול)[\s!.?]*$", re.I)

def is_chatter(t):
    """Smart-mode pre-filter: short acknowledgements and emoji-only messages never wake the model."""
    t = t.strip()
    return bool(CHATTER.match(t)) or not re.search(r"\w", t)

def remember_context(R, m, text):
    """Keep recent untriggered group messages, so the agent knows what was said since it was last addressed.
    It never triggers a reply. RELAY_CONTEXT = how many to keep (default 15, 0 = off)."""
    n = int(os.environ.get("RELAY_CONTEXT", "15"))
    if n <= 0: return
    f = m.get("from", {}); who = f.get("first_name", "") + (" [bot]" if f.get("is_bot") else "")
    fi = None if m.get("photo") else R.messenger.file_info(m)   # a PDF, text, audio …: kept, so its file_id reaches the agent
    tag = "[photo]" if m.get("photo") else f"[file: {fi['file_name']}]" if fi else "[non-text]"
    body = ((text + " " + tag if text and (m.get("photo") or fi) else text) or tag)[:300]
    q = R.access.CONTEXT.setdefault(_ctx_key(m), []); q.append((f"{who}: {body}", m if m.get("photo") or fi else None)); del q[:-n]
    R.access._save_context()

def take_context(R, m):
    """Return the context lines; photos are downloaded now (only when the bot is actually addressed). The group context
    is Telegram's (WhatsApp has no groups), so its photo helpers load when used."""
    out = []
    items = R.access.CONTEXT.pop(_ctx_key(m), []); R.access._save_context()
    for line, pm in items:
        fid = R.messenger.image_file_id(pm) if pm else None
        if pm and not fid:   # a file: its name, then the file_id the agent downloads with fetch_file (or why it can't)
            fi = R.messenger.file_info(pm) or {}
            R.events.handed_out(fi.get("file_id"))
            extra = f"file_id {fi['file_id']}" if fi.get("file_id") else fi.get("file_note")
            name = f"[file: {fi.get('file_name', '')}]"
            out.append(line.replace(name, f"[file: {fi.get('file_name', '')}, {extra}]", 1) if extra else line); continue
        R.events.handed_out(fid)
        img = R.messenger.fetch_image(pm) if pm else None
        tag = ", ".join(x for x in (img, fid and f"image_file_id {fid}") if x)
        out.append(line.replace("[photo]", f"[photo: {tag}]") if tag else line)
    return out

def end_quiet_exchange(R, cid):
    """A bot-to-bot exchange that has gone quiet is over: when no bot message addressed to this bot has been let through
    in this chat for RELAY_BOT_IDLE seconds (default 300), the next one starts a new exchange (its count and its
    RELAY_BOT_TIMEOUT clock start again), as a human message does. A loop is a fast back-and-forth, so it never goes
    quiet that long; a bot answering a request this bot's agent made later is not a loop."""
    if time.time() - R.access.BOTLAST.get(cid, 0) > float(os.environ.get("RELAY_BOT_IDLE", "300")): R.access.BOTRUN[cid] = 0

def bot_guard(R, cid, uid, text):
    """Telegram's loop-prevention requirements: dedupe repeats, min interval per bot, and an exchange timeout."""
    now = time.time(); key = (cid, uid)
    h = hash(text.strip().lower()); seen = R.access.BOTSEEN.setdefault(key, {"last": 0, "hashes": {}, "start": now})
    seen["hashes"] = {k: v for k, v in seen["hashes"].items() if now - v < 600}
    if h in seen["hashes"]: return False                                  # duplicate within 10 min
    if now - seen["last"] < float(os.environ.get("RELAY_BOT_MIN_INTERVAL", "5")): return False   # too fast
    if R.access.BOTRUN.get(cid, 0) == 0: seen["start"] = now                       # new exchange after a human posted
    if now - seen["start"] > float(os.environ.get("RELAY_BOT_TIMEOUT", "900")): return False     # exchange too long
    seen["hashes"][h] = now; seen["last"] = now; R.access.BOTLAST[cid] = now; return True

def rate_ok(R, cid, uid):
    """Sliding-window limit for non-owner group members (RELAY_MEMBER_RATE per hour, default 20)."""
    lim = int(os.environ.get("RELAY_MEMBER_RATE", "20")); now = time.time()
    q = [t for t in R.access.RATE.get((cid, uid), []) if now - t < 3600]
    if len(q) >= lim: R.access.RATE[(cid, uid)] = q; return False, int(3600 - (now - q[0])) // 60 + 1
    q.append(now); R.access.RATE[(cid, uid)] = q; return True, 0


def per_bot(R):
    """This bot's own: the group context buffer (kept on disk), bot-to-bot exchanges (BOTRUN, BOTSEEN, BOTLAST) and the members'
    rate limits."""
    return {"CONTEXT": R.access._load_context(), "BOTRUN": {}, "BOTSEEN": {}, "BOTLAST": {}, "RATE": {}}
