"""The bot's one agent session: what next_events hands it, decided in code.

One Telegram bot is one agent. A single session (a Claude Code session, or Claude Duet) answers every chat of its bot
itself: the DM, every group and every topic. next_events (server/agents/claude/wait.py, server/bot.py) turns the
inbox's events into an ANSWER block: per chat, a CHAT line, its recent conversation (server/connector/history.py) and the new
events. Commands (/new, /stop, /status) and group join/leave events are handled here, in code. The rules for reading
and answering an ANSWER block are fixed text in next_events' description (server/connector/guides.py ANSWER).

routes.json lists the chats the session has been handed (each key points at the session), so a reply can only go to a
chat that reached it (check_target).
"""
import json, os, re

from server.agents.claude import computer
from server.storage import state

QUIET = ("owner_claimed", "pairing_request")   # the relay already handled these
CHATGPT_SESSION = "chatgpt:"   # a ChatGPT chat's session id (Codex or Dots), as the server stores it


class MalformedChat(ValueError):
    """The agent wrote a chat in a form no chat has, such as with quotes around it: its own mistake (server/app.py tool_call)."""


class NotSetUp(RuntimeError):
    """router.json has no session id yet: the session must call router_setup first."""


# ---------------------------------------------------------------- router.json

def config_(R):
    """router.json, to read only (state.editing changes it). Asked for all the time, also for a bot nobody writes to, and it
    hardly ever changes: read again only when it was written since, which gives it another inode and date (state.write_json)."""
    try: s = os.stat(R.state.path(state.ROUTER)); now = (s.st_ino, s.st_mtime_ns, s.st_size)
    except OSError: return R.state.read_json(state.ROUTER, {})
    was, data = R.router.KEPT[0]
    if was != now: data = R.state.read_json(state.ROUTER, {}); R.router.KEPT[0] = (now, data)   # stamped before reading: never older than its stamp
    return data


def per_bot(R):
    """KEPT: router.json as it was last read, and which one that was (config_)."""
    return {"KEPT": [(None, None)]}


def agent_id(R):
    """Who answers this bot: the session id, or "webhook" when Grok Bot's routine does (server/agents/grokbot/sink.py).
    None until it's set up."""
    c = R.router.config_()
    return c.get("session_id") or ("webhook" if c.get("webhook") else None)


def setup_webhook(R):
    """Grok Bot's routine answers this bot: next_events isn't used, but the ANSWER block and the chats' history are."""
    with R.state.editing(state.ROUTER) as r: r["webhook"] = True


def duet(R):
    """Claude Duet answers this bot (it can't wait for messages: a waker session wakes it). "solo" is its older name."""
    c = R.router.config_()
    return bool(c.get("duet") or c.get("solo"))


def _sid(v, what="session id"):
    v = str(v or "").strip()
    if not v or re.search(r"\s", v): raise ValueError(f"not a {what}: {v!r}")
    return v


def session_where(session_id, duet=False):
    """Where a session that runs a bot is, as the person sees it: "Claude Duet", a ChatGPT chat, or its claude.ai/code or cursor.com/agents link."""
    if duet: return "Claude Duet"
    sid = str(session_id or "")
    if sid.startswith(CHATGPT_SESSION): return f"a ChatGPT chat ({sid[len(CHATGPT_SESSION):]})"
    if sid.startswith("antigravity:"): return "an Antigravity chat on your computer"
    if sid.startswith("grokbuild:"):
        from server.agents import grokbuild
        return grokbuild.chat_link(sid) or "a Grok Build chat on your computer"
    if computer.session(sid): return "a Claude Code session on your computer"
    return f"https://claude.ai/code/{sid}"


def setup(R, session_id, duet=False):
    """Record the bot's session. Every chat it already knows now points at it."""
    sid = _sid(session_id)
    with R.state.editing(state.ROUTER) as r:
        r["session_id"] = sid
        r.pop("solo", None)
        if duet: r["duet"] = True
        else: r.pop("duet", None)
    for k in list(R.state.routes()): R.state.set_route(k, sid, R.state.route(k)["name"])


# ---------------------------------------------------------------- chats

def key_of(ev):
    th = ev.get("thread_id")
    return f"{ev['chat_id']}:{th}" if th else str(ev["chat_id"])


def title_of(ev, key):
    base = ev.get("group") or ev.get("from") or key
    if ":" in key: base += " / " + (ev.get("topic") or "topic " + key.split(":", 1)[1])
    return str(base)


KEEP_ANSWERING = "keep answering until I tell you to stop"

def chatgpt_say(R):
    """What the owner sends the ChatGPT chat that runs this bot, to get it going again. A Codex thread answers the bot only while its
    turn runs, and ends that within minutes unless the person's own message asks it to go on (SWI-135)."""
    return KEEP_ANSWERING if R.router.config_().get("chatgpt_app") == "codex" else "continue"


def status_text(R):
    """/status: who answers this bot."""
    sid = R.router.config_().get("session_id")
    if R.router.duet(): return "**Sessions**\n\nClaude Duet answers every chat with this bot."
    if not sid: return "**Sessions**\n\nNo session yet."
    if str(sid).startswith("chatgpt:"):   # a ChatGPT chat (Codex or Dots): it has no link the relay knows
        if R.router.config_().get("chatgpt") == "dot":
            return "**Sessions**\n\nDots answers every chat with this bot.\n\nIf it doesn't answer, open Dots in ChatGPT and send:\n```\ncontinue\n```"
        who = ("Codex thread" if R.router.config_().get("chatgpt_app") == "codex" else "ChatGPT Work chat") if R.router.config_().get("chatgpt") == "codex" else "ChatGPT chat"
        return (f"**Sessions**\n\nOne {who} ({str(sid)[8:]}) answers every chat with this bot.\n\n"
                f"If it doesn't answer, open that chat in ChatGPT and send:\n```\n{R.router.chatgpt_say()}\n```")
    if str(sid).startswith("antigravity:"):
        return ("**Sessions**\n\nOne Antigravity chat on your computer answers every chat with this bot, while the computer is on and awake, with Antigravity open.\n\n"
                "If it doesn't answer, open it and send:\n```\ncontinue\n```")
    if str(sid).startswith("grokbuild:"):
        chat = str(sid)[10:]
        if not chat.startswith("bc-"):
            return ("**Sessions**\n\nOne Grok Build chat on your computer answers every chat with this bot, while the computer is on and awake, with Grok Build open.\n\n"
                    "If it doesn't answer, open that chat in Grok Build and send:\n```\ncontinue\n```")
        return (f"**Sessions**\n\nOne Grok Build chat answers every chat with this bot: [open it](https://cursor.com/agents/{chat})\n\n"
                "If it doesn't answer, open it and send:\n```\ncontinue\n```")
    if computer.session(sid):
        return ("**Sessions**\n\nOne Claude Code session on your computer answers every chat with this bot, while the computer is on and awake, with Claude Code open.\n\n"
                "If it doesn't answer, open that session and send:\n```\nresume\n```")
    return (f"**Sessions**\n\nOne Claude session answers every chat with this bot: [open it](https://claude.ai/code/{sid})\n\n"
            "If it doesn't answer, open it and send:\n```\nresume\n```")


def group_task(ev):
    """The task for /groupphoto, /groupdesc and /groupupdate: what the group is, and its recent chat, as data."""
    chat, group = str(ev["chat_id"]), " ".join(str(ev.get("group") or ev["chat_id"]).split())[:200]
    ctx = ev.get("context") or []
    ctx = "\n".join("- " + str(c) for c in ([ctx] if isinstance(ctx, str) else ctx)) or "(no recent messages)"
    kinds = {"groupphoto": ["GROUP PHOTO TASK"], "groupdesc": ["GROUP DESCRIPTION TASK"],
             "groupupdate": ["GROUP PHOTO TASK", "GROUP DESCRIPTION TASK"]}[ev["command"]]
    return "\n\n".join(f"{k} {chat}\ngroup: {group}\nrecent chat:\n{ctx}" for k in kinds)


# ---------------------------------------------------------------- the ANSWER block

def answer(R, items, send_text=None):
    """next_events' output: the new events per chat, with each chat's recent conversation. None when the batch needs
    nothing. items: (raw_line, event_dict) pairs."""
    return R.router.render(R.router.gather(items, send_text))


def _said(ev):
    """An event in its chat's history: who, and what."""
    return ev.get("from") or "?", ev.get("text") or ev.get("caption") or "[" + (ev.get("file_name") or "attachment") + "]"


def not_delivered(R, evs):
    """These events didn't reach the agent and come again: until then they aren't part of their chats' history."""
    for ev in evs:
        if "chat_id" in ev and not ev.get("command") and not ev.get("maybe_for_you"): R.history.take_back(key_of(ev), *_said(ev))


def gather(R, items, send_text=None, chats=None):
    """The events per chat: key -> {"title", "history", "lines"}, in order of first event. chats: an earlier batch the
    agent hasn't seen yet; these events join it (its /new and its history count as if it were one batch)."""
    sid = R.router.agent_id()
    if not sid: raise NotSetUp("router_setup has not been called")
    chats = {k: dict(c, lines=list(c["lines"])) for k, c in (chats or {}).items()}

    def chat(key, title):
        if key not in chats:
            if not R.state.route(key): R.state.set_route(key, sid, title)
            chats[key] = {"title": title, "history": R.history.recent(key) if R.history.KEPT else [], "lines": []}
        return chats[key]

    for item in items:
        if isinstance(item, str): continue
        raw, ev = item
        if not isinstance(ev, dict) or any(k in ev for k in QUIET) or "group_migrated" in ev: continue
        if "group_added" in ev:
            key = str(ev["group_added"])
            if not R.state.route(key): R.state.set_route(key, sid, str(ev.get("group") or key))
            continue
        if "group_removed" in ev:
            R.state.drop_chat_routes(ev["group_removed"]); R.history.forget_chat(ev["group_removed"])
            for k in [k for k in chats if state.chat_of(k) == str(ev["group_removed"])]: chats.pop(k)
            continue
        if "chat_id" not in ev: continue
        key = key_of(ev)
        cmd = ev.get("command")
        if cmd == "new":
            R.history.forget(key); chats.pop(key, None)
            chat(key, title_of(ev, key))["lines"].append(
                f"NEW {key}: the person started this chat over. Forget the earlier conversation in it, and send nothing for this line.")
            continue
        if cmd == "status":
            if send_text:
                try: send_text(key, R.router.status_text())
                except Exception: pass
            continue
        if cmd == "stop":
            chat(key, title_of(ev, key))["lines"].append(
                f"STOP {key}: the person sent /stop. Drop the task you were doing for this chat, and send nothing for it. "
                "Their next message is a new request: answer it as usual.")
            continue
        if cmd in ("groupphoto", "groupdesc", "groupupdate"):
            key = str(ev["chat_id"])
            chat(key, title_of(ev, key))["lines"].append(group_task(ev)); continue
        if cmd: continue
        c = chat(key, title_of(ev, key))
        c["lines"].append("EVENT " + raw)
        if not ev.get("maybe_for_you"):
            R.history.remember(key, *_said(ev))
    return {k: c for k, c in chats.items() if c["lines"]}


def render(R, chats):
    """gather's chats as the ANSWER block, or None when there are none."""
    if not chats: return None
    out = ["ANSWER"]
    owner = R.state.owner_chat()
    for k, c in chats.items():
        mark = " OWNER" if owner and state.chat_of(k) == owner else ""   # the person the session works for
        out.append(f"CHAT {k} {json.dumps(c['title'], ensure_ascii=False)}{mark}")
        if c["history"]: out.append("HISTORY " + json.dumps(c["history"], ensure_ascii=False))
        out += c["lines"]
    return "\n".join(out)


def remember_reply(R, target, text):
    """A reply joins its chat's history (Claude, Duet, ChatGPT, Grok Bot, Grok Build and Antigravity; Muse keeps its own)."""
    if not R.router.agent_id(): return
    try: R.history.remember(R.state.resolve(str(target)), "you", text)
    except (ValueError, OSError): pass


def check_target(R, target):
    """The session may only answer chats that reached it. A group that became a supergroup is answered at its new id
    (the session may still know the old one)."""
    if not state.valid_key(target): raise MalformedChat(f"not a chat target: {target!r}. Nothing was sent.")
    target = R.state.resolve(target)
    chats = {state.chat_of(k) for k in R.state.routes()}
    if state.chat_of(target) not in chats:
        raise ValueError(f"chat {state.chat_of(target)} hasn't written to this bot. Nothing was sent.")
    return target
