#!/usr/bin/env python3
"""Muse's event sink: each bot adds this module to its R (server/agents/muse/__init__.py). It writes each event to the bot's
lane, a spool queue that a Muse hook watches (spool.py), because nothing outside a Muse can wake it directly. The
hook's worker relays them to the bot's Muse chat, which answers on Telegram (prompts/relay.md, prompts/handling.md).

Handled here, with no agent: system events (owner_claimed, group_added, group_migrated, pairing_request); the bot
leaving a chat (its history and waiting events are forgotten); /status; /new (older setups only:
the chat's waiting events and history are dropped).
Everything else goes to the lane as {"event": ...}. An edited message carries "edited": true and "edited_at",
and is left out when its text didn't change (Telegram also sends an edit for a link's preview or a moving location). A stop (/stop or the Stop
button) goes there too, after the messages it is about, with a note that says what it means: a Muse set up before
prompts/handling.md explained it has only that. server/apps/telegram/handler.py drops late replies.
"""
import collections, sys

from server.agents.muse import spool
from server.apps import events
from server.storage import state

STOP_NOTE = ("The person stopped the bot here. They no longer want what they asked before this, and expect no reply to it. "
             "What they write after this is a new request, which may refer to the earlier messages.")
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
    if cmd == "new" and "chat_id" in d:   # older setups only (R.handler.NO_NEW)
        R.spool.drop_chat(d["chat_id"]); R.spool.forget_history(d["chat_id"]); return True
    return False


def deliver(R, d, u):
    if not isinstance(d, dict): return
    if R.muse_sink.handled_here(d): return True   # answered here (server/events.emit passes it on)
    if "chat_id" not in d: return
    if isinstance(u, dict) and "edited_message" in u and "message" not in u:
        m = u["edited_message"]
        if m.get("location"): return "location_update"   # nothing in it for the Muse, and why (server/events.emit says so)
        if R.muse_sink.TEXTS.get((d["chat_id"], d.get("message_id"))) == hash(d.get("text")): return "unchanged_edit"
        d.update(edited=True, edited_at=m.get("edit_date") or m.get("date"))
    if d.get("command") == "stop": d = dict(d, note=STOP_NOTE)
    try: R.spool.put(spool.lane_of(d["chat_id"]), {"event": d})
    except OSError as e: raise events.DeliveryError(f"spool write failed: {e}")
    if d.get("message_id") is not None:   # only now: when it failed, the same edit comes again
        R.muse_sink.TEXTS[(d["chat_id"], d["message_id"])] = hash(d.get("text"))
        while len(R.muse_sink.TEXTS) > 500: R.muse_sink.TEXTS.popitem(last=False)



def per_bot(R):
    """What each of the last messages said, to tell an edit from Telegram's news of the same text."""
    return {"TEXTS": collections.OrderedDict()}
