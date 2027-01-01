"""The one message that tells a bot's owner that its agent stopped. Every alert of that kind goes through here, whatever the agent and
the reason, so all of them follow the same rules:

* It comes from the bot itself (Bot.tell_owner), so its owner sees at once which bot it's about.
* An outage gets one message, and notifies once. It is told anew only when the agent wrote in a chat since the last one, or was set up again
  (next_is_new). Until then nothing that goes on in the background, such as a computer that connects and is gone again, makes a new message.
* The message is edited when what it says is no longer true (back), and edited again when the agent stops again (tell). An edit makes
  no sound, and what the owner reads is always how it is now.
* The next outage's message takes the place of the one before, which is deleted.
* A question in it keeps its buttons, also when all is good again, until the owner answers it. Then the message itself says what
  their answer means (tapped).

Where a message can't be edited (WhatsApp, or it was deleted), the next one is new, unless the last still stands and says the same.

State in outage.json: "way" and "id" (where the last message is, Told), "words" (what tell got), "back" (what it says once it's over), "at" (when it
last changed), "down" (it says that the agent stopped), "over" (next_is_new), "hushed" (see tell), "answered", "shown" (the keys of its buttons now)."""
import threading, time

from server.apps.replies import Told

OUTAGE_FILE = "outage.json"
WRITES = {"send", "send_file", "send-file", "progress", "react", "edit"}   # what people in the chats see of the agent. Not skip, claim or status
BACK = "🟢 I was disconnected, and now I'm connected again. All good."
ANSWERS = "🟢 I'm answering again. All good."   # for an agent that got its messages all along, and did nothing


class Outage:
    def __init__(self, bot):
        self.t, self.lock = bot, threading.Lock()   # lock: one message at a time
        st = bot.R.state; self.last = st.read_json(OUTAGE_FILE, {})   # asked with every tool call: kept here
        r = {} if self.last else st.read_json(st.ROUTER, {})
        if r.get("alert_msg"):   # as an older version kept it
            self.last = {"way": "bot", "id": r["alert_msg"], "words": {"text": "", "ask": "", "buttons": []}, "at": 0, "down": bool(r.get("alert_open")), "over": True}

    def _save(self, **changes):
        with self.t.R.state.editing(OUTAGE_FILE) as r:
            if not r: r.update(self.last)
            r.update(changes); self.last = dict(r)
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

    def forget(self):
        """Another agent has the bot, or another message took this one's place. Returns the id of the one in the bot's own chat."""
        was, self.last = self.last, {}
        with self.t.R.state.editing(OUTAGE_FILE) as r: r.clear()
        with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r.pop("alert_msg", None); r.pop("alert_open", None)
        return was.get("id") if was.get("way") == "bot" else None

    def tell(self, text, ask="", buttons=None, back=BACK, new=True, remind=False):
        """The agent stopped. ask: a question under it, answered with buttons, rows of (label, key). back: what it says once that's over.
        new=False: it's too soon for a new message, so only the last one is edited, if there is one (hushed: a new one is still due).
        remind: a new message in any case, as it asks something new of them, or somebody waits. Returns a Told; its edited says that there's no new message."""
        words = {"text": text, "ask": ask, "buttons": [[list(b) for b in row] for row in buttons or []]}   # as JSON gives it back
        with self.lock:
            was = self.last; due = remind or was.get("over") or was.get("hushed")   # a new message, as soon as it may be one
            if was and (not due or not new):
                same = was["down"] and was["words"] == words; edited = same or self._edit(words, down=True)
                if edited or not new:
                    if not same: self._save(words=words, back=back, down=True, answered=False, shown=_keys(words["buttons"]), at=time.time())
                    if self.hushed != bool(due or not edited): self._save(hushed=bool(due or not edited))
                    return Told(was["way"], was["id"], edited=True)
            if not new: return Told()
            told = self.t.tell_owner(_join(text, ask), **({"buttons": buttons} if buttons else {}))
            if told:
                self._replaced(was, told)
                self._save(way=told.way, id=told.id, words=words, back=back, at=time.time(), down=True, over=False, hushed=False, answered=False, shown=_keys(words["buttons"]))
            return told

    def _replaced(self, was, told):
        """The new message is there: the one before goes. One that can't be deleted doesn't say any more that the agent stopped, and asks nothing."""
        if not was.get("id") or was["way"] == told.way == "bot" and self.t.take_back(was["id"]): return
        if was["down"] or was.get("shown"): self.t.edit_notice(was["way"], was["id"], was.get("back", BACK) if was["down"] else was["words"]["text"], [])

    def back(self, text=None, new=False):
        """It's good again, and the message says so. new: say it in a new message where the last can't be edited, or isn't known (an
        older version sent it). Returns whether that's done: False when Telegram didn't take it now, so try again later."""
        with self.lock:
            was = self.last; text = text or was.get("back", BACK)
            if was and not was["down"]: return True
            words = dict(was["words"], text=text) if was else None
            done = bool(was) and self._edit(words, down=False)
            if done is None: return False
            if not done and new: self.t.tell_owner(text)
            if was and (done or new or was["id"]): self._save(words=words, down=False, hushed=False, at=time.time(), **({"shown": []} if was.get("answered") else {}))   # else it still says the old (WhatsApp)
            return True

    def tapped(self, way, message, key):
        """The owner tapped a button in this message. What Bot.on_alert_answer makes of it takes the message's place: a text, or (text,
        buttons). Returns None for a message that isn't the alert any more, and False for a button that's gone from it (tapped twice)."""
        with self.lock:
            was = self.last
            if was.get("way") != way or str(was.get("id")) != str(message): return None
            if key not in was.get("shown", []): return False
            self._save(answered=True, shown=[])
        said = self.t.on_alert_answer(self.t, key) or was["words"]["text"]; text, buttons = (said, []) if isinstance(said, str) else said
        with self.lock:
            if self.t.edit_notice(way, message, text, buttons) is not True: self.t.tell_owner(text); return True
            self._save(shown=_keys(buttons))
        return True

    def _edit(self, words, down):
        """Edit the last message. True, False (it can't be edited), or None (not now)."""
        was = self.last; asks = words["buttons"] if down or not was.get("answered") else None
        if not was["id"]: return False
        return self.t.edit_notice(was["way"], was["id"], _join(words["text"], words["ask"] if asks else ""), asks)


def _join(text, ask): return f"{text}\n\n{ask}" if ask else text


def _keys(buttons): return [key for row in buttons or [] for _, key in row]
