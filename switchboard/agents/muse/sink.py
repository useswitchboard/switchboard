#!/usr/bin/env python3
"""Muse's event sink: each bot adds this module to its R (switchboard/agents/muse/__init__.py). It writes each event to the bot's
lane, a spool queue that a Muse hook watches (spool.py), because nothing outside a Muse can wake it directly. The
hook's worker answers on Telegram itself and ends silently, so nothing is posted in the user's Muse chats.

Handled here, with no agent: system events (owner_claimed, group_added, group_migrated, pairing_request); the bot
leaving a chat (its history and waiting events are forgotten); /status; /new (the chat's history is cleared, so
the next worker starts fresh); /stop (the chat's waiting events are dropped; switchboard/apps/telegram/handler.py drops late replies).
Everything else goes to the lane as {"event": ...}. An edited message carries "edited": true.
"""
import sys

from switchboard.agents.muse import spool
from switchboard.apps import events
from switchboard.storage import state

SYSTEM = ("owner_claimed", "group_added", "group_removed", "group_migrated", "pairing_request")


def _log(R, *a):
    print("[muse]", *(R.config.redact(x) for x in a), file=sys.stderr, flush=True)


def _access(R):
    try: return R.state.read_json("access.json", {})
    except state.StateError: return {}


def reply_target(event):
    th = event.get("thread_id")
    return f"{event['chat_id']}:{th}" if th else str(event["chat_id"])


def status_text(R, event):
    acc = R.muse_sink._access(); chat = str(event["chat_id"])
    if chat == R.state.owner_chat(acc):
        groups = [g.get("title") or k for k, g in sorted(acc.get("groups", {}).items())]
        return ("**Status**\n\nMy Muse answers every chat itself, in the background: nothing shows up in your Muse app."
                + ("\n\nGroups: " + ", ".join(groups) if groups else ""))
    return "**Status**\n\nMy Muse answers this chat. Replies usually take under a minute."


def handled_here(R, d):
    """True when the event needs no agent (and has been handled)."""
    if "group_removed" in d:
        chat = str(d["group_removed"])
        try: R.state.forget_chat(chat)
        except Exception as e: R.muse_sink._log(f"forgetting {chat} failed: {e}")
        R.spool.drop_chat(chat); R.spool.forget_history(chat)
        return True
    if any(k in d for k in SYSTEM): return True
    cmd = d.get("command")
    if cmd == "status" and "chat_id" in d:
        try: R.messenger.send(reply_target(d), R.muse_sink.status_text(d), claim_pending=False)
        except Exception as e: R.muse_sink._log(f"/status failed: {R.config.describe(e)}")
        return True
    if cmd == "new" and "chat_id" in d:   # the relay says "Starting this chat over"
        R.spool.drop_chat(d["chat_id"]); R.spool.forget_history(d["chat_id"]); return True
    if cmd == "stop" and "chat_id" in d:  # the relay says "Stopped" and drops late replies
        R.spool.drop_chat(d["chat_id"]); return True
    return False


def deliver(R, d, u):
    if not isinstance(d, dict): return
    if R.muse_sink.handled_here(d): return True   # answered here (switchboard/events.emit passes it on)
    if "chat_id" not in d: return
    if isinstance(u, dict) and "edited_message" in u and "message" not in u: d["edited"] = True
    try: R.spool.put(spool.lane_of(d["chat_id"]), {"event": d})
    except OSError as e: raise events.DeliveryError(f"spool write failed: {e}")

