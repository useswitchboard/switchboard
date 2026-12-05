#!/usr/bin/env python3
"""Muse's poller: the single getUpdates consumer for the bot. It writes each event to its chat's lane, a spool queue
that a Muse hook watches (run/spool.py), because nothing outside a Muse can wake it directly. The hook's worker answers
on Telegram itself and ends silently, so nothing is posted in the user's Muse chats.

    python3 -I platforms/muse/run/poller.py        (run/start.sh runs it under run/supervise.sh)

The token never enters the environment: the relay gets a surrogate for the Muse connection custom.telegram-bot
(RELAY_TOKEN_CREDENTIAL), which Muse's gateway swaps for the real token on requests to api.telegram.org.

Handled here, with no agent: system events (owner_claimed, group_added, group_migrated, pairing_request); the bot
leaving a chat (its lane, history and waiting events are forgotten); /status; /new (the chat's history is cleared, so
the next worker starts fresh); /stop (the chat's waiting events are dropped; relay/handler.py drops late replies).
Everything else goes to the chat's lane as {"event": ...}. An edited message carries "edited": true.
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


def status_text(event):
    acc = _access(); chat = str(event["chat_id"])
    if chat == str(acc.get("owner") or ""):
        groups = [g.get("title") or k for k, g in sorted(acc.get("groups", {}).items())]
        return ("**Status**\n\nMy Muse answers every chat itself, in the background: nothing shows up in your Muse app."
                + ("\n\nGroups: " + ", ".join(groups) if groups else ""))
    return "**Status**\n\nMy Muse answers this chat. Replies usually take under a minute."


def handled_here(d):
    """True when the event needs no agent (and has been handled)."""
    if "group_removed" in d:
        chat = str(d["group_removed"])
        try: state.forget_chat(chat)
        except Exception as e: _log(f"forgetting {chat} failed: {e}")
        spool.drop_chat(chat); spool.forget_history(chat); spool.forget_lane(chat)
        return True
    if any(k in d for k in SYSTEM): return True
    cmd = d.get("command")
    if cmd == "status" and "chat_id" in d:
        try: telegram.send(reply_target(d), status_text(d), claim_pending=False)
        except Exception as e: _log(f"/status failed: {poller.describe(e)}")
        return True
    if cmd == "new" and "chat_id" in d:   # the relay says "Starting a fresh session"
        spool.drop_chat(d["chat_id"]); spool.forget_history(d["chat_id"]); return True
    if cmd == "stop" and "chat_id" in d:  # the relay says "Stopped" and drops late replies
        spool.drop_chat(d["chat_id"]); return True
    return False


def deliver(d, u):
    if not isinstance(d, dict): return
    if handled_here(d): return True   # answered here (relay/events.emit passes it on)
    if "chat_id" not in d: return
    if isinstance(u, dict) and "edited_message" in u and "message" not in u: d["edited"] = True
    try: spool.put(spool.lane_of(d["chat_id"]), {"event": d})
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
