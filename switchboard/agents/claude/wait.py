#!/usr/bin/env python3
"""Turns the bot's new inbox.jsonl events into the ANSWER block for its one session. Used by the cloud's next_events
(switchboard/bot.py), which waits for new lines and then calls collect, items_for and output:
- collect batches a burst: after the first new line it keeps waiting while more arrive, and closes the batch after a
  quiet gap of RELAY_BATCH_SECS (default 4), or RELAY_UNFINISHED_SECS (default 9) when the last message looks
  unfinished, capped at RELAY_BATCH_MAX seconds (default 25);
- output hands it all to switchboard/connector/router.py. Events that need nothing (owner_claimed, pairing_request, group_migrated,
  group_added) don't wake the session at all, and /status is answered there, without the session.
"""
import json, os, re, time


UNFINISHED = re.compile(r"(,|:|;|-|\.\.\.|\b(and|or|so|but|also|with|the|a|an|to|of|if|because|that|for|is|are|it|we|im|i)\s*)$", re.I)


def _num(name, default):
    try: return float(os.environ.get(name, default))
    except ValueError: return float(default)


def _int_file(p):
    try: return int(open(p).read().strip() or 0)
    except (OSError, ValueError): return 0


def _lines(R):
    with open(R.wait.INBOX, encoding="utf-8") as f: return f.read().splitlines()


def unfinished(line):
    """The last message looks cut off (the sender is probably still typing)."""
    try: t = (json.loads(line).get("text") or "").strip()
    except (ValueError, AttributeError): return False
    return bool(UNFINISHED.search(t))


def collect(R, done):
    """Wait out a burst, then return all lines after `done`."""
    start = time.time()
    while True:
        lines = R.wait._lines()
        gap = _num("RELAY_UNFINISHED_SECS", 9) if lines and unfinished(lines[-1]) else _num("RELAY_BATCH_SECS", 4)
        time.sleep(gap)
        if len(R.wait._lines()) == len(lines) or time.time() - start >= _num("RELAY_BATCH_MAX", 25):
            return R.wait._lines()[done:]


def items_for(new):
    items = []
    for raw in new:
        try: items.append((raw, json.loads(raw)))
        except ValueError: pass
    return items


def output(R, items):
    """The ANSWER block for the session, or None when the batch needs nothing (keep waiting)."""
    return R.router.answer(items, send_text=lambda target, text: R.messenger.send(target, text, claim_pending=False))


def per_bot(R):
    """This bot's state dir (D), its inbox and the count of inbox lines already handed out (DONE)."""
    D = R.config.STATE
    return {"D": D, "INBOX": os.path.join(D, "inbox.jsonl"), "DONE": os.path.join(D, "done")}
