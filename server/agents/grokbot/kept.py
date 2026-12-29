"""Messages that Grok Bot's routine doesn't take: they're kept, and sent once it does (server/agents/grokbot/__init__.py Grok.deliver).

The routine doesn't take them when it refuses the wake (sink.Refused: a 4xx such as 400), or when it's from before one routine
answered every chat (Grok.old). The app is told that all is well, so it doesn't send the same message for hours. While that lasts
nothing shows "typing", the owner is told once how to set the bot up again, and so is whoever writes (Grok.away_note).

A refusal isn't always for good: a routine that refused for two hours took the same message again with no new setup (seen
2026-12-25). So the kept messages are tried again when a new one comes, and after a while that gets longer (FIRST_S to MOST_S). It
can also be one message that Grok refuses, and not the routine: the others go past it, and it's given up after GIVE_UP times.

In grok.json: "kept": [{"id", "d": the event, "alone": it was refused, so it goes in a wake of its own,
"no": how often it was refused while others got through}], "refused": since when.
"""
import json, secrets, threading, time, traceback

from server.agents.grokbot import sink
from server.apps import events, replies
from server.config import TIME_SCALE
from server.connector import router
from server.storage import state

FIRST_S, MOST_S = 60, 1800   # until the next try with no new message: doubled each time
MOST = 300      # messages kept: past that the oldest go
PART = 1200     # characters of one chat's messages that go out in one wake: with what a wake says around them, they fit in it
GIVE_UP = 3
NO_WAKE = ("new", "stop", "status")   # commands that wake no routine (sink.deliver)


def wakes(d): return isinstance(d, dict) and "chat_id" in d and "owner_claimed" not in d and d.get("command") not in NO_WAKE


class Kept:
    def __init__(self, grok):
        self.g, self.t, self.R = grok, grok.t, grok.R
        self.refused = self.waiting = False   # the routine refuses; messages are kept, so new ones go behind them
        self._lock, self._go, self._thread = threading.RLock(), threading.Event(), None
        self._next, self._tries = 0.0, 0
        self._askers = {}   # chat -> how to tell it that its message waits (tell_after)

    # ------------------------------------------------------------ what is kept
    def load(self):
        """From grok.json, at the bot's start and after a setup: what's kept goes out."""
        with self._lock:
            with self.g._edit() as g:
                for x in g.get("kept", []): x.pop("alone", None); x.pop("no", None)
            self.refused, self.waiting = bool(g.get("refused")), bool(g.get("refused") or g.get("kept"))
            self._tries = 0
            if self.waiting: self._soon()

    def deliver(self, d, u):
        """The bot's event sink. An event that wakes no routine is handled as always, and one that ends a chat's work takes what's kept of it along."""
        if not wakes(d):
            if isinstance(d, dict): self._over(d)
            return self.g.P.deliver(d, u)
        with self._lock:
            if self.waiting or self.g.old:
                self._keep([d])
                if not self.g.old: self._soon()
                return None
        hook = self._hook()
        try: return self.g.P.deliver(d, u)
        except sink.Refused:
            with self._lock:
                self._keep([d], alone=True); told = self.refused or hook != self._hook()   # set up again meanwhile: the new routine gets it
                if hook == self._hook(): self._refuses()
                self._later() if hook == self._hook() else self._soon()
            if not told: self._tell(d)
            return None

    def _hook(self): return self.g.P.WEBHOOK, self.g.P.SECRET

    def _keep(self, ds, first=False, alone=False):
        with self._lock:
            new = [{"id": secrets.token_hex(4), "d": d, **({"alone": True} if alone else {})} for d in ds]
            with self.g._edit() as g:
                kept = new + g.get("kept", []) if first else g.get("kept", []) + new
                g["kept"] = kept[-MOST:]
            if len(kept) > MOST: self.t.log(f"grokbot: more than {MOST} messages wait: the oldest are dropped")
            self.waiting = True
        for d in ds:
            if replies.counted(d) and not first: self.R.replies.not_handed(router.key_of(d))

    @staticmethod
    def _ends(d):
        """/new or /stop in a chat, or the bot was removed from a group: which chats' work ends here. None: it isn't one of these."""
        if d.get("command") in ("new", "stop") and "chat_id" in d: return lambda key: key == router.key_of(d)
        if "group_removed" in d: return lambda key: state.chat_of(key) == str(d["group_removed"])

    def _over(self, d):
        """What's kept of a chat whose work ended isn't sent any more."""
        over = self._ends(d) if self.waiting else None
        if not over: return
        with self._lock, self.g._edit() as g: g["kept"] = [x for x in g.get("kept", []) if not over(router.key_of(x["d"]))]

    def from_inbox(self):
        """What an older version kept in the inbox for a new setup."""
        W = self.t.W
        with self.t.inbox_lock:
            done = W._int_file(W.DONE)
            try: new = W._lines()[done:]
            except FileNotFoundError: return
            ds = []
            for _, d in W.items_for(new):
                if wakes(d): ds.append(d)
                elif isinstance(d, dict) and (over := self._ends(d)): ds = [x for x in ds if not over(router.key_of(x))]
            self._keep(ds, first=True)
            W.mark_read(done + len(new))

    def to_inbox(self):
        """Another agent answers the bot from now on: it finds them in the inbox."""
        with self._lock:
            if not self.g.active(): return
            with self.g._edit() as g: kept = g.pop("kept", []); g.pop("refused", None)
            for x in kept: self.R.tools.inbox_write(x["d"])
            self.refused = self.waiting = False

    # ------------------------------------------------------------ the owner
    def _refuses(self):
        self.refused = True
        with self.g._edit() as g: g.setdefault("refused", int(time.time()))

    def _tell(self, d=None):
        """The routine began to refuse: the owner is told once, and so is someone else whose message it was, in a chat of their own."""
        owner = self.R.state.owner_chat()
        self.t.away_told[owner] = time.time()   # it's that chat's note too (away_due)
        self.t.log("grokbot: the routine refuses messages: they wait.", self.t._alert(self.g.away_note()))
        key = router.key_of(d) if d else owner
        if d and not d.get("group") and key != owner and self.t.away_due(key):
            try: self.R.messenger.send(key, self.g.away_note(key), claim_pending=False)
            except Exception as e: self.t.log("grokbot: the sender couldn't be told:", self.R.config.describe(e))
        self.t.keep_state()

    def tell_after(self, chat, say):
        """Someone writes while the routine refuses: it may take messages again by now, so say() waits for the try that this message
        brings, and is called only when that fails too. False: nothing is tried now, so the caller says it."""
        with self._lock:
            if not self.refused or self.g.old: return False
            self._askers[str(chat)] = say; return True

    def _say(self):
        with self._lock: asked, self._askers = self._askers, {}
        for say in asked.values():
            try: say()
            except Exception as e: self.t.log("grokbot: the sender couldn't be told:", self.R.config.describe(e))

    # ------------------------------------------------------------ sending them
    def _soon(self): self._at(0)
    def _later(self): self._tries += 1; self._at(min(FIRST_S * 2 ** (self._tries - 1), MOST_S) * TIME_SCALE)

    def _at(self, s):
        """Try in s seconds, on a thread that lives as long as something is kept. Under the lock."""
        self._next = time.time() + s; self._go.set()
        if not self._thread: self._thread = threading.Thread(target=self._loop, daemon=True); self._thread.start()

    def _loop(self):
        while True:
            with self._lock:
                if self.t.stopped or not self.waiting or self.g.old: self._thread = None; return
                wait = self._next - time.time()
                if wait <= 0: self._next = float("inf")   # a message that comes during the try brings the next one forward
                self._go.clear()
            if wait > 0: self._go.wait(min(wait, 30)); continue
            try: done = self._send()
            except Exception: done = False; self.t.log("grokbot: sending kept messages failed:", traceback.format_exc(limit=2))
            with self._lock:
                if not done and self._next == float("inf"): self._later()

    def _part(self, kept, tried):
        """The oldest messages for one wake: one chat's, as many as fit. One that was refused goes alone."""
        part, size = [], 0
        for x in kept:
            key = router.key_of(x["d"])
            if x["id"] in tried: continue
            if not part: part, size = [x], len(json.dumps(x["d"], ensure_ascii=False)); continue
            if key != router.key_of(part[0]["d"]): continue
            size += len(json.dumps(x["d"], ensure_ascii=False))
            if size > PART or any(y.get("alone") or y["d"].get("command") for y in (x, part[0])): break
            part.append(x)
        return part

    def _send(self):
        """One try with everything that's kept. Whether nothing is left."""
        tried, bad, passed = set(), [], False
        while not self.t.stopped:
            with self._lock:
                kept, hook = self.g._load().get("kept") or [], self._hook()
                if not kept: self._works(); self.waiting = False; return True
                part = self._part(kept, tried)
            if not part or (not passed and len(bad) >= GIVE_UP): break
            ids = {x["id"] for x in part}; tried |= ids
            try: self._post([x["d"] for x in part])
            except sink.Refused:
                if hook != self._hook(): return False   # set up again meanwhile: load() brought the next try forward
                bad.append(ids)
                with self._lock, self.g._edit() as g:
                    for x in g.get("kept", []):
                        if x["id"] in ids: x["alone"] = True
                continue
            except events.DeliveryError: break   # a passing fault: later
            passed = True; self._tries = 0
            with self._lock:
                self._works()
                with self.g._edit() as g: g["kept"] = [x for x in g.get("kept", []) if x["id"] not in ids]
            asks = next((x["d"] for x in part if replies.counted(x["d"])), None)
            if asks: self.R.messenger.mark_typing(*self.R.state.resolve(router.key_of(asks)).split(":", 1))   # now it is being answered
            self.t.log(f"grokbot: {len(part)} kept message{'s' * (len(part) > 1)} sent to the routine")
        if not passed and not bad: self._say()
        if not bad: return False
        if not passed:
            with self._lock: new = not self.refused; self._refuses()
            if new: self._tell()   # a new routine that refuses too
            self._say()
            return False
        no = set().union(*(b for b in bad if len(b) == 1))   # the routine works, and refuses these. Several that went together: which one, the next try shows
        with self._lock, self.g._edit() as g:
            for x in g.get("kept", []): x["no"] = x.get("no", 0) + (x["id"] in no)
            left = [x for x in g.get("kept", []) if x["no"] < GIVE_UP]; gone = len(g.get("kept", [])) - len(left); g["kept"] = left
        if gone: self.t.log(f"grokbot: {gone} message{'s' * (gone > 1)} given up: the routine takes others and refuses {'these' if gone > 1 else 'this one'}")
        return False

    def _works(self):
        self._askers = {}
        if not self.refused: return
        self.refused = False
        with self.g._edit() as g: g.pop("refused", None)
        self.t.log("grokbot: the routine takes messages again")

    def _post(self, ds):
        ds = [self._moved(d) for d in ds]
        if len(ds) == 1: self.g.P.deliver(ds[0], {}); return
        items = [(json.dumps(d, ensure_ascii=False), d) for d in ds]
        block = self.R.router.answer(items)
        try: self.g.P.wake(block if self.g.P.OWN else self.g.P.shorten(block))
        except events.DeliveryError: self.R.router.not_delivered(ds); raise

    def _moved(self, d):
        """The event, in the supergroup that its group became meanwhile."""
        now = self.R.state.resolve(str(d["chat_id"]))
        return d if now == str(d["chat_id"]) else dict(d, chat_id=int(now))
