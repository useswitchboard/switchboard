"""Switchboard Cloud on WhatsApp, offline, against the fake Agent Platform API (tests/fake_whatsapp.py): a user pastes
their agent's key, says hi, signs Claude in with a code sent to the agent, and talks to it; then a rotated key, a
second agent, and a restart that opens the sealed keys again."""
import base64, json, os, tempfile, threading, time, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer

import hosted_setups, signin
from fake_whatsapp import FakeWhatsApp
from hosted_setups import FakeDB, load_app
from inside import FakeTG, _mcp, _post, http, wait
from signin import MGR


class TestCloudWhatsApp(hosted_setups.WhatsApp, unittest.TestCase):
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
        from server.hosted import persist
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
        self.assertEqual(signin.holder_of(app, token)[1], "wa777")
        self.assertEqual(signin.agent_of(app, "wa777"), "Claude")

        # 3. the session sets up: "ready" in the chat; a message reaches it in an ANSWER block; replies are WhatsApp-formatted
        out = self.tool(token, "router_setup", session_id="session_router")
        self.assertTrue(out.startswith("RUNNING "), out); self.assertIn('\nTITLE "WhatsApp Ann"\n', out); self.assertIn("\nAPP whatsapp: ", out)
        # no Telegram to choose in: another session is asked in Claude, and take_over is the person's choice there
        self.assertTrue(self.tool(token, "router_setup", session_id="session_other").startswith("LIVE_ELSEWHERE "))
        for sid in ("session_other", "session_router"):   # there, and back
            self.assertTrue(self.tool(token, "router_setup", session_id=sid, take_over=True).startswith("RUNNING "))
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


    def test_a_bots_own_save_reaches_the_database(self):
        """What the bot itself says to keep (Bot.keep_state), past what app.py saves: here a rejected key, whose grace
        period must outlive a restart."""
        app, wa, db = self.app, self.wa, FakeDB().attach(self.app)
        key = wa.agent(777, name="Ann"); self.connect(key)
        t = app.BOTS["wa777"]; kid = t.Wa.key_id(key)
        def saved():
            got = db.files("bot:wa777", app.persist).get(t.Wa.KEYS) if "bot:wa777" in db.rows else None
            return got and json.loads(base64.b64decode(got)).get(kid, {}).get("rejected_at")
        self.assertFalse(saved())
        wa.rotate(key)
        self.assertTrue(wait(saved, timeout=10))

    def test_dot_gets_events_for_a_whatsapp_agent(self):
        """MCP events aren't Telegram's: Dots subscribes to a WhatsApp agent's messages, and a message is an event."""
        app, wa = self.app, self.wa
        key = wa.agent(778, name="Bea")
        page = self.paste(key)[1]["page"]
        time.sleep(0.3); wa.say(key, "hi")
        self.assertEqual(wait(lambda: self.status(page) if self.status(page) != "waiting" else None), "connected")
        t = app.BOTS["wa778"]
        token = self.sign_in(key, "chatgpt")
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
        t, owner = app.BOTS["wa777"], app.BOTS["wa777"].owner(); self.assertTrue(owner)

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
        self.assertIsNone(signin.agent_of(app, "wa777"))
        self.assertNotEqual(app.analytics.wa_owner("wa777"), owner)   # nor who wrote to it, for the reports

    def test_one_of_an_older_bots_two_agents_is_deleted(self):
        """Older bots hold several agents: the deleted one goes, from the database too, or a deploy would bring it back."""
        from server.apps.whatsapp import bot as whatsapp_bot
        app, wa, db = self.app, self.wa, FakeDB().attach(self.app)
        key, gone = wa.agent(777, name="Ann"), wa.agent(778, name="Ann"); self.connect(key)
        t = app.BOTS["wa777"]; t.add_key(gone); app._wa_note("778", "wa777")
        wa.say(gone, "hi"); self.assertTrue(wait(lambda: "778" in t.agents()))
        wa.rotate(gone); self.assertTrue(wait(lambda: t.H.key_state(t.Wa.key_id(gone)).get("rejected_at"), timeout=10))
        app.persist.save_all(force=True); app.forget_gone(time.time() + whatsapp_bot.FORGET_AFTER_S + 1)
        self.assertEqual((t.keys, app._wa_agents()), ([key], {"777": "wa777"}))
        self.assertTrue(db.has_all(app, "cloud")); self.assertTrue(self.keys_saved(db, "wa777"))

    def keys_saved(self, db, bot):
        """Whether the database has the bot's sealed keys as they are now."""
        with open(os.path.join(self.app.BOTS[bot].dir, "wa_keys.sealed.json"), "rb") as f:
            return base64.b64decode(db.files(f"bot:{bot}", self.app.persist).get("wa_keys.sealed.json", "")) == f.read()

    def test_what_a_person_did_is_saved_before_they_go_on(self):
        """The server may stop at any moment (a deploy, a crash): each step is in the database once the person sees it's done."""
        app, wa, db = self.app, self.wa, FakeDB().attach(self.app)
        connected = lambda page: self.assertIn(wait(lambda: self.status(page) if self.status(page) != "waiting" else None), ("connected", "updated"))
        # a new agent. Its first message is a sign-in's code, so nothing but the connecting itself saves it
        key, lg = wa.agent(777, name="Ann"), signin.open_page(self.base)
        page = self.paste(key)[1]["page"]; time.sleep(0.3); wa.say(key, lg["code"]); connected(page)
        self.assertTrue(db.has_all(app, "cloud")); self.assertTrue(self.keys_saved(db, "wa777"))
        self.assertIn("wa777", json.loads(base64.b64decode(db.files("cloud", app.persist)["tenants.json"])))
        # its key pasted on a sign-in's page: the sign-in is approved, and the agent says who's coming
        self.assertEqual(signin.with_key(self.base, signin.open_page(self.base), key), "connected")
        self.assertTrue(db.has_all(app, "cloud"))
        wa.say(key, "hi"); self.assertTrue(self.said(key, "Connecting Claude to me")); self.assertFalse(any("/setup.md" in x for x in self.texts(key)))
        # a new key for it
        page = self.paste(wa.rotate(key))[1]["page"]; connected(page)
        self.assertTrue(self.keys_saved(db, "wa777"))

    def test_a_few_wrong_codes_and_the_right_one_isnt_heard(self):
        """Someone who sends their agent code after code to find a stranger's sign-in gets five tries in ten minutes."""
        wa, clock = self.wa, signin.clock(self.app)
        key = wa.agent(777, name="Ann"); self.connect(key)
        asked = lambda: len([x for x in self.texts(key) if "This code connects Claude" in x])
        lg = signin.open_page(self.base); right = lg["code"].replace(" ", "")
        for i in range(1, 6): wa.say(key, f"{(int(right) + i) % 10 ** 8:08d}")
        wa.say(key, right); wa.say(key, "/unlink"); self.assertTrue(self.said(key, "This number isn't linked"))   # answered after them
        self.assertEqual(asked(), 0)
        clock.ahead += 601
        wa.say(key, signin.open_page(self.base)["code"]); self.assertTrue(wait(asked))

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

    def test_a_server_that_hands_over_stops_asking_for_messages(self):
        """WhatsApp ends one server's request when another's comes: two that ask would take turns."""
        key = self.wa.agent(777, name="Ann"); self.connect(key); self.app.hand_over(); time.sleep(0.6)   # a request takes 0.5 s here
        asked = self.wa.keys[key].poll_gen; time.sleep(0.8); self.assertEqual(self.wa.keys[key].poll_gen, asked)

    def test_a_file_a_plugin_got_isnt_kept(self):
        key = self.wa.agent(777, name="Ann"); self.connect(key); t = self.app.BOTS["wa777"]
        media = self.wa.put_media(key, b"a picture", "image/png"); self.assertEqual(self.app._plugin_fetch("wa777", media), b"a picture")
        for d, _, files in os.walk(t.dir):
            for f in files:   # the bot may be saving its own meanwhile
                try:
                    with open(os.path.join(d, f), "rb") as g: self.assertNotIn(b"a picture", g.read(), f)
                except FileNotFoundError: pass

    def test_muse_signs_in_with_telegram_only(self):
        """Muse is built into WhatsApp, so its sign-in page offers Telegram alone, with no WhatsApp code."""
        page = signin.open_page(self.base, resource="https://cloud.test/muse")["html"]
        self.assertIn("Log in with Telegram", page); self.assertNotIn('id="wa-pick"', page)

    def test_pick_whatsapp_on_the_sign_in_page(self):
        """No agent connected yet: the sign-in page takes the key, the agent's "hi" connects it, and the sign-in is done."""
        app, wa = self.app, self.wa
        lg = signin.open_page(self.base); page = lg["html"]
        self.assertIn("Telegram", page); self.assertIn('id="wa-pick"', page)
        # Telegram's view has its own "Open Telegram again" button: the hint adds Telegram Web only, no second app link
        self.assertIn('rel="noopener">Try Telegram Web</a></p>', page); self.assertNotIn("data-tg-app", page)
        key = wa.agent(901, name="Ann")
        self.assertEqual(signin.with_key(self.base, lg, key), "waiting")
        time.sleep(0.3); wa.say(key, "hi")
        signin.approved(self.base, lg)
        t = wait(lambda: app.BOTS.get("wa901"))
        self.assertEqual((t.agent, signin.agent_of(app, "wa901")), ("Claude", "Claude"))
        self.assertTrue(self.said(key, "Connecting Claude to me"))   # its first reply already knows the agent
        self.assertFalse(any("/setup.md" in x for x in self.texts(key)))

        # the same key on a later sign-in (say, reconnecting Claude): approved at once, no "hi" needed. Its page is theirs now
        an = app.analytics; an.TOKEN, an.sent, os.environ["SB_ANALYTICS_DRY_RUN"] = "phc_test", [], "1"
        lg = signin.open_page(self.base)
        self.assertEqual(signin.with_key(self.base, lg, key), "connected")
        self.assertEqual(signin.poll(self.base, lg)["status"], "approved")
        http(f"{self.base}/authorize/event", {"nonce": lg["nonce"], "page": lg["page"], "e": "going_back"}); an.flush()
        self.assertEqual([e["distinct_id"] for e in an.sent if e["event"] == "sb_signin_page"], ["wa:" + wa.keys[key].user])


if __name__ == "__main__":
    unittest.main()


class TestCloudWhatsAppRestart(unittest.TestCase):
    """A WhatsApp agent survives a restart that keeps nothing but the database (Render's disk is thrown away, and a
    free instance restarts after sleeping): the sealed key, the owner, the sign-in and the router all come back."""

    def setUp(self):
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
        T = hosted_setups.WhatsApp(); T.base, T.wa, T.app = base, wa, app1
        lg = signin.open_page(base)
        key = wa.agent(555, name="Ann")
        signin.with_key(base, lg, key)
        time.sleep(0.3); wa.say(key, "hi")
        token = signin.finish(base, lg)["access"]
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
        self.assertEqual(signin.holder_of(app2, token)[1], "wa555")   # the connector's sign-in still works
        T.base, T.app = base2, app2
        wa.say(key, "are you still there?")
        self.assertIn("are you still there?", T.tool(token, "next_events", wait_s=10))
        T.tool(token, "send", chat="555", text="yes")
        self.assertTrue(wait(lambda: T.texts(key)[-1] == "yes"))
        wa.say(key, "/newavatar"); self.assertTrue(wait(lambda: any(m["type"] == "image" for m in wa.sent(key))))   # Claude's own picture

    def test_chatgpt_renews_its_events_under_the_bots_old_name(self):
        """An agent goes by its id until a restart, then by the person's WhatsApp name, which they can change. ChatGPT renews
        its subscription with the name it first got: refused, the bot would go quiet when the subscription ends."""
        wa, posts, T = self.wa, [], hosted_setups.WhatsApp()

        def boot(name):
            app, base = self.boot(name); T.base, T.wa, T.app = base, wa, app

            def poster(url, secret, sid, msg_id, body, timeout=10):
                b = json.loads(body); posts.append((url, b))
                return 200, (json.dumps({"challenge": b["challenge"]}).encode() if b.get("type") == "verification" else b"{}")
            app.EVENTS.post = poster; return app

        def agent(id, user, name):
            key = wa.agent(id, user=user, name=name); page = T.paste(key)[1]["page"]
            time.sleep(0.3); wa.say(key, "hi"); self.assertEqual(wait(lambda: T.status(page) != "waiting" and T.status(page)), "connected")
            return key, T.sign_in(key, "chatgpt")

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
        grant = signin.grant_of(app, ann)
        with self.assertRaises(Exception) as e: app.EVENTS.subscribe(dict(grant, id="g_other", bots=[]), {
            "name": "bot.inbox", "arguments": {"bot": "wa556"}, "delivery": {"mode": "webhook", "url": "https://8.8.8.8/ann", "secret": "whsec_" + "A" * 44}})
        self.assertIn("of yours", str(e.exception))

        # the bot moves to another chat: the old chat can't renew, by any of its names
        t.t_router_setup("chatgpt:other", agent="dot", take_over=True)
        for bot, path in (("wa556", "ann"), ("@Ann", "ann2"), ("@Annie", "ann")):
            self.assertIn("error", subscribe(ann, bot, path), bot)
        self.assertFalse(t.events_on())
