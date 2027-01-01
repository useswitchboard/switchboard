"""A Telegram bot: one bot the person made in BotFather, in the shared Switchboard Cloud process (server/bot.py has
what every app's bot shares). What only Telegram does:
* Messages come by webhook (POST /tg/<bot>/<path>, checked against its secret token), one update at a time. On a server
  with no public address the bot polls Telegram for them instead (poll.py): whoever makes the bot says so (arrive).
* The bot sets itself up through the Bot API: its commands, group privacy off, its name and picture for its agent.
* It can write first only to someone who started it, so its notes to its creator retry for a while.
* Its token can change (BotFather): set_token points the webhook at the new one.
* Where nobody knows who made the bot, it can wait for whoever has its claim code (claim_code).
"""
import json, os, re, secrets, threading, time, traceback

from server import reports
from server.apps.telegram import api, poll
from server.apps.replies import Told
from server.apps.telegram.api import IDLE_LOOK
from server.bot import (AGENT_PLATFORM, ANTIGRAVITY_AVATAR, CHATGPT_AGENTS, CHATGPT_AVATAR, CODEX_AVATAR, DOT_AVATAR, DUET, DUET_AVATAR, DUET_GROUP_NOTE, DUET_WAKER_NOTE, GROK_AVATAR, GROKBUILD_AVATAR, READY_FILE, SETUP_EVERY, Bot, load_relay)

_FINISHING = threading.BoundedSemaphore(4)   # bots that do the rest of their start at once (_finish_start): a server that starts many has messages to answer meanwhile
HANDLED_MAX, HANDLED_S = 200, 86400   # how many handled updates are remembered (state.HANDLED), and how long: Telegram keeps one for a day
_COMMAND = re.compile(r"/[A-Za-z0-9_]{1,32}")


def _tg_error(e):
    """Telegram's own reason for a refused call (e.g. "Forbidden: bot can't initiate conversation with a user")."""
    try: return json.load(e).get("description") or type(e).__name__
    except Exception: return f"{type(e).__name__}: {str(e)[:120]}"


def update_line(u, ready, now=None):
    """One log line per Telegram update: its kind, the chat type, the command if it is one, how long after it was sent
    it reached us, and whether the agent was set up. Never the text or who sent it. A late update (say a /start that
    Telegram held until our webhook was set) shows up as its age. A Stop has no time of its own: it names its draft, so a
    late one can be matched with an earlier one."""
    kind = next((k for k in u if k != "update_id"), "?")
    obj = u.get(kind) if isinstance(u.get(kind), dict) else {}
    m = obj.get("message") if kind == "callback_query" else obj
    m = m if isinstance(m, dict) else {}
    parts = [x for x in ((m.get("chat") or {}).get("type"),) if x]
    cmd = _COMMAND.match(m.get("text") or "") if kind == "message" else None
    if cmd: parts.append(cmd.group(0))
    if kind == "stopped_message_generation": parts.append(f"draft {obj.get('draft_id', '?')}")
    sent = m.get("edit_date") or m.get("date") if kind != "callback_query" else None
    age = f", {int((now if now is not None else time.time()) - sent)}s old" if isinstance(sent, (int, float)) else ""
    return (f"update {u.get('update_id', '?')}: {kind}" + (f" ({', '.join(parts)})" if parts else "") + age
            + ("" if ready else ", agent not set up yet"))

class TelegramBot(Bot):
    APP = "telegram"

    def __init__(self, bot_id, token, state_dir, log, arrive="webhook"):
        """arrive: how its messages get here, "webhook" or "poll"."""
        if arrive not in ("webhook", "poll"): raise ValueError(f"messages arrive by webhook or poll, not {arrive!r}")
        self._token = token
        self.webhook_path = secrets.token_urlsafe(24)
        self.webhook_secret = secrets.token_urlsafe(24)
        self._handled, self._taking, self._taking_now = None, set(), threading.Condition()   # state.HANDLED once read, and the updates being handled (_take_once)
        self._menu_avatars = None   # whether the command menu last sent offered /newavatar (_refresh_menu)
        self._menu_new = None   # and whether it offered /new
        self._menu_retry = None   # the thread of the loop's last menu retry (_housekeeping): one at a time
        self._menu_lock = threading.Lock()   # start() and a sign-in's set_agent can refresh it at once: one at a time
        self.known = {}   # what the start asked Telegram about this bot just before, so start() doesn't ask again: "me" (getMe's answer) and "webhook" (True: Telegram has our address)
        self.before_rest = lambda: None   # the start sets it: returns when there's time for the rest of the setup (_finish_start), such as after every bot is up
        self.setup_done = None   # start()'s thread for the setup after the webhook (_finish_start)
        self.claim_code = ""   # the start sets one where only its claim link makes an owner (_claimed)
        self.connect_note = ""   # and one where "go back to your agent" isn't the way to finish the setup (_not_ready_text)
        self.setup_note = None   # how far the setup is, for the owner only (the start sets it)
        self.note_sent = lambda t, chat, message, text: None   # the start sets it: this chat was told how the setup stands, in this message
        super().__init__(bot_id, state_dir, log)
        self.poller = poll.Poller(self) if arrive == "poll" else None
        self.R.handler.CLAIMER = lambda: self.creator_fn()   # only the creator can claim the bot (handler.py)
        self.R.handler.AGENT = lambda: self.own_name() or (DUET if self.duet() else self.agent)   # named in the /start reply
        self.R.handler.SUPPORT = self.support_link
        self.R.handler.STILL_OPEN = self.still_open   # a reply answers every message the agent was handed: typing stops
        self.R.handler.TELL_THROUGH = self._through   # for a notice to an owner who never opened its chat (handler.py tell_owner)
        self.R.handler.AWAY_NOTE = self.away_note   # Claude Duet without its waker, Dots before it subscribed: /start says so, and nothing shows "typing"
        self.R.handler.GROUP_AWAY = self.group_away   # and when somebody addresses the bot in a group, its owner hears it

    def _load_relay(self, state_dir):
        return load_relay(self.id, self._token, state_dir)

    def start(self, public):
        R = self.R
        self.public = public
        if self.poller: self.poller.claim()   # raises when another server on this computer polls this bot
        os.makedirs(R.config.TYP, exist_ok=True)
        # Telegram can fail any call here, and the server then runs start() again (server/app.py _start_again): the loops
        # begin only at the end, once.
        known, self.known = self.known, {}   # for the first try only: a later one asks Telegram
        # what a webhook update needs first: who we are (group @mentions) and where Grok Bot's or Muse's events go
        if self.agent: self._use_agent(self.agent)   # a known agent first: the menu sent below is already its own
        me = known.get("me") or R.messenger.call("getMe").get("result") or {}
        if me: R.handler.init_bot(me)
        self._own_by_creator()
        self.grok.start()
        self.muse.start()
        self._legacy_update()
        self.username = me.get("username")
        # then the webhook, before the slow setup below: a new bot's first /start comes seconds after it's created
        if self.poller: self.poller.start(); self.log("started @", self.username, "polling")
        elif known.get("webhook"): self.log("started @", self.username, "webhook: set already")
        else: self._set_webhook("started @", self.username, "setWebhook:")
        # the rest on its own thread: nobody waits for it
        rest = threading.Thread(target=self._finish_start, args=(me, bool(known.get("webhook"))), daemon=True); rest.start()
        self.setup_done = rest   # only once it runs: whoever sees it may join it
        threading.Thread(target=R.messenger.typing_loop, daemon=True).start()
        threading.Thread(target=self._joins_loop, daemon=True).start()
        threading.Thread(target=self._watchdog_loop, daemon=True).start()

    def _set_webhook(self, *said, mark=""):
        """Have Telegram send the bot's messages here. mark: something after the address that nobody reads (_finish_start)."""
        r = self.R.messenger.call("setWebhook", url=f"{self.public}/tg/{self.id}/{self.webhook_path}{mark}", secret_token=self.webhook_secret,
                                 allowed_updates="[]")
        self.log(*said, r.get("ok"), r.get("description", ""))

    def _finish_start(self, me, webhook=False):
        """What start() leaves for after the webhook is up: group settings, the command menus and the bot's profile. me: getMe's
        answer. webhook: it was up before, so it's set again now, as a new address: Telegram then starts over with what the server
        before this one didn't take, instead of when it would try next. For the address it has, it only says "already set"."""
        self.before_rest()
        with _FINISHING:
            try:
                if webhook and not self.stopped: self._set_webhook("setWebhook again:", mark=f"?start={secrets.token_hex(4)}")
            except Exception as e: self.log("setWebhook again failed:", type(e).__name__)   # it's the address Telegram had
            try:
                self._privacy_off(me)
                self._refresh_menu(force=True); self.R.share.ensure_profile()
            except Exception:
                self.log("setup after start failed:", traceback.format_exc(limit=2))

    def _own_by_creator(self):
        """A bot we created for someone is theirs from the start: no claim step, so their first DM (the /start Telegram
        sends, or a "hi") goes to the agent instead of being spent on "You're now this bot's owner"."""
        try:
            creator = self.creator_fn()
            if creator and not self.owner():
                self.R.handler.make_owner(creator, commands=False); self.log("owner set to its creator")
        except Exception as e:
            self.log("setting the owner failed:", type(e).__name__, str(e)[:200])

    def _privacy_off(self, me):
        """Privacy mode off, so @mentions and smart mode work in groups, and Bot-to-Bot Communication Mode on, so it
        hears other bots there (two agents in one group): the bot sets both on itself (setMySettings), no BotFather
        needed. Privacy only when getMe says it's on; bot-to-bot once (getMe doesn't report it). Groups the bot was in
        before keep the old privacy mode until it's re-added (Telegram's rule)."""
        try:
            talk = self.R.state.read_json("settings.json", {}).get("bots_talk")
            params = {**({"can_read_all_group_messages": "true"} if me.get("can_read_all_group_messages") is False else {}),
                      **({} if talk else {"can_communicate_with_bots": "true"})}
            if params:
                r = self.R.messenger.call("setMySettings", **params)
                self.log("group settings", ", ".join(params), r.get("ok"), r.get("description", ""))
                if r.get("ok") and not talk:
                    with self.R.state.editing("settings.json") as st: st["bots_talk"] = True
        except Exception as e:
            self.log("group settings failed:", type(e).__name__, str(e)[:200])

    def stop(self):
        self.stopped = True; self.R.access.WAITS.set()   # _joins_loop ends
        if self.poller: self.poller.stop(); return
        try: self.R.messenger.call("deleteWebhook")
        except Exception: pass

    def set_token(self, token, public):
        """The owner made a new token (the old one stops working): use it from now on, and point the webhook here with
        it. The bot keeps its state. True when the token was new."""
        C = self.R.config
        if not token or token == C.TOKEN: return False
        C.TOKEN, C.API = token, f"{C.BASE}/bot{token}/"   # the bot's settings: every relay call reads them there
        if self.poller: self.poller.wake(); self.log("new token; polling goes on with it"); return True
        self.public = public; self._set_webhook("new token; setWebhook:")
        return True

    def session_title(self):
        """The title the bot's Claude Code session gives itself: "Telegram <the bot's name> (@bot)"."""
        try: name = (self.R.messenger.call("getMe").get("result") or {}).get("first_name") or ""
        except Exception: name = ""
        return f"Telegram {name} ({self.handle()})" if name else f"Telegram {self.handle()}"

    def _joins_loop(self):
        """Every 5 s while a group's welcome or another bot's message waits for its time; else it sleeps until one does (WAITS)."""
        H, waits = self.R.handler, self.R.access.WAITS
        while not self.stopped:
            waits.clear(); more = True
            try:
                with self.update_lock: H.flush_joins(); H.release_held(); more = H.waiting()
            except Exception:
                self.log("joins or held messages failed:", traceback.format_exc(limit=2))
            if more: time.sleep(5)
            else: waits.wait(IDLE_LOOK)

    def set_agent(self, agent):
        """Give this tenant's relay the agent's platform, and the bot that agent's name and picture (once per
        agent: the relay's own owner-claim setup then leaves them alone). Grok Bot, Duet and ChatGPT use their own
        mark, never a generated picture; Claude gets the relay's generated Claude avatar."""
        agent, plat = self._use_agent(agent)
        if not plat: return
        I = self.R.identity
        with self.update_lock:
            a = self.R.access.load()
            changed = a.get("identity_platform") != plat
            if changed:
                if a.get("identity_platform"):   # another agent now: the last one's own name and picture aren't this one's
                    for f in ("name.txt", "avatar.png"):
                        try: os.remove(os.path.join(self.dir, f))
                        except OSError: pass
                I.setup_identity(a, force=True)
                a = self.R.access.load(); a["identity_platform"] = plat; self.R.access.save(a)
        if self.username:   # started: its menu may predate this agent. Off the setup's path: a slow Bot API call can't delay it
            threading.Thread(target=self._refresh_menu, daemon=True).start()
        if changed: self.log("identity set for", agent)

    def _use_agent(self, agent):
        """This bot's relay answers for the agent: its platform and how its picture is made, here only (no Telegram call).
        start() does it first, so the first command menu it sends is already the agent's. (agent, platform), or (.., None)."""
        if agent == "Claude" and self.duet(): agent = DUET   # Duet signs in as Claude; its router_setup says it's Duet
        if agent == "ChatGPT" and self.chatgpt_kind(): agent = self.chatgpt_name()   # likewise ChatGPT (Work), Codex, Dots
        plat = AGENT_PLATFORM.get(agent)
        if not plat: return agent, None
        self.agent = agent
        I = self.R.identity
        I.platform = lambda: plat   # this bot only: own_name, generates_avatars and /newavatar follow it
        own = {"duet": DUET_AVATAR, "chatgpt": CHATGPT_AVATAR, "codex": CODEX_AVATAR, "dot": DOT_AVATAR,
               "grokbuild": GROKBUILD_AVATAR, "antigravity": ANTIGRAVITY_AVATAR}.get(plat)
        if plat in ("grokbot", "dot"):   # its own picture (uploaded from a one-time link), else the platform's
            fallback = GROK_AVATAR if plat == "grokbot" else DOT_AVATAR
            I.own_avatar = lambda: self._own_avatar() or fallback
            I.set_avatar = lambda force_generate=False: self._upload_photo(open(I.own_avatar(), "rb").read())
        elif own:   # its own picture, never a generated one
            I.own_avatar = lambda: own
            I.set_avatar = lambda force_generate=False: self._upload_photo(open(own, "rb").read())
        elif plat == "muse":   # the Muse's own picture (SB identity saves it), as it is: never fitted, never generated
            I.own_avatar = self._own_avatar
            I.set_avatar = lambda force_generate=False: (lambda p: self._upload_photo(open(p, "rb").read()) if p else None)(self._own_avatar())
        else:   # back from Duet to Claude: the relay's own (generated) avatar again
            I.own_avatar, I.set_avatar = self._own_avatar, self._set_avatar
        return agent, plat

    def _housekeeping(self):
        """On its own thread, one at a time: a slow Bot API call never holds up the watchdog's router checks."""
        if not self.username or (self._menu_retry and self._menu_retry.is_alive()) or not self._menu_stale(): return
        self._menu_retry = threading.Thread(target=self._retry_menu, daemon=True); self._menu_retry.start()

    def _menu_stale(self):
        """Whether _retry_menu has something to send: almost never, so an idle bot starts no thread for it."""
        H = self.R.handler
        return bool(H.COMMANDS_PENDING[0] or (not H.NO_NEW()) != self._menu_new or bool(self.R.identity.generates_avatars()) != self._menu_avatars)

    def _retry_menu(self):
        """A menu Telegram turned down is sent again (all of it, if the groups' didn't go through); else no call."""
        self._refresh_menu(force=self.R.handler.COMMANDS_PENDING[0])

    def _refresh_menu(self, force=False):
        """The command menu, sent again only when what it offers changed: /newavatar is there only while the agent's
        pictures are generated (Claude's), which start() can't know before set_agent names the agent; /new, in the
        groups' menus too, isn't there for a Muse that remembers by itself, which its first take says."""
        with self._menu_lock:   # what to send is read inside it, so the last one sent always matches the agent now
            want = bool(self.R.identity.generates_avatars())
            new = not self.R.handler.NO_NEW()
            if self._menu_new is not None and new != self._menu_new: force = True   # the groups' menus change as well
            if not force and want == self._menu_avatars: return
            if self.R.handler.set_commands(private_only=not force):   # only once Telegram took it: else the loop tries again
                self._menu_avatars, self._menu_new = want, new
            else: self.log("commands not set: tried again within a minute")

    def _upload_photo(self, data):
        """setMyProfilePhoto with the picture as it is (relay's set_avatar would fit it to a black circle)."""
        ext = "jpg" if data[:3] == b"\xff\xd8\xff" else "png"
        try:
            self.R.messenger.upload("setMyProfilePhoto", "pic", f"avatar.{ext}", data, timeout=60,
                                    photo=json.dumps({"type": "static", "photo": "attach://pic"}))
            return data
        except Exception as e:
            self.log("setMyProfilePhoto failed:", type(e).__name__); return None

    def became_ready(self):
        """The agent just finished its setup: tell the creator, once (also across restarts). Returns whether the creator
        got that notice (now, or when it was sent before), so a setup knows they already have a chat with the bot."""
        st = self.R.state
        with st.editing(READY_FILE) as r:
            if r.get("notified"): return bool(r.get("told_creator"))
            r["notified"] = int(time.time())
        self.log("agent set up: bot is ready")
        told = set()   # said by the bot itself: to who wrote to it while connecting, and to its creator
        creator = self.creator_fn()
        for chat in dict.fromkeys(str(c) for c in list(self.waiting) + ([creator] if creator else [])):
            try:
                self.R.messenger.call("sendMessage", chat_id=chat, text=f"🟢 I'm ready. {self.R.handler.AGENT() or 'Your agent'} is listening: say hi!")
                told.add(str(chat)); self.log(f"ready notice to {chat}: sent"); self._in_place_of(chat)
            except Exception as e:   # mostly "bot can't initiate conversation": they never started it (the manager tells them)
                self.log(f"ready notice to {chat} failed: {_tg_error(e)}")
            if creator and chat == str(creator):
                reports.ready_notice(creator, self.id, chat in told, self.agent)
        self.waiting.clear()
        if creator and str(creator) in told:
            with st.editing(READY_FILE) as r: r["told_creator"] = True
        if self.on_ready:
            try: self.on_ready(self, told)
            except Exception: self.log("on_ready failed:", traceback.format_exc(limit=2))
        return bool(creator and str(creator) in told)

    def _first_steps(self, u):
        """Onboarding steps the bot sees itself, logged once each like the manager bot's: its owner's
        first message once it's set up, and the first group it's added to. Ids only."""
        if not self.ready(): return
        m, mc = u.get("message") or {}, u.get("my_chat_member") or {}
        uid = self.owner() or self.creator_fn()
        if (m.get("chat") or {}).get("type") == "private" and uid and str((m.get("from") or {}).get("id")) == str(uid):
            step, who = "first_dm", uid
        elif (mc.get("chat") or {}).get("type") in ("group", "supergroup") and \
                (mc.get("new_chat_member") or {}).get("status") in ("member", "administrator"):
            step, who = "first_group", (mc.get("from") or {}).get("id")
        else: return
        with self.R.state.editing(READY_FILE) as r:
            if r.get(step): return
            r[step] = int(time.time())
        what = "first message to the bot" if step == "first_dm" else "added the bot to a group"
        self._log(f"onboard {who} [{self.id}]: {what}")
        reports.onboard_step(who, what, self.id)

    def _private_dm(self, u):
        m = u.get("message") or {}
        if (m.get("chat") or {}).get("type") != "private" or (m.get("from") or {}).get("is_bot"): return None
        return m

    def _answers(self, chat):
        """Whether the bot answers this private chat once its agent is set up: its owner's, and who the owner let in. While
        nobody is known to own it, anyone's: who writes first becomes its owner. How a setup goes is only for them to hear."""
        owner = self.owner() or self.creator_fn()
        return not owner or str(chat) == str(owner) or str(chat) in map(str, self.R.access.load().get("allowFrom", []))

    def _reconnecting_note(self, u):
        """While reconnecting: the message is taken (the new router gets it); say once per chat what's going on."""
        m = self._private_dm(u)
        if not m or not self._answers(m["chat"]["id"]): return   # handler.py tells anyone else that the bot is private
        with self.gen_lock:   # webhooks run in parallel: check and note in one step
            if m["chat"]["id"] in self.waiting: return
            self.waiting.add(m["chat"]["id"])
        # Grok Bot goes on with its setup by itself once the bot is picked: there is nothing for them to finish
        r = self.R.messenger.call("sendMessage", chat_id=m["chat"]["id"], text=self.grok.setting_up_note() or (
            f"⏳ Reconnecting {self.agent or 'your agent'} to me. Finish the setup in {self.agent or 'your agent'} "
            "(if it's waiting, say: done). I'll answer this as soon as it's set up."))
        self._setup_told(m["chat"]["id"], r)

    def tell_setting_up(self):
        owner, note = self.owner() or self.creator_fn(), self.grok.setting_up_note(first=True)
        if not owner or not note: return
        owner = int(owner)
        with self.gen_lock:
            if owner in self.waiting: return
            self.waiting.add(owner)   # told "I'm ready" once it is, and not told again when they write meanwhile
        try: self._setup_told(owner, self.R.messenger.call("sendMessage", chat_id=owner, text=note))
        except Exception as e:   # they never opened the bot: they hear it when they write
            self.waiting.discard(owner); self.log(f"setting-up notice failed: {_tg_error(e)}")

    def _setup_told(self, chat, r):
        """This message (Telegram's answer to it, or its id) says how the setup goes in this chat. The one before it goes, and "I'm ready" takes
        its place. Not for an answer to something they wrote during the setup."""
        message = (r.get("result") or {}).get("message_id") if isinstance(r, dict) else r
        if not message: return
        with self.R.state.editing(READY_FILE) as s: notes = s.setdefault("notes", {}); before = notes.get(str(chat)); notes[str(chat)] = message
        if before: self.R.handler.take_back(chat, before)

    def _in_place_of(self, chat):
        """"I'm ready" is in this chat: what it said there about the setup, or that the agent stopped, goes."""
        chat, st = str(chat), self.R.state
        with st.editing(READY_FILE) as r: over = [(r.get("notes") or {}).pop(chat, None)]
        if chat == st.owner_chat():
            with st.editing(st.ROUTER) as r: r.pop("alert_open", None); over.append(r.pop("alert_msg", None))
        for message in over:
            if message: self.R.handler.take_back(chat, message)

    def setting_up_note(self, tries=8, every=3):
        """A new bot, connected from an agent's sign-in, that the agent is still setting up: it tells its creator so
        itself, without waiting for their /start (one sent in the seconds before our webhook is set never reaches us).
        Telegram lets it write only once they started it, so it tries for a short while."""
        creator = str(self.creator_fn() or "")
        if not creator: return
        for i in range(tries):
            if i: time.sleep(every)
            with self.gen_lock:
                if self.ready() or self.stopped or creator in self.noted: return
            text = self._not_ready_text()
            try: r = self.R.messenger.call("sendMessage", chat_id=creator, text=text)
            except Exception: continue   # mostly "bot can't initiate conversation": they haven't started it yet
            with self.gen_lock: self.noted[creator] = time.time(); self.waiting.add(creator)
            self._setup_told(creator, r); self._note_sent(creator, r, text)
            self.log("setting-up note sent"); return

    def waker_note(self):
        creator = self.creator_fn()
        for chat in dict.fromkeys(str(c) for c in list(self.waiting) + ([creator] if creator else [])):
            try:
                if chat == str(creator):
                    told = self.tell_owner(DUET_WAKER_NOTE)
                    if told.way == "other": self.log(f"waker note to {chat}: told another way"); continue
                    if not told: raise told.error
                    self._setup_told(chat, told.id)
                else: self._setup_told(chat, self.R.messenger.call("sendMessage", chat_id=chat, text=DUET_WAKER_NOTE))
                self.log(f"waker note to {chat}: sent")
                self.away_due(chat)   # counts as this chat's note: a message right after it isn't told the same again
                with self.gen_lock: self.noted[chat] = time.time(); self.waiting.add(chat)   # told "I'm ready" once the waker starts
            except Exception as e: self.log(f"waker note to {chat} failed: {_tg_error(e)}")

    def _not_ready_text(self, theirs=True):
        if self.waiting_for_waker(): return DUET_WAKER_NOTE
        if theirs and self.setup_note: return self.setup_note
        if self.connect_note: return self.connect_note
        if self.agent == "Grok Bot":
            return "⏳ Grok Bot is setting me up. It takes about a minute: I'll message you here when I'm ready."
        if self.agent in ("Grok Build", "Antigravity"):
            return (f"⏳ Almost there: finish the setup in your {self.agent} chat. "
                    "I'll message you here when I'm ready.")
        if self.agent == "Muse":
            return ("⏳ Connecting Muse to me. Go back to Muse to follow the setup. "
                    "I'll message you here when I'm ready.")
        if self.agent in CHATGPT_AGENTS:   # its sign-in ends in ChatGPT's Plugins page, not in a chat waiting for "done"
            return ("⏳ Almost there: in ChatGPT, open a Work chat (or Dots) and say: Start Switchboard. "
                    "I'll message you here when I'm ready.")
        if self.agent:
            return ("⏳ Almost there: go back to Claude and say: done. "   # Claude Code or Duet: one sign-in for both
                    "I'll message you here when I'm ready.")
        return ("⏳ I'm not set up yet. Connect me to Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse first (the Switchboard manager bot has the steps); "
                "I'll message you here when I'm ready.")

    def _not_ready_reply(self, u):
        """Before the agent is set up, nothing would answer: say so in DMs instead of taking the message. Someone the bot
        won't answer is told what they're told after the setup: that it's private."""
        m = self._private_dm(u)
        if not m: return
        chat = str(m["chat"]["id"])
        if not self._answers(chat):
            with self.update_lock: self.R.handler.answer_stranger(m)
            return
        theirs = chat == str(self.owner() or self.creator_fn() or "")
        where = self.in_its_app(m.get("text") or "") if theirs else None
        with self.gen_lock:   # webhooks run in parallel: check and note in one step
            told = self.noted.get(chat)
            if told and not where and (not theirs or time.time() - told < SETUP_EVERY): return   # someone the owner let in is told once
            self.noted[chat] = time.time()
        text = where or (self.still_setting_up() if told else self._not_ready_text(theirs))
        self.waiting.add(m["chat"]["id"])
        button = self.R.handler.support_button() if theirs else None
        r = self.R.messenger.call("sendMessage", chat_id=m["chat"]["id"], text=text, **({"reply_markup": button} if button else {}))
        self.log(f"not-ready reply sent ({self.agent or 'no agent'}): {r.get('ok')}")
        if not told and not where: self._setup_told(chat, r)
        if theirs: self._note_sent(chat, r, text)

    def _note_sent(self, chat, r, text):
        message = (r.get("result") or {}).get("message_id") if isinstance(r, dict) else None
        if message: self.note_sent(self, str(chat), message, text)

    def _held_reply(self, u):
        """The owner opened the bot's chat: an alert that couldn't reach them before (held_alert) is told now."""
        m = self._private_dm(u)
        if not m or str(m["chat"]["id"]) != self.owner(): return
        said = (m.get("text") or "").startswith("/start") and self.away_note()   # the /start reply says it itself (AWAY_NOTE)
        text = self.held_alert()
        if not text or said: return
        self.away_due(self.owner())   # counts as this chat's note
        told = self.tell_owner(text)
        if not told: return
        with self.R.state.editing(self.R.state.ROUTER) as r: self._alert_there(r, told)
        self.log("the owner opened the bot: told what they couldn't be told before")

    def _app_reply(self, u):
        """The owner sent the bot the words that a note gave them for their agent: say where to send them, every time.
        Returns the chat, None for any other message."""
        m = self._private_dm(u); chat = str(m["chat"]["id"]) if m else None
        if not m or chat != str(self.owner()): return None
        text = self.in_its_app(m.get("text") or "")
        if not text: return None
        self.away_told[chat] = time.time()   # counts as this chat's note
        if self.starting() or self.reconnecting(): self.waiting.add(m["chat"]["id"])   # told "I'm ready" once it is
        if not self.tell_owner(text): return None
        self.log("the owner wrote the agent's words to the bot: told where to send them"); return chat

    def _away_reply(self, u):
        """A DM while the agent isn't getting its messages (away_note): say so instead of "typing"."""
        m = self._private_dm(u); chat = str(m["chat"]["id"]) if m else None; note = self.away_note(chat) if m else None
        if not note: return
        if self.grok.away_note() and self.reconnecting(): return   # its setup is under way: _reconnecting_note says so
        if not self._answers(chat): return
        if self.grok.kept.tell_after(chat, lambda: self._say_away(chat)): return   # its routine may take this very message
        self._say_away(chat, note)

    def _say_away(self, chat, note=None):
        note = note or self.away_note(chat)
        if not note or not self.away_due(chat): return
        if self.starting(): self.waiting.add(int(chat))   # told "I'm ready" once its messages reach the agent
        self.R.messenger.call("sendMessage", chat_id=chat, link_preview_options=json.dumps({"is_disabled": True}), **api.with_code(note)); self.log("the agent isn't getting messages: said so in a DM")

    def webhook(self, headers, body):
        if not secrets.compare_digest(headers.get("X-Telegram-Bot-Api-Secret-Token", ""), self.webhook_secret): return 403
        try: u = json.loads(body)
        except ValueError: return 400
        return self._take_once(u)

    def _take_once(self, u):
        """take_update, for an update that Telegram may send again: when a call ends before our answer (a restart, a slow message),
        Telegram can't know that it was handled. One that comes while it's still being handled waits for how that ends."""
        n = u.get("update_id")
        if n is None: return self.take_update(u)
        with self._taking_now:
            while n in self._taking: self._taking_now.wait()
            if self._handled is None:
                try: self._handled = self.R.state.read_json(self.R.state.HANDLED, [])
                except self.R.state.StateError: self._handled = []   # it starts again
            if any(i == n and time.time() - at < HANDLED_S for i, at in self._handled):
                self.log(f"update {n} came again: handled already"); return 200
            self._taking.add(n)
        code = 500
        try: code = self.take_update(u); return code
        finally:
            with self._taking_now:
                self._taking.discard(n); self._taking_now.notify_all()
                if code == 200: self._note_handled(n)

    def _note_handled(self, n):
        now = int(time.time())
        self._handled = [x for x in self._handled if now - x[1] < HANDLED_S][1 - HANDLED_MAX:] + [[n, now]]
        try: self.R.state.write_json(self.R.state.HANDLED, self._handled)
        except OSError as e: self.log("handled updates not saved:", type(e).__name__)   # this server still knows

    def take_update(self, u):
        """One update, however it got here (the webhook, poll.py). Returns the webhook's HTTP status: a 500 says it couldn't
        be delivered to the agent, so it has to come again."""
        self.came_at = time.time(); reports.inbound(self.id, "telegram", u)
        try: self.log(update_line(u, self.ready()))
        except Exception: pass   # a log line must never cost an update
        if not self._claimed(u): return 200
        try: self._first_steps(u)
        except Exception: pass
        if not self.ready():
            try: self._not_ready_reply(u)
            except Exception: self.log("not-ready reply failed:", traceback.format_exc(limit=2))
            return 200
        try: self._held_reply(u)
        except Exception: self.log("held alert failed:", traceback.format_exc(limit=2))
        pointed = None
        try: pointed = self._app_reply(u)   # the message is still taken, as below
        except Exception: self.log("where-to-say note failed:", traceback.format_exc(limit=2))
        if not pointed and not ((u.get("message") or {}).get("text") or "").startswith("/"):
            try: self._away_reply(u)   # the message is still taken, for when the agent gets its messages
            except Exception: self.log("waker note failed:", traceback.format_exc(limit=2))
        if self.reconnecting() and not pointed:
            try: self._reconnecting_note(u)
            except Exception: self.log("reconnecting note failed:", traceback.format_exc(limit=2))
        self.rs.note_more(u)   # an album's next photo, while the one before it may still be downloading
        try:
            with self.update_lock:
                self.R.handler.migrations_first([u])
                self.R.handler.handle(u)
            if pointed: self.R.messenger.clear_activity(pointed)   # nobody is on it, so nothing shows "typing"
        except self.R.events.DeliveryError as e:
            self.log("event delivery failed, Telegram will retry:", e); return 500
        except Exception:
            self.log("update failed:", traceback.format_exc(limit=3))
        return 200

    def _claimed(self, u):
        """False while a bot with a claim_code waits for its owner: it takes nothing then and answers nobody. The owner is who
        sends it /start claim_<code> in a DM, as the claim link does (t.me/<bot>?start=claim_<code>), and only the first one."""
        if not self.claim_code or self.owner() or "my_chat_member" in u: return True   # a group that adds the bot: it leaves
        m = self._private_dm(u) or {}
        if not secrets.compare_digest(str(m.get("text")).encode(errors="replace"), f"/start claim_{self.claim_code}".encode()): return False
        with self.update_lock: self.R.handler.make_owner(m["from"]["id"])
        self.log("claimed: the bot has its owner")
        return True

    def owner_chats(self):
        """[(session key, title)] of the owner's own chats: their DM with the bot (known from the bot's creator before
        they ever write)."""
        uid = self.owner() or self.creator_fn()
        return [(str(uid), "Owner")] if uid else []

    def group_away(self, uid, name, title):
        """Somebody addressed the bot in a group: remind its owner in their own chat when that's due (group_away_due). One outage
        stays one message there: the reminder takes the place of the note before it (alert_msg)."""
        if not self.group_away_due(): return
        st = self.R.state; owner = st.owner_chat(); before = self.R.router.config_().get("alert_msg")
        told = self.tell_owner_instead(DUET_GROUP_NOTE.format(who="You" if str(uid) == str(owner) else name or "Someone", title=title), before)
        self.log("a group wrote while the agent isn't getting messages:", "told the owner" if told else "the owner couldn't be told")
        if told.way == "bot":
            with st.editing(st.ROUTER) as w: self._alert_there(w, told)
            self.keep_state()

    def tell_owner(self, text, other=None, markdown=False, **extra):
        owner = self.owner() or self.creator_fn()
        return self.R.handler.tell_owner(str(owner), text, other, markdown, **extra) if owner else Told()

    def tell_owner_instead(self, text, before, **more):
        owner = self.owner() or self.creator_fn()
        return self.R.handler.tell_owner_instead(str(owner), text, before, **more) if owner else Told()

    def change_told(self, message, text):
        try: self.R.messenger.call("editMessageText", chat_id=self.R.state.owner_chat(), message_id=message, **api.with_code(text))
        except Exception as e: self.log("a notice to the owner didn't change:", self.describe(e))   # they deleted it, say

    def retell_owner(self, text, note=None, anew=False, over=False):
        owner = self.owner() or self.creator_fn()
        return self.R.handler.retell_owner(str(owner), text, note, anew, over) if owner else note
