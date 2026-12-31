"""Telegram messages by polling (server/apps/telegram/poll.py), for a server with no public address, against the fake
Telegram: one person's bot, set up as with the webhook, whose messages the server asks for. The fake keeps an update until
the bot asks for a later one, and answers 409 to a call that another one ends, as Telegram does."""
import contextlib, io, json, os, socket, struct, subprocess, sys, tempfile, threading, time, traceback, types, unittest

import inside
import setups
from inside import _post
from setups import BOT, CLAIM, OWNER

TOKEN = f"{BOT}:token-of-{BOT}"


def wait_for(cond, what): return inside.wait_for(cond, what, timeout=40)   # a busy computer is slow


class TestTelegramPolling(setups.OwnBot, unittest.TestCase):
    TG = setups.RotatingTG

    def loaded(self):
        self.sent, self.lines = [], []
        self.app.log = lambda *a: self.lines.append(" ".join(map(str, a)))
        self.poll = sys.modules["server.apps.telegram.poll"]; self.poll.RETRY_S = self.poll.AGAIN_S = 0.2

    # ------------------------------------------------------------ helpers
    def update(self, text, uid=OWNER):
        self.n += 1
        self.sent.append({"update_id": self.n, "message": {"message_id": self.n, "date": int(time.time()), "text": text,
                          "chat": {"id": uid, "type": "private"}, "from": {"id": uid, "first_name": "U"}}})
        return self.sent[-1]

    def dm(self, uid, text): self.tg.push(BOT, self.update(text, uid))   # and don't wait for the bot to take it

    def set_up(self):
        self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]; wait_for(t.owner, "the owner")
        wait_for(lambda: any("Almost there" in p["text"] for p in self.tg.by(BOT, "sendMessage")), "the answer to /start")   # one set up before it gets none
        self.call("router_setup", session_id="session_A"); return t

    def got(self, t):
        """What the agent was given, in order."""
        if not os.path.exists(t.R.tools.INBOX): return []
        with open(t.R.tools.INBOX) as f: return [json.loads(line).get("text") for line in f]

    def gets(self, t, *texts): wait_for(lambda: self.got(t) == list(texts), f"the agent to get {texts}")

    def asks(self): return [p for p in self.tg.by(BOT, "getUpdates") if p.get("timeout") == str(self.poll.HOLD_S)]

    def elsewhere(self, method, token=TOKEN, **p):
        """Another program calls Telegram with this bot's token."""
        return _post(f"http://127.0.0.1:{self.tg.server_address[1]}/bot{token}/{method}", "&".join(f"{k}={v}" for k, v in p.items()).encode())

    def another(self, t):
        """The bot on a second server on this computer: the same state folder."""
        b = self.app.TelegramBot(BOT, TOKEN, t.dir, self.app.log, "poll"); self.addCleanup(b.stop); return b

    def ended(self, t): t.poller._thread.join(40); self.assertFalse(t.poller._thread.is_alive(), "the loop still runs")

    def off(self):
        """Before the server started: the bot is stopped, and Telegram doesn't hold a call of it any longer."""
        t = self.app.BOTS[BOT]; self.app.stop_bot(BOT); self.elsewhere("getUpdates"); self.ended(t); self.tg.calls.clear()

    def told(self, part): return [x for x in self.lines if part in x]

    # ------------------------------------------------------------ tests
    def a_round(self):
        """A message, what the agent gets of it, and its answer: (what the agent read, what the person sees, how)."""
        t = self.set_up(); before = len(self.tg.calls)
        self.dm(OWNER, "What's the time?")
        read = self.call("next_events", mcp_tool_timeout="2400000"); self.call("send", chat=str(OWNER), text="Noon")
        return read, [p["text"] for p in self.tg.chat(BOT, OWNER).values()], {m for b, m, p in self.tg.calls[before:] if b == BOT and "chat_id" in p}

    def test_a_round_is_the_same_as_by_webhook(self):
        polled = self.a_round(); how = [m for b, m, _ in self.tg.calls if b == BOT]
        self.assertIn("What's the time?", polled[0]); self.assertEqual(polled[1][-1], "Noon")
        self.assertNotIn("setWebhook", how); self.assertLess(how.index("deleteWebhook"), how.index("getUpdates"))
        self.assertEqual(self.asks()[0]["allowed_updates"], "[]")   # every kind of update that the webhook gets
        self.tearDown(); self.setUp(); self.by_webhook()
        self.assertEqual(self.a_round(), polled)
        self.assertEqual(self.tg.by(BOT, "getUpdates"), []); self.assertTrue(self.tg.by(BOT, "setWebhook"))
        self.assertFalse([f for f in os.listdir(self.app.BOTS[BOT].dir) if f.startswith("poll")])

    def by_webhook(self):
        """The bot again, new, on a server that Telegram can reach."""
        fit_out = self.app.accounts.fit_out
        def and_no_poller(t): t.poller = types.SimpleNamespace(claim=lambda: None); fit_out(t); t.poller = None
        self.app.TELEGRAM, self.app.accounts.fit_out = "webhook", and_no_poller; self.anew()
        def dm(uid, text):
            self.assertEqual(self.post(self.update(text, uid)), 200)
        self.dm = dm

    def post(self, u, cut=None):
        """Telegram calls the webhook with this update. Returns the HTTP status. cut: this event ends the call before the answer."""
        t = self.app.BOTS[BOT]; body = json.dumps(u).encode(); secret = {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"}
        if not cut: return _post(f"{self.base}/tg/{BOT}/{t.webhook_path}", body, secret)[0]
        s = socket.create_connection(self.srv.server_address)
        s.sendall("\r\n".join([f"POST /tg/{BOT}/{t.webhook_path} HTTP/1.1", "Host: x", f"Content-Length: {len(body)}", *(f"{k}: {v}" for k, v in secret.items()), "", ""]).encode() + body)
        self.assertTrue(cut.wait(40)); s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); s.close()

    def held(self, t):
        """From now on the bot holds an update until `go`; `begun` says that it has one."""
        begun, go, handle = threading.Event(), threading.Event(), t.R.handler.handle
        def slow(u): begun.set(); go.wait(40); handle(u)
        t.R.handler.handle = slow; return begun, go

    def test_a_webhook_call_that_ended_before_the_answer_repeats_nothing(self):
        """Telegram didn't hear that the update was handled, so it sends it again: to this server, or to the next one."""
        self.by_webhook(); t = self.set_up(); begun, go = self.held(t); one = self.update("one")
        self.post(one, cut=begun); go.set(); self.gets(t, "one"); wait_for(lambda: self.told("client went away before the answer"), "the cut")
        self.assertEqual(self.post(one), 200); self.assertEqual(self.got(t), ["one"])
        t = self.restart(); self.assertEqual(self.post(one), 200); self.dm(OWNER, "two"); self.assertEqual(self.got(t), ["one", "two"])
        self.assertEqual(len(self.told("came again")), 2, self.lines)
        # after a quiet week Telegram numbers the updates anew, and may use an old number again
        t._handled = [[n, at - 8 * 86400] for n, at in t._handled]; again = {**self.update("much later"), "update_id": one["update_id"]}
        self.assertEqual(self.post(again), 200); self.assertEqual(self.got(t), ["one", "two", "much later"])

    def test_a_webhook_update_that_comes_again_while_it_is_handled(self):
        """The others wait for how the first one ends. When that couldn't deliver it, the next one does."""
        self.by_webhook(); t = self.set_up(); sink, left = t.R.events.EMIT_SINK, [0]
        def down(d, u):
            if left[0]: left[0] -= 1; raise t.R.events.DeliveryError("down")
            return sink(d, u)
        t.R.events.set_emit(down)
        for text, fails, codes in (("one", 0, [200, 200, 200]), ("two", 1, [200, 200, 500])):
            begun, go = self.held(t); u, got = self.update(text), []; left[0] = fails
            calls = [threading.Thread(target=lambda: got.append(self.post(u))) for _ in range(3)]
            calls[0].start(); self.assertTrue(begun.wait(40)); calls[1].start(); calls[2].start(); calls[1].join(0.5); go.set()
            for c in calls: c.join(40)
            self.assertEqual(sorted(got), codes)
        self.assertEqual(self.got(t), ["one", "two"])

    def test_a_restart_repeats_nothing_and_loses_nothing(self):
        t = self.set_up(); self.dm(OWNER, "one"); self.dm(OWNER, "two"); self.gets(t, "one", "two")
        t.stop(); self.tg.queue[BOT] = []; self.tg.push(BOT, *self.sent)   # it went down before Telegram heard what was handled
        self.dm(OWNER, "three")   # and this came meanwhile
        t = self.restart(); self.gets(t, "one", "two", "three")
        # stopped in the middle of what one call brought: the update being handled is finished, the next one is left
        begun, go, handle = threading.Event(), threading.Event(), t.R.handler.handle
        def slow(u):
            if u["message"]["text"] == "five": begun.set(); go.wait(30)
            handle(u)
        t.R.handler.handle = slow
        self.tg.push(BOT, *map(self.update, ("four", "five", "six"))); self.assertTrue(begun.wait(40))
        stopping = threading.Thread(target=t.stop); stopping.start(); stopping.join(0.3); self.assertTrue(stopping.is_alive())
        go.set(); stopping.join(40); self.ended(t); self.assertEqual(self.got(t), ["one", "two", "three", "four", "five"])
        t = self.restart(); self.dm(OWNER, "seven"); self.gets(t, "one", "two", "three", "four", "five", "six", "seven")

    def test_what_could_not_be_delivered_comes_again_in_order(self):
        t = self.set_up(); sink, left = t.R.events.EMIT_SINK, [2]
        def down(d, u):
            if left[0]: left[0] -= 1; raise t.R.events.DeliveryError("down")
            return sink(d, u)
        t.R.events.set_emit(down); self.tg.push(BOT, self.update("one"), self.update("two")); self.gets(t, "one", "two")
        self.assertEqual(left, [0])

    def test_a_group_that_moved_is_known_before_its_messages(self):
        """Telegram may list the new supergroup's first message before the one that says the group became it."""
        t = self.set_up(); did, handle, migrate = [], t.R.handler.handle, t.R.handler.migrate
        t.R.handler.handle = lambda u: did.append(u["message"]["text"]) or handle(u)
        t.R.handler.migrate = lambda *a, **k: did.append("moved") or migrate(*a, **k)
        first, says = self.update("hi all"), self.update("")
        first["message"]["chat"] = says["message"]["chat"] = {"id": -1009, "type": "supergroup", "title": "G"}
        says["message"]["migrate_from_chat_id"] = -9; self.tg.push(BOT, first, says)
        wait_for(lambda: "hi all" in did, "the message"); self.assertLess(did.index("moved"), did.index("hi all"))

    def test_another_program_polls_the_bot(self):
        t = self.set_up(); gone = threading.Event()
        def other():
            while not gone.is_set(): self.elsewhere("getUpdates", timeout=1)
        th = threading.Thread(target=other); th.start(); n = len(self.asks())
        try: wait_for(lambda: len(self.asks()) >= n + 4, "it to be tried again and again")
        finally: gone.set(); th.join(10)
        self.poll.STEADY_S = 0; self.dm(OWNER, "hello"); self.gets(t, "hello")
        wait_for(lambda: self.told("from Telegram again"), "the log to say that it's over")
        self.assertEqual(len(self.told("another program is getting this bot's messages")), 1, self.lines)
        self.assertEqual(len(self.told("from Telegram again")), 1); self.assertFalse(self.told("Traceback"), self.lines)
        def again(): self.elsewhere("getUpdates"); return len(self.told("another program is getting this bot's messages")) > 1
        wait_for(again, "the log to say it once more: it's a new trouble")

    def test_another_server_sets_a_webhook(self):
        t = self.set_up(); self.elsewhere("setWebhook", url="https://other.test/")
        wait_for(lambda: self.told("a webhook was set for it"), "the log to say why it's silent"); self.dm(OWNER, "hello")
        self.elsewhere("deleteWebhook"); self.gets(t, "hello"); self.assertEqual(len(self.told("Polling stopped here")), 1, self.lines)

    def test_it_stops_asking_after_a_409_and_stop_ends_the_wait(self):
        t = self.set_up(); self.poll.RETRY_S = 3600; wait_for(self.asks, "its first call")
        def ended(): self.elsewhere("getUpdates"); return self.told("another program")
        wait_for(ended, "the 409"); n = len(self.asks()); time.sleep(0.5); self.assertEqual(len(self.asks()), n)
        t.stop(); self.ended(t)

    def test_after_stop_the_next_server_has_the_bot(self):
        """At once, though Telegram still holds the stopped one's call: what that one brings, a message or a 409, is nothing to it."""
        t = self.set_up(); n = len(self.asks()); self.dm(OWNER, "one"); self.gets(t, "one"); wait_for(lambda: len(self.asks()) > n, "its next call")
        t0 = time.time(); t.stop(); self.assertLess(time.time() - t0, self.poll.HOLD_S / 2)
        self.dm(OWNER, "two"); self.ended(t); self.assertEqual(self.got(t), ["one"])
        n = len(self.asks()); t2 = self.restart(); self.gets(t2, "one", "two"); wait_for(lambda: len(self.asks()) > n + 1, "a call with nothing to bring")
        t2.stop(); t3 = self.restart(); self.ended(t2); self.dm(OWNER, "three"); self.gets(t3, "one", "two", "three")
        self.assertFalse(self.told("Polling stopped"), self.lines); self.assertEqual(self.tg.by(BOT, "setWebhook"), [])

    def test_a_second_server_on_this_computer_is_refused(self):
        t = self.set_up(); n = len(self.tg.calls); real, C = t.R.config.API, self.poll
        second = self.another(t); second.R.config.API = real.replace(BOT, "9009")   # the fake lists its calls under another bot
        with self.assertRaisesRegex(C.Taken, "another Switchboard server on this computer"): second.start("")
        self.assertEqual([c for c in self.tg.calls[n:] if c[0] == "9009"], [])   # it did nothing to the bot
        self.dm(OWNER, "hello"); self.gets(t, "hello")
        # one that crashed is not in the way: the system lets go of its lock
        t.stop(); hold = "import fcntl, sys; f = open(sys.argv[1], 'a'); fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); sys.stdin.read()"
        crashed = subprocess.Popen([sys.executable, "-c", hold, os.path.join(t.dir, C.LOCK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (crashed.kill(), crashed.wait(), crashed.stdin.close(), crashed.stdout.close()))
        self.assertEqual(crashed.stdout.readline(), b"held\n")
        with self.assertRaises(C.Taken): second.start("")
        crashed.kill(); crashed.wait(); second.R.config.API = real; second.start(""); self.dm(OWNER, "again"); self.gets(second, "hello", "again")

    def test_a_stopped_bot_is_free_at_once(self):
        """Also one that was stopped before it had started. The test holds on to the lock's files, so it's never Python's
        cleaning up that closes one."""
        t = self.set_up(); held, files, C = t.poller._lock, [], self.poll; second, third = self.another(t), self.another(t)
        C.open = lambda *a: files.append(open(*a)) or files[-1]
        wait_for(lambda: any(int(p["offset"]) == self.n + 1 for p in self.asks()), "its next call")   # on its way when the bot stops, it would count below
        with self.assertRaises(C.Taken): second.poller.claim()
        self.assertTrue(files[-1].closed)   # one that keeps trying doesn't pile them up
        t.stop(); second.poller.claim(); self.assertTrue(held.closed)
        second.stop(); n = len(self.asks()); second.start(""); third.poller.claim(); self.assertEqual(len(self.asks()), n)

    def test_an_update_that_takes_too_long_keeps_the_bot(self):
        """stop() doesn't wait for it forever, but no other server has the bot before it's done: it would get it again."""
        t = self.set_up(); self.poll.STOP_S = 0.1; begun, go, handle = threading.Event(), threading.Event(), t.R.handler.handle
        t.R.handler.handle = lambda u: (begun.set(), go.wait(40), handle(u)); self.addCleanup(go.set)
        self.dm(OWNER, "one"); self.assertTrue(begun.wait(40)); t.stop(); second = self.another(t)
        with self.assertRaises(self.poll.Taken): second.poller.claim()
        go.set(); self.ended(t); second.start(""); self.dm(OWNER, "two"); self.gets(second, "one", "two")

    def test_a_new_token(self):
        t = self.set_up(); self.dm(OWNER, "one"); self.gets(t, "one"); new = f"{BOT}:rotated"; self.tg.current[BOT] = new
        def refused(): self.elsewhere("getUpdates", new); return self.told("doesn't accept this bot's token")
        wait_for(refused, "the old token to be refused"); self.poll.RETRY_S = 3600; n = t.poller._fails
        wait_for(lambda: t.poller._fails > n, "the long wait"); self.assertEqual(len(self.told("doesn't accept")), 1)
        self.assertTrue(t.set_token(new, self.app.PUBLIC))   # and it doesn't wait any longer
        self.dm(OWNER, "two"); self.gets(t, "one", "two")
        first = next(p for p in self.tg.with_token(new, "getUpdates") if p.get("timeout") == str(self.poll.HOLD_S))
        self.assertEqual(int(first["offset"]), self.sent[-2]["update_id"] + 1)   # from where the old one was
        before = len(self.told("another program"))   # refused() may have ended a call of the old token, which says so too
        def taken(): self.elsewhere("getUpdates", new); return len(self.told("another program")) > before
        wait_for(taken, "a 409"); n = len(self.asks())   # and the next long wait is one again
        for _ in range(2): time.sleep(0.2); self.elsewhere("getUpdates", new)   # a call that's open would end, and another follow
        time.sleep(0.2); self.assertEqual(len(self.asks()), n)
        self.assertEqual(self.tg.by(BOT, "setWebhook"), [])

    def test_a_place_that_no_longer_counts(self):
        """After a quiet week Telegram numbers a bot's updates anew, maybe lower: they aren't taken for handled ones. Nor by
        another bot's place, or one that can't be read."""
        t = self.set_up(); at, seen = int(time.time()), []
        for place in ({"bot": BOT, "next": 10 ** 9, "at": at - 8 * 86400}, {"bot": "77", "next": 10 ** 9, "at": at}, {"bot": BOT}, "?"):
            wait_for(lambda: not self.tg.queue.get(BOT), "Telegram to hear that the last one was handled")   # else it comes again
            self.app.BOTS[BOT].stop(); t.R.state.write_json(self.poll.PLACE, place); t = self.restart()
            seen.append(f"after {place}"); self.dm(OWNER, seen[-1]); self.gets(t, *seen)
        t.stop(); self.assertEqual(t.R.state.read_json(self.poll.PLACE)["next"], self.sent[-1]["update_id"] + 1)

    def test_a_first_call_that_fails(self):
        self.off(); self.tg.refuse = {"getUpdates"}; self.app.accounts.start_bots(); wait_for(lambda: len(self.asks()) > 2, "more tries")
        self.tg.refuse = (); self.dm(OWNER, "/start"); wait_for(lambda: self.told("update 101:"), "the message")

    def test_a_start_that_telegram_cut_short(self):
        self.off(); self.app.START_RETRY_S = (0.05,); self.tg.refuse, self.tg.retry_after = {"deleteWebhook"}, 1   # a 429: it goes away
        self.app.accounts.start_bots(); wait_for(lambda: len(self.tg.by(BOT, "deleteWebhook")) > 2, "more tries")
        self.assertEqual(self.asks(), []); self.tg.refuse = (); wait_for(self.asks, "it to poll")
        self.dm(OWNER, "/start"); wait_for(lambda: self.told("update 101:"), "the message"); self.assertEqual(self.tg.by(BOT, "setWebhook"), [])

    def test_the_token_is_never_told(self):
        t = self.set_up(); self.poll.REPORT_S = 0; err, C, real = io.StringIO(), t.R.config, t.R.config.API
        def said(sign):
            def ended(): self.elsewhere("getUpdates"); return self.told(sign) or sign in err.getvalue()   # a call that's open ends
            wait_for(ended, sign)
        with contextlib.redirect_stderr(err):
            for api, sign in ((f"http://127.0.0.1:1/bot{TOKEN}/", "Telegram unreachable"), (f"{C.BASE}/bot{TOKEN} /", "InvalidURL"),
                              (f"nowhere/bot{TOKEN}/", "ValueError"), (f"{C.BASE}/bot{BOT}:old/", "doesn't accept this bot's token")):
                self.tg.current[BOT] = TOKEN; C.API = api; said(sign)
            C.API = real; self.poll.STEADY_S = 0; self.dm(OWNER, "hello"); self.gets(t, "hello"); said("another program")
            self.tg.refuse = {"deleteWebhook"}; self.restart(); wait_for(lambda: self.told("start failed"), "a start that fails")   # with its traceback
        self.assertNotIn("token-of", "\n".join(self.lines) + err.getvalue())
        with self.assertRaises(OSError) as e: t.R.messenger.call("deleteWebhook")
        self.assertNotIn("token-of", f"{e.exception!r} {vars(e.exception)} {e.exception.url}")   # Python's own has the whole address

    def test_a_token_typed_wrong(self):
        """Python's error for an address with a space or a line break in it shows the whole address."""
        err = io.StringIO()
        for typed in ("6001:made up", "6001:made\nup", "made-up", ""):
            bot = self.app.TelegramBot("6001", typed, tempfile.mkdtemp(), self.app.log, "poll")
            with contextlib.redirect_stderr(err), self.assertRaisesRegex(ValueError, "BotFather") as e: bot.start("")
            self.assertNotIn("made", "".join(traceback.format_exception_only(type(e.exception), e.exception)) + err.getvalue())
        self.assertEqual([c for c in self.tg.calls if c[0] == "6001"], [])
        with self.assertRaisesRegex(ValueError, "webhook or poll"): self.app.TelegramBot("6001", TOKEN, tempfile.mkdtemp(), self.app.log, "pol")


if __name__ == "__main__":
    unittest.main()
