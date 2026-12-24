"""Telegram messages by polling, for a server with no public address: a loop asks Telegram for new updates (getUpdates)
and gives each one to TelegramBot.take_update, as the webhook does (server/apps/telegram/bot.py).
* The place it has reached is kept in the bot's state folder after every update, so a restart goes on from there.
* One poller per bot. On one computer a lock in the state folder sees to that (claim). Anywhere else Telegram does: it
  answers 409 when another program gets the bot's messages. Then polling stops, the log says so once, and it's tried again.
* The bot's token is in every address it calls, so an error is never logged as it is: only what Telegram answered, or
  the error's kind (_failed).
"""
import fcntl, os, re, threading, time, urllib.error

from server.config import no_network

PLACE = "poll.json"   # {"bot": its id, "next": the first update not handled yet, "at": when that was written}
LOCK = "poll.lock"
TOKEN = re.compile(r"\d+:[\w-]+", re.ASCII)
HOLD_S = 15       # how long Telegram keeps a call open while nothing is new: less than api.py's CALL_TIMEOUT
AGAIN_S = 5       # the wait before an update that couldn't be delivered is tried again
RETRY_S = 30      # the wait after a 409 or a refused token, and the longest one after any other failure
REPORT_S = 120    # another failure is logged once it has lasted this long: most are over by the next try
STOP_S = 10       # how long stop() waits for the update being handled
STEADY_S = 75     # trouble is over once polling has worked this long. More than RETRY_S: two servers that keep taking the
#                   bot from each other would else both say so again at every turn
QUIET_S = 3 * 86400   # a place this old is no use (_from): Telegram keeps an update for a day, and numbers them anew after a quiet week

CONFLICT = ("another program is getting this bot's messages, and Telegram gives them to one at a time. Polling stopped here. "
            "It starts again by itself once the other program is gone")
WEBHOOK = ("Telegram sends this bot's messages to another server (a webhook was set for it). Polling stopped here. It starts again "
           "by itself once that webhook is gone, or when this server is restarted")
REFUSED = "Telegram doesn't accept this bot's token: it was replaced, or the bot was deleted. Polling goes on once this server has the new one"


class Taken(Exception):
    """Another server on this computer already gets this bot's messages."""


class Poller:
    """One bot's polling, from its TelegramBot's start() to its stop()."""

    def __init__(self, bot):
        self.bot = bot
        self._lock = None      # the open lock file, while this poller holds it
        self._wake = threading.Event()   # ends a wait early: stop(), or a new token
        self._busy = threading.RLock()   # held while an update is handled and its place is kept (stop waits for it)
        self._next, self._at = 0, 0.0    # the place, as in PLACE
        self._said = None      # the trouble the log was last told about
        self._bad = self._good = None    # when the calls started to fail, or to work again
        self._fails = 0

    def claim(self):
        """Take the bot for this server, or raise Taken. First of all in start(): a second server must not touch it."""
        C = self.bot.R.config
        # typed in by hand, it may hold a space or a line break: Python's error for such an address would show all of it
        if not TOKEN.fullmatch(C.TOKEN): raise ValueError("this isn't a Telegram bot token: copy it again from @BotFather")
        if self._lock: return
        f = open(os.path.join(C.STATE, LOCK), "a")
        try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)   # the system lets go of it when the process ends, however it ends
        except OSError:
            f.close(); raise Taken("another Switchboard server on this computer already gets this bot's messages: stop that one first") from None
        self._lock = f

    def start(self):
        """Remove the bot's webhook (while one is set, Telegram refuses getUpdates) and poll. What waits at Telegram is
        kept. Raises when Telegram can't be reached: nothing has started then, and start() can be called again."""
        self.bot.R.messenger.call("deleteWebhook")
        try:
            d = self.bot.R.state.read_json(PLACE, {})
            if d.get("bot") == self.bot.id: self._next, self._at = int(d["next"]), float(d["at"])
        except Exception: pass   # unreadable: from the first update that Telegram still has
        if self.bot.stopped: self._release(); return   # stopped while it was starting
        self._thread = threading.Thread(target=self._run, daemon=True); self._thread.start()

    def wake(self):
        """The bot has a new token: ask with it now, not after the wait that the old one's refusal began."""
        self._wake.set()

    def stop(self):
        """Once the bot is stopped: no update is begun any more, and when this returns another poller can have the bot. A call
        still open at Telegram ends by itself within HOLD_S: what it brings stays with Telegram, for the next poller."""
        self._wake.set()
        if self._busy.acquire(timeout=STOP_S):   # an update being handled: its place is kept first, or it would come twice
            self._busy.release(); self._release()   # one that takes longer: the loop lets go of the bot when it's done with it

    def _release(self):
        f, self._lock = self._lock, None
        if f: f.close()

    def _run(self):
        try:
            while not self.bot.stopped:
                try: wait = self._turn()
                except Exception as e: wait = self._failed(e)
                if wait: self._wake.wait(wait); self._wake.clear()
        finally: self._release()

    def _turn(self):
        """One call to Telegram, and the updates it brings. Returns how long to wait before the next one."""
        bot, R = self.bot, self.bot.R
        api = R.config.API
        try: got = R.messenger.call("getUpdates", offset=self._from(), timeout=HOLD_S, allowed_updates="[]").get("result") or []
        except Exception:
            if bot.stopped or api != R.config.API: return 0   # the next poller ended this call, or a new token did: no trouble
            raise
        self._worked()
        with self._busy:
            if bot.stopped: return 0
            with bot.update_lock: R.handler.migrations_first(got)
        for u in got:
            with self._busy:
                if bot.stopped: return 0
                if bot.take_update(u) >= 500: return AGAIN_S   # the place stays, so it comes again, and the ones after it
                self._keep(u["update_id"] + 1)
        return 0

    def _from(self):
        """The update to ask for: the first one not handled yet. After QUIET_S without any, 0: the first one Telegram has.
        None that was handled can come back by then, and after a quiet week a new one may have a lower number than ours:
        asking from ours would throw it away."""
        return self._next if time.time() - self._at < QUIET_S else 0

    def _keep(self, n):
        self._next, self._at = n, time.time()   # first here: if the file can't be written, this server still goes on from it
        self.bot.R.state.write_json(PLACE, {"bot": self.bot.id, "next": n, "at": int(self._at)})

    # ------------------------------------------------------------ what the log is told
    def _worked(self):
        now = time.time()
        self._good, self._bad, self._fails = self._good or now, None, 0
        if self._said and now - self._good >= STEADY_S: self._said = None; self.bot.log("getting messages from Telegram again")

    def _failed(self, e):
        """Tell the log what's wrong, once and without the token. Returns how long to wait before the next call."""
        now = time.time()
        self._good, self._bad = None, self._bad or now; self._fails += 1
        code, why = (e.code, getattr(e, "description", "") or "") if isinstance(e, urllib.error.HTTPError) else (None, type(e).__name__)
        if code == 409: self._say(WEBHOOK if "webhook" in why.lower() else CONFLICT); return RETRY_S
        if code in (401, 404): self._say(REFUSED); return RETRY_S
        if now - self._bad >= REPORT_S and not no_network(e):   # no network: reach.py says so, for every bot at once
            self._say(f"no messages from Telegram for {REPORT_S // 60} minutes, still trying ({f'HTTP {code} {why}'.strip() if code else why})")
        return min(5 * self._fails, RETRY_S)

    def _say(self, text):
        if text != self._said: self._said = text; self.bot.log(text)
