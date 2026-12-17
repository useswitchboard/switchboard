#!/usr/bin/env python3
"""GrokBot's event sink. Each bot adds this module to its R (switchboard/agents/grokbot/__init__.py), which sets the routine's
webhook and signs each POST.

One bot is one agent: the Bot the owner set Switchboard up in answers every chat of the bot (its DM, every group and
every topic) through its one webhook routine. Each event is POSTed as {"bot": "@<bot>", "answer": "<ANSWER block>"}:
the same block a Claude session gets from next_events (switchboard/connector/router.py answer()), with the chat's key, OWNER on the
owner's DM, the chat's recent conversation (HISTORY) and the new event. A routine run starts fresh every time, so
HISTORY is its memory of the chat; its replies join it (router.remember_reply).

Handled here, in code, so no routine run is spent on them: owner_claimed, pairing_request, group_added (the chat is
recorded), group_removed (its routes and history are forgotten), group_migrated (the relay already moved them),
/status, and /new and /stop (the chat's history is cleared; the relay drops what a run still sends after /stop).
The webhook is retried 3 times and then raised, so Telegram sends the update again.
"""
import json, sys, time, urllib.error, urllib.request

from switchboard.apps import events
from switchboard.connector import router
from switchboard.config import CTX, TIME_SCALE

STATUS = ("**Status**\n\nOne Grok Bot answers every chat with this bot: the Bot Switchboard was set up in, "
          "in the Grok Bot app.")
WORK = ("EVENT ", "GROUP PHOTO TASK ", "GROUP DESCRIPTION TASK ")   # lines a routine run is woken for


def bot():
    """"@<bot>": switchboard/agents/grokbot/__init__.py sets it, so the routine's calls name this bot."""
    raise NotImplementedError("set by switchboard/agents/grokbot/__init__.py")


def auth_header(secret, body):
    """The Authorization value for a routine webhook: switchboard/agents/grokbot/__init__.py sets it (a signed header)."""
    raise NotImplementedError("set by switchboard/agents/grokbot/__init__.py")


def _post(R, url, secret, body):
    """POST body to url. A 4xx is not retried. Raises DeliveryError when every attempt fails."""
    hdr = {"Content-Type": "application/json"}
    if secret: hdr["Authorization"] = R.grok_sink.auth_header(secret, body)
    last = None
    for attempt in range(3):
        code = None
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, hdr), timeout=30, context=CTX) as r:
                if r.status < 300: return
                last, code = f"HTTP {r.status}", r.status
        except urllib.error.HTTPError as e:
            last, code = str(e), e.code
        except Exception as e:
            last = str(e)
        if code is not None and 400 <= code < 500: break
        time.sleep(2 * (attempt + 1) * TIME_SCALE)
    raise events.DeliveryError(last)


def deliver(R, d, u):
    """The relay's event sink. True when the event was answered here (/status)."""
    if not isinstance(d, dict): return None
    if d.get("command") == "status" and "chat_id" in d:
        try: R.messenger.send(router.key_of(d), STATUS, claim_pending=False)
        except Exception as e: print(f"[sink] /status failed: {R.config.describe(e)}", file=sys.stderr, flush=True)
        return True
    block = R.router.answer([(json.dumps(d, ensure_ascii=False), d)])
    if block and any(ln.startswith(WORK) for ln in block.splitlines()):
        R.grok_sink._post(R.grok_sink.WEBHOOK, R.grok_sink.SECRET, json.dumps({"bot": R.grok_sink.bot(), "answer": block}, ensure_ascii=False).encode())
    return None


def per_bot(R):
    """The routine's URL and key, for this bot: set by switchboard/agents/grokbot/__init__.py."""
    return {"WEBHOOK": None, "SECRET": None}
