"""Muse on Switchboard Cloud: the same bot, answered by the bot's Muse chat, which its hook workers wake.

The cloud holds the bot (server/bot.py, and each app's side: server/apps/telegram/bot.py, server/apps/whatsapp/bot.py). Each tenant's event sink is
server/agents/muse/sink.py (R.muse_sink), which writes each event to its chat's lane (server/agents/muse/spool.py,
kept in the tenant's state dir). A Muse hook (bash, every 5 s) wakes a worker that runs `SB queue` (take, then a
request file per chat on the Muse) and wakes the bot's Muse chat with its summary; that chat answers with `SB send`; cli.py's take, /status, /new and /stop come from those modules.

How a Muse reaches the cloud:
* A Muse can't be woken from outside, and its hooks get no credentials. So each hook asks a bell URL,
  GET /muse-bell/<bell>/<lane>, which says only whether to wake (`wake|silent <TAB> reason <TAB> {"waiting": n}`):
  the cloud decides. The bell id is random and reveals nothing but those counts.
* Everything else goes through POST /muse/<command> with an OAuth token. Muse's connections do OAuth with dynamic
  registration, so a Muse connection (custom.switchboard-cloud, or custom.switchboard-cloud-<host> off the hosted server) signs in with Telegram like Claude's connector; its
  tokens are marked "muse". The Muse's processes only see a surrogate in the Authorization header;
  Muse's gateway swaps the token in (and refreshes it). The Muse's `SB` is server/agents/muse/sb.py,
  which the cloud serves at /muse/sb (the Muse saves it as ~/switchboard-cloud/sb).
* Files travel in the request and response bodies (base64), as the Muse and the cloud share no disk.

The Muse chat that answers is the owner's own Muse, with its memory: the cloud keeps no conversation for it. `SB queue`
says so ("own_memory" in its request). A bot whose take doesn't say it is an older setup, where the hook's worker
answers and remembers nothing, so the cloud still keeps and sends each chat's recent history for that bot.

When a Muse goes quiet while someone waits, or nears its usage limit, quiet.py notices and tells the start (Bot.on_silent, on_usage).

A bot set up before its keep-awake job waited (JOB) changes that job by itself, with a message it answers, or its owner is told to run
setup again (ARCHITECTURE.md, "Bots from before the job waited").

State, in the tenant's state dir (saved with the rest of it): muse.json = {"bell", "on", "hooks_at", "own_memory", "job", "job_failed", "job_asks", "job_asked_at", and quiet.py's};
the spool under muse/.
"""
import hashlib, json, os, re, secrets, shutil, tempfile, threading, time

from server import bigfiles, reports
from server.connector import guides, prompts
from server.agents.muse import cli, quiet, sink, spool
from server.outage import WRITES

MUSE_FILE = "muse.json"
NO_NEW = "There's no /new here: your Muse keeps its own memory. To stop what I'm doing, send /stop."
STILL_WAITING = 300   # wake again when events have waited this long since the last wake
HOLD = 15             # the bell waits this long for an event before it says silent (the hook's curl gives up at 20 s)
HELD_RETRY = 60       # a wake answered after a wait may reach nobody (the computer went down meanwhile): sooner again
MAX_UPLOAD = 20 * 1024 * 1024
JOB = 2               # which keep-awake job setup adds (prompts/keep_awake_job.md). 1, and bots from before this was noted: every 5 minutes, which Muse
                      # stopped saving on 29 December 2026. 2: every 15 minutes, and it waits 14
JOB_ASKS = 4          # so many messages ask a Muse chat with the old job to change it. The first may go out with an SB from before the line
                      # that says so, and a Muse chat that did the step once doesn't do it again
JOB_ASK_EVERY = 600   # a message counts as one more of them only so long after the last that counted: a busy chat brings four within
                      # minutes, before its Muse chat got to the step, which comes after the reply
# Commands whose change a restart must not lose (setup done, a chat dropped, the bot's name and picture): kept (Bot.keep_state)
# before they return, like the routing tools (server/bot.py SAVE_NOW). The rest keep the throttled save.
SAVE_NOW = {"hooks", "forget", "identity", "job"}
# every command _command has: a report of one that failed names it (server/app.py muse_call)
COMMANDS = {"take", "refresh", "hooks", "status", "job", "forget", "send", "progress", "skip", "claim", "react", "edit", "group-desc", "fetch-image", "fetch-file",
            "group-photo", "send-file", "identity"}


class WrongCommand(ValueError):
    """A command that SB doesn't have, or one without what it needs: the Muse's mistake."""


class Muse:
    """One tenant's Muse side. Inactive (events stay on the Claude inbox) until a Muse connection signs in."""

    def __init__(self, tenant):
        self.t, self.R = tenant, tenant.R
        # this bot's spool (in its state dir), sink and `SB take`: R.spool, R.muse_sink, R.muse_cli
        self.S = self.R.add("spool", spool)
        self.P = self.R.add("muse_sink", sink)
        self.C = self.R.add("muse_cli", cli)
        self.woke = {}   # lane -> (newest event file it woke for, when, how long until it wakes for it again)
        self.came = threading.Condition()   # an event was spooled: a bell that is waiting looks again
        st = self._state(); self.on, self.bell = bool(st.get("on")), st.get("bell")   # read on every hook poll: kept here
        self.own_memory = bool(st.get("own_memory"))   # its Muse chat answers: no history is kept
        self.quiet = quiet.Quiet(self)
        self.R.handler.NO_NEW = lambda: NO_NEW if self.active() and self.own_memory else None   # its memory isn't ours to clear

    # ------------------------------------------------------------ state
    def _state(self):
        return self.R.state.read_json(MUSE_FILE, {}) or {}

    def active(self):
        return self.on

    def ready(self):
        """The Muse finished its setup: it asked for its hooks (SB hooks), so a hook will pick up what comes in."""
        return self.on and bool(self._state().get("hooks_at"))

    def start(self):
        """At boot: a tenant a Muse answers gets its events spooled again, all in its one lane."""
        if not self.active(): return
        moved = self.S.merge_old_lanes()
        if moved: self.t.log(f"muse: {moved} waiting events moved to the bot's one lane")
        self.S.drop_taken()
        if self.own_memory: self.S.forget_all_history()   # an older server ran in between (a rollback) and kept some
        self.R.events.set_emit(self.deliver)

    def set_own_memory(self, own):
        """Who answers this bot, as its take says: its Muse chat (own), or an older setup's worker. When its Muse chat
        takes over, the history kept for the worker is deleted, here and in the saved copy."""
        if own == self.own_memory: return
        with self.R.state.editing(MUSE_FILE) as m: m["own_memory"] = own
        self.own_memory = own
        if own: self.S.forget_all_history()
        self.t.log("muse: its Muse chat answers, no history kept" if own else "muse: an older setup's worker answers, history kept")
        self.t.keep_state()

    def activate(self):
        with self.R.state.editing(MUSE_FILE) as m:
            m["on"] = True
            m.setdefault("bell", secrets.token_urlsafe(24))
            self.on, self.bell = True, m["bell"]
        self.R.events.set_emit(self.deliver)
        self.t.log("muse: on")
        self.t.keep_state()

    def deliver(self, d, u):
        r = self.P.deliver(d, u)
        if not r: self.quiet.came(d)
        with self.came: self.came.notify_all()
        return r

    # ------------------------------------------------------------ the hooks' bell
    def wait_ring(self, lane, hung_up=lambda: False):
        """ring(), but with nothing new it waits up to HOLD seconds for an event, so the hook hears of one at once
        instead of at its next poll. None when the hook hung up meanwhile: no wake is spent on it, so the next hook
        hears of the event at once."""
        t0 = time.time(); end = t0 + HOLD; held = False
        with self.came:   # taken before looking: an event that comes in between is not missed
            while True:
                if hung_up(): self.t.log(f"muse: a hook hung up after {time.time() - t0:.0f}s of waiting"); return None
                r = self.ring(lane, held=held); left = end - time.time()
                if r[0] == "wake" or lane not in self.S.LANES or left <= 0: return r
                self.came.wait(min(left, 1)); held = True   # 1 s: the lane's worker finishing is not notified

    def ring(self, lane, dry=False, held=False):
        S = self.S
        if lane not in S.LANES: return "silent", "no such lane", {}
        files = [n for n, _ in S.pending(lane)]
        if not files: return "silent", "nothing new", {"waiting": 0}
        newest, n, now = files[-1], len(files), time.time()
        try: busy = now - os.path.getmtime(S.base("busy", lane))
        except OSError: busy = None
        data = {"lane": lane, "waiting": n}
        if busy is not None and busy < S.BUSY_TTL: return "silent", "worker busy", {"waiting": n}
        last, at, again = self.woke.get(lane, (None, 0, STILL_WAITING))
        if newest != last: why = "telegram"
        elif now - at >= again: why = "telegram (still waiting)"
        else: return "silent", "nothing new", {"waiting": n}
        if not dry: self.woke[lane] = (newest, now, HELD_RETRY if held else STILL_WAITING)
        return "wake", why, data

    # ------------------------------------------------------------ SB commands
    def _upload(self, f):
        """A file the Muse sent, now under its own name. It stays outside the state dir (the relay refuses its own state files), in the
        folder that's deleted when the request is over (server/app.py do_POST)."""
        if not f or not os.path.getsize(f["path"]): raise WrongCommand("no file in the request")
        if os.path.getsize(f["path"]) > MAX_UPLOAD: raise ValueError("file larger than 20MB")
        name = re.sub(r"[^\w.\-]", "_", os.path.basename(str(f["name"] or "file")))[:100]
        d = tempfile.mkdtemp(dir=os.path.dirname(f["path"]))
        return shutil.move(f["path"], os.path.join(d, name if name.strip(".") else "file"))

    @staticmethod
    def _download(path):
        return {"file": {"name": os.path.basename(path), "data": bigfiles.InBase64(path)}}

    def command(self, cmd, args, stdin="", upload=None, own_memory=False, rules=None, got=None):
        """One SB command, run here. Returns {"out": text}, or {"file": {...}} for fetch-*, or {"bell", "lanes"}.
        upload: a file that came with it, {"name", "path"} (server/bigfiles.py FromRequest).
        got: with a take, what the last one brought and is saved (cli.py take).
        rules: the id of the texts this Muse has (files), with a take. None: its SB is from before they were kept up to date."""
        if cmd == "status" and len(args or []) == 2 and args[0] == "skip": cmd, args = "skip", args[1:]   # an SB from before "skip" passes this on (cli.py UPDATES_NOTE)
        if cmd == "status" and len(args or []) == 2 and args[0] == "job": cmd, args = "job", args[1:]   # every SB passes on what follows status
        args, reply = self._quoted(cmd, [str(a) for a in args or []])
        if cmd == "take": self.set_own_memory(bool(own_memory))
        out = self._command(cmd, args, stdin, upload, note=own_memory and rules is None, got=got, reply=reply)
        if cmd == "take" and rules is not None: out["rules"] = self.files()["rules"]
        if cmd == "take" and rules is not None and self.asks_for_job():
            out["reread"] = True   # the summary says that HANDLING.md has a new step (sb.py)
            if (out.get("out") or "").strip() != "NOTHING": self._asked_for_job()
        if cmd in WRITES: self.t.outage.next_is_new()
        self.quiet.did(cmd, args)
        if cmd in SAVE_NOW: self.t.keep_state()
        return out

    @staticmethod
    def _quoted(cmd, args):
        """(args without --reply-to, the message id it gave or None). A Muse writes it before the chat or after it. Taken out here, so that
        everything that reads the chat (_command, quiet.did) finds it first."""
        if cmd != "send" or "--reply-to" not in args: return args, None
        i = args.index("--reply-to")
        if i + 1 >= len(args): raise WrongCommand("--reply-to needs a message id")
        if len(args) < 3: raise WrongCommand("send needs a chat")
        return args[:i] + args[i + 2:], args[i + 1]

    def old_job(self):
        """Set up before the job waited, so its hooks may be paused: nothing here can see the job itself."""
        return self.ready() and self._state().get("job") != JOB

    def asks_for_job(self):
        """HANDLING.md asks its Muse chat to change the job: it has the old one, hasn't answered that Muse wouldn't save today's, and
        wasn't asked JOB_ASKS times without an answer."""
        st = self._state(); return bool(st.get("hooks_at")) and st.get("job") != JOB and not st.get("job_failed") and self._job_asks(st) < JOB_ASKS

    @staticmethod
    def _job_asks(st):
        """How many of its messages count as asks. A count without "job_asked_at" is from before they were JOB_ASK_EVERY apart, so it
        may have filled within minutes: it starts again."""
        return st.get("job_asks", 0) if st.get("job_asked_at") else 0

    def _asked_for_job(self):
        """One more message went to its Muse chat with the step. After JOB_ASKS of them, each JOB_ASK_EVERY after the last, without an
        answer the step goes: reading the file again with every message costs its owner usage."""
        now = int(time.time())
        with self.R.state.editing(MUSE_FILE) as m:
            if now - m.get("job_asked_at", 0) < JOB_ASK_EVERY: return
            m["job_asks"] = n = self._job_asks(m) + 1; m["job_asked_at"] = now
        if n < JOB_ASKS: return
        self.t.log(f"muse: asked {n} times to change its keep-awake job, without an answer"); reports.muse_job(self.t.owner(), self.t.id, "ignored", None)

    def files(self):
        """What `SB hooks` writes on the Muse for this bot, and `SB refresh` writes again when "rules", its id, has changed.
        A bot with the old job is asked there, once, to change it: its answer (SB status job …) takes that step out again."""
        slug = re.sub(r"[^a-z0-9_-]", "", str(self.t.username or self.t.id).lower())[:50]
        v = {"BOT": "@" + str(self.t.username or self.t.id), "DIR": f"~/switchboard-cloud/requests/{slug}",
             "SETUP": guides.SETUP_LINK, "KEEP_AWAKE": "\n" + prompts.render("muse/keep_awake_update") if self.asks_for_job() else ""}
        texts = {k: prompts.render("muse/" + k, **v) for k in ("relay", "handling")}
        return {"bell": self.bell, "lane": self.S.LANE, "hook": "switchboard-" + slug, "requests": slug, "prompts": texts,
                "rules": hashlib.sha256(json.dumps(texts, sort_keys=True).encode()).hexdigest()[:16]}

    def _setup_step(self, step):
        """Setup got this far: the start may show it to the owner. It never holds up or fails the command."""
        try: self.t.on_setup(self.t, step)
        except Exception as e: self.t.log(f"muse: couldn't show setup's progress: {type(e).__name__}")

    def _command(self, cmd, args, stdin="", upload=None, note=False, got=None, reply=None):
        C, S, s, R = self.C, self.S, self.t.rs, self.R
        stdin = stdin or ""; n = len(args)
        if cmd == "take" and n <= 1: return {"out": C.take(args[0] if n else None, own_memory=self.own_memory, note=note, got=got)}
        if cmd == "refresh" and n == 0: return self.files()
        if cmd == "hooks":
            with self.R.state.editing(MUSE_FILE) as m:
                old = bool(m.get("hooks_at")) and m.get("job") != JOB
                m["hooks_at"] = int(time.time()); m["job"] = JOB; [m.pop(k, None) for k in ("job_failed", "job_asks", "job_asked_at", "job_open")]   # setup's next step adds today's job
            if old: self.t.log("muse: set up again, with today's keep-awake job"); reports.muse_job(self.t.owner(), self.t.id, "updated", None)
            self.t.outage.next_is_new(); self._setup_step("ready")
            told = bool(self.t.became_ready())   # the bot already told its creator it's ready: no "/start" to ask for
            return dict(self.files(), identity=bool(self._state().get("identity_at")), told=told)
        if cmd == "job" and n == 1 and args[0] in ("ok", "failed"):   # its answer to the one more step in HANDLING.md
            ok = args[0] == "ok"
            with self.R.state.editing(MUSE_FILE) as m:
                if ok: m["job"] = JOB; [m.pop(k, None) for k in ("job_failed", "job_asks", "job_asked_at")]
                elif m.get("job") != JOB: m["job_failed"] = int(time.time())
            self.t.log(f"muse: its keep-awake job {'waits now' if ok else 'could not be changed'}")
            reports.muse_job(self.t.owner(), self.t.id, args[0], None)
            return {"out": "noted"}
        if cmd == "status":
            self._setup_step("started")   # setup's first command for this bot (a worker runs it too, long after)
            return {"out": "BOT " + json.dumps({"username": self.t.username}) + f"\n{len(S.pending(S.LANE))} waiting"}
        if cmd == "forget" and n == 1:
            chat = args[0]; R.state.forget_chat(chat); S.drop_chat(chat); S.forget_history(chat)
            return {"out": f"forgot {chat}"}
        if cmd == "send" and n >= 1:
            r = s.t_send(args[0], stdin, reply_to_message_id=reply)
            if r.startswith("sent"): C.replied(args[0], stdin, self.own_memory)
            return {"out": r}
        if cmd == "progress" and n == 1: return {"out": s.t_progress(args[0], stdin)}
        if cmd == "skip" and n == 1: return {"out": s.t_skip(args[0])}
        if cmd == "claim" and n in (1, 2): return {"out": s.t_claim(args[0], args[1] if n == 2 else None)}
        if cmd == "react" and n == 3: return {"out": s.t_react(*args)}
        if cmd == "edit" and n == 2: return {"out": s.t_edit(args[0], args[1], stdin)}
        if cmd == "group-desc" and n == 1: return {"out": s.t_set_group_description(args[0], stdin.strip())}
        if cmd == "fetch-image" and n == 1: return self._download(R.messenger.fetch_by_id(args[0]))
        if cmd == "fetch-file" and n == 1: return self._download(R.messenger.fetch_by_id(args[0], "file", ".bin"))
        if cmd in ("send-file", "group-photo"):
            path = self._upload(upload)
            if cmd == "group-photo" and n == 1: return {"out": s.t_set_group_photo(args[0], path)}
            if cmd == "send-file" and n in (1, 2):
                caption = args[1] if n == 2 else None
                r = s.t_send_file(args[0], path, caption)
                if r.startswith("sent") and not self.own_memory: C._remember_reply(args[0], f"[file {os.path.basename(path)}] {caption or ''}".strip())
                return {"out": r}
        if cmd == "identity":   # the Muse's own name and picture, for the bot
            if upload and os.path.getsize(upload["path"]):
                if os.path.getsize(upload["path"]) > MAX_UPLOAD: raise ValueError("picture larger than 20MB")
                shutil.copyfile(upload["path"], os.path.join(self.t.dir, "avatar.png"))
            name = stdin.strip().splitlines()[0][:64] if stdin.strip() else ""
            if name:
                with open(os.path.join(self.t.dir, "name.txt"), "w", encoding="utf-8") as out: out.write(name + "\n")
            self.R.identity.setup_identity(self.R.access.load(), force=True)
            with self.R.state.editing(MUSE_FILE) as m: m["identity_at"] = int(time.time())
            self._setup_step("identity")
            return {"out": "identity set"}
        raise WrongCommand(f"unknown command: {cmd} {' '.join(args)}".strip())
