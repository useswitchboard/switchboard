"""Notices a Muse that went quiet while someone waits for it, and one that nears its usage limit. Nothing outside a Muse can ask
it how it is, and a Muse that waits for its owner's permission, or is out of usage, can't say so itself.

What it goes by:
* came() and did(): since when each chat waits. A reply ends that chat's wait, and so does "skip": no answer is needed. Anything a Muse does in a chat, a progress update
  too, shows it's alive, and every wait starts again. A wait that its owner was asked about ends then: a message that a Muse left
  unanswered, though it's at work again, is no reason to ask a second time.
* heard(): what the bot's hook script says with each bell request (sb.py hook_script), with no AI: how many request files wait
  unopened (pending) and unfinished (processing), how old the oldest is, and the share of the usage limit that is used. Counts
  only. A script from before this change says nothing: the bell request itself still shows that the computer is on.

tick() runs every 30 s. It tells the start, which tells the owner (Bot.on_silent, Bot.on_usage). On a server that sets neither,
nobody is told. The usage limit is told once per usage period. The question why a Muse is silent is an alert like every other
(server/outage.py): one message, which says so when the Muse is back (its computer asks the bell again, or it did something in a
chat) and when it's silent again. A new message comes only after the Muse wrote in a chat, and at most once in TOLD_EVERY.

Every change of where the messages are is reported too, while someone waits (reports.muse_state): that's how we learn where they get
stuck, also when nobody asks for help.

So is a computer that went off and stayed off, whether or not someone waits (reports.muse_computer). Setup adds a job that keeps the
Muse's hooks running (ARCHITECTURE.md, "Keeping the computer on"). Nothing here can see that job, but with it running the bell is never
unasked for long: unasked for GONE_S means that the job isn't doing its work. Why not (never added, stopped, or no usage left to run it)
isn't known here.

A bot from before that job waited (Muse.old_job) is the one case with a known reason and a known fix: its hooks are paused, and
setup, run again by its owner, gives it today's job (one that still hears messages changes the job by itself, Muse.asks_for_job). Its owner is told that, once per bot, as soon as someone has waited GONE_S with the bell unasked
(_old_job). That takes the place of the question after SILENT_S, until the Muse does something in a chat or is set up again ("job_open").

State in muse.json: "waits" {chat: since}, "silent" (its owner was asked, and it did nothing since), "silent_at" (the last new question), "asked_at" (the last
one, also when the message was only edited), "silent_where", "usage_told" (which period), "off_at"
(since when its computer is off, once that was reported), "job_told" (its owner was told to run setup again)."""
import re, threading, time

from server import outage, reports
from server.connector import guides

SILENT_S = 30 * 60          # of 681 answers seen from 20 to 28 Dec 2026, half came within a minute, and 36 took longer than this
TOLD_EVERY = 24 * 3600
OFF_S = 120                 # its hook asks the bell every 5 s: this long without it, and the computer is off
GONE_S = 600                # with its job running the hooks never pause: this long without the bell, and the job isn't doing its work
USAGE_WARN = 90             # percent
ACTS = ("skip", "send", "send-file", "progress", "claim", "react", "edit", "group-photo", "group-desc")
ANSWERS = ("skip", "send", "send-file", "react", "group-photo", "group-desc")
MUSE_FILE = "muse.json"
OLD_JOB = ("⚠️ **I stopped hearing new messages after a change on Muse's side**\n\n"
           "Update me and it works again. Paste this in the Muse chat you set me up in:\n```\nSet up {setup} again\n```\n"
           "It takes about a minute. Messages sent meanwhile are kept, and I'll answer them right after.")
# The same, when another bot says it about this one, to an owner who never opened its chat (tell_owner's other way)
OLD_JOB_OTHER = ("⚠️ **It stopped hearing new messages after a change on Muse's side**\n\n"
                 "Update it and it works again. Paste this in the Muse chat you set it up in:\n```\nSet up {setup} again\n```\n"
                 "It takes about a minute. Messages sent meanwhile are kept, and it answers them right after.")


def _count(q, name):
    v = (q.get(name) or [""])[0]
    return int(v) if re.fullmatch(r"\d{1,9}", v) else None


def _asked(m): return m.get("asked_at") or m.get("silent_at") or 0


def expects_answer(d):
    """Not another bot's message, nor one in a smart group that may be for someone else, a stop or a correction."""
    return "chat_id" in d and not (d.get("maybe_for_you") or d.get("edited") or d.get("command") == "stop" or str(d.get("from") or "").endswith("[bot]"))


class Quiet:
    def __init__(self, muse):
        self.m, self.lock = muse, threading.Lock()
        self.bell_at, self.said, self.said_at = 0, {}, 0   # the last bell request, and the last that came with counts
        self.took_at, self.shown, self.since, self.ended = 0, None, 0, "answered"   # the last take; what was reported last, the wait it was of, and how that ended
        self.off_at = muse._state().get("off_at")   # read every 30 s: kept here

    def _chat(self, target): return str(self.m.R.state.resolve(str(target))).split(":", 1)[0]

    # ------------------------------------------------------------ who waits
    def came(self, d):
        chat = str(d.get("chat_id"))
        if d.get("command") == "stop": return self._change(lambda m: m.get("waits", {}).pop(chat, None))
        if not expects_answer(d) or not self.m.ready(): return
        def change(m):
            w = m.setdefault("waits", {})
            if m.get("silent") and w.get(chat, 0) <= _asked(m): w.pop(chat, None)   # asked about already: this message is a new wait
            w.setdefault(chat, int(time.time()))
        self._change(change)

    def did(self, cmd, args):
        if cmd == "take": self.took_at = time.time()
        if cmd not in ACTS or not args: return
        if not any(self.m._state().get(k) for k in ("waits", "silent", "job_open")): return
        chat = self._chat(args[0])
        def change(m):
            w = m.get("waits") or {}; m.pop("job_open", None)
            here = [c for c in w if self._chat(c) == chat]   # a group's may be under the id it had before it became a supergroup
            if m.pop("silent", None): w = {c: at for c, at in w.items() if at > _asked(m) or c in here}
            if cmd in ANSWERS and here:
                self.ended = "no answer needed" if cmd == "skip" else "answered"; w = {c: at for c, at in w.items() if c not in here}
            m["waits"] = {c: int(time.time()) for c in w}
        self._change(change)

    def _change(self, f):
        with self.lock, self.m.R.state.editing(MUSE_FILE) as m: f(m)

    # ------------------------------------------------------------ what its computer says
    def heard(self, q):
        self.bell_at = time.time()
        got = {k: _count(q, k) for k in ("pending", "pending_s", "processing", "processing_s", "used")}
        if got["pending"] is None: return
        resets = (q.get("resets") or [""])[0]
        got["resets"] = resets if re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}", resets) else None
        self.said, self.said_at = got, self.bell_at

    def where(self):
        """Where the messages are stuck, as far as we can tell from here."""
        now, said = time.time(), self.said if time.time() - self.said_at < OFF_S else {}
        if (said.get("used") or 0) >= 100: return "out_of_usage"
        if now - self.bell_at > OFF_S: return "computer_off"
        if self.m.S.pending(self.m.S.LANE): return "not_collected"
        if not said or self.said_at < self.took_at + 5: return "collected"   # counted before the files of the last take were written
        return "not_opened" if said["pending"] else "not_finished" if said["processing"] else "finished"

    # ------------------------------------------------------------ telling
    def tick(self):
        t, now = self.m.t, time.time()
        if not self.m.ready() or now - t.watch["since"] < OFF_S: return   # just started: its computer had no time to ask the bell
        self._report(); self._computer(t, now); self._old_job(t, now)
        if t.on_usage: self._usage(t)
        if t.on_silent: self._silence(t, now)

    def _silence(self, t, now):
        """Ask the owner what they see in Muse, or bring what they were asked up to date (server/outage.py)."""
        out, st = t.outage, self.m._state(); waits = st.get("waits") or {}
        quiet_s = now - min(waits.values(), default=now); due = now - st.get("silent_at", 0) >= TOLD_EVERY
        done = quiet_s >= SILENT_S and self.where() == "finished"
        if done: self._change(lambda m: [m.pop(k, None) for k in ("waits", "silent")])   # it's done with them, and chose not to answer
        if out.down:
            connected = st.get("silent_where") == "computer_off" and self.bell_at > max(out.at, now - OFF_S)
            if done or not st.get("silent"): out.back(outage.ANSWERS)
            elif connected: out.back()
            if not out.down: t.log("muse: the owner's message says that it's back")
            if not out.hushed or not due: return
        if done or not waits or st.get("job_open"): return
        if st.get("silent"):   # asked, and it did nothing since: only when it was good in between, and isn't any more
            off = now - max(self.bell_at, t.watch["since"]) >= GONE_S
            if not out.told or not out.down and not off and now - out.at < SILENT_S: return
        elif quiet_s < SILENT_S or not due and not out.told: return
        where, new = self.where(), due or out.repeats
        def change(m):
            m.update(silent=True, silent_where=where, asked_at=int(now))
            if due: m["silent_at"] = int(now)
        self._change(change)   # first, so that nothing that fails tells it again
        t.keep_state(); t.log(f"muse: silent for {int(quiet_s) // 60} min, {len(waits)} chat(s) wait: {where}")
        t.on_silent(t, where, new)

    def _report(self):
        waits, used = self.m._state().get("waits") or {}, self.said.get("used")
        if waits: self.since = self.since or min(waits.values())
        where = self.where() if waits else self.ended if self.since else None
        now = (where, None if used is None else used // 10)
        if now != self.shown and (where or used is not None):
            waited = int(time.time() - self.since) if self.since else 0
            if where: self.m.t.log(f"muse: {where}, waited {waited} s")
            reports.muse_state(self.m.t.owner(), self.m.t.id, where, waited, **{k: v for k, v in self.said.items() if k != "resets" and v is not None})
        self.shown = now if waits else (None, now[1])
        if not waits: self.since = 0

    def _computer(self, t, now):
        """Its computer has been off for GONE_S, or is on again after that: reported once each. After a restart it counts from then,
        unless it was reported before."""
        if self.off_at and self.bell_at > self.off_at: step, s, off_at = "back", self.bell_at - self.off_at, None
        else:
            last = max(self.bell_at, t.watch["since"])
            if self.off_at or now - last < GONE_S: return
            step, s, off_at = "off", now - last, last   # exact: rounded, the last sign of life looks like a new one
        self.off_at = off_at; self._change(lambda m: m.update(off_at=off_at) if off_at else m.pop("off_at", None))
        t.keep_state(); t.log(f"muse: its computer is off for {int(s) // 60} min" if off_at else f"muse: its computer is on again after {int(s) // 60} min")
        st = self.m._state()
        reports.muse_computer(t.owner(), t.id, step, int(s), len(st.get("waits") or {}), int(now - st["hooks_at"]), self.said.get("used"))

    def _old_job(self, t, now):
        """A bot with the old job, someone waits, and its computer hasn't asked the bell: its owner is told how to fix it. Once per bot,
        also when the notice can't be sent (they blocked the bot). The question after SILENT_S isn't asked on top ("job_open").
        Nobody has to wait when its owner was asked that question before ("silent_at"): they know it didn't answer, and may have given
        up on it, so no new message would come to tell them the fix."""
        st = self.m._state(); waits = st.get("waits") or {}
        if not self.m.old_job() or st.get("job_told") or not t.owner(): return
        waited = bool(waits) and now - min(waits.values()) >= GONE_S
        if not (waited or st.get("silent_at")) or now - max(self.bell_at, t.watch["since"]) < GONE_S: return
        self._change(lambda m: m.update(job_told=int(now), job_open=True, silent_at=int(now)))   # first, so that nothing that fails tells it again
        told = t.tell_owner(OLD_JOB.format(setup=guides.SETUP_LINK), other=OLD_JOB_OTHER.format(setup=guides.SETUP_LINK), markdown=True)
        t.keep_state(); t.log(f"muse: it has the old keep-awake job and {f'{len(waits)} chat(s) wait' if waited else 'its owner was asked before why it is silent'}: its owner {'was' if told else 'could not be'} told to run setup again")
        reports.muse_job(t.owner(), t.id, "told", bool(told))

    def set_up_again(self):
        """(where, the words) for an owner who was told to run setup again and pastes that line to the bot (Bot.in_its_app). None once
        its computer asks the bell again: then the message is the Muse's."""
        if not self.m.old_job() or not self.m._state().get("job_told"): return None
        if time.time() - max(self.bell_at, self.m.t.watch["since"]) < GONE_S: return None
        return "the Muse app, go to the chat you set me up in,", f"Set up {guides.SETUP_LINK} again"

    def _usage(self, t):
        used, period = self.said.get("used"), self.said.get("resets") or f"week {int(time.time() // (7 * 86400))}"
        if used is None or time.time() - self.said_at > OFF_S or used < USAGE_WARN or self.m._state().get("usage_told") == period: return
        self._change(lambda m: m.update(usage_told=period))
        t.keep_state(); t.log(f"muse: {used}% of its usage limit is used")
        t.on_usage(t, used, self.said.get("resets"))
