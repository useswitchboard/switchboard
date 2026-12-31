"""Notices a Grok Bot that took a message and did nothing after it, and tells the bot's owner. Its routine says "ok" to a wake also
when no one works on it, such as when the owner's Grok usage ran out (seen 2026-12-25: hours of silence, until the owner looked). Then
nothing fails here, and Grok Bot can't say so itself.

came(): since when each chat waits for an answer to a message that Grok Bot took. did(): any call of its tools shows it's alive. A reply or
skip ends every wait, as one conversation answers all chats; any other call, such as a progress update, starts the time again.

tick() runs every 30 s with the bot's other checks, and asks Grok Bot nothing. After SILENT_S the owner hears it, once per silence and at
most once in TOLD_EVERY: the start asks them what happened (Bot.on_silent, as for a Muse), and one that can't tells them SILENT. A routine
that refuses messages has a note of its own (kept.py).

State, in grok.json: "waits" {chat key: since}, "silent" (told, and it did nothing since), "silent_at" (when)."""
import threading, time

from server.apps import replies
from server.config import TIME_SCALE

SILENT_S, TOLD_EVERY = 30 * 60, 24 * 3600   # as for a Muse (server/agents/muse/quiet.py)
ANSWERS = ("send", "skip", "react", "set_group_description")
KEYS = ("waits", "silent", "silent_at")
SILENT = ("⏳ Grok Bot hasn't answered for 30 minutes.\n\n"
          "It may be out of usage, or still working. To check, open the Grok Bot app and go to Settings → Usage.")


class Quiet:
    def __init__(self, grok):
        self.g, self.t, self.R, self.lock = grok, grok.t, grok.R, threading.Lock()

    def _change(self, f):
        with self.lock, self.g._edit() as g: f(g)

    def came(self, d):
        """Grok Bot took this message."""
        if not (replies.counted(d) and replies.expects_answer(d)): return
        key = self.R.router.key_of(d)
        self._change(lambda g: g.setdefault("waits", {}).setdefault(key, int(time.time())))

    def did(self, name):
        """Grok Bot called this tool, and it worked."""
        g = self.g._load()
        if not g.get("waits") and not g.get("silent"): return
        def change(g):
            g["waits"] = {} if name in ANSWERS else dict.fromkeys(g.get("waits", {}), int(time.time())); g.pop("silent", None)
        self._change(change)

    def over(self, ends):
        """The work of these chats ended (/new, /stop, or the bot left): ends(key) says which."""
        if self.g._load().get("waits"): self._change(lambda g: g.update(waits={k: at for k, at in g.get("waits", {}).items() if not ends(self.R.state.resolve(k))}))

    def tick(self):
        if self.R.events.EMIT_SINK != self.g.deliver or self.g.away_note(): return   # another agent has the bot, or its owner was told what to do
        g, now = self.g._load(), time.time(); waits = g.get("waits")
        if not waits or g.get("silent") or now - min(waits.values()) < SILENT_S * TIME_SCALE or now - g.get("silent_at", 0) < TOLD_EVERY * TIME_SCALE: return
        self._change(lambda g: g.update(silent=True, silent_at=int(now)))   # first, so that nothing that fails tells it again
        told = self.t.on_silent and self.t.on_silent(self.t, None) or self.t.tell_owner(SILENT)
        self.t.keep_state()
        self.t.log(f"grokbot: silent for {int(now - min(waits.values())) // 60} min, {len(waits)} chat(s) wait: its owner {'was' if told else 'could not be'} told")
