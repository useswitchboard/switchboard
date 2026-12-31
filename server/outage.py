"""The one message that tells a bot's owner that its agent stopped. Every alert of that kind goes through here, whatever the agent and
the reason, so all of them follow the same rules:

* It comes from the bot itself (Bot.tell_owner), so its owner sees at once which bot it's about.
* An outage gets one message. It is told anew only when the agent wrote in a chat since the last one, or was set up again (next_is_new). Until
  then nothing that goes on in the background, such as a computer that connects and is gone again, makes a new message.
* The message is edited when what it says is no longer true (back), and edited again when the agent stops again (tell). An edit makes
  no sound, and what the owner reads is always how it is now.
* A question in it keeps its buttons, also when all is good again, until the owner answers it (answered).

Where a message can't be edited (WhatsApp, or it was deleted), the next one is new, unless the last still stands and says the same.

State in outage.json: "way" and "id" (where the last message is, Told), "words" (what tell got), "at" (when it
last changed), "down" (it says that the agent stopped), "over" (next_is_new), "hushed" (see tell), "answered"."""
import threading, time

from server.apps.replies import Told

OUTAGE_FILE = "outage.json"
WRITES = {"send", "send_file", "send-file", "progress", "react", "edit"}   # what people in the chats see of the agent. Not skip, claim or status
# As the bot says it, and as another bot says it about this one, to an owner who never opened its chat (tell_owner's other)
BACK = ("🟢 I was disconnected, and now I'm connected again. All good.", "🟢 It was disconnected, and now it's connected again. All good.")
ANSWERS = ("🟢 I'm answering again. All good.", "🟢 It's answering again. All good.")


class Outage:
    def __init__(self, bot):
        self.t, self.lock = bot, threading.Lock()   # lock: one message at a time
        self.last = bot.R.state.read_json(OUTAGE_FILE, {})   # asked with every tool call: kept here

    def _save(self, **changes):
        with self.t.R.state.editing(OUTAGE_FILE) as r: r.update(changes); self.last = dict(r)
        self.t.keep_state()   # a message we forgot can't be edited

    @property
    def down(self): return bool(self.last.get("down"))
    @property
    def at(self): return self.last.get("at", 0)
    @property
    def hushed(self): return self.down and bool(self.last.get("hushed"))
    @property
    def told(self): return bool(self.last)
    @property
    def editable(self): return bool(self.last.get("id"))
    @property
    def repeats(self):
        """Whether another alert would be about the same outage as the last."""
        return self.told and not self.last.get("over")

    def next_is_new(self):
        """The agent wrote in a chat (WRITES), or was set up again: what comes next is another outage."""
        if self.repeats:
            with self.t.R.state.editing(OUTAGE_FILE) as r: r["over"] = True; self.last = dict(r)

    def forget(self): self.last = {}   # another agent has the bot: its file goes with the rest of the state (Bot._let_go)

    def tell(self, text, other=None, ask="", buttons=None, new=True):
        """The agent stopped. other: the same as another bot says it. ask: a question under it, answered with buttons, rows of (label, key).
        new=False: it's too soon for a new message, so only the last one is edited, if there is one (hushed: a new one is still due).
        Returns a Told; its edited says that there's no new message."""
        words = {"text": text, "other": other or text, "ask": ask, "buttons": [[list(b) for b in row] for row in buttons or []]}   # as JSON gives it back
        with self.lock:
            was = self.last; due = was.get("over") or was.get("hushed")   # a new message, as soon as it may be one
            if was and (not due or not new):
                same = was["down"] and was["words"] == words; edited = same or self._edit(words, down=True)
                if edited or not new:
                    if not same: self._save(words=words, down=True, answered=False, at=time.time())
                    if self.hushed != bool(due or not edited): self._save(hushed=bool(due or not edited))
                    return Told(was["way"], was["id"], edited=True)
            if not new: return Told()
            more = {**({"other": _join(other, ask)} if other else {}), **({"buttons": buttons} if buttons else {})}
            told = self.t.tell_owner(_join(text, ask), **more)
            if told and was.get("down"): self._edit(dict(was["words"], text=BACK[0], other=BACK[1], buttons=[]), down=False)   # it was back in between
            if told: self._save(way=told.way, id=told.id, words=words, at=time.time(), down=True, over=False, hushed=False, answered=False)
            return told

    def back(self, words=BACK, new=False):
        """It's good again, and the message says so. new: say it in a new message where the last can't be edited, or isn't known (an
        older version sent it). Returns whether that's done: False when Telegram didn't take it now, so try again later."""
        with self.lock:
            was = self.last
            if was and not was["down"]: return True
            done = bool(was) and self._edit(dict(was["words"], text=words[0], other=words[1]), down=False)
            if done is None: return False
            if not done and new: self.t.tell_owner(words[0], other=words[1])
            if was and (done or new or was["id"]): self._save(down=False, hushed=False, at=time.time())   # else it still says the old (WhatsApp)
            return True

    def answered(self, way, message):
        """The owner answered the question: it doesn't come back with "all good"."""
        if self.last.get("way") == way and str(self.last.get("id")) == str(message): self._save(answered=True)

    def _edit(self, words, down):
        """Edit the last message. True, False (it can't be edited), or None (not now)."""
        was = self.last; asks = words["buttons"] if down or not was.get("answered") else None
        if not was["id"]: return False
        text = _join(words["text" if was["way"] == "bot" else "other"], words["ask"] if asks else "")
        return self.t.edit_notice(was["way"], was["id"], text, asks)


def _join(text, ask): return f"{text}\n\n{ask}" if ask else text
