"""Which bots a connector runs, and adding one without signing in again.

One Telegram bot answers to one agent session. A sign-in's grant (server/hosted/account/oauth.py) holds a set of bots, so one
connector per account runs several: each Claude Code session runs one of them (Claude Duet runs one for now). This module is
the account-level side of the connector, the part that needs no bot. What the two tools say of themselves, and which bot a
call is for, is in server/connector/bot_tools.py; how they are answered for an account is here:

* `bots` lists the person's bots and who runs each.
* `add_bot` adds one: a new bot from a t.me/newbot link (one tap in Telegram, no sign-in), or one of the person's
  other bots once they confirm it in Telegram. Its wait is a short long-poll, like next_events.
* `choose`: a session's router_setup (a Grok Build chat's listen) that can't simply run a bot (the person has several, or the one it would run is
  live in another session) asks the person in the manager bot instead: move a bot here, use one, or create a new one.
  Their tap decides, so no agent session takes a bot over by itself. router_setup then waits for the tap (`picked`).
  Without Telegram (a WhatsApp sign-in), the session asks them itself (WHICH_BOT, LIVE_ELSEWHERE).

Results are keywords and JSON, like next_events': code decides, and the guide says what each one means.
"""
import json, time

from server.connector.bot_tools import find
from server.connector.router import session_where

AGENT_OF_PLATFORM = {"claude": "Claude", "grokbot": "Grok Bot", "grokbuild": "Grok Build", "muse": "Muse", "chatgpt": "ChatGPT"}   # a token's platform -> its agent (server/hosted/account/oauth.py AGENTS); no default


def agent_of_grant(grant):
    """The agent a grant's sign-in was for: "Claude" unless its platform says otherwise."""
    return AGENT_OF_PLATFORM.get((grant or {}).get("platform"))


WAIT = 50   # an add_bot wait: under Claude Code's 60 s cut for a session without MCP_TOOL_TIMEOUT
PING = 15


def _name(t, bid):
    return t.handle() if t else bid


def app_of_bot(bid):
    """The messaging app a bot is in, by how each app names its bots (server/hosted/account/oauth.py bot_app), or None."""
    from server.hosted.account.oauth import bot_app
    return bot_app(bid)


def lines(auth, grant, running, session_id=None, agent=None):
    """BOT lines: the grant's bots first (connected), then the person's other bots this agent could run, in every
    account of theirs (the sign-in's and each linked one, oauth.py people). A grant with bots in both apps names each
    bot's app."""
    agent = agent or agent_of_grant(grant)
    out, seen = [], set()
    others = [b for b, _ in auth.bots_of_people(grant) if auth.agent_of(b) in (None, agent)]   # every account of theirs
    both = len({app_of_bot(b) for b in list(grant["bots"]) + others}) > 1
    for bid in list(grant["bots"]) + others:
        if bid in seen: continue
        seen.add(bid)
        t = running.get(bid)
        state, where = t.router_state(session_id) if t else ("free", None)
        d = {"bot": _name(t, bid), "state": state}
        if both: d["app"] = app_of_bot(bid)
        if where: d["session"] = where
        d["connected"] = bid in grant["bots"]
        out.append("BOT " + json.dumps(d))
    return out


def list_bots(auth, grant, running, session_id=None, agent=None):
    ls = lines(auth, grant, running, session_id, agent)
    return "\n".join(ls) if ls else "NO_BOT"


def add_bot(auth, grant, running, ping, bot=None, request=None, agent=None):
    """A bot for this session, without signing in again: ADD, a page where the person picks the messaging app, then
    that app's own flow (oauth.py start_add_any). With bot: one of the person's own Telegram bots (CONFIRM)."""
    if request:
        link = auth.unshown_link(request, grant["id"])
        if link:
            return ("SHOW_LINK: not waiting yet. The person can't see tool results. If you already wrote them this link in a message, "
                    f"just call this again. If not, write it now, outside any tool call: \"[Create your bot]({link}), then come back here.\" Then call this again to wait: "
                    + json.dumps({"request": request}))
        end, last = time.time() + WAIT, time.time()
        while True:
            st = auth.add_state(request, grant["id"])
            if not st: return "EXPIRED"
            if st["status"] == "done": return "ADDED " + _name(running.get(st["bot"]), st["bot"])
            if st["status"] != "waiting": return "EXPIRED"
            if time.time() >= end: return "WAITING " + json.dumps({"request": request})
            if time.time() - last >= PING: ping(); last = time.time()
            time.sleep(1)
    if bot:
        mine = [b for b, _ in auth.bots_of_people(grant) if app_of_bot(b) == "telegram"]
        bid = find(bot, mine, running)
        if not bid: raise ValueError(f"{bot} isn't one of your bots")
        if bid in grant["bots"]: return "ADDED " + _name(running.get(bid), bid)
        r = auth.start_add(grant, bot=bid, duet=str(agent or "").lower() == "duet")
        return "CONFIRM " + json.dumps({"bot": _name(running.get(bid), bid), "request": r["id"]})
    agent = str(agent or "").lower()
    build = agent == "grok-build" and (grant or {}).get("platform") == "grokbot"   # Grok Build on Grok Bot's connector
    r = auth.start_add_any(grant, duet=agent == "duet", agent="Grok Build" if build else None)
    return "ADD " + json.dumps({"link": r["link"], "request": r["id"]})


def choose(auth, grant, running, session_id, duet=False, agent=None):
    """Ask the person in Telegram which bot this session runs. "CHOOSE {link, request}", or None without Telegram.
    agent: whose session it is, when it isn't the agent that signed in (Grok Build on Grok Bot's connector)."""
    options = []
    for line in lines(auth, grant, running, session_id, agent):
        d = json.loads(line[4:])
        if d["state"] == "this" and d["connected"]: continue   # one it ran before this sign-in is offered: the sign-in doesn't have it yet
        bid = find(d["bot"], [b for b, _ in auth.bots_of_people(grant)] + list(grant["bots"]), running)
        if bid: options.append((bid, d["bot"].lstrip("@"), "move" if d["state"] == "live" else "use"))
    where = session_where(session_id, duet)
    try: r = auth.start_pick(grant, where, options, duet=duet, agent=agent)
    except ValueError: return None
    return "CHOOSE " + json.dumps({"link": r["link"], "request": r["id"]})


def picked(auth, grant, running, ping, request, session_id):
    """Wait for the person's choice: (bot id, None) once it's made and the bot runs, else (None, WAITING or EXPIRED).
    A choice sets its bot up once: asked again (a wait cut after the tap), it only counts while the bot runs here."""
    end, last = time.time() + WAIT, time.time()
    while True:
        st = auth.add_state(request, grant["id"])
        if st and st["status"] == "used":
            t = running().get(st["bot"])
            return (st["bot"], None) if t and t.router_state(session_id)[0] == "this" else (None, "EXPIRED")
        if not st or st["status"] not in ("waiting", "done"): return None, "EXPIRED"
        if st["status"] == "done" and running().get(st["bot"]) and running()[st["bot"]].username: return st["bot"], None
        if time.time() >= end: return None, "WAITING " + json.dumps({"request": request})
        if time.time() - last >= PING: ping(); last = time.time()
        time.sleep(1)
