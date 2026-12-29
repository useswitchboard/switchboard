"""Who may use the bot (access.json), member rate limits, bot-to-bot loop guards, and the group context buffer."""
import json, os, re, threading, time



def load(R):
    try: return json.load(open(R.config.ACC))
    except Exception: return {"dmPolicy": "pairing", "allowFrom": [], "pending": {}}

def save(R, a):
    # atomic: a reader (a CLI, another thread or process) never sees a half-written file, which load() would
    # take for an empty access list
    R.state.write_json("access.json", a)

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

MESSAGE_MAX = 8000   # characters of one message kept as context or as a quote: a message typed in Telegram has at most 4096


def cut(text, n=MESSAGE_MAX):
    """The start of a text too long to pass on, and that it was cut: an agent that isn't told answers half of a message."""
    return text if len(text) <= n else f"{text[:n]}… [cut here: {len(text) - n} more characters]"


def remember_context(R, m, text):
    """Keep recent untriggered group messages, so the agent knows what was said since it was last addressed.
    It never triggers a reply. RELAY_CONTEXT = how many to keep (default 50, 0 = off), RELAY_CONTEXT_CHARS = how much text in all
    (default 20000). The oldest go first, and the agent is told how many (take_context)."""
    n = int(os.environ.get("RELAY_CONTEXT", "50"))
    if n <= 0: return
    f = m.get("from", {}); who = f.get("first_name", "") + (" [bot]" if f.get("is_bot") else "")
    photo = m.get("photo") or R.messenger.image_file_id(m)       # a picture sent as a file is a photo here too
    fi = None if photo else R.messenger.file_info(m)   # a PDF, text, audio …: kept, so its file_id reaches the agent
    tag = "[photo]" if photo else f"[file: {fi['file_name']}]" if fi else "[non-text]"
    has = photo or fi; text = cut(text)
    body = (text + " " + tag if text and has else text) or tag
    key = _ctx_key(m); q = R.access.CONTEXT.setdefault(key, []); q.append((f"{who}: {body}", m if has else None))
    room = int(os.environ.get("RELAY_CONTEXT_CHARS", "20000")); left_out = 0
    while len(q) > n or (len(q) > 1 and sum(len(line) for line, _ in q) > room): del q[0]; left_out += 1
    if left_out: R.access.LEFT_OUT[key] = R.access.LEFT_OUT.get(key, 0) + left_out
    R.access._save_context()

def take_context(R, m):
    """Return the context lines; photos are downloaded now (only when the bot is actually addressed). The group context
    is Telegram's (WhatsApp has no groups), so its photo helpers load when used."""
    items = R.access.CONTEXT.pop(_ctx_key(m), []); R.access._save_context()
    n = R.access.LEFT_OUT.pop(_ctx_key(m), 0)
    out = [f"[{n} earlier message{'s' * (n > 1)} left out: only the latest are here]"] if n else []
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
    in this chat for RELAY_BOT_IDLE seconds (default 300), the next one starts a new exchange (its count starts again), as a
    human message does. A loop is a fast back-and-forth, so it never goes quiet that long; a bot answering a request this
    bot's agent made later is not a loop. Returns whether one ended."""
    if not R.access.BOTRUN.get(cid) or time.time() - R.access.BOTLAST.get(cid, 0) <= float(os.environ.get("RELAY_BOT_IDLE", "300")): return False
    R.access.BOTRUN[cid] = 0; return True

REPEATS = 5        # the same text from a bot this often within 10 minutes looks like a loop; "please continue" twice doesn't
HELD_MAX = 20      # messages that wait in a chat: older ones become context
PERSON = "person"  # waits until a person writes
TWICE = "twice"    # sent twice at once: the second is dropped, as it says nothing new

def bot_guard(R, cid, uid, text, most, edited=False):
    """Telegram asks bots to make sure that an exchange between bots ends, and to slow down fast ones. None: let the message
    through. Otherwise it waits (hold): until the time this returns, or for a PERSON. TWICE: drop it.
    most: how many bot messages in a row get through. RELAY_BOT_TIMEOUT ends an exchange by its length too (default 0: off, as
    a slow exchange isn't a loop and the count ends every one)."""
    now = time.time(); h = hash(text.strip().lower()); gap = float(os.environ.get("RELAY_BOT_MIN_INTERVAL", "5"))
    seen = R.access.BOTSEEN.setdefault((cid, uid), {"last": 0, "hashes": {}, "start": now})
    seen["hashes"] = {k: v for k, v in ((k, [t for t in v if now - t < 600]) for k, v in seen["hashes"].items()) if v}
    same, mine = seen["hashes"].get(h, []), [x for x in R.access.HELD.get(cid, []) if x["uid"] == uid]
    if (same and now - same[-1] < gap) or (mine and now - mine[-1]["at"] < gap and mine[-1]["hash"] == h): return TWICE
    if R.access.BOTRUN.get(cid, 0) == 0: seen["start"] = now   # a new exchange
    longest = float(os.environ.get("RELAY_BOT_TIMEOUT", "0"))
    if R.access.BOTRUN.get(cid, 0) >= most or (longest > 0 and now - seen["start"] > longest) or len(same) >= REPEATS: return PERSON
    if mine: return mine[-1]["due"] or PERSON   # after the ones that wait already
    if edited: return now + gap                 # a bot may edit a message again and again while it works: only the last version counts
    return seen["last"] + gap if now - seen["last"] < gap else None

def let_through(R, cid, uid, text):
    """A bot's message goes to the agent: it counts."""
    now = time.time(); seen = R.access.BOTSEEN.setdefault((cid, uid), {"last": 0, "hashes": {}, "start": now})
    seen["hashes"].setdefault(hash(text.strip().lower()), []).append(now)
    seen["last"] = R.access.BOTLAST[cid] = now; R.access.BOTRUN[cid] = R.access.BOTRUN.get(cid, 0) + 1

# ---------------------------------------------------------------- bot messages that wait

def message_of(u): return u.get("message") or u.get("edited_message") or {}

def hold(R, cid, uid, u, text, due):
    """A bot's message waits: until due, or for a person (PERSON). Its newer version takes its place."""
    q = R.access.HELD.setdefault(cid, []); m = message_of(u)
    older = [x for x in q if message_of(x["u"]).get("message_id") == m.get("message_id")]
    if older:
        q[:] = [x for x in q if x not in older]
        if "message" in older[0]["u"]: u = {"update_id": u.get("update_id"), "message": m}   # the agent never saw it, so this is no correction
    q.append({"u": u, "uid": uid, "at": time.time(), "hash": hash(text.strip().lower()), "due": None if due == PERSON else due})
    while len(q) > HELD_MAX: old = message_of(q.pop(0)["u"]); R.access.remember_context(old, R.messenger.msg_text(old))
    R.access._save_held()

def drop_held(R, cid):
    """/stop or /new: what waits isn't a request any more, only something that was said."""
    for x in R.access.HELD.pop(cid, []): m = message_of(x["u"]); R.access.remember_context(m, R.messenger.msg_text(m))
    R.access._save_held()

def _load_held(R):
    """On disk, as the context is: a restart doesn't lose them."""
    try: return json.load(open(f"{R.config.STATE}/held.json"))
    except Exception: return {}

def _save_held(R):
    """After every change to what waits, so the loop that lets it through (server/apps/telegram/bot.py _joins_loop) looks too."""
    R.access.WAITS.set()
    try: R.state.write_json("held.json", {k: v for k, v in R.access.HELD.items() if v})
    except Exception: pass

def rate_ok(R, cid, uid):
    """Sliding-window limit for non-owner group members (RELAY_MEMBER_RATE per hour, default 20)."""
    lim = int(os.environ.get("RELAY_MEMBER_RATE", "20")); now = time.time()
    q = [t for t in R.access.RATE.get((cid, uid), []) if now - t < 3600]
    if len(q) >= lim: R.access.RATE[(cid, uid)] = q; return False, int(3600 - (now - q[0])) // 60 + 1
    q.append(now); R.access.RATE[(cid, uid)] = q; return True, 0


def per_bot(R):
    """This bot's own: the group context buffer and the bot messages that wait (both kept on disk), bot-to-bot exchanges
    (BOTRUN, BOTSEEN, BOTLAST) and the members' rate limits. WAITS: set when a bot message or a group's welcome starts to
    wait, for the loop that sees to them (server/apps/telegram/bot.py _joins_loop)."""
    return {"CONTEXT": R.access._load_context(), "LEFT_OUT": {}, "HELD": R.access._load_held(), "WAITS": threading.Event(), "BOTRUN": {}, "BOTSEEN": {}, "BOTLAST": {}, "RATE": {}}
