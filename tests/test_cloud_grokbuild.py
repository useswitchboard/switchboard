"""Switchboard Cloud with Grok Build, offline: signing in at its own address (its OAuth callback is Grok Bot's), the
setup page that connects a webhook automation, wakes with the automation's own key, and the wait for a follow-up.
Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _post, load_app  # noqa: E402
from test_cloud_grokbot import GROK_CB, Routine, wait_for  # noqa: E402

KEY = "crsr_" + "k" * 40
JSON = {"Content-Type": "application/json"}


class TestCloudGrokBuild(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.hook = FakeTG(), Routine()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=tempfile.mkdtemp(),
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", RELAY_DIRECT_ALLOW_HTTP="1")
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

    def sign_in(self, agent="Grok Build", mark="grokbuild-mark.svg"):
        """A sign-in for this connector's address (Grok Build's own, or /mcp, Grok Bot's) -> its access token."""
        cid = json.loads(_post(f"{self.base}/register", json.dumps({"redirect_uris": [GROK_CB]}).encode(), JSON)[2])["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": GROK_CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s", "resource": "https://cloud.test" + self.path})
        page = urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        self.assertIn(f"Plug the cord into <b>Telegram</b> to connect {agent}.", page); self.assertIn(mark, page)
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.manager({"update_id": 2, "message": {"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"}})
        data = json.loads(self.tg.by("1000", "sendMessage")[-1]["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        for i, d in enumerate((data, "go:" + data[3:])):
            self.manager({"update_id": 3 + i, "callback_query": {"id": "c", "data": d, "from": {"id": 52}, "message": {"chat": {"id": 52}, "message_id": 3}}})
        go = json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        st, _, tok = _post(f"{self.base}/token", urllib.parse.urlencode({
            "grant_type": "authorization_code", "code": parse_qs(urllib.parse.urlsplit(go).query)["code"][0], "client_id": cid,
            "redirect_uri": GROK_CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200, tok)
        return json.loads(tok)["access_token"]

    def rpc(self, method, params=None):
        raw = _post(self.base + self.path, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                    {"Authorization": f"Bearer {self.tok}", "Accept": "application/json, text/event-stream", **JSON})[2].decode()
        return json.loads(next((l[6:] for l in raw.splitlines() if l.startswith("data: ")), raw))["result"]

    def call(self, tool, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        return r["content"][0]["text"], r.get("isError", False)

    def connect(self):
        """Through the setup page, as the person does it."""
        path = urllib.parse.urlsplit(self.call("automation", connector="Switchboard Build")[0].split()[1]).path
        code, _, out = _post(self.base + path, json.dumps({"url": self.hook.url, "header": f"Authorization: Bearer {KEY}"}).encode(), JSON)
        self.assertEqual((code, json.loads(out)), (200, {"ok": True, "bot": "@bot3001"}))
        return path

    def test_its_own_address(self):
        """/grok-build names its own resource, so the sign-in is Grok Build's; /mcp stays as it was."""
        for path, meta in (("/grok-build", "/grok-build"), ("/mcp", "")):
            code, h, _ = _post(self.base + path, b"{}", JSON)
            self.assertEqual(code, 401)
            self.assertIn(f'resource_metadata="https://cloud.test/.well-known/oauth-protected-resource{meta}"', str(h))
        for path, res in (("/grok-build", "grok-build"), ("/mcp", "mcp"), ("", "mcp"), ("/muse", "muse")):
            got = json.loads(urllib.request.urlopen(f"{self.base}/.well-known/oauth-protected-resource{path}").read())
            self.assertEqual(got["resource"], f"https://cloud.test/{res}")

    def test_end_to_end(self):
        self.tok = self.sign_in()
        self.assertEqual(self.app.AUTH.platform(f"Bearer {self.tok}"), "grokbuild")
        wait_for(lambda: self.tg.by("3001", "setMyName") and self.tg.by("3001", "setMyProfilePhoto"), "its name and picture")
        self.assertEqual(self.tg.by("3001", "setMyName")[-1]["name"], "Grok Build")
        init = self.rpc("initialize", {"protocolVersion": "2025-11-25"})["instructions"]
        self.assertIn("Grok Build", init); self.assertNotIn("Grok Bot", init)
        tools = self.rpc("tools/list")["tools"]
        self.assertEqual({x["name"] for x in tools}, {"send", "progress", "skip", "claim", "edit", "react", "fetch_image", "fetch_file",
                                                      "set_group_description", "prompt", "automation", "wait_for_more", "bots", "add_bot"})
        self.assertNotIn("Grok Bot", json.dumps(tools))
        self.assertTrue(self.call("webhook_key")[1])   # Grok Bot's
        setup = self.call("prompt", name="setup")[0]
        self.assertIn("Switchboard automation", setup); self.assertNotIn("{{", setup)

        # the page: the automation filled in, and one use
        self.assertTrue(self.call("automation")[1])   # no connector name
        out = self.call("automation", connector=" My  <Switchboard> ")[0]
        self.assertTrue(out.startswith("PAGE https://cloud.test/grok-build/3001/"), out)
        path = urllib.parse.urlsplit(out.split()[1]).path
        r = urllib.request.urlopen(self.base + path); page = r.read().decode()
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        data = page.split("prefill=")[1].split('"')[0]
        draft = json.loads(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)))
        self.assertEqual(draft["name"], "Switchboard @bot3001")
        wf = draft["workflow"]
        self.assertEqual((wf["triggers"], wf["memoryEnabled"]), ([{"webhook": {}}], False))
        self.assertEqual(wf["actions"], [{"mcp": {"server": {"name": "My <Switchboard>"}}}])
        text = wf["prompts"][0]["prompt"]
        self.assertIn('"bot": "@bot3001"', text); self.assertIn("wait_for_more", text); self.assertIn("https://cloud.test/setup.md", text)
        self.assertNotIn("{{", text); self.assertNotIn("Grok Bot", text)

        post = lambda **b: (lambda r: (r[0], json.loads(r[2])))(_post(self.base + path, json.dumps(b).encode(), JSON))
        good = {"url": self.hook.url, "header": f"Authorization: Bearer {KEY}"}
        self.assertEqual(post(**dict(good, url="https://evil.example/automations/webhook/x"))[0], 400)
        self.assertEqual(post(**dict(good, header="nope"))[0], 400)
        self.assertEqual(self.hook.posts, [])
        self.hook.status = 401
        code, out = post(**good)
        self.assertEqual(code, 400); self.assertIn("didn't accept", out["error"])
        self.assertFalse(self.t.ready())   # nothing is kept until Grok Build accepts it
        self.hook.status = 200; self.hook.posts.clear()
        self.assertEqual(post(**good), (200, {"ok": True, "bot": "@bot3001"}))
        auth, body = self.hook.posts[0]
        self.assertEqual((auth, json.loads(body)), (f"Bearer {KEY}", {"bot": "@bot3001", "check": True}))
        self.assertEqual(post(**good)[0], 404)   # once
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(self.base + path)
        self.assertEqual(e.exception.code, 404)
        self.assertTrue(self.t.ready()); self.assertIn('"state": "live"', self.call("bots")[0])
        self.assertTrue(any(m["text"].startswith("🟢 I'm ready") for m in self.tg.by("3001", "sendMessage")))

        # a message wakes the automation with its own key; /status names Grok Build and wakes nothing
        self.hook.posts.clear()
        self.assertEqual(self.message("hello"), 200)
        wait_for(lambda: self.hook.posts, "the wake")
        auth, body = self.hook.posts[0]
        self.assertEqual(auth, f"Bearer {KEY}"); self.assertIn('CHAT 52 "Ann" OWNER', json.loads(body)["answer"])
        self.assertTrue(self.call("send", bot="@bot3001", chat="52", text="Hi Ann!")[0].startswith("sent"))
        self.message("/status"); time.sleep(0.3)
        self.assertIn("Grok Build automation", json.dumps(self.tg.calls)); self.assertEqual(len(self.hook.posts), 1)

    def test_a_follow_up_goes_to_the_waiting_run(self):
        self.tok = self.sign_in(); self.connect(); self.hook.posts.clear()
        got = []
        th = threading.Thread(target=lambda: got.append(self.call("wait_for_more", bot="@bot3001")[0]), daemon=True); th.start()
        wait_for(lambda: self.t.grokbuild.waiter, "the waiting run")
        self.message("and another thing"); th.join(10)
        self.assertTrue(got and got[0].startswith("MORE {"), got)
        self.assertIn("and another thing", json.loads(got[0][5:])["answer"])
        self.assertEqual(self.hook.posts, [])   # no new run
        self.message("later")   # nobody waits any more: a new run
        wait_for(lambda: self.hook.posts, "the wake")

        # a run that went away while it waited: the message wakes a new run
        b = self.t.grokbuild; self.hook.posts.clear()
        def gone(): raise BrokenPipeError
        th = threading.Thread(target=lambda: self.assertRaises(BrokenPipeError, b.t_wait_for_more, gone), daemon=True); th.start()
        wait_for(lambda: b.waiter, "the waiting run")
        self.message("are you there?"); th.join(10)
        wait_for(lambda: self.hook.posts, "the wake after all")
        self.assertIn("are you there?", json.loads(self.hook.posts[0][1])["answer"]); self.assertIsNone(b.waiter)

    def test_on_grok_bots_connector(self):
        """Both apps see one account's connectors, and their calls look the same: Grok Build says who it is, and the bot
        becomes Grok Build's once its automation is connected."""
        self.path = "/mcp"
        self.tok = self.sign_in("Grok Bot", "grokbot-mark.svg")
        self.assertEqual(self.app.AUTH.platform(f"Bearer {self.tok}"), "grokbot"); self.assertEqual(self.t.agent, "Grok Bot")
        self.assertIn("webhook_key", self.call("prompt", name="setup")[0])   # Grok Bot, as before
        self.assertIn("Switchboard automation", self.call("prompt", name="setup", agent="grok-build")[0])
        link = json.loads(self.call("add_bot", agent="grok-build")[0][4:])["request"]
        self.assertEqual(self.app.AUTH.add_page(link)["agent"], "Grok Build")
        self.assertEqual(self.app.AUTH.add_page(json.loads(self.call("add_bot")[0][4:])["request"])["agent"], "Grok Bot")
        self.connect(); self.hook.posts.clear()
        self.assertEqual((self.t.agent, self.app.AUTH.agent_of("3001")), ("Grok Build", "Grok Build"))
        self.assertEqual(self.tg.by("3001", "setMyName")[-1]["name"], "Grok Build")
        self.message("hello"); wait_for(lambda: self.hook.posts, "the wake")
        self.assertEqual(self.hook.posts[0][0], f"Bearer {KEY}")
        self.assertTrue(self.call("send", bot="@bot3001", chat="52", text="Hi!")[0].startswith("sent"))

        # and back: Grok Bot sets it up with a key of its own
        self.call("identity", name="SB Grok")
        self.assertEqual((self.t.agent, self.app.AUTH.agent_of("3001")), ("Grok Bot", "Grok Bot"))
        key = self.call("webhook_key")[0].split()[1]
        self.assertFalse(self.call("set_router_webhook", url=self.hook.url)[1]); self.assertNotEqual(key, KEY)
        self.hook.posts.clear(); self.message("again"); wait_for(lambda: self.hook.posts, "the wake")
        self.assertTrue(self.hook.posts[0][0].startswith("t="))

    def test_a_key_is_never_reused_for_grok_bot(self):
        self.tok = self.sign_in(); self.connect()
        with self.assertRaises(ValueError): self.t.grok.t_set_router_webhook(self.hook.url)


if __name__ == "__main__":
    unittest.main()
