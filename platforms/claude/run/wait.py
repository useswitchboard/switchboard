#!/usr/bin/env python3
"""Turns the bot's new inbox.jsonl events into the Claude router's tool calls. Used by the cloud's next_events
(cloud/tenant.py), which waits for new lines and then calls collect, items_for and output:
- collect batches a burst: after the first new line it keeps waiting while more arrive, and closes the batch after a
  quiet gap of RELAY_BATCH_SECS (default 4), or RELAY_UNFINISHED_SECS (default 9) when the last message looks
  unfinished, capped at RELAY_BATCH_MAX seconds (default 25);
- next_events adds SIZECHECK_DUE every RELAY_SIZECHECK_EVERY events (default 25);
- output hands it all to relay/router.py, which decides the calls. Events that need nothing (owner_claimed,
  pairing_request, and group_migrated unless it replaced a worker) don't wake the router at all; group_added opens
  the group's worker ahead of its first message. /status
  is answered here, without the router, and a chat whose message starts a new worker gets a "⚙️ Starting a new
  session… ⏳" note right away (its first reply replaces it).
"""
import json, os, re, time

from relay import config, router
from relay.messenger import M as telegram  # (relay.telegram, or relay.whatsapp)

D = config.STATE
INBOX, DONE, SIZECHECK = (os.path.join(D, n) for n in ("inbox.jsonl", "done", "sizecheck"))
UNFINISHED = re.compile(r"(,|:|;|-|\.\.\.|\b(and|or|so|but|also|with|the|a|an|to|of|if|because|that|for|is|are|it|we|im|i)\s*)$", re.I)


def _num(name, default):
    try: return float(os.environ.get(name, default))
    except ValueError: return float(default)


def _int_file(p):
    try: return int(open(p).read().strip() or 0)
    except (OSError, ValueError): return 0


def _lines():
    with open(INBOX, encoding="utf-8") as f: return f.read().splitlines()


def unfinished(line):
    """The last message looks cut off (the sender is probably still typing)."""
    try: t = (json.loads(line).get("text") or "").strip()
    except (ValueError, AttributeError): return False
    return bool(UNFINISHED.search(t))


def collect(done):
    """Wait out a burst, then return all lines after `done`."""
    start = time.time()
    while True:
        lines = _lines()
        gap = _num("RELAY_UNFINISHED_SECS", 9) if lines and unfinished(lines[-1]) else _num("RELAY_BATCH_SECS", 4)
        time.sleep(gap)
        if len(_lines()) == len(lines) or time.time() - start >= _num("RELAY_BATCH_MAX", 25):
            return _lines()[done:]


def items_for(new):
    items = []
    for raw in new:
        try: items.append((raw, json.loads(raw)))
        except ValueError: pass
    return items


def output(items):
    """The text for the router, or None when the batch needs nothing (keep waiting)."""
    send_text = lambda target, text: telegram.send(target, text, claim_pending=False)
    if router.solo(): return router.answer(items, send_text=send_text)   # Claude Duet answers every chat itself
    acts = router.plan(items, send_text=lambda target, text: telegram.send(target, text, claim_pending=False),
                       starting=lambda target: telegram.progress(target, router.STARTING, prefix=""))
    return router.render(acts) if acts else None
