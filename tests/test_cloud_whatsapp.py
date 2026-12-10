"""Switchboard Cloud on WhatsApp, offline, against the fake Agent Platform API (tests/fake_whatsapp.py): a user pastes
their agent's key, says hi, signs Claude in with a code sent to the agent, and talks to it; then a rotated key, a
second agent, and a restart that opens the sealed keys again."""
import base64, hashlib, json, os, re, secrets, shutil, tempfile, threading, time, unittest, urllib.parse, urllib.request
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
                   WHATSAPP_API_BASE=self.wa.base, CLOUD_KEY_SECRET="test-secret-" + "x" * 32, CLOUD_WA_CONFLICT_RETRY="1", RELAY_TIME_SCALE="0.05")
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_whatsapp")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        for t in list(self.app.TENANTS.values()): t.stop()
        self.srv.shutdown(); self.wa.shutdown(); self.tg.shutdown()
        os.environ.clear(); os.environ.update(self.saved)
        shutil.rmtree(self.dir, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    def paste(self, key, add_to=None):
        code, _, body = _post(f"{self.base}/whatsapp/key", json.dumps({"key": key, "add_to": add_to}).encode(), {"Content-Type": "application/json"})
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

    def sign_in(self, key):
        """The connector's OAuth flow, approved by sending the page's code to the agent."""
        _, _, reg = _post(f"{self.base}/register", json.dumps({"redirect_uris": [CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        code = re.search(r"Send it <b>(\d{4} \d{4})</b> in WhatsApp", page).group(1)
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.wa.say(key, code)
        self.assertTrue(self.said(key, "This code connects Claude at claude.ai"))   # names the app first, then waits
        time.sleep(0.3); self.wa.say(key, "yes")
        poll = lambda: json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())
        self.assertTrue(self.said(key, "✅ Claude is connected to this agent"))
        res = poll(); self.assertEqual(res["status"], "approved")
        auth_code = urllib.parse.parse_qs(urllib.parse.urlsplit(res["go"]).query)["code"][0]
        _, _, tok = _post(f"{self.base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": auth_code,
                          "client_id": cid, "redirect_uri": CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    def tool(self, token, name, **args):
        if name == "next_events": args.setdefault("mcp_tool_timeout", "2400000")   # what the router reports on CHECK_TIMEOUT
        r = _mcp(self.base, token, "tools/call", {"name": name, "arguments": args})
        return "".join(c.get("text", "") for c in r["result"]["content"])

    # ------------------------------------------------------------ the test
    def test_onboarding_sign_in_rotation_and_a_second_agent(self):
        app, wa = self.app, self.wa
        self.assertIn(b"API key", urllib.request.urlopen(f"{self.base}/whatsapp").read())
        self.assertEqual(self.paste("not-a-key")[0], 400)

        # 1. paste the key, say hi: the tenant exists and the agent answers with the next step
        key = wa.agent(777, name="Ann")
        code, j = self.paste(key)
        self.assertEqual((code, j["status"]), (200, "waiting"))
        page = j["page"]
        time.sleep(0.3); wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(page) if self.status(page) != "waiting" else None), "connected")
        t = app.TENANTS["wa777"]
        from cloud import persist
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

        # 3. the router sets up: "ready" in the chat; a message becomes the router's ACTIONS; replies are WhatsApp-formatted
        out = self.tool(token, "router_setup", session_id="session_router")
        self.assertIn("create_session", out); self.assertIn('"key": "777"', out)   # the agent's session, opened ahead
        time.sleep(0.3); self.assertFalse(any("🟢 I'm ready" in x for x in self.texts(key)))
        self.tool(token, "route_set", key="777", session_id="session_W777", title="Ann")
        self.assertTrue(self.said(key, "🟢 I'm ready"))
        wa.say(key, "build me a site")
        out = self.tool(token, "next_events", wait_s=10)
        self.assertIn("ACTIONS", out); self.assertIn("build me a site", out)
        self.assertIn("session_W777", out); self.assertNotIn("create_session", out)   # straight to the session made ahead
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

        # 5. "Add another agent" from the connected page: a second agent in the same tenant
        key2 = wa.agent(888, user=wa.keys[new].user, name="Ann")
        code, j = self.paste(key2, add_to=page)
        self.assertEqual(j["status"], "waiting")
        time.sleep(0.3); wa.say(key2, "hi")
        self.assertEqual(wait(lambda: self.status(j["page"]) if self.status(j["page"]) != "waiting" else None), "connected")
        self.assertEqual(sorted(t.keys), sorted([new, key2]))
        self.assertEqual(app._wa_agents()["888"], "wa777")
        self.assertIn("hi", self.tool(token, "next_events", wait_s=10))

        # 6. after a restart the sealed keys open again; with another secret they don't
        from cloud.wa_tenant import load_keys
        self.assertEqual(sorted(load_keys(t.dir)), sorted([new, key2]))
        os.environ["CLOUD_KEY_SECRET"] = "another-secret-" + "y" * 32
        self.assertEqual(load_keys(t.dir), [])


    def connect(self, key, add_to=None):
        code, j = self.paste(key, add_to=add_to)
        time.sleep(0.3); self.wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(j["page"]) if self.status(j["page"]) != "waiting" else None), "connected")
        return j["page"]

    def test_deleted_agents_are_forgotten(self):
        """A key WhatsApp keeps rejecting (its agent deleted) is dropped after the grace period; a tenant left with no key
        is forgotten with all its data, like a deleted Telegram bot."""
        from cloud import wa_tenant
        app, wa = self.app, self.wa
        key = wa.agent(777, name="Ann"); page = self.connect(key)
        key2 = wa.agent(888, user=wa.keys[key].user, name="Ann"); self.connect(key2, add_to=page)
        t = app.TENANTS["wa777"]
        self.assertEqual(sorted(t.keys), sorted([key, key2]))

        # nothing rejected: nothing goes, however late it is
        app.forget_gone(time.time() + 10 * wa_tenant.FORGET_AFTER_S)
        self.assertEqual(sorted(t.keys), sorted([key, key2]))

        # agent 777 deleted: its key is rejected, kept through the grace period, then dropped; the tenant stays
        wa.rotate(key)
        self.assertTrue(wait(lambda: t.H.key_state(t.Wa.key_id(key)).get("rejected_at"), timeout=10))
        app.forget_gone(time.time() + wa_tenant.FORGET_AFTER_S - 60)
        self.assertIn(key, t.keys)
        from unittest import mock
        with mock.patch.object(app.persist, "save_now") as saved:
            app.forget_gone(time.time() + wa_tenant.FORGET_AFTER_S + 1)
        self.assertEqual({c.args[0] for c in saved.call_args_list}, {"bot:wa777", "cloud"})   # keys and agent map, at once
        self.assertEqual(t.keys, [key2])
        self.assertNotIn("777", app._wa_agents()); self.assertEqual(app._wa_agents()["888"], "wa777")
        from cloud.wa_tenant import load_keys
        self.assertEqual(load_keys(t.dir), [key2])
        self.assertIn("wa777", app.TENANTS)

        # the last agent deleted too: the whole tenant is forgotten
        wa.rotate(key2)
        self.assertTrue(wait(lambda: t.H.key_state(t.Wa.key_id(key2)).get("rejected_at"), timeout=10))
        app.forget_gone(time.time() + wa_tenant.FORGET_AFTER_S + 1)
        self.assertNotIn("wa777", app.TENANTS)
        self.assertFalse(os.path.exists(t.dir))
        self.assertEqual(app._wa_agents(), {})
        self.assertNotIn("wa777", app._registry())
        self.assertIsNone(app.AUTH.agent_of("wa777"))

    def test_a_key_accepted_again_is_kept(self):
        """WhatsApp rejects a key once, then takes it again after a restart: it is no longer dropped after the grace period."""
        from cloud import wa_tenant
        app, wa = self.app, self.wa
        key = wa.agent(777, name="Ann"); self.connect(key)
        t = app.TENANTS["wa777"]; kid = t.Wa.key_id(key)
        wa.fail_next("GET", "/updates", 401, 190)   # a passing rejection: the key itself still works
        self.assertTrue(wait(lambda: t.H.key_state(kid).get("rejected_at"), timeout=10))
        wait(lambda: not t.loops.get(kid) or not t.loops[kid].is_alive() or None, timeout=5)
        t._start_loop(key)   # what a restart does
        self.assertTrue(wait(lambda: not t.H.key_state(kid).get("rejected_at") or None, timeout=10))
        app.forget_gone(time.time() + wa_tenant.FORGET_AFTER_S + 1)
        self.assertEqual(t.keys, [key])
        self.assertIn("wa777", app.TENANTS)

    def test_muse_signs_in_with_telegram_only(self):
        """Muse is built into WhatsApp, so its sign-in page offers Telegram alone, with no WhatsApp code."""
        page = self.open_sign_in(resource="https://cloud.test/muse")[4]
        self.assertIn("Log in with Telegram", page); self.assertNotIn('id="wa-pick"', page)

    def test_pick_whatsapp_on_the_sign_in_page(self):
        """No agent connected yet: the sign-in page takes the key, the agent's "hi" connects it, and the sign-in is done."""
        app, wa = self.app, self.wa
        cid, v, nonce, pg, page = self.open_sign_in()
        self.assertIn("Telegram", page); self.assertIn('id="wa-pick"', page)
        key = wa.agent(901, name="Ann")
        code, _, body = _post(f"{self.base}/whatsapp/key", json.dumps({"key": key, "login": {"nonce": nonce, "page": pg}}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual((code, json.loads(body)["status"]), (200, "waiting"))
        time.sleep(0.3); wa.say(key, "hi")
        poll = lambda: json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())
        res = wait(lambda: (lambda r: r if r["status"] == "approved" else None)(poll()))
        self.assertTrue(res and res["go"].startswith(CB))
        t = wait(lambda: app.TENANTS.get("wa901"))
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

    def test_an_agent_survives_a_restart(self):
        from test_cloud_durable import FakeDB
        saved = dict(os.environ); self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        tg, wa, db = FakeTG(), FakeWhatsApp(hold=0.5, rate_limits=False), FakeDB()
        self.addCleanup(tg.shutdown); self.addCleanup(wa.shutdown)

        def boot(name):
            env = {k: v for k, v in saved.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_"))}
            env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=tempfile.mkdtemp(),
                       CLOUD_PUBLIC_URL="http://127.0.0.1:9", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                       WHATSAPP_API_BASE=wa.base, CLOUD_KEY_SECRET="test-secret-" + "x" * 32, RELAY_TIME_SCALE="0.05",
                       DATABASE_URL="postgresql://u:p@db.fake/db", CLOUD_HANDOVER_TIMEOUT="2")
            os.environ.clear(); os.environ.update(env)
            app = load_app(name); app.persist._sql = db.sql
            os.makedirs(app.CLOUD_DIR, exist_ok=True); app.boot()
            srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            self.addCleanup(srv.shutdown)
            return app, f"http://127.0.0.1:{srv.server_address[1]}"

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
        t1 = wait(lambda: app1.TENANTS.get("wa555"))
        T.tool(token, "router_setup", session_id="session_router")
        T.tool(token, "route_set", key="555", session_id="session_W555", title="Ann")
        self.assertTrue(wait(lambda: t1.owner()))
        self.assertIn("bot:wa555", db.rows)
        self.assertNotIn(key, json.dumps(db.rows))   # sealed in the database too
        for t in app1.TENANTS.values(): t.stop()   # the old server dies (no handover, no SIGTERM save)
        time.sleep(1)

        # the second server: a fresh disk, the same database
        app2, base2 = boot("cloud_app_wa_restart_2")
        t2 = wait(lambda: app2.TENANTS.get("wa555"))
        self.assertTrue(t2, "the WhatsApp tenant came back")
        self.assertEqual((t2.keys, t2.agent, t2.owner()), ([key], "Claude", wa.keys[key].user))
        self.assertEqual(app2.AUTH.check(f"Bearer {token}")[1], "wa555")   # the connector's sign-in still works
        T.base, T.app = base2, app2
        wa.say(key, "are you still there?")
        self.assertIn("are you still there?", T.tool(token, "next_events", wait_s=10))
        T.tool(token, "send", chat="555", text="yes")
        self.assertTrue(wait(lambda: T.texts(key)[-1] == "yes"))
