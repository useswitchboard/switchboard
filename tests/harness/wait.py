#!/usr/bin/env python3
"""Tests only: platforms/claude/run/wait.py as a command line, the way the cloud's next_events uses it (cloud/tenant.py):
waits for new inbox.jsonl lines, then prints ACTIONS, NO ACTIONS or ROUTER_NOT_SET_UP.
RELAY_WAIT_POLL_SECS (default 5) and RELAY_WAIT_MAX_SECS (default 7000) set how often it looks and how long it waits.
"""
import importlib.util, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("wait", os.path.join(ROOT, "platforms", "claude", "run", "wait.py"))
W = importlib.util.module_from_spec(spec); spec.loader.exec_module(W)


def main():
    for p in (W.INBOX, W.DONE, W.SIZECHECK):
        if not os.path.exists(p): open(p, "a").close()
    end = time.time() + W._num("RELAY_WAIT_MAX_SECS", 7000)
    while time.time() < end:
        done = W._int_file(W.DONE)
        if len(W._lines()) > done:
            new = W.collect(done)
            n = done + len(new)
            items = W.items_for(new)
            due = n - W._int_file(W.SIZECHECK) >= int(W._num("RELAY_SIZECHECK_EVERY", 25))
            if due: items.append("SIZECHECK_DUE")
            try:
                text = W.output(items)
            except W.router.NotSetUp:
                print("ROUTER_NOT_SET_UP"); return 0   # events stay unread, so nothing is lost
            open(W.DONE, "w").write(str(n))
            if due: open(W.SIZECHECK, "w").write(str(n))
            if text:
                print(text); return 0
            continue   # only events that need nothing: keep waiting
        time.sleep(W._num("RELAY_WAIT_POLL_SECS", 5))
    print("NO ACTIONS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
