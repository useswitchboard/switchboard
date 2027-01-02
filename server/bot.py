"""One bot ("tenant") inside the shared Switchboard Cloud process: what every messaging app's bot shares. Each app's
bot is a subclass in its own file (server/apps/telegram/bot.py, server/apps/whatsapp/bot.py) that names its app (APP) and does what
only that app does: how messages arrive, how the bot talks first, its name and picture.

Every bot shares the one relay: each tenant's own settings and state live on its R (server/relay.py Relay), which
the relay's functions take first. self.R.access.load() is server/apps/access.py's load for this bot.
"""
import base64, hashlib, json, mimetypes, os, re, secrets, threading, time, traceback
import urllib.parse, urllib.request

from server import bigfiles, reports
from server.apps import replies
from server.connector import guides
from server.connector.router import CHATGPT_SESSION, session_where
from server.agents.grokbot import AWAY_OTHERS, MAX_PICTURE, REPLY_TOOLS, TOOLS as GROK_TOOLS, UPLOAD_TTL, Grok
from server.agents.antigravity import Antigravity
from server.agents.grokbuild import GrokBuild
from server.agents.muse import Muse
from server.agents.claude import computer, wait
from server.agents import antigravity, grokbuild
from server.outage import OUTAGE_FILE, WRITES, Outage
from server.relay import Relay

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROK_AVATAR = os.path.join(ROOT, "server", "static", "grokbot-avatar.png")   # Grok Bot's mark, black on white
GROKBUILD_AVATAR = os.path.join(ROOT, "server", "static", "grokbuild-avatar.png")   # Grok Build's mark, black on white
ANTIGRAVITY_AVATAR = os.path.join(ROOT, "server", "static", "antigravity-avatar.png")   # the Antigravity mark (LobeHub Icons, MIT) on white
DUET_AVATAR = os.path.join(ROOT, "server", "static", "duet-avatar.png")   # Claude Duet's app icon, from its App Store listing
CODEX_AVATAR = os.path.join(ROOT, "server", "static", "codex-avatar.png")   # the Codex mark (LobeHub Icons, MIT) on white
CHATGPT_AVATAR = os.path.join(ROOT, "server", "static", "chatgpt-avatar.png")   # the OpenAI mark (LobeHub Icons, MIT) on white
DOT_AVATAR = os.path.join(ROOT, "server", "static", "dot-avatar.png")   # Dots' default look (Blossie), from ChatGPT's own assets
# Where Dots' profile pictures live. One that starts with a dot is an ending: ChatGPT also gives <a region's name>.oaiusercontent.com
DOT_PICTURE_HOSTS = {h.strip().lower() for h in os.environ.get("CLOUD_DOT_PICTURE_HOSTS", "persistent.oaistatic.com,.oaiusercontent.com").split(",") if h.strip()}


def paste_places(app):
    """The agents a person can paste the setup link into, as our messages name them (WhatsApp has its own Muse built in)."""
    places = ["Claude Code on the web (claude.ai/code)", "Claude Duet", "ChatGPT (a chat, Codex or Dots)", "Grok Bot", "Grok Build", "Antigravity (on your computer)"]
    if app == "telegram": places.append("a new Muse chat")
    return ", ".join(places[:-1]) + " or " + places[-1]


def connect_steps(public, app):
    """What to do next with a bot that has no agent yet: the manager bot's and a WhatsApp agent's messages."""
    return (f"Paste this into {paste_places(app)}:\n```\nSet up {public}/setup.md\n```\n"
            f"When it asks you to sign in, pick {'Telegram' if app == 'telegram' else 'WhatsApp'}.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
# A ChatGPT sign-in is "ChatGPT"; the chat that sets the bot up is a Codex client (a ChatGPT chat on Medium or higher, or a Codex
# thread) or Dots: server/app.py tells those two apart by User-Agent. A Codex client's bot is named ChatGPT, or Codex when
# the chat says it's a Codex thread (router_setup's app: the two look alike to the server). Like Duet does for Claude.
CHATGPT_KINDS = {"codex": "ChatGPT", "dot": "Dots"}
AGENT_PLATFORM = {"Claude": "claude", "Claude Duet": "duet", "Grok Bot": "grokbot", "Grok Build": "grokbuild", "Antigravity": "antigravity", "Muse": "muse",
                  "ChatGPT": "chatgpt",
                  "Codex": "codex", "Dots": "dot"}   # Muse: no generated picture (its own comes with SB identity)
GROK_PLATFORMS = ("grokbot", "grokbuild", "antigravity")   # the reply tools, and their own setup tools
READY_FILE = "cloud_ready.json"
WAIT_MAX = int(os.environ.get("CLOUD_WAIT_MAX", "270"))   # Anthropic's connector proxy ends calls at ~300 s
# ChatGPT (Codex and Dots) ends a connector call at ~120 s, pings or not ("MCP request timed out", tested 2026-12-14),
# and has no MCP_TOOL_TIMEOUT to report: its next_events waits this long, with no CHECK_TIMEOUT.
CHATGPT_WAIT = int(os.environ.get("CLOUD_CHATGPT_WAIT", "90"))
CHATGPT_AGENTS = ("ChatGPT", "Codex", "Dots")
SESSION_AGENTS = ("Claude", "Claude Duet", "Grok Build", "Antigravity") + CHATGPT_AGENTS   # a session runs the bot (router_setup), and is watched
# Claude Code cuts a connector call at 60 s unless the session's MCP_TOOL_TIMEOUT says otherwise, and a session sees a
# changed environment variable only once Claude Code gives it a new machine. So next_events waits WAIT_SHORT until the
# router reports MCP_TOOL_TIMEOUT (CHECK_TIMEOUT), asks again every RECHECK_S while it's short, and drops back to short
# when a call is cut. The router works at once, in the same session; the long waits come when the variable does.
WAIT_SHORT = int(os.environ.get("CLOUD_WAIT_SHORT", "50"))
RECHECK_S = int(os.environ.get("CLOUD_TIMEOUT_RECHECK", "600"))
TIMEOUT_FILE = "client_timeout.json"
WAKER_CARD = ("SWITCHBOARD WAKER. Bot: <bot>. Claude Duet session: <your current session id>. Load this connector's wake_duet "
              "tool (ToolSearch \"Switchboard wake_duet\") and follow its description.")   # the waker session's first message
# what Duet does next, in router_setup's result: a Duet set up before the waker read an older description, and still
# loops on next_events. The result is what every Duet reads.
DUET_NEXT = ("\nDuet mode is on. Duet doesn't loop on next_events: the waker wakes you when messages arrive. Next, as this tool's "
             "description says: offer the waker's Start card (its first message: " + WAKER_CARD + "). If this chat has a "
             "routine from an earlier setup that resumes a next_events loop, the waker replaces it: delete it, and tell the person in one line. Then, when woken, answer until next_events returns NO ACTIONS, and end your turn.")
DUET_WAKER_NOTE = ("⏳ Almost there: go back to your Claude Duet chat and tap Start on the waker card it shows. That "
                   "Claude Code session wakes Duet when a message comes. No card there? Tell Claude Duet:\n```\nrestart Switchboard\n```\n"
                   "I'll message you here when I'm ready.")
DUET_STOPPED_NOTE = ("⚠️ Claude Duet's waker stopped, so Duet doesn't see new messages by itself.\n\nTo start it again, tell Claude "
                     "Duet:\n```\nrestart Switchboard\n```\nThen tap Start on the waker card it shows.\n\nYour messages here are kept until then.")
# To the owner, in their own chat with the bot, when somebody writes to it in a group later in the same outage. The group hears
# nothing: nobody else there can do something about it
DUET_GROUP_NOTE = ("⚠️ {who} wrote to me in “{title}”, but Claude Duet's waker isn't running.\n\n"
                   "To start it, tell Claude Duet:\n```\nrestart Switchboard\n```\n"
                   "Then tap Start on the card it shows. I'm keeping the messages until then.")
DUET_MISSED_NOTE = ("⚠️ Claude Duet didn't pick up new messages to this bot.\n\n"
                    "To have them answered, open your Claude Duet chat and send:\n```\ncheck Switchboard\n```\nIf its waker (the Claude Code "
                    "session) asks for approval, choose Always allow.\n\nYour messages here are kept until then.")
# next_events' last word to a Duet that no waker wakes: the person may never have seen or tapped the card. A new waker
# messages Duet before its first wake_duet call, so that moment is named too.
DUET_NO_WAKER = ("\nNO_WAKER: nothing wakes you when messages to <bot> arrive, because its waker isn't running: they wait until the person "
                 "writes to you here. Before you end your turn, offer the waker's Start card again (a Claude Code session whose first "
                 "message is exactly: " + WAKER_CARD + ") and tell the person in one line that tapping Start lets you answer "
                 "messages by yourself. Don't offer it if you just did, if the person declined it in this chat, or if a waker just "
                 "messaged you that it's running.")
# Dots is set up, but only a subscription to the bot's messages (MCP events) lets one wake it, and some Dots never make it.
# "continue" doesn't help then: the words the owner sends have to name the step.
DOT_STARTING_NOTE = "⏳ Almost there: Dots is starting to listen for messages to this bot. I'll message you here when I'm ready."
DOT_NOT_SUBSCRIBED_NOTE = ("⚠️ Dots is connected, but new messages to this bot don't reach it yet: it skipped the last step of the setup.\n\n"
                           "To finish it, open Dots in ChatGPT and send:\n```\nSubscribe to Switchboard's <event> event for <bot>\n```\n\n"
                           "Your messages here are kept until then. I'll message you here when I'm ready.")
# A bot set up before the server could tell Dots from a ChatGPT chat on Instant, which can't listen (ON_INSTANT): it was taken for Dots
INSTANT_NOTE = ("⚠️ New messages to this bot don't reach ChatGPT yet: a chat on Instant can't listen for them.\n\n"
                "👉 Open the chat where you set me up, and change Instant to Medium (or higher) next to the message box. Then send there:\n"
                "```\nStart Switchboard\n```\n\n"
                "Your messages here are kept until then. I'll message you here when I'm ready.")
# What a ChatGPT chat that can't listen is told instead of being set up (server/app.py): only its person can change that. Asked again within
# ON_INSTANT_AGAIN_S, its words also have the way out for an account that still has ChatGPT's separate Work mode: there, Medium doesn't help.
ON_INSTANT_FOR = ("ON_INSTANT: ChatGPT can't subscribe to this connector's events in this chat, as it does on its Instant level, so new messages to the bot would never "
                  "reach you here. Calling again won't help until the person changes that, so send them this as your whole message, word for word:\n\n")
ON_INSTANT = (ON_INSTANT_FOR + "⚡ This chat is on **Instant**, and ChatGPT can't listen for your bot's messages there.\n\n"
              "👉 Click **Instant** next to the message box, and choose **Medium** (or higher). Then send this here:\n```\nStart Switchboard\n```")
STILL_ON_INSTANT = (ON_INSTANT_FOR + "⚡ ChatGPT still can't listen for your bot's messages in this chat.\n\n"
                    "👉 Does it say **Instant** next to the message box? Choose **Medium** (or higher).\n\n"
                    "🧰 Is it on Medium already? Then choose **Work** at the top of ChatGPT.\n\n"
                    "Then send this:\n```\nStart Switchboard\n```")
ON_INSTANT_AGAIN_S = 3600
# It was subscribed, and ChatGPT ended that: at Dots' own wish, its person's or ChatGPT's (we can't tell)
DOT_ENDED_NOTE = ("⚠️ Dots no longer gets new messages to this bot: its subscription to them was ended in ChatGPT.\n\n"
                  "To have them answered again, open Dots in ChatGPT and send:\n```\nSubscribe to Switchboard's <event> event for <bot>\n```\n\n"
                  "Your messages here are kept until then.")
# And it was ended DOT_CUT_OFTEN times in a row with messages in it that Dots never picked up: one more would end the same way,
# so its owner is asked what ChatGPT shows, and to tell our support. The last line is a button on Telegram (with_code in its api.py).
DOT_CUT_OFTEN = 2
DOT_KEEPS_ENDING_NOTE = ("⚠️ Dots keeps disconnecting from this bot. Your messages here are kept.\n\n"
                         "👉 In ChatGPT, open Scheduled (chatgpt.com/scheduled) and find this bot's task. Is it paused, and what does it say there?\n\n"
                         "💬 Tell us what you see, and we'll help.\n\n"
                         "💬 I need help: <support>")


def _alerted(r):
    """Whether the owner was told that this session stopped (r: the router's state). Never without a session: Grok Bot and a Muse
    have none, and nothing was told about them here."""
    return bool(r.get("session_id")) and r.get("down_alerted") == r.get("session_id")


KEEP_ANSWERING_ASK = "👉 Should I keep answering your bot until you tell me to stop? If so, say **yes**."   # the same in server/agents/codex/SETUP.md
# The words our notes give the owner to send to their agent, in its own app. Some send them to the bot, where they do nothing (in_its_app)
AGENT_WORDS = re.compile(r"(?<![a-z])(done|(re)?start|continue|keep answering|resume|switchboard|set[ -]?up|reconnect)(?![a-z])", re.I)
SETUP_EVERY = 60   # before its agent is set up, the owner's messages are answered at most this often
AWAY_EVERY = 60   # a chat hears that nobody is listening at most this often, so several messages in a row get one note
GROUP_AWAY_EVERY = 3600   # the owner hears that somebody wrote in a group meanwhile at most this often, counted from any note there
LEGACY_FILE = "legacy_update.json"   # Claude Duet: set up with the waker, or its owner was asked to set up again
WAKER_FILE = "duet_waker.json"   # Claude Duet's waker: its MCP_TOOL_TIMEOUT and Duet's project id
# After the agent's name in the bots tool. It says what to do, not only what is: a Grok Bot asked to set up again often follows
# the setup text that is in its conversation from the first time, and calls only `bots` anew.
NO_MESSAGES = (", but its routine doesn't take messages now (deleted, paused or changed). If the person asked you to set up again, they mean "
               "this bot, and that is their OK to take it, though it's live: make its routine again, and don't add a new bot")
WAKER_LIVE_S = 300   # a waker that called wake_duet this recently is running: it wakes the Duet chat that started it
EVENTS = None   # server/connector/mcp_events.py Events, set by app.py: ChatGPT subscribes to a bot's messages (MCP events)
REWAKE_S = int(os.environ.get("CLOUD_REWAKE_S", "300"))   # messages Duet still hasn't fetched: wake it again after this
PING = 15
LINGER_S = int(os.environ.get("CLOUD_LINGER_S", "30"))   # a chat that events wake keeps one call open this long after a reply
LINGER_DUE_S = 5   # how long new messages wait for that call to open before they go out as an event after all
NOT_SENT = ("NOT_SENT: newer messages came before this answer, so nothing was sent. Here is everything again, with "
            "the new ones: answer it all together now.\n")
HAND_AGAIN = 2   # how often a batch is handed over again to an agent that did nothing about it (_unseen_batch)
AGAIN = ("\nAGAIN: these were handed over before, and no call came about them, so that answer may never have reached you. If you "
         "did handle one of them, don't do it twice: call skip with its chat.")
TOGETHER_S = 5   # a message this soon after a batch was handed over belongs with it (sent_together)
LINGER_PING = 2   # often: a chat that went away must not be handed a message
DOT_MISSED_S = int(os.environ.get("CLOUD_DOT_MISSED_S", "150"))   # a WAKE Dots hasn't fetched this long after = missed
DOT_SUBSCRIBE_S = int(os.environ.get("CLOUD_DOT_SUBSCRIBE_S", "60"))   # Dots subscribes 11 to 29 s after router_setup: this long after, it skipped it
DOT_GONE_S = int(os.environ.get("CLOUD_DOT_GONE_S", "10"))   # Dots' last subscription was ended: how long it has to make a new one (it may only replace it)
DUET_MISSED_S = int(os.environ.get("CLOUD_DUET_MISSED_S", "90"))   # the same for Claude Duet (_overdue)
WATCH_AFTER = int(os.environ.get("CLOUD_WATCHDOG_S", "360"))   # no next_events call for this long = router down
# A Claude Code session in the cloud that ends its turn sets a 5-minute alarm (send_later): it calls again 6 to 6.5 minutes later (seen 2026-12-31)
WATCH_AFTER_CLAUDE = int(os.environ.get("CLOUD_WATCHDOG_CLAUDE_S", "600"))   # so its owner hears only after this
# Claude Duet's channel is replaced every few hours and wakes again from its hourly routine, so it may be away longer
COMPUTER_QUIET_S = 6 * 3600   # a chat on the owner's computer, or one that loops in its ChatGPT turn: how long until the owner may be told again that it's away
WATCH_AFTER_DUET = int(os.environ.get("CLOUD_WATCHDOG_DUET_S", "4500"))
WATCH_AFTER_WAKER = int(os.environ.get("CLOUD_WATCHDOG_WAKER_S", "900"))   # its waker calls every 4.5 minutes: silent for this long = stopped. A deploy or a short outage is over sooner
DUET = "Claude Duet"
# Tools that change how events are routed. Their changes are saved to the database at once instead of with the
# throttled background save, so a restart or deploy right after setup can't lose them.
SAVE_NOW = {"router_setup", "webhook_key", "set_router_webhook", "listen"}


def on_computer(session_id):
    """Whether the bot's session runs on its owner's own computer: a Grok Build or Antigravity chat's, or Claude Code's."""
    return grokbuild.on_computer(session_id) or str(session_id).startswith(antigravity.SESSION) or computer.session(session_id)


# ---------------------------------------------------------------- a bot's relay

def load_relay(bot_id, token, state_dir, whatsapp_keys=None):
    """(R, R.wait): this tenant's relay (server/relay.py Relay) and its next_events reader (server/agents/claude/wait.py). With
    whatsapp_keys (a list, possibly empty) it speaks WhatsApp, and R.messenger is server/apps/whatsapp/api.py, which offers the
    same calls."""
    R = Relay(state_dir, "telegram" if whatsapp_keys is None else "whatsapp", token, whatsapp_keys or ())
    R.bot_id = str(bot_id)   # for whoever hears the reports (server/reports.py)
    return R, R.add("wait", wait)


# ---------------------------------------------------------------- a tenant


class Bot:
    APP = None   # the messaging app: each app's subclass names its own ("telegram", "whatsapp")

    def __init__(self, bot_id, state_dir, log):
        self.id, self.dir = str(bot_id), state_dir
        os.makedirs(state_dir, exist_ok=True)
        self.R, self.W = self._load_relay(state_dir)
        self.rs = self.R.tools
        self._own_avatar, self._set_avatar = self.R.identity.own_avatar, self.R.identity.set_avatar   # set_agent restores them
        self._log = log
        self.username = None
        self.update_lock = threading.Lock()
        self.gen_lock = threading.Lock(); self.gen = 0
        self.open_call = (0.0, None)   # the open next_events call: since when, whose session (next_events)
        self.last_poll = 0.0
        self.nothing_new = None   # the inbox's stamp (wait.py) when it was last read with nothing new in it
        self.waker_gen = 0; self.waker_poll = 0.0; self.wake_at = 0.0   # Claude Duet's waker (wake_duet), and MCP events
        self.new_listener = False   # a chat just subscribed to this bot's events: event_tick sends it what already waits
        self.old_listener = False   # the chat's subscription ended with its earlier connection: router_setup says so until it subscribes
        self.woken = (None, 0.0)   # the batch Claude Duet or a ChatGPT chat was last woken for (its id), and when it first was
        self.duet_call = 0.0   # when the agent last called any tool. Duet's waker's calls don't count
        self.replaced = False   # end_waits
        self.in_hand = None   # whether the agent took messages and hasn't asked for more and got none (NO ACTIONS) since. None: this server just started and doesn't know
        self.dot_upload = None   # (token, expires): the link router_setup gave Dots for its own picture
        self.inbox_lock = threading.Lock()   # next_events and wake_duet both read the inbox: one batch at a time
        self.lingering = 0   # open next_events calls after a reply (NEXT): new messages go to them, not to an event
        self.linger_due = 0.0   # until then, the call a reply just asked for (NEXT) is on its way
        self.batches = {}   # batches picked up lately: batch id -> the event that carried it, None for next_events (take_event)
        self.handed = None   # the batch next_events just handed over, until its answer (sent_together)
        self.unseen = None   # the batch next_events handed over, until any other call of the agent shows it got it (_unseen_batch)
        self.batch = self.held = (None, None)   # the last batch taken, and the held one: (its text, its chats), see _take_held
        self.rs.ON_ARRIVAL = self._on_arrival
        self.watch = {"since": time.time()}
        self.outage = Outage(self)   # what its owner was told about the agent having stopped
        self.stopped = False
        self.funcs = {k: v for k, v in self.rs.FUNCS.items() if k not in HIDDEN}
        self.funcs.update(fetch_image=self.t_fetch_image, fetch_file=self.t_fetch_file, router_setup=self.t_router_setup,
                          set_group_photo=self.t_set_group_photo)
        self.grok = Grok(self)
        self.grok_funcs = self.grok.funcs()
        self.grokbuild = GrokBuild(self)
        self.antigravity = Antigravity(self)
        self.on_agent = lambda t, agent: t.set_agent(agent)   # app.py also saves it: Grok Bot's and Grok Build's bots can change hands
        self.agent = None          # "Claude", "ChatGPT", "Grok Bot", "Grok Build", "Antigravity" or "Muse" once a sign-in approved this bot (ChatGPT: then Codex or Dots); see set_agent
        self.on_ready = None       # called once, the first time the agent finishes setting up (see became_ready)
        self.came_at = None        # when its last update came, before anything was done with it
        self.on_setup = lambda t, step: None   # the start sets it: a Muse's setup finished a step ("started", "identity", "ready")
        # the start sets them: a Muse or a Grok Bot doesn't answer (t, where its messages are or None, new: as in Outage.tell), or a Muse nears
        # its usage limit (server/agents/muse/quiet.py, server/agents/grokbot/quiet.py)
        self.on_silent = self.on_usage = None
        self.on_alert_answer = lambda t, key: None   # and this one: the owner answered the question in an alert (Outage.tapped). Returns what the alert says from then on, a text or (text, buttons)
        self.keep_state = lambda: None   # called when a change must outlive a crash; the start says how (app.py: to the database)
        self.agent_seen = 0        # when the agent last called one of our tools (so it's at work: no setup nudge)
        self.waiting = set()       # DMs told "connecting…" before the agent was set up: told here when it's ready
        self.away_told = {}        # chat -> when it was last told that no waker runs (away_due)
        self.noted = {}            # chat -> when it was last told the agent isn't set up yet
        self.support_fn = lambda: None   # the start sets it: the @username of a Telegram bot that takes support messages
        self.public = ""           # this server's public URL (start)
        self.muse = Muse(self)
        self.creator_fn = lambda: None   # the app sets it: who created this bot, before they write (Telegram's manager bot)
        # the app sets it: tell the owner another way, when they never opened this bot's chat (tell_owner). text is the bot's own words: it says
        # whose they are. with_code in server/apps/telegram/api.py makes a message of it: what a person copies is between ``` lines, and a
        # "💬 name: https://t.me/…" line is a button.
        # Returns whether it went, best as the message's id, for edit=<id> later: True, False (it can't be edited) or None (not now).
        # buttons: as in tell_owner; their taps go to self.outage.tapped
        self.tell_through = lambda t, text, buttons=None, edit=None: False
        self.agent_fn = lambda: None   # the app sets it: the agent that was connected to this bot, asked when it starts
        self.extra_tools = lambda platform, agent, app: []   # the app sets it: tools listed after the bot's own (tools())
        self.extra_args = {}       # the app sets it: arguments each of the bot's own tools also takes, {name: its schema}
        self.R.events.OBSERVER = self._observe   # what happened to each message, never what it said

    # ------------------------------------------------------------ what each app's bot does its own way
    def _load_relay(self, state_dir):
        """(this bot's relay, R, and its R.wait), for its app (load_relay)."""
        raise NotImplementedError

    def start(self, public):
        """Start taking messages (a webhook, poll loops...) and the bot's background loops."""
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def webhook(self, headers, body):
        """An HTTP status for a call to /tg/<bot>/...: only an app that takes webhooks answers them."""
        return 404

    def set_agent(self, agent):
        """The agent ("Claude", "Grok Bot"...) a sign-in connected: this bot's relay answers for its platform."""
        raise NotImplementedError

    def became_ready(self):
        """The agent finished its setup: say so, once, to whoever is waiting."""
        raise NotImplementedError

    def waker_note(self):
        """Claude Duet is set up and its waker isn't running yet: tell the owner (and whoever wrote meanwhile) DUET_WAKER_NOTE."""
        raise NotImplementedError

    def waiting_for_waker(self):
        """Claude Duet is set up, and its waker hasn't called yet: nothing would wake Duet, so the bot isn't ready to
        say so. Messages are still taken: the waker hands them over once it starts."""
        return self.duet() and bool(self.R.state.read_json(READY_FILE, {}).get("waker_pending"))

    def uses_waker(self):
        """Claude Duet, set up with a waker (one set up before it existed loops on next_events itself)."""
        return self.duet() and (self.waiting_for_waker() or bool(self.R.state.read_json(LEGACY_FILE, {}).get("waker_setup")))

    def no_waker(self):
        """Claude Duet needs a waker and none is running: it never started, or it hasn't called for WAKER_LIVE_S (counted
        from this server's start too, so a deploy gives it time to call again). Messages are taken, but Duet reads them
        only when the person writes to it."""
        if self.waiting_for_waker(): return True
        return self.uses_waker() and time.time() - max(self.waker_poll, self.watch["since"]) >= WAKER_LIVE_S

    def waiting_for_events(self):
        """Dots is set up, and hasn't subscribed to the bot's messages yet, or its subscription was ended: nothing would wake it, so
        the bot isn't ready to say so. Messages are still taken: they go out as an event once it subscribes. (Another ChatGPT chat may loop instead.)"""
        return self.chatgpt_kind() == "dot" and bool(self.R.state.read_json(READY_FILE, {}).get("events_pending"))

    def starting(self):
        """Set up, but nothing hands the agent its messages yet: "I'm ready" is still to come, to whoever writes meanwhile too."""
        return self.waiting_for_waker() or self.waiting_for_events()

    def _subscribe_late(self):
        """Whether Dots had its time to subscribe (from this server's start too, so a deploy gives it time), or the owner was told."""
        r = self.R.state.read_json(READY_FILE, {})
        wait = DOT_GONE_S if r.get("events_ended") else DOT_SUBSCRIBE_S
        return bool(r.get("events_told")) or time.time() - max(r.get("events_pending") or 0, self.watch["since"]) >= wait

    def _events_ended(self):
        """Whether Dots waits for a subscription because the one it had was ended, not because it never made one."""
        return self.waiting_for_events() and bool(self.R.state.read_json(READY_FILE, {}).get("events_ended"))

    def _keeps_ending(self):
        """Whether Dots' subscription was ended again and again, each time with messages in it that Dots never picked up (_subscribe_tick counts).
        Never on a server without a support: there, all we know is how to subscribe again."""
        return bool(self.support_link()) and self._events_ended() and self.R.state.read_json(READY_FILE, {}).get("events_cut", 0) >= DOT_CUT_OFTEN

    def _is_dots(self):
        """Whether the chat that was set up as Dots is Dots: its own id is "dot". Until January 2027 a chat on Instant was taken for it too."""
        return self.R.router.config_().get("session_id") == CHATGPT_SESSION + "dot"

    def _told_of_dots(self, r):
        """Whether the owner of a bot that a chat on Instant set up was sent to Dots, by a version from before INSTANT_NOTE: they hear once
        what really helps (r: READY_FILE)."""
        return bool(r.get("events_told")) and not r.get("instant_told") and not r.get("events_ended") and not self._is_dots()

    def _not_subscribed_note(self):
        note = (DOT_KEEPS_ENDING_NOTE if self._keeps_ending() else DOT_ENDED_NOTE if self._events_ended() else
                DOT_NOT_SUBSCRIBED_NOTE if self._is_dots() else INSTANT_NOTE)
        return note.replace("<event>", events_name()).replace("<bot>", self.handle()).replace("<support>", str(self.support_link()))

    def subscribed(self):
        """A chat subscribed to this bot's messages (mcp_events.py), which waits for our answer: what we say goes out beside it."""
        if self.waiting_for_events(): threading.Thread(target=self.now_listening, daemon=True).start()

    def unsubscribed(self, lasted=0, carried=False):
        """ChatGPT ended a subscription to this bot's messages (mcp_events.py), which lasted so many seconds. When it was Dots' last one, nothing wakes Dots any more:
        it waits for a new one as after its setup (waiting_for_events), so nothing shows "typing" from now on, and the owner is told
        once if none comes within DOT_GONE_S. Another ChatGPT chat may loop from here on: it gets the time a loop has. A bot
        that was picked again in a sign-in waits for its setup, which says what's missing. carried: its events had the messages in them, so
        Dots names the batch when it picks one up (take_event): one that still waits was never picked up."""
        if self.events_on() or not self.chatgpt_kind() or self.reconnecting(): return
        self._report_subscription("ended", lasted)
        if self.chatgpt_kind() != "dot": self.last_poll = max(self.last_poll or 0.0, self.waker_poll); return
        unheard = carried and EVENTS.carries(self._held_answer())
        with self.R.state.editing(READY_FILE) as r:
            r["events_pending"] = int(time.time()); r["events_ended"] = True
            r["events_unheard"] = unheard
        if self.events_on(): return self.now_listening()   # a new one came this very moment
        threading.Thread(target=self._ended_tick, daemon=True).start()

    def _report_subscription(self, step, seconds): reports.subscription(self.owner() or self.creator_fn(), self.id, self.agent, step, max(0, round(seconds)))

    def _ended_tick(self):
        """Tell the owner in seconds, not at the watchdog's next look. After a restart in between, the watchdog does it."""
        try:
            self.keep_state(); time.sleep(DOT_GONE_S)
            if not self.stopped and not self.reconnecting() and self.waiting_for_events(): self._subscribe_tick()
        except Exception: self.log("telling that the subscription ended failed:", traceback.format_exc(limit=2))

    def now_listening(self):
        """Dots' subscription is there, its first or a new one: now messages wake it, so the bot is ready. Once, whoever sees it first."""
        st = self.R.state
        self.waker_poll = time.time()   # it listens from now on: the watchdog must not take the wait for an outage
        with st.editing(READY_FILE) as r:
            if EVENTS and not EVENTS.has(self.id): return   # ended again before we got here
            since = r.pop("events_pending", None)
            if not since: return
            ended = r.pop("events_ended", None); told = r.pop("events_told", None); r.pop("events_unheard", None); r.pop("events_unreported", None)
            if told and not ended: r.pop("notified", None)   # they heard that it isn't ready: they hear that it is
            new = not r.get("notified")
        if new:   # "I'm ready" says it's back
            with st.editing(st.ROUTER) as r: [r.pop(k, None) for k in ("down_alerted", "back_pending", "alert_held")]
        # what the last subscription brought and nobody picked up goes out again with this one, and gets its own time (_overdue)
        with st.editing(st.ROUTER) as r: r.pop("wake_missed", None)
        if ended: self._report_subscription("back", time.time() - since)
        self.log("dot: subscribed to its messages"); self.became_ready(); self.keep_state()
        if ended and told:   # the message that said so says that it's back
            with st.editing(st.ROUTER) as r: r["back_pending"] = True
            self._back_tick()

    def away_note(self, chat=None):
        """What to tell someone who writes (the owner, or whoever writes in this chat) while no waker runs, before Dots subscribed, while Grok
        Bot's routine doesn't take messages, or while the agent hasn't picked up what it was woken for, or None. While there is something to tell, nothing shows "typing"."""
        if note := self.grok.away_note(chat): return note
        if self.waiting_for_events():
            if self._events_ended() and self._not_the_owners(chat): return AWAY_OTHERS
            return self._not_subscribed_note() if self._events_ended() or self._subscribe_late() else DOT_STARTING_NOTE
        if self.no_waker(): return DUET_WAKER_NOTE if self.waiting_for_waker() else DUET_STOPPED_NOTE
        if not self.wake_missed(): return None
        if not self.duet() and self._not_the_owners(chat): return AWAY_OTHERS
        return self.missed_note()

    def _not_the_owners(self, chat):
        """Whether chat is known, and isn't the owner's own: nobody there can do what the owner's notes say."""
        return chat is not None and str(chat) != (self.R.state.owner_chat() or str(chat))

    def group_away_due(self):
        """Whether to remind the owner that somebody wrote in a group while no waker runs, counting it as done: at most once in
        GROUP_AWAY_EVERY. The watchdog's alert comes first: a waker that's only late, after a deploy say, isn't an outage yet.
        Not while Duet itself is calling, as its owner wrote to it: then it does read the messages."""
        if not self.no_waker() or time.time() - self.duet_call < WAKER_LIVE_S: return False
        return (self.wake_missed() or _alerted(self.R.router.config_())) and self.away_due(self.R.state.owner_chat(), GROUP_AWAY_EVERY)

    def missed_note(self):
        if self.duet(): return DUET_MISSED_NOTE
        return (f"⚠️ {self.chatgpt_name()} didn't pick up new messages to this bot.\n\n"
                f"To have them answered, open {self.chatgpt_where()} in ChatGPT and send:\n```\n{self.chatgpt_say()}\n```")

    def _overdue(self):
        """The id of the batch that Claude Duet, or a ChatGPT chat or Dots that events wake, should have picked up by now, or
        None. Its time counts from the batch's first wake, or from the agent's last call if that came later. Until the agent
        has heard NO ACTIONS it may be on a long task, also after a reply ("I'll take it on"): then it gets as long as "typing"
        does, from its last call. A restart forgets whether ChatGPT was on one, so it may be, counted from the start. A batch
        this server hasn't woken the agent for (it was held before a restart) isn't late yet: event_tick does that within a
        second, and Duet's waker gets its time to call again."""
        duet = self.duet()
        if self.waiting_for_waker() or not (duet or self.events_on()): return None
        held = self._held_answer()   # before woken: event_tick and wake_duet set them the other way round
        if not held: return None
        batch, (woken, at) = _batch_of(held), self.woken
        if woken != batch: return batch if self.no_waker() else None
        now, call, busy = time.time(), self.duet_call, self.in_hand
        if busy is None and not duet: call, busy = max(call, self.watch["since"]), True
        if busy and now - call <= self.R.replies._ttl(): return None
        return batch if now - max(at, call) > (DUET_MISSED_S if duet else DOT_MISSED_S) else None

    def wake_missed(self):
        """Whether the messages that wait are the ones the owner was told Claude Duet or ChatGPT didn't pick up. It ends by
        itself once the agent takes them."""
        r = self.R.router.config_(); told = r.get("wake_missed")   # first: activity_tick asks every second
        # without inbox_lock: next_events holds it while it waits for the rest of an album, and that rest asks this on its way in
        return (bool(told) and (self.duet() or str(r.get("session_id")).startswith(CHATGPT_SESSION))
                and _batch_of(self._read_held()) == told)

    def support_link(self):
        """Where the owner gets help with this bot: a chat with who runs the server, which hears which bot it is. None when it takes no support messages."""
        name = self.support_fn(); return f"https://t.me/{name}?start=help_{self.id}" if name else None

    def still_setting_up(self):
        """What the owner is told when they write again before the setup is done: the message isn't kept, and where to look."""
        agent = self.agent
        if not agent: return self._not_ready_text()
        if self.connect_note and agent != "Muse": check = f"Check your terminal: its last step connects {agent} to me."
        elif agent in CHATGPT_AGENTS: check = "Check ChatGPT: in a chat on Medium or higher (or in Dots), say:\n```\nStart Switchboard\n```"
        elif agent == "Claude": check = "Check Claude: if it's waiting for you, say:\n```\ndone\n```"
        else: check = f"Check {agent}: the setup may be waiting for you there."
        support = self.support_fn()
        where = "tap the button below." if self.APP == "telegram" else f"write to @{support} on Telegram for support."   # the button is on the message (handler.support_button)
        return (f"⏳ Setup is still in progress, so I didn't get your message. {check}" + ("\n" if check.endswith("```") else "\n\n") +
                "Send it again once I say I'm ready."
                + (f" If something is wrong, {where}" if support else ""))

    def in_its_app(self, text):
        """What to answer the owner when they write the bot the words that a note gave them for their agent (AGENT_WORDS anywhere in
        the message): where to send them. None for any other message, and while the agent listens."""
        if text.startswith("/") or not AGENT_WORDS.search(text): return None
        to = self._where_to_say()
        return f"👉 I can't do that from here. Open {to[0]} and send:\n```\n{to[1]}\n```" if to else None

    def _where_to_say(self):
        """(where the owner writes to their agent, what gets it going) while it isn't set up, or stopped and they were told so.
        None when it listens, or when words aren't what it takes."""
        claude, duet, work = "Claude, go to the chat where you started the setup,", "the Claude app, go to your Claude Duet chat,", "ChatGPT, go to a chat on Medium or higher (or to Dots),"
        if not self.ready() or self.reconnecting():
            if self.connect_note: return None   # its last step is in a terminal
            return (work, "Start Switchboard") if self.agent in CHATGPT_AGENTS else (claude, "done") if self.agent in ("Claude", "Claude Duet") else None
        if self.waiting_for_events(): return None   # it takes the whole line that the note has
        r = self.R.router.config_()
        if not r.get("session_id"): return self.muse.quiet.set_up_again()   # Grok Bot, a Muse: no session that words could bring back
        if self.no_waker(): return duet, "restart Switchboard"
        missed, sid = self.wake_missed(), str(r.get("session_id"))
        if not missed:
            told = _alerted(r) or r.get("computer_told")
            if not told or self.seen() and time.time() - self.seen() <= self.watch_after(): return None
        if self.duet(): return duet, "check Switchboard" if missed else "restart Switchboard"
        if sid.startswith(CHATGPT_SESSION): return f"{self.chatgpt_where()} in ChatGPT", self.chatgpt_say()
        if sid.startswith(grokbuild.SESSION): return grokbuild.chat_link(sid) or "its chat in Grok Build", "continue"
        if sid.startswith(antigravity.SESSION): return "its chat in Antigravity", "continue"
        return "its session in Claude Code" if computer.session(sid) else f"https://claude.ai/code/{sid}", "resume"

    def away_due(self, chat, every=AWAY_EVERY):
        """Whether to send this chat the away note now (once in so many seconds), counting it as sent. Not while Dots may only be replacing its
        subscription (DOT_GONE_S)."""
        if self._events_ended() and not self._subscribe_late(): return False
        with self.gen_lock:
            if time.time() - self.away_told.get(str(chat), 0) < every: return False
            self.away_told[str(chat)] = time.time(); return True

    def all_handed(self, key):
        """Whether the agent was handed every message of this chat or topic. Its guide has it answer them in one reply and
        handle a batch before it asks for the next, so after a reply nothing is open and typing stops. False when that
        can't be told: a message is coming in right now, a held batch was read back after a restart, or the agent gets its
        messages another way (Grok Bot: still_open, or a run for each one; Muse: server/agents/muse/cli.py replied)."""
        if self.agent in ("Grok Bot", "Muse") or self.update_lock.locked(): return False
        W = self.W
        try:
            with self.inbox_lock:
                if self._read_held() and (not self.held[1] or key in self.held[1]): return False
                new = W.items_for(W._lines()[W._int_file(W.DONE):])
        except OSError: return False
        return not any("chat_id" in d and not d.get("maybe_for_you") and self.R.router.key_of(d) == key for _, d in new)

    def still_open(self, key, n, at=None):
        """How many of the n open messages of this chat or topic a reply leaves open. at: when the reply was started; None: it
        was skip."""
        if self.agent == "Grok Bot" and self.grok.P.OWN and at: return self.grok.P.still_open(key, n, at, self.update_lock.locked())
        return 0 if self.all_handed(key) else n - 1

    def owner_chats(self):
        """[(session key, title)] of the owner's own chats with the bot."""
        raise NotImplementedError

    def tell_owner(self, text, other=None, markdown=False, buttons=None, **extra):
        """Every notice to the bot's owner goes through this one function: it says it in their chat with the bot, or another way
        when they never opened it. Never raises. Returns a Told. (Telegram's is in its handler.py.) That the agent stopped, or is
        back, is for self.outage to say: it decides whether that's a new message."""
        raise NotImplementedError

    def retell_owner(self, text, note=None, anew=False, over=False):
        """tell_owner, for a problem that goes on, or comes back: at most once a day, in place of the one before. Returns the note, for
        the next time. (Telegram's is in its handler.py.)"""
        raise NotImplementedError

    def edit_notice(self, way, message, text, buttons=None):
        """Edit what tell_owner sent. True, False (it can't be edited, as nothing can on WhatsApp), or None (not now)."""
        return False

    def take_back(self, message):
        """Delete a notice in the bot's own chat. Whether that worked: never on WhatsApp."""
        return False

    def _through(self, text, **more):
        """tell_through, for tell_owner and edit_notice. One that breaks is no way."""
        try: return self.tell_through(self, text, **more)
        except Exception as e: self.log("telling the owner another way failed:", type(e).__name__, str(e)[:200]); return False

    def _alert(self, text, new=True, remind=False):
        """Tell the owner that the agent stopped (Outage.tell). When they never opened the bot's chat and there's no other way,
        it's kept until they do (held_alert). Never tried again by itself. Returns what became of it, for the log."""
        st = self.R.state; told = self.outage.tell(text, new=new, remind=remind)
        if told.edited or told.way != "bot": self.away_told.pop(st.owner_chat(), None)   # that chat heard nothing now: its next message gets the note (away_due)
        if told.edited: return "owner told already: their message is up to date"
        if told.error: self.log("watchdog alert failed:", type(told.error).__name__, str(told.error)[:200])   # e.g. a revoked WhatsApp key
        kept = not told and self.R.config.never_opened(told.error)
        with st.editing(st.ROUTER) as w:
            w.pop("alert_held", None)   # an earlier outage's
            if kept: w["alert_held"] = text
        return ("owner alerted (once)" if told.way == "bot" else "owner alerted another way (once): they never opened the bot" if told else
                "owner not alerted: kept until they open the bot" if kept else "owner not alerted")

    def held_alert(self):
        """The alert that waits for the owner to open the bot's chat, taken out of the state: it's told once. None when there
        is none, or when it's no longer true."""
        st = self.R.state
        if not self.R.router.config_().get("alert_held"): return None
        with st.editing(st.ROUTER) as w: text = w.pop("alert_held", None); r = dict(w)   # two messages at once: one gets it
        self.keep_state()
        if not text or self.reconnecting(): return None
        listens = not self.went_silent()
        told = r.get("computer_told") and (on_computer(r.get("session_id")) or not listens)   # _quiet_alert
        true = told or self.wake_missed() or self.waiting_for_events() or bool(self.grok.away_note()) or (_alerted(r) and not listens)
        return text if true else None

    def _clear_activity(self):
        """Stop every chat's typing indicator and Thinking… placeholder (the agent is gone, so none is true)."""
        R = self.R
        for key in os.listdir(R.config.TYP) if os.path.isdir(R.config.TYP) else []:
            try: R.messenger.clear_activity(key)
            except Exception: pass   # one chat failing (left, blocked…) never stops the others

    def session_title(self):
        """The title the bot's agent session gives itself."""
        return f"{guides.APP_NAMES.get(self.APP, 'Switchboard')} {self.handle()}"

    # ------------------------------------------------------------ shared
    def log(self, *a):
        parts = [self.R.config.redact(str(x)) for x in a]
        self._log(f"[{self.id}]", *parts)
        reports.event(self.id, "log", {"line": " ".join(parts)})

    def owner(self):
        return str(self.R.access.load().get("owner") or "") or None

    def _sender(self, d, dm):
        """Who wrote a message. dm: its chat, when it's a private one: a DM's event names its chat, which is its sender."""
        return d.get("user_id") or dm

    def _observe(self, kind, d):
        """server/events.observe: one report per message that reached the bot, delivered to the agent or skipped
        (a group message that never got to it, and why). A try that the agent's side didn't take ("undelivered") is neither,
        so a message that had to be tried again counts once. Nor is what the agent's side dealt with itself ("handled"): a
        /status the server answered, an edit that changed nothing. Ids, flags and the chat's type only (server/reports.py)."""
        if kind in ("undelivered", "handled") or not reports.heard("message") or any(k in d for k in ("group_added", "group_removed", "group_migrated")): return
        cid = d.get("chat_id")
        if cid is None: return
        owner = self.owner() or self.creator_fn()
        private = str(cid).lstrip("-").isdigit() and int(cid) > 0
        sender = self._sender(d, cid if private else None)
        flags = {}
        if kind == "skipped":
            flags = dict(from_bot=bool(d.get("is_bot")), reply=bool(d.get("reply")), has_media=bool(d.get("has_media")),
                         reason=str(d.get("reason") or "not_addressed"))
        elif d.get("maybe_for_you"): flags["smart_mode"] = True
        reports.message(self.id, self.agent, owner, cid, private, bool(owner) and str(sender) == str(owner), kind == "emitted", **flags)

    def disconnect(self):
        """The owner disconnected their agent from the manager bot (/mybots): it's let go, and the
        owner and the people they allowed stay. Until an agent connects again, the bot says it isn't set up yet."""
        with self.update_lock: self._let_go()
        self.log("disconnected by the owner: the agent is let go")

    def _let_go(self):
        """Forget the connected agent: its router and routes, Grok Bot routines, Muse hooks. Under update_lock."""
        from server.agents.grokbot import GROK_FILE
        from server.agents.muse import MUSE_FILE
        self.grokbuild.stand_down(); self.antigravity.stand_down()
        self.grok.kept.to_inbox()
        R, st = self.R, self.R.state
        self.outage.forget()
        for f in (st.ROUTER, st.ROUTES, READY_FILE, TIMEOUT_FILE, LEGACY_FILE, GROK_FILE, MUSE_FILE, OUTAGE_FILE):
            if os.path.exists(st.path(f)): os.remove(st.path(f))
        self.grok.P.WEBHOOK, self.grok.old = None, False
        self.grok.use_memory()
        self.muse.on, self.muse.bell = False, None
        R.events.set_emit(R.tools.event_sink)   # events wait in the inbox for the next agent
        self.agent = self.unseen = None
        self.waiting.clear()
        with self.gen_lock: self.gen += 1   # an open next_events call of the old router ends now

    def status(self):
        """One line for the owner's /mybots: which agent answers, and whether it's listening right now."""
        if not self.agent: return "no agent connected yet"
        if self.agent not in SESSION_AGENTS: return f"{self.agent} connected" + (", ⚠️ it doesn't get new messages" if self.grok.away_note() else "")
        name = DUET if self.duet() else self.agent
        if self.reconnecting(): return f"{name} reconnecting…"
        if not self.R.router.config_().get("session_id"): return f"{name} connected, setting up…"
        if self.no_waker(): return f"{name} connected, ⚠️ its waker isn't running"
        if self.waiting_for_events(): return f"{name} connected, " + ("⚠️ it no longer gets new messages" if self._events_ended() else "⚠️ new messages don't reach it yet" if self._subscribe_late() else "setting up…")
        if self.wake_missed(): return f"{name} connected, ⚠️ it didn't pick up new messages"
        down = time.time() - (self.seen() or self.watch["since"]) > self.watch_after()
        return f"{name} connected, ⚠️ not listening" if down else f"{name} listening 🟢"

    def router_state(self, session_id=None):
        """Who runs this bot, for the bots tool: ("this" | "live" | "idle" | "free", where). "this": the session asking;
        "live": another router is listening (where: its claude.ai/code link, a ChatGPT chat, or "Claude Duet"); "idle": its router
        stopped listening; "free": no agent runs it yet (or a sign-in just picked it and its new router is on the way)."""
        if self.agent and self.agent not in SESSION_AGENTS:
            if self.reconnecting(): return "free", self.agent   # a sign-in picked it again: its new routine is on the way
            # still "live" when its routine refuses messages: it may only be paused, so no other agent takes the bot without a word.
            # A session that asks with its id is another agent's setup: what to do isn't for that one
            lost = not session_id and self.grok.active() and self.grok.kept.refused
            return ("live" if self.ready() else "free"), self.agent + (NO_MESSAGES if lost else "")
        sid = self.R.router.config_().get("session_id")
        if not sid or self.reconnecting(): return "free", None
        where = session_where(sid, self.duet())
        if session_id and sid == session_id: return "this", where
        down = time.time() - (self.seen() or self.watch["since"]) > self.watch_after()
        return ("idle" if down else "live"), where

    def handle(self):
        """@username, as the agent and the person call the bot (its id until Telegram told us its username)."""
        return f"@{self.username}" if self.username else self.id

    # ------------------------------------------------------------ the agent this bot answers to
    def own_name(self):
        """The agent's own name, if it gave one (name.txt: Dots' from its profile, a Muse's), else ""."""
        try: return open(os.path.join(self.dir, "name.txt"), encoding="utf-8").readline().strip()
        except OSError: return ""

    def apply_identity(self):
        """The agent gave its own name or picture (name.txt, avatar.png in the state dir): the bot takes them now."""
        with self.update_lock:
            self.R.identity.setup_identity(self.R.access.load(), force=True)
        self.log("identity: the agent's own name and picture set" +
                 (" (the name once Telegram allows it)" if self.R.access.load().get("name_pending") else ""))

    # ------------------------------------------------------------ ready = the agent finished setting up
    def ready(self):
        """Claude and ChatGPT: router_setup was called. Grok Build and Antigravity: listen was. Grok Bot: its webhook is set. Muse: its hooks are set."""
        return bool(self.R.router.config_().get("session_id")) or self.grok.active() or self.muse.ready()

    def reconnect(self):
        """A sign-in picked this bot again while an earlier router is on record (the connector was reconnected, a
        new session will set up). Until that router_setup: DMs are still taken, and each chat is told once that the
        agent is reconnecting; the old router isn't watched; and setup ends with "I'm ready" again."""
        st = self.R.state
        sid = self.R.router.config_().get("session_id")
        if not sid:
            if not self.grok.active(): return
            # Grok Bot: the earlier routine is on record, so the bot showed as taken ("live"). Until the new routine's
            # webhook is set (grokbot t_set_router_webhook), the bots tool shows it free, so this Bot sets it up again
            with st.editing(READY_FILE) as r: r.pop("notified", None); r["reconnecting"] = int(time.time())
            self.log("reconnecting: waiting for the agent's setup")
            self.tell_setting_up()
            return
        self.waiting.clear()   # before the flag: a DM right after it must stay noted, or it's told twice
        with st.editing(st.ROUTER) as w: w["down_alerted"] = sid; w.pop("back_pending", None)
        with st.editing(READY_FILE) as r:
            for k in ("notified", "events_pending", "events_ended", "events_told", "events_unreported", "events_cut"): r.pop(k, None)
            r["reconnecting"] = int(time.time())
        self.log("reconnecting: waiting for the new router's setup")

    def tell_setting_up(self):
        """A new setup of the bot began, and its agent goes on with it by itself: the owner hears it in their chat with the bot, before they write. (Telegram's is in its bot.py.)"""

    def reconnecting(self):
        """Since when, or a false value."""
        return self.R.state.read_json(READY_FILE, {}).get("reconnecting")

    def reconnected(self):
        """The new router (or routine) is set up: the bot is no longer waiting for it."""
        with self.R.state.editing(READY_FILE) as r: r.pop("reconnecting", None)

    # ------------------------------------------------------------ next_events (wait.py, as a long-poll)
    # ------------------------------------------------------------ how long a call may wait (the session's MCP_TOOL_TIMEOUT)
    def _timeout(self):
        t = self.R.state.read_json(TIMEOUT_FILE, None)
        if t is None and self.R.router.config_().get("session_id"):
            # a router set up before this check existed: its setup required MCP_TOOL_TIMEOUT=2400000 (and a cut call
            # still drops it back to short waits)
            t = {"ms": 2_400_000, "at": time.time(), "assumed": True}
            with self.R.state.editing(TIMEOUT_FILE) as x: x.update(t)
        t = t or {}
        # on a computer the limit is that one session's (the desktop app's isn't the terminal's): another one says its own
        now, told = self.R.router.config_().get("session_id"), t.get("sid")
        return {} if told != now and (computer.session(now) or computer.session(told)) else t

    def set_client_timeout(self, value):
        try: ms = int(str(value).strip() or 0)
        except ValueError: ms = 0
        with self.R.state.editing(TIMEOUT_FILE) as t: t.update(ms=ms, at=time.time(), sid=self.R.router.config_().get("session_id"))
        self.log(f"router's MCP_TOOL_TIMEOUT: {ms} ms -> waits of {self.wait_limit()} s")

    def wait_limit(self):
        t = self._timeout(); ms = t.get("ms")
        if not ms or ms < 70_000: return WAIT_SHORT
        if computer.session(t.get("sid")): ms = min(ms, computer.APP_CUT_MS)
        return max(WAIT_SHORT, min(WAIT_MAX, ms // 1000 - 15))

    def needs_timeout_check(self):
        t = self._timeout()
        if "ms" not in t: return True
        if t["ms"] >= computer.APP_CUT_MS and computer.session(t.get("sid")): return False   # on a computer it never grows past that
        return self.wait_limit() < WAIT_MAX and time.time() - t.get("at", 0) >= RECHECK_S

    def call_was_cut(self, after_s):
        """Claude Code ended a next_events call before we answered: its limit is lower than we thought."""
        if after_s >= self.wait_limit(): return
        if computer.session(self.R.router.config_().get("session_id")):   # it would report the same number again: go by what happened
            return self.set_client_timeout(0)
        with self.R.state.editing(TIMEOUT_FILE) as t: t.clear()
        self.log(f"next_events was cut after {after_s:.0f}s: back to {WAIT_SHORT} s waits until the router reports MCP_TOOL_TIMEOUT")

    def _where(self, said):
        """A new bot's first Claude Code session waits for messages: tell the log and the reports where it runs, once per bot.
        said: what the session passed as runs_in."""
        st = self.R.state
        if not self.R.router.config_().get("say_where"): return
        with st.editing(st.ROUTER) as r: r.pop("say_where", None); sid = r.get("session_id")
        if self.agent != "Claude": return
        place = computer.place(sid, said)
        self.log(f"Claude Code runs in: {place}")
        reports.runs_in(self.owner() or self.creator_fn(), self.id, self.agent, place)

    def next_events(self, ping, wait_s=None, mcp_tool_timeout=None, chatgpt=False, runs_in=None, sign_in=None, plain=False):
        """Block until events need the session, then return its ANSWER block. A newer call supersedes an older one.
        ChatGPT: waits of CHATGPT_WAIT at most, and never CHECK_TIMEOUT (it has no MCP_TOOL_TIMEOUT). plain: a chat on Instant, which
        can't subscribe (server/app.py says so)."""
        if chatgpt and sign_in and self.events_on() and EVENTS.only_other_sign_ins(self.id, sign_in):
            # the connector was connected again, and the chat goes on as before: Dots says it listens, and nothing wakes it
            return ("ROUTER_NOT_SET_UP: this connector was connected again, so your listener from before doesn't wake you any "
                    "more. Call router_setup again now, then subscribe anew as its LISTEN line says.")
        if chatgpt and self.events_on():   # an event woke the chat: it fetches what woke it, at once
            if not wait_s or int(wait_s) <= 2: self.linger_due = 0.0; return self._next_events(ping, 2)
            # after a reply (NEXT): a quick follow-up reaches the chat here, without the ~15 s ChatGPT takes to start a run
            with self.gen_lock: self.lingering += 1; self.linger_due = 0.0   # event_tick leaves new messages to this call
            try: out = self._next_events(ping, min(int(wait_s), LINGER_S), LINGER_PING)
            finally:
                with self.gen_lock: self.lingering -= 1
            return out + "\nEnd your turn now: an event wakes you when messages arrive." if out == "NO ACTIONS" else out
        if plain: return self._next_events(ping, 2) + "\n" + ON_INSTANT
        if chatgpt and self.chatgpt_kind() == "dot":   # Dots never waits in its own chat: events wake it
            return self._next_events(ping, 2) + ("\nNOT_SUBSCRIBED: nothing wakes you when messages to " + self.handle() +
                " arrive. Subscribe to this connector's " + events_name() + " event with {\"bot\": \"" + self.handle() + "\"} now.")
        if chatgpt:
            return self._next_events(ping, min(int(wait_s or CHATGPT_WAIT), CHATGPT_WAIT), again=True)
        self._where(runs_in)
        # Its app ended the last call, and it called again before our next ping found that out (seen 2026-12-27: every wait was cut)
        sid, (since, whose) = self.R.router.config_().get("session_id"), self.open_call
        self.open_call = (0.0, None)
        if since and whose == sid and computer.session(sid) and time.time() - since >= WAIT_SHORT: self.call_was_cut(time.time() - since)
        if mcp_tool_timeout is not None: self.set_client_timeout(mcp_tool_timeout)
        if self.needs_timeout_check():
            return ("CHECK_TIMEOUT: report this session's MCP_TOOL_TIMEOUT, as next_events' description says, by calling "
                    'next_events with {"mcp_tool_timeout": "<the number>"}.')
        wait_s = min(int(wait_s or WAIT_MAX), self.wait_limit())
        t0 = time.time(); self.open_call = mine = (t0, sid)
        try: out = self._next_events(ping, wait_s, again=True)
        except (BrokenPipeError, ConnectionResetError):
            if self.open_call is mine: self.call_was_cut(time.time() - t0)
            raise
        finally:
            if self.open_call is mine: self.open_call = (0.0, None)
        return out + DUET_NO_WAKER.replace("<bot>", self.handle()) if out == "NO ACTIONS" and self.no_waker() else out

    def _next_events(self, ping, wait_s, ping_every=PING, again=False):
        """again: hand over once more what the agent did nothing about (not for a chat that events wake: they keep their own books)."""
        W = self.W
        with self.gen_lock:
            self.gen += 1; me = self.gen
        for p in (W.INBOX, W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        self.last_poll = time.time()   # it's here, also when it gets what it had before at once
        if again and (text := self._unseen_batch()): return self._hand(text, True) + AGAIN
        t_start = time.time()
        end = t_start + max(1, min(int(wait_s or WAIT_MAX), WAIT_MAX))
        last_ping = time.time()
        while time.time() < end and not self.replaced:
            self.last_poll = time.time(); seen = self.rs.ARRIVALS
            if self.gen != me:
                at, where = getattr(self, "moved", (0, None))
                if at > t_start:   # the person moved this bot to another session while this call waited
                    return ("MOVED " + json.dumps({"bot": self.handle(), "session": where}) +
                            "\nThe person moved this bot to another session. Stop the loop.")
                return "SUPERSEDED: a newer next_events call is open. End your turn."
            ready = self._take_held()
            if ready: return self._hand(ready, again)
            try: text = self._take_batch()
            except self.R.router.NotSetUp: return "ROUTER_NOT_SET_UP"   # events stay unread
            if text: return self._hand(text, again)
            if text is not None: continue   # a batch that needed nothing: look again at once
            if time.time() - last_ping >= ping_every:
                ping(); last_ping = time.time()
            self.rs.wait_new(seen, 1)
        self.in_hand = False   # it asked for more, so it's done with what it had
        return "NO ACTIONS"

    def _on_arrival(self):
        """A message is in the inbox: a bot ChatGPT subscribed to sends its event now, not at the next tick."""
        if EVENTS and EVENTS.has(self.id): EVENTS.arrived.set()
        h = self.handed
        if h and time.time() - h["at"] <= TOGETHER_S: h["more"] = True

    def _unseen_batch(self):
        """What the agent was handed and did nothing about, with everything that came since, or None. A call that ends in sleep
        (a closed laptop, a closed app) or with the network looks open from here for minutes, so its answer goes nowhere. An agent that got
        it makes a call about it (send, skip, fetch_image…) before it asks for more. More than once: the first call after the
        sleep can be a dead one too (seen 2026-12-28). At most HAND_AGAIN times, for an agent that has it and does nothing."""
        u = self.unseen
        if not u: return None
        if u["again"] >= HAND_AGAIN: self.unseen = None; return None
        text, chats, more = u["text"], u["chats"], None
        with self.inbox_lock:
            held, (known, later) = self._read_held(), self.held
            if chats and held and later and known == held:   # what was held since: a /new or /stop in it counts for these too
                chats = {k: dict(c, lines=list(c["lines"])) for k, c in chats.items()}
                for k, c in later.items():
                    if k in chats and not any(x.startswith("NEW ") for x in c["lines"]): chats[k]["lines"] += c["lines"]
                    else: chats[k] = c
                text = guides.app_reminder(self.app()) + "\n" + self.R.router.render(chats)
                os.remove(self._held_path()); self.held = (None, None); self._picked_up(held, None)
            if chats:
                try: more = self._read_inbox(True, chats)
                except self.R.router.NotSetUp: pass
            if more == "": self.unseen = None; return None   # the bot was removed from that group meanwhile
            if more: text = more
            else: self.batch = (text, chats)
        u["again"] += 1
        self.log("next_events: no call came about the last messages, so they are handed over again")
        return text

    @staticmethod
    def _wants_answer(chats):
        """Whether the agent makes a call about this batch, by its guide: not for a group message that may not be for it, an
        edit, a reaction, or what came before a /stop."""
        def asks(line):
            if not line.startswith("EVENT "): return line.startswith("GROUP ")
            try: ev = json.loads(line[6:])
            except ValueError: return True
            return not (ev.get("maybe_for_you") or ev.get("edited") or str(ev.get("text") or "").startswith("[reaction]"))
        for c in chats.values():
            stop = max((i for i, l in enumerate(c["lines"]) if l.startswith("STOP ")), default=-1)
            if any(asks(l) for l in c["lines"][stop + 1:]): return True
        return False

    def _hand(self, text, again=False):
        """next_events returns this batch. One chat's batch is remembered until its answer, for sent_together; with
        several chats some may be answered already, so nothing is taken back."""
        chats = self.batch[1] if self.batch[0] == text else None
        self.handed = {"at": time.time(), "text": text, "chats": chats, "more": False} if chats and len(chats) == 1 else None
        if self.handed and len(self.W._lines()) > self.W._int_file(self.W.DONE): self.handed["more"] = True   # came just now
        self.in_hand = True; reports.handed(self.id)
        if again:
            told = self.unseen["again"] if self.unseen else 0
            self.unseen = {"text": text, "chats": chats, "again": told, "at": time.time()} if not chats or self._wants_answer(chats) else None
        return text

    def sent_together(self, chat):
        """The first reply to a batch. A session that was already waiting gets a message the moment it arrives, so what
        was sent with it (a comment, then the message it forwards; "fix it", then "wait, don't") comes after. If that
        came within TOGETHER_S, the reply isn't sent: this returns everything, to answer together. Once per batch."""
        h, self.handed = self.handed, None
        if not (h and h["more"]): return None
        key = next(iter(h["chats"]))
        if str(chat) != str(key): return None
        W = self.W
        with self.inbox_lock:
            if not any("chat_id" in d and self.R.router.key_of(d) == key for _, d in W.items_for(W._lines()[W._int_file(W.DONE):])): return None
            try: more = self._read_inbox(True, h["chats"])
            except self.R.router.NotSetUp: return None
        if not more or more == h["text"]: return None
        self.log("a reply held back: newer messages came with the ones it answers")
        return self._ours(NOT_SENT + more)

    def _take_batch(self, settle=True):
        """The inbox's new events as the router's text: None when there are none, "" when they need nothing (a bot
        added to a group, a group message not for the bot, /status …). settle=False: don't wait for the rest of an
        album, as the batch is held and its rest joins it (_take_held)."""
        with self.inbox_lock: return self._read_inbox(settle)

    def _read_inbox(self, settle, chats=None):
        """_take_batch, under inbox_lock. chats: a batch the agent hasn't seen, which the new events join."""
        W = self.W; now = W.stamp()
        if now and now == self.nothing_new: return None   # a call that waits asks every second
        done = W._int_file(W.DONE)
        if len(W._lines()) <= done: self.nothing_new = now; return None   # as it was before looking: what came since has another stamp
        new = W.collect(done, settle)
        chats = W.gather(W.items_for(new), chats)   # NotSetUp: the events stay unread
        text = self.R.router.render(chats) or ""
        W.mark_read(done + len(new))
        if text: text = guides.app_reminder(self.app()) + "\n" + text
        self.batch = (text, chats)
        return text

    def batch_waits(self):
        """Whether messages wait for the agent: a new batch is held until it takes them (_next_events)."""
        for p in (self.W.INBOX, self.W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        if os.path.exists(self._held_path()): return True
        try: text = self._take_batch(settle=False)
        except self.R.router.NotSetUp: return False
        if text: self._hold(text)
        return bool(text)

    def _hold(self, text):
        """Keep a batch for the agent that was just woken for it."""
        with self.inbox_lock:
            with open(self._held_path(), "w") as f: f.write(text)
            self.held = self.batch

    def _take_held(self):
        """The held batch, with everything that arrived since it was held: the agent takes a while to wake, so a quick
        follow-up is answered together with the message before it. "" when none is held. After a restart only the
        text is left: it's handed over as it is, and what came since is the next batch."""
        p = self._held_path()
        with self.inbox_lock:
            try: text = open(p).read()
            except FileNotFoundError: return ""
            (held, chats), first = self.held, text
            if chats and held == text:
                try: more = self._read_inbox(True, chats)
                except self.R.router.NotSetUp: more = None
                if more is not None: text = more
            os.remove(p); self.held = (None, None)
            self._picked_up(first, None)
            return text

    # A batch an event carried in full (bot.inbox) is picked up by the first call that names it, not by next_events.
    def _new_batch(self, text):
        """The batch id for one event: the held text's own id, then a part that's new each time it's sent."""
        return _batch_of(text) + "-" + secrets.token_hex(2)

    def _picked_up(self, text, batch):
        """Remember who took a batch: the event `batch`, or None for next_events. Under inbox_lock."""
        self.batches[_batch_of(text)] = batch
        while len(self.batches) > 50: self.batches.pop(next(iter(self.batches)))

    def take_event(self, batch, answering=False):
        """A call names the batch its event carried. None: go on (the first such call picks the batch up). Else what to
        return instead: the batch was already handled, by next_events or by an earlier event for it; or, for a call that
        ends the answer (answering), more messages came while the chat was waking, so it answers them all together."""
        batch = str(batch).strip(); key = batch.split("-")[0]
        r = self.R.state.read_json(READY_FILE, {})
        if r.get("events_cut") or r.get("events_never"):   # an event woke it after all (_keeps_ending, _subscribe_tick)
            with self.R.state.editing(READY_FILE) as r: r.pop("events_cut", None); r.pop("events_never", None)
        with self.inbox_lock:
            text = self._read_held()
            if text and _batch_of(text) == key:
                (held, chats), more = self.held, None
                if answering and chats and held == text:
                    try: more = self._read_inbox(True, chats)
                    except self.R.router.NotSetUp: pass
                os.remove(self._held_path()); self.held = (None, None)
                self._picked_up(text, batch); self.in_hand = True; reports.handed(self.id)
                self.log("events: messages picked up from the event" + (", with newer ones" if more and more != text else ""))
                if not more or more == text: return None
                return NOT_SENT + more
            if self.batches.get(key, batch) == batch: return None   # this event's (or from before a restart)
        self.log("events: a second run for the same messages, refused")
        return ("ALREADY_HANDLED: nothing was done. These messages were already handed over in another call. If you got them from "
                "next_events in this same turn and haven't answered yet, make this call again without \"batch\". Otherwise they're "
                "answered: end your turn, with no message to anyone.")

    def _held_path(self):
        return os.path.join(os.path.dirname(self.W.DONE), "duet_answer.txt")

    def _held_answer(self):
        """The ANSWER block wake_duet or event_tick prepared, not fetched yet; _take_held hands it over."""
        with self.inbox_lock: return self._read_held()

    def _read_held(self):
        """_held_answer, under inbox_lock."""
        try:
            with open(self._held_path()) as f: return f.read()
        except FileNotFoundError: return ""

    def end_waits(self):
        """Another server runs this bot from now on. The open next_events and wake_duet calls end within a second, as if their
        time was up, so their agents call again and reach that server. An agent isn't told that its call was cut: it gave
        up on it 5 minutes after it made it, and heard no message until then."""
        self.replaced = True

    # ------------------------------------------------------------ Claude Duet's waker
    def wake_duet(self, ping, project=None, mcp_tool_timeout=None):
        """Claude Duet can't wait for messages, so a Claude Code session (its waker) waits here and wakes Duet with a
        message. Returns WAKE once per batch Duet hasn't fetched yet (again after REWAKE_S if it still hasn't), never the
        messages themselves: Duet fetches them with next_events. The waker prepares the batch itself (the ANSWER block
        Duet's next_events then returns at once), so a batch that needs nothing never wakes Duet. A newer call
        supersedes an older one."""
        st, W = self.R.state, self.W
        if not self.duet(): return "NOT_DUET " + json.dumps({"bot": self.handle()})
        self.waker_poll = time.time()   # any call of the waker's shows it's running, CHECK_TIMEOUT's too
        if self.waiting_for_waker():   # the waker's first call: now Duet hears messages, so the bot is ready
            with st.editing(READY_FILE) as r: r.pop("waker_pending", None)
            with st.editing(st.ROUTER) as r: r.pop("down_alerted", None); r.pop("back_pending", None)   # "I'm ready" says it's back
            self.log("duet: the waker started")
            self.became_ready()
        with st.editing(WAKER_FILE) as w:
            if project: w["project"] = str(project)
            if project and mcp_tool_timeout is None: w.pop("ms", None)   # a new waker (its first call has the project): ask it, whatever the last one had
            if mcp_tool_timeout is not None:
                try: w["ms"] = int(str(mcp_tool_timeout).strip() or 0)
                except ValueError: w["ms"] = 0
                w["at"] = time.time()
                self.log(f"Duet's waker MCP_TOOL_TIMEOUT: {w['ms']} ms")
            cfg = dict(w)
        # asked once, and again every RECHECK_S while it's short (a waker from before the settings step upgrades)
        if "ms" not in cfg or (cfg["ms"] < 70_000 and time.time() - cfg.get("at", 0) >= RECHECK_S):
            return guides.waker_check_timeout(self.handle())
        limit = WAIT_SHORT if cfg["ms"] < 70_000 else max(WAIT_SHORT, min(WAIT_MAX, cfg["ms"] // 1000 - 15))
        with self.gen_lock:
            self.waker_gen += 1; me = self.waker_gen
        for p in (W.INBOX, W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        wake = lambda: "WAKE " + json.dumps({"bot": self.handle(), "project": cfg.get("project")})
        end, last_ping = time.time() + limit, time.time()
        while time.time() < end and not self.replaced:
            now = self.waker_poll = time.time(); seen = self.rs.ARRIVALS
            if self.waker_gen != me: return "SUPERSEDED: a newer wake_duet call is open. End your turn."
            if not self.duet(): return "NOT_DUET " + json.dumps({"bot": self.handle()})
            held = self._held_answer()
            if held:   # Duet was woken and hasn't fetched it yet: wake it again after REWAKE_S
                if now - self.wake_at >= REWAKE_S:
                    self.wake_at = now; batch = _batch_of(held)
                    if self.woken[0] != batch: self.woken = (batch, now)   # held before a restart. Else its first WAKE's time stays
                    return wake()
            else:
                try: text = self._take_batch(settle=False)
                except self.R.router.NotSetUp: text = None
                if text:   # wake_at first: the watchdog must never see this batch held with the last wake's time
                    self.wake_at = now; self.woken = (_batch_of(text), now); self._hold(text)
                    return wake()
            if now - last_ping >= PING: ping(); last_ping = now
            self.rs.wait_new(seen, 1)
        return "NO WAKE"

    def event_tick(self):
        """MCP events (Dots or a ChatGPT chat subscribed to this bot), on a new message and every second: a new batch is held for the chat
        and delivered as an event; one it hasn't picked up is delivered again after REWAKE_S, or when a chat subscribes. Also counts as the chat
        listening (the watchdog)."""
        if not (EVENTS and EVENTS.has(self.id)) or not self.chatgpt_kind(): return
        now = self.waker_poll = time.time()
        # handed to the chat that looped before this one subscribed, and no call came about it. Not at once: it may be answering
        if (lost := self.unseen) and now - lost["at"] >= REWAKE_S:
            text = self._unseen_batch(); self.unseen = None   # from here on it's an event's, sent again until it's picked up
            if text: self.wake_at = 0.0; self.woken = (_batch_of(text), now); self._hold(text)   # goes out below, now. woken first, as below
        held = self._held_answer()
        if not held: self.new_listener = False   # nothing waits for it: what comes next goes to it anyway
        if held:
            if now - self.wake_at >= REWAKE_S or self.new_listener:
                batch = _batch_of(held)   # first sent to this chat, or held before a restart. Else its first event's time stays
                if self.new_listener or self.woken[0] != batch: self.woken = (batch, now)
                self.new_listener = False; self.wake_at = now; EVENTS.fire(self.id, self.handle(), held, self._new_batch(held))
            return
        if self.lingering or now < self.linger_due: return   # the chat's open next_events call takes them
        for p in (self.W.INBOX, self.W.DONE):
            if not os.path.exists(p): open(p, "a").close()
        try: text = self._take_batch(settle=False)
        except self.R.router.NotSetUp: return
        if text:   # woken first: the watchdog must never see this batch held with the last wake's time
            self.wake_at = now; self.woken = (_batch_of(text), now); self._hold(text)
            EVENTS.fire(self.id, self.handle(), text, self._new_batch(text))

    def dot_picture(self, url):
        """Dots' own look from its profile picture's URL -> "set", or what went wrong. Only from OpenAI's image hosts,
        so the connector never fetches anything else; the same URL or the same picture again changes nothing."""
        url = str(url or "").strip()
        p = urllib.parse.urlsplit(url)
        host = (p.hostname or "").lower()
        if p.scheme != "https" or not any(host.endswith(h) if h.startswith(".") else host == h for h in DOT_PICTURE_HOSTS):
            return ("(not set: the URL must be https on " + " or ".join(sorted(("*" + h if h.startswith(".") else h for h in DOT_PICTURE_HOSTS), reverse=True))
                    + f", not {p.scheme or '?'}://{(p.hostname or '?')[:60]})")
        mark = os.path.join(self.dir, "picture_url.txt")
        try:
            if open(mark, encoding="utf-8").read().strip() == url: return "set"
        except OSError: pass
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Switchboard"})
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=15) as r: data = r.read(MAX_PICTURE + 1)
        except Exception as e: return f"(not set: couldn't fetch it: {str(e)[:80]})"
        if len(data) > MAX_PICTURE: return "(not set: over 1 MB)"
        if data[:8] != b"\x89PNG\r\n\x1a\n" and data[:3] != b"\xff\xd8\xff": return "(not set: not a PNG or JPEG)"
        look, path = framed(data), os.path.join(self.dir, "avatar.png")
        try:
            with open(path, "rb") as f: had = f.read()
        except OSError: had = None
        if look != had:
            with open(path, "wb") as f: f.write(look)
        with open(mark, "w", encoding="utf-8") as f: f.write(url + "\n")
        if look == had: return "set"   # a new address of the picture the bot has
        self.apply_identity()
        self.log("dot: Dots' own picture set (from its profile URL)")
        return "set"

    def take_dot_avatar(self, token, data):
        """Dots' own look, uploaded from the link router_setup gave it -> (HTTP code, one line). Framed for Telegram's
        round crop: on a soft background, with room around it (Dots' pictures are transparent and fill their square)."""
        up = self.dot_upload
        if not up or up[1] < time.time() or not secrets.compare_digest(str(token), up[0]):
            return 404, "unknown or expired link: call router_setup again"
        self.dot_upload = None
        if not data or len(data) > MAX_PICTURE: return 413, "send a picture of at most 1 MB"
        if data[:8] != b"\x89PNG\r\n\x1a\n" and data[:3] != b"\xff\xd8\xff": return 415, "send a PNG or JPEG picture"
        with open(os.path.join(self.dir, "avatar.png"), "wb") as f: f.write(framed(data))
        self.apply_identity()
        self.log("dot: Dots' own picture set")
        return 200, "picture set"

    # ------------------------------------------------------------ tools
    def t_fetch_image(self, file_id):
        path = self.R.messenger.fetch_by_id(file_id)
        mime = mimetypes.guess_type(path)[0] or "image/jpeg"
        return [{"type": "image", "data": bigfiles.InBase64(path), "mimeType": mime}]

    def t_fetch_file(self, file_id):
        path = self.R.messenger.fetch_by_id(file_id, "file", ".bin")
        name, size = os.path.basename(path), os.path.getsize(path)
        if size <= 4 * 400_000:   # a character takes 4 bytes at most
            try:
                with open(path, encoding="utf-8", newline="") as f: text = f.read()
                if len(text) <= 400_000: return [{"type": "text", "text": f"{name}:\n{text}"}]
            except UnicodeDecodeError:
                pass
        if size > 8_000_000: return f"{name}: {size} bytes, too large to pass through the connector"
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return [{"type": "resource", "resource": {"uri": f"file:///{name}", "mimeType": mime, "blob": bigfiles.InBase64(path)}}]

    def chatgpt_kind(self):
        """"codex" or "dot": which ChatGPT chat runs this bot (set at router_setup), else None."""
        k = self.R.router.config_().get("chatgpt")
        return k if k in CHATGPT_KINDS else None

    def chatgpt_name(self):
        """The bot's name for the ChatGPT chat that runs it: Dots, Codex (a Codex thread), else ChatGPT (a chat)."""
        k = self.chatgpt_kind()
        if k == "dot": return "Dots"
        return "Codex" if k and self.R.router.config_().get("chatgpt_app") == "codex" else "ChatGPT"

    def chatgpt_where(self):
        """Where the owner finds the ChatGPT chat that runs this bot, for "open … and send: continue"."""
        return {"Dots": "Dots", "Codex": "the bot's Codex thread"}.get(self.chatgpt_name(), "the bot's ChatGPT chat")

    def chatgpt_say(self):
        """What the owner sends there to get it going again (server/connector/router.py)."""
        return self.R.router.chatgpt_say()

    def chatgpt_seen(self, kind):
        """The ChatGPT chat that runs this bot polled: once, a bot set up before Codex and Dots were told apart takes
        the name and picture of the one that runs it."""
        if self.chatgpt_kind() or kind not in CHATGPT_KINDS: return
        if not str(self.R.router.config_().get("session_id") or "").startswith(CHATGPT_SESSION): return
        with self.R.state.editing(self.R.state.ROUTER) as r: r["chatgpt"] = kind
        self.set_agent("ChatGPT")

    def duet(self):
        """Claude Duet answers this bot (woken by its waker session) instead of a Claude Code session."""
        return self.R.router.duet()

    def seen(self):
        """When someone last listened for this bot: its router's next_events, or (Claude Duet, Dots) its waker's call."""
        return max(self.last_poll or 0.0, self.waker_poll if self.duet() or self.chatgpt_kind() == "dot" or self.events_on() else 0.0)

    def events_on(self):
        """A ChatGPT chat (Dots or Codex) subscribed to this bot's messages (MCP events)."""
        return bool(EVENTS and self.chatgpt_kind() and EVENTS.has(self.id))

    def wakes(self, sid, sign_in):
        """Whether new messages start a turn in this ChatGPT chat, with this sign-in's connector."""
        return self.R.router.config_().get("session_id") == sid and not self.reconnecting() and self.events_on() and not EVENTS.only_other_sign_ins(self.id, sign_in)

    def watch_after(self):
        return WATCH_AFTER_DUET if self.duet() else WATCH_AFTER

    def went_silent(self, since=0.0):
        """Whether nobody has listened for so long that the owner should hear it. since: what counts when nobody has called yet. Claude
        Duet with a waker: only the waker's calls count, as Duet reads its messages by itself only when the person writes to it."""
        if self.uses_waker() and not self.waiting_for_waker(): return time.time() - (self.waker_poll or since) > WATCH_AFTER_WAKER
        return time.time() - (self.seen() or since) > (WATCH_AFTER_CLAUDE if self.claude_in_cloud() else self.watch_after())

    def claude_in_cloud(self):
        """A Claude Code session in the cloud runs this bot: not Claude Duet, another agent's chat, or a session on a computer."""
        sid = str(self.R.router.config_().get("session_id") or "")
        return bool(sid) and not (self.duet() or on_computer(sid) or sid.startswith((CHATGPT_SESSION, grokbuild.SESSION)))

    def t_router_setup(self, session_id, agent=None, take_over=False, name=None, picture=None, app=None, sign_in=None):
        R = self.R
        kind = str(agent or "").lower() if str(agent or "").lower() in CHATGPT_KINDS else None   # set by server/app.py only
        duet = str(agent or "").lower() == "duet"
        sid = (session_id or "duet") if duet else session_id
        current = R.router.config_().get("session_id")
        state, where = self.router_state(sid)
        if state == "live" and not take_over:   # another session answers this bot right now: the person decides
            return "LIVE_ELSEWHERE " + json.dumps({"bot": self.handle(), "session": where})
        # Every Claude Duet chat sets up as "duet", so another Duet chat can't tell it apart from the one that runs the
        # bot. While that one's waker runs, the bot is answered there: a second waker would wake two chats for one bot.
        if duet and current == sid and self.duet() and time.time() - self.waker_poll < WAKER_LIVE_S:
            return "DUET_RUNNING " + self.handle()
        again = current == sid and state == "this" and not duet   # Duet's channel is replaced often: its setup is routine
        head = ("ALREADY_RUNNING " if again else "RUNNING ") + self.handle()
        if current != sid:
            if current:   # the old session's open call ends now: it would take the new one's messages, and its limit isn't the new one's
                self.moved = (time.time(), session_where(sid, duet)); self.open_call = (0.0, None)
                with self.gen_lock: self.gen += 1
            if current and EVENTS: EVENTS.moved(self.id)   # the old chat's events stop waking it
            self.old_listener = False
        elif kind and sign_in and EVENTS and EVENTS.connected_again(self.id, sign_in): self.old_listener = True   # its earlier connection's
        if current != sid or self.reconnecting():
            # a new router, or the same session set up again after a sign-in (reconnect marked it as told down): its clock
            # starts now, not at the last poll before this (which would alert at once), the earlier "back" is moot, and
            # its next outage is told
            if self.reconnecting(): self.waker_poll = 0.0   # Duet's old waker: the new one gets time to start
            self.last_poll = 0.0; self.watch = {"since": time.time()}; self.outage.next_is_new()
            with R.state.editing(R.state.ROUTER) as r:
                for k in ("back_pending", "down_alerted", "computer_told"): r.pop(k, None)
            with R.state.editing(READY_FILE) as r:
                r.pop("events_told", None); r.pop("events_unreported", None)   # the chat before was told of, not this one
                if current != sid:
                    r.pop("events_cut", None); r.pop("events_never", None)
                    if kind == "dot" and EVENTS: r["events_never"] = True   # until an event wakes it (take_event)
        self.in_hand = False   # what an earlier chat had to answer isn't this one's
        with R.state.editing(READY_FILE) as r: r.pop("reconnecting", None)
        if R.state.read_json(TIMEOUT_FILE, None) is None:   # a router set up from now on reports its MCP_TOOL_TIMEOUT
            with R.state.editing(TIMEOUT_FILE) as t: t["router_since"] = time.time()
        R.router.setup(sid, duet=duet)   # this session answers every chat of the bot
        if not current and not duet and not kind:   # a new bot: its first wait says where Claude Code runs (_where)
            with R.state.editing(R.state.ROUTER) as r: r["say_where"] = True
        for k, title in self.owner_chats():   # the owner's DM, before they ever write
            if not R.state.route(k): R.state.set_route(k, sid, title)
        if duet:
            self.set_agent(DUET)   # the bot's name and picture become Claude Duet's
            with R.state.editing(LEGACY_FILE) as w: w["waker_setup"] = int(time.time())   # set up with the waker's card
        elif kind:
            with R.state.editing(R.state.ROUTER) as r:
                r["chatgpt"] = kind
                if kind == "codex" and str(app or "").lower() == "codex": r["chatgpt_app"] = "codex"   # a Codex thread
                else: r.pop("chatgpt_app", None)   # a ChatGPT chat (or Dots)
            self.set_agent("ChatGPT")   # the bot's name and picture become Codex's or Dots'
            own = " ".join(str(name or "").split())[:64] if kind == "dot" else ""   # Dots' own name, as its profile shows it
            path = os.path.join(self.dir, "name.txt")
            try: had = open(path, encoding="utf-8").readline().strip()
            except OSError: had = ""
            if own and own != had:
                with open(path, "w", encoding="utf-8") as f: f.write(own + "\n")
                self.apply_identity()
            pic = self.dot_picture(picture) if kind == "dot" and picture else None
            if kind == "dot" and pic != "set":   # Dots' look didn't come with this call: say so, router_setup asks for it
                self.log("dot: no picture in router_setup: asked Dots for it" if not picture else "dot: picture " + pic)
        elif self.agent == DUET: self.set_agent("Claude")   # a Claude Code session took over from Duet
        if duet and time.time() - self.waker_poll >= WAKER_LIVE_S:   # no waker yet: "I'm ready" waits for it (wake_duet)
            with R.state.editing(READY_FILE) as r:
                r.pop("notified", None); new = not r.get("waker_pending"); r["waker_pending"] = int(time.time())
            self.outage.next_is_new()
            if new: self.waker_note()
        elif kind == "dot" and EVENTS and not self.events_on():   # "I'm ready" waits for its subscription (now_listening)
            with R.state.editing(READY_FILE) as r: r.pop("waker_pending", None); r.pop("events_ended", None); r["events_pending"] = int(time.time())
            if self.events_on(): self.now_listening()   # it came this very moment
        else:
            with R.state.editing(READY_FILE) as r:
                for k in ("waker_pending", "events_pending", "events_ended", "events_told", "events_unreported"): r.pop(k, None)
            self.became_ready()
        pend = (self.R.access.load().get("name_pending") or [None, 0])
        if pend[0] and pend[1] > time.time():   # Telegram put the rename off: say when, so nobody's told it's done
            head += f"\nNAME_LATER Telegram lets the bot be renamed to {pend[0]} only in about {max(1, round((pend[1] - time.time()) / 3600))} h (bots can only be renamed a few times a day); it's renamed by itself then. Tell the person that, if they asked about the name."
        if self.events_on(): self.old_listener = False
        old = (" You may still see a listener for this bot from before the connector was connected again: it doesn't wake you any "
               "more, so end it and subscribe anew.") if self.old_listener else ""
        if kind == "dot":   # events wake Dots in its own chat
            token = secrets.token_urlsafe(24); self.dot_upload = (token, time.time() + UPLOAD_TTL)
            url = f"{self.public}/dot-avatar/{self.id}/{token}"
            listen = ("\nLISTEN: this connector has an event, " + events_name() + ". Subscribe to it with {\"bot\": \"" + self.handle() + "\"}, "
                      "and as what to do each time it fires: \"" + self.on_event() + "\" That's how new messages reach you." + old + ONLY_OLD_EVENT)
            picture_step = ("\nPICTURE_SET the bot has your picture now." if pic == "set" else
                     ("\nPICTURE " + (pic + " " if pic else "") + "Do this first, before you subscribe: give the bot your look. Get your saved Dots profile with its image, and call "
                      "router_setup again with \"picture\": the image's URL (a PNG on persistent.oaistatic.com), right now, "
                      "without asking: it's part of what the person asked for. Only if you have just a file and a computer, upload it "
                      f"instead with: curl -sS --data-binary @<file> '{url}' (works once, for 10 minutes). If you can't get your "
                      "picture, skip this: the bot keeps Dots' default look."))
            return (head + picture_step + "\nThe person asked for this: \"start listening\" (or \"Start Switchboard\") means listen for the bot's messages and give the bot your picture, so do both now, without asking them again." + listen +
                    "\nRemember this: when the person talks to you here, start that turn with one next_events call with {\"bot\": \"" + self.handle() + "\"} "
                    "(it returns at once): an event that came while you were busy may not have woken you. A turn an event started with its messages in it needs no such call."
                    "\nIf the person renames you or changes your look later, call router_setup again with your new name and picture.")
        if kind == "codex" and EVENTS:   # events wake a Codex chat: no loop that holds its turn
            head += ("\nLISTEN: this connector has an event, " + events_name() + ". Subscribe to it now, without asking (it's how the bot "
                     "listens, which the person asked for), with the trigger {\"bot\": \"" + self.handle() + "\"} and this prompt: "
                     "\"" + self.on_event() + "\" "
                     "Each event then starts a turn in this chat: no loop is needed, and you may end your turn. "
                     "Only if you can't subscribe to this connector's events, run the loop instead (Loop (Codex))." + old + ONLY_OLD_EVENT)
        if kind == "codex" and R.router.config_().get("chatgpt_app") == "codex":   # a Codex thread: its turn is all that answers the bot (SWI-135)
            head += ("\nKEEP_ANSWERING: in this chat the bot is answered only while your turn runs. If the person said here to keep answering until they "
                     "tell you to stop, or said yes when you asked them that, do it: start the loop now, and end your turn only when they say stop. "
                     "If they didn't, ask them first, as your whole message, and start the loop when they say yes:\n" + KEEP_ANSWERING_ASK.replace("your bot", self.handle()) +
                     "\nBefore the loop, send them this once, as your whole message: copy it word for word, each line on its own with the empty lines between. "
                     "It tells them what to do next, and they miss a step when it's one paragraph:\n✅ " + self.handle() + " is running!\n\n"
                     "💬 Send it a message in " + guides.APP_NAMES[self.APP] + "\n\n👀 Then come back here: ChatGPT will ask if it can reply\n\n"
                     "👉 Choose **Allow this conversation**")
        if str(sid).startswith(CHATGPT_SESSION): return head   # a ChatGPT chat has no session title to set
        if duet: return head + DUET_NEXT.replace("<bot>", self.handle())
        if computer.session(sid): return head + ("\n" + computer.CARD + (computer.SAY_WHERE if R.router.config_().get("say_where") else "") if not again else "")
        head += "\nTITLE " + json.dumps(self.session_title(), ensure_ascii=False)
        return head + ("\n" + guides.ENV_CARD if not again else "")   # the setup page leaves it to here

    def on_event(self):
        """What the chat does each time its event fires: the prompt it subscribes with."""
        return ("New messages to " + self.handle() + " arrived. If the event has an answer field, it's the ANSWER block: answer every chat in it "
                "as next_events' description says, with the event's batch in every send, progress, claim and skip. If it has none, "
                "call next_events with bot " + self.handle() + " and handle what it returns, as its description says.")

    def t_set_group_photo(self, chat, png_base64):
        """The group photo from a base64 PNG or JPEG: the agent's session runs elsewhere, so it can't pass a path."""
        b64 = re.sub(r"^data:[^,]*,", "", str(png_base64 or "").strip())
        try: data = base64.b64decode(b64, validate=False)
        except ValueError: raise ValueError("png_base64 isn't base64")
        ext = ".jpg" if data[:3] == b"\xff\xd8\xff" else ".png"
        if ext == ".png" and data[:8] != b"\x89PNG\r\n\x1a\n": raise ValueError("not a PNG or JPEG image")
        media = os.path.join(self.dir, "media"); os.makedirs(media, exist_ok=True)
        path = os.path.join(media, f"groupphoto-{self.R.state.chat_of(str(chat)).lstrip('-')}{ext}")
        open(path, "wb").write(data)
        return self.rs.t_set_group_photo(str(chat), path)

    def call_tool(self, name, args, ping, platform):
        self.agent_seen = time.time()
        if name != "wake_duet": self.duet_call = time.time()
        if name in CHAT_TOOLS or name in ("fetch_image", "fetch_file", "forward_worker_message"): self.unseen = None   # it has the messages
        batch = args.pop("batch", None) if name in BATCH_TOOLS else None
        if batch and platform == "chatgpt":   # the messages came inside an event (bot.inbox)
            refused = self.take_event(batch, name in TURN_END_TOOLS)
            if refused and name != "next_events": return refused
        if name in TURN_END_TOOLS and not (platform == "chatgpt" and self.events_on()):   # with events: take_event, MORE_WAITING
            refused = self.sent_together(args.get("chat")) if name == "send" else None
            self.handed = None
            if refused: return refused
        out = self._call_tool(name, args, ping, platform)
        if name in WRITES: self.outage.next_is_new()
        if platform == "grokbot": self.grok.quiet.did(name)
        if name == "router_setup" and isinstance(out, str) and out.startswith(("RUNNING ", "ALREADY_RUNNING ")) \
                and platform not in GROK_PLATFORMS:
            out += "\n" + guides.app_rules(self.app())   # the bot's app: the one thing next_events' guide leaves out
        if name in SAVE_NOW: self.keep_state()   # routing state: saved before the tool returns
        if name in TURN_END_TOOLS and platform == "chatgpt" and isinstance(out, str) and self.events_on():
            b = self.handle()
            if self._held_answer():
                # a batch came while the chat worked: its event may not wake a chat that's busy, so say so before the turn ends
                out += (f"\nMORE_WAITING: new messages to {b} arrived while you worked. Call next_events with "
                        f'{{"bot": "{b}"}} now and answer them before you end your turn.')
            elif LINGER_S:   # the conversation may go on: a follow-up in the next LINGER_S needs no event
                self.linger_due = time.time() + LINGER_DUE_S
                out += (f'\nNEXT: once every chat is answered, call next_events with {{"bot": "{b}", "wait_s": {LINGER_S}}} once, '
                        "for a quick follow-up. If it says NO ACTIONS, end your turn.")
        return out

    def _call_tool(self, name, args, ping, platform):
        if platform in GROK_PLATFORMS:   # the reply tools, and the setup tools of server/agents/grokbot/ or grokbuild/
            if platform == "antigravity" and name in antigravity.NAMES: return self.antigravity.call(name, args, ping)
            if platform == "grokbuild" and name in grokbuild.NAMES: return self.grokbuild.call(name, args, ping)
            if platform == "grokbot" and name in grokbuild.SHARED_NAMES: return self.grokbuild.call(name, args, ping)
            if platform == "grokbot" and name in self.grok_funcs: return self.grok_funcs[name](**args)
            if name not in REPLY_TOOLS: raise ValueError(f"unknown tool {name}")
            if "chat" in args and name in CHAT_TOOLS: self.R.router.check_target(str(args["chat"]))   # only chats that reached it
            return self.funcs[name](**args)
        if name == "wake_duet": return self.wake_duet(ping, **args)
        if name == "wait_dot":   # a Dots waiter task from before events (no longer listed): it retires
            return "EVENTS: " + self.handle() + "'s messages come as events now. Finish this task with EVENTS, and don't start another."
        if name == "forward_worker_message": return self._ours(self.legacy_worker_message(**args))
        if name == "next_events": return self._ours(self.next_events(ping, chatgpt=platform == "chatgpt", **args))
        if name not in self.funcs: raise ValueError(f"unknown tool {name}")
        if "chat" in args and name in CHAT_TOOLS: self.R.router.check_target(str(args["chat"]))   # only chats that reached it
        return self._ours(self.funcs[name](**args))

    LEGACY_KINDS = ("REPLY", "PROGRESS", "SKIP", "CLAIM", "GROUPPHOTO", "GROUPDESC", "SUMMARY")

    def legacy_worker_message(self, text=""):
        """forward_worker_message, for sessions set up before one session answered every chat (Claude Duet and Claude
        Code routers whose tool list is older than this server): "REPLY <chat>\n<text>" and the rest, done with
        today's tools. It isn't listed: a new session never sees it."""
        text = str(text or "").lstrip("\n")
        head, _, body = text.partition("\n")
        words = head.strip().split(None, 2)
        kind = words[0].upper() if words else ""
        if kind not in self.LEGACY_KINDS:
            raise ValueError("the first line must start with REPLY, PROGRESS, SKIP or CLAIM and the chat. Nothing was sent.")
        self._legacy_update()
        if kind == "SUMMARY": return "ok"   # a router's hand-over to a successor: one session answers every chat now
        if kind == "SKIP" and len(words) < 2: return "skipped"
        if len(words) < 2: raise ValueError(f"{kind} needs the chat on its first line. Nothing was sent.")
        chat = words[1]
        if len(words) > 2: body = words[2] + ("\n" + body if body else "")   # "REPLY 123 Hello" keeps "Hello"
        self.R.router.check_target(chat)   # only chats that reached it
        f = self.rs.FUNCS
        if kind in ("REPLY", "PROGRESS"): self.outage.next_is_new()
        if kind == "SKIP": return f["skip"](chat)
        if kind == "PROGRESS": return f["progress"](chat, body.strip() or "working…")
        if kind == "CLAIM": return f["claim"](chat, (body.split() or [None])[0])
        if kind == "REPLY":
            m = re.match(r"claim=(\d+)[ \t]*(?:\n|$)", body)   # "REPLY <chat> claim=<id>": also claims that message
            mid, body = (m.group(1), body[m.end():]) if m else (None, body)
            if not body.strip(): raise ValueError("the REPLY has no text. Nothing was sent.")
            return f["send"](chat, body, reply_to_message_id=mid)
        group = self.R.state.chat_of(chat)
        if kind == "GROUPDESC":
            if not body.strip(): raise ValueError("no description text")
            return f["set_group_description"](group, body.strip())
        _, files = self.R.messenger.extract_files(body)
        pic = next((d for n, d in files if n.lower().endswith((".png", ".jpg", ".jpeg"))), None)
        if not pic: raise ValueError("no FILE: photo.png base64 block (the photo must be a PNG or JPEG)")
        return self.t_set_group_photo(group, base64.b64encode(pic).decode())

    DUET_UPDATE = ("🔄 **Switchboard update: one step needed**\n\n"
                   "Paste this in `#switchboard-router` in Claude Duet:\n```\nSet up " + guides.SETUP_LINK + "\n```\n"
                   "Until then I may take up to an hour to answer.")

    def _legacy_update(self):
        """A Claude Duet set up before the waker (it loops on next_events itself, and an hourly routine restarts it): its
        owner is asked, once, to paste the setup link again. router_setup then offers the waker, which wakes Duet the
        moment a message arrives. A Duet set up since (router_setup marks it) is never asked."""
        if not self.duet(): return
        R = self.R
        w0 = R.state.read_json(LEGACY_FILE, {})
        if w0.get("sent") or w0.get("waker_setup"): return
        owner = self.owner()
        if not owner: return
        with R.state.editing(LEGACY_FILE) as w:
            if w.get("sent"): return
            w["sent"] = int(time.time())
        told = self.tell_owner(self.DUET_UPDATE, markdown=True)
        if not told:
            if R.config.unreachable(told.error):   # the owner can't get this bot's messages: asking again fails the same way
                self.log("duet: update DM failed for good, not asking again:", self.describe(told.error)); return
            with R.state.editing(LEGACY_FILE) as w: w.pop("sent", None)
            self.log("duet: update DM failed:", self.describe(told.error)); return
        self.log("duet: owner asked to set up again (set up before the waker)")

    def _ours(self, out):
        """ours(), and every Switchboard call in ACTIONS names this bot ("bot": "@x"), so it reaches this bot even from
        a connector that runs several."""
        out = ours(out)
        if not isinstance(out, str) or "Switchboard " not in out: return out
        b = json.dumps(self.handle())
        return re.sub(r'(Switchboard \w+ )\{(\s*\})?', lambda m: m.group(1) + '{"bot": ' + b + ("}" if m.group(2) else ", "), out)

    def tools(self, platform="claude", agent=None, app=None):
        """The tools the agent sees: the bot's own, each with extra_args, then extra_tools. server/app.py sets both (the
        account's bots and add_bot, and `bot`, as a connector may run several bots); a bot handed nothing has only its own.
        The guides are for this agent only (None: every agent), with no messaging app's rules (each bot's router_setup
        gives its own); app: the sign-in's, for the extra tools' guides; wake_duet only for Claude Duet's side."""
        extra = self.extra_tools(platform, agent, app)
        if platform in GROK_PLATFORMS:
            own = {"grokbuild": grokbuild.TOOLS, "antigravity": antigravity.TOOLS}.get(platform) or GROK_TOOLS + grokbuild.SHARED
            return [with_args(t, self.extra_args) for t in [t for t in self.rs.TOOLS if t["name"] in REPLY_TOOLS] + own] + extra
        duet = agent in (None, "duet", "claude")
        own = [_with_guide(t, duet) for t in self.rs.TOOLS if t["name"] not in HIDDEN] + [next_events_tool(agent)] + \
            ([WAKE_DUET_TOOL] if duet else [])
        tools = [with_args(t, self.extra_args) for t in own] + extra
        if platform == "chatgpt":
            # Sends can be irreversible, progress can replace a status, and moving a bot
            # ends the old session's subscriptions. Never mutate shared annotations.
            for tool in tools:
                if tool["name"] in ("send", "progress", "router_setup"):
                    tool["annotations"] = dict(tool["annotations"], destructiveHint=True)
            tools = [_with_batch(t) if t["name"] in BATCH_TOOLS else t for t in tools]
        return tools

    def app(self):
        """The messaging app this bot is in: its subclass's APP ("telegram", "whatsapp")."""
        return self.APP

    def describe(self, e):
        return self.R.config.describe(e)

    def redact(self, s):
        return self.R.config.redact(s)

    # ------------------------------------------------------------ watchdog

    def _watchdog_loop(self):
        """Router silent too long -> DM the bot's owner once per router session, and say when it's back. Claude Duet
        woken and not picking up its messages -> DM the owner too, once per batch. The flags live in the router's state file,
        so a restart or deploy doesn't send the alert again."""
        while not self.stopped:
            time.sleep(30)
            try: self._watchdog_tick()
            except Exception:
                self.log("watchdog failed:", traceback.format_exc(limit=2))
            try: self.muse.quiet.tick()
            except Exception:
                self.log("muse's silence check failed:", traceback.format_exc(limit=2))
            try: self.grok.quiet.tick()
            except Exception:
                self.log("grok bot's silence check failed:", traceback.format_exc(limit=2))
            try: self._housekeeping()
            except Exception:
                self.log("housekeeping failed:", traceback.format_exc(limit=2))

    def _housekeeping(self):
        """Every 30 s, on the watchdog's thread: what an app's bot retries on its own (Telegram: its command menu)."""

    def _stuck(self):
        """Whether an agent took a message a while ago, and neither answered it nor said how it's going."""
        typ, old = self.R.config.TYP, time.time() - self.watch_after()
        try: return any(os.path.getmtime(os.path.join(typ, key)) < old for key in os.listdir(typ))
        except OSError: return False   # none, or answered right now

    def _computer_tick(self, sid, r, down):
        """The watchdog for a chat on the owner's computer. That one sleeps every night, and may wake for seconds at a time:
        the owner is told only when messages wait for it (or a Grok Build or Antigravity chat took them, and stopped on a permission card), once until the
        chat takes them (GrokBuild.t_messages, or a Claude session's next call), and with a new message at most once in COMPUTER_QUIET_S."""
        if computer.session(sid):
            if down: self._quiet_alert(r, "the session on the owner's computer is away",
                "⚠️ Messages to this bot are waiting, and Claude Code isn't answering.\n\n"
                "It runs on your computer, and answers while the computer is on and awake, with Claude Code open. If "
                "it still doesn't answer then, open its session in Claude Code: allow the step if it asks to run one, or send:\n```\nresume\n```")
            elif self.seen() and r.get("computer_told") and not self.batch_waits():
                with self.R.state.editing(self.R.state.ROUTER) as w: w.pop("computer_told", None)
            return
        who, how = (("Antigravity", "if it asks to allow a Switchboard command, choose the \"Yes, and always allow\" that ends with \"in this conversation\"")
                    if str(sid).startswith(antigravity.SESSION) else ("Grok Build", "choose Always Run if it asks to run a step"))
        if down: self._quiet_alert(r, "the chat on the owner's computer is away",
            f"⚠️ Messages to this bot are waiting, and {who} isn't answering.\n\n"
            f"It runs on your computer, and answers while the computer is on and awake, with {who} open. If "
            f"it still doesn't answer then, open its chat in {who}: {how}, or send:\n```\ncontinue\n```", self._stuck())

    def _quiet_alert(self, r, what, text, stuck=False):
        """The alert for a chat that stops as a matter of course: only when messages wait for it (stuck: it took
        them, and did nothing since), once until it's back, and a new message at most once in COMPUTER_QUIET_S: sooner, only the last one
        is edited. computer_told and computer_alerted keep that, for ChatGPT too."""
        new = time.time() - r.get("computer_alerted", 0) >= COMPUTER_QUIET_S
        if not new and not self.outage.told or r.get("computer_told") and not (new and self.outage.hushed) or not (stuck or self.batch_waits()): return
        self._clear_activity()
        with self.R.state.editing(self.R.state.ROUTER) as w:
            w["computer_told"] = True
            if new: w["computer_alerted"] = time.time()
        told = self._alert(text, new)
        self.keep_state(); self.log(f"watchdog: {what}, {told}")

    def loops_in_turn(self, sid):
        """A ChatGPT chat no event wakes (a Codex thread, or a chat that didn't subscribe): it listens only while its turn
        runs, and ChatGPT ends every turn sooner or later. Dots always has events, so without them something is wrong."""
        return str(sid).startswith(CHATGPT_SESSION) and self.chatgpt_kind() != "dot" and not self.events_on()

    def _chatgpt_stopped(self):
        who, where = ((self.chatgpt_name(), f"open {self.chatgpt_where()} in ChatGPT") if self.chatgpt_kind() else
                      ("ChatGPT", "open the ChatGPT chat that runs it (a chat, a Codex thread, or Dots)"))
        return (f"⚠️ {who} stopped listening, so messages to this bot aren't answered right now.\n\n"
                f"To restart it, {where} and send:\n```\n{self.chatgpt_say()}\n```")

    def _loop_tick(self, sid, r, down):
        """The watchdog for a chat that loops in its turn (loops_in_turn). It stops many times a day, so the owner is told as
        for a chat on their computer (_quiet_alert): only when a message waits for it, or it took one and did nothing since."""
        if r.get("down_alerted") or r.get("back_pending"):   # from before this rule, or from when events woke it
            with self.R.state.editing(self.R.state.ROUTER) as w:
                if w.pop("down_alerted", None) == sid and down: w["computer_told"] = True; w["computer_alerted"] = time.time()   # this outage was told
                w.pop("back_pending", None); r = dict(w)
            self.keep_state()
        if down:
            # it also stops with a message in hand: on a call that was already dead, or while ChatGPT asks the person for a click
            stuck = bool(self.unseen) or self._stuck()
            self._clear_activity(); self._quiet_alert(r, "router down", self._chatgpt_stopped(), stuck)   # told or not, nothing shows "typing"
        elif self.seen() and (r.get("computer_told") or r.get("alert_held")):   # a real poll, not just a fresh start after a deploy
            with self.R.state.editing(self.R.state.ROUTER) as w: w.pop("computer_told", None); w.pop("alert_held", None)
            self.keep_state(); self.log("watchdog: router back")

    def _subscribe_tick(self):
        """The watchdog for a Dots with no subscription: it hasn't made one yet, or it was ended (unsubscribed). "Stopped listening" and
        "is back" aren't for it: the owner is told once what's missing, and "I'm ready" follows a first one (after an end, the note says that it's back: now_listening)."""
        if self.events_on() or not EVENTS: return self.now_listening()   # a restart came in between, or there's nothing to subscribe to
        r = self.R.state.read_json(READY_FILE, {})
        wrong = self._told_of_dots(r)
        if r.get("events_told") and not wrong: return self._unanswered_tick(r)
        if not self._subscribe_late(): return
        self._clear_activity()
        self.away_told[self.R.state.owner_chat()] = time.time()   # the alert is this chat's note too (away_due)
        with self.R.state.editing(READY_FILE) as w:
            if not w.get("events_pending") or w.get("events_told") and not self._told_of_dots(w): return   # it subscribed this very moment, or _ended_tick was first
            w["events_told"] = int(time.time())   # kept, so a restart doesn't say it again
            if not self._is_dots(): w["instant_told"] = True
            unheard = w.pop("events_unheard", None)
            if unheard: w["events_cut"] = w.get("events_cut", 0) + 1   # here: one that's only replaced doesn't count
            first = w.get("events_cut") == DOT_CUT_OFTEN   # it keeps ending: that asks something else of the owner, so they hear it, once
            ended, since = w.get("events_ended"), w["events_pending"]
            never = unheard and w.get("events_never")
            if ended and not never: w["events_unreported"] = since
        if ended: self._report_subscription("told", time.time() - since)
        if ended and never: self._report_subscription("unheard", time.time() - since)   # no event ever woke this Dots, and what one brought still waits
        elif ended: self._unanswered_tick(self.R.state.read_json(READY_FILE, {}))
        told = self._alert(self._not_subscribed_note(), remind=wrong or first and self._keeps_ending())
        self.keep_state(); self.log(f"watchdog: Dots' subscription to its messages " + ("was ended" if ended else "is missing") + f", {told}")

    def _unanswered_tick(self, r):
        """Once per end that the owner was told of, report "waits" when a message that expects an answer does, now or later (r: READY_FILE).
        An owner who ended it on purpose, with nobody writing since, has none. An end that an older version told of isn't reported again."""
        since = r.get("events_unreported")
        if not since or not self._someone_waits(): return
        with self.R.state.editing(READY_FILE) as w:
            if not w.pop("events_unreported", None): return   # it subscribed this very moment, or another thread was first
        self._report_subscription("waits", time.time() - since); self.keep_state()

    def _someone_waits(self):
        """Whether a message that expects an answer hasn't reached the agent: one in the held batch, or one that came since. What the
        agent won't get any more (router.gather) doesn't wait: before a /stop or /new, and from a group the bot has left."""
        W, R, waits = self.W, self.R, set()
        def came(d):
            if "group_removed" in d: waits.difference_update([k for k in waits if R.state.chat_of(k) == str(d["group_removed"])])
            elif d.get("command") in ("stop", "new"): waits.discard(R.router.key_of(d))
            elif d.get("command") in ("groupphoto", "groupdesc", "groupupdate") or replies.counted(d) and replies.expects_answer(d): waits.add(R.router.key_of(d))
        for line in self._held_answer().splitlines():
            if line.startswith("EVENT "): [came(d) for _, d in W.items_for([line[6:]])]
            elif line.startswith("STOP "): waits.discard(line[5:].split(": ")[0])
            elif re.match(r"GROUP (PHOTO|DESCRIPTION) TASK ", line): waits.add(line.split(" TASK ")[1])
        try: new = W._lines()[W._int_file(W.DONE):]
        except OSError: new = []
        for _, d in W.items_for(new): came(d)
        return bool(waits)

    def _back_tick(self):
        """The other half of every alert: once the agent gets its messages again, the owner's message says so (Outage.back). A Muse's
        is in server/agents/muse/quiet.py."""
        st = self.R.state; r = st.read_json(st.ROUTER, {}); pending = bool(r.get("back_pending"))   # told by "stopped listening", also of an older version
        if not (pending or self.outage.down and self.outage.editable) or not self._listens_again(r): return
        if not r.get("alert_held"):   # else they never heard that it stopped
            if not self.outage.back(new=pending): return   # Telegram didn't take it: again in 30 s
        with st.editing(st.ROUTER) as w:
            for k in ("back_pending", "down_alerted", "alert_held"): w.pop(k, None)   # its next outage is told too
        self.keep_state(); self.log("watchdog: router back")

    def _listens_again(self, r):
        """Whether what the owner was told is over: a real poll, not just a fresh start after a deploy, and the messages it was about were taken."""
        sid = r.get("session_id")
        if self.reconnecting(): return False
        if not sid: return self.grok.active() and not self.grok.away_note() and not self.grok.quiet.silent()   # a routine never calls
        if self.waiting_for_events() or self.went_silent(self.watch["since"]): return False
        if r.get("computer_told") or r.get("wake_missed") and self._held_answer(): return False
        # Duet reading its messages because the person wrote to it isn't listening: with a waker, only the waker is
        # (nor is a Dots that asks for its messages, with no subscription to wake it)
        if self.uses_waker(): return bool(self.waker_poll) and not self.no_waker()
        return self.events_on() if EVENTS and self.chatgpt_kind() == "dot" else bool(self.seen())

    def _watchdog_tick(self): self._stopped_tick(); self._back_tick()

    def _stopped_tick(self):
        st = self.R.state
        if (self.R.access.load().get("name_pending") or [None, 9e99])[1] <= time.time():   # a rename Telegram put off (429)
            with self.update_lock: self.R.identity.retry_name(self.R.access.load())
        r = st.read_json(st.ROUTER, {})
        sid = r.get("session_id")
        if not sid or self.reconnecting(): return   # never set up, or a new router is on its way: nothing to watch
        if self.waiting_for_events(): return self._subscribe_tick()
        down = self.went_silent(self.watch["since"])
        chatgpt = str(sid).startswith(CHATGPT_SESSION) and self.events_on()
        late = chatgpt and self._overdue()
        if late and r.get("wake_missed") != late:
            # an event's wake is best effort: when it didn't come, say so, so the owner can send continue. Once per batch:
            # event_tick wakes ChatGPT for the same one again every REWAKE_S, for as long as it waits
            self.away_told[st.owner_chat()] = time.time()   # the alert is this chat's note too (away_due)
            with st.editing(st.ROUTER) as w: w["wake_missed"] = late   # kept, so a restart doesn't say it again
            told = self._alert(self.missed_note())
            self.keep_state(); self.log(f"watchdog: {self.chatgpt_name()} missed a wake, {told}")
            return
        if on_computer(sid): return self._computer_tick(sid, r, down)
        if self.loops_in_turn(sid): return self._loop_tick(sid, r, down)
        late = self.duet() and self._overdue()
        if late and r.get("wake_missed") != late and r.get("down_alerted") != sid:   # one alert for one outage
            self.away_told[st.owner_chat()] = time.time()   # the alert is this chat's note too (away_due)
            with st.editing(st.ROUTER) as w: w["wake_missed"] = late   # before the alert: no typing under it
            told = self._alert(DUET_STOPPED_NOTE if self.no_waker() else DUET_MISSED_NOTE)
            self.keep_state(); self.log(f"watchdog: Claude Duet missed a wake, {told}")
            return
        never = self.waiting_for_waker()
        # (a missed wake was this outage's alert, while its messages wait. A new setup whose waker never started is another)
        if down and r.get("down_alerted") != sid and (never or not self.wake_missed()):
            self._clear_activity()   # nothing is working on them now: no typing, and no "Still working…" over the alert
            if never:   # it never listened by itself, so it didn't stop
                text = ("⚠️ Claude Duet's waker hasn't started, so messages to this bot are answered only when you write to Claude Duet.\n\n"
                        "To start it, tell Claude Duet:\n```\nrestart Switchboard\n```\nThen tap Start on the waker card it shows.")
            elif self.duet():
                text = ("⚠️ Claude Duet stopped listening, so messages to this bot aren't answered right now.\n\n"
                        "To restart it, tell Claude Duet:\n```\nrestart Switchboard\n```" +
                        ("\nThen tap Start on the waker card it shows." if self.uses_waker() else ""))
            elif str(sid).startswith(CHATGPT_SESSION):
                text = self._chatgpt_stopped()
            elif str(sid).startswith(grokbuild.SESSION):
                where = grokbuild.chat_link(sid)
                text = ("⚠️ Grok Build stopped listening, so messages to this bot aren't answered right now.\n\n"
                        f"To restart it, open {where} and send:\n```\ncontinue\n```")
            else:
                text = ("⚠️ Your Claude agent stopped listening, so messages to this bot aren't answered right now.\n\n"
                        f"Open https://claude.ai/code/{sid}\n\n"
                        "• If it's asking for permission, allow it. To be asked less often, choose Auto in the mode menu next to the message box.\n"
                        "• If not, send:\n```\nresume\n```")
            self.away_told[st.owner_chat()] = time.time()   # the alert is this chat's note too (away_due)
            told = self._alert(text)
            with st.editing(st.ROUTER) as w: w["down_alerted"] = sid; w["back_pending"] = not never   # "I'm ready" follows a first start
            self.keep_state()
            self.log("watchdog:", "Duet's waker never started," if never else "router down,", told)


TURN_END_TOOLS = {"send", "skip"}   # a ChatGPT chat with events hears MORE_WAITING or NEXT after these (call_tool)
BATCH_TOOLS = {"send", "progress", "claim", "skip", "next_events"}   # they name the event's batch they answer (take_event)
ONLY_OLD_EVENT = (" If you only see this connector's older bot.message event, subscribe to that one the same way: never to both.")
HIDDEN = {"send_file"}   # it needs files on this server
# Tools that name a chat: the session may only use them on chats that reached it (server/connector/router.py check_target)
CHAT_TOOLS = {"send", "edit", "react", "progress", "skip", "claim", "set_group_photo", "set_group_description"}
NEXT_EVENTS_TOOL = {
    "name": "next_events",
    "description": "",   # next_events_tool: the guide for one agent
    "inputSchema": {"type": "object", "properties": {
        "wait_s": {"type": "integer", "minimum": 1, "maximum": WAIT_MAX},
        "mcp_tool_timeout": {"type": "string", "description": "Only after CHECK_TIMEOUT: what `echo ${MCP_TOOL_TIMEOUT:-0}` printed."}}},
    "title": "Wait for new messages",
    "annotations": {"title": "Wait for new messages", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

WAKE_DUET_TOOL = {
    "name": "wake_duet",
    "description": "Claude Duet's waker only. Waits for messages to a bot Claude Duet answers (up to ~270 s) and "
                   "returns WAKE, NO WAKE, CHECK_TIMEOUT, SUPERSEDED or NOT_DUET, as the guide below says. Never the "
                   "messages themselves. On WAKE, the waker wakes Claude Duet's session with Claude Code's own "
                   "session messaging, which the person approves.\n\n" + guides.WAKER,
    "inputSchema": {"type": "object", "properties": {
        "project": {"type": "string", "description": "Claude Duet's project id (chan_…), once you found it: remembered from then on"},
        "mcp_tool_timeout": {"type": "string", "description": "Only after CHECK_TIMEOUT: the number its command printed."}}},
    "title": "Wake Claude Duet",
    "annotations": {"title": "Wake Claude Duet", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}

SET_GROUP_PHOTO_TOOL = {
    "name": "set_group_photo",
    "description": "Set a group's photo (the bot must be an admin with Change group info): a PNG or JPEG, base64-encoded. "
                   "Images are center-cropped to a square.",
    "inputSchema": {"type": "object", "required": ["chat", "png_base64"], "properties": {
        "chat": {"type": ["string", "integer"], "description": "the group's chat id"},
        "png_base64": {"type": "string", "description": "the image file, base64-encoded (512×512 is plenty)"}}},
    "title": "Set the group photo",
    "annotations": {"title": "Set the group photo", "readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}}


def _batch_of(text):
    """A held batch's id: from its text, so it's the same after a restart."""
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def _with_batch(tool):
    """A tool ChatGPT sees, with the batch of the event it answers. A copy: other agents' tools stay as they are."""
    schema = tool["inputSchema"]
    return dict(tool, inputSchema=dict(schema, properties=dict(schema["properties"], batch={
        "type": "string", "description": "the event's batch, when the messages came inside an event; leave it out otherwise"})))


def events_name():
    from server.connector import mcp_events as events
    return events.NAME


def next_events_tool(agent=None):
    """next_events: the guide for one agent (None: every agent), and no messaging app's rules."""
    tool = with_args(NEXT_EVENTS_TOOL, {"runs_in": computer.RUNS_IN}) if agent in (None, "claude_code") else NEXT_EVENTS_TOOL
    return dict(tool, description="For the session that runs this bot. Waits for the bot's messages (up to "
                "~270 s) and returns ANSWER, NO ACTIONS, CHECK_TIMEOUT, ROUTER_NOT_SET_UP, SUPERSEDED or MOVED, as the "
                "guide below says.\n\n" + guides.build(guides.ANSWER_PARTS, agent, layered=True))


def _with_guide(t, duet=True):
    """router_setup carries Claude Duet's guide (Duet reads it at setup; duet=False: a session that isn't Duet's
    gets none); set_group_photo takes the picture itself."""
    if t["name"] == "router_setup" and not duet:
        return dict(t, description=t["description"] + " In Claude Code, its result also gives a title for this session, "
                    "which the session sets as its own name.")
    if t["name"] == "router_setup":
        t = with_args(t, {"on_computer": computer.ARG})
        return dict(t, description=t["description"] + " " + computer.ID_NOTE + " In Claude Code, its result also gives a title for this session, "
                    "which the session sets as its own name.\n\n" + guides.DUET)
    if t["name"] == "set_group_photo": return SET_GROUP_PHOTO_TOOL
    return t


def with_args(t, more):
    """A tool that also takes these arguments. Always a copy: what's done to one bot's tools stays off the shared ones."""
    schema = dict(t.get("inputSchema") or {"type": "object"})
    schema["properties"] = dict(schema.get("properties") or {}, **more)
    return dict(t, inputSchema=schema)


def ours(out):
    """ACTIONS name the relay's tools as `telegram-relay <tool>`; here they are this connector's tools."""
    if not isinstance(out, str): return out
    return out.replace("telegram-relay ", "Switchboard ")


def framed(data, bg=(221, 228, 242), room=0.68):
    """A PNG on a soft background, scaled to `room` of a square and centered, so Telegram's round crop keeps all of it.
    Anything we can't decode (a JPEG) goes as it is."""
    from server.agents import avatar
    d = avatar._decode_png(data)
    if not d: return data
    w, h, rows = d
    size = max(w, h); n = int(round(size / room)); ox, oy = (n - w) // 2, (n - h) // 2
    out = [bytearray(bg * n) for _ in range(n)]
    for y, row in enumerate(rows):
        line = out[y + oy]
        for x, (r, g, b, a) in enumerate(row):
            if a:
                i = (x + ox) * 3
                line[i] = (r * a + bg[0] * (255 - a)) // 255
                line[i + 1] = (g * a + bg[1] * (255 - a)) // 255
                line[i + 2] = (b * a + bg[2] * (255 - a)) // 255
    return avatar._png(n, n, out)

