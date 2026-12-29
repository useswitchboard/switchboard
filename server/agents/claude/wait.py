#!/usr/bin/env python3
"""Turns the bot's new inbox.jsonl events into the ANSWER block for its one session. Used by the cloud's next_events
(server/bot.py), which waits for new lines and then calls collect, items_for and output:
- collect returns the new lines at once. Only when the last message is likely one of several the app sent together (an
  album's photos, forwarded messages, a long text it split: server/connector/tools.py more_coming) it first waits until
  RELAY_ALBUM_SECS (default 1) passed without another, at most ALBUM_MAX seconds;
- output hands it all to server/connector/router.py. Events that need nothing (owner_claimed, pairing_request, group_migrated,
  group_added) don't wake the session at all, and /status is answered there, without the session.
"""
import json, os, sys, time

ALBUM_MAX = 5


def _num(name, default):
    try: return float(os.environ.get(name, default))
    except ValueError: return float(default)


def _int_file(p):
    try: return int(open(p).read().strip() or 0)
    except (OSError, ValueError): return 0


def _lines(R):
    with open(R.wait.INBOX, encoding="utf-8") as f: return f.read().splitlines()


def stamp(R):
    """Which inbox and count these are: another one after any change to either (an event makes the inbox longer). None: not there."""
    try: return tuple((s.st_ino, s.st_mtime_ns, s.st_size) for s in (os.stat(R.wait.INBOX), os.stat(R.wait.DONE)))
    except OSError: return None


def collect(R, done, settle=True):
    """All lines after `done`. settle: first wait for the rest of an album (False: whoever fetches the batch later
    gets the rest too)."""
    end = time.time() + ALBUM_MAX
    while settle:
        now = time.time()
        left = min(R.tools.MORE_AT + _num("RELAY_ALBUM_SECS", 1), end) - now
        if left <= 0: break
        time.sleep(left)
    return R.wait._lines()[done:]


def mark_read(R, n):
    """The inbox's first n events were handed out: count them, then empty them. Under the bot's inbox_lock."""
    with open(R.wait.DONE, "w") as f: f.write(str(n))
    try: R.tools.inbox_forget(n)
    except OSError as e: print(f"the inbox's read events not emptied, tried again with the next ones: {type(e).__name__}", file=sys.stderr)   # they're counted: the batch goes out all the same


def items_for(new):
    items = []
    for raw in new:
        try: items.append((raw, json.loads(raw)))
        except ValueError: pass
    return items


def gather(R, items, chats=None):
    """The batch per chat (server/connector/router.py gather), added to chats: an earlier batch the agent hasn't seen."""
    return R.router.gather(items, send_text=lambda target, text: R.messenger.send(target, text, claim_pending=False), chats=chats)


def output(R, items):
    """The ANSWER block for the session, or None when the batch needs nothing (keep waiting)."""
    return R.router.render(R.wait.gather(items))


def per_bot(R):
    """This bot's state dir (D), its inbox and the count of inbox lines already handed out (DONE)."""
    D = R.config.STATE
    return {"D": D, "INBOX": os.path.join(D, "inbox.jsonl"), "DONE": os.path.join(D, "done")}
