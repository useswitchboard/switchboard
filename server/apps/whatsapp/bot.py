"""A WhatsApp tenant: one WhatsApp agent in the shared Switchboard Cloud process. One agent is one bot, like a
Telegram bot: each is answered by its own agent session.

What every app's bot shares is server/bot.py; this is its WhatsApp side, with a relay that speaks WhatsApp (R.messenger is whatsapp/api.py, here), so the tools and the
bot's session don't change. What differs:
* No webhook: WhatsApp has none. Each agent key gets a poll thread here (whatsapp/handler.py loop).
* The keys are stored, sealed with server/storage/keybox.py, in <state dir>/wa_keys.sealed.json: WhatsApp has no way to fetch an
  agent's key again (Telegram's getManagedBotToken). Snapshots in Postgres only ever hold the sealed boxes.
* Notices (not set up yet, ready, router down) go in the agent chat itself: there's no manager bot.
* A deleted agent can't be told apart from a revoked key: WhatsApp just rejects the key. A rejected key that isn't
  replaced on the onboarding page within FORGET_AFTER_S is dropped (drop_rejected), and a tenant left with no key is
  forgotten with all its data on the hosted service, as a Telegram bot is when its owner deletes it.
* No bot name, picture, commands or privacy mode to set: WhatsApp has no API for them.
Its id is "wa<agent id>". It holds that agent's key (briefly two, while a new key replaces an old one).
"""
import json, os, re, threading, time, traceback

from server.storage import keybox
from server.apps.replies import Told
from server.bot import DUET_WAKER_NOTE, READY_FILE, SETUP_EVERY, Bot, connect_steps, load_relay

KEYS_FILE = "wa_keys.sealed.json"
CODE = re.compile(r"\d{4} ?\d{4}")
CONFLICT_RETRY_S = int(os.environ.get("CLOUD_WA_CONFLICT_RETRY", "60"))
FORGET_AFTER_S = int(os.environ.get("CLOUD_WA_FORGET_AFTER", str(24 * 3600)))   # a rejected key's grace to be replaced
CONFIRM_S = 600   # how long a sign-in code waits for the owner's "yes"


def load_keys(state_dir):
    """The agent keys stored for a tenant ([] when none, or when they can't be opened with this server's secret)."""
    try: boxes = json.load(open(os.path.join(state_dir, KEYS_FILE))).get("keys") or []
    except (OSError, ValueError): return []
    return [k for k in (keybox.open_(b) for b in boxes) if k]


class WhatsAppBot(Bot):
    APP = messenger = "whatsapp"

    def __init__(self, tid, keys, state_dir, log, since=None):
        self._initial = list(keys)
        super().__init__(tid, state_dir, log)
        self.Wa, self.H = self.R.messenger, self.R.handler
        self.H.INTERCEPT = self._intercept
        self.H.AGENT = lambda: self.own_name() or self.agent   # named in the /start reply
        self.H.AWAY_NOTE = self.away_note   # Claude Duet without its waker, Dots before it subscribed: /start says so, and nothing shows "typing"
        self.H.SUPPORT = self.support_link
        self.H.STILL_OPEN = self.still_open   # a reply answers every message the agent was handed: typing stops
        self.H.COMING_IN = self.update_lock
        self.on_code = None      # set by the app: (tenant, agent, user, code) -> agent name if a sign-in took it, else None
        self.on_code_check = None   # set by the app: (tenant, code) -> (agent name, app host) of that sign-in, else None
        self.on_unlink = None    # set by the app: (sender) -> what /unlink says, or None when the number isn't linked
        self.on_owner = None     # set by the app: (tenant, sender) once the first message names the agent's owner
        self.on_first_dm = None  # set by the app: (tenant) at the owner's first message once it's set up
        self._confirm = {}       # agent -> (code, when): a sign-in code it got, waiting for the owner's "yes"
        self.public = ""
        self.connect_note = ""   # the start sets one where "go back to your agent" isn't the way to finish the setup
        self.loops = {}          # key id -> thread
        self.problems = {}       # key id -> what's wrong with it (rejected, another poller)
        self._save_keys()
        for k in keys: self._prime(k, since)

    def _load_relay(self, state_dir):
        return load_relay(self.id, "", state_dir, whatsapp_keys=self._initial)

    # ------------------------------------------------------------ keys
    @property
    def keys(self):
        return self.R.config.WA_KEYS   # the list api.py and handler.py read: changed in place

    def _save_keys(self):
        p = os.path.join(self.dir, KEYS_FILE); tmp = p + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f: json.dump({"keys": [keybox.seal(k) for k in self.keys]}, f)
        os.replace(tmp, p)

    def _prime(self, key, since):
        """A new key answers only messages sent from `since` on (the moment it was pasted)."""
        kid = self.Wa.key_id(key)
        if since and not self.H.key_state(kid).get("since"): self.H.set_key_state(kid, since=int(since))

    def add_key(self, key, since=None, replaces=None):
        """Attach an agent's key (a new agent, or a new key for one: `replaces` is the agent whose old key goes)."""
        if replaces:
            for k in list(self.keys):
                if self._agent_of(k) == str(replaces):
                    self.keys.remove(k)
        if key not in self.keys: self.keys.append(key)
        self._prime(key, since)
        self._save_keys()
        if not self.stopped and self.public: self._start_loop(key)

    def drop_rejected(self, now=None):
        """Drop the keys WhatsApp has rejected for longer than FORGET_AFTER_S. Returns the agents they belonged to.
        The tenant is then forgotten by the app if it has no key left."""
        now = now or time.time()
        at = lambda k: self.H.key_state(self.Wa.key_id(k)).get("rejected_at")
        gone = [k for k in self.keys if at(k) and now - at(k) >= FORGET_AFTER_S]
        if not gone: return []
        agents = [a for a in (self._agent_of(k) for k in gone) if a]
        for k in gone:
            self.keys.remove(k)
            self.H.set_key_state(self.Wa.key_id(k), rejected_at=None)
        self._save_keys()
        self.log(f"dropped {len(gone)} WhatsApp key(s) rejected for over {FORGET_AFTER_S // 3600} h")
        return agents

    def _agent_of(self, key):
        return self.H.key_state(self.Wa.key_id(key)).get("agent")

    def session_title(self):
        """WhatsApp has no @handle: "WhatsApp <the agents' names>"."""
        return "WhatsApp " + (", ".join(n for n in self.agents().values() if n) or self.id)

    def agents(self):
        """{agent id: name} of the agents whose keys this tenant holds and that have written at least once."""
        out = {}
        for k in self.keys:
            a = self._agent_of(k)
            if a: out[a] = self.Wa.agent_info(a).get("name") or ""
        return out

    # ------------------------------------------------------------ startup
    def start(self, public):
        self.public = public
        os.makedirs(self.R.config.TYP, exist_ok=True)
        threading.Thread(target=self.Wa.typing_loop, daemon=True).start()
        threading.Thread(target=self._watchdog_loop, daemon=True).start()
        self.grok.start()
        self.muse.start()
        for k in list(self.keys): self._start_loop(k)
        self.username = next(iter(self.agents().values()), None) or None
        self.log(f"started: {len(self.keys)} WhatsApp agent key(s)")

    def _start_loop(self, key):
        kid = self.Wa.key_id(key)
        if kid in self.loops and self.loops[kid].is_alive(): return
        th = threading.Thread(target=self._run_loop, args=(key,), daemon=True); self.loops[kid] = th; th.start()

    def _run_loop(self, key):
        kid = self.Wa.key_id(key)
        n = lambda: self.keys.index(key) + 1 if key in self.keys else 0
        while not self.stopped and key in self.keys:
            try: why = self.H.loop(key, n(), lambda text: self._status(kid, text), stop=lambda: self.stopped or key not in self.keys,
                                   accepted=lambda: self._accepted(kid))
            except Exception:
                self.log("poll loop failed:", traceback.format_exc(limit=2)); why = "error"
            if why == "invalid":   # rotated, revoked or its agent deleted: a new key may come from the onboarding page
                if not self.H.key_state(kid).get("rejected_at"):
                    self.H.set_key_state(kid, rejected_at=int(time.time()))
                    self.keep_state()   # the grace period must outlive a restart
                return
            if why in ("conflict", "error"): time.sleep(CONFLICT_RETRY_S)   # e.g. a deploy's old server, still polling
        self.loops.pop(kid, None)

    def _accepted(self, kid):
        """WhatsApp took the key again (after a restart: its rejection was a passing one), so it is no longer counted
        down to being dropped."""
        if self.H.key_state(kid).get("rejected_at"):
            self.H.set_key_state(kid, rejected_at=None)
            self.keep_state()
            self.log("a WhatsApp key rejected before is accepted again: kept")

    def _status(self, kid, text):
        self.log("whatsapp:", text)
        if "rejected" in text or "another poller" in text: self.problems[kid] = text
        else: self.problems.pop(kid, None)

    def stop(self):
        self.stopped = True

    def webhook(self, headers, body):
        return 404

    def _sender(self, d, dm):
        return self.owner()   # a chat's id here is the agent's, and only its owner can write to it

    # ------------------------------------------------------------ the agent this tenant answers to
    def set_agent(self, agent):
        """Only the platform: WhatsApp has no API for the agent's name or picture (the user sets them in WhatsApp)."""
        from server.bot import AGENT_PLATFORM
        plat = AGENT_PLATFORM.get(agent)
        if not plat: return
        self.agent = agent
        self.R.identity.platform = lambda: plat
        self.log("agent set:", agent)

    # ------------------------------------------------------------ messages before the relay sees them
    def _intercept(self, agent, msg, name):
        text = ((msg.get("text") or {}).get("body") or "").strip() if msg.get("type") == "text" else ""
        if self.on_code and CODE.fullmatch(text):   # a sign-in code: say which app it signs in, and wait for "yes"
            code = text.replace(" ", "")
            found = self.on_code_check(self, code) if self.on_code_check else None
            if found:
                got, host = found
                self._confirm[agent] = (code, time.time())
                self.H.say(agent, f"This code connects {got} at {host} to this agent, with full control of it.\n\n"
                                  f"Reply yes to connect it, only if you just started this sign-in yourself.")
                return True
        if agent in self._confirm and text.lower() in ("yes", "y"):
            code, at = self._confirm.pop(agent)
            got = self.on_code(self, agent, msg["from"], code) if time.time() - at < CONFIRM_S else None
            if got:
                self.H.say(agent, f"✅ {got} is connected to this agent. Go back to {got} to finish the setup.")
                return True
        a = self.R.access.load()
        if not a.get("owner"):   # the first message: its sender created the agent (only they can write to it)
            a.update(allowFrom=[msg["from"]], owner=msg["from"], owner_chat=agent, dmPolicy="allowlist")
            a.setdefault("pending", {}); self.R.access.save(a)
            self.keep_state()   # the owner must outlive a crash: it's who the agent answers
            if self.on_owner: self.on_owner(self, msg["from"])
        if self.on_unlink and text.lower().split()[:1] == ["/unlink"]:   # answered even before an agent is connected
            self.H.say(agent, self.on_unlink(msg["from"]) or "This number isn't linked to another Switchboard account."); return True
        if self.ready():
            self._first_dm()
            where = self.in_its_app(text)   # the words a note gave them for their agent
            note = where or (None if text.startswith("/") else self.away_note())
            if where: self.away_told[agent] = time.time()   # said every time, and it counts as this chat's note
            if note and (where or not self.grok.kept.tell_after(agent, lambda: self.away_due(agent) and self.H.say(agent, note)) and self.away_due(agent)):
                if self.starting(): self.waiting.add(agent)   # told "I'm ready" once its messages reach the agent
                self.H.say(agent, note)   # the message is still taken, for when the agent gets its messages
            return False
        self.waiting.add(agent)
        told = self.noted.get(agent, 0)
        where = self.in_its_app(text)
        if where or time.time() - told >= SETUP_EVERY:
            self.noted[agent] = time.time()
            self.H.say(agent, where or self.still_setting_up() if told else self._not_ready_text())
        return True

    def _first_dm(self):
        """The owner's first message once it's set up, told to the app once (as TelegramBot._first_steps). became_ready
        says it's still to come (0): a bot set up before that was noted has long had its first message."""
        st = self.R.state
        if st.read_json(READY_FILE, {}).get("first_dm") != 0: return
        with st.editing(READY_FILE) as r: r["first_dm"] = int(time.time())
        if self.on_first_dm: self.on_first_dm(self)

    def _not_ready_text(self):
        if self.connect_note: return self.connect_note
        if self.agent == "Grok Bot":
            return "⏳ Connecting Grok Bot to me. I'll message you here when I'm ready."
        if self.agent:
            return f"⏳ Connecting {self.agent} to me. Go back to {self.agent} to follow the setup. I'll message you here when I'm ready."
        return ("✅ This agent is connected to Switchboard. Now connect it to your AI.\n\n"
                f"{connect_steps(self.public, 'whatsapp')}\n\nI'll message you here when I'm ready.")

    def owner_chats(self):
        """Each agent is one of the owner's chats."""
        return [(a, name or "WhatsApp") for a, name in self.agents().items()]

    def waker_note(self):
        for chat in set(self.waiting) or ({self.R.state.owner_chat()} - {""}):
            try: self.H.say(chat, DUET_WAKER_NOTE); self.waiting.add(chat); self.away_due(chat)
            except Exception: self.log("waker note failed:", traceback.format_exc(limit=2))

    def became_ready(self):
        st = self.R.state
        with st.editing(READY_FILE) as r:
            if r.get("notified"): return
            r["notified"] = int(time.time()); r.setdefault("first_dm", 0)
        self.log("agent set up: ready"); told = set()
        self.outage.next_is_new()
        chats = set(self.waiting) or ({st.owner_chat()} - {""})
        for chat in chats:
            try: self.H.say(chat, f"🟢 I'm ready. {self.H.AGENT() or 'Your agent'} is listening: say hi!"); told.add(chat)
            except Exception: self.log("ready notice failed:", traceback.format_exc(limit=2))
        self.waiting.clear()
        if self.on_ready:
            try: self.on_ready(self, told)
            except Exception: self.log("on_ready failed:", traceback.format_exc(limit=2))

    def tell_owner(self, text, other=None, markdown=False, buttons=None, **extra):
        """In the agent's chat. There's no other way here, and none is needed: its owner is who wrote to it first."""
        chat = self.R.state.owner_chat()
        if not chat: return Told()
        try: self.H.say(chat, text); return Told("bot")
        except Exception as e: self.log("owner message failed:", type(e).__name__, str(e)[:200]); return Told(error=e)

    def retell_owner(self, text, note=None, anew=False, over=False):
        """WhatsApp's agents can't change a message, so a note is said again: at once when it answers one (anew), else once a day."""
        if over or not anew and time.time() - (note or {}).get("at", 0) < 86400: return note
        self.tell_owner(text); return {"at": int(time.time())}
