"""Switchboard Cloud with Grok Build, offline: signing in at its own address (its OAuth callback is Grok Bot's), and a chat
that runs the bot: its bell (wake, wait or stop), the very command it waits with, its messages, and moving the bot.
Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, json, os, re, secrets, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _post, load_app  # noqa: E402
from test_cloud_grokbot import GROK_CB, Routine, wait_for  # noqa: E402

JSON = {"Content-Type": "application/json"}


class TestCloudGrokBuild(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.hook = FakeTG(), Routine()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=tempfile.mkdtemp(),
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", RELAY_DIRECT_ALLOW_HTTP="1",
                   CLOUD_GROKBUILD_HOLD_S="1")
        os.environ.clear(); os.environ.update(env)
        self.app = app = load_app("cloud_app_grokbuild_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True); app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"
        self.mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, **JSON}
        self.manager({"update_id": 1, "managed_bot": {"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}}})
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the tenant")
        self.t = app.BOTS["3001"]; self.uid = 100

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def manager(self, upd): _post(f"{self.base}/tg-manager/{self.app.AUTH.mhook}", json.dumps(upd).encode(), self.mh)

    def message(self, text):
        self.uid += 1
        upd = {"update_id": self.uid, "message": {"message_id": self.uid, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                                  "from": {"id": 52, "first_name": "Ann"}, "text": text}}
        return _post(f"{self.base}/tg/3001/{self.t.webhook_path}", json.dumps(upd).encode(),
                     {"X-Telegram-Bot-Api-Secret-Token": self.t.webhook_secret, **JSON})[0]

    path = "/grok-build"

    def sign_in(self, agent="Grok Build", mark="grokbuild-mark.svg", back=GROK_CB, registers=GROK_CB):
        """A sign-in for this connector's address (Grok Build's own, or /mcp, Grok Bot's) -> its access token."""
        cid = json.loads(_post(f"{self.base}/register", json.dumps({"redirect_uris": [registers]}).encode(), JSON)[2])["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": back, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s", "resource": "https://cloud.test" + self.path})
        page = urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        self.assertIn(f"Plug the cord into <b>Telegram</b> to connect {agent}.", page); self.assertIn(mark, page)
        go = self.approve(page)
        self.assertTrue(go.startswith(back + "?"), go)
        st, _, tok = _post(f"{self.base}/token", urllib.parse.urlencode({
            "grant_type": "authorization_code", "code": parse_qs(urllib.parse.urlsplit(go).query)["code"][0], "client_id": cid,
            "redirect_uri": back, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200, tok)
        return json.loads(tok)["access_token"]

    def approve(self, page):
        """The person picks their bot in Telegram -> where the browser goes next."""
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.manager({"update_id": 2, "message": {"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"}})
        data = json.loads(self.tg.by("1000", "sendMessage")[-1]["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        for i, d in enumerate((data, "go:" + data[3:])):
            self.manager({"update_id": 3 + i, "callback_query": {"id": "c", "data": d, "from": {"id": 52}, "message": {"chat": {"id": 52}, "message_id": 3}}})
        return json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]

    def rpc(self, method, params=None):
        raw = _post(self.base + self.path, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                    {"Authorization": f"Bearer {self.tok}", "Accept": "application/json, text/event-stream", **JSON})[2].decode()
        return json.loads(next((l[6:] for l in raw.splitlines() if l.startswith("data: ")), raw))["result"]

    def call(self, tool, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        return r["content"][0]["text"], r.get("isError", False)

    def listen(self, **args):
        """The chat listens -> (the result, the command it waits with, pointed at this test's server)."""
        out = self.call("listen", **{"chat_id": "bc-1234", **args})[0]
        if out.startswith("TELL_FIRST"): out = self.call("listen", **{"chat_id": "bc-1234", **args})[0]
        return out, re.search(r"`(bash -c '.*?')`", out).group(1).replace("https://cloud.test", self.base)

    def wait(self, cmd):
        """The chat's waiting command, run as the chat runs it."""
        return subprocess.Popen("exec " + cmd, shell=True, stdout=subprocess.PIPE, text=True)

    def done(self, p): return p.communicate(timeout=15)[0].strip()

    def test_its_own_address(self):
        """/grok-build names its own resource, so the sign-in is Grok Build's; /mcp stays as it was."""
        for path, meta in (("/grok-build", "/grok-build"), ("/mcp", "")):
            code, h, _ = _post(self.base + path, b"{}", JSON)
            self.assertEqual(code, 401)
            self.assertIn(f'resource_metadata="https://cloud.test/.well-known/oauth-protected-resource{meta}"', str(h))
        for path, res in (("/grok-build", "grok-build"), ("/mcp", "mcp"), ("", "mcp"), ("/muse", "muse")):
            got = json.loads(urllib.request.urlopen(f"{self.base}/.well-known/oauth-protected-resource{path}").read())
            self.assertEqual(got["resource"], f"https://cloud.test/{res}")

    def test_the_desktop_app_signs_in_on_the_computer(self):
        """It registers the website's address and its own, then signs in with its own (localhost)."""
        self.sign_in(back="http://localhost:8787/callback")
        self.assertIn("the app at localhost (your computer)", json.dumps(self.tg.calls))
        for registered, back in ((GROK_CB, "http://localhost:8788/callback"), (GROK_CB, "http://localhost:8787/other"),
                                 ("https://claude.ai/api/mcp/auth_callback", "http://localhost:8787/callback")):
            cid = json.loads(_post(f"{self.base}/register", json.dumps({"redirect_uris": [registered]}).encode(), JSON)[2])["client_id"]
            q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": back, "code_challenge": "a" * 43,
                                        "code_challenge_method": "S256"})
            with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(f"{self.base}/authorize?{q}")
            self.assertEqual(e.exception.code, 400)

    def test_end_to_end(self):
        self.tok = self.sign_in()
        self.assertEqual(self.app.AUTH.platform(f"Bearer {self.tok}"), "grokbuild")
        wait_for(lambda: self.tg.by("3001", "setMyName") and self.tg.by("3001", "setMyProfilePhoto"), "its name and picture")
        self.assertEqual(self.tg.by("3001", "setMyName")[-1]["name"], "Grok Build")
        init = self.rpc("initialize", {"protocolVersion": "2025-11-25"})["instructions"]
        self.assertIn("Grok Build", init); self.assertNotIn("Grok Bot", init)
        tools = self.rpc("tools/list")["tools"]
        self.assertEqual({x["name"] for x in tools}, {"send", "progress", "skip", "claim", "edit", "react", "fetch_image", "fetch_file",
                                                      "set_group_description", "prompt", "listen", "messages", "bots", "add_bot"})
        self.assertNotIn("Grok Bot", json.dumps(tools))
        self.assertTrue(self.call("webhook_key")[1])   # Grok Bot's
        setup = self.call("prompt", name="setup")[0]
        self.assertIn("Switchboard listen", setup); self.assertNotIn("{{", setup)
        self.assertTrue(self.call("messages")[0].startswith("STOP"))   # nothing runs the bot yet

        out, cmd = self.listen()
        self.assertTrue(out.startswith("LISTENING @bot3001\n"), out[:80])
        self.assertNotIn("{{", out); self.assertNotIn("Grok Bot", out); self.assertIn("https://cloud.test/setup.md", out)
        self.assertNotIn(self.tok, out)
        self.assertTrue(self.t.ready()); self.assertIn('"state": "live"', self.call("bots")[0])
        self.assertTrue(any(m["text"].startswith("🟢 I'm ready") for m in self.tg.by("3001", "sendMessage")))
        self.assertEqual(self.t.status(), "Grok Build listening 🟢")

        # it waits through more than one bell request, and a message ends the wait at once
        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())
        t0 = time.time(); self.message("hello"); self.assertEqual(self.done(p), "WAKE"); self.assertLess(time.time() - t0, 3)
        self.assertEqual(self.done(self.wait(cmd)), "WAKE")   # until the chat takes them
        out = self.call("messages")[0]
        self.assertIn('CHAT 52 "Ann" OWNER', out); self.assertIn("hello", out)
        self.assertEqual(self.call("messages")[0], "NO ACTIONS")
        self.assertTrue(self.call("send", bot="@bot3001", chat="52", text="Hi Ann!")[0].startswith("sent"))

        # /status is answered in code, names the chat, and wakes nothing
        p = self.wait(cmd); self.message("/status"); time.sleep(1.2); self.assertIsNone(p.poll())
        self.assertIn("https://cursor.com/agents/bc-1234", json.dumps(self.tg.calls))
        self.message("bye"); self.assertEqual(self.done(p), "WAKE")

    def test_the_bell_says_only_whether_to_wake(self):
        self.tok = self.sign_in(); _, cmd = self.listen()
        url = re.search(r"http://[^\"]+", cmd).group(0)
        get = lambda u: urllib.request.urlopen(u).read()
        self.assertEqual(get(url), b"wait\n")
        self.message("a secret"); wait_for(lambda: get(url) == b"wake\n", "the wake")
        with self.assertRaises(urllib.error.HTTPError) as e: get(url[:-3] + "xyz")
        self.assertEqual(e.exception.code, 404)

    def test_the_link_is_shown_before_the_wait(self):
        """The first wait for a new bot returns at once with the link to write; the next one waits."""
        self.tok = self.sign_in()
        ask = json.loads(self.call("add_bot", agent="grok-build")[0][4:])
        out = self.call("add_bot", request=ask["request"])[0]
        self.assertTrue(out.startswith("SHOW_LINK")); self.assertIn(ask["link"], out)
        self.assertTrue(self.call("add_bot", request=ask["request"])[0].startswith("WAITING"))

    def test_the_person_is_told_before_the_chat_listens(self):
        """A chat's first listen changes nothing and gives the message to write; the next one listens, and it isn't asked again."""
        self.tok = self.sign_in()
        out = self.call("listen", chat_id="bc-1234")[0]
        self.assertTrue(out.startswith("TELL_FIRST")); self.assertIn(self.t.handle(), out)
        self.assertIsNone(self.t.grokbuild._session())
        for _ in range(2): self.assertTrue(self.call("listen", chat_id="bc-1234")[0].startswith("LISTENING"))

    def test_a_chat_on_the_computer(self):
        """Its person says yes to the limit first. Then it listens like a cloud chat, without a timer, and every notice says
        where it runs."""
        self.tok = self.sign_in(); mac = "0a1b2c3d-1111-2222-3333-444455556666"
        ask = "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Grok Build open."
        for args in ({}, {"chat_id": mac}, {"chat_id": mac, "take_over": True}, {"on_computer": True}):
            out = self.call("listen", **args)[0]
            self.assertTrue(out.startswith("ON_COMPUTER")); self.assertIn(ask, out)
        self.assertIsNone(self.t.grokbuild._session())
        page = urllib.request.urlopen(self.base + "/setup.md").read().decode()
        self.assertIn(ask, page); self.assertIn(ask, self.call("prompt", name="setup")[0])
        link = re.search(r'"cursor://([^"]+)"', page).group(1)
        q = parse_qs(link.split("?")[1])
        self.assertEqual((q["name"], json.loads(base64.b64decode(q["config"][0]))), (["Switchboard Local"], {"url": "https://cloud.test/grok-build"}))

        out = self.call("listen", chat_id=mac, on_computer=True)[0]
        self.assertIn("while your computer is on and awake, with Grok Build open", out); self.assertIn("Always Run", out)
        out, cmd = self.listen(chat_id=mac, on_computer=True)
        self.assertNotIn("subscribe_timer", out); self.assertNotIn("timer", out); self.assertIn("full_network", out); self.assertNotIn("{", out.split("The loop")[0])
        self.assertTrue(self.call("listen", chat_id=mac)[0].startswith("LISTENING"))   # again, after "continue": it isn't asked twice
        # one command, approved once: it prints each batch's number once, and goes on through the next ones
        self.assertIn('"pattern": "^(WAKE 1|STOP)$"', out)
        p = self.wait(cmd); line = lambda: p.stdout.readline().strip()
        self.message("hello"); self.assertEqual(line(), "WAKE 1"); time.sleep(1.5)
        got = self.call("messages")[0]; self.assertTrue(got.startswith("NEXT WAKE 2\n")); self.assertIn("hello", got)
        self.message("more"); self.assertEqual(line(), "WAKE 2"); self.assertIn("more", self.call("messages")[0])
        self.assertEqual(self.call("messages")[0], "NEXT WAKE 4\nNO ACTIONS")
        self.message("stuck"); self.assertEqual(line(), "WAKE 4"); self.assertIsNone(p.poll())
        self.t.last_poll = 5; time.sleep(1.5); self.assertEqual(self.t.last_poll, 5)   # told and not taken: no sign of life
        self.assertIn("stuck", self.call("messages")[0]); wait_for(lambda: self.t.last_poll > 5, "the command asking on")
        self.message("/status"); wait_for(lambda: "Grok Build chat on your computer" in json.dumps(self.tg.calls), "the status")
        out = self.call("listen", chat_id="bc-1")[0]
        self.assertTrue(out.startswith("LIVE_ELSEWHERE")); self.assertIn("a Grok Build chat on your computer", out)

        # the computer sleeps: the owner hears of it only once messages wait, once, and not that it's back
        alerts = lambda: [m["text"] for m in self.tg.by("3001", "sendMessage") if "It runs on your computer" in m["text"] or "listening again" in m["text"]]
        def asleep(): self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}; self.t._watchdog_tick()
        p.kill(); p.communicate()
        def next_day():
            with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_alerted"] = 0
        asleep(); self.assertEqual(alerts(), [])
        self.message("anyone?"); wait_for(self.t.batch_waits, "the message"); asleep(); self.assertEqual(len(alerts()), 1)
        next_day(); asleep(); self.assertEqual(len(alerts()), 1)   # the same messages still wait: said once
        with self.t.R.state.editing(self.t.R.state.ROUTER) as r: r["computer_alerted"] = time.time()
        self.assertIn("anyone?", self.call("messages")[0]); self.t.last_poll = time.time(); self.t._watchdog_tick()
        self.message("again?"); wait_for(self.t.batch_waits, "the message"); asleep(); asleep(); self.assertEqual(len(alerts()), 1)
        next_day(); asleep(); self.assertEqual(len(alerts()), 2)
        out, _ = self.listen(chat_id="bc-1")   # and it can move to the cloud
        self.assertIn("subscribe_timer", out); self.assertNotIn("full_network", out); self.assertNotIn("WAKE 5", out)

    def test_one_chat_at_a_time(self):
        self.tok = self.sign_in(); _, first = self.listen()
        out = self.call("listen", chat_id="bc-5678")[0]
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
        self.message("who's there?"); self.assertEqual(self.done(self.wait(second)), "WAKE")

        # it stopped listening: the owner is told once where to restart it, and another chat may take the bot
        self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}
        self.t._watchdog_tick(); self.t._watchdog_tick()
        told = [m["text"] for m in self.tg.by("3001", "sendMessage") if "Grok Build stopped listening" in m["text"]]
        self.assertEqual(len(told), 1); self.assertIn("https://cursor.com/agents/bc-5678", told[0])
        self.assertTrue(self.listen(chat_id="bc-9")[0].startswith("LISTENING"))

        self.t.disconnect()
        self.assertFalse(self.t.ready()); self.assertIsNone(self.t.grokbuild.bell)

    def test_on_grok_bots_connector(self):
        """Both apps see one account's connectors, and their calls look the same: Grok Build says who it is. It gets a new
        bot next to Grok Bot's, and a bot that a chat takes over becomes Grok Build's."""
        self.path = "/mcp"
        self.tok = self.sign_in("Grok Bot", "grokbot-mark.svg")
        self.assertEqual(self.app.AUTH.platform(f"Bearer {self.tok}"), "grokbot"); self.assertEqual(self.t.agent, "Grok Bot")
        self.assertIn("webhook_key", self.call("prompt", name="setup")[0])   # Grok Bot, as before
        self.assertIn("Switchboard listen", self.call("prompt", name="setup", agent="grok-build")[0])
        link = json.loads(self.call("add_bot", agent="grok-build")[0][4:])["request"]
        self.assertEqual(self.app.AUTH.add_page(link)["agent"], "Grok Build")
        self.assertEqual(self.app.AUTH.add_page(json.loads(self.call("add_bot")[0][4:])["request"])["agent"], "Grok Bot")

        key = self.call("webhook_key")[0].split()[1]
        self.assertFalse(self.call("set_router_webhook", url=self.hook.url)[1])
        self.assertTrue(self.call("listen", chat_id="bc-1")[0].startswith("LIVE_ELSEWHERE"))   # Grok Bot's routine answers it
        _, cmd = self.listen(take_over=True)
        self.assertEqual((self.t.agent, self.app.AUTH.agent_of("3001")), ("Grok Build", "Grok Build"))
        self.assertEqual(self.tg.by("3001", "setMyName")[-1]["name"], "Grok Build")
        self.message("hello"); self.assertEqual(self.done(self.wait(cmd)), "WAKE")
        self.assertIn("hello", self.call("messages")[0]); self.assertEqual(self.hook.posts, [])
        self.assertTrue(self.call("send", bot="@bot3001", chat="52", text="Hi!")[0].startswith("sent"))

        # and back: Grok Bot sets it up again, and the chat's wait ends
        self.assertNotEqual(self.call("webhook_key")[0].split()[1], key)
        self.assertFalse(self.call("set_router_webhook", url=self.hook.url)[1])
        self.assertEqual((self.t.agent, self.app.AUTH.agent_of("3001")), ("Grok Bot", "Grok Bot"))
        self.assertTrue(self.call("messages")[0].startswith("STOP"))
        self.message("again"); wait_for(lambda: self.hook.posts, "the wake")


if __name__ == "__main__":
    unittest.main()
