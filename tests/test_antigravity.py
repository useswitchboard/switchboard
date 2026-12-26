"""Antigravity as a bot's agent: a chat that runs the bot, in the cloud (with a helper that waits) or on its person's computer. It
works as Grok Build's does (test_grokbuild.py), with its own name, prompts and bell. Its sign-in, and the script that its chats
sign in with, are the hosted service's."""
import json, os, re, signal, subprocess, time, unittest, urllib.error, urllib.request

import setups
from inside import wait_for
from setups import BOT, CLAIM, KEY, OWNER


class TestAntigravity(setups.OwnBot, unittest.TestCase):
    AGENT, ENV = "grokbuild", {"CLOUD_GROKBUILD_HOLD_S": "1", "CLOUD_GROKBUILD_LATE_S": "1"}

    def loaded(self):   # setup doesn't offer Antigravity on a server of your own: it needs the hosted sign-in
        self.app.PLATFORM, self.app.AGENT = "antigravity", "Antigravity"; self.app.OWNER["platform"] = "antigravity"

    def setUp(self):
        super().setUp(); self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]

    def listen(self, **args):
        """The chat listens -> (the result, the command it waits with, pointed at this test's server)."""
        out = self.call("listen", **args)
        return out, re.search(r"`(bash -c '.*?')`", out).group(1).replace("https://cloud.test", self.base)

    def wait(self, cmd):
        """The chat's waiting command, run as the chat runs it."""
        p = subprocess.Popen("exec " + cmd, shell=True, stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(p.stdout.close); self.addCleanup(self._end, p)
        return p

    @staticmethod
    def _end(p):   # a wait outlives the test's server: it asks again until it gets an answer
        try: os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass
        p.wait()

    def done(self, p): return p.communicate(timeout=15)[0].strip()

    def test_end_to_end(self):
        wait_for(lambda: self.tg.by(BOT, "setMyName") and self.tg.by(BOT, "setMyProfilePhoto"), "its name and picture")
        self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "Antigravity")
        said = [self.mcp("initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"],
                json.dumps(self.mcp("tools/list")["result"]["tools"]), self.call("prompt", name="setup")]
        self.assertTrue(self.call("listen").startswith("NO_CHAT_ID"))
        out, cmd = self.listen(chat_id="otter7")
        self.assertTrue(out.startswith("LISTENING @bot3001\n"), out[:80]); said.append(out)
        self.assertIn('write only: "@bot3001 is ready, and this chat answers it from now on.', out)
        for text in said:
            text = re.sub(r"(?m)^Getting one:.*$", "", text)   # the greeting names every agent
            for other in ("Grok", "cursor", "bc-", "{{", "AwaitShell", "subscribe_timer", "CHOOSE"): self.assertNotIn(other, text)
        self.assertIn("Model flash_lite", out); self.assertIn("IsDaemon false", out); self.assertIn("-lt 500 ]", cmd); self.assertNotIn(KEY, out)
        self.assertEqual(self.t.status(), "Antigravity listening 🟢")

        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())
        self.dm(OWNER, "hello"); self.assertEqual(self.done(p), "WAKE")
        self.assertIn("hello", self.call("messages")); self.assertEqual(self.call("messages"), "NO ACTIONS")
        self.assertTrue(self.call("send", bot="@bot3001", chat=str(OWNER), text="Hi Ann!").startswith("sent"))
        p = self.wait(cmd); self.dm(OWNER, "/status"); time.sleep(1.2); self.assertIsNone(p.poll())
        self.assertIn("One Antigravity chat answers", json.dumps(self.tg.calls))

        # one chat at a time, and a stop is told once
        self.assertEqual(json.loads(self.call("listen", chat_id="heron2").split(" ", 1)[1])["session"], "an Antigravity chat")
        self.listen(chat_id="heron2", take_over=True)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(re.search(r"http://[^\"]+", cmd).group(0))
        self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}
        self.t._watchdog_tick(); self.t._watchdog_tick()
        self.assertEqual(sum("Antigravity stopped listening" in m["text"] for m in self.tg.by(BOT, "sendMessage")), 1)
        self.t.disconnect(); self.assertFalse(self.t.ready()); self.assertIsNone(self.t.antigravity.bell)

    def test_a_chat_on_the_computer(self):
        self.assertTrue(self.call("listen", on_computer=True).startswith("NO_CHAT_ID"))
        out = self.call("listen", chat_id="otter7", on_computer=True)
        self.assertTrue(out.startswith("LISTENING"), out[:80]); self.assertIn("You run on my computer", out)
        self.assertIn("@bot3001 is ready, and this chat answers it from now on, while your computer is on", out)
        self.assertNotIn("flash_lite", out); self.assertNotIn("$SECONDS", out); self.assertIn("with BypassSandbox true, IsDaemon false", out)
        self.assertIsNone(self.t.antigravity.RENEW_S)   # one command, no helper
        self.dm(OWNER, "/status"); wait_for(lambda: "One Antigravity chat on your computer" in json.dumps(self.tg.calls), "where it runs")
        away = lambda: (setattr(self.t, "last_poll", time.time() - 3600), setattr(self.t, "watch", {"since": 0}), self.t._watchdog_tick(), self.t._watchdog_tick())
        told = lambda: [m["text"] for m in self.tg.by(BOT, "sendMessage") if "Antigravity isn't answering" in m["text"]]
        away(); self.assertEqual(told(), [])   # a computer sleeps every night: nothing waits, so nothing is said
        self.dm(OWNER, "hello"); wait_for(self.t.batch_waits, "the message"); away()
        self.assertEqual(len(told()), 1); self.assertIn("with Antigravity open", told()[0]); self.assertNotIn("Grok", told()[0])
        self.assertIn('choose the "Yes, and always allow" that ends with "in this conversation"', told()[0])
        got = self.call("messages"); self.assertIn("hello", got); self.assertNotIn("NEXT WAKE", got)
        # it took the message, and stopped on a permission card: nobody is at the computer to see it
        with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_alerted"] = 0
        self.dm(OWNER, "and now?"); wait_for(self.t.batch_waits, "the message"); self.assertIn("and now?", self.call("messages"))
        away(); self.assertEqual(len(told()), 1)   # it may still be working on it
        typ = self.t.R.config.TYP; key = os.path.join(typ, os.listdir(typ)[0]); os.utime(key, (time.time() - 3600,) * 2)
        away(); self.assertEqual(len(told()), 2); self.assertEqual(os.listdir(typ), [])   # and no "Still working…" goes on

    def test_a_long_quiet_wait_gets_a_new_helper(self):
        _, cmd = self.listen(chat_id="otter7")
        self.t.antigravity.asked = time.time() - 13 * 3600
        self.assertEqual(self.done(self.wait(cmd)), "WAKE"); self.assertEqual(self.call("messages"), "NO ACTIONS")
        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())

    def test_a_second_copy_of_the_command_replaces_the_first(self):
        """A helper once started the command again at each "still running" notice: the older copy ends, and the chat goes on."""
        out, cmd = self.listen(chat_id="otter7")
        self.assertIn("without NotificationTimeoutSeconds", out)
        asked = self.t.antigravity.gen
        first = self.wait(cmd); wait_for(lambda: self.t.antigravity.gen > asked, "the first copy"); second = self.wait(cmd)
        self.assertEqual(self.done(first), "REPLACED"); self.assertIsNone(second.poll())
        self.dm(OWNER, "hello"); self.assertEqual(self.done(second), "WAKE")

    def test_the_wait_ends_by_itself(self):
        from server.agents.grokbuild import command
        out = subprocess.run(command("http://127.0.0.1:1/", 1), shell=True, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout, "AGAIN\n")
        self.assertIn("-m $((560-SECONDS)) ", command("http://127.0.0.1:1/", 500))   # one request for all of it, and under 10 minutes

    def test_a_chats_session(self):
        """What the bot's session is called when a chat calls listen: how a chat with several bots finds its own again."""
        from server.connector.bot_tools import setup_session
        for args in ({"chat_id": "otter7"}, {"chat_id": "otter7", "on_computer": True}):
            self.call("listen", take_over=True, **args)
            self.assertEqual(self.t.router_state(setup_session("listen", args, "antigravity"))[0], "this", args)
        self.assertIsNone(setup_session("listen", {}, "antigravity"))
        self.assertEqual(setup_session("listen", {"chat_id": "bc-1"}, "grokbuild"), "grokbuild:bc-1")

    def test_a_bell_is_its_own_sides(self):
        _, cmd = self.listen(chat_id="otter7")
        url = re.search(r"http://[^\"]+", cmd).group(0); self.assertIn("/antigravity/bell/", url)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(url.replace("/antigravity/", "/grok-build/"))


if __name__ == "__main__": unittest.main()
