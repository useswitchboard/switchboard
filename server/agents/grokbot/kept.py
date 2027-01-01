"""Messages that Grok Bot's routine doesn't take: they're kept, and sent once it does (server/agents/grokbot/__init__.py Grok.deliver).

The routine doesn't take them when it refuses the wake (sink.Refused: a 4xx such as 400), or when it's from before one routine
answered every chat (Grok.old). The app is told that all is well, so it doesn't send the same message for hours. While that lasts
nothing shows "typing", the owner is told once how to set the bot up again, and so is whoever writes (Grok.away_note).

A refusal isn't always for good: a routine that refused for two hours took the same message again with no new setup (seen
2026-12-25). So the kept messages are tried again when a new one comes, and after a while that gets longer (FIRST_S to MOST_S). It
can also be one message that Grok refuses, and not the routine: the others go past it. Only a later message that gets through shows that,
so only then the refusal counts, and it's given up after GIVE_UP of them, at least FIRST_S apart. While nothing gets through, all is
kept: after GIVE_UP tries that's an outage, which the owner hears of. While a new setup of the bot is under way (its sign-in picked it again,
bot.py reconnect), the routine on record isn't asked at all for SETUP_S: it's the one being replaced, and its refusal would tell the owner
to set up again in the middle of doing so (seen 2027-01-01). What comes meanwhile is kept for the new routine. A message that is too long until the new setup's check is answered waits for that (sink.NotYet), with the rest of its chat.

In grok.json: "kept": [{"id", "d": the event, "m": its message's id, for the reports, "alone": it was refused, so it goes in a wake of its own,
"no": how often it was refused though a later one got through (0: refused when others had), "at": when that was last counted}], "refused": since when.
"""
import json, os, secrets, threading, time, traceback

from server.agents.grokbot import sink
from server.apps import events, replies
from server.config import TIME_SCALE
from server.connector import router
from server.storage import state

FIRST_S, MOST_S = 60, 1800   # until the next try with no new message: doubled each time
MOST = 300      # messages kept: past that the oldest go
PART = 1200     # characters of one chat's messages that go out in one wake, as they are in its body: with what a wake says around them, they fit in it
GIVE_UP = 3
SETUP_S = 300   # a new setup that's under way gets this long before the routine on record is asked again (a setup takes 1 to 2 minutes)
DEEPEST = 10    # refusals in a row that end a try. The first try ends after GIVE_UP + 1, and each one after it goes a message further
NO_WAKE = ("new", "stop", "status")   # commands that wake no routine (sink.deliver)
HELD_FILE = "grokbot_held.json"   # {"from": the inbox line from which on messages wait}: the bot was disconnected while some were kept


def _size(d): return len(json.dumps(json.dumps(d, ensure_ascii=False), ensure_ascii=False))   # JSON in JSON: a quote takes 4


def wakes(d): return isinstance(d, dict) and "chat_id" in d and "owner_claimed" not in d and d.get("command") not in NO_WAKE


class Kept:
    def __init__(self, grok):
        self.g, self.t, self.R = grok, grok.t, grok.R
        self.refused = self.waiting = False   # the routine refuses; messages are kept, so new ones go behind them
        self._lock, self._go, self._thread = threading.RLock(), threading.Event(), None
        self._next, self._tries = 0.0, 0
        self._askers = {}   # chat -> how to tell it that its message waits (tell_after)
        self._unsaved = False   # what's kept changed: a crash must not lose a message, nor send one again (_save)

    # ------------------------------------------------------------ what is kept
    def load(self):
        """From grok.json, at the bot's start and after a setup: what's kept goes out."""
        with self._lock:
            with self.g._edit() as g:
                for x in g.get("kept", []): [x.pop(k, None) for k in ("alone", "no", "at")]
            self.refused, self.waiting = bool(g.get("refused")), bool(g.get("refused") or g.get("kept"))
            self._tries = 0
            if self.waiting: self._soon()

    def again(self):
        """The Bot's own conversation answers from now on: what was too long until then goes out."""
        with self._lock:
            if self.waiting and not self.g.old: self._tries = 0; self._soon()

    def _save(self):
        with self._lock: unsaved, self._unsaved = self._unsaved, False
        if not unsaved: return
        try: self.t.keep_state()
        except Exception as e:   # with the next change, then: the thread has to go on
            self._unsaved = True; self.t.log("grokbot: what's kept couldn't be saved:", type(e).__name__)

    def deliver(self, d, u):
        """The bot's event sink. An event that wakes no routine is handled as always, and one that ends a chat's work takes what's kept of it along."""
        if not wakes(d):
            if isinstance(d, dict): self._over(d)
            if isinstance(d, dict) and (ends := self._ends(d)): self.g.quiet.over(ends)
            if self.g.old: self._save()   # no thread does it
            return self.g.P.deliver(d, u)
        with self._lock:
            waits = self.waiting or self.g.old or self._setting_up()
            if waits:
                self._keep([d], u=u)
                if not self.g.old: self._soon()   # and the thread saves it
        if waits:
            if self.g.old: self._save()
            return events.Waits("it waits with the ones before it")
        hook = self._hook()
        try:
            out = self.g.P.deliver(d, u)
            if out is not True: self.g.quiet.came(d)   # True: it was answered here
            return out
        except sink.NotYet as e:
            with self._lock: self._keep([d], u=u); self._later()
            return events.Waits(str(e))
        except sink.Refused as e:
            with self._lock:
                self._keep([d], alone=True, u=u); told = self.refused or hook != self._hook()   # set up again meanwhile: the new routine gets it
                if hook == self._hook(): self._refuses()
                self._later() if hook == self._hook() else self._soon()
            if not told: self._tell(d)
            return events.Waits(str(e))

    def _hook(self): return self.g.P.WEBHOOK, self.g.P.SECRET

    def _keep(self, ds, first=False, alone=False, u=None):
        mid = ((u or {}).get("message") or {}).get("message_id")
        with self._lock:
            new = [{"id": secrets.token_hex(4), "d": d, **({"alone": True} if alone else {}), **({"m": mid} if mid is not None else {})} for d in ds]
            with self.g._edit() as g:
                kept = new + g.get("kept", []) if first else g.get("kept", []) + new
                over = {x["id"] for x in sorted(kept, key=lambda x: not x["d"].get("maybe_for_you"))[:max(len(kept) - MOST, 0)]}   # a group's chatter goes first
                g["kept"] = [x for x in kept if x["id"] not in over]
            if over: self.t.log(f"grokbot: more than {MOST} messages wait: the oldest are dropped")
            self.waiting = self._unsaved = True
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
        with self._lock:
            with self.g._edit() as g: g["kept"] = [x for x in g.get("kept", []) if not over(router.key_of(self._moved(x["d"])))]
            self._unsaved = True; self._go.set()

    def from_inbox(self):
        """What waits in the inbox for a new setup: an older version kept it there, or to_inbox did."""
        W = self.t.W; p = self.R.state.path(HELD_FILE)
        with self.t.inbox_lock:
            done = max(W._int_file(W.DONE), self.R.state.read_json(HELD_FILE, {}).get("from", 0))
            if os.path.exists(p): os.remove(p)
            try: new = W._lines()[done:]
            except FileNotFoundError: return
            ds = []
            for _, d in W.items_for(new):
                if wakes(d): ds.append(d)
                elif isinstance(d, dict) and (over := self._ends(d)): ds = [x for x in ds if not over(router.key_of(x))]
            self._keep(ds, first=True)
            W.mark_read(done + len(new))

    def to_inbox(self):
        """Another agent answers the bot from now on: it finds them in the inbox. So does Grok Bot, when it's set up again next (in_inbox)."""
        with self._lock:
            if not self.g.active(): return
            with self.g._edit() as g: kept = g.pop("kept", []); g.pop("refused", None)
            if kept:
                try: n = len(self.t.W._lines())
                except FileNotFoundError: n = 0
                with self.R.state.editing(HELD_FILE) as h: h["from"] = n
            for x in kept: self.R.tools.inbox_write(x["d"])
            self.refused = self.waiting = False

    def in_inbox(self):
        """Whether what to_inbox left is still there, unread by any other agent."""
        n = self.R.state.read_json(HELD_FILE, {}).get("from")
        return n is not None and self.t.W._int_file(self.t.W.DONE) <= n

    # ------------------------------------------------------------ the owner
    def _refuses(self):
        self.refused = True
        with self.g._edit() as g: g.setdefault("refused", int(time.time()))

    def _tell(self, d=None):
        """The routine began to refuse: the owner is told (Bot._alert), and so is who wrote the message in a chat of their own. That's the
        owner too when the alert was no new message: what they just wrote gets an answer."""
        owner = self.R.state.owner_chat()
        self.t.away_told[owner] = time.time()   # it's that chat's note too (away_due)
        self.t.log("grokbot: the routine refuses messages: they wait.", self.t._alert(self.g.away_note()))
        key = router.key_of(d) if d else owner
        if d and not d.get("group") and self.t.away_due(key): self._tell_sender(key)
        self.t.keep_state()

    def _tell_sender(self, key):
        try: self.R.messenger.send(key, self.g.away_note(key), claim_pending=False)
        except Exception as e: self.t.log("grokbot: the sender couldn't be told:", self.R.config.describe(e))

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
    def _setting_up(self):
        """How long the new setup that is under way still has, in seconds: until then nothing goes to the routine it replaces."""
        since = self.t.reconnecting()
        return max(since + SETUP_S * TIME_SCALE - time.time(), 0) if since else 0

    def _soon(self): self._at(0)
    def _later(self): self._tries += 1; self._at(min(FIRST_S * 2 ** (self._tries - 1), MOST_S) * TIME_SCALE)

    def _at(self, s):
        """Try in s seconds, on a thread that lives as long as something is kept. Under the lock."""
        self._next = time.time() + s; self._go.set()
        if not self._thread: self._thread = threading.Thread(target=self._loop, daemon=True); self._thread.start()

    def _loop(self):
        while True:
            self._save()
            with self._lock:
                if self.t.stopped or not self.waiting or self.g.old: self._thread = None; return
                wait = max(self._next - time.time(), self._setting_up())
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
            if not part: part, size = [x], _size(x["d"]); continue
            if key != router.key_of(part[0]["d"]): continue
            size += _size(x["d"])
            if size > PART or any(y.get("alone") or y["d"].get("command") for y in (x, part[0])): break
            part.append(x)
        return part

    def _send(self):
        """One try with everything that's kept. Whether nothing is left."""
        tried, bad, passed = set(), [], False   # bad: refused since the last one that got through
        no, stuck = set(), set()   # refused before one that got through; ones that fail here, and not at Grok
        while not self.t.stopped:
            with self._lock:
                kept, hook = self.g._load().get("kept") or [], self._hook()
                if not kept: self._works(); self.waiting = False; return True
                part = self._part(kept, tried)
            if not part or not passed and len(bad) > min(GIVE_UP + self._tries, DEEPEST): break
            ids = {x["id"] for x in part}; tried |= ids; t0 = time.time()
            try: told = self._post([x["d"] for x in part]) is True   # answered here (Grok.too_long): that says nothing about the routine
            except sink.NotYet:
                tried |= {x["id"] for x in kept if router.key_of(x["d"]) == router.key_of(part[0]["d"])}; continue   # what came after it in its chat waits with it
            except sink.Refused:
                if hook != self._hook(): return False   # set up again meanwhile: load() brought the next try forward
                if len(ids) > 1: tried -= ids   # which one? They go one by one now
                else: bad += ids
                with self._lock, self.g._edit() as g:
                    for x in g.get("kept", []):
                        if x["id"] in ids: x["alone"] = True
                continue
            except events.DeliveryError: break   # a passing fault: later
            except Exception as e:   # e.g. the sender can't be told that it's too long
                stuck |= ids; self.t.log("grokbot: a kept message failed:", self.R.config.describe(e)); continue
            with self._lock:
                if not told: passed = True; no.update(bad); bad = []; self._tries = 0; self._works()
                with self.g._edit() as g:
                    still = [x["d"] for x in g.get("kept", []) if x["id"] in ids]   # not after a /stop meanwhile
                    g["kept"] = [x for x in g.get("kept", []) if x["id"] not in ids]
                self._unsaved = True
            for x in part: self.R.events.observe("handled" if told else "emitted", x["d"], {"message": {"message_id": x.get("m")}})
            if told: continue
            for d in still: self.g.quiet.came(d)
            asks = next((self.R.state.resolve(router.key_of(d)) for d in still if replies.counted(d)), None)
            if asks and (self.R.replies.stopped_at(asks) or 0) < t0: self.R.messenger.mark_typing(*asks.split(":", 1))   # now it is being answered
            self.t.log(f"grokbot: {len(part)} kept message{'s' * (len(part) > 1)} sent to the routine")
        if not passed and not bad: self._say()
        with self._lock: known = {x["id"] for x in self.g._load().get("kept", []) if "no" in x}   # refused in a try in which others got through
        if bad and not passed and (self.refused or self._tries >= GIVE_UP or not set(bad) <= known):
            with self._lock: new = not self.refused; self._refuses()
            if new: self._tell()   # a new routine that refuses too
            self._say()
            return False
        with self._lock, self.g._edit() as g:
            now = time.time()
            for x in g.get("kept", []):
                if passed and x["id"] in bad: x.setdefault("no", 0)   # these, or the routine from now on? The next tries show it
                if x["id"] in no | stuck and now - x.get("at", 0) >= FIRST_S * TIME_SCALE: x["no"], x["at"] = x.get("no", 0) + 1, now   # not for a few quick tries: it may be about a limit
            left = [x for x in g.get("kept", []) if x.get("no", 0) < GIVE_UP]; gone = len(g.get("kept", [])) - len(left); g["kept"] = left
            if gone: self._unsaved = True
        if gone: self.t.log(f"grokbot: {gone} message{'s' * (gone > 1)} given up: the others go through, {'these' if gone > 1 else 'this one'} never")
        return False

    def _works(self):
        self._askers = {}
        if not self.refused: return
        self.refused = False
        with self.g._edit() as g: g.pop("refused", None)
        self.t.log("grokbot: the routine takes messages again")

    def _post(self, ds):
        """True: it was answered here, and woke nothing."""
        ds = [self._moved(d) for d in ds]
        if len(ds) == 1: return self.g.P.deliver(ds[0], {})
        items = [(json.dumps(d, ensure_ascii=False), d) for d in ds]
        block = self.R.router.answer(items)
        try: self.g.P.wake(block if self.g.P.OWN else self.g.P.shorten(block))
        except events.DeliveryError: self.R.router.not_delivered(ds); raise

    def _moved(self, d):
        """The event, in the supergroup that its group became meanwhile."""
        now = self.R.state.resolve(str(d["chat_id"]))
        return d if now == str(d["chat_id"]) else dict(d, chat_id=int(now))
