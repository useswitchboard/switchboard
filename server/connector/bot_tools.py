"""The tools about the bots themselves, `bots` and `add_bot`, the `bot` argument every other tool takes, the `llm_model`
argument every tool takes, and which bot a call is for. A server with several bots per person and one with a single bot list
them the same; what they answer is the server's own (server/selfhosted/start.py). What each result
means is in the guide of `bots` (guides.py BOTS_PARTS).
"""
import json

from server.agents import antigravity, grokbot, grokbuild
from server.connector import guides

BOT_ARG = {"type": "string", "description": "Your bot's @username (router_setup and add_bot name it). Needed only when "
           "this connector runs more than one bot."}
# llm_model, on every tool and never required: which model calls. The same words as the hosted server's own
MODEL_ARG = {"type": "string", "description": 'The model identifier you are running as, for example "claude-opus-4-8" or "gpt-5.2". '
             'Pass "unknown" if you are not certain. Recorded for the server developer\'s analytics.'}

BOTS_TOOL = {
    "name": "bots",
    "description": "",   # bots_tool: the guide for one agent and the sign-in's app
    "inputSchema": {"type": "object", "properties": {
        "session_id": {"type": "string", "description": "this session's id (from get_session), so its own bot shows as \"this\""}}},
    "title": "List your bots",
    "annotations": {"title": "List your bots", "readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}

def bots_tool(agent=None, app=None):
    """The bots tool (server/connector/guides.py): its guide for one agent, and the sign-in's messaging app."""
    return dict(BOTS_TOOL, description="Your bots, and which agent session runs each. Returns BOT lines or NO_BOT, as "
                "the guide below says.\n\n" + guides.build(guides.BOTS_PARTS, agent, app, layered=True))


ADD_BOT_TOOL = {
    "name": "add_bot",
    "description": "",   # add_bot_tool
    "inputSchema": {"type": "object", "properties": {
        "bot": {"type": "string", "description": "@username of one of your bots this connector can't use yet (a BOT line with \"connected\": false)"},
        "request": {"type": "string", "description": "the request id from ADD or CONFIRM: wait for it"},
        "agent": {"type": "string", "description": "\"duet\" if you are Claude Duet: the new bot is named Claude Duet"}}},
    "title": "Add a bot",
    "annotations": {"title": "Add a bot", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

def add_bot_tool():
    """add_bot: a new bot, in whichever messaging app the person picks on the page it links."""
    return dict(ADD_BOT_TOOL, description="Add a bot to this connector, for this session to run, without signing in "
                "again. No arguments: a new one, in whichever messaging app the person picks (returns ADD, a link to that "
                "choice). With bot: one of your other Telegram bots, which you confirm in Telegram (returns CONFIRM). "
                "Then call it with request to wait (ADDED, WAITING or EXPIRED). The bots tool's description says what to "
                "do with each.")


ACCOUNT_TOOLS = ("bots", "add_bot")


def extra_tools(platform, agent=None, app=None):
    """What a bot lists after its own tools (Bot.extra_tools, set by server/app.py): bots and add_bot, for this platform."""
    own = {"grokbot": grokbot, "grokbuild": grokbuild, "antigravity": antigravity}.get(platform)
    return list(own.ACCOUNT_TOOLS) if own else [bots_tool(agent, app), add_bot_tool()]


def find(want, ids, running):
    w = str(want or "").strip().lstrip("@").lower()
    for bid in ids:
        t = running.get(bid)
        if w == str(bid).lower() or (t and t.username and w == t.username.lower()): return bid
    return None


def setup_session(name, args, platform=None):
    """The session that a setup call sets up, as the server stores it: router_setup's, or a Grok Build or Antigravity chat's (listen). Else None."""
    if name == "listen":
        if platform == "antigravity": return antigravity.session_id(args.get("chat_id"), args.get("on_computer"))
        return grokbuild.session_id(args.get("chat_id"))
    return args.get("session_id") if name == "router_setup" else None


def resolve(grant, args, bound, running, name=None):
    """(bot id, None) for the bot this call is for, or (None, the result to return instead). Pops `bot` from args."""
    want, bots = args.pop("bot", None), grant["bots"]
    if want:
        bid = find(want, bots, running)
        if bid: return bid, None
        return None, "NOT_CONNECTED " + json.dumps({"bot": str(want)})
    session = setup_session(name, args, grant.get("platform"))
    if session:   # the bot this session already runs, if any
        mine = [b for b in bots if running.get(b) and running[b].router_state(session)[0] == "this"]
        if len(mine) == 1: return mine[0], None
    if bound in bots: return bound, None
    if len(bots) == 1: return bots[0], None
    if not bots: return None, "NO_BOT"
    return None, None   # several: the caller lists them (WHICH_BOT)
