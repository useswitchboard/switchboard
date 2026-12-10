"""The Telegram Bot API: calls, uploads, replies (Markdown, buttons, files, effects), edits, reactions,
images, forum topics, and the typing indicator / Thinking… placeholder."""
import json, os, random, re, sys, threading, time, urllib.parse, urllib.request

from .config import API, BASE, CTX, EFFECTS, STATE, TIME_SCALE, TOKEN, TYP
from .format import hard_breaks, normalize


def call(method, **p):
    if not TOKEN: raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    data = urllib.parse.urlencode(p).encode()
    with urllib.request.urlopen(API + method, data, timeout=70, context=CTX) as r:
        return json.load(r)

def upload(method, field, name, data, **p):
    """multipart/form-data upload (sendDocument / sendPhoto)."""
    if not TOKEN: raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    b = "----relay" + str(random.randint(10**9, 10**10)); body = b""
    for k, v in p.items():
        body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(API + method, body, {"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=120, context=CTX) as r: return json.load(r)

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

def stream_draft(chat, text, markdown=True):
    """Simulated streaming (private chats): type the reply out via sendMessageDraft before the final send.
    Drafts are plain text, so Markdown markers (or HTML tags) are removed first."""
    if str(chat).startswith("-") or len(text) < 40: return
    if markdown:
        plain = md_to_plain(text)
        plain = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])", r"\1", plain)   # *italic*
        plain = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"\1", plain)                  # _italic_
    else:
        plain = re.sub(r"<[^>]+>", "", text).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    did = thinking_id(chat) or random.randint(1, 2**31 - 1); steps = 6
    hold = _REFRESHED.setdefault(str(chat), [0, 0])
    try:
        for k in range(1, steps):
            hold[1] = time.time() + 1   # keep typing_loop from resetting the draft to "Thinking…" mid-stream
            call("sendMessageDraft", chat_id=chat, draft_id=did, text=plain[: max(1, len(plain) * k // steps)])
            time.sleep(0.25)
    except Exception: pass

def progress(chat, text, prefix="⏳ "):
    """A status update for a chat or topic. In a private chat that's showing Thinking…, it becomes the text of
    that placeholder (which then turns into the reply), so nothing appears and disappears. Otherwise it's one
    status message per chat or topic, edited in place and removed when the final reply is sent.
    Returns False, sending nothing, when the user stopped this work (see late)."""
    key = str(chat); chat, th = (key.split(":", 1) + [None])[:2]
    if not th:
        th = reply_thread(chat) or None; key = _key(chat, th)
    if late(key): return False
    claim(key, auto=True)
    _touch(key)
    if not th and thinking_id(chat):
        _set_draft_text(chat, prefix + text)
        try: call("sendMessageDraft", chat_id=chat, draft_id=thinking_id(chat), text=prefix + text, can_stop="true")
        except Exception: pass
        return True
    os.makedirs(f"{STATE}/progress", exist_ok=True); fp = f"{STATE}/progress/{key}"
    mid = open(fp).read().strip() if os.path.exists(fp) else ""
    if mid:
        try: call("editMessageText", chat_id=chat, message_id=mid, text=prefix + text); return True
        except Exception: pass
    extra = {"message_thread_id": th} if th else {}
    r = call("sendMessage", chat_id=chat, text=prefix + text, disable_notification="true", **extra)
    open(fp, "w").write(str(r["result"]["message_id"]))
    return True

def clear_progress(key):
    key = str(key); fp = f"{STATE}/progress/{key}"
    if os.path.exists(fp):
        try: call("deleteMessage", chat_id=key.split(":", 1)[0], message_id=open(fp).read().strip())
        except Exception: pass
        os.remove(fp)

def keyboard(opts, approval=False):
    """Inline keyboard JSON, one button per row. Approval buttons carry a leading '!' (owner-only)."""
    opts = [o.strip() for o in opts if o and o.strip()]
    if not opts: return None
    if approval: opts = ["!" + o for o in opts]
    return json.dumps({"inline_keyboard": [[{"text": o.lstrip("!")[:60], "callback_data": o.encode()[:64].decode("utf-8","ignore")}] for o in opts]})

def split_text(text, n=4096):
    """Split at <= n chars, preferring paragraph / line / word boundaries."""
    out = []
    while len(text) > n:
        cut = max(text.rfind("\n\n", 0, n), text.rfind("\n", 0, n), text.rfind(" ", 0, n))
        if cut < n // 2: cut = n
        out.append(text[:cut]); text = text[cut:].lstrip("\n")
    return out + [text]

def _mid(r):
    return (r.get("result") or {}).get("message_id") if isinstance(r, dict) and isinstance(r.get("result"), dict) else None

_TAG = re.compile(r"</?(?:b|strong|i|em|u|ins|s|strike|del|a|code|pre|blockquote|tg-spoiler|span|tg-emoji)\b[^<>]*>|&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);")

def _esc(t):
    """Escape <, > and & for Telegram HTML, keeping the tags and entities it supports (so HTML replies still work)."""
    out, pos = [], 0
    for m in _TAG.finditer(t):
        out.append(t[pos:m.start()].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")); out.append(m.group()); pos = m.end()
    out.append(t[pos:].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    return "".join(out)

def _plain_esc(t): return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def md_to_html(text):
    """Markdown -> Telegram HTML, for the classic fallback when a Rich Markdown send is refused:
    code, bold, italic, strikethrough, links, headings, bullets and task lists. Existing HTML tags pass through."""
    out = []
    for k, seg in enumerate(re.split(r"```[^\n`]*\n?(.*?)```", text, flags=re.S)):
        if k % 2: out.append(f"<pre>{_plain_esc(seg.rstrip(chr(10)))}</pre>"); continue
        codes = []
        def keep(m): codes.append(f"<code>{_plain_esc(m.group(1))}</code>"); return f"\x00{len(codes)-1}\x00"
        seg = re.sub(r"`([^`\n]+)`", keep, seg)
        links = []
        def link(m): links.append((m.group(1), m.group(2))); return f"\x01{len(links)-1}\x01"
        seg = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", link, seg)
        seg = _esc(seg)
        seg = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", seg, flags=re.M)
        seg = re.sub(r"^(\s*)[-*+]\s+\[ \]\s+", r"\1☐ ", seg, flags=re.M)
        seg = re.sub(r"^(\s*)[-*+]\s+\[[xX]\]\s+", r"\1☑ ", seg, flags=re.M)
        seg = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", seg, flags=re.M)
        seg = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", seg)
        seg = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", seg)
        seg = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"<i>\1</i>", seg)
        seg = re.sub(r"(?<!\w)_(?=\S)([^_\n]+?)(?<=\S)_(?!\w)", r"<i>\1</i>", seg)
        seg = re.sub("\x01(\\d+)\x01", lambda m: '<a href="{}">{}</a>'.format(_plain_esc(links[int(m.group(1))][1]).replace('"', "&quot;"), _esc(links[int(m.group(1))][0])), seg)
        seg = re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], seg)
        out.append(seg)
    return "".join(out)

def md_to_plain(text):
    """Markdown markers removed, for the last-resort plain-text send."""
    t = re.sub(r"```[^\n`]*\n?(.*?)```", r"\1", text, flags=re.S)
    t = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"^#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t); t = re.sub(r"~~(.+?)~~", r"\1", t)
    return re.sub(r"`([^`\n]+)`", r"\1", t)

def _is_fence(line): return line.lstrip().startswith("```")

def md_parts(text, n=4096):
    """Split Markdown so each part's HTML (md_to_html) fits in n chars. Splits fall between lines; a code
    block cut in two is closed at the end of one part and reopened (same language) at the start of the next."""
    if len(md_to_html(text)) <= n: return [text]
    parts, cur, fence = [], [], None   # fence: the opening ``` line while inside a code block
    def body(lines, open_fence): return "\n".join(lines) + ("\n```" if open_fence else "")
    for line in text.split("\n"):
        nxt = (None if fence else line.strip()) if _is_fence(line) else fence
        if cur and len(md_to_html(body(cur + [line], nxt))) > n:
            parts.append(body(cur, fence)); cur = [fence] if fence else []
        while len(md_to_html(body(cur + [line], nxt))) > n:   # one line too long by itself: cut the longest prefix that fits
            lo, hi = 1, len(line)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if len(md_to_html(body(cur + [line[:mid]], nxt))) <= n: lo = mid
                else: hi = mid - 1
            sp = line.rfind(" ", 0, lo); cut = sp if sp > lo // 2 else lo
            parts.append(body(cur + [line[:cut]], nxt)); line = line[cut:].lstrip(" "); cur = [fence] if fence else []
        cur.append(line); fence = nxt
    if any(x.strip() for x in cur): parts.append(body(cur, fence))
    return parts

def send_classic(chat, text, extra, parse_mode="HTML", markdown=False):
    """sendMessage with parse_mode, falling back to plain text if the markup is rejected.
    markdown: text is Markdown (the Rich fallback), converted to HTML, or stripped for plain text.
    Text over Telegram's 4096-char limit is split (reply/effect on the first part, buttons on the last);
    Markdown is split so each converted part fits and code blocks stay closed."""
    if markdown and parse_mode: parts = md_parts(text)
    else: parts = split_text(text) if len(text) > 4096 else [text]
    ids = []
    for i, c in enumerate(parts):
        ex = {k: v for k, v in extra.items()
              if (k != "reply_markup" or i == len(parts) - 1) and (k not in ("reply_parameters", "message_effect_id") or i == 0)}
        if parse_mode:
            try: r = call("sendMessage", chat_id=chat, text=md_to_html(c) if markdown else c, parse_mode=parse_mode, **ex)
            except Exception: r = call("sendMessage", chat_id=chat, text=md_to_plain(c) if markdown else c, **ex)  # bad markup -> plain text
        else: r = call("sendMessage", chat_id=chat, text=c, **ex)
        ids.append(_mid(r))
    return ids

def send(chat, text, reply_to=None, parse_mode=None, claim_pending=True):
    """Send a reply (Markdown/HTML + BUTTONS/APPROVAL/EFFECT/FILE directives). Returns the sent message ids.
    reply_to: quote this message id. parse_mode: None = Rich Markdown with HTML fallback (default);
    "HTML"/"MarkdownV2" = classic only; "none" = plain text.
    claim_pending: an agent's reply may answer a pending smart-mode message (see claim), and it answers one
    pending request (see mark_typing). The relay's own replies (owner commands, /help) pass False so they
    never quote or 👀 a member's message, and leave the typing indicator and Thinking… as they are.
    An agent reply to work the user stopped (see late) is dropped: nothing is sent and the result is []."""
    chat = str(chat); th_override = None
    if ":" in chat: chat, th_override = chat.split(":", 1)
    text, files = extract_files(text)
    text = normalize(text, markdown=not parse_mode)   # literal \n -> newline; "a • b • c" -> a list
    btns = None; eff = None; lines = text.rstrip("\n").split("\n")
    for k, ln in enumerate(lines):
        if ln.startswith("EFFECT:"):
            eff = EFFECTS.get(ln[7:].strip()); del lines[k]; text = "\n".join(lines); break
    approval = False
    for k, ln in enumerate(lines):
        if ln.strip() == "APPROVAL":
            approval = True; del lines[k]; text = "\n".join(lines); break
    if approval and not (lines and lines[-1].startswith("BUTTONS:")):
        lines.append("BUTTONS: ✅ Approve | ❌ Deny")
    if lines and lines[-1].startswith("BUTTONS:"):
        btns = keyboard(lines[-1][8:].split("|"), approval)
        text = "\n".join(lines[:-1]) or "Choose:"
    th = th_override or reply_thread(chat, agent=claim_pending)
    key = _key(chat, th)
    if claim_pending and late(key, reply_to): return []
    if claim_pending:   # no "typing" while the reply goes out: one sent after it would show under the reply for ~5 s
        _REFRESHED.setdefault(key, [0, 0])[0] = time.time() + SEND_HOLD
    claimed = False   # this reply answers a smart-mode message it claims itself (never counted as pending)
    quote = None
    if claim_pending:
        clear_progress(key)
        # smart mode: answering a maybe_for_you message makes it a mention (👀 + quote)
        if reply_to: claimed = claim(chat, message_id=reply_to, typing=False)
        else: claimed = claim(key, typing=False, auto=True)
        _maybe_sent(chat, th)
        quote = take_quote(key, reply_to)   # the message this reply answers: reply_to, else the oldest waiting one
    if reply_to: quote = str(reply_to)
    rich = not parse_mode   # Rich Markdown unless the caller asks for a classic parse_mode
    pm = "HTML" if not parse_mode else (None if parse_mode.lower() in ("none", "plain") else parse_mode)
    base = {"message_thread_id": th} if th else {}; ids = []
    if text.strip() or not files:
        size = 30000 if rich else 4000
        chunks = [text[i:i+size] for i in range(0, max(len(text),1), size)]
        if claim_pending: stream_draft(chat, chunks[0], markdown=rich)
        for n, c in enumerate(chunks):
            extra = dict(base)
            if btns and n == len(chunks)-1: extra["reply_markup"] = btns
            if eff and n == 0 and not chat.startswith("-"): extra["message_effect_id"] = eff
            if quote and n == 0: extra["reply_parameters"] = json.dumps({"message_id": int(quote), "allow_sending_without_reply": True})
            if rich:
                try: ids.append(_mid(call("sendRichMessage", chat_id=chat, rich_message=json.dumps({"markdown": hard_breaks(c)}), **extra))); continue
                except Exception as e: print(f"sendRichMessage failed, falling back to HTML: {e}", file=sys.stderr, flush=True)
            ids += send_classic(chat, c, extra, pm, markdown=rich)
    for name, data in files:
        ids.append(_mid(upload("sendDocument", "document", name, data, chat_id=chat, **base)))
    if claim_pending and not claimed: answered(key)
    if claim_pending and key in _REFRESHED: _REFRESHED[key][0] = time.time()   # still pending: typing resumes in TYPING_EVERY
    return ids

def send_file(chat, path, caption=None, thread_id=None):
    """The send_file tool: images up to 10 MB as photos, anything else as a document. Returns a status line."""
    chat = str(chat); th = str(thread_id) if thread_id else None
    if ":" in chat: chat, th = chat.split(":", 1)
    if not th: th = reply_thread(chat) or None
    key = _key(chat, th)
    if late(key): return STOPPED
    photo = os.path.splitext(path)[1].lower() in (".jpg", ".jpeg", ".png", ".webp") and os.path.getsize(path) <= 10 * 1024 * 1024
    method, field = ("sendPhoto", "photo") if photo else ("sendDocument", "document")
    p = {"chat_id": chat}
    if caption: p["caption"] = caption[:1024]
    if th: p["message_thread_id"] = th
    quote = take_quote(key)   # like send: the file answers the oldest request waiting in its chat or topic
    if quote: p["reply_parameters"] = json.dumps({"message_id": int(quote), "allow_sending_without_reply": True})
    r = upload(method, field, os.path.basename(path).replace('"', "_"), open(path, "rb").read(), **p)
    answered(key)
    return f"sent file, message_id={r['result']['message_id']}"

def edit_message(chat, message_id, text, buttons=None, approval=False, parse_mode="HTML"):
    """Edit a message the bot sent (classic HTML with plain-text fallback); buttons replace the keyboard."""
    extra = {"reply_markup": keyboard(buttons, approval)} if buttons else {}
    pm = None if (parse_mode or "").lower() in ("", "none", "plain") else parse_mode
    p = dict(chat_id=chat, message_id=message_id, text=(text or " ")[:4096], **extra)
    if pm:
        try: return call("editMessageText", parse_mode=pm, **p)
        except Exception: pass
    return call("editMessageText", **p)

def react(chat, message_id, emoji):
    """Set (or with an empty emoji, clear) the bot's reaction on a message."""
    return call("setMessageReaction", chat_id=chat, message_id=message_id,
                reaction=json.dumps([{"type": "emoji", "emoji": emoji}] if emoji else []))

# Quotes: in groups, every request waiting for a reply (a mention, or a claimed smart-mode message) is queued per
# conversation, so each reply quotes the message it answers, in its own chat or topic.
#   quote/<key>   key = "<chat_id>" or "<chat_id>:<thread_id>"; the waiting message ids, one per line, oldest first
# An agent reply quotes its reply_to_message_id when given (and takes it off the queue), else the oldest waiting
# message. The relay's own notices never touch the queue. Clearing a conversation's activity clears its queue.
QUOTE = f"{STATE}/quote"
_QLOCK = threading.Lock()

def _quotes(key):
    try: return open(f"{QUOTE}/{key}").read().split()
    except Exception: return []

def _quotes_save(key, q):
    fp = f"{QUOTE}/{key}"
    try:
        if not q:
            if os.path.exists(fp): os.remove(fp)
            return
        os.makedirs(QUOTE, exist_ok=True); tmp = f"{QUOTE}/.{key}.tmp"
        open(tmp, "w").write("\n".join(q[-50:]) + "\n"); os.replace(tmp, fp)
    except Exception: pass

def queue_quote(chat, thread, message_id):
    """A request in this chat or topic now waits for a reply that will quote it."""
    key = _key(chat, thread)
    with _QLOCK:
        q = _quotes(key)
        if str(message_id) not in q: _quotes_save(key, q + [str(message_id)])

def take_quote(key, message_id=None):
    """An agent reply in this conversation answers one waiting message: message_id if it's queued, else the oldest.
    Takes it off the queue and returns its id (None if nothing is waiting)."""
    key = str(key)
    with _QLOCK:
        q = _quotes(key)
        if not q: return None
        pick = str(message_id) if message_id is not None and str(message_id) in q else q[0]
        q.remove(pick); _quotes_save(key, q)
        return pick

def clear_quotes(key):
    with _QLOCK: _quotes_save(str(key), [])

def reply_thread(chat, agent=True):
    """The forum topic for a reply to a chat given without a thread ("" for none). Platforms that know the topic
    pass "<chat_id>:<thread_id>", and then this isn't used; a plain chat id from them means the General topic or
    a group without topics. So for an agent's reply: no topic if a request outside any topic is waiting, else
    the topic of the oldest waiting request in the chat. With nothing waiting (and for the relay's own notices,
    sent right after the message they answer), the topic of the latest forwarded message (thread/<chat>)."""
    chat = str(chat)
    if agent and not chat.startswith("-"): agent = False   # private chats have no topics
    if agent:
        if _quotes(chat) or _pending(chat): return ""
        heads = []
        for f in os.listdir(QUOTE) if os.path.isdir(QUOTE) else []:
            if f.startswith(chat + ":"):
                q = _quotes(f)
                try: heads.append((int(q[0]), f.split(":", 1)[1]))
                except (IndexError, ValueError): pass
        if heads: return min(heads)[1]   # message ids grow within a chat: the smallest is the oldest
    try: return open(f"{STATE}/thread/{chat}").read().strip()
    except Exception: return ""

def ack(m):
    """Groups only: 👀 reaction on receipt + queue the message to quote in its reply.
    (Private chats already show the native Thinking… placeholder, so no reaction or quote there.)"""
    if m["chat"]["type"] == "private": return
    queue_quote(m["chat"]["id"], m.get("message_thread_id") if m.get("is_topic_message") else None, m["message_id"])
    try:
        call("setMessageReaction", chat_id=m["chat"]["id"], message_id=m["message_id"], reaction=json.dumps([{"type": "emoji", "emoji": "👀"}]))
    except Exception: pass

MAYBE_TTL = 900   # a smart-mode message not answered within 15 min is no longer claimed implicitly

def _maybe_load(chat):
    try: st = json.load(open(f"{STATE}/maybemsg/{chat}"))
    except Exception: st = {}
    now = time.time()
    sent = st.get("sent") if isinstance(st.get("sent"), dict) else {}   # per topic ("" = none): the agent's last reply
    return {"sent": sent, "pending": [e for e in st.get("pending", []) if now - e.get("t", 0) < MAYBE_TTL]}

def _maybe_save(chat, st):
    try:
        os.makedirs(f"{STATE}/maybemsg", exist_ok=True)
        json.dump(st, open(f"{STATE}/maybemsg/{chat}", "w"))
    except Exception: pass

def _maybe_sent(chat, th=""):
    """The agent replied in this chat or topic: its smart-mode messages received before now aren't claimed
    implicitly any more."""
    st = _maybe_load(chat)
    if st["pending"]: st["sent"][th] = time.time(); _maybe_save(chat, st)

def claim(chat, message_id=None, typing=True, auto=False):
    """Smart mode: the agent decided a pending maybe_for_you message is for it. Treat it exactly like a
    mention from here on: 👀 on it, the typing indicator (and Thinking…), and quote it in the reply.

    chat may be "<chat_id>:<thread_id>". message_id names the message; without it, the latest pending one
    (in that topic, if given). auto: an implicit claim by send/progress, which only takes a message in that
    same chat or topic received since the agent's last reply there, and never while a request there is waiting
    for its reply (its quote wins)."""
    chat = str(chat); th = ""
    if ":" in chat: chat, th = chat.split(":", 1)
    st = _maybe_load(chat)
    if message_id is not None:
        pick = next((e for e in st["pending"] if str(e["id"]) == str(message_id)), None)
    elif auto and _quotes(_key(chat, th)):
        pick = None
    elif auto:
        cands = [e for e in st["pending"] if e["th"] == th and e["t"] > st["sent"].get(th, 0)]
        pick = cands[-1] if cands else None
    else:
        cands = [e for e in st["pending"] if not th or e["th"] == th]
        pick = cands[-1] if cands else None
    if not pick: return False
    # this message is answered, and earlier ones in its topic were passed over
    st["pending"] = [e for e in st["pending"] if not (e["th"] == pick["th"] and e["t"] <= pick["t"])]
    _maybe_save(chat, st)
    key = _key(chat, pick["th"]); t = stopped_at(key)
    if t is not None:
        if pick["t"] <= t: return False   # stopped work: no 👀, typing or quote for it
        clear_stopped(key)                # a message received after the stop: a new request
    queue_quote(chat, pick["th"] or None, pick["id"])
    try: call("setMessageReaction", chat_id=chat, message_id=int(pick["id"]), reaction=json.dumps([{"type": "emoji", "emoji": "👀"}]))
    except Exception: pass
    if typing: mark_typing(chat, pick["th"] or None)
    return True

def remember_maybe(m):
    """Smart mode: remember a maybe_for_you group message, so it gets 👀 and a quote only if the agent answers it."""
    chat = str(m["chat"]["id"]); st = _maybe_load(chat)
    th = str(m["message_thread_id"]) if m.get("is_topic_message") and m.get("message_thread_id") else ""
    st["pending"] = (st["pending"] + [{"id": m["message_id"], "th": th, "t": time.time()}])[-50:]
    _maybe_save(chat, st)

def rich_text(rm):
    """Flatten a RichMessage (blocks of RichText) into plain text, so mentions and content are readable."""
    out = []
    def walk(x):
        if isinstance(x, str): return
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("text", "url", "plain") and isinstance(v, str): out.append(v)
                else: walk(v)
            if x.get("type", "").startswith("paragraph") or x.get("type") in ("section_heading", "list_item"): out.append("\n")
        elif isinstance(x, list):
            for v in x:
                if isinstance(v, str): out.append(v)   # plain text segments are bare strings
                else: walk(v)
    walk(rm.get("blocks", rm))
    return re.sub(r"[ \t]*\n[ \t\n]*", "\n", "".join(out)).strip()

def msg_text(m, default=""):
    """Text of any message: text, caption, or a flattened rich message."""
    if not m: return default
    return m.get("text") or m.get("caption") or (rich_text(m["rich_message"]) if m.get("rich_message") else "") or default

GETFILE_MAX = 20 * 1024 * 1024   # the largest file the Bot API's getFile downloads

def image_file_id(m):
    """The file_id of a message's photo (its largest size) or image document, or None.
    Worker sessions run in other containers, so events carry this id and workers fetch the photo themselves."""
    if m.get("photo"):
        sizes = [x for x in m["photo"] if x.get("file_size", 0) <= GETFILE_MAX] or m["photo"][:1]
        return max(sizes, key=lambda x: (x.get("file_size", 0), x.get("width", 0)))["file_id"]
    d = m.get("document") or {}
    if d.get("mime_type", "").startswith("image/") and d.get("file_size", 0) <= GETFILE_MAX: return d["file_id"]
    return None

FILE_KINDS = ("document", "audio", "voice", "video", "video_note", "animation")

def file_info(m):
    """A message's non-image attachment (a PDF, text, audio, voice note, video …) as event fields: file_id (workers
    download it with the fetch_file tool), file_name, file_type (MIME) and file_size. None when there's none, or it's
    an image (image_file_id covers those). A file over 20 MB, which the Bot API won't download, comes without file_id."""
    if not m or image_file_id(m): return None
    for kind in FILE_KINDS:
        f = m.get(kind)
        if not isinstance(f, dict) or not f.get("file_id"): continue
        d = {"file_name": str(f.get("file_name") or kind.replace("_", " ")), "file_type": str(f.get("mime_type") or "")}
        if f.get("file_size"): d["file_size"] = str(f["file_size"])
        if f.get("file_size", 0) <= GETFILE_MAX: d["file_id"] = f["file_id"]
        else: d["file_note"] = "over 20 MB: Telegram doesn't let bots download it"
        return {k: v for k, v in d.items() if v}
    return None

def _download(fid, stem, default_ext=".jpg"):
    """Download a file by file_id into the state dir's media/ folder. Returns the local path."""
    r = call("getFile", file_id=fid)
    if not r.get("ok"): raise RuntimeError(f"Telegram refused the file: {r.get('description')}")
    fp = r["result"]["file_path"]
    os.makedirs(f"{STATE}/media", exist_ok=True)
    out = f"{STATE}/media/{stem}{os.path.splitext(fp)[1] or default_ext}"
    with urllib.request.urlopen(f"{BASE}/file/bot{TOKEN}/{fp}", timeout=60, context=CTX) as r:
        open(out, "wb").write(r.read())
    return out

def fetch_image(m):
    """Download a photo (or image document) at a size small enough to base64 into a session message (~45KB)."""
    try:
        fid = None
        if m.get("photo"):
            sizes = sorted(m["photo"], key=lambda x: x.get("file_size", 0))
            ok = [x for x in sizes if x.get("file_size", 0) <= 45000] or sizes[:1]
            fid = ok[-1]["file_id"]
        elif (m.get("document") or {}).get("mime_type", "").startswith("image/") and m["document"].get("file_size", 0) <= 45000:
            fid = m["document"]["file_id"]
        if not fid: return None
        return _download(fid, f"{m['chat']['id']}_{m['message_id']}")
    except Exception:
        return None

def fetch_by_id(fid, prefix="img", default_ext=".jpg"):
    """Download the file behind an event's image_file_id or file_id, full size (the fetch_image and fetch_file tools)."""
    fid = str(fid).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", fid): raise ValueError("that isn't a Telegram file_id")
    import hashlib
    return _download(fid, f"{prefix}-" + hashlib.sha256(fid.encode()).hexdigest()[:16], default_ext)

def set_thread(m):
    """Remember the forum topic of the latest forwarded message (thread/<chat>): the fallback topic for a reply
    to a chat given without a thread (see reply_thread)."""
    os.makedirs(f"{STATE}/thread", exist_ok=True); fp = f"{STATE}/thread/{m['chat']['id']}"
    if m.get("is_topic_message") and m.get("message_thread_id"): open(fp, "w").write(str(m["message_thread_id"]))
    elif os.path.exists(fp): os.remove(fp)

_ME = {}; _TITLES = {}
# Telegram labels admins "Admin" by default; that isn't a tag anyone chose, so it means no tag.
DEFAULT_LABELS = {"admin", "administrator"}

def clean_title(t):
    t = (t or "").strip()
    return "" if t.lower() in DEFAULT_LABELS else t

def my_title(chat):
    """The bot's custom title in a group, cached 10 min.

    "" means the lookup succeeded and the bot has no tag (Telegram's default "Admin" label counts as none). None means the lookup failed
    and there is no cached value: callers must not treat that as "tag removed".
    """
    try:
        if "id" not in _ME: _ME["id"] = call("getMe")["result"]["id"]
        c = _TITLES.get(chat)
        if not c or time.time() - c[0] > 600:
            r = call("getChatMember", chat_id=chat, user_id=_ME["id"])["result"]
            c = (time.time(), clean_title(r.get("custom_title") or r.get("tag")))
            _TITLES[chat] = c
        return c[1]
    except Exception:
        c = _TITLES.get(chat)
        return c[1] if c else None

# Activity: while a chat (or forum topic) has requests waiting for an answer, it shows the typing indicator,
# and a private chat also shows the native Thinking… placeholder with a Stop button.
#   typing/<key>    key = "<chat_id>" or "<chat_id>:<thread_id>"; holds how many requests are pending; its
#                   mtime is the last activity (a new request or a progress update)
#   thinking/<chat> private chats: the placeholder's draft id, then optionally its text (a progress update)
# Each agent reply answers one request; the indicators stop when none is left, on Stop or /stop, or after
# RELAY_TYPING_TTL seconds (default 900) with no activity. After STILL_WORKING_AFTER seconds with no activity,
# a private chat's placeholder says "Still working…", so a long task (or a stuck one) is visible as such.
TYPING_EVERY, DRAFT_EVERY, STILL_WORKING_AFTER = 4 * TIME_SCALE, 10 * TIME_SCALE, 180
SEND_HOLD = 30   # longest a reply may take to go out before typing resumes anyway
STILL_WORKING = "⏳ Still working…"
_REFRESHED = {}

def _ttl():
    try: return float(os.environ.get("RELAY_TYPING_TTL", "900"))
    except ValueError: return 900.0

def _key(chat, thread=None):
    return f"{chat}:{thread}" if thread else str(chat)

def _pending(key):
    try: return int(open(f"{TYP}/{key}").read().strip() or 1)
    except FileNotFoundError: return 0
    except Exception: return 1

def _touch(key):
    if os.path.exists(f"{TYP}/{key}"):
        try: os.utime(f"{TYP}/{key}")
        except Exception: pass

def typing_loop():
    while True:
        for f in sorted(os.listdir(TYP)) if os.path.isdir(TYP) else []:
            try: activity_tick(f)
            except Exception: pass   # one chat failing (left, blocked…) never stops the others
        time.sleep(TIME_SCALE)

def activity_tick(key, now=None):
    """Refresh one conversation's indicators: typing every 4 s, the Thinking… draft every 10 s."""
    now = now or time.time(); fp = f"{TYP}/{key}"
    idle = now - os.path.getmtime(fp)
    if idle > _ttl(): clear_activity(key); return
    chat, th = (key.split(":", 1) + [None])[:2]; last = _REFRESHED.setdefault(key, [0, 0])
    if now - last[0] >= TYPING_EVERY:
        last[0] = now
        call("sendChatAction", chat_id=chat, action="typing", **({"message_thread_id": th} if th else {}))
    did = None if th else thinking_id(chat)
    if did and now - last[1] >= DRAFT_EVERY:
        last[1] = now
        text = STILL_WORKING if idle >= STILL_WORKING_AFTER else _draft_text(chat)
        call("sendMessageDraft", chat_id=chat, draft_id=did, text=text, can_stop="true")

def start_thinking(chat):
    """Private chats: native 'Thinking…' draft with a Stop button (sendMessageDraft with empty text).
    An existing placeholder is kept, so a second request doesn't make it flicker."""
    if str(chat).startswith("-") or thinking_id(chat): return
    os.makedirs(f"{STATE}/thinking", exist_ok=True); did = random.randint(1, 2**31 - 1)
    open(f"{STATE}/thinking/{chat}", "w").write(str(did))
    _REFRESHED.setdefault(str(chat), [0, 0])[1] = time.time()
    try: call("sendMessageDraft", chat_id=chat, draft_id=did, text="", can_stop="true")
    except Exception: pass

def thinking_id(chat):
    try: return int(open(f"{STATE}/thinking/{chat}").read().split("\n", 1)[0].strip())
    except Exception: return None

def _draft_text(chat):
    try: return open(f"{STATE}/thinking/{chat}").read().split("\n", 1)[1]
    except Exception: return ""

def _set_draft_text(chat, text):
    did = thinking_id(chat)
    if did: open(f"{STATE}/thinking/{chat}", "w").write(f"{did}\n{text}")

def stop_thinking(chat):
    try: os.remove(f"{STATE}/thinking/{chat}")
    except Exception: pass

def mark_typing(chat, thread=None):
    """A request arrived that the agent will answer: one more pending request for this chat or topic."""
    key = _key(chat, thread); os.makedirs(TYP, exist_ok=True)
    clear_stopped(key)   # a new request: the agent's answers count again
    n = _pending(key) + 1
    open(f"{TYP}/{key}", "w").write(str(n))
    last = _REFRESHED.setdefault(key, [0, 0])
    if time.time() - last[0] >= TYPING_EVERY:   # show typing at once, with the Thinking… bubble, not on the loop's next tick
        last[0] = time.time()
        try: call("sendChatAction", chat_id=chat, action="typing", **({"message_thread_id": thread} if thread else {}))
        except Exception: pass
    if not thread: start_thinking(chat)

def answered(key):
    """An agent reply was sent: one request fewer. If more are pending, a fresh Thinking… appears under
    the reply (the old placeholder became the reply); otherwise the indicators stop."""
    key = str(key); chat, th = (key.split(":", 1) + [None])[:2]
    n = _pending(key) - 1
    if n <= 0: clear_activity(key); return
    open(f"{TYP}/{key}", "w").write(str(n))
    if not th:
        text = _draft_text(chat)   # the remaining request's progress carries over to the new placeholder
        stop_thinking(chat); start_thinking(chat)
        if text:
            _set_draft_text(chat, text)
            try: call("sendMessageDraft", chat_id=chat, draft_id=thinking_id(chat), text=text, can_stop="true")
            except Exception: pass

def clear_activity(key):
    """Stop the typing indicator and Thinking… for a chat or topic (also used by Stop and /stop)."""
    key = str(key); chat, th = (key.split(":", 1) + [None])[:2]
    try: os.remove(f"{TYP}/{key}")
    except Exception: pass
    clear_quotes(key)
    _REFRESHED.pop(key, None)
    if not th: stop_thinking(chat)

# Stop: /stop or the Stop button ends the work in a chat or topic. An agent can't always be halted mid-task
# (an interrupted Claude worker may still finish a reply already under way), so the relay drops the agent's
# late replies, progress and files for that conversation itself:
#   stopped/<key>   when the work was stopped (a Unix time)
# The next request there (mark_typing, or a smart-mode message received after the stop and then claimed)
# lifts it, and so does RELAY_STOP_TTL (default 1800 s), so a stale flag can't swallow replies for long.
# The relay's own notices (claim_pending=False) always go out.
STOPPED = "dropped: the user stopped this task (/stop or Stop), so nothing was sent. Send nothing more for it."

def _stop_ttl():
    try: return float(os.environ.get("RELAY_STOP_TTL", "1800"))
    except ValueError: return 1800.0

def mark_stopped(key):
    """/stop or the Stop button: drop the agent's late output for this chat or topic until its next request."""
    try:
        os.makedirs(f"{STATE}/stopped", exist_ok=True)
        open(f"{STATE}/stopped/{key}", "w").write(str(time.time()))
    except Exception: pass

def clear_stopped(key):
    try: os.remove(f"{STATE}/stopped/{key}")
    except Exception: pass

def stopped_at(key):
    """When the work in this chat or topic was stopped, or None (never, lifted, or older than RELAY_STOP_TTL)."""
    try: t = float(open(f"{STATE}/stopped/{key}").read().strip())
    except Exception: return None
    if time.time() - t > _stop_ttl(): clear_stopped(key); return None
    return t

def late(key, reply_to=None):
    """True if agent output for this chat or topic belongs to work the user stopped. A smart-mode message received
    after the stop (reply_to, if given, else any in that topic) is a new request, so output for it goes out."""
    key = str(key); t = stopped_at(key)
    if t is None: return False
    chat, th = (key.split(":", 1) + [""])[:2]
    newer = [e for e in _maybe_load(chat)["pending"] if e["t"] > t and (str(e["id"]) == str(reply_to) if reply_to is not None else e["th"] == th)]
    return not newer

def can_change_info(chat):
    """True if the bot is an admin allowed to change the group's photo and description."""
    try:
        if "id" not in _ME: _ME["id"] = call("getMe")["result"]["id"]
        r = call("getChatMember", chat_id=chat, user_id=_ME["id"])["result"]
        return r.get("status") == "creator" or (r.get("status") == "administrator" and r.get("can_change_info"))
    except Exception: return False

def set_group_photo(chat, data, name="group.png"):
    """setChatPhoto with a square image (multipart upload)."""
    b = "----relay" + str(random.randint(10**9, 10**10))
    body = f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'.encode()
    body += f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(API + "setChatPhoto", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r: return json.load(r)

def set_group_description(chat, text):
    """setChatDescription (max 255 characters)."""
    return call("setChatDescription", chat_id=chat, description=text.strip()[:255])

def square_image(path):
    """Return a square, centered crop of a downloaded photo if Pillow is available; otherwise the original bytes."""
    try:
        from PIL import Image; import io
        im = Image.open(path).convert("RGB"); s = min(im.size)
        im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)).resize((512, 512))
        out = io.BytesIO(); im.save(out, "PNG"); return out.getvalue()
    except Exception:
        return open(path, "rb").read()
