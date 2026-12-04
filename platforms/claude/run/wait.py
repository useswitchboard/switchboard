#!/usr/bin/env python3
"""The Claude router's wake-up loop: waits for new Telegram events, then prints exactly what the router must do.

    python3 -I platforms/claude/run/wait.py          print ACTIONS (the router runs them), NO ACTIONS, or ROUTER_NOT_SET_UP
    python3 -I platforms/claude/run/wait.py --raw    print the new inbox lines and markers unchanged (debugging)

The MCP server (relay/server.py) appends events to inbox.jsonl and holds poll.lock while it polls. This script:
- blocks until new inbox lines appear, nothing holds the poll lock (RELAY_DOWN), or ~2h pass (IDLE_2H);
- batches a burst: after the first new line it keeps waiting while more arrive, and closes the batch after a quiet
  gap of RELAY_BATCH_SECS (default 4), or RELAY_UNFINISHED_SECS (default 9) when the last message looks unfinished,
  capped at RELAY_BATCH_MAX seconds (default 25);
- every RELAY_SIZECHECK_EVERY events (default 25) adds SIZECHECK_DUE;
- hands it all to relay/router.py, which decides the calls. Events that need nothing (owner_claimed, group_added,
  pairing_request, and group_migrated unless it replaced a worker) don't wake the router at all. /status is answered here, without the router, and a chat whose
  message starts a new worker gets a "⚙️ Starting a new session… ⏳" note right away (its first reply replaces it).
"""
import json, os, re, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)
from relay import config, poller, router, telegram  # noqa: E402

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


def polling():
    return os.path.exists(os.path.join(D, "poll.lock")) and poller.lock_held_elsewhere()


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


def output(items, raw_mode):
    """The text to print, or None when the batch needs nothing (keep waiting)."""
    if raw_mode:
        return "\n".join(r if isinstance(r, str) else r[0] for r in items) or None
    acts = router.plan(items, send_text=lambda target, text: telegram.send(target, text, claim_pending=False),
                       starting=lambda target: telegram.progress(target, router.STARTING, prefix=""))
    return router.render(acts) if acts else None


def main(argv=None):
    raw_mode = "--raw" in (sys.argv[1:] if argv is None else argv)
    for p in (INBOX, DONE, SIZECHECK):
        if not os.path.exists(p): open(p, "a").close()
    end = time.time() + _num("RELAY_WAIT_MAX_SECS", 7000)
    while time.time() < end:
        if not polling():
            print(output(["RELAY_DOWN"], raw_mode)); return 0
        done = _int_file(DONE)
        if len(_lines()) > done:
            new = collect(done)
            n = done + len(new)
            items = items_for(new)
            due = n - _int_file(SIZECHECK) >= int(_num("RELAY_SIZECHECK_EVERY", 25))
            if due: items.append("SIZECHECK_DUE")
            try:
                text = output(items, raw_mode)
            except router.NotSetUp:
                print("ROUTER_NOT_SET_UP"); return 0   # events stay unread, so nothing is lost
            open(DONE, "w").write(str(n))
            if due: open(SIZECHECK, "w").write(str(n))
            if text:
                print(text); return 0
            continue   # only events that need nothing: keep waiting
        time.sleep(_num("RELAY_WAIT_POLL_SECS", 5))
    print("IDLE_2H" if raw_mode else "NO ACTIONS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
