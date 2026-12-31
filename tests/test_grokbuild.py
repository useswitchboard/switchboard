"""Grok Build as a bot's agent: a chat that runs the bot, in the cloud or on its person's computer. Its bell (wake, wait or
stop), the very command it waits with, its messages, and moving the bot."""
import http.client, json, os, re, subprocess, time, unittest, unittest.mock, urllib.error, urllib.request

import setups
from inside import wait_for
from setups import BOT, CLAIM, KEY, OWNER


class TestGrokBuild(setups.OwnBot, unittest.TestCase):
    AGENT, ENV = "grokbuild", {"CLOUD_GROKBUILD_HOLD_S": "1"}

    def setUp(self):
        super().setUp(); self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]

    def listen(self, **args):
        """The chat listens -> (the result, the command it waits with, pointed at this test's server)."""
        out = self.call("listen", **{"chat_id": "bc-1234", **args})
        if out.startswith("TELL_FIRST"): out = self.call("listen", **{"chat_id": "bc-1234", **args})
        return out, re.search(r"`(bash -c '.*?')`", out).group(1).replace("https://cloud.test", self.base)

    def wait(self, cmd):
        """The chat's waiting command, run as the chat runs it."""
        return subprocess.Popen("exec " + cmd, shell=True, stdout=subprocess.PIPE, text=True)

    def done(self, p): return p.communicate(timeout=15)[0].strip()

    def test_end_to_end(self):
        wait_for(lambda: self.tg.by(BOT, "setMyName") and self.tg.by(BOT, "setMyProfilePhoto"), "its name and picture")
        self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "Grok Build")
        init = self.mcp("initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
        self.assertIn("Grok Build", init); self.assertNotIn("Grok Bot", init)
        tools = self.mcp("tools/list")["result"]["tools"]
        self.assertEqual({x["name"] for x in tools}, {"send", "progress", "skip", "claim", "edit", "react", "fetch_image", "fetch_file",
                                                      "set_group_description", "prompt", "listen", "messages", "bots", "add_bot"})
        self.assertNotIn("Grok Bot", json.dumps(tools))
        self.assertTrue(self.ucall(None, "webhook_key")[1])   # Grok Bot's
        setup = self.call("prompt", name="setup")
        self.assertIn("Switchboard listen", setup); self.assertNotIn("{{", setup)
        self.assertTrue(self.call("messages").startswith("STOP"))   # nothing runs the bot yet

        out, cmd = self.listen()
        self.assertTrue(out.startswith("LISTENING @bot3001\n"), out[:80])
        self.assertNotIn("{{", out)
        rest = [ln for ln in out.splitlines() if not ln.startswith("Getting one: ")]; self.assertEqual(len(rest), len(out.splitlines()) - 1)   # that line lists every agent
        self.assertNotIn("Grok Bot", "\n".join(rest)); self.assertIn("https://cloud.test/setup.md", out)
        self.assertNotIn(KEY, out)
        self.assertTrue(self.t.ready()); self.assertIn('"state": "live"', self.call("bots"))
        self.assertTrue(any(m["text"].startswith("🟢 I'm ready") for m in self.tg.by(BOT, "sendMessage")))
        self.assertEqual(self.t.status(), "Grok Build listening 🟢")

        # it waits through more than one bell request, and a message ends the wait at once
        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())
        t0 = time.time(); self.dm(OWNER, "hello"); self.assertEqual(self.done(p), "WAKE"); self.assertLess(time.time() - t0, 3)
        self.assertEqual(self.done(self.wait(cmd)), "WAKE")   # until the chat takes them
        out = self.call("messages")
        self.assertIn('CHAT 50 "U" OWNER', out); self.assertIn("hello", out)
        self.assertEqual(self.call("messages"), "NO ACTIONS")
        self.assertTrue(self.call("send", bot="@bot3001", chat=str(OWNER), text="Hi Ann!").startswith("sent"))

        # /status is answered in code, names the chat, and wakes nothing
        p = self.wait(cmd); self.dm(OWNER, "/status"); time.sleep(1.2); self.assertIsNone(p.poll())
        self.assertIn("https://cursor.com/agents/bc-1234", json.dumps(self.tg.calls))
        self.dm(OWNER, "bye"); self.assertEqual(self.done(p), "WAKE")

    def test_the_bell_says_only_whether_to_wake(self):
        _, cmd = self.listen()
        url = re.search(r"http://[^\"]+", cmd).group(0)
        get = lambda u: urllib.request.urlopen(u).read().lstrip(b".")
        self.assertEqual(get(url), b"wait\n")
        self.dm(OWNER, "a secret"); wait_for(lambda: get(url) == b"wake\n", "the wake")
        with self.assertRaises(urllib.error.HTTPError) as e: get(url[:-3] + "xyz")
        self.assertEqual(e.exception.code, 404)

    def test_one_request_waits_for_long(self):
        """A quiet bot's chat keeps one request open: a dot now and then, and the word when a message comes. It ends at once when
        the chat's command goes away, and when a newer server runs the bots."""
        _, cmd = self.listen()
        self.assertIn("--speed-time 90", cmd)
        url = re.search(r"http://[^\"]+", cmd).group(0); gb = self.app.grokbuild
        with unittest.mock.patch.multiple(gb, HOLD=60, BEAT=1):
            r = urllib.request.urlopen(url); t0 = time.time()
            self.assertEqual(r.read(4 * 64), b"." * 256); self.assertLess(time.time() - t0, 6)
            self.dm(OWNER, "hello"); self.assertEqual(r.read().lstrip(b"."), b"wake\n"); self.assertIn("hello", self.call("messages"))
            r = urllib.request.urlopen(url); r.read(1); r.close(); time.sleep(2.5)
            self.t.last_poll = 5; time.sleep(1.5); self.assertEqual(self.t.last_poll, 5)   # nobody listens any more
            r = urllib.request.urlopen(url); self.app.HANDED_OVER.set()
            try:
                t0 = time.time(); self.assertEqual(r.read().lstrip(b"."), b"wait\n"); self.assertLess(time.time() - t0, 3)
            finally: self.app.HANDED_OVER.clear()

    def test_what_a_proxy_and_curl_see_of_a_bell_that_waits(self):
        """Dots at once, and again only every BEAT, so curl doesn't take the line for dead. Nothing on the way may keep the
        answer or hold it back. It ends with its connection, also for an app that would send its next request on it."""
        _, cmd = self.listen(); path = re.search(r"http://[^/]+([^\"]+)", cmd).group(1); gb = self.app.grokbuild
        with unittest.mock.patch.multiple(gb, HOLD=4, BEAT=3):
            c = http.client.HTTPConnection(self.base.split("//")[1], timeout=10); self.addCleanup(c.close); t0 = time.time()
            c.request("GET", path); r = c.getresponse()
            self.assertEqual({k: r.headers[k] for k in ("Content-Type", "Cache-Control", "X-Accel-Buffering", "Connection")},
                             {"Content-Type": "text/plain", "Cache-Control": "no-store", "X-Accel-Buffering": "no", "Connection": "close"})
            self.assertEqual(r.read(64), b"." * 64); self.assertLess(time.time() - t0, 1.5)
            self.assertEqual(r.read(), b"." * 64 + b"wait\n"); self.assertLess(time.time() - t0, 8)

    def test_a_new_timer_before_the_old_one_expires(self):
        """Grok Build removes a chat's timer after 7 days: a quiet chat is woken once before that, and told to set a new one."""
        out, cmd = self.listen()
        self.assertIn("unsubscribe it first", out)
        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())
        self.t.grokbuild.timer -= self.app.grokbuild.RENEW_S + 1
        self.assertEqual(self.done(p), "WAKE")
        out = self.call("messages")
        self.assertTrue(out.startswith('RENEW_TIMER: your timer "Switchboard @bot3001"'), out); self.assertTrue(out.endswith("\nNO ACTIONS"), out)
        self.assertEqual(self.call("messages"), "NO ACTIONS")   # said once
        self.assertGreater(self.t.R.state.read_json("grokbuild.json", {})["timer"], time.time() - 60)   # a restart keeps it
        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll()); p.kill(); p.communicate()

    def test_the_person_is_told_before_the_chat_listens(self):
        """A chat's first listen changes nothing and gives the message to write; the next one listens, and it isn't asked again."""
        out = self.call("listen", chat_id="bc-1234")
        self.assertTrue(out.startswith("TELL_FIRST")); self.assertIn(self.t.handle(), out)
        self.assertIsNone(self.t.grokbuild._session())
        for _ in range(2): self.assertTrue(self.call("listen", chat_id="bc-1234").startswith("LISTENING"))

    def test_a_chat_on_the_computer(self):
        """Its person says yes to the limit first. Then it listens like a cloud chat, without a timer, and every notice says
        where it runs."""
        mac = "0a1b2c3d-1111-2222-3333-444455556666"
        ask = "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Grok Build open."
        for args in ({}, {"chat_id": mac}, {"chat_id": mac, "take_over": True}, {"on_computer": True}):
            out = self.call("listen", **args)
            self.assertTrue(out.startswith("ON_COMPUTER")); self.assertIn(ask, out)
        self.assertIsNone(self.t.grokbuild._session())
        page = urllib.request.urlopen(self.base + "/setup.md").read().decode()
        self.assertIn(ask, page); self.assertIn(ask, self.call("prompt", name="setup"))

        out = self.call("listen", chat_id=mac, on_computer=True)
        self.assertIn("while your computer is on and awake, with Grok Build open", out); self.assertIn("Always Run", out)
        out, cmd = self.listen(chat_id=mac, on_computer=True)
        self.assertNotIn("subscribe_timer", out); self.assertNotIn("timer", out); self.assertIn("full_network", out); self.assertNotIn("{", out.split("The loop")[0])
        self.assertTrue(self.call("listen", chat_id=mac).startswith("LISTENING"))   # again, after "continue": it isn't asked twice
        # one command, approved once: it prints each batch's number once, and goes on through the next ones
        self.assertIn('"pattern": "^(WAKE 1|STOP)$"', out)
        p = self.wait(cmd); line = lambda: p.stdout.readline().strip()
        self.dm(OWNER, "hello"); self.assertEqual(line(), "WAKE 1"); time.sleep(1.5)
        got = self.call("messages"); self.assertTrue(got.startswith("NEXT WAKE 2\n")); self.assertIn("hello", got)
        self.dm(OWNER, "more"); self.assertEqual(line(), "WAKE 2"); self.assertIn("more", self.call("messages"))
        self.assertEqual(self.call("messages"), "NEXT WAKE 4\nNO ACTIONS")
        self.dm(OWNER, "stuck"); self.assertEqual(line(), "WAKE 4"); self.assertIsNone(p.poll())
        self.t.last_poll = 5; time.sleep(1.5); self.assertEqual(self.t.last_poll, 5)   # told and not taken: no sign of life
        self.assertIn("stuck", self.call("messages")); wait_for(lambda: self.t.last_poll > 5, "the command asking on")
        self.dm(OWNER, "/status"); wait_for(lambda: "Grok Build chat on your computer" in json.dumps(self.tg.calls), "the status")
        out = self.call("listen", chat_id="bc-1")
        self.assertTrue(out.startswith("LIVE_ELSEWHERE")); self.assertIn("a Grok Build chat on your computer", out)

        # the computer sleeps: the owner hears of it only once messages wait, once
        alerts = lambda: [m["text"] for m in self.tg.by(BOT, "sendMessage") if "It runs on your computer" in m["text"]]
        def asleep(): self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}; self.t._watchdog_tick()
        p.kill(); p.communicate(); time.sleep(1.5)   # its last request to the bell still counts as listening until it ends (1 s here)
        def next_day():
            with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_alerted"] = 0
        asleep(); self.assertEqual(alerts(), [])
        self.dm(OWNER, "anyone?"); wait_for(self.t.batch_waits, "the message"); asleep(); self.assertEqual(len(alerts()), 1)
        next_day(); asleep(); self.assertEqual(len(alerts()), 1)   # the same messages still wait: said once
        with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_alerted"] = time.time()
        self.assertIn("anyone?", self.call("messages")); self.t.last_poll = time.time(); self.t._watchdog_tick()
        shown = lambda: self.owner_sees("⚠️ Messages to this bot", "🟢 I was disconnected")
        self.t._watchdog_tick(); (now,) = shown(); self.assertTrue(now.startswith("🟢")); self.call("send", chat=str(OWNER), text="hi")
        self.dm(OWNER, "again?"); wait_for(self.t.batch_waits, "the message"); typing = lambda: os.listdir(self.t.R.config.TYP); self.assertEqual(typing(), [str(OWNER)])
        kept = []; self.t.keep_state = lambda: kept.append(1); asleep(); asleep(); self.assertEqual(len(alerts()), 1)   # too soon for another: the first one says it
        (now,) = shown(); self.assertTrue(now.startswith("⚠️")); self.assertEqual(typing(), []); self.assertTrue(kept); kept.clear()   # it isn't on it, and a restart knows what was said
        next_day(); asleep(); self.assertEqual(len(alerts()), 2); self.assertEqual([x[:2] for x in shown()], ["🟢 ", "⚠️"]); self.assertTrue(kept)
        self.assertIn("again?", self.call("messages")); self.dm(OWNER, "and now?"); wait_for(self.t.batch_waits, "the message"); asleep(); self.assertEqual(len(alerts()), 2)
        out, _ = self.listen(chat_id="bc-1")   # and it can move to the cloud
        self.assertIn("subscribe_timer", out); self.assertNotIn("full_network", out); self.assertNotIn("WAKE 5", out)

    def test_one_chat_at_a_time(self):
        _, first = self.listen()
        out = self.call("listen", chat_id="bc-5678")
        self.assertEqual(json.loads(out.split(" ", 1)[1]), {"bot": "@bot3001", "session": "https://cursor.com/agents/bc-1234"})
        self.assertEqual(self.listen()[1], first)   # the same chat again keeps its bell
        old, new = self.wait(first), self.wait(first)   # two waits of one chat: the newest counts
        time.sleep(1.5); self.assertEqual([x.poll() is None for x in (old, new)].count(True), 1)
        for x in (old, new): x.kill(); x.communicate()
        p = self.wait(first); time.sleep(0.3)
        _, second = self.listen(chat_id="bc-5678", take_over=True)
        self.assertNotEqual(first, second)
        url = re.search(r"http://[^\"]+", first).group(0)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(url)
        p.kill(); p.communicate()
        self.dm(OWNER, "who's there?"); self.assertEqual(self.done(self.wait(second)), "WAKE")

        # it stopped listening: the owner is told once where to restart it, and another chat may take the bot
        self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}
        self.t._watchdog_tick(); self.t._watchdog_tick()
        told = [m["text"] for m in self.tg.by(BOT, "sendMessage") if "Grok Build stopped listening" in m["text"]]
        self.assertEqual(len(told), 1); self.assertIn("https://cursor.com/agents/bc-5678", told[0])
        self.assertTrue(self.listen(chat_id="bc-9")[0].startswith("LISTENING"))

        self.t.disconnect()
        self.assertFalse(self.t.ready()); self.assertIsNone(self.t.grokbuild.bell)


if __name__ == "__main__":
    unittest.main()
