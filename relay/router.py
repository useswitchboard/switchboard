"""The Claude router's decisions, made in code.

The router session only runs the tool calls this module prints: send_message, create_session,
interrupt_session, archive_session, get_session (claude-code-remote) and route_set, route_replace,
worker_lost, size_check (telegram-relay). It never reads message text, never fills in a prompt template,
and never edits routes.json. Worker messages go back through forward_worker_message (relay/server.py),
which parses them here.

Inputs are the raw inbox.jsonl lines (one JSON event each) plus the one marker the cloud's next_events adds:
SIZECHECK_DUE.
"""
import json, os, re, time

from relay import config, prompts, state
from relay.messenger import NAME as MESSENGER_NAME

SIZE_LIMIT = int(os.environ.get("RELAY_SIZECHECK_TOKENS", "150000"))
WORKER_MODEL = os.environ.get("RELAY_WORKER_MODEL", "opus").strip() or "opus"
TAG = "telegram"
REPLY_TOOL = "mcp__claude-code-remote__send_message"
IMAGE_TOOL = "mcp__telegram-relay__fetch_image"
FILE_TOOL = "mcp__telegram-relay__fetch_file"
QUIET = ("owner_claimed", "pairing_request")   # the relay already handled these
# A chat that gets its worker before anyone writes there (the owner's DM at setup, a group when the bot joins it), so
# the first message reaches a worker at once instead of waiting for "Starting a new session…"
AHEAD = ("No message yet: this session was opened ahead of time for this chat, so the first message reaches you at "
         "once. Don't send anything now; end your turn and wait for it.")
NEW_ID = "<new session id>"
STARTING = "⚙️ Starting a new session for this chat… ⏳ It'll take a few moments."


class NotSetUp(RuntimeError):
    """router.json has no session id yet: the router must call router_setup first."""


# ---------------------------------------------------------------- router.json

def config_():
    return state.read_json(state.ROUTER, {})


def solo():
    """The router answers every chat itself (Claude Duet, which can't create sessions)."""
    return bool(config_().get("solo"))


def _sid(v, what="session id"):
    v = str(v or "").strip()
    if not v or re.search(r"\s", v): raise ValueError(f"not a {what}: {v!r}")
    return v


def setup(session_id, solo=False):
    """Record this router's session id. After a handoff (a different id than before), returns the
    send_message actions that tell every worker its new router.
    solo: the router answers every chat itself, with no worker sessions (Claude Duet: see answer())."""
    sid = _sid(session_id)
    with state.editing(state.ROUTER) as r:
        previous = r.get("session_id")
        was_solo = bool(r.get("solo"))
        r["session_id"] = sid
        if solo: r["solo"] = True; r.pop("brief_at", None)
        else: r.pop("solo", None)
    if solo:   # every chat is answered here: each route points at the router itself
        for k in list(state.routes()): state.set_route(k, sid, state.route(k)["name"])
        return []
    if was_solo:   # back from solo: those routes point at no worker, so each chat's next message starts one
        for k in list(state.routes()): state.drop_route(k)
        return []
    if not previous or previous == sid: return []
    note = f"ROUTER {sid}\nYour router session changed. From now on, send every REPLY and PROGRESS message to {sid}."
    return [send(wid, note) for wid in dict.fromkeys(e["id"] for e in state.routes().values())]


# ---------------------------------------------------------------- actions

def action(tool, args=None, text=None, then=(), key=None, note=None, on_fail=None):
    """One tool call for the router. text = (argument name, verbatim text) for a long argument."""
    return {"tool": tool, "args": args or {}, "text": list(text) if text else None, "then": list(then), "key": key,
            "note": note, "on_fail": on_fail}


def send(session_id, message, key=None):
    """send_message to a worker. If the worker is gone (archived, deleted), worker_lost re-creates it with this message."""
    lost = "telegram-relay worker_lost " + json.dumps({"session_id": session_id}) + ' with message: the same text' if key else None
    return action("send_message", {"session_id": session_id}, ("message", message), key=key, on_fail=lost)


def render(actions):
    """The text wait.py prints: numbered calls, each with its exact arguments."""
    if not actions: return "NO ACTIONS"
    out = ["ACTIONS"]
    for i, a in enumerate(actions, 1):
        if a["note"]: out.append(f"{i}. {a['note']}"); prefix = "   "
        else: prefix = f"{i}. "
        out.append(f"{prefix}{a['tool']} {json.dumps(a['args'], ensure_ascii=False)}")
        if a["text"]:
            name, body = a["text"]
            out += [f"   {name}:", "<<<", body, ">>>"]
        out += [f"   then: {t}" for t in a["then"]]
        if a.get("on_fail"): out.append(f"   if it fails: {a['on_fail']}")
    return "\n".join(out)


# ---------------------------------------------------------------- workers

def key_of(ev):
    th = ev.get("thread_id")
    return f"{ev['chat_id']}:{th}" if th else str(ev["chat_id"])


def title_of(ev, key):
    base = ev.get("group") or ev.get("from") or key
    if ":" in key: base += " / " + (ev.get("topic") or "topic " + key.split(":", 1)[1])
    return str(base)


def worker_prompt(key, title):
    cfg = config_()
    if not cfg.get("session_id"): raise NotSetUp("router_setup has not been called")
    from relay import handler   # here, not at the top: handler learns the bot's @username when the relay starts
    me = (f" You are the Telegram bot @{handler.BOT}: you're added to groups and @mentioned by that username."
          if handler.BOT and MESSENGER_NAME == "Telegram" else "")
    return prompts.render("claude/worker", CHAT_ID=state.chat_of(key), KEY=key, TITLE=title, ROUTER_SESSION_ID=cfg["session_id"],
                          BOT_USERNAME_LINE=me)


def create(key, title, first_message):
    """create_session for a new worker whose first message carries its brief and the first event(s)."""
    args = {"title": f"{MESSENGER_NAME}: {title}"[:200], "model": WORKER_MODEL, "tags": [TAG], "extra_allowed_tools": [REPLY_TOOL, IMAGE_TOOL, FILE_TOOL]}
    then = ["telegram-relay route_set " + json.dumps({"key": key, "session_id": NEW_ID, "title": title}, ensure_ascii=False)]
    return action("create_session", args, ("prompt", worker_prompt(key, title) + "\n\n" + first_message), then=then, key=key)


# ---------------------------------------------------------------- planning

def status_text(routes, chat):
    """/status: the owner's DM lists every routed chat; anywhere else, only this chat."""
    owner = state.owner_chat()   # WhatsApp: every agent chat is the owner's, so each lists every session
    mine = {k: e for k, e in routes.items() if str(chat) == owner or config.MESSENGER == "whatsapp" or state.chat_of(k) == str(chat)}
    if not mine: return "**Sessions**\n\nNo sessions yet. Send a message to start one."
    lines = [f"- {e['name'] or k}: [session](https://claude.ai/code/{e['id']})" for k, e in sorted(mine.items())]
    return "**Sessions**\n\n" + "\n".join(lines)


def group_task(ev):
    chat, group = str(ev["chat_id"]), ev.get("group") or str(ev["chat_id"])
    ctx = ev.get("context") or []
    ctx = "\n".join("- " + str(c) for c in ([ctx] if isinstance(ctx, str) else ctx)) or "(no recent messages)"
    names = {"groupphoto": ["claude/group_photo_task"], "groupdesc": ["claude/group_desc_task"],
             "groupupdate": ["claude/group_photo_task", "claude/group_desc_task"]}[ev["command"]]
    return "\n\n".join(prompts.render(n, CHAT_ID=chat, GROUP=group, CONTEXT=ctx) for n in names)


def plan(items, send_text=None, starting=None):
    """items: (raw_line, event_dict) pairs and marker strings. Returns the actions, in order.
    Route removals happen here (in code); new routes are saved by the route_set call each create carries.
    send_text(target, text): how /status answers are sent (the planner answers those itself).
    starting(target): tells a chat its new worker is on the way, once per new worker. Not for smart-mode
    messages (the worker may SKIP them)."""
    actions, creating, announced = [], {}, set()
    routes = state.routes()

    def announce(key):
        if not starting or key in announced: return
        announced.add(key)
        try: starting(key)
        except Exception: pass

    def used_elsewhere(rid):
        return any(e["id"] == rid for e in routes.values())

    def deliver(key, title, line, addressed=True):
        if addressed and key not in routes: announce(key)   # this event creates (or joins) a new worker
        last = actions[-1] if actions else None
        if last and last["key"] == key and last["tool"] in ("send_message", "create_session"):
            last["text"][1] += "\n" + line; return   # same chat as the call before: one message
        if key in creating:
            a = creating[key]; a["text"][1] += "\n" + line; return
        r = routes.get(key)
        a = send(r["id"], line, key) if r else create(key, title, line)
        if not r: creating[key] = a
        actions.append(a)

    for item in items:
        if isinstance(item, str):
            if item == "SIZECHECK_DUE":
                ids = list(dict.fromkeys(e["id"] for e in routes.values()))
                if ids:
                    for sid in ids: actions.append(action("get_session", {"session_id": sid}))
                    actions.append(action("telegram-relay size_check", {"results": "<the results of the get_session calls above, unchanged, in order>"},
                                          note="Then pass those results to size_check and do the ACTIONS it returns:"))
            continue
        raw, ev = item
        if not isinstance(ev, dict): continue
        if any(k in ev for k in QUIET): continue
        if "group_migrated" in ev:
            # The relay already moved the group's routes to its new chat id, so its worker carries on. Only a worker
            # the new id got before the move (Telegram delivered its join first) is left over: archive it.
            for rid in dict.fromkeys(str(x) for x in ev.get("replaced") or []):
                if not used_elsewhere(rid): actions.append(action("archive_session", {"session_id": rid}))
            continue
        if "group_added" in ev:   # the relay already greeted it: open its worker now, quietly
            key = str(ev["group_added"])
            if key not in routes and key not in creating:
                creating[key] = a = create(key, str(ev.get("group") or key), AHEAD); actions.append(a)
            continue
        if "group_removed" in ev:
            gone = state.drop_chat_routes(ev["group_removed"])
            for k in gone: routes.pop(k, None); creating.pop(k, None)
            for rid in dict.fromkeys(e["id"] for e in gone.values()):
                if not used_elsewhere(rid): actions.append(action("archive_session", {"session_id": rid}))
            continue
        if "chat_id" not in ev: continue
        key = key_of(ev)
        cmd = ev.get("command")
        if cmd == "new":
            old = routes.pop(key, None); state.drop_route(key); creating.pop(key, None)
            if old and not used_elsewhere(old["id"]): actions.append(action("archive_session", {"session_id": old["id"]}))
            continue   # the next message starts a fresh worker
        if cmd == "stop":
            r = routes.get(key)
            if r: actions.append(action("interrupt_session", {"session_id": r["id"]}))
            continue
        if cmd == "status":
            if send_text:
                try: send_text(key, status_text(routes, ev["chat_id"]))
                except Exception: pass
            continue
        if cmd in ("groupphoto", "groupdesc", "groupupdate"):
            key = str(ev["chat_id"])
            deliver(key, title_of(ev, key), group_task(ev)); continue
        if cmd: continue
        deliver(key, title_of(ev, key), "EVENT " + raw, addressed=not ev.get("maybe_for_you"))
    return actions


# ---------------------------------------------------------------- solo: the router answers every chat itself

BRIEF_EVERY = int(os.environ.get("RELAY_SOLO_BRIEF_EVERY", "3600"))   # Duet replaces its session every few hours
GUIDED = False   # True where a tool description carries Duet's rules (Switchboard Cloud): ANSWER is then only data
SOLO_STATUS = "**Sessions**\n\nClaude Duet answers every chat with this bot, from one Duet channel."


def brief():
    """The rules for answering, from platforms/duet/prompts/answer.md."""
    from relay import handler
    me = (f" You are the Telegram bot @{handler.BOT}: you're added to groups and @mentioned by that username."
          if handler.BOT and MESSENGER_NAME == "Telegram" else "")
    return prompts.render("duet/answer", BOT_USERNAME_LINE=me)


def answer(items, send_text=None):
    """Solo mode's next_events output: the new events per chat, each chat's recent conversation, and (at most every
    BRIEF_EVERY seconds) the rules for answering. None when the batch needs nothing. Commands are handled here, in
    code, like plan() does for the Claude router."""
    from relay import history
    cfg = config_()
    if not cfg.get("session_id"): raise NotSetUp("router_setup has not been called")
    sid = cfg["session_id"]
    chats = {}   # key -> {"title", "history", "lines"}, in order of first event

    def chat(key, title):
        if key not in chats:
            if not state.route(key): state.set_route(key, sid, title)
            chats[key] = {"title": title, "history": history.recent(key), "lines": []}
        return chats[key]

    for item in items:
        if isinstance(item, str): continue   # SIZECHECK_DUE: Duet keeps its own context
        raw, ev = item
        if not isinstance(ev, dict) or any(k in ev for k in QUIET) or "group_migrated" in ev: continue
        if "group_added" in ev:
            key = str(ev["group_added"])
            if not state.route(key): state.set_route(key, sid, str(ev.get("group") or key))
            continue
        if "group_removed" in ev:
            state.drop_chat_routes(ev["group_removed"]); history.forget_chat(ev["group_removed"])
            for k in [k for k in chats if state.chat_of(k) == str(ev["group_removed"])]: chats.pop(k)
            continue
        if "chat_id" not in ev: continue
        key = key_of(ev)
        cmd = ev.get("command")
        if cmd == "new":
            history.forget(key); chats.pop(key, None); continue
        if cmd == "status":
            if send_text:
                try: send_text(key, SOLO_STATUS)
                except Exception: pass
            continue
        if cmd == "stop":
            chat(key, title_of(ev, key))["lines"].append(
                f"STOP {key}: the person sent /stop. Stop any work for this chat and send nothing more for it.")
            continue
        if cmd in ("groupphoto", "groupdesc", "groupupdate"):
            key = str(ev["chat_id"])
            chat(key, title_of(ev, key))["lines"].append(group_task(ev)); continue
        if cmd: continue
        c = chat(key, title_of(ev, key))
        c["lines"].append("EVENT " + raw)
        if not ev.get("maybe_for_you"):
            history.remember(key, ev.get("from") or "?", ev.get("text") or ev.get("caption") or "[" + (ev.get("file_name") or "attachment") + "]")
    chats = {k: c for k, c in chats.items() if c["lines"]}
    if not chats: return None
    out = ["ANSWER"]
    if GUIDED: pass
    elif time.time() - float(cfg.get("brief_at") or 0) >= BRIEF_EVERY:
        out += [brief(), ""]
        with state.editing(state.ROUTER) as r: r["brief_at"] = int(time.time())
    else:
        out.append("Answer each chat below yourself, by the rules you were given (REPLY <key> through forward_worker_message), "
                   "then call next_events again.")
    owner = state.owner_chat()
    for k, c in chats.items():
        mark = " OWNER" if owner and state.chat_of(k) == owner else ""   # the person Duet works for: answer them directly
        out.append(f"CHAT {k} {json.dumps(c['title'], ensure_ascii=False)}{mark}")
        if c["history"]: out.append("HISTORY " + json.dumps(c["history"], ensure_ascii=False))
        out += c["lines"]
    return "\n".join(out)


def remember_reply(target, text):
    """Solo mode: the bot's reply joins its chat's history."""
    if not solo(): return
    from relay import history
    try: history.remember(state.resolve(str(target)), "you", text)
    except (ValueError, OSError): pass


# ---------------------------------------------------------------- size check

def _find(obj, name):
    """The first value of key `name` anywhere in a nested dict/list."""
    if isinstance(obj, dict):
        if name in obj: return obj[name]
        obj = list(obj.values())
    if isinstance(obj, list):
        for v in obj:
            f = _find(v, name)
            if f is not None: return f
    return None


def summary_prompt(session_id):
    """The note that asks an idle worker over the size limit for its summary."""
    return prompts.render("claude/summary_request", SESSION_ID=session_id)


def size_check(results):
    """get_session results -> SUMMARY requests for idle workers over the context limit."""
    if isinstance(results, str): results = [results]
    ids = {e["id"] for e in state.routes().values()}
    out = []
    for r in results or []:
        if isinstance(r, str):
            try: r = json.loads(r)
            except ValueError: continue
        if not isinstance(r, dict): continue
        sid = r.get("id") or r.get("session_id") or _find(r, "session_id")
        if sid not in ids: continue
        bucket = str(_find(r, "status_bucket") or "").lower()
        busy = bucket in ("working", "blocked") or str(r.get("status", "")).lower() in ("running", "working")
        used = _find(_find(r, "context_usage") or {}, "used_tokens")
        if busy or not isinstance(used, (int, float)) or used <= SIZE_LIMIT: continue
        out.append(send(sid, summary_prompt(sid)))
    return out


def successor(old, summary):
    """A worker answered SUMMARY <old>: start its successor, move the routes, archive the old one."""
    keys = state.keys_for(old)
    if not keys: raise ValueError(f"no route uses {old}")
    key = keys[0]; title = state.route(key)["name"] or key
    body = "You are taking over this chat from an earlier session of yours. Its summary:\n" + summary.strip()
    a = create(key, title, body)
    a["then"] = ["telegram-relay route_replace " + json.dumps({"old": old, "new": NEW_ID}),
                 "archive_session " + json.dumps({"session_id": old})]
    return [a]


# ---------------------------------------------------------------- worker messages

WORKER_KINDS = ("REPLY", "PROGRESS", "CLAIM", "SKIP", "SUMMARY", "GROUPPHOTO", "GROUPDESC")


def worker_lost(session_id, message=None):
    """A worker that can't be messaged any more: drop its routes, and re-create it with the message that failed."""
    sid = _sid(session_id)
    keys = state.keys_for(sid)
    entries = {k: state.route(k) for k in keys}
    for k in keys: state.drop_route(k)
    if not keys or not (message or "").strip(): return []
    key = sorted(keys, key=len)[0]   # the chat-level key when the worker served a group and its topics
    return [create(key, (entries[key] or {}).get("name") or key, message)]


def parse_worker_message(text):
    """(kind, arg, body). Raises ValueError for anything that isn't a worker message."""
    text = (text or "").lstrip("\n")
    head, _, body = text.partition("\n")
    words = head.strip().split(None, 2)
    kind = words[0].upper() if words else ""
    if kind not in WORKER_KINDS:
        raise ValueError("not a worker message: the first line must start with " + ", ".join(WORKER_KINDS) + ". Nothing was sent.")
    if kind == "SKIP": return kind, (words[1] if len(words) > 1 else None), ""   # "SKIP <target>" also ends its typing
    if len(words) < 2: raise ValueError(f"{kind} needs a target on its first line. Nothing was sent.")
    arg = words[1]
    if len(words) > 2: body = words[2] + ("\n" + body if body else "")   # "REPLY 123 Hello" keeps "Hello"
    return kind, arg, body


def split_claim(body):
    """A REPLY whose first line ends with claim=<message_id> also claims that smart-mode message, so the worker
    needs no separate CLAIM message (and the router no extra turn). Returns (message_id or None, body)."""
    m = re.match(r"claim=(\d+)[ \t]*(?:\n|$)", body or "")
    return (m.group(1), body[m.end():]) if m else (None, body)


def check_target(target):
    """Workers may only answer chats that have a route. A group that became a supergroup is answered at its new id
    (its worker still knows the old one)."""
    if not state.valid_key(target): raise ValueError(f"not a chat target: {target!r}. Nothing was sent.")
    target = state.resolve(target)
    chats = {state.chat_of(k) for k in state.routes()}
    if state.chat_of(target) not in chats: raise ValueError(f"chat {state.chat_of(target)} has no route. Nothing was sent.")
    return target
