"""Claude Code on the person's own computer (the terminal, the desktop app, an editor), instead of a cloud session.

It runs a bot the way a cloud session does (router_setup, then the next_events loop), but only while the computer is on and
awake, with Claude Code open. So its person says yes to that first: the setup page has the session ask, and router_setup
answers ON_COMPUTER to one that didn't. Its id is what Claude Code gives every session, CLAUDE_CODE_SESSION_ID: a UUID, where
a cloud session's own id (get_session) starts with session_ or cse_. The desktop app has a get_session too, for its sessions on
the computer, whose ids start with local_: so that tool says nothing, and CLAUDE_CODE_REMOTE is what tells the two apart. The
server stores the id as claude-computer:<id>.
"""
import re

SESSION = "claude-computer:"
_OWN = re.compile(r"(local_)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)

ASK = ("This session runs on your computer, so your bot will answer only while the computer is on and awake, with Claude Code open. "
       "I recommend a cloud session, which answers all the time: start a new session at claude.ai/code (or in the Claude app, with "
       "Cloud selected), and paste the setup link there. Or should I set it up here anyway?")
# Said before the first Switchboard tool runs: its permission prompt comes at once (seen 2026-12-28: told after it, too late).
ALLOW = "If Claude Code asks before it uses Switchboard, choose the option that doesn't ask again: otherwise your bot waits for you."
ON_COMPUTER = ("ON_COMPUTER: nothing was changed. Run Bash `echo ${CLAUDE_CODE_REMOTE:-no}`. If it prints true, this is a cloud session: call "
               "router_setup again with get_session's id. Otherwise this session runs on the person's computer. Unless they already "
               "chose that, ask them: \"" + ASK + "\" If they want it here (yes, here, go), first write them: \"" + ALLOW + "\" Then call router_setup again with "
               "\"on_computer\": true. If they choose the cloud, set up nothing here.")
# The desktop app ends a connector call after 3 minutes, whatever MCP_TOOL_TIMEOUT says (seen 2026-12-27, app 20.3155). In a
# terminal, waits of 270 s broke twice: we lost the connection after 255 s, and Claude Code gave up only at 300 s, so nobody
# listened for up to 46 s (seen 2026-12-28). So on a computer no call waits longer than this allows, whatever it reports.
APP_CUT_MS = 180_000
# router_setup's result on a computer, in place of the cloud's environment card (guides.ENV_CARD). The settings file is the
# person's own, and its `env` reaches a running session: they approve the edit as they approve any other.
CARD = ("COMPUTER once in this session (skip what you did already): run Bash `echo \"$CLAUDE_CODE_ENTRYPOINT ${MCP_TOOL_TIMEOUT:-0}\"`. "
        "If it prints claude-desktop, this is the desktop app: change no setting, and when CHECK_TIMEOUT asks, always report \"" + str(APP_CUT_MS) + "\". Otherwise, if the "
        "number is less than 2400000, tell them \"I'm changing one Claude Code setting, so waiting for messages uses less of your "
        "plan.\", and add \"MCP_TOOL_TIMEOUT\": \"2400000\" to \"env\" in ~/.claude/settings.json, keeping everything else in it. If "
        "that's refused, go on without it. Then start the loop.")
SAY_WHERE = " In its first next_events call, also pass \"runs_in\": \"<the first word it printed>\"."   # only for a new bot


# router_setup's own words for it, in the tool list of Claude's clients
ARG = {"type": "boolean", "description": "only from Claude Code on the person's own computer (CLAUDE_CODE_REMOTE isn't true), after they chose to run the bot there"}
RUNS_IN = {"type": "string", "description": "Only as router_setup's COMPUTER line asks: the first word its command printed."}
# What CLAUDE_CODE_ENTRYPOINT says there (both seen 2026-12-28). Another app's own word is kept as it is.
PLACES = {"cli": "terminal", "claude-desktop": "desktop"}
ID_NOTE = "Claude Code on a computer: the id is what `echo $CLAUDE_CODE_SESSION_ID` prints."


def session(session_id):
    """Whether a stored session id is a Claude Code session on its owner's computer."""
    return str(session_id or "").startswith(SESSION)


def place(session_id, said=None):
    """Where a Claude Code session runs, in one word: "cloud", or on a computer "terminal", "desktop", another app's own word for
    itself, or "computer" when it didn't say. said: what it passed as runs_in."""
    if not session(session_id): return "cloud"
    word = re.sub(r"[^a-z0-9_-]", "", str(said or "").lower())[:40]
    return PLACES.get(word, word or "computer")


def stored(session_id, chosen=False):
    """A Claude Code session's id as the server stores it. chosen: it says it runs on the computer (on_computer)."""
    sid = str(session_id or "").strip()
    if session(sid): return sid
    return SESSION + sid if sid and (chosen or _OWN.fullmatch(sid)) else session_id


def refuse(name, args, running):
    """What a Claude session's call hears instead of an answer, or None; its session_id becomes the stored one. running: the
    session ids of the caller's bots. A session on the computer that runs one of them already isn't asked again, nor one that waits for
    its person's choice in Telegram (request)."""
    chosen = str(args.pop("on_computer", None)).lower() == "true"
    if name not in ("router_setup", "bots") or not args.get("session_id") or str(args.get("agent") or "").lower() == "duet": return None
    args["session_id"] = sid = stored(args["session_id"], chosen)
    return ON_COMPUTER if name == "router_setup" and session(sid) and not chosen and not args.get("request") and sid not in running else None
