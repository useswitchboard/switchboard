#!/usr/bin/env python3
"""GrokBot's poller: the single getUpdates consumer for the bot, and the code that keeps its routing state.

    RELAY_WEBHOOK_URL=<router URL> RELAY_WEBHOOK_SECRET=<key> python3 -I platforms/grokbot/run/poller.py

Each event is POSTed as {"event": ..., "update": ..., "route": ...} with "Authorization: Bearer <key>".

Handled here, in code, so no routine run is spent on them:
- system events: owner_claimed, group_added and pairing_request need nothing; group_removed forgets the chat
  (routes.json, direct_routes.json, direct_names.json, direct_setup.json and direct/<chat_id>.secret); group_migrated
  (a basic group became a supergroup with a new chat id) needs nothing either, because the relay already moved those
  files to the new id, so the chat keeps its Bot and its direct route. None are posted.
- /status: answered from routes.json (the owner's DM lists every chat; a group, its own Bot).
- group setup notices: while a group has no direct route, its first message gets one "⚙️ Setting up…" line and
  the next one "⏳ Still setting up…" (direct_setup.json remembers which), then nothing.
- "route" in the router's body: what the router routine does with the event, worked out in code. For the owner's
  DM it is {"kind": "owner_dm"}. For any other chat it is {"kind": "handoff", ...} with the Bot name, the known
  Bot, the direct-route state and a ready HANDOFF block for the parent Bot (see route_for()).
- group photo and description commands get a "brief" field: the exact task for the chat Bot.

Direct routes: a group listed in <state dir>/direct_routes.json is posted to that chat Bot's own webhook instead,
with the bearer secret from <state dir>/direct/<chat_id>.secret. <state dir>/direct_names.json remembers the bot
tag that route was set up for; a group event goes back to the router only when that tag was added, removed, or
renamed. Renaming the Telegram group itself is not a tag change, and a failed title lookup is not either. Events
with no "group" (DMs, commands) always stay on the router. The files are read on every delivery, so a new route
applies without restarting. A direct webhook is retried 3 times (a 4xx stops immediately); if it still fails, that
one event is posted to the router instead of blocking every later update. The offset advances only after a
delivery, including that router fallback. The router webhook itself is retried 3 times and then raised.

Exit codes: 2 = missing configuration, 3 = another poller holds the lock (run/supervise.sh stops on both).
"""
import json, os, sys, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)
from relay import events, poller, prompts, state, telegram  # noqa: E402
from relay.config import CTX  # noqa: E402

WEBHOOK = os.environ.get("RELAY_WEBHOOK_URL", "")
SECRET = os.environ.get("RELAY_WEBHOOK_SECRET", "")
# The router owns owner claim, group membership and pairing. Never send these to a chat Bot.
SYSTEM = ("owner_claimed", "group_added", "group_removed", "group_migrated", "pairing_request")
TASKS = {"groupphoto": ["grokbot/group_photo_task"], "groupdesc": ["grokbot/group_desc_task"],
         "groupupdate": ["grokbot/group_photo_task", "grokbot/group_desc_task"]}
CLI = os.path.join(ROOT, "platforms", "grokbot", "run", "cli.py")


def _explicit_tag(name):
    """A bot tag, or None when the name is missing, only 'Telegram: <group title>', or Telegram's default 'Admin' label."""
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not name or name.startswith("Telegram:") or name.lower() in ("admin", "administrator"):
        return None
    return name


def title_changed(event, saved):
    """True when the bot's tag was added, removed, or renamed.

    Renaming the group does not count: an untagged route stays put, because the route key is
    the chat id. A missing bot_title key means the lookup failed or this event doesn't carry
    one, so it is not treated as 'tag removed'. bot_title "" means the lookup succeeded and
    there is no tag.
    """
    if not isinstance(event, dict) or "group" not in event or "bot_title" not in event or not saved:
        return False
    event_tag = _explicit_tag(event.get("bot_title"))
    saved_tag = _explicit_tag(saved)
    if event_tag is None and saved_tag is None:
        return False
    if event_tag and saved_tag:
        return event_tag != saved_tag
    return True


def target(event):
    """(url, secret) for this event. Misses, bad files, empty secrets, and tag changes use the router.

    Events with no "group" (the owner's DM, and anything else that isn't a group message) always
    use the router, even if direct_routes.json lists that chat. A tag change is a miss on purpose.
    """
    if not isinstance(event, dict) or any(name in event for name in SYSTEM) or "group" not in event:
        return WEBHOOK, SECRET
    key = str(event.get("chat_id", ""))
    if not state.valid_chat(key):
        return WEBHOOK, SECRET
    url, secret = state.direct_route(key)
    if not url:
        return WEBHOOK, SECRET
    saved = state.direct_name(key)
    if title_changed(event, saved):
        return WEBHOOK, SECRET
    tag = _explicit_tag(event.get("bot_title")) if "bot_title" in event else None
    if tag and not saved:
        state.latch_direct_name(key, tag)
    return url, secret


# ---------------------------------------------------------------- the router's "route", in code

def _access():
    try: return state.read_json("access.json", {})
    except state.StateError: return {}


def _group_name(event, acc):
    chat = str(event.get("chat_id"))
    return event.get("group") or (acc.get("groups", {}).get(chat) or {}).get("title") or event.get("from") or chat


def bot_name_for(event, current, group):
    """The chat Bot's name: the bot's tag in the group, else the Bot the chat already uses, else "Telegram: <group>".
    A failed title lookup (no bot_title) keeps the current Bot; so does a group rename while untagged."""
    if "bot_title" in event:
        tag = _explicit_tag(event.get("bot_title"))
        if tag: return tag
        if current and not _explicit_tag(current): return current
        return f"Telegram: {group}"
    return current or f"Telegram: {group}"


def reply_target(event):
    th = event.get("thread_id")
    return f"{event['chat_id']}:{th}" if th else str(event["chat_id"])


def route_for(event):
    """What the router routine does with this event. The routine only creates or finds Bots and wakes the parent."""
    acc = _access(); chat = str(event.get("chat_id"))
    if "group" not in event and chat == str(acc.get("owner") or "") and not chat.startswith("-"):
        return {"kind": "owner_dm"}
    group = _group_name(event, acc)
    cur = state.route(chat)
    name = bot_name_for(event, cur["name"] if cur else None, group)
    url, _ = state.direct_route(chat)
    saved = state.direct_name(chat)
    renamed = bool(url) and title_changed(event, saved)
    old = saved if renamed else (cur["name"] if cur and cur["name"] and cur["name"] != name else None)
    direct = "replace" if renamed else ("present" if url else "missing")
    cmd = event.get("command")
    new_bot = cmd == "new" and not _explicit_tag(name)   # /new on a "Telegram: <group>" Bot: a fresh Bot
    if new_bot: direct = "replace"
    last = {"stop": "STOP"}.get(cmd) or ("SETUP" if new_bot else f"NEW {chat}" if cmd == "new" else "EVENT " + json.dumps(event, ensure_ascii=False))
    known = cur if cur and cur["name"] == name and cur["id"] != "none" and not new_bot else None
    register = (f'python3 -I {CLI} direct set {chat} <WEBHOOK_URL> {json.dumps(name, ensure_ascii=False)} --notify {reply_target(event)}'
                + (f" --old-name {json.dumps(old, ensure_ascii=False)}" if old else ""))
    lines = ["HANDOFF", f"chat_id: {chat}", f"group: {group}", f"bot_name: {name}", "bot_id: <BOT_ID>", f"direct: {direct}",
             f"notify: {reply_target(event)}"]
    if old: lines.append(f"old_name: {old}")
    if direct != "present": lines.append(f"register: {register}")
    lines.append(last)
    return {"kind": "handoff", "key": chat, "group": group, "bot_name": name, "known_bot": known,
            "new_bot": new_bot, "direct": direct, "old_name": old, "notify": reply_target(event), "handoff": "\n".join(lines)}


# ---------------------------------------------------------------- handled here

def status_text(event):
    acc = _access(); chat = str(event["chat_id"]); routes = state.routes()
    try: direct = state.read_json(state.DIRECT_ROUTES, {})
    except state.StateError: direct = {}
    if chat == str(acc.get("owner") or ""):
        if not routes: return "**Chats**\n\nNo group or chat Bots yet. My DM with you is me."
        lines = [f"- `{k}` → {e['name'] or e['id']}" + (" ⚡ direct" if k in direct else "") for k, e in sorted(routes.items())]
        return "**Chats**\n\nMy DM with you is me.\n\n" + "\n".join(lines)
    e = routes.get(chat)
    if not e: return "**Status**\n\nNo Bot answers this chat yet. Mention me to set one up."
    return f"**Status**\n\nThis chat is answered by **{e['name'] or e['id']}**" + (" over a direct connection." if chat in direct else " through my router.")


def setup_notice(event, route):
    """One setup line, then one 'queued' line, while a group has no direct route."""
    if route["kind"] != "handoff" or route["direct"] == "present" or "group" not in event: return
    if event.get("command") or event.get("maybe_for_you") or "text" not in event: return
    chat, bot = str(event["chat_id"]), route["bot_name"]
    raw = state.setup_notice(chat)
    stage, noticed = (raw.get("stage"), raw.get("bot")) if isinstance(raw, dict) else (raw, bot)
    if noticed != bot: stage = None   # a different Bot (the tag changed): a new setup, announced again
    if stage == "queued": return
    if stage == "announced":
        text, nxt = "⚙️ Still setting up… ⏳ Your message is queued.", "queued"
    else:
        text = f"⚙️ Setting up this group: connecting it to my bot \"{bot}\"… ⏳ First replies can take a minute until the direct connection is ready."
        nxt = "announced"
    try: telegram.send(reply_target(event), text, claim_pending=False); state.set_setup_notice(chat, {"stage": nxt, "bot": bot})
    except Exception as e: print(f"[poller] setup notice failed: {poller.describe(e)}", file=sys.stderr, flush=True)


def dm_notice(event, route):
    """A DM (not the owner's) whose chat Bot doesn't exist yet: say one is on the way. It's a progress message,
    so the chat Bot's first reply removes it."""
    if route["kind"] != "handoff" or route["known_bot"] or "group" in event: return
    if event.get("command") or event.get("maybe_for_you") or "text" not in event: return
    try: telegram.progress(reply_target(event), "⚙️ Starting a new session for this chat… ⏳ It'll take a few moments.", prefix="")
    except Exception as e: print(f"[poller] new-Bot notice failed: {poller.describe(e)}", file=sys.stderr, flush=True)


def handled_here(d):
    """True when the event needs no routine run (and has been handled)."""
    if "group_removed" in d:
        try: state.forget_chat(d["group_removed"])
        except Exception as e: print(f"[poller] forgetting {d['group_removed']} failed: {e}", file=sys.stderr, flush=True)
        return True
    if any(k in d for k in SYSTEM): return True
    if d.get("command") == "status" and "chat_id" in d:
        try: telegram.send(reply_target(d), status_text(d), claim_pending=False)
        except Exception as e: print(f"[poller] /status failed: {poller.describe(e)}", file=sys.stderr, flush=True)
        return True
    return False


# ---------------------------------------------------------------- delivery

def _post(url, secret, body):
    """POST body to url. A 4xx is not retried. Raises DeliveryError when every attempt fails."""
    hdr = {"Content-Type": "application/json"}
    if secret: hdr["Authorization"] = "Bearer " + secret
    last = None
    for attempt in range(3):
        code = None
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, hdr), timeout=30, context=CTX) as r:
                if r.status < 300: return
                last = f"HTTP {r.status}"
                code = r.status
        except urllib.error.HTTPError as e:
            last = str(e)
            code = e.code
        except Exception as e:
            last = str(e)
        if code is not None and 400 <= code < 500:
            break
        time.sleep(2 * (attempt + 1))
    raise events.DeliveryError(last)


def _to_router(d, u):
    route = route_for(d)
    setup_notice(d, route)
    dm_notice(d, route)
    _post(WEBHOOK, SECRET, json.dumps({"event": d, "update": u, "route": route}).encode())


def deliver(d, u):
    if isinstance(d, dict) and handled_here(d): return True   # answered here (relay/events.emit passes it on)
    if isinstance(d, dict) and d.get("command") in TASKS:
        d = dict(d, brief="\n\n".join(prompts.render(n, CHAT_ID=str(d["chat_id"])) for n in TASKS[d["command"]]))
    url, secret = target(d)
    if url == WEBHOOK:
        return _to_router(d, u)
    try:
        _post(url, secret, json.dumps({"event": d, "update": u}).encode())
    except events.DeliveryError:
        _to_router(d, u)


def main():
    if not os.environ.get("TELEGRAM_BOT_TOKEN"):
        print("KeyError: 'TELEGRAM_BOT_TOKEN' is not set", file=sys.stderr); sys.exit(2)
    if not WEBHOOK:
        print("RELAY_WEBHOOK_URL is not set", file=sys.stderr); sys.exit(2)
    if not poller.acquire_lock():
        print("another poller holds poll.lock in this state dir; not starting", file=sys.stderr); sys.exit(3)
    events.set_emit(deliver)
    poller.run()


if __name__ == "__main__":
    main()
