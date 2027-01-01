"""One Telegram update in, events out: access rules, the owner claim, group membership, owner commands,
smart mode, rate limits, bot loop guards, and the event fields every platform receives."""
import hashlib, html, json, os, random, re, string, sys, threading, time, urllib.error

from server.apps.access import PERSON, TWICE, cut, is_chatter
from server.config import TIME_SCALE
from server.apps.telegram.api import file_info, image_file_id, LINK_BUTTON, msg_text, not_modified, refused, square_image, with_code
from server.apps import replies, share
from server.apps.format import md_to_plain
from server.apps.replies import Told
from server.connector.tools import LONG_TEXT
from server.storage import state


def send(R, chat, text, **kw):
    """The relay's own replies (commands, /help, notices): never claim a pending smart-mode message."""
    return R.messenger.send(chat, text, claim_pending=False, **kw)

BOT_MAX = int(os.environ.get("RELAY_BOT_MAX", "50"))
# owner commands the relay runs in a group (owner and co-owners only)
OWNER_GROUP_CMDS = ("/new", "/stop", "/status", "/settings", "/mode", "/groupphoto", "/groupdesc", "/refreshgroup", "/newavatar")


def mark_chosen(R, cm, label):
    """After a button tap: remove the buttons and append label ("✅ Selected: …") to the message, keeping its formatting.

    * A text message is re-sent with its own entities. The label goes after the text, so their UTF-16 offsets
      still hold.
    * A rich message (sendRichMessage, the default reply) comes back as rich_message blocks, with no Markdown
      source. Its blocks are sent back as they are, plus a paragraph with the label. Text blocks have the same
      shape going in and out; if Telegram refuses the rebuild (media blocks, for example), the fallback runs.
    * Fallback, and for any other message: only the buttons are removed (editMessageReplyMarkup). The message
      keeps its formatting, and the tapper already saw the choice in the answerCallbackQuery toast.

    Returns whether Telegram said that it's done."""
    ids = dict(chat_id=cm["chat"]["id"], message_id=cm["message_id"])
    try:
        if cm.get("text"):
            ent = {"entities": json.dumps(cm["entities"])} if cm.get("entities") else {}
            R.messenger.call("editMessageText", text=cm["text"] + "\n\n" + label, **ids, **ent); return True
        rm = cm.get("rich_message")
        if isinstance(rm, dict) and isinstance(rm.get("blocks"), list):
            new = {"blocks": rm["blocks"] + [{"type": "paragraph", "text": label}]}
            if rm.get("is_rtl"): new["is_rtl"] = True
            R.messenger.call("editMessageText", rich_message=json.dumps(new), **ids); return True
    except Exception: pass
    try: R.messenger.call("editMessageReplyMarkup", **ids); return True
    except Exception: return False


ANSWERED_MAX = 200   # how many answered questions are remembered (state.ANSWERED)


def answer_of(R, key):
    """The answer this question has already, or None. key: "<chat>:<message id>"."""
    try: return R.state.read_json(R.state.ANSWERED, {}).get(key)
    except R.state.StateError: return None   # better an answer twice than none


def keep_answer(R, key, answer):
    """answer None: the message asks anew."""
    try:
        with R.state.editing(R.state.ANSWERED) as a:
            if answer: a[key] = answer
            else: a.pop(key, None)
            for k in list(a)[:-ANSWERED_MAX]: del a[k]
    except (R.state.StateError, OSError) as e: print(f"answered questions not saved: {type(e).__name__}", file=sys.stderr, flush=True)


def _put_image(R, d, *msgs):
    """The attachment of the first of msgs that has one, so a message's own goes before the one it replies to. An image:
    image_file_id (the agent fetches it with the fetch_image tool) and, when the download works, image (a small copy in
    this container). Any other file (a PDF, text, audio …): what the agent downloads with fetch_file."""
    for x in msgs:
        fid = image_file_id(x) if x else None
        if fid:
            d["image_file_id"] = fid
            img = R.messenger.fetch_image(x)
            if img: d["image"] = img
            return
        f = file_info(x)
        if f:
            d.update(f)
            if d.get("text") in ("", "[non-text message]", "[image]"): d["text"] = f"[file: {f['file_name']}]"
            return


HELP_TEXT = """**Hi! I'm an AI assistant on Telegram.**

- **DM me** anything, or **@mention / reply to me** in a group.
- In a group, `/send@<my username> <text>` reaches me too, even with privacy mode on.
- I can read photos, send files, and show buttons.
- One bot is one AI. For another AI, give it a bot of its own: ask me how.

**Commands**

- /new: start this chat over
- /stop: stop the current task (or tap Stop while I'm thinking)
- /status: who answers this chat
- /settings: who can use me
- /newavatar: new random profile picture
- /refreshgroup: (owner, when I'm a group admin) new group photo + description from the recent chat
- /groupphoto, /groupdesc: just one of the two
- /help: this message"""


def help_text(R):
    return "\n".join(l for l in HELP_TEXT.split("\n") if not (l.startswith("- /new:") and R.handler.NO_NEW()))


def support_button(R):
    """The button to the people who run the server, for a message in the owner's own chat with the bot. None where they take no support messages."""
    link = R.handler.SUPPORT(); return link and json.dumps({"inline_keyboard": [[{"text": "💬 I need help", "url": link}]]})


def start_text(agent):
    """/start: one short line naming the agent (/help lists the commands)."""
    return f"🟢 {agent or 'Your agent'} is listening: say hi!"


MODE_TAP = "relay:mode:"   # the callback_data of the first group's mode buttons, before the mode: the relay's own, never the agent's


def mode_tapped(R, cq):
    """The owner tapped "Smart" or "Mention" (_welcome): that's now the default for every group without its own mode.
    The relay's own buttons, so the agent never hears of it."""
    a = R.access.load(); cm = cq.get("message") or {}; mode = cq["data"][len(MODE_TAP):]
    ok = mode in ("smart", "mention") and str(cq["from"]["id"]) in a.get("allowFrom", []) and (cm.get("chat") or {}).get("type") == "private"
    done = "🧠 Smart is on for all your groups." if mode == "smart" else "💬 Mention is on for all your groups."
    if ok: a["mode"] = mode; R.access.save(a)
    try: R.messenger.call("answerCallbackQuery", callback_query_id=cq["id"], text=done if ok else "Only the owner can choose this.")
    except Exception: pass
    if ok and cm.get("message_id"): R.handler.mark_chosen(cm, done + " Change it with /mode.")


ALERT_TAP = "relay:alert:"   # the same for the question in an alert to the owner (server/outage.py), before the answer's key


def _rows(buttons):
    """rows of (label, key), as an alert's buttons"""
    return [[{"text": label, "callback_data": ALERT_TAP + key} for label, key in row] for row in buttons or []]


def alert_tapped(R, cq):
    """The owner answered the question in an alert (tell_owner's buttons): that message says from then on what it means (Outage.tapped)."""
    cm = cq.get("message") or {}; ok = str(cq["from"]["id"]) in R.access.load().get("allowFrom", []) and (cm.get("chat") or {}).get("type") == "private"
    try: R.messenger.call("answerCallbackQuery", callback_query_id=cq["id"], **({} if ok else {"text": "Only the owner can choose this."}))
    except Exception: pass
    if not ok or not cm.get("message_id") or R.handler.ALERT_ANSWERED(cq["data"][len(ALERT_TAP):], cm["message_id"]) is not None: return
    try: R.messenger.call("editMessageReplyMarkup", chat_id=cm["chat"]["id"], message_id=cm["message_id"])   # an alert that another one took the place of
    except Exception as e: print(f"an old alert's buttons stay: {R.config.describe(e)}", file=sys.stderr, flush=True)


def _failed(R, m, text):
    """An owner's command didn't work: they hear it in their own chat with the bot, also when they sent it in a group. Not for
    what an admin of the group can do, such as a missing permission: that's said there."""
    a = R.access.load(); chat = m["chat"]
    owner = chat["id"] if chat["type"] == "private" else a.get("owner") or (a.get("allowFrom") or [None])[0]
    if owner: R.handler.tell_owner(owner, text)


def owner_command(R, m, text):
    """Owner-only DM commands handled by the relay itself. Returns True if handled."""
    cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
    if cmd == "/mode":
        chat = m["chat"]["id"]
        arg = (text.split() + [""])[1].lower() if len(text.split()) > 1 else ""
        a = R.access.load(); default = a.get("mode", "mention")
        if m["chat"]["type"] == "private":   # in the owner's DM: the default for every group without its own mode
            own = [g.get("title") or gid for gid, g in a.get("groups", {}).items() if g.get("mode")]
            note = f"\n\nGroups with their own mode (`/mode default` there to follow this): {', '.join(own)}" if own else ""
            if arg in ("smart", "mention"):
                a["mode"] = arg; R.access.save(a); R.handler.set_commands()
                R.handler.send(chat, f"{'🧠' if arg == 'smart' else '💬'} Default mode for all groups: **{arg}**.{note}")
            else:
                R.handler.send(chat, f"Default mode for all groups: **{default}**. Use `/mode smart` or `/mode mention` here to change it, or `/mode` inside a group for just that group.{note}")
            return True
        g = a.setdefault("groups", {}).setdefault(str(chat), {"title": m["chat"].get("title", "")})
        if arg in ("smart", "mention"):
            g["mode"] = arg; R.access.save(a); R.handler.set_commands()
            R.handler.send(chat, "🧠 **Smart mode** on: I'll read every message and reply when I judge it's meant for me (mentions and replies still always work)." if arg == "smart"
                 else "💬 **Mention mode** on: I only reply when @mentioned or replied to.")
        elif arg == "default":
            g.pop("mode", None); R.access.save(a)
            R.handler.send(chat, f"This group now follows the default mode: **{default}**.")
        else:
            cur = g.get("mode")
            R.handler.send(chat, f"Current mode: **{cur or default}**{'' if cur else ' (the default)'}. Use `/mode smart`, `/mode mention`, or `/mode default` to follow the default set in my DM.")
        return True
    if cmd in ("/groupphoto", "/groupdesc", "/refreshgroup"):
        chat = m["chat"]["id"]
        if m["chat"]["type"] == "private":
            R.handler.send(chat, "Use this inside a group where I'm an admin."); return True
        if not R.messenger.can_change_info(chat):
            R.handler.send(chat, "⚠️ I can't change this group's photo or description. An admin here has to make me an admin first, with the “Change group info” permission."); return True
        th = m.get("message_thread_id") if m.get("is_topic_message") else None
        R.messenger.clear_stopped(f"{chat}:{th}" if th else str(chat))   # a new request: an earlier /stop no longer drops the result
        if cmd == "/groupphoto":
            r = m.get("reply_to_message") or {}
            src = R.messenger.fetch_image(r) if r.get("photo") else None      # reply to a photo -> use it (square-cropped)
            if not src:
                # the chat's agent designs a funny square image about what's going on in the group
                ev = {"command": "groupphoto", "chat_id": chat, "from": m["from"].get("first_name", ""), "group": m["chat"].get("title")}
                ctx = R.access.take_context(m)
                if ctx: ev["context"] = ctx
                R.events.emit(ev, {}); R.handler.send(chat, "🎨 Drawing something funny from the recent chat…"); return True
            data = square_image(src)
            try:
                R.messenger.set_group_photo(chat, data)
                R.handler.send(chat, "🖼️ New group photo set (square).")
            except Exception as e: _failed(R, m, f"⚠️ Couldn't set the group photo of “{m['chat'].get('title') or 'your group'}”: {str(e)[:120]}")
            return True
        # /groupdesc, /refreshgroup: the chat's agent writes it from recent context; the router applies it
        ev = {"command": "groupupdate" if cmd == "/refreshgroup" else "groupdesc", "chat_id": chat, "from": m["from"].get("first_name", ""), "group": m["chat"].get("title")}
        ctx = R.access.take_context(m)
        if ctx: ev["context"] = ctx
        R.events.emit(ev, {}); R.handler.send(chat, "🎨📝 Refreshing the group photo and description from the recent chat…" if cmd == "/refreshgroup" else "📝 Writing a new group description from the recent chat…"); return True
    if cmd in ("/help", "/start"):
        if cmd == "/help": R.handler.send(m["chat"]["id"], help_text(R), markup=support_button(R) if str(m["chat"]["id"]) == str(R.access.load().get("owner")) else None); return True   # in their own chat: a group, or someone the owner let in, has nothing to do with it
        away = R.handler.AWAY_NOTE(m["chat"]["id"])
        if away and "reply_markup" in with_code(away): R.handler.tell_owner(str(m["chat"]["id"]), away)   # it has a button (only the owner gets that one)
        else: R.handler.send(m["chat"]["id"], away or start_text(R.handler.AGENT()))
        return True
    if cmd == "/settings":
        a = R.access.load()
        R.handler.send(m["chat"]["id"], "**Settings**\n\n" + "\n".join("- " + x for x in [
            f"Owner: `{a.get('owner') or (a.get('allowFrom') or ['-'])[0]}`",
            f"Group members can use me: {'yes' if a.get('allowGroupMembers', True) else 'no'} (limit {os.environ.get('RELAY_MEMBER_RATE','20')}/hour)",
            f"Other bots can talk to me: {'yes' if a.get('allowAllBots', True) else 'allowlist only'} (max {BOT_MAX} in a row)",
            f"Groups: {', '.join(g.get('title','?') for g in a.get('groups', {}).values()) or 'none registered'}",
            ])); return True
    if cmd == "/new" and R.handler.NO_NEW():   # not in the menu: typed anyway, or picked from an old one
        R.handler.send(m["chat"]["id"], R.handler.NO_NEW()); return True
    if cmd in ("/new", "/stop", "/status"):
        ev = {"command": cmd[1:], "chat_id": m["chat"]["id"], "from": m["from"].get("first_name", "")}
        if m.get("is_topic_message") and m.get("message_thread_id"): ev["thread_id"] = m["message_thread_id"]
        key = f"{m['chat']['id']}:{ev['thread_id']}" if ev.get("thread_id") else str(m["chat"]["id"])
        if cmd in ("/new", "/stop"): R.messenger.clear_activity(key); R.messenger.clear_progress(key)   # no "⏳ …" left behind
        if cmd == "/stop": R.replies.mark_stopped(key)   # from now on the agent's late output for this conversation is dropped
        answered = R.events.emit(ev, {}) is True
        if cmd == "/status" and answered: return True   # the platform's sink already sent the status: no "Checking…" after it
        if cmd != "/stop":
            R.handler.send(m["chat"]["id"], {"/new": "🆕 Starting this chat over…", "/status": "📊 Checking who answers…"}[cmd]); return True
        ids = R.handler.send(m["chat"]["id"], "⏹ Stopping the current task…", parse_mode="none")   # a plain message, so it edits cleanly
        # Nothing reports back when the agent has halted, but nothing it still sends for this task reaches the chat
        # (see telegram.late), so for the user it has stopped once the stop is recorded and passed on.
        try: R.messenger.edit_message(m["chat"]["id"], ids[-1], "⏹ Stopped.", parse_mode=None)
        except Exception: pass
        return True
    if cmd == "/newavatar":
        if not R.identity.generates_avatars():
            R.handler.send(m["chat"]["id"], "This bot uses its platform's own profile picture, so there's nothing to regenerate.")
        else:
            data = R.identity.set_avatar(force_generate=True)
            if data:
                try: R.messenger.upload("sendPhoto", "photo", "avatar.png", data, chat_id=m["chat"]["id"], caption="🎲 New profile picture set!")
                except Exception: R.handler.send(m["chat"]["id"], "🎲 New profile picture set!")
            else: _failed(R, m, "⚠️ Couldn't set a new profile picture, sorry.")
        return True
    return False

# ---------------------------------------------------------------- group -> supergroup migration
#
# Making the bot an admin of a basic group, or turning on Topics, makes Telegram migrate the group to a supergroup
# with a new chat id. Telegram sends a service message with migrate_to_chat_id in the old chat and one with
# migrate_from_chat_id in the new chat, and the bot "joins" the new chat (my_chat_member, left -> member/admin).
# The group keeps everything: its settings, its routes (so the same agent session), its buffered context.

# A join into a supergroup may be a migration whose service messages Telegram delivers a moment later (seen live:
# about 2s, in the next batch). Its welcome, owner notice and group_added wait JOIN_WAIT seconds; a migration in
# that time cancels them, so nothing is posted and deleted again (R.handler.PENDING_JOINS).
JOIN_WAIT = 5 * TIME_SCALE


def make_owner(R, uid, commands=True):
    """uid owns the bot: only they can DM it. The owner claim does this on the first DM; Switchboard Cloud does it as
    soon as it starts a bot whose creator it knows, so the creator's first message already reaches the agent.
    commands=False leaves the command menu to the caller (the cloud sets it later in start, after the webhook)."""
    a = R.access.load()
    a["allowFrom"] = [str(uid)]; a["owner"] = str(uid); a["dmPolicy"] = "allowlist"; a.setdefault("pending", {}); R.access.save(a)
    if commands: R.handler.set_commands()   # swap the /start-only menu for the full one
    return a
MOVE_DIRS = ("thread", "typing", "stopped")       # per-chat state that stays valid in the new chat
DROP_DIRS = ("quote", "maybemsg", "progress")     # message ids of the old chat: they mean nothing in the new one


def migration_of(m):
    """(old_chat_id, new_chat_id) when m is a migration service message (either one), else None."""
    if not m or not m.get("chat"): return None
    if m.get("migrate_to_chat_id"): return m["chat"]["id"], m["migrate_to_chat_id"]
    if m.get("migrate_from_chat_id"): return m["migrate_from_chat_id"], m["chat"]["id"]
    return None


def migrate(R, old, new, title=""):
    """Move what the relay keeps for group `old` to supergroup `new`: access.json (groups, botAllow), routes and
    GrokBot's direct-route files (state.migrate_chat), the context buffer and the per-chat files. Idempotent.
    Returns the state record, or None when `old` isn't a group the bot knows."""
    o, n = str(old), str(new)
    a = R.access.load(); groups = a.setdefault("groups", {})
    if not (o in groups or R.state.migrated_to(o) == n or any(state.chat_of(k) == o for k in R.state.routes())): return None
    rec = R.state.migrate_chat(o, n)
    changed, joined_first = False, False
    if o in groups:
        prev = groups.get(n)
        joined_first = prev is not None   # Telegram delivered the new chat's join before this message
        entry = dict(prev or {}, **groups.pop(o))   # the old group's settings (mode, …) win
        if title: entry["title"] = title
        groups[n] = entry; changed = True
    allow = a.get("botAllow") or {}
    if o in allow:
        allow[n] = list(dict.fromkeys(allow.get(n, []) + allow.pop(o))); changed = True
    if changed: R.access.save(a); R.handler.set_commands()
    R.handler.PENDING_JOINS.pop(n, None)   # a join still waiting for its welcome was this migration: no welcome at all
    if joined_first:   # that join already sent a welcome and an owner notice: take the duplicates back
        for chat, mid in R.handler.WELCOMED.pop(n, []):
            try: R.messenger.call("deleteMessage", chat_id=chat, message_id=mid)
            except Exception: pass
    keep = int(os.environ.get("RELAY_CONTEXT", "50"))
    ctx = [k for k in R.access.CONTEXT if k == o or k.startswith(o + ":")]
    for k in ctx:
        nk = n + k[len(o):]
        R.access.CONTEXT[nk] = (R.access.CONTEXT.pop(k) + R.access.CONTEXT.get(nk, []))[-keep:] if keep > 0 else []
    if ctx: R.access._save_context()
    if o in R.access.HELD: R.access.HELD[n] = R.access.HELD.pop(o) + R.access.HELD.get(n, []); R.access._save_held()
    for d in MOVE_DIRS + DROP_DIRS:
        folder = f"{R.config.STATE}/{d}"
        for f in (os.listdir(folder) if os.path.isdir(folder) else []):
            if f != o and not f.startswith(o + ":"): continue
            src, dst = f"{folder}/{f}", f"{folder}/{n}{f[len(o):]}"
            try:
                if d in MOVE_DIRS and not os.path.exists(dst): os.replace(src, dst)
                else: os.remove(src)
            except OSError: pass
    R.history.move_chat(o, n)   # the session's view of the chat carries on too
    return rec


def on_migrate(R, m, u):
    """A migration service message (either chat's): move the group once, and emit group_migrated once."""
    old, new = migration_of(m)
    title = m["chat"].get("title") or ""
    rec = R.handler.migrate(old, new, title)
    if not rec or rec.get("announced"): return
    ev = {"group_migrated": new, "old_chat_id": old, "group": title}
    if rec.get("replaced"): ev["replaced"] = rec["replaced"]
    R.events.emit(ev, u)
    R.state.mark_migration_announced(old)


def migrations_first(R, updates):
    """Before a batch of updates is handled: apply its migrations, so the new supergroup's join (which Telegram may
    list first) is recognised as the same group, and the new chat's messages find its moved routes."""
    for u in updates:
        mig = migration_of(u.get("message"))
        if not mig: continue
        try: R.handler.migrate(*mig, title=u["message"]["chat"].get("title") or "")
        except Exception as e: print(f"migration {mig} failed: {e}", file=sys.stderr, flush=True)


def privacy_on(R):
    """True when the bot's privacy mode is on (BotFather /setprivacy): then Telegram doesn't deliver @mentions in groups,
    only commands like /send@bot and replies to the bot. False when it's off, None when getMe can't tell."""
    try: r = R.messenger.call("getMe")["result"]
    except Exception: return None
    v = r.get("can_read_all_group_messages")
    return None if v is None else not v


def _through_text(text, markdown=False):
    """A notice as plain text, for the manager bot: a button in it is its link, and only its code blocks keep their ``` lines, so that a
    tap can copy them there too (code_only in api.py)."""
    if markdown: return "".join(seg if k % 2 else md_to_plain(seg) for k, seg in enumerate(re.split(r"(```\n.*?\n```)", text, flags=re.S)))
    return "\n\n".join([LINK_BUTTON.sub("", text), *(f"{name}: {url}" for name, url in LINK_BUTTON.findall(text))])


def _notice(text, buttons=None, **extra):
    """A notice as Telegram's sendMessage and editMessageText take it. Its own buttons come after those in extra, or buttons, rows of (label, key)."""
    p = {**with_code(text), "link_preview_options": json.dumps({"is_disabled": True})}
    rows = _rows(buttons) + [r for m in (extra, p) if "reply_markup" in m for r in json.loads(m["reply_markup"])["inline_keyboard"]]
    return {**p, **extra, **({"reply_markup": json.dumps({"inline_keyboard": rows})} if rows else {})}


def tell_owner(R, owner, text, other=None, markdown=False, buttons=None, **extra):
    """Every notice to the owner on Telegram, and the one place that decides its way: their chat with the bot, or, when they
    never opened it, TELL_THROUGH (the manager bot, on the hosted server). Someone who blocked the bot is left alone.
    markdown: the text is Markdown, not a plain notice. buttons: rows of (label, key), which work either way (alert_tapped).
    extra: more for sendMessage, such as other buttons. Only the bot gets the taps on those, so other is what to say another way
    instead of a text that asks for one. It's for nothing else: a notice is the bot's own words ("I") either way, and the other
    way says whose they are. Never raises. Returns a Told."""
    try:
        if markdown: return Told("bot", (R.handler.send(owner, text) or [None])[0])
        return Told("bot", R.messenger.call("sendMessage", chat_id=owner, **_notice(text, buttons, **extra))["result"]["message_id"])
    except Exception as e:
        went = R.config.never_opened(e) and R.handler.TELL_THROUGH(_through_text(other or text, markdown), **({"buttons": buttons} if buttons else {}))
        return Told("other" if went else None, went if went and went is not True else None, error=e)


def edit_notice(R, owner, way, message, text, buttons=None):
    """Edit what tell_owner sent (its Told's way and id), which notifies nobody. True, False (it can't be edited any more), or None (not now)."""
    if way != "bot": return R.handler.TELL_THROUGH(_through_text(text), edit=message, **({"buttons": buttons} if buttons else {}))
    try: R.messenger.call("editMessageText", chat_id=owner, message_id=message, **_notice(text, buttons))
    except Exception as e: return True if not_modified(e) else False if refused(e) else None
    return True


def tell_owner_instead(R, owner, text, before, **more):
    """tell_owner, for a problem they were told about before: this takes the place of that message (before: its id, or None), so
    one problem stays one message in their chat. A new message, as an edit notifies nobody, and it's at the bottom of the chat,
    also when they wrote something in between. The one before goes only once this one is there. Returns a Told."""
    told = R.handler.tell_owner(owner, text, **more)
    if told.way == "bot" and before: R.handler.take_back(owner, before)
    return told


def take_back(R, chat, message):
    """Delete a message of ours that a newer one took the place of. It stays when Telegram doesn't delete it (it's older than 48 hours).
    Returns whether it's gone."""
    try: R.messenger.call("deleteMessage", chat_id=chat, message_id=message); return True
    except Exception as e: print(f"the note before it stays: {R.config.describe(e)}", file=sys.stderr, flush=True); return False


RETELL_S = 86400   # how long before an owner hears about the same problem again

def retell_owner(R, owner, text, note=None, anew=False, over=False):
    """A notice about a problem that goes on: the owner has one message about it. note: what this returned the last time for the
    same problem, which the caller keeps. It comes again after RETELL_S, or at once when anew, in place of the one before. over:
    the problem is solved, and that takes its place too. One that went another way (tell_owner) has no id: then nothing is said.
    Returns the note, {"at", "id"}."""
    note = note or {}; mid = note.get("id")
    if over:
        if mid: R.handler.tell_owner_instead(owner, text, mid)
        return note
    if not anew and time.time() - note.get("at", 0) < RETELL_S: return note
    told = R.handler.tell_owner_instead(owner, text, mid)
    return {"at": int(time.time()), "id": told.id or mid}


def privacy_notice_owner(R):
    """Under "You added me to …"."""
    return (f"⚠️ My privacy mode is on, so there I only see /send@{R.handler.BOT} and replies to me. "
            f"To fix it: open @BotFather → /setprivacy → @{R.handler.BOT} → Disable, then remove me from the group and add me back.")


def channel_notice_owner(title):
    return (f"⚠️ You added me to “{title}”, but channels aren't supported yet, so I won't answer posts there. "
            f"To talk with me together with others, add me to a group.")


MODE_OFFER = ("When should I reply in groups?\n\n"
              "💬 Mention: only when mentioned or replied to (current)\n"
              "🧠 Smart: I read everything and reply when it's for me")
MODE_BUTTONS = json.dumps({"inline_keyboard": [[{"text": "Mention 💬", "callback_data": MODE_TAP + "mention"},
                                                {"text": "Smart 🧠", "callback_data": MODE_TAP + "smart"}]]})


def _offers_mode(R, chat):
    """Whether this is the bot's first group ever, and its owner hasn't chosen a default mode. Channels don't count."""
    a = R.access.load()
    return not (a.get("mode_offered") or a.get("mode")
                or any(k != str(chat) and not g.get("channel") for k, g in a.get("groups", {}).items()))


def _welcome(R, chat, title, wname, owner, u, admin=False):
    """Greet a group the owner added, tell the owner, and emit group_added. With privacy mode on (and not an admin, who
    gets every message anyway), @mentions never arrive: the group is told to use /send, and the owner how to fix it.
    The owner's notice for their first group also asks which mode they want, once (_offers_mode)."""
    sent = []
    hidden = not admin and R.handler.privacy_on()
    # short, with an example to copy: people in groups didn't get that the bot needs a tag or a reply
    hi = (f"👋 Hi! To talk to me, reply to me or use /send.\n\nTry it: /send@{R.handler.BOT} hi" if hidden else
          "👋 Hi! Just write here, and I'll answer when it's for me." if R.access.load().get("mode") == "smart" else
          f"👋 Hi! I answer when you tag me or reply to me.\n\nTry it: @{R.handler.BOT} hi")
    try: sent.append((chat, R.messenger.call("sendMessage", chat_id=chat, text=html.escape(hi, quote=False) + share.welcome_line(), parse_mode="HTML",
                                 link_preview_options=json.dumps({"is_disabled": True}))["result"]["message_id"]))
    except Exception as e:
        try:
            if refused(e): sent.append((chat, R.messenger.call("sendMessage", chat_id=chat, text=hi)["result"]["message_id"]))
        except Exception: pass
    if owner:
        away = R.handler.AWAY_NOTE()
        offer = not hidden and _offers_mode(R, chat)   # with privacy mode on, smart mode wouldn't get the messages either
        added = f"✅ You added me to “{title}”." + ("\n\n" + away if away else "")
        plain = added + ("\n\n" + R.handler.privacy_notice_owner() if hidden else "" if away else " I'm ready there.")
        if offer: told = R.handler.tell_owner(owner, added + ("\n\n" if away else " ") + MODE_OFFER, other=plain, reply_markup=MODE_BUTTONS)
        else: told = R.handler.tell_owner(owner, plain)
        if told.way == "bot" and offer: a = R.access.load(); a["mode_offered"] = True; R.access.save(a)
        if told.id: sent.append((owner, told.id))
    R.handler.WELCOMED[str(chat)] = sent
    R.events.emit({"group_added": chat, "group": title, "added_by": wname}, u)


def flush_joins(R, now=None):
    """Welcome the supergroup joins that waited JOIN_WAIT with no migration. Returns the seconds until the next one
    is due, or None when none is waiting."""
    now = time.time() if now is None else now
    for k, (due, args) in list(R.handler.PENDING_JOINS.items()):
        if due <= now:
            R.handler.PENDING_JOINS.pop(k, None)
            if k in R.access.load().get("groups", {}): R.handler._welcome(*args)   # still a group of ours (not removed meanwhile)
    return max(0.0, min(d for d, _ in R.handler.PENDING_JOINS.values()) - now) if R.handler.PENDING_JOINS else None


def on_membership(R, mcm, u):
    """Bot added to or removed from a group. Owner-added: greet the group and notify the owner. Anyone else: leave."""
    ch = mcm["chat"]; who = mcm.get("from", {}); uid = str(who.get("id"))
    old, new = mcm["old_chat_member"]["status"], mcm["new_chat_member"]["status"]
    if ch["type"] == "private": return
    a = R.access.load(); owner = a.get("owner") or (a["allowFrom"][0] if a.get("allowFrom") else None)
    title = ch.get("title", str(ch["id"])); wname = who.get("first_name", "someone")
    if old in ("left", "kicked") and new in ("member", "administrator", "restricted"):
        if R.state.migrated_from(ch["id"]):
            # the supergroup a known group just became (migrate() moved it here): no second welcome, owner notice
            # or group_added, and no leaving, whoever made the change
            if str(ch["id"]) not in a.setdefault("groups", {}):
                a["groups"][str(ch["id"])] = {"title": title, "added_by": uid}; R.access.save(a); R.handler.set_commands()
            return
        if uid in a.get("allowFrom", []):
            a.setdefault("groups", {})[str(ch["id"])] = {"title": title, "added_by": uid, **({"channel": True} if ch["type"] == "channel" else {})}
            R.access.save(a); R.handler.set_commands()
            if ch["type"] == "channel":   # posts there never reach the agent (handle): tell the owner, and post nothing to its subscribers
                if owner: R.handler.tell_owner(owner, channel_notice_owner(title))
                R.events.emit({"group_added": ch["id"], "group": title, "added_by": wname}, u); return
            admin = new == "administrator"
            if ch["type"] == "supergroup":   # maybe a migration: welcome once JOIN_WAIT passes with none (flush_joins)
                R.handler.PENDING_JOINS[str(ch["id"])] = (time.time() + JOIN_WAIT, (ch["id"], title, wname, owner, u, admin))
                R.access.WAITS.set(); return
            R.handler._welcome(ch["id"], title, wname, owner, u, admin)
        else:
            try: R.messenger.call("leaveChat", chat_id=ch["id"])
            except Exception: pass
            if owner: R.handler.tell_owner(owner, f"🚫 {wname} (id {uid}) tried to add me to “{title}”. I left, since only you can add me to groups.")
    elif new in ("left", "kicked"):
        if R.state.migrated_to(ch["id"]): return   # the old basic group after its migration: everything moved already
        R.state.drop_migrations(ch["id"])          # a later re-add is a new group
        R.handler.PENDING_JOINS.pop(str(ch["id"]), None)
        a.get("groups", {}).pop(str(ch["id"]), None); R.access.save(a)
        with R.handler.COMMANDS_LOCK: _forget_menus(R, lambda k: k.startswith(f"chat_member:{ch['id']}:"))
        me = str(mcm["new_chat_member"].get("user", {}).get("id"))   # the bot itself: it left (above), and the owner knows already
        if owner and uid not in a.get("allowFrom", []) + [me]:
            R.handler.tell_owner(owner, f"ℹ️ I was removed from “{title}” by {wname}.")
        # forget this group's buffered context and per-chat state
        for k in [k for k in R.access.CONTEXT if k == str(ch["id"]) or k.startswith(str(ch["id"]) + ":")]: R.access.CONTEXT.pop(k, None)
        R.access._save_context(); R.access.HELD.pop(str(ch["id"]), None); R.access._save_held()
        for d in ("thread", "quote", "maybemsg", "progress", "thinking", "typing"):
            for f in (os.listdir(f"{R.config.STATE}/{d}") if os.path.isdir(f"{R.config.STATE}/{d}") else []):
                if f == str(ch["id"]) or f.startswith(f"{ch['id']}:"):
                    try: os.remove(f"{R.config.STATE}/{d}/{f}")
                    except Exception: pass
        R.events.emit({"group_removed": ch["id"], "group": title}, u)

def _note_other_bots(R, m, acc, cid, cmd_target):
    """Keep groups[cid]["bots"]: the other bots we've seen in this group (their messages, replies to them, bots
    joining or leaving, "/cmd@otherbot"). With another bot around, a plain /help may be meant for it.
    Telegram has no cheap "list the bots in this group" call (getChatAdministrators only lists admins)."""
    us = {"", R.handler.BOT}
    seen = {(x.get("username") or "").lower() for x in [m.get("from") or {}, (m.get("reply_to_message") or {}).get("from") or {}]
            + list(m.get("new_chat_members") or []) if x.get("is_bot")}
    if cmd_target.endswith("bot"): seen.add(cmd_target)   # every bot username ends in "bot"; skips typos like /help@foo
    left = m.get("left_chat_member") or {}
    gone = {(left.get("username") or "").lower()} if left.get("is_bot") else set()
    g = acc.get("groups", {}).get(cid) or {}
    known = set(g.get("bots", []))
    new = (known | seen) - us - gone
    if new != known:
        acc.setdefault("groups", {}).setdefault(cid, {"title": m["chat"].get("title", "")})["bots"] = sorted(new); R.access.save(acc)

def _put_bots(d, acc, cid):
    """The other bots we've seen in this group, as "@username": the agent mentions one by that, never by its name."""
    b = (acc.get("groups", {}).get(cid) or {}).get("bots")
    if b: d["bots"] = ["@" + x for x in b]

def _skipped(R, m, cid, uid, reason, to_bot, has_media=None):
    """A group message that didn't get to the agent, and why: "not_addressed", "member_not_allowed", "bot_not_allowed",
    "rate_limited" or "bot_loop_guard" (it waits for a person)."""
    if has_media is None:
        has_media = bool(m.get("photo") or (m.get("document") or {}).get("mime_type", "").startswith("image/") or file_info(m))
    R.events.observe("skipped", {"chat_id": cid, "user_id": uid, "is_bot": bool(m["from"].get("is_bot")), "to_bot": bool(to_bot),
                                 "reason": reason, "has_media": bool(has_media), "reply": bool(m.get("reply_to_message")),
                                 "message_id": m.get("message_id")})


PARTS_S, PARTS_MAX = 3, 10

def _goes_on(R, m, cid, uid, edited):
    """Whether this is the next part of a long text to the bot that the sender's app split: only the first part has the
    @mention. That one was as long as a message gets, and this came right after it."""
    p = R.handler.LONG.get((cid, m.get("message_thread_id"), uid))
    return bool(p and not edited and m["message_id"] > p["id"] and m.get("date", 0) - p["date"] <= PARTS_S and p["n"] < PARTS_MAX)

def _note_part(R, m, cid, uid, text, goes_on):
    k = (cid, m.get("message_thread_id"), uid); p = R.handler.LONG.pop(k, None)
    if len(text) >= LONG_TEXT: R.handler.LONG[k] = {"id": m["message_id"], "date": m.get("date", 0), "n": p["n"] + 1 if p and goes_on else 1}

def release_held(R, cid=None):
    """Bot messages that waited go to the agent: in one chat, all of them (a person wrote, or the exchange ended), or in every
    chat, those whose time has come (server/apps/telegram/bot.py calls it every few seconds). Under the bot's update_lock."""
    for k in [cid] if cid else list(R.access.HELD):
        while True:
            q = R.access.HELD.get(k) or []
            x = next((x for x in q if cid or (x["due"] and x["due"] <= time.time())), None)
            if not x: break
            if not cid and R.access.BOTRUN.get(k, 0) >= BOT_MAX:   # too many in a row by now
                for y in q: y["due"] = None
                break
            q.remove(x)
            try: R.handler.handle(x["u"], released=True)
            except R.events.DeliveryError as e:
                q.insert(0, dict(x, due=time.time() + 30)); print(f"a held message couldn't be delivered, tried again: {e}", file=sys.stderr, flush=True); break
            except Exception as e: print(f"a held message failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            finally: R.access._save_held()
        if not R.access.HELD.get(k): R.access.HELD.pop(k, None)


def waiting(R):
    """Whether flush_joins or release_held will have something to do: a welcome, or a bot's message with a time to go."""
    return bool(R.handler.PENDING_JOINS) or any(x["due"] for q in R.access.HELD.values() for x in q)


def handle(R, u, released=False):
    """released: a bot's message that waited (release_held), let through now."""
    again = R.events.UNDELIVERED.get(u.get("update_id"))
    if again is not None and "callback_query" not in u:   # a tap goes on below: another one may be the answer by now
        # its delivery failed and it comes again: everything else about it is done (it was let past the guards, its context was taken)
        if replies.counted(again): R.messenger.mark_typing(again["chat_id"], again.get("thread_id"))
        R.events.emit(again, u); return
    smg = u.get("stopped_message_generation")
    if smg:
        cid = smg["chat"]["id"]; on_screen = R.messenger.thinking_id(cid)
        if on_screen and smg.get("draft_id", on_screen) != on_screen: return   # for an older draft: it can't stop newer work
        working = on_screen or R.replies._pending(str(cid))
        R.messenger.clear_activity(cid)
        # One can arrive hours after the last draft (seen in production, cause unknown): nothing to stop, so later replies still go out
        if not working: return
        R.replies.mark_stopped(str(cid)); R.access.drop_held(str(cid))
        R.events.emit({"command": "stop", "chat_id": cid, "from": "Stop button"}, u); return
    mcm = u.get("my_chat_member")
    if mcm:
        R.handler.on_membership(mcm, u); return
    cq = u.get("callback_query")
    if cq:
        if cq.get("data", "").startswith(MODE_TAP): mode_tapped(R, cq); return
        if cq.get("data", "").startswith(ALERT_TAP): alert_tapped(R, cq); return
        cm = cq.get("message") or {}; data = cq.get("data", ""); acc = R.access.load()
        tapper = str(cq["from"]["id"]); is_owner = tapper in acc.get("allowFrom", []) or tapper in [str(x) for x in acc.get("coowners", [])]
        approval = data.startswith("!")          # owner-only approval button
        if approval: data = data[1:]
        in_group = (cm.get("chat") or {}).get("type") not in (None, "private")
        is_approver = is_owner or tapper in [str(x) for x in acc.get("approvers", [])]   # approvers can tap APPROVAL buttons
        allowed = (is_approver if approval else is_owner) or (not approval and in_group and acc.get("allowGroupMembers", True) and not cq["from"].get("is_bot"))
        if not allowed:
            try: R.messenger.call("answerCallbackQuery", callback_query_id=cq["id"], text="Only the owner can choose this." if approval else "Not allowed.", show_alert=approval)
            except Exception: pass
            return
        # The first tap that reaches the agent is the answer. A later one says which that was, and removes buttons that stayed
        key = f"{cm['chat']['id']}:{cm['message_id']}" if cm.get("message_id") else None
        was = R.handler.answer_of(key) if key else None
        try: R.messenger.call("answerCallbackQuery", callback_query_id=cq["id"], text="✅ " + (was["data"] if was else data)[:150])
        except Exception: pass
        if was:
            print(f"message {cm['message_id']}: tapped again, it has its answer already", file=sys.stderr, flush=True)
            if not was["shown"] and R.handler.mark_chosen(cm, was["label"]): R.handler.keep_answer(key, dict(was, shown=True))
            R.events.UNDELIVERED.pop(u.get("update_id"), None); return
        if key:
            label = ("🔐 " if approval else "✅ ") + ("Approved" if approval and data.startswith("✅") else "Denied" if approval else "Selected") + ": " + data + ("" if not in_group else f" (by {cq['from'].get('first_name','')})")
            shown = R.handler.mark_chosen(cm, label)
        if cm:
            ch = cm["chat"]; R.messenger.mark_typing(ch["id"], cm.get("message_thread_id") if cm.get("is_topic_message") else None)
            if ch["type"] != "private": R.messenger.set_thread(cm)
            d = {"chat_id": ch["id"], "from": cq["from"].get("first_name",""), "user_id": cq["from"]["id"],
                 "text": ("[approval] " if approval else "[button] ") + data}
            if approval: d["by_owner" if is_owner else "by_approver"] = True
            if ch["type"] != "private": d["group"] = ch.get("title")
            R.events.emit(d, u)
            if key: R.handler.keep_answer(key, {"data": data, "label": label, "shown": shown})
        return
    if migration_of(u.get("message")):
        R.handler.on_migrate(u["message"], u); return
    m = u.get("message") or u.get("edited_message")
    if not m or "from" not in m: return
    uid = str(m["from"]["id"])
    if m["chat"]["type"] != "private":
        t = msg_text(m)
        rf = (m.get("reply_to_message") or {}).get("from", {})
        replied_to_me = bool(rf.get("is_bot") and (rf.get("username") or "").lower() == R.handler.BOT)
        first = (t.split() or [""])[0]
        cmd = first.split("@")[0].lower() if first.startswith("/") else ""
        cmd_target = first.split("@", 1)[1].lower() if cmd and "@" in first else ""
        acc = R.access.load(); cid = str(m["chat"]["id"])
        R.handler._note_other_bots(m, acc, cid, cmd_target)
        is_bot = m["from"].get("is_bot"); uname = (m["from"].get("username") or "").lower()
        bot_ok = is_bot and (acc.get("allowAllBots", True) or uname in [b.lower() for b in acc.get("botAllow", {}).get(cid, [])])
        is_admin = uid in acc["allowFrom"] or uid in [str(x) for x in acc.get("coowners", [])]   # co-owners: owner powers in groups, no DM access
        human_ok = not is_bot and (is_admin or acc.get("allowGroupMembers", True))
        # Is a command for *this* bot? "/cmd@thisbot" yes, "/cmd@otherbot" never. A plain "/cmd" sent as a reply to a bot
        # is for that bot. Any other plain "/cmd" (what Telegram clients send when the group has one bot): an owner
        # command from the owner or a co-owner is ours (only they can run it). /help, and an owner command from anyone
        # else (they're told that it's the owner's), are ours unless we've seen another bot in this group (then it could
        # be meant for that one, and the menu sends "/help@<bot>" there).
        if not cmd: for_me = False
        elif cmd_target: for_me = cmd_target == R.handler.BOT
        elif rf.get("is_bot"): for_me = replied_to_me
        else:
            only_us = not acc.get("groups", {}).get(cid, {}).get("bots")
            for_me = not is_bot and ((cmd in OWNER_GROUP_CMDS and (is_admin or only_us)) or (cmd == "/help" and only_us))
        to_bot = bool(R.handler.BOT and re.search("@" + re.escape(R.handler.BOT) + r"(?!\w)", t, re.I)) or replied_to_me or for_me
        edited = "message" not in u; goes_on = not cmd and R.handler._goes_on(m, cid, uid, edited)
        to_bot = to_bot or goes_on
        if is_admin or human_ok:   # a person wrote: what waited for that goes first, unless they want it stopped
            R.access.BOTRUN[cid] = 0
            if R.access.HELD.get(cid): R.access.drop_held(cid) if is_admin and for_me and cmd in ("/stop", "/new") else R.handler.release_held(cid)
        elif bot_ok and to_bot:
            # Telegram's bot-to-bot loop prevention, only for bot messages addressed to us: unaddressed ones never
            # reach the agent, so they don't count toward RELAY_BOT_MAX and just go to the context buffer below.
            if not released and R.access.end_quiet_exchange(cid): R.handler.release_held(cid)
            waits = any(x["uid"] == uid for x in R.access.HELD.get(cid, []))
            if not released and not (goes_on and not waits):   # the rest of a message that got through does too
                due = R.access.bot_guard(cid, uid, t, BOT_MAX, edited)
                if due is not None:
                    print(f"bot loop guard: {'dropped a repeated' if due == TWICE else 'holds a'} bot msg chat={cid} from={uid} run={R.access.BOTRUN.get(cid, 0)}"
                          + (" until a person writes" if due == PERSON else ""), file=sys.stderr, flush=True)
                    if due in (PERSON, TWICE): _skipped(R, m, cid, uid, "bot_loop_guard", to_bot=True)
                    if due != TWICE: R.access.hold(cid, uid, u, t, due)
                    return
            R.access.let_through(cid, uid, t)
        # /send@thisbot <text>: reaches the bot like an @mention. Telegram delivers commands addressed to a bot
        # even when its privacy mode is on, while plain @mentions aren't delivered then.
        if for_me and cmd == "/send" and (human_ok or bot_ok):
            rest = t[len(first):].strip()
            if not rest:
                if human_ok: R.messenger.set_thread(m); R.handler.send(m["chat"]["id"], f"Usage: `/send@{R.handler.BOT} your message`")
                return
            t = rest; cmd = ""
        if is_admin and for_me and cmd in OWNER_GROUP_CMDS:
            R.messenger.set_thread(m)
            if R.handler.owner_command(m, t): return
        if to_bot and human_ok and not is_admin and not goes_on:
            ok, mins = R.access.rate_ok(cid, uid)
            if not ok:
                _skipped(R, m, cid, uid, "rate_limited", to_bot=True)
                if not R.access.RATE.get(("warned", cid, uid)) or time.time() - R.access.RATE[("warned", cid, uid)] > 600:
                    R.access.RATE[("warned", cid, uid)] = time.time()
                    note = f"⏳ You've hit the limit ({os.environ.get('RELAY_MEMBER_RATE','20')}/hour). Try again in ~{mins} min."
                    th = {"message_thread_id": m["message_thread_id"]} if m.get("is_topic_message") else {}
                    try: R.messenger.call("sendMessage", chat_id=m["chat"]["id"], text=note, ephemeral_message_parameters=json.dumps({"receiver_user_id": m["from"]["id"]}), **th)   # only they see it
                    except Exception as e:
                        try:
                            if refused(e): R.messenger.call("sendMessage", chat_id=m["chat"]["id"], text=f"{m['from'].get('first_name','')}: " + note, reply_parameters=json.dumps({"message_id": m["message_id"], "allow_sending_without_reply": True}), **th)
                        except Exception: pass
                R.access.remember_context(m, t); return   # the agent learns of it with the next message
        if for_me and human_ok and cmd == "/help":
            R.messenger.set_thread(m); R.handler.send(m["chat"]["id"], help_text(R) + share.group_line()); return
        if for_me and human_ok and cmd in OWNER_GROUP_CMDS:   # a member's owner command, addressed to us: say why nothing happens
            R.messenger.set_thread(m); R.handler.send(m["chat"]["id"], (cmd == "/new" and R.handler.NO_NEW()) or f"🔒 Only my owner can use {cmd}."); return
        smart = acc.get("groups", {}).get(cid, {}).get("mode", acc.get("mode", "mention")) == "smart"   # group's own mode, else the DM-set default
        has_media = bool(m.get("photo") or (m.get("document") or {}).get("mime_type", "").startswith("image/") or file_info(m))
        # a command ("/" and a Latin letter, a digit or _) isn't for the agent. Small talk ("ok", "👍", "/") isn't either, except as a caption
        if smart and not to_bot and human_ok and (has_media or t) and not re.match(r"/[a-z0-9_]", t, re.I) and (has_media or not is_chatter(t)):
            d = {"chat_id": m["chat"]["id"], "group": m["chat"].get("title"), "user_id": m["from"]["id"], "message_id": m["message_id"],
                 "text": t or "[image]", "maybe_for_you": True,
                 "from": m["from"].get("first_name", "") + (" @" + m["from"]["username"] if m["from"].get("username") else "")}
            if m.get("is_topic_message") and m.get("message_thread_id"): d["thread_id"] = m["message_thread_id"]
            r = m.get("reply_to_message")
            if r: d["reply_to"] = cut(msg_text(r, "[non-text]"))
            R.handler._put_image(d, m, r); _put_bots(d, acc, cid)
            R.messenger.set_thread(m); R.messenger.remember_maybe(m); R.events.emit(d, u); return
        if not (to_bot and (human_ok or bot_ok)):
            print(f"skip group msg chat={cid} from={uid} bot={bool(is_bot)} to_bot={bool(to_bot)} human_ok={bool(human_ok)} bot_ok={bool(bot_ok)}", file=sys.stderr, flush=True)
            # why: group talk that wasn't for the bot, or it was and the owner's settings keep this sender out
            _skipped(R, m, cid, uid, "not_addressed" if not to_bot else "bot_not_allowed" if is_bot else "member_not_allowed",
                     to_bot=to_bot, has_media=has_media)
            R.access.remember_context(m, t)
        if to_bot and (human_ok or bot_ok):
            R.messenger.mark_typing(m["chat"]["id"], m.get("message_thread_id") if m.get("is_topic_message") else None)
            R.messenger.ack(m)
            R.messenger.set_thread(m)
            d = {"chat_id": m["chat"]["id"], "group": m["chat"].get("title"), "from": (m["from"].get("first_name","") + (" " + m["from"]["last_name"] if m["from"].get("last_name") else "") + (" @" + m["from"]["username"] if m["from"].get("username") else "") + (" [bot]" if m["from"].get("is_bot") else "")), "user_id": m["from"]["id"], "message_id": m["message_id"], "text": t}
            if m.get("is_topic_message") and m.get("message_thread_id"): d["thread_id"] = m["message_thread_id"]
            tn = ((m.get("reply_to_message") or {}).get("forum_topic_created") or {}).get("name")
            if tn: d["topic"] = tn
            R.handler._put_image(d, m, m.get("reply_to_message"))
            r = m.get("reply_to_message")
            if r: d["reply_to"] = cut(msg_text(r, "[non-text]"))
            ctx = R.access.take_context(m)
            if ctx: d["context"] = ctx
            _put_bots(d, acc, cid)
            if not edited: R.handler._note_part(m, cid, uid, t, goes_on)   # before the delivery, which can fail
            R.events.emit(d, u)
            if human_ok and not edited: R.handler.GROUP_AWAY(uid, m["from"].get("first_name"), m["chat"].get("title"))
        return
    name = m["from"].get("first_name", "") + (" @" + m["from"]["username"] if m["from"].get("username") else "")
    text = msg_text(m, "[non-text message]")
    a = R.access.load()
    if not a.get("allowFrom") and m["chat"]["type"] == "private":
        # Owner claim: the first person to DM a fresh bot becomes its owner. No config needed. Where the bot's creator
        # is known (CLAIMER), only they can: anyone else who finds the bot first gets no answer.
        claimer = R.handler.CLAIMER()
        if claimer is not None and str(uid) != str(claimer): return
        a = R.handler.make_owner(uid)
        R.identity.setup_identity(a)
        R.handler.send(m["chat"]["id"], f"👋 Hi {m['from'].get('first_name','')}! You're now this bot's owner. Only you can talk to me here. You can also add me to a group chat so I can chat with other people or agents. Send me anything to get started.")
        R.events.emit({"owner_claimed": uid, "chat_id": m["chat"]["id"], "from": name}, u)
        return
    if uid in a["allowFrom"] and R.handler.owner_command(m, text): return
    if uid in a["allowFrom"]:
        R.messenger.mark_typing(m["chat"]["id"]); R.messenger.ack(m)
        d = {"chat_id": m["chat"]["id"], "from": name, "message_id": m["message_id"], "text": text}
        R.handler._put_image(d, m, m.get("reply_to_message"))
        r = m.get("reply_to_message")
        if r: d["reply_to"] = cut(msg_text(r, "[non-text]"))
        R.events.emit(d, u)
    elif a["dmPolicy"] == "pairing":
        code = next((c for c, v in a["pending"].items() if v["id"] == uid), None)
        if not code:
            code = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
            a["pending"][code] = {"id": uid, "chat_id": m["chat"]["id"], "name": name}; R.access.save(a)
            R.handler.send(m["chat"]["id"], f"Pairing code: {code}\nGive this code to the bot owner in Claude to get approved.")
        R.events.emit({"pairing_request": code, "from": name}, u)
    elif m["chat"]["type"] == "private":
        R.handler.answer_stranger(m)

def answer_stranger(R, m):
    """Someone who isn't let in wrote to the bot, most often a friend who met it in a group: say whose it is and how to get
    one of their own. Not where others can ask for a pairing code: the bot isn't only its owner's there."""
    if R.access.load().get("dmPolicy") == "pairing": return
    note = R.share.stranger_reply(m["from"]["id"])
    if note: R.handler.send(m["chat"]["id"], note)

def init_bot(R, me=None):
    """Learn who we are: our @username (for group mention detection) if TELEGRAM_BOT_USERNAME isn't set, and our id
    (a new bot behind the same state gets the platform's name and avatar, see identity.track_bot). me: getMe's answer, when
    it was asked already."""
    try: me = me or R.messenger.call("getMe")["result"]
    except Exception as e:
        print(f"getMe failed, group @mentions won't be detected: {e}", file=sys.stderr, flush=True); return
    if not R.handler.BOT: R.handler.BOT = me["username"].lower()   # no TELEGRAM_BOT_USERNAME set: ask Telegram who we are
    if me.get("can_read_all_group_messages") is False:
        print(f"warning: privacy mode is on, so @mentions in groups won't reach me (only /send@{R.handler.BOT} and replies). "
              f"Turn it off: @BotFather → /setprivacy → @{R.handler.BOT} → Disable, then re-add me to each group.", file=sys.stderr, flush=True)
    try: R.identity.track_bot(me["id"])   # a different bot than this state's: it gets the platform's name and avatar
    except Exception as e: print(f"bot identity check failed: {e}", file=sys.stderr, flush=True)



def _ok(R, method_args):
    """One setMyCommands call: True if Telegram took it, None if it refused it for good (a 400 or 403: a member who
    left, a group that's gone), False if it's worth trying again (a 429, which starts the wait, a 5xx, the network)."""
    try: r = R.messenger.call("setMyCommands", **method_args)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try: wait = int(json.loads(e.read() or b"{}").get("parameters", {}).get("retry_after") or 60)
            except Exception: wait = 60
            R.handler.COMMANDS_WAIT[0] = time.time() + wait
        return None if e.code in (400, 403) else False
    except Exception: return False
    return bool(isinstance(r, dict) and r.get("ok"))


def _which_menu(args):
    """A name for the menu that a setMyCommands call sets: its scope."""
    scope = json.loads(args["scope"])
    return ":".join(str(scope[k]) for k in ("type", "chat_id", "user_id") if k in scope)


def _send_menus(R, menus):
    """Sends each menu, setMyCommands' arguments, that Telegram doesn't have yet: settings.json keeps a mark of each one it took,
    so a restart sends none again. Stops at a 429, or when the first one, the private chats', doesn't go through. Returns
    (whether Telegram has the first one, whether none is left to send again: one refused for good isn't)."""
    had = R.state.read_json("settings.json", {}).get("menus") or {}
    bot, took, first, all_ok = R.access.load().get("bot_id"), {}, None, True   # bot: another one behind the same state has no menus yet
    for args in menus:
        if first is not None and time.time() < R.handler.COMMANDS_WAIT[0]: all_ok = False; break   # a 429 just now: the rest is sent after the wait
        which, mark = _which_menu(args), hashlib.sha256(f"{bot} {args['commands']}".encode()).hexdigest()[:16]
        ok = True if had.get(which) == mark else R.handler._ok(args)
        if ok and had.get(which) != mark: took[which] = mark
        if first is None:
            first = bool(ok)
            if not first: all_ok = False; break
        elif ok is False: all_ok = False
    if took:
        with R.state.editing("settings.json") as st: st["menus"] = {**(st.get("menus") or {}), **took}
    return bool(first), all_ok


def _forget_menus(R, gone):
    """Drops the marks of the menus for which gone(menu) is true: of a group the bot left, or of someone who isn't an owner any
    more. Back there, they're sent again."""
    old = [k for k in R.state.read_json("settings.json", {}).get("menus") or {} if gone(k)]
    if not old: return
    with R.state.editing("settings.json") as st: st["menus"] = {k: v for k, v in (st.get("menus") or {}).items() if k not in old}


def set_commands(R, private_only=False):
    """_set_commands, one at a time for a bot: the start and a claim can both send the menus at once, and the last one sent must be
    the one made from who owns the bot now."""
    with R.handler.COMMANDS_LOCK: return _set_commands(R, private_only)


def _set_commands(R, private_only):
    """Register command menus (Telegram's / autocomplete):
    - private chats: just /start until someone claims the bot, then the DM commands (without /start)
    - every group: /help for everyone
    - for the owner and co-owners in each known group: the full owner command list
    A bot without /new (NO_NEW) has it in none of them. A menu that Telegram has already isn't sent (_send_menus).
    Returns whether Telegram has the private-chat menu (the one that changes with the agent). private_only: just that
    one (the agent's pictures changed: the group menus don't depend on those). While Telegram's last 429 wait runs, nothing is
    sent (False). A full update that didn't all go through (skipped for the wait, or a call turned down) leaves
    COMMANDS_PENDING set, so it's sent again; one that did clears it."""
    if time.time() < R.handler.COMMANDS_WAIT[0]:
        if not private_only: R.handler.COMMANDS_PENDING[0] = True
        return False
    try: a = R.access.load()
    except Exception:
        if not private_only: R.handler.COMMANDS_PENDING[0] = True
        return False
    new = [] if R.handler.NO_NEW() else [{"command": "new", "description": "Start this chat over"}]
    if a.get("owner") or a.get("allowFrom"):
        cmds = [{"command": "help", "description": "What I can do"}, {"command": "settings", "description": "Who can use me"},
                *new, {"command": "stop", "description": "Stop the current task"},
                {"command": "status", "description": "Who answers this chat"}, {"command": "mode", "description": "smart | mention: default for all groups"}] + ([{"command": "newavatar", "description": "Generate a new profile picture"}] if R.identity.generates_avatars() else [])
    else:   # unclaimed bot: the first /start makes its sender the owner
        cmds = [{"command": "start", "description": "Claim this bot as its owner"}]
    menus = [dict(commands=json.dumps(cmds), scope=json.dumps({"type": "all_private_chats"}))]
    if private_only: return _send_menus(R, menus)[0]
    menus.append(dict(commands=json.dumps([{"command": "help", "description": "What I can do"},
                                           {"command": "send", "description": "Message me (works with privacy mode on)"}]), scope=json.dumps({"type": "all_group_chats"})))
    owner_cmds = [{"command": "refreshgroup", "description": "New group photo + description from the chat"},
                  {"command": "mode", "description": "smart | mention | default: when I reply in this group"},
                  {"command": "groupphoto", "description": "New group photo (reply to a photo to use it)"},
                  {"command": "groupdesc", "description": "New group description from the chat"},
                  *new, {"command": "stop", "description": "Stop the current task"},
                  {"command": "status", "description": "Who answers this chat"}, {"command": "settings", "description": "Who can use me"},
                  {"command": "help", "description": "What I can do"},
                  {"command": "send", "description": "Message me (works with privacy mode on)"}]
    people = set(a.get("allowFrom", [])) | {str(x) for x in a.get("coowners", [])}
    for gid in a.get("groups", {}):
        for uid in people:
            try: menus.append(dict(commands=json.dumps(owner_cmds), scope=json.dumps({"type": "chat_member", "chat_id": int(gid), "user_id": int(uid)})))
            except (TypeError, ValueError): continue   # not a numeric id: nothing Telegram could take
    ours = set(map(_which_menu, menus)); _forget_menus(R, lambda k: k not in ours)
    sent, all_ok = _send_menus(R, menus)
    R.handler.COMMANDS_PENDING[0] = not all_ok
    return sent


def per_bot(R):
    return {
        "BOT": (R.bot_username or "").lower().lstrip("@"),   # the bot's @username: from getMe (init_bot) when not given
        "WELCOMED": {},   # chat id -> [(chat, message_id)] of the join notices sent this run (removed if the join was a migration)
        "LONG": {},   # (chat, topic, sender) -> the last part of a long text to the bot, whose next part may follow (_goes_on)
        "CLAIMER": lambda: None,
        "AGENT": lambda: None,   # the agent's name for /start ("Codex", "Claude Duet"…): Switchboard Cloud sets it   # who may claim a fresh bot: anyone (None), or only this user id (Switchboard Cloud: the bot's creator)
        "AWAY_NOTE": lambda chat=None: None,   # what to say (to the owner, or in this chat) while nothing hands the agent its messages (Claude Duet without its waker), else None
        "GROUP_AWAY": lambda uid, name, title: None,   # somebody addressed the bot in a group: tell its owner when nothing hands the agent its messages
        "TELL_THROUGH": lambda text, **more: False,   # tell the owner another way, when they never opened the bot's chat (tell_owner): the bot sets it
        "ALERT_ANSWERED": lambda key, message: None,   # the owner tapped a button in an alert: Outage.tapped (alert_tapped). The bot sets it
        "STILL_OPEN": lambda key, n, at: n - 1,   # how many of a chat's n open messages a reply started at `at` (None: skip) leaves open: the bot sets it
        "SUPPORT": lambda: None,   # the link to the server's support for this bot, or None: the bot sets it
        "NO_NEW": lambda: None,   # for a bot without /new: what to answer when someone types it (a Muse remembers by itself)
        "PENDING_JOINS": {},   # chat id -> (due time, welcome args): joins waiting JOIN_WAIT in case they were a migration
        "COMMANDS_WAIT": [0.0],   # until when Telegram asked us not to send command menus (a 429's retry_after)
        "COMMANDS_LOCK": threading.Lock(),   # one set_commands at a time
        "COMMANDS_PENDING": [True],   # the whole menu (the groups' too) isn't all set yet: the cloud's 30-second loop sends it again
    }
