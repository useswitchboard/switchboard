#!/usr/bin/env python3
"""Muse's poller: the single getUpdates consumer for the bot. It writes each event to a spool queue that a Muse hook
watches (run/spool.py), because nothing outside a Muse can wake it directly.

    python3 -I platforms/muse/run/poller.py        (run/start.sh runs it under run/supervise.sh)

The token never enters the environment: the relay gets a surrogate for the Muse connection custom.telegram-bot
(RELAY_TOKEN_CREDENTIAL), which Muse's gateway swaps for the real token on requests to api.telegram.org.

Where an event goes:
- system events (owner_claimed, group_added, pairing_request, group_migrated) need nothing. group_removed forgets
  the chat and, when it had a side chat, queues a FORGET for the main chat (it removes the hook, archives the chat).
- /status is answered here, from routes.json.
- the owner's DM goes to the main queue ("switchboard"): the main chat answers it itself.
- a chat with a side chat (routes.json) goes to its own queue (sb-<chat>), which wakes that side chat.
  /new there goes to the main queue instead: the main chat gives the chat a fresh side chat. Until it has, the chat's
  messages wait in hold-<chat> (see run/spool.py), so the old side chat doesn't answer them.
- any other chat goes to the main queue as a HANDOFF: the main chat creates its side chat and hook.

Each record is {"event": ..., "route": {"kind": "owner_dm" | "chat" | "handoff" | "new" | "forget", ...}}.
Exit codes: 2 = no token, 3 = another poller holds the lock (run/supervise.sh stops on both).
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
os.environ.setdefault("RELAY_PLATFORM", "muse")
if not os.environ.get("TELEGRAM_BOT_TOKEN"): os.environ.setdefault("RELAY_TOKEN_CREDENTIAL", "custom.telegram-bot")
sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
import spool  # noqa: E402
from relay import config, events, poller, state, telegram  # noqa: E402

SYSTEM = ("owner_claimed", "group_added", "group_removed", "group_migrated", "pairing_request")


def _log(*a):
    print("[muse]", *(config.redact(x) for x in a), file=sys.stderr, flush=True)


def _access():
    try: return state.read_json("access.json", {})
    except state.StateError: return {}


def reply_target(event):
    th = event.get("thread_id")
    return f"{event['chat_id']}:{th}" if th else str(event["chat_id"])


def chat_name(event, acc=None):
    """The side chat's name: "Telegram: <group title>", or "Telegram: <sender>" for a DM."""
    acc = _access() if acc is None else acc
    chat = str(event.get("chat_id"))
    title = event.get("group") or (acc.get("groups", {}).get(chat) or {}).get("title") or event.get("from") or chat
    return f"Telegram: {title}"[:120]


def route_for(event):
    """(queue, route) for one event."""
    acc = _access(); chat = str(event.get("chat_id"))
    if "group" not in event and chat == str(acc.get("owner") or "") and not chat.startswith("-"):
        return spool.MAIN, {"kind": "owner_dm"}
    cur = state.route(chat)
    if cur and cur["id"] not in ("", "none"):
        if spool.renewing(chat):   # after /new: held until the new side chat exists (route set moves them there)
            return spool.hold_id(chat), {"kind": "chat", "key": chat}
        if os.path.exists(spool.base("renewing", chat)):   # a /new the main chat never finished: stop holding
            spool.move(spool.hold_id(chat), spool.hook_id(chat), chat); spool.clear_renewing(chat)
        if event.get("command") == "new":
            return spool.MAIN, {"kind": "new", "key": chat, "old_chat": cur["id"], "name": cur["name"] or chat_name(event, acc),
                                "hook": spool.hook_id(chat), "notify": reply_target(event)}
        return spool.hook_id(chat), {"kind": "chat", "key": chat}
    return spool.MAIN, {"kind": "handoff", "key": chat, "name": chat_name(event, acc), "hook": spool.hook_id(chat),
                        "notify": reply_target(event)}


def status_text(event):
    acc = _access(); chat = str(event["chat_id"]); routes = state.routes()
    if chat == str(acc.get("owner") or ""):
        if not routes: return "**Chats**\n\nNo other chats yet. My DM with you is my main chat."
        return "**Chats**\n\nMy DM with you is my main chat.\n\n" + "\n".join(f"- `{k}` → {e['name'] or e['id']}" for k, e in sorted(routes.items()))
    e = routes.get(chat)
    if not e: return "**Status**\n\nNo side chat answers this chat yet. Mention me to set one up."
    return f"**Status**\n\nThis chat has its own side chat in my Muse: **{e['name'] or e['id']}**."


def handled_here(d):
    """True when the event needs no agent (and has been handled)."""
    if "group_removed" in d:
        chat = str(d["group_removed"]); cur = state.route(chat)
        try: state.forget_chat(chat)
        except Exception as e: _log(f"forgetting {chat} failed: {e}")
        spool.drop(spool.hold_id(chat)); spool.clear_renewing(chat)
        if cur and cur["id"] not in ("", "none"):
            spool.put(spool.MAIN, {"event": d, "route": {"kind": "forget", "key": chat, "old_chat": cur["id"],
                                                         "name": cur["name"], "hook": spool.hook_id(chat)}})
        return True
    if any(k in d for k in SYSTEM): return True
    if d.get("command") == "status" and "chat_id" in d:
        try: telegram.send(reply_target(d), status_text(d), claim_pending=False)
        except Exception as e: _log(f"/status failed: {poller.describe(e)}")
        return True
    return False


def setup_notice(event, route):
    """A chat that's getting its side chat: say so once, so the wait for the first reply isn't silent."""
    if route["kind"] != "handoff" or event.get("command") or event.get("maybe_for_you") or "text" not in event: return
    chat = str(event["chat_id"])
    if state.setup_notice(chat): return
    try:
        telegram.progress(reply_target(event), "⚙️ Setting up a chat for this conversation… ⏳ The first reply can take a minute.", prefix="")
        state.set_setup_notice(chat, {"stage": "announced"})
    except Exception as e: _log(f"setup notice failed: {poller.describe(e)}")


def deliver(d, u):
    if not isinstance(d, dict): return
    if handled_here(d): return True   # answered here (relay/events.emit passes it on)
    queue, route = route_for(d)
    if queue.startswith("hold-") and d.get("command") == "new": return True   # a second /new while the first is under way
    if route["kind"] == "new": spool.set_renewing(route["key"])
    setup_notice(d, route)
    try: spool.put(queue, {"event": d, "route": route})
    except OSError as e: raise events.DeliveryError(f"spool write failed: {e}")


def main():
    if not config.TOKEN:
        why = config.CREDENTIAL_ERROR or "TELEGRAM_BOT_TOKEN is not set"
        print(f"no bot token: {why}", file=sys.stderr); sys.exit(2)
    if not poller.acquire_lock():
        print("another poller holds poll.lock in this state dir; not starting", file=sys.stderr); sys.exit(3)
    events.set_emit(deliver)
    poller.run()


if __name__ == "__main__":
    main()
