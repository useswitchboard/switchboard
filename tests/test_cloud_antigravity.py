"""Switchboard Cloud with Antigravity, offline: its sign-in is told by its callback, on the computer and in the cloud, and a
chat runs the bot as Grok Build's does (test_cloud_grokbuild.py), with its own name, prompts and bell."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signin  # noqa: E402
from inside import _post, wait_for  # noqa: E402
from listening import JSON, ListeningChat  # noqa: E402

LOCAL_CB, CLOUD_CB = "https://antigravity.google/oauth-callback", "https://antigravity.google.com/oauth/callback"


class TestCloudAntigravity(ListeningChat, unittest.TestCase):
    platform, path = "antigravity", "/mcp"

    def sign_in(self, cb=CLOUD_CB):
        return super().sign_in("Antigravity", "antigravity-mark.svg", cb)

    def approve(self, page):
        """The person picks their bot in Telegram -> where the browser goes next."""
        lg = {"nonce": page.split("start=login_")[1].split('"')[0], "page": page.split("p=")[1].split('"')[1]}
        signin.say(self.base, self.tg, 52, f"/start login_{lg['nonce']}")
        for verb in ("ok", "go"): signin.tap(self.base, self.tg, 52, f"{verb}:{lg['nonce']}:3001")
        return signin.poll(self.base, lg)["go"]

    def test_both_callbacks(self):
        for cb in (LOCAL_CB, CLOUD_CB):
            self.assertEqual(signin.platform_of(self.app, self.sign_in(cb)), "antigravity")

    def test_end_to_end(self):
        self.tok = self.sign_in()
        wait_for(lambda: self.tg.by("3001", "setMyName") and self.tg.by("3001", "setMyProfilePhoto"), "its name and picture")
        self.assertEqual(self.tg.by("3001", "setMyName")[-1]["name"], "Antigravity")
        said = [self.rpc("initialize", {"protocolVersion": "2025-11-25"})["instructions"], json.dumps(self.rpc("tools/list")["tools"]),
                self.call("prompt", name="setup")[0]]
        self.assertTrue(self.call("listen")[0].startswith("NO_CHAT_ID"))
        out, cmd = self.listen(chat_id="otter7")
        self.assertTrue(out.startswith("LISTENING @bot3001\n"), out[:80]); said.append(out)
        self.assertIn('write only: "@bot3001 is ready, and this chat answers it from now on.', out)
        for text in said:
            text = re.sub(r"(?m)^Getting one:.*$", "", text)   # the greeting names every agent
            for other in ("Grok", "cursor", "bc-", "{{", "AwaitShell", "subscribe_timer"): self.assertNotIn(other, text)
        self.assertIn("Model flash_lite", out); self.assertIn("IsDaemon false", out); self.assertIn("-lt 500 ]", cmd); self.assertNotIn(self.tok, out)
        self.assertEqual(self.t.status(), "Antigravity listening 🟢")

        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())
        self.message("hello"); self.assertEqual(self.done(p), "WAKE")
        self.assertIn("hello", self.call("messages")[0]); self.assertEqual(self.call("messages")[0], "NO ACTIONS")
        self.assertTrue(self.call("send", bot="@bot3001", chat="52", text="Hi Ann!")[0].startswith("sent"))
        p = self.wait(cmd); self.message("/status"); time.sleep(1.2); self.assertIsNone(p.poll())
        self.assertIn("One Antigravity chat answers", json.dumps(self.tg.calls)); p.kill(); p.communicate()

        # one chat at a time, and a stop is told once
        self.assertEqual(json.loads(self.call("listen", chat_id="heron2")[0].split(" ", 1)[1])["session"], "an Antigravity chat")
        _, second = self.listen(chat_id="heron2", take_over=True)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(re.search(r"http://[^\"]+", cmd).group(0))
        self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}
        self.t._watchdog_tick(); self.t._watchdog_tick()
        self.assertEqual(sum("Antigravity stopped listening" in m["text"] for m in self.tg.by("3001", "sendMessage")), 1)
        self.t.disconnect(); self.assertFalse(self.t.ready()); self.assertIsNone(self.t.antigravity.bell)

    def test_a_chat_on_the_computer(self):
        self.tok = self.sign_in(LOCAL_CB)
        self.assertTrue(self.call("listen", on_computer=True)[0].startswith("NO_CHAT_ID"))
        out = self.call("listen", chat_id="otter7", on_computer=True)[0]
        self.assertTrue(out.startswith("LISTENING"), out[:80]); self.assertIn("You run on my computer", out)
        self.assertIn("@bot3001 is ready, and this chat answers it from now on, while your computer is on", out)
        self.assertNotIn("flash_lite", out); self.assertNotIn("$SECONDS", out); self.assertIn("with BypassSandbox true, IsDaemon false", out); self.assertIsNone(self.t.antigravity.RENEW_S)   # one command, no helper
        self.message("/status"); wait_for(lambda: "One Antigravity chat on your computer" in json.dumps(self.tg.calls), "where it runs")
        away = lambda: (setattr(self.t, "last_poll", time.time() - 3600), setattr(self.t, "watch", {"since": 0}), self.t._watchdog_tick(), self.t._watchdog_tick())
        told = lambda: [m["text"] for m in self.tg.by("3001", "sendMessage") if "Antigravity isn't answering" in m["text"]]
        away(); self.assertEqual(told(), [])   # a computer sleeps every night: nothing waits, so nothing is said
        self.message("hello"); wait_for(self.t.batch_waits, "the message"); away()
        self.assertEqual(len(told()), 1); self.assertIn("with Antigravity open", told()[0]); self.assertIn('choose the "Yes, and always allow" that ends with "in this conversation"', told()[0]); self.assertNotIn("Grok", told()[0])
        got = self.call("messages")[0]; self.assertIn("hello", got); self.assertNotIn("NEXT WAKE", got)
        # it took the message, and stopped on a permission card: nobody is at the computer to see it
        with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_alerted"] = 0
        self.message("and now?"); wait_for(self.t.batch_waits, "the message"); self.assertIn("and now?", self.call("messages")[0])
        away(); self.assertEqual(len(told()), 1)   # it may still be working on it
        typ = self.t.R.config.TYP; key = os.path.join(typ, os.listdir(typ)[0]); os.utime(key, (time.time() - 3600,) * 2)
        away(); self.assertEqual(len(told()), 2); self.assertEqual(os.listdir(typ), [])   # and no "Still working…" goes on

    def test_a_long_quiet_wait_gets_a_new_helper(self):
        self.tok = self.sign_in(); _, cmd = self.listen(chat_id="otter7")
        self.t.antigravity.asked = time.time() - 13 * 3600
        self.assertEqual(self.done(self.wait(cmd)), "WAKE"); self.assertEqual(self.call("messages")[0], "NO ACTIONS")
        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll()); p.kill(); p.communicate()

    def test_a_second_copy_of_the_command_replaces_the_first(self):
        """A helper once started the command again at each "still running" notice: the older copy ends, and the chat goes on."""
        self.tok = self.sign_in(); out, cmd = self.listen(chat_id="otter7")
        self.assertIn("without NotificationTimeoutSeconds", out)
        asked = self.t.antigravity.gen
        first = self.wait(cmd); wait_for(lambda: self.t.antigravity.gen > asked, "the first copy"); second = self.wait(cmd)
        self.assertEqual(self.done(first), "REPLACED"); self.assertIsNone(second.poll())
        self.message("hello"); self.assertEqual(self.done(second), "WAKE")

    def test_a_message_during_a_move_is_for_the_new_chat(self):
        """The person signed in from a new chat, and it doesn't listen yet: the old one, still waiting, isn't woken."""
        self.app.grokbuild.HOLD = 60   # one open request throughout, as in real use: a move between two of them is told as STOP only after two minutes
        self.tok = self.sign_in(); _, cmd = self.listen(chat_id="otter7"); old = self.wait(cmd)
        self.tok = self.sign_in(LOCAL_CB); wait_for(self.t.reconnecting, "the move")
        self.message("hello"); time.sleep(2); self.assertIsNone(old.poll())
        _, cmd = self.listen(chat_id="heron2"); self.assertEqual(self.done(old), "STOP")
        self.assertEqual(self.done(self.wait(cmd)), "WAKE"); self.assertIn("hello", self.call("messages")[0])

    def test_the_wait_ends_by_itself(self):
        from server.agents.grokbuild import command
        out = subprocess.run(command("http://127.0.0.1:1/", 1), shell=True, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout, "AGAIN\n")
        self.assertIn("-m $((560-SECONDS)) ", command("http://127.0.0.1:1/", 500))   # one request for all of it, and under 10 minutes

    def test_the_script_signs_in_and_calls_the_tools(self):
        """What the setup page says, with the script as the server serves it: no connector, and no code to paste."""
        self.assertIn("https://cloud.test/setup-antigravity.md", urllib.request.urlopen(self.base + "/setup.md").read().decode())
        page = urllib.request.urlopen(self.base + "/setup-antigravity.md").read().decode()
        self.assertIn("mkdir -p ~/.switchboard-cloud/cloud.test && curl -fsS https://cloud.test/antigravity/sb", page)
        ask = "Should I set it up here anyway?"
        self.assertLess(page.index(ask), page.index("sb login`"))   # a "no" must come before the bot leaves the chat it's in
        self.assertLess(page.index("sb login wait"), page.index("[Sign in to Switchboard]"))   # the link is the turn's last line: the app hides the rest
        home = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, home); path = os.path.join(home, "sb")
        with open(path, "wb") as f: f.write(urllib.request.urlopen(self.base + "/antigravity/sb").read())
        def sb(*args, stdin="", at="/home/antigravity"):
            # the server says it's https://cloud.test: the script reaches it at its real address, and signs in as if there
            code = "import sys, runpy, urllib.request as u; o = u.urlopen; b = sys.argv[1]\n" \
                   "def f(r, **k): r.full_url = r.full_url.replace('https://cloud.test', b); return o(r, **k)\n" \
                   "u.urlopen = f; sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')"
            return subprocess.run([sys.executable, "-c", code, self.base, path, *args], input=stdin, capture_output=True, text=True, timeout=60, env={**os.environ, "HOME": at})
        self.assertEqual(sb("bots").stdout, "NEEDS_LOGIN: run sb login\n")
        sb("login"); pending = os.path.join(home, "pending.json")   # a link nobody used is given up, so the chat doesn't wait forever
        with open(pending) as f: p = json.load(f)
        with open(pending, "w") as f: json.dump(dict(p, at=1), f)
        self.assertEqual(sb("login", "wait").stdout, "EXPIRED\n"); self.assertFalse(os.path.exists(pending))
        link = sb("login").stdout.strip(); self.assertTrue(link.startswith("LINK https://cloud.test/authorize?"), link)
        page = urllib.request.urlopen(link[5:].replace("https://cloud.test", self.base)).read().decode()
        self.assertIn("to connect Antigravity", page)
        go = self.approve(page); self.assertTrue(go.startswith("https://cloud.test/antigravity/signed-in?"), go)
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a): return None
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.build_opener(Stay).open(go.replace("https://cloud.test", self.base))
        self.assertEqual(e.exception.headers["Location"], "https://cloud.test/antigravity/connected")   # no code on the page shown
        self.assertEqual(sb("login", "wait").stdout, "SIGNED_IN\n"); self.assertEqual(sb("login").stdout, "SIGNED_IN\n")
        self.assertEqual(os.stat(os.path.join(home, "login.json")).st_mode & 0o777, 0o600)
        self.assertEqual(sorted(os.listdir(home)), ["lock", "login.json", "sb"])
        self.assertIn("@bot3001", sb("bots").stdout); self.assertIn("listen:", sb("tools").stdout)
        self.assertIn("~/.switchboard-cloud/cloud.test/sb", sb("prompt").stdout)
        self.assertTrue(sb("listen", '{"chat_id": "otter7"}', at=home).stdout.startswith("ON_COMPUTER"))   # its person is asked first
        sb("listen", '{"chat_id": "otter7"}'); self.assertIn("LISTENING @bot3001", sb("listen", '{"chat_id": "otter7"}').stdout)
        self.message("hello"); self.assertIn("hello", sb("messages").stdout)
        out = sb("send", "-", stdin=json.dumps({"bot": "@bot3001", "chat": "52", "text": "It's $5, `Ann`"}))
        self.assertTrue(out.stdout.startswith("sent"), out)
        self.assertIn("$5", json.dumps(self.tg.calls))
        with open(os.path.join(home, "login.json")) as f: d = json.load(f)
        old = d["access"]; d["exp"] = 0
        with open(os.path.join(home, "login.json"), "w") as f: json.dump(d, f)
        self.assertIn("@bot3001", sb("bots").stdout)   # refreshed
        with open(os.path.join(home, "login.json")) as f: self.assertNotEqual(json.load(f)["access"], old)

    def test_a_held_sign_in_is_only_for_who_has_its_state(self):
        ask = lambda s: json.loads(_post(self.base + "/antigravity/code", json.dumps({"state": s}).encode(), JSON)[2])
        self.assertEqual(ask("x" * 43), {}); self.assertEqual(ask(""), {})
        self.assertFalse(signin.hold_code(self.app, "code=nope&state=" + "x" * 43)); self.assertEqual(ask("x" * 43), {})
        signin.hold_code(self.app, "error=access_denied&state=" + "y" * 43)
        self.assertEqual(ask("y" * 43), {"error": "refused"}); self.assertEqual(ask("y" * 43), {})   # once

    def test_a_bell_is_its_own_sides(self):
        self.tok = self.sign_in(); _, cmd = self.listen(chat_id="otter7")
        url = re.search(r"http://[^\"]+", cmd).group(0)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(url.replace("/antigravity/", "/grok-build/"))


if __name__ == "__main__": unittest.main()
