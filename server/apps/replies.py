"""What every messaging app's replies share: FILE: blocks, the queue of messages a reply quotes, the typing/pending
markers, the /stop flag that drops late output, smart-mode bookkeeping that tells a late reply from a new request,
and image squaring. server/apps/telegram/api.py and server/apps/whatsapp/api.py both build on it; neither builds on the other."""
import json, os, threading, time



def extract_files(text):
    """FILE: name [base64]\\n<<<\\n...\\n>>> blocks -> (text without blocks, [(name, bytes)])."""
    import base64, re
    files = []
    def grab(mo):
        name, enc, body = mo.group(1).strip(), mo.group(2), mo.group(3)
        try: data = base64.b64decode(body) if enc else body.encode()
        except Exception: data = body.encode()
        files.append((os.path.basename(name) or "file.txt", data)); return ""
    text = re.sub(r"^FILE:\s*(\S+)(\s+base64)?\s*\n<<<\n(.*?)\n>>>\s*$", grab, text, flags=re.S | re.M)
    return text.strip(), files

# Quotes: in groups, every request waiting for a reply (a mention, or a claimed smart-mode message) is queued per
# conversation, so each reply quotes the message it answers, in its own chat or topic.
#   quote/<key>   key = "<chat_id>" or "<chat_id>:<thread_id>"; the waiting message ids, one per line, oldest first
# An agent reply quotes its reply_to_message_id when given (and takes it off the queue), else the oldest waiting
# message. The relay's own notices never touch the queue. Clearing a conversation's activity clears its queue.

def _quotes(R, key):
    try: return open(f"{R.replies.QUOTE}/{key}").read().split()
    except Exception: return []

def _quotes_save(R, key, q):
    fp = f"{R.replies.QUOTE}/{key}"
    try:
        if not q:
            if os.path.exists(fp): os.remove(fp)
            return
        os.makedirs(R.replies.QUOTE, exist_ok=True); tmp = f"{R.replies.QUOTE}/.{key}.tmp"
        open(tmp, "w").write("\n".join(q[-50:]) + "\n"); os.replace(tmp, fp)
    except Exception: pass

def queue_quote(R, chat, thread, message_id):
    """A request in this chat or topic now waits for a reply that will quote it."""
    key = _key(chat, thread)
    with R.replies._QLOCK:
        q = R.replies._quotes(key)
        if str(message_id) not in q: R.replies._quotes_save(key, q + [str(message_id)])

def take_quote(R, key, message_id=None):
    """An agent reply in this conversation answers one waiting message: message_id if it's queued, else the oldest.
    Takes it off the queue and returns its id (None if nothing is waiting)."""
    key = str(key)
    with R.replies._QLOCK:
        q = R.replies._quotes(key)
        if not q: return None
        pick = str(message_id) if message_id is not None and str(message_id) in q else q[0]
        q.remove(pick); R.replies._quotes_save(key, q)
        return pick

def clear_quotes(R, key):
    with R.replies._QLOCK: R.replies._quotes_save(str(key), [])

def left_open(R, key, at=None):
    """How many requests of this conversation still wait after a reply (or skip: at None), by the bot's STILL_OPEN. The reply
    took one message to quote off the queue: those of the others it answered go too, so the next reply quotes its own."""
    n = R.replies._pending(key)
    if n <= 0: return 0
    left = R.handler.STILL_OPEN(key, n, at)
    if 0 < left < n - 1:
        with R.replies._QLOCK: R.replies._quotes_save(key, R.replies._quotes(key)[-left:])
    return left

MAYBE_TTL = 900   # a smart-mode message not answered within 15 min is no longer claimed implicitly

def _maybe_load(R, chat):
    try: st = json.load(open(f"{R.config.STATE}/maybemsg/{chat}"))
    except Exception: st = {}
    now = time.time()
    sent = st.get("sent") if isinstance(st.get("sent"), dict) else {}   # per topic ("" = none): the agent's last reply
    return {"sent": sent, "pending": [e for e in st.get("pending", []) if now - e.get("t", 0) < MAYBE_TTL]}

def _ttl():
    try: return float(os.environ.get("RELAY_TYPING_TTL", "900"))
    except ValueError: return 900.0

def _key(chat, thread=None):
    return f"{chat}:{thread}" if thread else str(chat)

def _pending(R, key):
    try: return int(open(f"{R.config.TYP}/{key}").read().strip() or 1)
    except FileNotFoundError: return 0
    except Exception: return 1

def counted(d):
    """Whether an event is a request that mark_typing counted: not a command, and not one that may need no answer."""
    return "chat_id" in d and not d.get("command") and "owner_claimed" not in d and not d.get("maybe_for_you") and not str(d.get("text") or "").startswith("[reaction]")

def expects_answer(d):
    """Not another bot's message, nor one in a smart group that may be for someone else, a stop or a correction."""
    return "chat_id" in d and not (d.get("maybe_for_you") or d.get("edited") or d.get("command") == "stop" or str(d.get("from") or "").endswith("[bot]"))

def not_handed(R, key):
    """The newest request here isn't handed to the agent now, so it doesn't count as pending: mark_typing counts it once it is."""
    n = R.replies._pending(key) - 1
    if n > 0: open(f"{R.config.TYP}/{key}", "w").write(str(n)); return
    try: os.remove(f"{R.config.TYP}/{key}")
    except FileNotFoundError: pass
    if ":" not in str(key) and hasattr(R.messenger, "stop_thinking"): R.messenger.stop_thinking(key)

def _touch(R, key):
    if os.path.exists(f"{R.config.TYP}/{key}"):
        try: os.utime(f"{R.config.TYP}/{key}")
        except Exception: pass

# Stop: /stop or the Stop button ends the work in a chat or topic. An agent can't always be halted mid-task
# (a Claude session may still finish a reply already under way), so the relay drops the agent's
# late replies, progress and files for that conversation itself:
#   stopped/<key>   when the work was stopped (a Unix time)
# The next request there (mark_typing, or a smart-mode message received after the stop and then claimed)
# lifts it, and so does RELAY_STOP_TTL (default 1800 s), so a stale flag can't swallow replies for long.
# The relay's own notices (claim_pending=False) always go out.
STOPPED = "dropped: the user stopped this task (/stop or Stop), so nothing was sent. Send nothing more for it."


class Queued(Exception):
    """An agent reply that couldn't reach the messaging app waits in the bot's outbox and goes out on its own when the
    app is reachable again (server/apps/telegram/api.py send). Its text is what the agent is told."""


class Unconfirmed(Exception):
    """An agent's message went out and the messaging app didn't confirm it, so it may be in the chat. It counts as sent: a
    second one could be a copy. Its text is what the agent is told."""
    def __init__(self):
        super().__init__("Telegram didn't confirm this message, so it may have arrived or not. Don't send it again: the person could get it twice.")

class TextNotSent(Exception):
    """A file went out, and the text for it, which was too long for a caption, didn't (all) follow."""
    def __init__(self, why): super().__init__(f"The file was sent, but not all of its text: {why}")

class TooLong(ValueError):
    """The agent's edit doesn't fit in one message: its own mistake (server/app.py tool_call)."""

def _stop_ttl():
    try: return float(os.environ.get("RELAY_STOP_TTL", "1800"))
    except ValueError: return 1800.0

def mark_stopped(R, key):
    """/stop or the Stop button: drop the agent's late output for this chat or topic until its next request."""
    try:
        os.makedirs(f"{R.config.STATE}/stopped", exist_ok=True)
        open(f"{R.config.STATE}/stopped/{key}", "w").write(str(time.time()))
    except Exception: pass

def clear_stopped(R, key):
    try: os.remove(f"{R.config.STATE}/stopped/{key}")
    except Exception: pass

def stopped_at(R, key):
    """When the work in this chat or topic was stopped, or None (never, lifted, or older than RELAY_STOP_TTL)."""
    try: t = float(open(f"{R.config.STATE}/stopped/{key}").read().strip())
    except Exception: return None
    if time.time() - t > _stop_ttl(): R.replies.clear_stopped(key); return None
    return t

def late(R, key, reply_to=None):
    """True if agent output for this chat or topic belongs to work the user stopped. A smart-mode message received
    after the stop (reply_to, if given, else any in that topic) is a new request, so output for it goes out."""
    key = str(key); t = R.replies.stopped_at(key)
    if t is None: return False
    chat, th = (key.split(":", 1) + [""])[:2]
    newer = [e for e in R.replies._maybe_load(chat)["pending"] if e["t"] > t and (str(e["id"]) == str(reply_to) if reply_to is not None else e["th"] == th)]
    return not newer

def square_image(path):
    """Return a square, centered crop of a downloaded photo if Pillow is available; otherwise the original bytes."""
    try:
        from PIL import Image; import io
        im = Image.open(path).convert("RGB"); s = min(im.size)
        im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)).resize((512, 512))
        out = io.BytesIO(); im.save(out, "PNG"); return out.getvalue()
    except Exception:
        return open(path, "rb").read()


def per_bot(R):
    """QUOTE: this bot's quote queue folder, and the lock its changes take."""
    return {"QUOTE": f"{R.config.STATE}/quote", "_QLOCK": threading.Lock()}


class Told:
    """What became of a notice to a bot's owner (tell_owner). True when it went. way: "bot" (in its own chat, as message id),
    "other" (tell_through: the manager bot, on the hosted server) or None. error: why the bot itself couldn't say it. edited: an earlier
    message says it, and there's no new one (server/outage.py)."""
    def __init__(self, way=None, id=None, error=None, edited=False): self.way, self.id, self.error, self.edited = way, id, error, edited
    def __bool__(self): return self.way is not None
