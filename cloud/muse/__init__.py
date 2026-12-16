"""Muse on Switchboard Cloud: the same bot, answered by a Muse's hook workers.

The cloud holds the bot (cloud/bot.py, and each app's side: cloud/telegram/bot.py, cloud/whatsapp/bot.py). Each tenant gets its own copy of
cloud/muse/sink.py as its event sink, which writes each event to its chat's lane (cloud/muse/spool.py,
kept in the tenant's state dir). Muse hooks (bash, every 5 s) wake a worker that runs `SB take` and answers with
`SB send`; cli.py's take, the per-chat HISTORY, /status, /new and /stop come from those modules.

How a Muse reaches the cloud:
* A Muse can't be woken from outside, and its hooks get no credentials. So each hook asks a bell URL,
  GET /muse-bell/<bell>/<lane>, which says only whether to wake (`wake|silent <TAB> reason <TAB> {"waiting": n}`):
  the cloud decides. The bell id is random and reveals nothing but those counts.
* Everything else goes through POST /muse/<command> with an OAuth token. Muse's connections do OAuth with dynamic
  registration, so a Muse connection (custom.switchboard-cloud) signs in with Telegram like Claude's connector; its
  tokens are marked "muse" (cloud/oauth.py). The Muse's processes only see a surrogate in the Authorization header;
  Muse's gateway swaps the token in (and refreshes it). The Muse's `SB` is cloud/muse/sb.py,
  which the cloud serves at /muse/sb (the Muse saves it as ~/switchboard-cloud/sb).
* Files travel in the request and response bodies (base64), as the Muse and the cloud share no disk.

State, in the tenant's state dir (saved with the rest of it): muse.json = {"bell", "on", "hooks_at"}; the spool under muse/.
"""
import base64, importlib.util, json, os, re, secrets, shutil, sys, tempfile, time

from cloud import persist

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUN = os.path.dirname(os.path.abspath(__file__))   # sink.py, spool.py, cli.py
MUSE_FILE = "muse.json"
STILL_WAITING = 300   # wake again when events have waited this long since the last wake
MAX_UPLOAD = 20 * 1024 * 1024
# Commands whose change a restart must not lose (setup done, a chat dropped, the bot's name and picture): saved to the
# database before they return, like the routing tools (cloud/bot.py SAVE_NOW). The rest keep the throttled save.
SAVE_NOW = {"hooks", "forget", "identity"}


def _load(name, path, loader, alias, modules=None):
    spec = importlib.util.spec_from_file_location(name, path, loader=loader(name, path, alias, modules))
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


class Muse:
    """One tenant's Muse side. Inactive (events stay on the Claude inbox) until a Muse connection signs in."""

    def __init__(self, tenant, loader, import_lock):
        self.t, self.R = tenant, tenant.R
        alias = f"relay_t{tenant.id}"
        sname = f"sb_musespool_t{tenant.id}"
        with import_lock:   # loading a copy must leave the process's environment and sys.path as they were
            saved = dict(os.environ); path = list(sys.path)
            try:
                S = _load(sname, os.path.join(RUN, "spool.py"), loader, alias)
                S.state_dir = lambda d=tenant.dir: d
                self.P = _load(f"sb_musesink_t{tenant.id}", os.path.join(RUN, "sink.py"), loader, alias, {"spool": sname})
                self.C = _load(f"sb_musecli_t{tenant.id}", os.path.join(RUN, "cli.py"), loader, alias, {"spool": sname})
            finally:
                os.environ.clear(); os.environ.update(saved); sys.path[:] = path
        self.S = S
        self.woke = {}   # lane -> (newest event file it woke for, when)
        st = self._state(); self.on, self.bell = bool(st.get("on")), st.get("bell")   # read on every hook poll: kept here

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
        self.R.events.set_emit(self.P.deliver)

    def activate(self):
        with self.R.state.editing(MUSE_FILE) as m:
            m["on"] = True
            m.setdefault("bell", secrets.token_urlsafe(24))
            self.on, self.bell = True, m["bell"]
        self.R.events.set_emit(self.P.deliver)
        self.t.log("muse: on")
        persist.save_now(f"bot:{self.t.id}")

    # ------------------------------------------------------------ the hooks' bell
    def ring(self, lane, dry=False):
        S = self.S
        if lane not in S.LANES: return "silent", "no such lane", {}
        files = [n for n, _ in S.pending(lane)]
        if not files: return "silent", "nothing new", {"waiting": 0}
        newest, n, now = files[-1], len(files), time.time()
        try: busy = now - os.path.getmtime(S.base("busy", lane))
        except OSError: busy = None
        data = {"lane": lane, "waiting": n}
        if busy is not None and busy < S.BUSY_TTL: return "silent", "worker busy", {"waiting": n}
        last, at = self.woke.get(lane, (None, 0))
        if newest != last: why = "telegram"
        elif now - at >= STILL_WAITING: why = "telegram (still waiting)"
        else: return "silent", "nothing new", {"waiting": n}
        if not dry: self.woke[lane] = (newest, now)
        return "wake", why, data

    # ------------------------------------------------------------ SB commands
    def _upload(self, f):
        """A file the Muse sent, written outside the state dir (the relay refuses its own state files)."""
        if not isinstance(f, dict) or not f.get("data"): raise ValueError("no file in the request")
        data = base64.b64decode(f["data"])
        if len(data) > MAX_UPLOAD: raise ValueError("file larger than 20MB")
        name = re.sub(r"[^\w.\-]", "_", os.path.basename(str(f.get("name") or "file")))[:100] or "file"
        d = tempfile.mkdtemp(prefix="sb-muse-")
        path = os.path.join(d, name)
        with open(path, "wb") as out: out.write(data)
        return path

    @staticmethod
    def _download(path):
        return {"file": {"name": os.path.basename(path), "data": base64.b64encode(open(path, "rb").read()).decode()}}

    def command(self, cmd, args, stdin="", upload=None):
        """One SB command, run here. Returns {"out": text}, or {"file": {...}} for fetch-*, or {"bell", "lanes"}."""
        out = self._command(cmd, args, stdin, upload)
        if cmd in SAVE_NOW: persist.save_now(f"bot:{self.t.id}")
        return out

    def _command(self, cmd, args, stdin="", upload=None):
        C, S, s, R = self.C, self.S, self.t.rs, self.R
        args = [str(a) for a in (args or [])]; stdin = stdin or ""; n = len(args)
        if cmd == "take" and n <= 1: return {"out": C.take(args[0] if n else None)}
        if cmd == "hooks":
            with self.R.state.editing(MUSE_FILE) as m: m["hooks_at"] = int(time.time())
            self.t.became_ready()
            hook = "switchboard-" + re.sub(r"[^a-z0-9_-]", "", str(self.t.username or self.t.id).lower())[:50]
            return {"bell": self.bell, "lane": S.LANE, "hook": hook, "identity": bool(self._state().get("identity_at"))}
        if cmd == "status":
            return {"out": "BOT " + json.dumps({"username": self.t.username}) + f"\n{len(S.pending(S.LANE))} waiting"}
        if cmd == "forget" and n == 1:
            chat = args[0]; R.state.forget_chat(chat); S.drop_chat(chat); S.forget_history(chat)
            return {"out": f"forgot {chat}"}
        if cmd == "send" and n >= 1:
            reply = None
            if "--reply-to" in args:
                i = args.index("--reply-to")
                if i + 1 >= len(args): raise ValueError("--reply-to needs a message id")
                reply = args[i + 1]; del args[i:i + 2]
            r = s.t_send(args[0], stdin, reply_to_message_id=reply)
            if r.startswith("sent"): C._remember_reply(args[0], stdin)
            return {"out": r}
        if cmd == "progress" and n == 1: return {"out": s.t_progress(args[0], stdin)}
        if cmd == "claim" and n in (1, 2): return {"out": s.t_claim(args[0], args[1] if n == 2 else None)}
        if cmd == "react" and n == 3: return {"out": s.t_react(*args)}
        if cmd == "edit" and n == 2: return {"out": s.t_edit(args[0], args[1], stdin)}
        if cmd == "group-desc" and n == 1: return {"out": s.t_set_group_description(args[0], stdin.strip())}
        if cmd == "fetch-image" and n == 1: return self._download(R.messenger.fetch_by_id(args[0]))
        if cmd == "fetch-file" and n == 1: return self._download(R.messenger.fetch_by_id(args[0], "file", ".bin"))
        if cmd in ("send-file", "group-photo"):
            path = self._upload(upload)
            try:
                if cmd == "group-photo" and n == 1: return {"out": s.t_set_group_photo(args[0], path)}
                if cmd == "send-file" and n in (1, 2):
                    caption = args[1] if n == 2 else None
                    r = s.t_send_file(args[0], path, caption)
                    if r.startswith("sent"): C._remember_reply(args[0], f"[file {os.path.basename(path)}] {caption or ''}".strip())
                    return {"out": r}
            finally:
                shutil.rmtree(os.path.dirname(path), ignore_errors=True)
        if cmd == "identity":   # the Muse's own name and picture, for the bot
            f = upload or {}
            if f.get("data"):
                data = base64.b64decode(f["data"])
                if len(data) > MAX_UPLOAD: raise ValueError("picture larger than 20MB")
                with open(os.path.join(self.t.dir, "avatar.png"), "wb") as out: out.write(data)
            name = stdin.strip().splitlines()[0][:64] if stdin.strip() else ""
            if name:
                with open(os.path.join(self.t.dir, "name.txt"), "w", encoding="utf-8") as out: out.write(name + "\n")
            from importlib import import_module
            access, identity = (import_module(f"relay_t{self.t.id}.{m}") for m in ("access", "identity"))
            identity.setup_identity(access.load(), force=True)
            with self.R.state.editing(MUSE_FILE) as m: m["identity_at"] = int(time.time())
            return {"out": "identity set"}
        raise ValueError(f"unknown command: {cmd} {' '.join(args)}".strip())
