"""The Telegram Bot API: calls, uploads, replies (Markdown, buttons, files, effects), edits, reactions,
images, forum topics, and the typing indicator / Thinking… placeholder."""
import html, http.client, io, json, os, random, re, sys, threading, time, urllib.error, urllib.parse, urllib.request

from server import bigfiles, reports
from server.config import EFFECTS, REACTIONS, TIME_SCALE, no_network
from server.apps.events import WrongFileId
from server.apps.telegram import connect, reach
from server.apps.format import code_blocks, has_markdown, hard_breaks, md_to_plain, normalize, prices, split
from server.apps.replies import (STOPPED, _key, _maybe_load, _pending, _quotes, _touch, _ttl,  # noqa: F401 (shared by every app)
                                      Queued, TextNotSent, TooLong, Unconfirmed, clear_quotes, clear_stopped, extract_files, late, mark_stopped,
                                      queue_quote, square_image, stopped_at, take_quote)

# One Telegram call's limit once it's connected, for each step (sending, each read). The Bot API answers in about a second,
# so a call this slow is a network that doesn't get through. Connecting has its own, shorter limit (connect.py).
CALL_TIMEOUT = 20
SEND_TIMEOUT = 30      # a message's: Telegram's answer is the only way to know that it arrived. Its docs name no time to wait
SLOW = 10              # a message confirmed later than this is logged, with the time it took: is SEND_TIMEOUT right?
AGAIN_AFTER = 2        # seconds before a message without a clear answer goes out once more
UPLOAD_TIMEOUT = 120   # the wait for the answer to a file, once it's all sent
UPLOAD_STALL = 20      # a file Telegram takes nothing of for this long is sent again, once, on a new connection
WAIT_MAX = 30          # an agent's message waits this long at most when Telegram asks for a wait (429): the agent's call is open meanwhile
OUTBOX_RETRY = 15      # seconds between tries to send what waits in the outbox
OUTBOX_MAX_AGE = 3600  # a reply still not out after an hour is dropped, and the drop logged


def _bid(R): return R.config.TOKEN.split(":", 1)[0]


def _refused(e):
    """Telegram's refusal as an HTTPError that says why: "HTTP Error 400: Bad Request: chat not found", its JSON
    still readable (e.read()), plus .description and .retry_after (a 429's wait in seconds, else 0). Its address (.url)
    comes without the token. Its result for plugins, in Telegram's own error shape."""
    try: body = e.read()
    except Exception: body = b""
    try: said = json.loads(body or b"{}"); desc = str(said.get("description") or "")[:200]
    except Exception: said, desc = {}, ""
    url = re.sub(r"/bot[^/]*", "/bot***", e.url or "")
    err = urllib.error.HTTPError(url, e.code, f"{e.msg}: {desc.split(': ', 1)[-1]}" if desc else e.msg, e.hdrs, io.BytesIO(body))
    err.description = desc
    try: err.retry_after = int((said.get("parameters") or {}).get("retry_after") or 0)
    except Exception: err.retry_after = 0
    return err, {"ok": False, "error_code": e.code, "description": desc or f"HTTP {e.code}", "error": f"HTTPError: {err}"[:300]}

# After a send that failed, what it was decides what comes next:
#   refused      Telegram didn't take the text (its markup, most often): the same in another format may get through
#   maybe_sent   the request went out and no clear answer came: the message may be in the chat. An agent's goes out once more, ours don't (_once)
#   a 429        nothing was sent, and Telegram says how long to wait
#   no_network   nothing was sent (server/config.py)

def refused(e):
    return isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code != 429 and not not_modified(e)

def not_modified(e): return "message is not modified" in (getattr(e, "description", "") or "")

def maybe_sent(e):
    if isinstance(e, urllib.error.HTTPError): return e.code >= 500
    return not no_network(e) and isinstance(e, (OSError, http.client.HTTPException, json.JSONDecodeError))

def _once(R, go, unsure, again=True):
    """go() sends one message. Its id, or None when it may have arrived without Telegram saying so (the error is then in
    unsure). again: an agent's message, which must not get lost. After no clear answer the same goes out once more (twice is
    better than not at all), and after a 429 too, when the wait is over, if it's not longer than WAIT_MAX. Then it's enough.
    The second part of a message that ends without a clear answer is raised: the network is down."""
    waited = repeated = False
    while True:
        try: return _mid(go())
        except Exception as e:
            limited = getattr(e, "code", None) == 429
            if again and limited and not waited and 0 < getattr(e, "retry_after", 0) <= WAIT_MAX:
                waited = True; time.sleep(e.retry_after * TIME_SCALE); continue
            if unsure or not (maybe_sent(e) or limited and repeated): raise   # repeated: the first one may be there
            repeat = again and not repeated
            print(f"[{_bid(R)}] Telegram didn't confirm a message; {'sending it once more' if repeat else 'not sent again'}: {R.config.describe(e)}",
                  file=sys.stderr, flush=True)
            if not repeat: unsure.append(e); return None
            repeated = True; time.sleep(AGAIN_AFTER * TIME_SCALE)


def call(R, method, **p):
    if not R.config.TOKEN: raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    data = urllib.parse.urlencode(p).encode()
    message = method in ("sendMessage", "sendRichMessage"); t0 = time.time()
    try:
        with connect.urlopen(R.config.API + method, data, timeout=SEND_TIMEOUT if message else CALL_TIMEOUT) as r:
            out = json.load(r)
        if message and time.time() - t0 > SLOW: print(f"[{_bid(R)}] Telegram confirmed a message after {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
    except urllib.error.HTTPError as e:
        reach.ok(); err, out = _refused(e)
        reports.outbound(R, "telegram", method, p, out); raise err from None
    except Exception as e:
        if no_network(e): reach.failed(e)
        reports.outbound(R, "telegram", method, p, {"error": f"{type(e).__name__}: {e}"[:300]}); raise
    reach.ok(); reports.outbound(R, "telegram", method, p, out)
    return out

def upload(R, method, field, name, data, timeout=None, **p):
    """multipart/form-data upload (sendDocument / sendPhoto / setMyProfilePhoto). data: the file's bytes, or the open file."""
    if not R.config.TOKEN: raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    form = bigfiles.Form(p, field, name, data)
    req = urllib.request.Request(R.config.API + method, form, {"Content-Type": form.type})
    sent = dict(p, **{field: {"name": name, "size": bigfiles.size(data)}})   # the file's name and size, never its bytes
    try:
        with connect.upload(req, timeout=timeout or UPLOAD_TIMEOUT, stall=UPLOAD_STALL) as r: out = json.load(r)
    except urllib.error.HTTPError as e:
        reach.ok(); err, out = _refused(e)
        reports.outbound(R, "telegram", method, sent, out); raise err from None
    except Exception as e:
        if no_network(e): reach.failed(e)
        reports.outbound(R, "telegram", method, sent, {"error": f"{type(e).__name__}: {e}"[:300]}); raise
    reach.ok(); reports.outbound(R, "telegram", method, sent, out)
    return out


def stream_draft(R, chat, text, markdown=True):
    """Simulated streaming (private chats): type the reply out via sendMessageDraft before the final send.
    Drafts are plain text, so Markdown markers (or HTML tags) are removed first."""
    if str(chat).startswith("-") or len(text) < 40: return
    if markdown:
        plain = md_to_plain(text)
        plain = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])", r"\1", plain)   # *italic*
        plain = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"\1", plain)                  # _italic_
    else:
        plain = re.sub(r"<[^>]+>", "", text).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    did = R.messenger.thinking_id(chat) or random.randint(1, 2**31 - 1); steps = 6
    hold = R.messenger._REFRESHED.setdefault(str(chat), [0, 0])
    try:
        for k in range(1, steps):
            hold[1] = time.time() + 1   # keep typing_loop from resetting the draft to "Thinking…" mid-stream
            R.messenger.call("sendMessageDraft", chat_id=chat, draft_id=did, text=plain[: max(1, len(plain) * k // steps)])
            time.sleep(0.25)
    except Exception: pass

def progress(R, chat, text, prefix="⏳ "):
    """A status update for a chat or topic. In a private chat that's showing Thinking…, it becomes the text of
    that placeholder (which then turns into the reply), so nothing appears and disappears. Otherwise it's one
    status message per chat or topic, edited in place and removed when the final reply is sent.
    Returns False, sending nothing, when the user stopped this work (see late)."""
    key = str(chat); chat, th = (key.split(":", 1) + [None])[:2]
    if not th:
        th = R.messenger.reply_thread(chat) or None; key = _key(chat, th)
    if R.replies.late(key): return False
    R.messenger.claim(key, auto=True)
    R.replies._touch(key)
    if not th and R.messenger.thinking_id(chat):
        R.messenger._set_draft_text(chat, prefix + text)
        try: R.messenger.call("sendMessageDraft", chat_id=chat, draft_id=R.messenger.thinking_id(chat), text=prefix + text, can_stop="true")
        except Exception: pass
        return True
    os.makedirs(f"{R.config.STATE}/progress", exist_ok=True); fp = f"{R.config.STATE}/progress/{key}"
    mid = open(fp).read().strip() if os.path.exists(fp) else ""
    if mid:
        try: R.messenger.call("editMessageText", chat_id=chat, message_id=mid, text=prefix + text); return True
        except Exception as e:
            if not refused(e): return True   # it shows this already, or the next update will do: a new one would leave this one behind
    extra = {"message_thread_id": th} if th else {}
    r = R.messenger.call("sendMessage", chat_id=chat, text=prefix + text, disable_notification="true", **extra)
    open(fp, "w").write(str(r["result"]["message_id"]))
    return True

def clear_progress(R, key):
    key = str(key); fp = f"{R.config.STATE}/progress/{key}"
    if os.path.exists(fp):
        try: R.messenger.call("deleteMessage", chat_id=key.split(":", 1)[0], message_id=open(fp).read().strip())
        except Exception: pass
        os.remove(fp)

CAPTION_MAX = 1024   # Telegram's caption limit (its visible text)

def keyboard(opts, approval=False):
    """Inline keyboard JSON, one button per row. Approval buttons carry a leading '!' (owner-only)."""
    opts = [o.strip() for o in opts if o and o.strip()]
    if not opts: return None
    if approval: opts = ["!" + o for o in opts]
    return json.dumps({"inline_keyboard": [[{"text": o.lstrip("!")[:60], "callback_data": o.encode()[:64].decode("utf-8","ignore")}] for o in opts]})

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

LINK_BUTTON = re.compile(r"\n*^(💬 [^:\n]+): (https://t\.me/\S+)$", re.M)

def with_code(text):
    """sendMessage's text for a notice of ours: a code block in it is one in Telegram too, which a tap copies, and a line that is only
    "💬 name: https://t.me/…" is a button. Everything else stays as it is, so a group's name can't be taken for formatting."""
    rows = [[{"text": name, "url": url}] for name, url in LINK_BUTTON.findall(text)]
    return {**code_only(LINK_BUTTON.sub("", text)), **({"reply_markup": json.dumps({"inline_keyboard": rows})} if rows else {})}


def code_only(text):
    """with_code without the buttons: such a line stays as it is. The hosted service's manager bot uses it for what it passes on."""
    plain, blocks = code_blocks(text); units = lambda s: len(s.encode("utf-16-le")) // 2   # what Telegram counts in
    ents = [{"type": "pre", "offset": units(plain[:a]), "length": units(plain[a:b])} for a, b in blocks]
    return {"text": plain, **({"entities": json.dumps(ents)} if ents else {})}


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

def send_classic(R, chat, text, extra, parse_mode="HTML", markdown=False, once=lambda go: _mid(go())):
    """sendMessage with parse_mode, falling back to plain text if the markup is rejected.
    markdown: text is Markdown (the Rich fallback), converted to HTML, or stripped for plain text.
    Markdown over Telegram's 4096-char limit once converted is split so each part fits and code blocks stay closed
    (reply/effect on the first part, buttons on the last). Other text comes here split already, see send.
    once: what sends each part, see _once."""
    parts = md_parts(text) if markdown and parse_mode else [text]
    ids = []
    for i, c in enumerate(parts):
        ex = {k: v for k, v in extra.items()
              if (k != "reply_markup" or i == len(parts) - 1) and (k not in ("reply_parameters", "message_effect_id") or i == 0)}
        if parse_mode:
            try: ids.append(once(lambda: R.messenger.call("sendMessage", chat_id=chat, text=md_to_html(c) if markdown else c, parse_mode=parse_mode, **ex)))
            except Exception as e:
                if not refused(e): raise
                ids.append(once(lambda: R.messenger.call("sendMessage", chat_id=chat, text=md_to_plain(c) if markdown else c, **ex)))  # bad markup -> plain text
        else: ids.append(once(lambda: R.messenger.call("sendMessage", chat_id=chat, text=c, **ex)))
    return ids

def send(R, chat, text, reply_to=None, parse_mode=None, claim_pending=True, again=None, markup=None):
    """Send a reply (Markdown/HTML + BUTTONS/APPROVAL/EFFECT/FILE directives). Returns the sent message ids.
    reply_to: quote this message id. parse_mode: None = Rich Markdown with HTML fallback (default);
    "HTML"/"MarkdownV2" = classic only; "none" = plain text.
    claim_pending: an agent's reply may answer a pending smart-mode message (see claim), and it answers
    what the agent was handed (see answered). The relay's own replies (owner commands, /help) pass False so they
    never quote or 👀 a member's message, and leave the typing indicator and Thinking… as they are.
    An agent reply to work the user stopped (see late) is dropped: nothing is sent and the result is [].
    An agent reply that can't reach Telegram (no network, nothing of it sent) waits in the bot's outbox and goes out
    when Telegram answers again (flush_outbox); send raises Queued to say so. One that Telegram didn't confirm
    twice may have arrived: it counts as sent, the rest of it still goes out, and send raises Unconfirmed to say so.
    again: see _once; for an agent's reply by default, also when it comes from the outbox.
    markup: the relay's own buttons as Telegram's JSON, for one that opens a link (BUTTONS can't)."""
    at = time.time(); chat = str(chat); th_override = None; orig = text
    if ":" in chat: chat, th_override = chat.split(":", 1)
    text, files = extract_files(text)
    text = normalize(text, markdown=not parse_mode)   # literal \n -> newline; "a • b • c" -> a list
    btns = markup; eff = None; lines = text.rstrip("\n").split("\n")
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
    th = th_override or R.messenger.reply_thread(chat, agent=claim_pending)
    key = _key(chat, th)
    if claim_pending and R.replies.late(key, reply_to): return []
    if claim_pending:   # no "typing" while the reply goes out: one sent after it would show under the reply for ~5 s
        R.messenger._REFRESHED.setdefault(key, [0, 0])[0] = time.time() + SEND_HOLD
    claimed = False   # this reply answers a smart-mode message it claims itself (never counted as pending)
    quote = None
    if claim_pending:
        R.messenger.clear_progress(key)
        # smart mode: answering a maybe_for_you message makes it a mention (👀 + quote)
        if reply_to: claimed = R.messenger.claim(chat, message_id=reply_to, typing=False)
        else: claimed = R.messenger.claim(key, typing=False, auto=True)
        R.messenger._maybe_sent(chat, th)
        quote = R.replies.take_quote(key, reply_to)   # the message this reply answers: reply_to, else the oldest waiting one
    if reply_to: quote = str(reply_to)
    if claim_pending and R.messenger._OUTBOX:   # Telegram is unreachable: this reply waits behind the ones before it
        _queue(R, chat, th, orig, quote, parse_mode, answer=not claimed)
    ids, unsure, out = [], [], []   # out: every part that went out, also when a later one fails
    def once(go):
        out.append(_once(R, go, unsure, again=claim_pending if again is None else again))   # our own go out once, and don't wait: the bot's next updates would too
        return out[-1]
    try:
        # Rich Markdown unless the caller asks for a classic parse_mode, or the reply has no Markdown at all: that goes
        # out as a plain message, so Telegram draws it like any chat message (a rich one shows its time under the text)
        rich = not parse_mode and has_markdown(text)
        pm = ("HTML" if rich else None) if not parse_mode else (None if parse_mode.lower() in ("none", "plain") else parse_mode)
        base = {"message_thread_id": th} if th else {}
        # One file and a short text: one message, the file with the text as its caption, so a @mention, the quote and the
        # buttons come with the file (another bot in a group gets the file only when the message addresses it).
        plain = text if parse_mode else md_to_plain(text)
        if len(files) == 1 and text.strip() and len(plain) <= CAPTION_MAX:
            extra = dict(base)
            if btns: extra["reply_markup"] = btns
            if eff and not chat.startswith("-"): extra["message_effect_id"] = eff
            if quote: extra["reply_parameters"] = json.dumps({"message_id": int(quote), "allow_sending_without_reply": True})
            (name, data), = files
            if pm:
                try: ids.append(once(lambda: R.messenger.upload("sendDocument", "document", name, data, chat_id=chat, caption=md_to_html(text) if not parse_mode else text, parse_mode=pm, **extra)))
                except Exception as e:
                    if not refused(e): raise
                    ids.append(once(lambda: R.messenger.upload("sendDocument", "document", name, data, chat_id=chat, caption=plain, **extra)))   # bad markup -> plain
            else: ids.append(once(lambda: R.messenger.upload("sendDocument", "document", name, data, chat_id=chat, caption=plain, **extra)))
            files = []; text = ""
        # Otherwise the files go first and the text after them: a file another bot skipped is in its context (with its
        # file_id) when the text that mentions it arrives.
        for name, data in files:
            ids.append(once(lambda: R.messenger.upload("sendDocument", "document", name, data, chat_id=chat, **base)))
        if text.strip() or not ids:
            markup = None if not pm else "html" if pm.lower() == "html" and not rich else "markdown"
            chunks = split(text, 30000 if rich else 4000 if parse_mode else 4096, markup)
            if claim_pending: R.messenger.stream_draft(chat, chunks[0], markdown=not parse_mode)
            for n, c in enumerate(chunks):
                extra = dict(base)
                if btns and n == len(chunks)-1: extra["reply_markup"] = btns
                if eff and n == 0 and not chat.startswith("-"): extra["message_effect_id"] = eff
                if quote and n == 0: extra["reply_parameters"] = json.dumps({"message_id": int(quote), "allow_sending_without_reply": True})
                if rich:
                    try: ids.append(once(lambda: R.messenger.call("sendRichMessage", chat_id=chat, rich_message=json.dumps({"markdown": hard_breaks(prices(c))}), **extra))); continue
                    except Exception as e:
                        if not refused(e): raise   # not the format: HTML wouldn't get through either
                        print(f"sendRichMessage failed, falling back to HTML: {R.config.describe(e)}", file=sys.stderr, flush=True)
                ids += R.messenger.send_classic(chat, c, extra, pm, markdown=rich, once=once)
    except Exception as e:
        # nothing of it went out, and Telegram wasn't reached: the agent's reply waits instead of being lost
        if not unsure:
            e.partly = bool(out)   # for flush_outbox
            if not (claim_pending and not out and no_network(e)): raise
            _queue(R, chat, th, orig, quote, parse_mode, answer=not claimed)
        print(f"the rest of a message that wasn't confirmed didn't go out: {R.config.describe(e)}", file=sys.stderr, flush=True)
    if claim_pending and not claimed: R.messenger.answered(key, at)
    if claim_pending and key in R.messenger._REFRESHED: R.messenger._REFRESHED[key][0] = time.time()   # still pending: typing resumes in TYPING_EVERY
    if unsure and claim_pending: raise Unconfirmed()
    return [i for i in ids if i]

def _queue(R, chat, th, text, quote, parse_mode, answer):
    """Put an agent reply in the bot's outbox, start the thread that sends it once Telegram answers, raise Queued.
    answer: the reply answers a request waiting in its chat, which is marked answered when the reply goes out."""
    ob = R.messenger
    with ob._OUTBOX_LOCK:
        ob._OUTBOX.append({"chat": chat, "th": th or "", "text": text, "quote": quote, "parse_mode": parse_mode,
                           "answer": answer, "t": time.time()})
        n = len(ob._OUTBOX); start = not ob._OUTBOX_RUN[0]; ob._OUTBOX_RUN[0] = True
    if start: threading.Thread(target=ob.flush_outbox, daemon=True, name=f"outbox-{_bid(R)}").start()
    raise Queued(f"Telegram can't be reached from Switchboard right now, so this reply is queued ({n} waiting for this "
                 "bot) and goes out on its own when Telegram answers again. Don't send it again.")

def flush_outbox(R):
    """Send what waits in the outbox, oldest first, as soon as Telegram answers again; runs while it isn't empty.
    A reply for work the user stopped meanwhile is dropped, like a late one; one Telegram refuses is dropped and logged."""
    ob = R.messenger
    while True:
        time.sleep(OUTBOX_RETRY * TIME_SCALE)
        while True:
            with ob._OUTBOX_LOCK:
                if not ob._OUTBOX: ob._OUTBOX_RUN[0] = False; return
                item = ob._OUTBOX[0]
            key = _key(item["chat"], item["th"])
            if time.time() - item["t"] > OUTBOX_MAX_AGE:
                print(f"[{_bid(R)}] outbox: a reply to {item['chat']} waited over {OUTBOX_MAX_AGE // 60} min for Telegram; dropped",
                      file=sys.stderr, flush=True)
            elif not R.replies.late(key, item["quote"]):
                try:
                    ob.send(f"{item['chat']}:{item['th']}" if item["th"] else item["chat"], item["text"],
                            reply_to=item["quote"], parse_mode=item["parse_mode"], claim_pending=False, again=True)
                    if item["answer"]: ob.answered(key, item["t"])
                except Exception as e:
                    if no_network(e) or getattr(e, "code", None) == 429 and not e.partly: break   # still unreachable, or too soon: try again in OUTBOX_RETRY
                    print(f"[{_bid(R)}] outbox: a reply to {item['chat']} was refused; dropped: {R.config.describe(e)}",
                          file=sys.stderr, flush=True)
            with ob._OUTBOX_LOCK: ob._OUTBOX.pop(0)


_NOT_A_PHOTO = re.compile(r"PHOTO_INVALID_DIMENSIONS|IMAGE_PROCESS_FAILED")   # too long or wide, or not one Telegram can read

def send_file(R, chat, path, caption=None, thread_id=None):
    """The send_file tool: images up to 10 MB as photos, anything else as a document. A caption that is too long for one
    comes after the file, as messages. Returns a status line."""
    at = time.time(); chat = str(chat); th = str(thread_id) if thread_id else None
    if ":" in chat: chat, th = chat.split(":", 1)
    if not th: th = R.messenger.reply_thread(chat) or None
    key = _key(chat, th)
    if R.replies.late(key): return STOPPED
    photo = os.path.splitext(path)[1].lower() in (".jpg", ".jpeg", ".png", ".webp") and os.path.getsize(path) <= 10 * 1024 * 1024
    method, field = ("sendPhoto", "photo") if photo else ("sendDocument", "document")
    p = {"chat_id": chat}
    after = split(caption, 4096) if caption and len(caption) > CAPTION_MAX else []
    if caption and not after: p["caption"] = caption
    if th: p["message_thread_id"] = th
    quote = R.replies.take_quote(key)   # like send: the file answers the oldest request waiting in its chat or topic
    if quote: p["reply_parameters"] = json.dumps({"message_id": int(quote), "allow_sending_without_reply": True})
    name = os.path.basename(path).replace('"', "_"); unsure = []
    with open(path, "rb") as data:
        try: mid = _once(R, lambda: R.messenger.upload(method, field, name, data, **p), unsure)
        except urllib.error.HTTPError as e:
            if not photo or not _NOT_A_PHOTO.search(getattr(e, "description", "")): raise
            mid = _once(R, lambda: R.messenger.upload("sendDocument", "document", name, data, **p), unsure)   # as it is, in a file
    try:
        for part in after: _once(R, lambda: R.messenger.call("sendMessage", chat_id=chat, text=part, **({"message_thread_id": th} if th else {})), unsure)
    except Exception as e: R.messenger.answered(key, at); raise TextNotSent(R.config.describe(e)) from None
    R.messenger.answered(key, at)
    if unsure: raise Unconfirmed()
    return f"sent file, message_id={mid}"

def edit_message(R, chat, message_id, text, buttons=None, approval=False, parse_mode="HTML"):
    """Edit a message the bot sent (classic HTML with plain-text fallback); buttons replace the keyboard. A text that
    doesn't fit in one message changes nothing (TooLong): the rest can't go in a new one, as an agent may edit the same
    message again and again while its text grows."""
    extra = {"reply_markup": keyboard(buttons, approval)} if buttons else {}
    pm = None if (parse_mode or "").lower() in ("", "none", "plain") else parse_mode
    p = dict(chat_id=chat, message_id=message_id, text=text or " ", **extra)
    def edit(pm=None):
        seen = {"": p["text"], "html": html.unescape(re.sub(r"<[^<>]*>", "", p["text"]))}.get((pm or "").lower(), "")   # what the limit counts
        long = TooLong("This text is too long for one message: Telegram takes 4,096 characters. The message stays as it was.")
        if len(seen) > 4096: raise long
        try: return R.messenger.call("editMessageText", **({"parse_mode": pm} if pm else {}), **p)
        except urllib.error.HTTPError as e:
            if re.search(r"too[ _]long", getattr(e, "description", "") or "", re.I): raise long from None
            raise
    key = f"{chat}:{message_id}"
    if buttons: R.handler.keep_answer(key, None)   # a new question. Before the edit: one that isn't confirmed may show too
    try: out = edit(pm)
    except Exception as e:
        if not pm or not refused(e): raise   # not the markup: plain text would show its tags
        out = edit()
    was = None if buttons else R.handler.answer_of(key)
    if was and not was["shown"]: R.handler.keep_answer(key, dict(was, shown=True))   # no buttons any more, and its text stays
    return out


class WrongReaction(ValueError):
    """The agent reacted with something Telegram doesn't take as a reaction: its own mistake (server/app.py tool_call)."""


def react(R, chat, message_id, emoji):
    """Set (or with an empty emoji, clear) the bot's reaction on a message. Telegram decides what it takes: its list grows."""
    try: return R.messenger.call("setMessageReaction", chat_id=chat, message_id=message_id,
                reaction=json.dumps([{"type": "emoji", "emoji": emoji}] if emoji else []))
    except urllib.error.HTTPError as e:
        if e.code != 400 or "REACTION_INVALID" not in (getattr(e, "description", "") or ""): raise
        raise WrongReaction(f"{R.config.describe(e)}. Nothing was set. Telegram takes one emoji of these, with no skin tone (a group may allow fewer): {REACTIONS}") from None


def reply_thread(R, chat, agent=True):
    """The forum topic for a reply to a chat given without a thread ("" for none). Platforms that know the topic
    pass "<chat_id>:<thread_id>", and then this isn't used; a plain chat id from them means the General topic or
    a group without topics. So for an agent's reply: no topic if a request outside any topic is waiting, else
    the topic of the oldest waiting request in the chat. With nothing waiting (and for the relay's own notices,
    sent right after the message they answer), the topic of the latest forwarded message (thread/<chat>)."""
    chat = str(chat)
    if agent and not chat.startswith("-"): agent = False   # private chats have no topics
    if agent:
        if R.replies._quotes(chat) or R.replies._pending(chat): return ""
        heads = []
        for f in os.listdir(R.replies.QUOTE) if os.path.isdir(R.replies.QUOTE) else []:
            if f.startswith(chat + ":"):
                q = R.replies._quotes(f)
                try: heads.append((int(q[0]), f.split(":", 1)[1]))
                except (IndexError, ValueError): pass
        if heads: return min(heads)[1]   # message ids grow within a chat: the smallest is the oldest
    try: return open(f"{R.config.STATE}/thread/{chat}").read().strip()
    except Exception: return ""

def ack(R, m):
    """Groups only: 👀 reaction on receipt + queue the message to quote in its reply.
    (Private chats already show the native Thinking… placeholder, so no reaction or quote there.)"""
    if m["chat"]["type"] == "private": return
    R.replies.queue_quote(m["chat"]["id"], m.get("message_thread_id") if m.get("is_topic_message") else None, m["message_id"])
    try:
        R.messenger.call("setMessageReaction", chat_id=m["chat"]["id"], message_id=m["message_id"], reaction=json.dumps([{"type": "emoji", "emoji": "👀"}]))
    except Exception: pass


def _maybe_save(R, chat, st):
    try:
        os.makedirs(f"{R.config.STATE}/maybemsg", exist_ok=True)
        json.dump(st, open(f"{R.config.STATE}/maybemsg/{chat}", "w"))
    except Exception: pass

def _maybe_sent(R, chat, th=""):
    """The agent replied in this chat or topic: its smart-mode messages received before now aren't claimed
    implicitly any more."""
    st = R.replies._maybe_load(chat)
    if st["pending"]: st["sent"][th] = time.time(); R.messenger._maybe_save(chat, st)

def claim(R, chat, message_id=None, typing=True, auto=False):
    """Smart mode: the agent decided a pending maybe_for_you message is for it. Treat it exactly like a
    mention from here on: 👀 on it, the typing indicator (and Thinking…), and quote it in the reply.

    chat may be "<chat_id>:<thread_id>". message_id names the message; without it, the latest pending one
    (in that topic, if given). auto: an implicit claim by send/progress, which only takes a message in that
    same chat or topic received since the agent's last reply there, and never while a request there is waiting
    for its reply (its quote wins)."""
    chat = str(chat); th = ""
    if ":" in chat: chat, th = chat.split(":", 1)
    st = R.replies._maybe_load(chat)
    if message_id is not None:
        pick = next((e for e in st["pending"] if str(e["id"]) == str(message_id)), None)
    elif auto and R.replies._quotes(_key(chat, th)):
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
    R.messenger._maybe_save(chat, st)
    key = _key(chat, pick["th"]); t = R.replies.stopped_at(key)
    if t is not None:
        if pick["t"] <= t: return False   # stopped work: no 👀, typing or quote for it
        R.replies.clear_stopped(key)                # a message received after the stop: a new request
    R.replies.queue_quote(chat, pick["th"] or None, pick["id"])
    try: R.messenger.call("setMessageReaction", chat_id=chat, message_id=int(pick["id"]), reaction=json.dumps([{"type": "emoji", "emoji": "👀"}]))
    except Exception: pass
    if typing: R.messenger.mark_typing(chat, pick["th"] or None)
    return True

def remember_maybe(R, m):
    """Smart mode: remember a maybe_for_you group message, so it gets 👀 and a quote only if the agent answers it."""
    chat = str(m["chat"]["id"]); st = R.replies._maybe_load(chat)
    th = str(m["message_thread_id"]) if m.get("is_topic_message") and m.get("message_thread_id") else ""
    st["pending"] = (st["pending"] + [{"id": m["message_id"], "th": th, "t": time.time()}])[-50:]
    R.messenger._maybe_save(chat, st)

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
    Agent sessions run in other containers, so events carry this id and the agent fetches the photo itself."""
    if m.get("photo"):
        sizes = [x for x in m["photo"] if x.get("file_size", 0) <= GETFILE_MAX] or m["photo"][:1]
        return max(sizes, key=lambda x: (x.get("file_size", 0), x.get("width", 0)))["file_id"]
    d = m.get("document") or {}
    if d.get("mime_type", "").startswith("image/") and d.get("file_size", 0) <= GETFILE_MAX: return d["file_id"]
    return None

FILE_KINDS = ("document", "audio", "voice", "video", "video_note", "animation")

def file_info(m):
    """A message's non-image attachment (a PDF, text, audio, voice note, video …) as event fields: file_id (the agent
    downloads it with the fetch_file tool), file_name, file_type (MIME) and file_size. None when there's none, or it's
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

def _download(R, fid, stem, default_ext=".jpg"):
    """Download a file by file_id into the state dir's media/ folder. Returns the local path."""
    r = R.messenger.call("getFile", file_id=fid)
    if not r.get("ok"): raise RuntimeError(f"Telegram refused the file: {r.get('description')}")
    fp = r["result"]["file_path"]
    os.makedirs(f"{R.config.STATE}/media", exist_ok=True)
    out = f"{R.config.STATE}/media/{stem}{os.path.splitext(fp)[1] or default_ext}"
    with connect.urlopen(f"{R.config.BASE}/file/bot{R.config.TOKEN}/{fp}", timeout=60) as r:
        return bigfiles.save(r, out)

def fetch_image(R, m):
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
        return R.messenger._download(fid, f"{m['chat']['id']}_{m['message_id']}")
    except Exception:
        return None

def fetch_by_id(R, fid, prefix="img", default_ext=".jpg"):
    """Download the file behind an event's image_file_id or file_id, full size (the fetch_image and fetch_file tools)."""
    fid = str(fid).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", fid):
        raise (WrongFileId if R.events.miscopied(fid) else ValueError)("that isn't a Telegram file_id")
    import hashlib
    try: return R.messenger._download(fid, f"{prefix}-" + hashlib.sha256(fid.encode()).hexdigest()[:16], default_ext)
    except urllib.error.HTTPError as e:
        if e.code == 400 and R.events.miscopied(fid): raise WrongFileId(R.config.describe(e)) from None
        raise

def set_thread(R, m):
    """Remember the forum topic of the latest forwarded message (thread/<chat>): the fallback topic for a reply
    to a chat given without a thread (see reply_thread)."""
    os.makedirs(f"{R.config.STATE}/thread", exist_ok=True); fp = f"{R.config.STATE}/thread/{m['chat']['id']}"
    if m.get("is_topic_message") and m.get("message_thread_id"): open(fp, "w").write(str(m["message_thread_id"]))
    elif os.path.exists(fp): os.remove(fp)


# Activity: while a chat (or forum topic) has requests waiting for an answer, it shows the typing indicator,
# and a private chat also shows the native Thinking… placeholder with a Stop button.
#   typing/<key>    key = "<chat_id>" or "<chat_id>:<thread_id>"; holds how many requests are pending; its
#                   mtime is the last activity (a new request or a progress update)
#   thinking/<chat> private chats: the placeholder's draft id, then optionally its text (a progress update)
# An agent reply answers what the agent was handed (answered); the indicators stop when none is left, on Stop or /stop, when
# Telegram says the bot can't write there any more (403), or after RELAY_TYPING_TTL seconds (default 900) with no activity.
# After STILL_WORKING_AFTER seconds with no activity, a private chat's placeholder says "Still working…", so a long task (or
# a stuck one) is visible as such.
TYPING_EVERY, DRAFT_EVERY, STILL_WORKING_AFTER = 4 * TIME_SCALE, 10 * TIME_SCALE, 180
IDLE_LOOK = 60   # an idle bot's typing folder is looked at this often all the same (typing_loop)
SEND_HOLD = 30   # longest a reply may take to go out before typing resumes anyway
STILL_WORKING = "⏳ Still working…"


def typing_loop(R):
    """Every second while a chat has requests pending. With none it sleeps until one comes (_BUSY): most bots are idle most of
    the time, and all their looks together took half of the server's CPU."""
    while True:
        R.messenger._BUSY.clear()   # before looking: a request that comes in between is not missed
        files = sorted(os.listdir(R.config.TYP)) if os.path.isdir(R.config.TYP) else []
        for f in files:
            try: R.messenger.activity_tick(f)
            except urllib.error.HTTPError as e:
                if e.code == 403: R.messenger.clear_activity(f)   # the bot can't write there any more (blocked, removed, a deleted account)
            except Exception: pass   # one chat failing never stops the others
        if not files: R.messenger._BUSY.wait(IDLE_LOOK)
        time.sleep(TIME_SCALE)   # also for a new request: mark_typing shows its first "typing" itself

def activity_tick(R, key, now=None):
    """Refresh one conversation's indicators: typing every 4 s, the Thinking… draft every 10 s."""
    now = now or time.time(); fp = f"{R.config.TYP}/{key}"
    idle = now - os.path.getmtime(fp)
    if idle > _ttl(): R.messenger.clear_activity(key); return
    if R.handler.AWAY_NOTE(): return   # nothing hands the agent its messages now, so nobody is typing
    chat, th = (key.split(":", 1) + [None])[:2]; last = R.messenger._REFRESHED.setdefault(key, [0, 0])
    if now - last[0] >= TYPING_EVERY:
        last[0] = now
        R.messenger.call("sendChatAction", chat_id=chat, action="typing", **({"message_thread_id": th} if th else {}))
    did = None if th else R.messenger.thinking_id(chat)
    if did and now - last[1] >= DRAFT_EVERY:
        last[1] = now
        text = STILL_WORKING if idle >= STILL_WORKING_AFTER else R.messenger._draft_text(chat)
        R.messenger.call("sendMessageDraft", chat_id=chat, draft_id=did, text=text, can_stop="true")

def start_thinking(R, chat):
    """Private chats: native 'Thinking…' draft with a Stop button (sendMessageDraft with empty text).
    An existing placeholder is kept, so a second request doesn't make it flicker."""
    if str(chat).startswith("-") or R.messenger.thinking_id(chat): return
    os.makedirs(f"{R.config.STATE}/thinking", exist_ok=True); did = random.randint(1, 2**31 - 1)
    open(f"{R.config.STATE}/thinking/{chat}", "w").write(str(did))
    R.messenger._REFRESHED.setdefault(str(chat), [0, 0])[1] = time.time()
    try: R.messenger.call("sendMessageDraft", chat_id=chat, draft_id=did, text="", can_stop="true")
    except Exception: pass

def thinking_id(R, chat):
    try: return int(open(f"{R.config.STATE}/thinking/{chat}").read().split("\n", 1)[0].strip())
    except Exception: return None

def _draft_text(R, chat):
    try: return open(f"{R.config.STATE}/thinking/{chat}").read().split("\n", 1)[1]
    except Exception: return ""

def _set_draft_text(R, chat, text):
    did = R.messenger.thinking_id(chat)
    if did: open(f"{R.config.STATE}/thinking/{chat}", "w").write(f"{did}\n{text}")

def stop_thinking(R, chat):
    try: os.remove(f"{R.config.STATE}/thinking/{chat}")
    except Exception: pass

def mark_typing(R, chat, thread=None):
    """A request arrived that the agent will answer: one more pending request for this chat or topic."""
    key = _key(chat, thread); os.makedirs(R.config.TYP, exist_ok=True)
    R.replies.clear_stopped(key)   # a new request: the agent's answers count again
    n = R.replies._pending(key) + 1
    open(f"{R.config.TYP}/{key}", "w").write(str(n))
    R.messenger._BUSY.set()   # typing_loop goes on from here
    if R.handler.AWAY_NOTE(): return   # counted, but nothing hands it to the agent now: no typing (activity_tick)
    last = R.messenger._REFRESHED.setdefault(key, [0, 0])
    if time.time() - last[0] >= TYPING_EVERY:   # show typing at once, with the Thinking… bubble, not on the loop's next tick
        last[0] = time.time()
        try: R.messenger.call("sendChatAction", chat_id=chat, action="typing", **({"message_thread_id": thread} if thread else {}))
        except Exception: pass
    if not thread: R.messenger.start_thinking(chat)

def answered(R, key, at=None):
    """An agent reply was sent (at: when it was started), or skip said that none comes (at None). It answers every message the
    agent was handed, else one request (STILL_OPEN). If more are pending, a fresh Thinking… appears under the reply (the old
    placeholder became the reply); otherwise the indicators stop."""
    key = str(key); chat, th = (key.split(":", 1) + [None])[:2]
    n = R.replies.left_open(key, at)
    if n <= 0: R.messenger.clear_activity(key); return
    open(f"{R.config.TYP}/{key}", "w").write(str(n))
    if not th:
        text = R.messenger._draft_text(chat)   # the remaining request's progress carries over to the new placeholder
        R.messenger.stop_thinking(chat)
        if R.handler.AWAY_NOTE(): return   # nobody is on the rest now
        R.messenger.start_thinking(chat)
        if text:
            R.messenger._set_draft_text(chat, text)
            try: R.messenger.call("sendMessageDraft", chat_id=chat, draft_id=R.messenger.thinking_id(chat), text=text, can_stop="true")
            except Exception: pass

def clear_activity(R, key):
    """Stop the typing indicator and Thinking… for a chat or topic (also used by Stop and /stop)."""
    key = str(key); chat, th = (key.split(":", 1) + [None])[:2]
    try: os.remove(f"{R.config.TYP}/{key}")
    except Exception: pass
    R.replies.clear_quotes(key)
    R.messenger._REFRESHED.pop(key, None)
    if not th: R.messenger.stop_thinking(chat)


def can_change_info(R, chat):
    """True if the bot is an admin allowed to change the group's photo and description."""
    try:
        if "id" not in R.messenger._ME: R.messenger._ME["id"] = R.messenger.call("getMe")["result"]["id"]
        r = R.messenger.call("getChatMember", chat_id=chat, user_id=R.messenger._ME["id"])["result"]
        return r.get("status") == "creator" or (r.get("status") == "administrator" and r.get("can_change_info"))
    except Exception: return False

def set_group_photo(R, chat, data, name="group.png"):
    """setChatPhoto with a square image (multipart upload)."""
    b = "----relay" + str(random.randint(10**9, 10**10))
    body = f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'.encode()
    body += f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(R.config.API + "setChatPhoto", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
    with connect.urlopen(req, timeout=60) as r: return json.load(r)

def set_group_description(R, chat, text):
    """setChatDescription (max 255 characters)."""
    return R.messenger.call("setChatDescription", chat_id=chat, description=text.strip()[:255])



def per_bot(R):
    """_ME: who this bot is (getMe, once). _REFRESHED: per chat, when typing was last sent and a reply last went out.
    _BUSY: set when a request comes in, which typing_loop waits for.
    _OUTBOX: agent replies waiting for Telegram to be reachable again (send, flush_outbox)."""
    return {"_ME": {}, "_REFRESHED": {}, "_BUSY": threading.Event(),
            "_OUTBOX": [], "_OUTBOX_LOCK": threading.Lock(), "_OUTBOX_RUN": [False]}   # agent replies waiting for Telegram (send)
