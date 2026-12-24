"""Switchboard Cloud state across restarts and deploys, offline: routing changes are saved to the database at once,
a deploy's new server takes the old one's state over before restoring (server/hosted/start.py take_over and /_handover), and
each Grok Bot delivery is logged with its path. What a person does is saved before they see it done, and a bot they
deleted is gone from the database too. The database (an in-memory fake of the one table
server/hosted/persist.py uses) and Telegram are inside.py's fakes."""
import base64, json, os, sys, tempfile, threading, time, unittest
from http.server import ThreadingHTTPServer

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import signin  # noqa: E402
from inside import Clock, FakeTG, Routine, _post, call, wait_for  # noqa: E402
from hosted_setups import FakeDB, load_app  # noqa: E402
from signin import MGR  # noqa: E402


class TestCloudDurable(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.servers = []

    def tearDown(self):
        for s in self.servers: s.shutdown()
        os.environ.clear(); os.environ.update(self.saved)

    def _env(self, tg, public, state_dir):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=state_dir,
                   CLOUD_PUBLIC_URL=public, RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", RELAY_DIRECT_ALLOW_HTTP="1",
                   DATABASE_URL="postgresql://u:p@db.fake/db", CLOUD_HANDOVER_TIMEOUT="5")
        os.environ.clear(); os.environ.update(env)

    def _serve(self, app):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def _boot(self, name, tg, db, public, logs, wait="5", **env):
        self._env(tg, public, tempfile.mkdtemp())
        os.environ.update(env, CLOUD_HANDOVER_TIMEOUT=wait)
        app = load_app(name)
        app.persist._sql = db.sql
        app.log = lambda *a: logs.append(" ".join(str(x) for x in a))
        self.clock = Clock(app, by_hand=600)   # the look, every 10 minutes, for bots their owners deleted
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        return app

    def test_routing_survives_a_deploy(self):
        tg, db, router = FakeTG(), FakeDB(), Routine()
        self.servers += [tg, router]
        logs1 = []
        # the first server: no previous one answers its handover request
        app1 = self._boot("cloud_app_durable_1", tg, db, "http://127.0.0.1:9", logs1)
        self.assertTrue(any(l.startswith("handover: no previous server") for l in logs1), logs1)
        base1 = self._serve(app1)
        signin.create_bot(base1, tg, 52, "3001")
        wait_for(lambda: "3001" in app1.BOTS and app1.BOTS["3001"].username, "the tenant")
        t = app1.BOTS["3001"]
        tlogs = []
        t._log = lambda *a: tlogs.append(" ".join(str(x) for x in a))
        call = lambda name, **a: t.call_tool(name, a, None, "grokbot")

        # setup tools save at once, past the 10-minute throttle
        writes = len(db.writes)
        key = call("webhook_key").split()[1]
        call("set_router_webhook", url=router.url)
        self.assertEqual(db.writes[writes:].count("bot:3001"), 2)
        self.assertIn("grok.json", db.files("bot:3001", app1.persist))

        # each wake is logged; the text never is
        ev = {"chat_id": "-1009", "group": "Team", "from": "Ann", "text": "secret words", "message_id": 7}
        t.grok.P.deliver(ev, {"update_id": 9})
        t.grok.P.deliver(dict(ev, chat_id="-1010", group="Other"), {"update_id": 10})
        self.assertTrue(any("grokbot: woke the routine in" in l for l in tlogs), tlogs)
        self.assertFalse(any("secret words" in l for l in tlogs))

        # a change the throttle would still be holding back (the context buffer of a group)
        with open(os.path.join(t.dir, "unsaved-marker.json"), "w") as f: f.write("{}")
        self.assertNotIn("unsaved-marker.json", db.files("bot:3001", app1.persist))

        # a ChatGPT chat (Dots) subscribed to the bot's messages: the subscription is part of the cloud snapshot
        sub = {"user": "52", "grant": "g1", "bot": "3001", "url": "https://8.8.8.8/hook", "secret": "whsec_x", "args": {"bot": "@bot3001"},
               "exp": time.time() + 3600, "since": time.time()}
        with app1.EVENTS.lock: app1.EVENTS.subs["sub_dot"] = sub; app1.EVENTS._write()

        # a deploy: the new server's public URL still reaches the old one, which saves and hands over
        logs2 = []
        app2 = self._boot("cloud_app_durable_2", tg, db, base1, logs2)
        self.assertTrue(any(l.startswith("handover: the previous server saved its state") for l in logs2), logs2)
        self.assertTrue(app1.HANDED_OVER.is_set())
        t2 = app2.BOTS["3001"]
        self.assertTrue(os.path.exists(os.path.join(t2.dir, "unsaved-marker.json")))
        self.assertEqual((t2.grok.P.WEBHOOK, t2.grok.P.SECRET), (router.url, key))
        # the new server still wakes Dots: its subscriptions come from the restored snapshot, not the empty disk it booted on
        self.assertEqual(app2.EVENTS.subs.get("sub_dot"), sub)
        self.assertTrue(app2.EVENTS.has("3001"))

        # the old server now refuses work, so Telegram redelivers to the new one, and saves nothing more
        hook = {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"}
        self.assertEqual(_post(f"{base1}/tg/3001/{t.webhook_path}", b"{}", hook)[0], 503)
        self.assertEqual(_post(f"{base1}/mcp", b"{}", {"Content-Type": "application/json"})[0], 503)
        code, _, body = _post(f"{base1}/healthz", method="GET")
        self.assertEqual((code, json.loads(body)), (200, {"ok": True}))   # public: no bot ids or router status
        writes = len(db.writes)
        with open(os.path.join(t.dir, "late.json"), "w") as f: f.write("{}")
        app1.persist.save_all(force=True)   # what its SIGTERM handler does
        self.assertEqual(len(db.writes), writes)

        # a wrong key gets nothing
        self.assertEqual(_post(f"{base1}/_handover", b"{}", {"X-Switchboard-Handover": "nope"})[0], 404)

        # Muse, on the new server: turning it on, finishing setup and dropping a chat are saved at once too
        writes = len(db.writes)
        t2.muse.activate()
        self.assertEqual(db.writes[writes:], ["bot:3001"])
        bell = t2.muse.command("hooks", [])["bell"]
        self.assertEqual(db.writes[writes:], ["bot:3001"] * 2)
        muse = json.loads(__import__("base64").b64decode(db.files("bot:3001")["muse.json"]))
        self.assertEqual((muse["on"], muse["bell"]), (True, bell)); self.assertTrue(muse["hooks_at"])
        t2.muse.command("forget", ["-1010"])
        self.assertEqual(db.writes[writes:], ["bot:3001"] * 3)
        t2.muse.command("status", [])   # a read: no write
        self.assertEqual(len(db.writes), writes + 3)

    def test_a_crash_after_a_bot_changed_hands(self):
        """Grok Build took over Grok Bot's bot, on the connector they share. The next server, with only the database, knows."""
        tg, db, router = FakeTG(), FakeDB(), Routine(); self.servers += [tg, router]
        app1 = self._boot("cloud_app_hands_1", tg, db, "http://127.0.0.1:9", []); signin.sign_in(self._serve(app1), tg, 52, "3001", "grokbot")
        wait_for(lambda: "3001" in app1.BOTS and app1.BOTS["3001"].username and app1.BOTS["3001"].agent == "Grok Bot", "Grok Bot's bot"); t = app1.BOTS["3001"]
        t.call_tool("webhook_key", {}, None, "grokbot"); t.call_tool("set_router_webhook", {"url": router.url}, None, "grokbot"); app1.persist.save_all(force=True)
        for _ in range(2): out = t.call_tool("listen", {"chat_id": "bc-1", "take_over": True}, None, "grokbot")   # the first says what to tell the person
        self.assertTrue(out.startswith("LISTENING"), out[:200]); self.assertEqual(signin.agent_of(app1, "3001"), "Grok Build")
        app2 = self._boot("cloud_app_hands_2", tg, db, "http://127.0.0.1:9", [])   # nothing was handed over
        self.assertEqual(signin.agent_of(app2, "3001"), "Grok Build"); self.assertEqual(app2.BOTS["3001"].agent, "Grok Build")

    def test_a_server_that_cant_open_its_sign_ins_doesnt_start(self):
        """Saved with another CLOUD_KEY_SECRET. Running without them, it would save an empty list over them."""
        tg, db = FakeTG(), FakeDB(); self.servers.append(tg)
        self._boot("cloud_app_sealed_1", tg, db, "http://127.0.0.1:9", [], CLOUD_KEY_SECRET="a-test-secret-of-32-characters!!").persist.save_all(force=True)
        row = db.rows["cloud"]
        with self.assertRaises(SystemExit) as end: self._boot("cloud_app_sealed_2", tg, db, "http://127.0.0.1:9", [], CLOUD_KEY_SECRET="another-secret-of-32-characters!")
        self.assertIn("CLOUD_KEY_SECRET", str(end.exception)); self.assertEqual(db.rows["cloud"], row)

    def test_every_bot_there_is_starts(self):
        """Also one that only the database knows: the list of bots was saved before it."""
        tg, db = FakeTG(), FakeDB(); self.servers.append(tg)
        app = self._boot("cloud_app_every_bot_1", tg, db, "http://127.0.0.1:9", []); app.persist.save_all(force=True); cloud = db.rows["cloud"]
        signin.create_bot(self._serve(app), tg, 52, "3001"); wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the bot")
        app.persist.save_all(force=True); db.rows["cloud"] = cloud
        app = self._boot("cloud_app_every_bot_2", tg, db, "http://127.0.0.1:9", [])
        self.assertEqual((set(app.BOTS), set(app._registry())), ({"3001"},) * 2)

    def _deploy_with_a_slow_save(self, name, save_s, wait):
        """A deploy whose old server needs save_s seconds to save a change its throttle was holding back.
        Returns the old server's persist log, the new server's log, and whether the new one restored that change."""
        tg, db, logs1, logs2, saves = FakeTG(), FakeDB(), [], [], []
        self.servers.append(tg)
        app1 = self._boot(f"{name}_1", tg, db, "http://127.0.0.1:9", logs1)
        base1 = self._serve(app1)
        signin.create_bot(base1, tg, 52, "3001")
        wait_for(lambda: "3001" in app1.BOTS and app1.BOTS["3001"].username, "the tenant")
        app1.persist.save_all(force=True)
        with open(os.path.join(app1.BOTS["3001"].dir, "unsaved-marker.json"), "w") as f: f.write("{}")
        app1.persist.log = lambda *a: saves.append(" ".join(str(x) for x in a))

        def slow(query, params=()):
            if query.startswith("INSERT") and params[0] == "bot:3001": time.sleep(save_s)
            return db.sql(query, params)
        app1.persist._sql = slow
        app2 = self._boot(f"{name}_2", tg, db, base1, logs2, wait)
        restored = os.path.exists(os.path.join(app2.BOTS["3001"].dir, "unsaved-marker.json"))
        wait_for(lambda: any(l.startswith("handed over") for l in saves), "the old server's save")
        return saves, logs2, restored

    def test_what_a_person_did_is_saved_before_they_go_on(self):
        """A server can die without a warning (no handover, no SIGTERM): each step of theirs is in the database by then."""
        tg, db = FakeTG(), FakeDB(); self.servers.append(tg)
        app = self._boot("cloud_app_each_step", tg, db, "http://127.0.0.1:9", []); base = self._serve(app)
        saved = lambda what, *keys: wait_for(lambda: db.has_all(app, *(keys or ["cloud"])), f"{what} to be saved")
        in_db = lambda: json.loads(base64.b64decode(db.files("cloud")["oauth.json"]))
        lg = signin.open_page(base); signin.say(base, tg, 52, f"/start login_{lg['nonce']}")
        signin.create_bot(base, tg, 52, "3001"); wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the bot")
        saved("the new bot, and whose it is"); self.assertEqual(in_db()["creators"], {"3001": "52"})
        me = signin.finish(base, lg); self.assertTrue(db.has_all(app, "cloud"))
        signin.create_bot(base, tg, 52, "3002"); wait_for(lambda: "3002" in app.BOTS and app.BOTS["3002"].username, "the bot")

        req = json.loads(call(base, me["access"], "add_bot", bot="@bot3002")[0][8:])["request"]   # CONFIRM {…}
        signin.tap(base, tg, 52, f"add:{req}"); self.assertEqual(call(base, me["access"], "add_bot", request=req)[0], "ADDED @bot3002")
        saved("the bot added to the sign-in"); self.assertEqual([g["bots"] for g in in_db()["grants"].values()], [["3001", "3002"]])

        call(base, me["access"], "router_setup", session_id="cse_1", bot="@bot3001")
        signin.say(base, tg, 52, "/mybots"); signin.tap(base, tg, 52, "m:dis!:3001")   # the bot's agent is let go
        saved("the disconnected bot", "cloud", "bot:3001"); self.assertEqual(in_db()["agents"], {"3002": "Claude"})
        self.assertNotIn("router.json", db.files("bot:3001"))

        lg = signin.open_page(base); signin.say(base, tg, 52, f"/start login_{lg['nonce']}")   # and connected again
        for verb in ("ok", "go"): signin.tap(base, tg, 52, f"{verb}:{lg['nonce']}:3001")
        saved("the approved sign-in"); self.assertEqual(in_db()["agents"], {"3001": "Claude", "3002": "Claude"})

    def test_a_deleted_bot_is_gone_from_the_database_too(self):
        tg, db = FakeTG(), FakeDB(); self.servers.append(tg)
        app = self._boot("cloud_app_deleted", tg, db, "http://127.0.0.1:9", []); base = self._serve(app)
        for bot in ("3001", "3002"): signin.create_bot(base, tg, 52, bot)
        wait_for(lambda: {"3001", "3002"} <= set(app.BOTS), "the bots"); app.persist.save_all(force=True)
        self.assertEqual(set(db.rows), {"cloud", "bot:3001", "bot:3002"})
        tg.deleted.add("3001"); self.clock.turn()   # its owner deleted it in Telegram
        wait_for(lambda: "bot:3001" not in db.rows, "its saved state to go"); wait_for(lambda: db.has_all(app, "cloud"), "the bot list")
        self.assertEqual((set(app.BOTS), set(db.rows)), ({"3002"}, {"cloud", "bot:3002"}))
        self.assertNotIn("3001", base64.b64decode(db.files("cloud")["tenants.json"]).decode())

    def test_a_new_server_waits_for_a_slow_save(self):
        saves, logs, restored = self._deploy_with_a_slow_save("cloud_app_slow_save", 1.5, "10")
        self.assertTrue(any(l.startswith("handover: the previous server saved its state") for l in logs), logs)
        self.assertTrue(restored)   # the newest state, not the last throttled save
        done = next(l for l in saves if l.startswith("handed over"))
        self.assertRegex(done, r"in \d+\.\ds \(saved \d+ changed snapshot\(s\) of 2\)")   # how long, and how many

    def test_a_save_slower_than_the_wait_is_named(self):
        _, logs, _ = self._deploy_with_a_slow_save("cloud_app_slower_save", 2.5, "1")
        self.assertTrue(any(l.startswith("handover: the previous server is still saving after ") for l in logs), logs)
        self.assertFalse(any("no previous server" in l for l in logs), logs)

    def test_the_wait_is_90_seconds_unless_set(self):
        self._env(FakeTG(), "http://127.0.0.1:9", tempfile.mkdtemp())
        self.assertEqual(load_app("cloud_app_wait_set").HANDOVER_TIMEOUT, 5)
        del os.environ["CLOUD_HANDOVER_TIMEOUT"]
        self.assertEqual(load_app("cloud_app_wait_default").HANDOVER_TIMEOUT, 90)


if __name__ == "__main__":
    unittest.main()
