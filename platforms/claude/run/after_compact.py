#!/usr/bin/env python3
"""SessionStart hook for compaction (.claude/settings.json): re-brief the router after its context is compacted.

The repo's settings compact a Haiku session at a small window (modelSettings), so the router's context, which
it re-reads on every wake, stays small. Its state lives in files, so it loses nothing it needs; this hook puts
the router prompt back in full so the summary never has to carry it. Prints nothing in any other session:
only the router's container has router.json with a session id (it's gitignored, and workers start from a clone),
and in a cloud session the session's own id (CLAUDE_CODE_REMOTE_SESSION_ID, cse_<id>) must match it (session_<id>),
so another session that shares that checkout isn't told it's the router.
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)
from relay import config, prompts  # noqa: E402


def main():
    try: cfg = json.load(open(os.path.join(config.STATE, "router.json")))
    except (OSError, ValueError): return
    if not isinstance(cfg, dict) or not cfg.get("session_id"): return
    me = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID", "")
    if me and me.split("_", 1)[-1] != str(cfg["session_id"]).split("_", 1)[-1]: return
    print(f"Your context was just compacted. You are still this bot's Switchboard router (session {cfg['session_id']}). "
          "Keep following the router prompt below exactly. If wait.py isn't running in the background, start it again.\n")
    print(prompts.render("claude/router", DIR=ROOT))


if __name__ == "__main__":
    main()
