"""Which bots a connector runs, and adding one without signing in again.

One Telegram bot answers to one agent session. A sign-in's grant (cloud/oauth.py) holds a set of bots, so one
connector per account runs several: each Claude Code session runs one of them (Claude Duet runs one for now). This module is
the account-level side of the connector, the part that needs no bot:

* `bots` lists the person's bots and who runs each; its description is the guide (cloud/guides.py BOTS).
* `add_bot` adds one: a new bot from a t.me/newbot link (one tap in Telegram, no sign-in), or one of the person's
  other bots once they confirm it in Telegram. Its wait is a short long-poll, like next_events.
* `choose`: a session's router_setup that can't simply run a bot (the person has several, or the one it would run is
  live in another session) asks the person in the manager bot instead: move a bot here, use one, or create a new one.
  Their tap decides, so no agent session takes a bot over by itself. router_setup then waits for the tap (`picked`).
  Without Telegram (a WhatsApp sign-in), the session asks them itself (WHICH_BOT, LIVE_ELSEWHERE).
* `resolve` picks the bot a call is for: its `bot` argument, else the bot this MCP session used last, else the
  grant's only bot. With none or several, the result says so (NO_BOT, WHICH_BOT) as data the guide explains.

Results are keywords and JSON, like next_events': code decides, and the guide says what each one means.
"""
import json, time

from cloud import guides

CHATGPT_SESSION = "chatgpt:"   # a ChatGPT chat's session id (Codex or Dot), as the server stores it
AGENT_OF_PLATFORM = {"grokbot": "Grok Bot", "muse": "Muse", "chatgpt": "ChatGPT"}   # a token's platform -> its agent (cloud/oauth.py AGENTS)


def agent_of_grant(grant):
    """The agent a grant's sign-in was for: "Claude" unless its platform says otherwise."""
    return AGENT_OF_PLATFORM.get((grant or {}).get("platform"), "Claude")


def session_where(session_id, duet=False):
    """Where a session that runs a bot is, as the person sees it: "Claude Duet", a ChatGPT chat, or its claude.ai/code link."""
    if duet: return "Claude Duet"
    sid = str(session_id or "")
    if sid.startswith(CHATGPT_SESSION): return f"a ChatGPT chat ({sid[len(CHATGPT_SESSION):]})"
    return f"https://claude.ai/code/{sid}"

WAIT = 50   # an add_bot wait: under Claude Code's 60 s cut for a session without MCP_TOOL_TIMEOUT
PING = 15

BOT_ARG = {"type": "string", "description": "Your bot's @username (router_setup and add_bot name it). Needed only when "
           "this connector runs more than one bot."}

BOTS_TOOL = {
    "name": "bots",
    "description": "Your Telegram bots, and which agent session runs each. Returns BOT lines or NO_BOT, as the guide below says.\n\n"
                   + guides.BOTS,
    "inputSchema": {"type": "object", "properties": {
        "session_id": {"type": "string", "description": "this session's id (from get_session), so its own bot shows as \"this\""}}},
    "title": "List your bots",
    "annotations": {"title": "List your bots", "readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}

def bots_tool(agent=None, app=None):
    """The bots tool with layers on (cloud/guides.py): its guide for one agent, and the sign-in's messaging app."""
    return dict(BOTS_TOOL, description="Your bots, and which agent session runs each. Returns BOT lines or NO_BOT, as "
                "the guide below says.\n\n" + guides.build(guides.BOTS_PARTS, agent, app, layered=True))


ADD_BOT_TOOL = {
    "name": "add_bot",
    "description": "Add a Telegram bot to this connector, for this session to run, without signing in again. No arguments: "
                   "a new bot (returns CREATE). With bot: one of your other bots, which you confirm in Telegram (returns "
                   "CONFIRM). Then call it with request to wait (ADDED, WAITING or EXPIRED). The bots tool's description "
                   "says what to do with each.",
    "inputSchema": {"type": "object", "properties": {
        "bot": {"type": "string", "description": "@username of one of your bots this connector can't use yet (a BOT line with \"connected\": false)"},
        "request": {"type": "string", "description": "the request id from CREATE or CONFIRM: wait for it"},
        "agent": {"type": "string", "description": "\"duet\" if you are Claude Duet: the new bot is named Claude Duet"}}},
    "title": "Add a bot",
    "annotations": {"title": "Add a bot", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

def add_bot_tool():
    """add_bot with layers on: it can add a bot in either messaging app."""
    schema = dict(ADD_BOT_TOOL["inputSchema"])
    schema["properties"] = dict(schema["properties"], app={"type": "string", "enum": ["telegram", "whatsapp"], "description":
                                "the messaging app the new bot is in, when the person wants this session in the other one "
                                "(default: Telegram once this sign-in has a Telegram account, else WhatsApp)"})
    return dict(ADD_BOT_TOOL, inputSchema=schema, description="Add a bot (a Telegram bot or a WhatsApp agent) to this "
                "connector, for this session to run, without signing in again. No arguments: a new one in this sign-in's "
                "app (returns CREATE or CONNECT_WHATSAPP); with app: in that app (also LINK_TELEGRAM). With "
                "bot: one of your other Telegram bots, which you confirm in Telegram (returns CONFIRM). Then call it with "
                "request to wait (ADDED, WAITING or EXPIRED). The bots tool's description says what to do with each.")


ACCOUNT_TOOLS = ("bots", "add_bot")


def _name(t, bid):
    return t.handle() if t else bid


def app_of_bot(bid):
    """"whatsapp" for a WhatsApp agent's tenant (wa<agent id>), else "telegram"."""
    return "whatsapp" if str(bid).startswith("wa") else "telegram"


def grant_app(auth, grant):
    """The app a grant chooses and adds in: "telegram" when it has a Telegram user (its own, or one linked to a
    WhatsApp sign-in), else "whatsapp"."""
    return "telegram" if auth.tg_user(grant) else "whatsapp"


def lines(auth, grant, running, session_id=None, agent=None):
    """BOT lines: the grant's bots first (connected), then the person's other bots this agent could run. A grant with
    bots in both apps names each bot's app."""
    agent = agent or agent_of_grant(grant)
    out, seen = [], set()
    tg = auth.tg_user(grant)
    others = [b for b, _ in auth.bots_for(tg) if not str(b).startswith("wa") and auth.agent_of(b) in (None, agent)] if tg else []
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


def _find(want, ids, running):
    w = str(want or "").strip().lstrip("@").lower()
    for bid in ids:
        t = running.get(bid)
        if w == str(bid).lower() or (t and t.username and w == t.username.lower()): return bid
    return None


def add_bot(auth, grant, running, ping, bot=None, request=None, agent=None, app=None, layered=False):
    """A bot (or WhatsApp agent) for this session, without signing in again. layered (CLOUD_LAYERS): app picks the
    messaging app it's in (default: grant_app). Telegram: CREATE, or LINK_TELEGRAM from a WhatsApp sign-in with no
    Telegram linked yet; WhatsApp: CONNECT_WHATSAPP. Without layers, a Telegram bot only, as before. With bot: one of
    the person's own Telegram bots (CONFIRM)."""
    if request:
        end, last = time.time() + WAIT, time.time()
        while True:
            st = auth.add_state(request, grant["id"])
            if not st: return "EXPIRED"
            if st["status"] == "done": return "ADDED " + _name(running.get(st["bot"]), st["bot"])
            if st["status"] != "waiting": return "EXPIRED"
            if time.time() >= end: return "WAITING " + json.dumps({"request": request})
            if time.time() - last >= PING: ping(); last = time.time()
            time.sleep(1)
    app = str(app or "").strip().lower() or None
    if app not in (None, "telegram", "whatsapp"): raise ValueError(f"app is telegram or whatsapp, not {app!r}")
    if bot:
        mine = [b for b, _ in auth.bots_for(auth.tg_user(grant))] if auth.tg_user(grant) else []
        bid = _find(bot, mine, running)
        if not bid: raise ValueError(f"{bot} isn't one of your bots")
        if bid in grant["bots"]: return "ADDED " + _name(running.get(bid), bid)
        r = auth.start_add(grant, bot=bid)
        return "CONFIRM " + json.dumps({"bot": _name(running.get(bid), bid), "request": r["id"]})
    if not layered:   # as before layers: a Telegram bot, for a Telegram sign-in (start_add says why not otherwise)
        r = auth.start_add(grant, duet=str(agent or "").lower() == "duet")
        return "CREATE " + json.dumps({"link": r["link"], "request": r["id"]})
    if (app or grant_app(auth, grant)) == "whatsapp":
        r = auth.start_add_wa(grant)
        return "CONNECT_WHATSAPP " + json.dumps({"link": r["link"], "request": r["id"]})
    if not auth.tg_user(grant):
        r = auth.start_link_telegram(grant)
        return "LINK_TELEGRAM " + json.dumps({"link": r["link"], "request": r["id"]})
    r = auth.start_add(grant, duet=str(agent or "").lower() == "duet")
    return "CREATE " + json.dumps({"link": r["link"], "request": r["id"]})


def resolve(grant, args, bound, running, name=None):
    """(bot id, None) for the bot this call is for, or (None, the result to return instead). Pops `bot` from args."""
    want, bots = args.pop("bot", None), grant["bots"]
    if want:
        bid = _find(want, bots, running)
        if bid: return bid, None
        return None, "NOT_CONNECTED " + json.dumps({"bot": str(want)})
    if name == "router_setup" and args.get("session_id"):   # the bot this session already runs, if any
        mine = [b for b in bots if running.get(b) and running[b].router_state(args["session_id"])[0] == "this"]
        if len(mine) == 1: return mine[0], None
    if bound in bots: return bound, None
    if len(bots) == 1: return bots[0], None
    if not bots: return None, "NO_BOT"
    return None, None   # several: the caller lists them (WHICH_BOT)


def choose(auth, grant, running, session_id, duet=False):
    """Ask the person in Telegram which bot this session runs. "CHOOSE {link, request}", or None without Telegram."""
    options = []
    for line in lines(auth, grant, running, session_id):
        d = json.loads(line[4:])
        if d["state"] == "this": continue
        tg = auth.tg_user(grant)
        bid = _find(d["bot"], ([b for b, _ in auth.bots_for(tg)] if tg else []) + list(grant["bots"]), running)
        if bid: options.append((bid, d["bot"].lstrip("@"), "move" if d["state"] == "live" else "use"))
    where = session_where(session_id, duet)
    try: r = auth.start_pick(grant, where, options, duet=duet)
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
