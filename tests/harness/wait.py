#!/usr/bin/env python3
"""Tests only: switchboard/agents/claude/wait.py as a command line, the way the cloud's next_events uses it (switchboard/bot.py):
waits for new inbox.jsonl lines, then prints an ANSWER block, NO ACTIONS or ROUTER_NOT_SET_UP.
RELAY_WAIT_POLL_SECS (default 5) and RELAY_WAIT_MAX_SECS (default 7000) set how often it looks and how long it waits.
"""
import os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from switchboard.agents.claude import wait  # noqa: E402
from switchboard.connector import router  # noqa: E402
from switchboard.relay import Relay  # noqa: E402

W = Relay.from_env().add("wait", wait)   # the bot in RELAY_STATE_DIR, as the cloud's next_events reads it


def main():
    for p in (W.INBOX, W.DONE):
        if not os.path.exists(p): open(p, "a").close()
    end = time.time() + W._num("RELAY_WAIT_MAX_SECS", 7000)
    while time.time() < end:
        done = W._int_file(W.DONE)
        if len(W._lines()) > done:
            new = W.collect(done)
            n = done + len(new)
            items = W.items_for(new)
            try:
                text = W.output(items)
            except router.NotSetUp:
                print("ROUTER_NOT_SET_UP"); return 0   # events stay unread, so nothing is lost
            open(W.DONE, "w").write(str(n))
            if text:
                print(text); return 0
            continue   # only events that need nothing: keep waiting
        time.sleep(W._num("RELAY_WAIT_POLL_SECS", 5))
    print("NO ACTIONS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
