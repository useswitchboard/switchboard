"""Switchboard Cloud on WhatsApp, offline, against the fake Agent Platform API (tests/fake_whatsapp.py): a user pastes
their agent's key, says hi, signs Claude in with a code sent to the agent, and talks to it; then a rotated key, a
second agent, and a restart that opens the sealed keys again."""
import base64, hashlib, json, os, re, secrets, shutil, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer

from fake_whatsapp import FakeWhatsApp
from test_cloud import CB, MGR, FakeTG, _mcp, _post, load_app


def wait(cond, timeout=15, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v: return v
        time.sleep(step)
    return cond()


class TestCloudWhatsApp(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.wa, self.dir = FakeTG(), FakeWhatsApp(hold=0.5, rate_limits=False), tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=self.dir,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                   WHATSAPP_API_BASE=self.wa.base, CLOUD_KEY_SECRET="test-secret-" + "x" * 32, CLOUD_WA_CONFLICT_RETRY="1", RELAY_TIME_SCALE="0.05",
                   CLOUD_PLUGINS="fake_plugin")   # every WhatsApp test runs with a plugin on: it must change nothing
        import fake_plugin
        for x in (fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS): x.clear()
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_whatsapp")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        for t in list(self.app.BOTS.values()): t.stop()
        self.srv.shutdown(); self.wa.shutdown(); self.tg.shutdown()
        os.environ.clear(); os.environ.update(self.saved)
        shutil.rmtree(self.dir, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    def paste(self, key):
        code, _, body = _post(f"{self.base}/whatsapp/key", json.dumps({"key": key}).encode(), {"Content-Type": "application/json"})
        return code, json.loads(body)

    def status(self, page):
        return json.loads(urllib.request.urlopen(f"{self.base}/whatsapp/poll?page={page}").read())["status"]

    def texts(self, key):
        return [m["text"]["body"] for m in self.wa.sent(key) if m.get("type") == "text"]

    def said(self, key, part):
        return wait(lambda: any(part in t for t in self.texts(key)))

    def open_sign_in(self, **extra):
        _, _, reg = _post(f"{self.base}/register", json.dumps({"redirect_uris": [CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s", **extra})
        page = urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        return cid, v, nonce, pg, page

    def sign_in(self, key, cb=CB, app_name="Claude at claude.ai", agent="Claude"):
        """The connector's OAuth flow, approved by sending the page's code to the agent."""
        _, _, reg = _post(f"{self.base}/register", json.dumps({"redirect_uris": [cb]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": cb, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        code = re.search(r"Send it <b>(\d{4} \d{4})</b> in WhatsApp", page).group(1)
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.wa.say(key, code)
        self.assertTrue(self.said(key, "This code connects " + app_name))   # names the app first, then waits
        time.sleep(0.3); self.wa.say(key, "yes")
        poll = lambda: json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())
        self.assertTrue(self.said(key, f"✅ {agent} is connected to this agent"))
        res = poll(); self.assertEqual(res["status"], "approved")
        auth_code = urllib.parse.parse_qs(urllib.parse.urlsplit(res["go"]).query)["code"][0]
        _, _, tok = _post(f"{self.base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": auth_code,
                          "client_id": cid, "redirect_uri": cb, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    def tool(self, token, name, **args):
        if name == "next_events": args.setdefault("mcp_tool_timeout", "2400000")   # what the router reports on CHECK_TIMEOUT
        r = _mcp(self.base, token, "tools/call", {"name": name, "arguments": args})
        return "".join(c.get("text", "") for c in r["result"]["content"])

    # ------------------------------------------------------------ the test
    def test_onboarding_sign_in_rotation_and_a_second_agent(self):
        app, wa = self.app, self.wa
        page = urllib.request.urlopen(f"{self.base}/whatsapp").read().decode()
        self.assertIn("API key", page); self.assertIn('id="wa-steps"', page); self.assertNotIn('id="pick"', page)   # the sign-in's guide is the page
        self.assertIn("var SB = {wa: true, add: null", page)
        self.assertEqual(self.paste("not-a-key")[0], 400)

        # 1. paste the key, say hi: the tenant exists and the agent answers with the next step
        key = wa.agent(777, name="Ann")
        code, j = self.paste(key)
        self.assertEqual((code, j["status"]), (200, "waiting"))
        page = j["page"]
        time.sleep(0.3); wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(page) if self.status(page) != "waiting" else None), "connected")
        t = app.BOTS["wa777"]
        # with no agent connected yet, the next step names every agent WhatsApp can use (Muse is WhatsApp's own there)
        for text in (t._not_ready_text(), app.whatsapp_page().decode()):
            for agent in ("Claude Code", "Claude Duet", "ChatGPT", "Codex", "Dots", "Grok Bot", "Grok Build"): self.assertIn(agent, text)
            self.assertIn("Set up https://cloud.test/setup.md", text); self.assertNotIn("Muse", text)
        # a WhatsApp agent has no Telegram webhook: /tg/ for it is a plain 404
        try: urllib.request.urlopen(urllib.request.Request(f"{self.base}/tg/wa777/x", b"{}", {"Content-Type": "application/json"}))
        except urllib.error.HTTPError as e: self.assertEqual(e.code, 404)
        else: self.fail("/tg/ answered for a WhatsApp agent")
        from server.storage import persist
        self.assertEqual(persist._stores["bot:wa777"]["dir"], t.dir)   # saved to the database, so a restart keeps it
        self.assertTrue(self.said(key, "/setup.md"))
        self.assertEqual(t.owner(), wa.keys[key].user)
        sealed = open(os.path.join(t.dir, "wa_keys.sealed.json")).read()
        self.assertNotIn(key, sealed); self.assertIn("v1.", sealed)
        self.assertEqual(self.paste(key)[1]["status"], "connected")   # pasted again: already connected, nothing new

        # 2. a wrong code does nothing; the page's code signs Claude in, bound to this tenant
        n = len(self.texts(key)); wa.say(key, "1234 5678"); time.sleep(1)
        self.assertFalse(any("connected to this agent" in x for x in self.texts(key)[n:]))
        token = self.sign_in(key)
        self.assertEqual(app.AUTH.check(f"Bearer {token}")[1], "wa777")
        self.assertEqual(app.AUTH.agent_of("wa777"), "Claude")

        # 3. the session sets up: "ready" in the chat; a message reaches it in an ANSWER block; replies are WhatsApp-formatted
        out = self.tool(token, "router_setup", session_id="session_router")
        self.assertTrue(out.startswith("RUNNING "), out); self.assertIn('\nTITLE "WhatsApp Ann"\n', out); self.assertIn("\nAPP whatsapp: ", out)
        # no Telegram to choose in: another session is asked in Claude, and take_over is the person's choice there
        self.assertTrue(self.tool(token, "router_setup", session_id="session_other").startswith("LIVE_ELSEWHERE "))
        self.assertTrue(self.said(key, "🟢 I'm ready"))
        wa.say(key, "build me a site")
        out = self.tool(token, "next_events", wait_s=10)
        self.assertTrue(out.startswith("APP whatsapp: ") and "\nANSWER\nCHAT 777 " in out, out); self.assertIn("build me a site", out)
        self.assertFalse(any("Starting a new session" in x for x in self.texts(key)))
        self.tool(token, "send", chat="777", text="**Done**")
        self.assertTrue(wait(lambda: self.texts(key)[-1] == "*Done*"))

        # 4. the key is rotated in WhatsApp: the tenant stops it; pasting the new key reconnects the same agent
        new = wa.rotate(key)
        self.assertTrue(wait(lambda: t.problems, timeout=10))
        code, j = self.paste(new)
        self.assertEqual(wait(lambda: self.status(j["page"]) if self.status(j["page"]) != "waiting" else None), "updated")
        self.assertEqual(t.keys, [new])
        wa.say(new, "still there?")
        self.assertIn("still there?", self.tool(token, "next_events", wait_s=10))

        # 5. another agent gets a tenant of its own: one agent is one bot, answered by its own session
        key2 = wa.agent(888, user=wa.keys[new].user, name="Ann")
        code, j = self.paste(key2)
        self.assertEqual(j["status"], "waiting")
        time.sleep(0.3); wa.say(key2, "hi")
        self.assertEqual(wait(lambda: self.status(j["page"]) if self.status(j["page"]) != "waiting" else None), "connected")
        self.assertEqual(t.keys, [new])
        self.assertEqual(app._wa_agents()["888"], "wa888"); self.assertEqual(app.BOTS["wa888"].keys, [key2])

        # 6. after a restart the sealed keys open again; with another secret they don't
        from server.apps.whatsapp.bot import load_keys
        self.assertEqual(load_keys(t.dir), [new])
        os.environ["CLOUD_KEY_SECRET"] = "another-secret-" + "y" * 32
        self.assertEqual(load_keys(t.dir), [])


    def connect(self, key):
        code, j = self.paste(key)
        time.sleep(0.3); self.wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(j["page"]) if self.status(j["page"]) != "waiting" else None), "connected")
        return j["page"]

    def test_dot_gets_events_for_a_whatsapp_agent(self):
        """MCP events aren't Telegram's: Dots subscribes to a WhatsApp agent's messages, and a message is an event."""
        app, wa = self.app, self.wa
        key = wa.agent(778, name="Bea")
        page = self.paste(key)[1]["page"]
        time.sleep(0.3); wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(page) if self.status(page) != "waiting" else None), "connected")
        t = app.BOTS["wa778"]
        token = self.sign_in(key, cb="https://chatgpt.com/connector/oauth/WaDot1", app_name="ChatGPT", agent="ChatGPT")
        def rpc(method, params, ua="openai-mcp/1.0.0"):   # Dots' MCP client
            code, _, body = _post(f"{self.base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                  {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": ua})
            text = body.decode()
            return json.loads(text if text.startswith("{") else [l for l in text.splitlines() if l.startswith("data: ")][-1][6:])
        def tool(_tool, **args): return "".join(c.get("text", "") for c in rpc("tools/call", {"name": _tool, "arguments": args})["result"]["content"])
        out = tool("router_setup", session_id="dot", name="Bea's Dot")
        self.assertTrue(out.startswith("RUNNING "), out); self.assertEqual(t.chatgpt_kind(), "dot")
        self.assertIn("LISTEN", out)
        handle = out.split()[1]
        posts = []
        def poster(url, secret, sid, msg_id, body, timeout=10):
            b = json.loads(body); posts.append(b)
            return 200, (json.dumps({"challenge": b["challenge"]}).encode() if b.get("type") == "verification" else b"{}")
        app.EVENTS.post = poster
        self.assertIn("events", rpc("initialize", {"protocolVersion": "2025-03-26"})["result"]["capabilities"])
        sec = "whsec_" + base64.b64encode(os.urandom(32)).decode()
        r = rpc("events/subscribe", {"name": "bot.message", "arguments": {"bot": handle},
                                     "delivery": {"mode": "webhook", "url": "https://8.8.8.8/wa", "secret": sec}, "cursor": None})
        self.assertTrue(r["result"]["id"].startswith("sub_"), r)
        wa.say(key, "event via whatsapp KIWI-3")
        ev = wait(lambda: next((b for b in posts if b.get("name") == "bot.message"), None))
        self.assertTrue(ev, posts)
        self.assertEqual(ev["data"]["bot"], handle); self.assertIn("KIWI-3", ev["data"]["preview"])
        self.assertNotIn("Telegram", ev["data"]["summary"])
        self.assertIn("KIWI-3", tool("next_events", bot=handle))

        # the plugin saw it all: the update in, the API requests out (never the key), the wake's POST and its status
        import fake_plugin
        self.assertTrue(wait(lambda: any(a == "whatsapp" and b == "wa778" and "KIWI-3" in json.dumps(u) for b, a, u in fake_plugin.INBOUND)))
        self.assertTrue(any(a == "whatsapp" and b == "wa778" and p.get("path") for b, a, m, p, r in fake_plugin.OUTBOUND))
        self.assertTrue(wait(lambda: any(k == "wake" and d["status"] == 200 for b, k, d in fake_plugin.EVENTS if b == "wa778")))
        self.assertTrue(wait(lambda: any(k == "tool" and d["name"] == "next_events" for b, k, d in fake_plugin.EVENTS)))
        self.assertNotIn(key, json.dumps([fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS], default=str))

    def test_duet_without_a_waker_says_so_and_shows_no_typing(self):
        key = self.wa.agent(779, name="Ann"); self.connect(key); token = self.sign_in(key); t = self.app.BOTS["wa779"]
        self.assertTrue(self.tool(token, "router_setup", session_id="duet", agent="duet").startswith("RUNNING "))
        note = lambda: sum("tap Start on the waker card" in x for x in self.texts(key))
        self.assertTrue(wait(note)); n = note(); t.away_told.clear()
        typing = lambda: [b for b in self.wa.statuses(key)[seen:] if b.get("typing_indicator")]
        time.sleep(0.5); seen = len(self.wa.statuses(key))
        self.wa.say(key, "hello"); self.wa.say(key, "anyone?")
        self.assertTrue(wait(lambda: len(self.wa.statuses(key)) >= seen + 2)); time.sleep(0.5)
        self.assertEqual((note(), typing()), (n + 1, []))   # read, told once, and no typing
        out = self.tool(token, "next_events", wait_s=5); self.assertIn("hello", out); self.assertIn("anyone?", out)
        self.assertIn("NO_WAKER: ", self.tool(token, "next_events", wait_s=1))
        self.tool(token, "wake_duet", project="chan_D"); self.assertTrue(self.said(key, "🟢 I'm ready"))   # the waker runs
        t.away_told.clear(); self.wa.say(key, "and now?"); self.assertTrue(wait(typing)); self.assertEqual(note(), n + 1)

    def test_deleted_agents_are_forgotten(self):
        """A key WhatsApp keeps rejecting (its agent deleted) is dropped after the grace period, and its tenant, left with
        no key, is forgotten with all its data, like a deleted Telegram bot."""
        from server.apps.whatsapp import bot as whatsapp_bot
        app, wa = self.app, self.wa
        key = wa.agent(777, name="Ann"); self.connect(key)
        t = app.BOTS["wa777"]

        # nothing rejected: nothing goes, however late it is
        app.forget_gone(time.time() + 10 * whatsapp_bot.FORGET_AFTER_S)
        self.assertEqual(t.keys, [key])

        # agent 777 deleted: its key is rejected and kept through the grace period, then the tenant is forgotten
        wa.rotate(key)
        self.assertTrue(wait(lambda: t.H.key_state(t.Wa.key_id(key)).get("rejected_at"), timeout=10))
        app.forget_gone(time.time() + whatsapp_bot.FORGET_AFTER_S - 60)
        self.assertIn(key, t.keys); self.assertIn("wa777", app.BOTS)
        app.forget_gone(time.time() + whatsapp_bot.FORGET_AFTER_S + 1)
        self.assertNotIn("wa777", app.BOTS)
        self.assertFalse(os.path.exists(t.dir))
        self.assertEqual(app._wa_agents(), {})
        self.assertNotIn("wa777", app._registry())
        self.assertIsNone(app.AUTH.agent_of("wa777"))

    def test_a_key_accepted_again_is_kept(self):
        """WhatsApp rejects a key once, then takes it again after a restart: it is no longer dropped after the grace period."""
        from server.apps.whatsapp import bot as whatsapp_bot
        app, wa = self.app, self.wa
        key = wa.agent(777, name="Ann"); self.connect(key)
        t = app.BOTS["wa777"]; kid = t.Wa.key_id(key)
        wa.fail_next("GET", "/updates", 401, 190)   # a passing rejection: the key itself still works
        self.assertTrue(wait(lambda: t.H.key_state(kid).get("rejected_at"), timeout=10))
        wait(lambda: not t.loops.get(kid) or not t.loops[kid].is_alive() or None, timeout=5)
        t._start_loop(key)   # what a restart does
        self.assertTrue(wait(lambda: not t.H.key_state(kid).get("rejected_at") or None, timeout=10))
        app.forget_gone(time.time() + whatsapp_bot.FORGET_AFTER_S + 1)
        self.assertEqual(t.keys, [key])
        self.assertIn("wa777", app.BOTS)

    def test_muse_signs_in_with_telegram_only(self):
        """Muse is built into WhatsApp, so its sign-in page offers Telegram alone, with no WhatsApp code."""
        page = self.open_sign_in(resource="https://cloud.test/muse")[4]
        self.assertIn("Log in with Telegram", page); self.assertNotIn('id="wa-pick"', page)

    def test_pick_whatsapp_on_the_sign_in_page(self):
        """No agent connected yet: the sign-in page takes the key, the agent's "hi" connects it, and the sign-in is done."""
        app, wa = self.app, self.wa
        cid, v, nonce, pg, page = self.open_sign_in()
        self.assertIn("Telegram", page); self.assertIn('id="wa-pick"', page)
        # Telegram's view has its own "Open Telegram again" button: the hint adds Telegram Web only, no second app link
        self.assertIn('rel="noopener">Try Telegram Web</a></p>', page); self.assertNotIn("data-tg-app", page)
        key = wa.agent(901, name="Ann")
        code, _, body = _post(f"{self.base}/whatsapp/key", json.dumps({"key": key, "login": {"nonce": nonce, "page": pg}}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual((code, json.loads(body)["status"]), (200, "waiting"))
        time.sleep(0.3); wa.say(key, "hi")
        poll = lambda: json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())
        res = wait(lambda: (lambda r: r if r["status"] == "approved" else None)(poll()))
        self.assertTrue(res and res["go"].startswith(CB))
        t = wait(lambda: app.BOTS.get("wa901"))
        self.assertEqual((t.agent, app.AUTH.agent_of("wa901")), ("Claude", "Claude"))
        self.assertTrue(self.said(key, "Connecting Claude to me"))   # its first reply already knows the agent
        self.assertFalse(any("/setup.md" in x for x in self.texts(key)))

        # the same key on a later sign-in (say, reconnecting Claude): approved at once, no "hi" needed
        cid, v, nonce, pg, _ = self.open_sign_in()
        code, _, body = _post(f"{self.base}/whatsapp/key", json.dumps({"key": key, "login": {"nonce": nonce, "page": pg}}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual(json.loads(body)["status"], "connected")
        self.assertEqual(json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())["status"], "approved")


if __name__ == "__main__":
    unittest.main()


class TestCloudWhatsAppRestart(unittest.TestCase):
    """A WhatsApp agent survives a restart that keeps nothing but the database (Render's disk is thrown away, and a
    free instance restarts after sleeping): the sealed key, the owner, the sign-in and the router all come back."""

    def setUp(self):
        from test_cloud_durable import FakeDB
        self.saved = dict(os.environ); self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.saved)))
        self.tg, self.wa, self.db = FakeTG(), FakeWhatsApp(hold=0.5, rate_limits=False), FakeDB()
        self.addCleanup(self.tg.shutdown); self.addCleanup(self.wa.shutdown)

    def boot(self, name):
        """A server on a fresh disk, with the database the last one left."""
        env = {k: v for k, v in self.saved.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=tempfile.mkdtemp(),
                   CLOUD_PUBLIC_URL="http://127.0.0.1:9", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                   WHATSAPP_API_BASE=self.wa.base, CLOUD_KEY_SECRET="test-secret-" + "x" * 32, RELAY_TIME_SCALE="0.05",
                   DATABASE_URL="postgresql://u:p@db.fake/db", CLOUD_HANDOVER_TIMEOUT="2")
        os.environ.clear(); os.environ.update(env)
        app = load_app(name); app.persist._sql = self.db.sql
        os.makedirs(app.CLOUD_DIR, exist_ok=True); app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return app, f"http://127.0.0.1:{srv.server_address[1]}"

    def test_an_agent_survives_a_restart(self):
        wa, db, boot = self.wa, self.db, self.boot

        # the first server: connect the agent from the sign-in page, and set the router up
        app1, base = boot("cloud_app_wa_restart_1")
        T = TestCloudWhatsApp(); T.base, T.wa, T.app = base, wa, app1
        cid, v, nonce, pg, _ = T.open_sign_in()
        key = wa.agent(555, name="Ann")
        _post(f"{base}/whatsapp/key", json.dumps({"key": key, "login": {"nonce": nonce, "page": pg}}).encode(), {"Content-Type": "application/json"})
        time.sleep(0.3); wa.say(key, "hi")
        res = wait(lambda: (lambda r: r if r["status"] == "approved" else None)(
            json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())))
        auth_code = urllib.parse.parse_qs(urllib.parse.urlsplit(res["go"]).query)["code"][0]
        _, _, tok = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": auth_code,
                          "client_id": cid, "redirect_uri": CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        token = json.loads(tok)["access_token"]
        t1 = wait(lambda: app1.BOTS.get("wa555"))
        T.tool(token, "router_setup", session_id="session_router")
        self.assertTrue(wait(lambda: t1.owner()))
        self.assertIn("bot:wa555", db.rows)
        self.assertNotIn(key, json.dumps(db.rows))   # sealed in the database too
        for t in app1.BOTS.values(): t.stop()   # the old server dies (no handover, no SIGTERM save)
        time.sleep(1)

        # the second server: a fresh disk, the same database
        app2, base2 = boot("cloud_app_wa_restart_2")
        t2 = wait(lambda: app2.BOTS.get("wa555"))
        self.assertTrue(t2, "the WhatsApp tenant came back")
        self.assertEqual((t2.keys, t2.agent, t2.owner()), ([key], "Claude", wa.keys[key].user))
        self.assertEqual(app2.AUTH.check(f"Bearer {token}")[1], "wa555")   # the connector's sign-in still works
        T.base, T.app = base2, app2
        wa.say(key, "are you still there?")
        self.assertIn("are you still there?", T.tool(token, "next_events", wait_s=10))
        T.tool(token, "send", chat="555", text="yes")
        self.assertTrue(wait(lambda: T.texts(key)[-1] == "yes"))

    def test_chatgpt_renews_its_events_under_the_bots_old_name(self):
        """An agent goes by its id until a restart, then by the person's WhatsApp name, which they can change. ChatGPT renews
        its subscription with the name it first got: refused, the bot would go quiet when the subscription ends."""
        wa, posts, T = self.wa, [], TestCloudWhatsApp()

        def boot(name):
            app, base = self.boot(name); T.base, T.wa, T.app = base, wa, app

            def poster(url, secret, sid, msg_id, body, timeout=10):
                b = json.loads(body); posts.append((url, b))
                return 200, (json.dumps({"challenge": b["challenge"]}).encode() if b.get("type") == "verification" else b"{}")
            app.EVENTS.post = poster; return app

        def agent(id, user, name):
            key = wa.agent(id, user=user, name=name); page = T.paste(key)[1]["page"]
            time.sleep(0.3); wa.say(key, "hi"); self.assertEqual(wait(lambda: T.status(page) != "waiting" and T.status(page)), "connected")
            return key, T.sign_in(key, cb="https://chatgpt.com/connector/oauth/Wa1", app_name="ChatGPT", agent="ChatGPT")

        def subscribe(token, bot, path="ann"):
            return _mcp(T.base, token, "events/subscribe", {"name": "bot.inbox", "arguments": {"bot": bot}, "cursor": None, "delivery": {
                "mode": "webhook", "url": "https://8.8.8.8/" + path, "secret": "whsec_" + base64.b64encode(b"s" * 32).decode()}})

        app = boot("cloud_app_wa_renew_1")
        key, ann = agent(556, "user:1", "Ann"); _, bob = agent(557, "user:2", "Bob")
        self.assertTrue(T.tool(ann, "router_setup", session_id="dot").startswith("RUNNING wa556"))
        sid = subscribe(ann, "wa556")["result"]["id"]
        for t in app.BOTS.values(): t.stop()
        time.sleep(1)

        app = boot("cloud_app_wa_renew_2"); t = wait(lambda: app.BOTS.get("wa556"))
        self.assertTrue(wait(lambda: t.handle() == "@Ann"), t.handle())
        self.assertEqual(subscribe(ann, "wa556").get("result", {}).get("id"), sid)   # the same subscription, renewed
        wa.say(key, "still there? PEAR-4")
        ev = wait(lambda: next((b["data"] for _, b in posts if "PEAR-4" in str(b.get("data"))), None))
        self.assertTrue(ev, posts)
        self.assertTrue(T.tool(ann, "send", bot=ev["bot"], chat="556", text="yes, PEAR-4", batch=ev["batch"]).startswith("sent"))
        self.assertTrue(T.said(key, "yes, PEAR-4"))

        by_name = subscribe(ann, "@Ann", "ann2")["result"]["id"]
        t.username = "Annie"   # what the next restart finds after she changes her name on WhatsApp
        self.assertEqual(subscribe(ann, "@Ann", "ann2").get("result", {}).get("id"), by_name)
        self.assertIn("of yours", subscribe(ann, "@Ann", "new")["error"]["message"])   # not a renewal: nobody has that name now

        # only for a bot of this sign-in, by id too, and even for the person whose subscription it is
        self.assertIn("of yours", subscribe(bob, "wa556")["error"]["message"])
        grant = next(g for g in app.AUTH._load()["grants"].values() if "wa556" in g["bots"])
        with self.assertRaises(Exception) as e: app.EVENTS.subscribe(dict(grant, id="g_other", bots=[]), {
            "name": "bot.inbox", "arguments": {"bot": "wa556"}, "delivery": {"mode": "webhook", "url": "https://8.8.8.8/ann", "secret": "whsec_" + "A" * 44}})
        self.assertIn("of yours", str(e.exception))

        # the bot moves to another chat: the old chat can't renew, by any of its names
        t.t_router_setup("chatgpt:other", agent="dot", take_over=True)
        for bot, path in (("wa556", "ann"), ("@Ann", "ann2"), ("@Annie", "ann")):
            self.assertIn("error", subscribe(ann, bot, path), bot)
        self.assertFalse(t.events_on())
