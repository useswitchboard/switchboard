"""Plugins (server/plugins.py): off unless CLOUD_PLUGINS names a module; then every update in, every API request out and the
server's events reach the plugin, off the delivery path. A plugin that raises, blocks or isn't installed never stops the
server, its routes come after the server's own, and no hook's data holds a token. Offline, against the fake Telegram API."""
import importlib, io, json, os, sys, tempfile, threading, time, unittest, urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _post, load_app  # noqa: E402
from test_cloud_grokbot import wait_for  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def until(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond(): return True
        time.sleep(0.05)
    return cond()


class TestPluginsModule(unittest.TestCase):
    def setUp(self):
        from server import plugins
        self.P = importlib.reload(plugins)
        self.logs = []

    def tearDown(self):
        self.P.load("")

    def test_off_when_unset(self):
        self.assertEqual(self.P.load(None), []); self.assertFalse(self.P.ACTIVE)
        self.P.inbound("1", "telegram", {}); self.P.event("1", "log", {})   # no queue, no thread: nothing happens
        self.assertIsNone(self.P.http("GET", "/fake/x", "", {}, b""))

    def test_a_missing_module_is_skipped(self):
        self.assertEqual(self.P.load("no_such_plugin_here", lambda *a: self.logs.append(" ".join(map(str, a)))), [])
        self.assertFalse(self.P.ACTIVE)
        self.assertTrue(any("no_such_plugin_here not loaded" in x for x in self.logs), self.logs)

    def test_a_plugin_from_a_folder(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "folder_plugin_x.py"), "w") as f: f.write("HIT = []\ndef setup(api): api.on_event(lambda *a: HIT.append(a))\n")
        os.environ["CLOUD_PLUGINS_PATH"] = d
        try:
            self.assertEqual(self.P.load("folder_plugin_x"), ["folder_plugin_x"])
            self.P.event("1", "log", {}); import folder_plugin_x
            self.assertTrue(until(lambda: folder_plugin_x.HIT))
        finally:
            os.environ.pop("CLOUD_PLUGINS_PATH", None); sys.path.remove(d)

    def test_routes_stay_clear_of_the_servers_own(self):
        api = self.P.Api()
        for bad in ("/mcp/", "/tg/", "/muse/", "/.well-known/", "/setup/", "fake/", "/", "/x"):
            with self.assertRaises(ValueError, msg=bad): api.route(bad, lambda r: (200, {}, b""))
        api.route("/support/", lambda r: (200, {}, b"")); api.route("/s/", lambda r: (200, {}, b""))

    def test_a_raising_hook_is_logged_and_the_next_one_runs(self):
        import fake_plugin, fake_plugin_bad
        fake_plugin.INBOUND.clear(); fake_plugin_bad.CALLS.clear()
        self.assertEqual(self.P.load("fake_plugin_bad,fake_plugin", lambda *a: self.logs.append(" ".join(map(str, a)))),
                         ["fake_plugin_bad", "fake_plugin"])
        self.P.inbound("7", "telegram", {"update_id": 1})   # returns at once; the worker runs both
        self.assertTrue(until(lambda: fake_plugin.INBOUND and fake_plugin_bad.CALLS))
        self.assertEqual(fake_plugin.INBOUND[-1], ("7", "telegram", {"update_id": 1}))
        self.assertTrue(until(lambda: any("a hook failed" in x for x in self.logs)), self.logs)

    def test_a_blocking_plugin_drops_items_instead_of_waiting(self):
        os.environ["CLOUD_PLUGINS_QUEUE"] = "3"
        try:
            P = importlib.reload(self.P)
            gate = threading.Event()
            mod = type(sys)("blocking_plugin"); mod.setup = lambda api: api.on_event(lambda *a: gate.wait(5))
            sys.modules["blocking_plugin"] = mod
            P.load("blocking_plugin", lambda *a: self.logs.append(" ".join(map(str, a))))
            t0 = time.time()
            for i in range(50): P.event("1", "log", {"i": i})
            self.assertLess(time.time() - t0, 1)   # never waits for the plugin
            self.assertGreater(P._dropped[0], 0)
            self.assertTrue(any("queue full" in x for x in self.logs), self.logs)
            gate.set()
        finally:
            os.environ.pop("CLOUD_PLUGINS_QUEUE", None); sys.modules.pop("blocking_plugin", None)


class TestCloudPlugins(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def boot(self, plugins_env):
        tg, d = FakeTG(), tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        if plugins_env: env["CLOUD_PLUGINS"] = plugins_env
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_plugins_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True); app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(lambda: ([t.stop() for t in list(app.BOTS.values())], srv.shutdown(), tg.shutdown()))
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}
        upd = {"update_id": 1, "managed_bot": {"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}}}
        _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(upd).encode(), mh)
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the bot")
        return app, tg, base

    def dm(self, app, base, text, uid=52, n=5):
        t = app.BOTS["3001"]
        u = {"update_id": n, "message": {"message_id": n, "date": int(time.time()), "chat": {"id": uid, "type": "private"},
                                         "from": {"id": uid, "first_name": "Ann"}, "text": text}}
        return _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(u).encode(),
                     {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})[0]

    def test_a_delivered_event_names_its_message_for_the_plugins_only(self):
        import fake_plugin, types
        from server import plugins
        from server.apps import events
        plugins.load("fake_plugin"); fake_plugin.EVENTS.clear()
        try:
            seen = []
            R = types.SimpleNamespace(bot_id="3001", events=types.SimpleNamespace(OBSERVER=lambda k, d: seen.append(d)))
            R.events.observe = lambda kind, d, u=None: events.observe(R, kind, d, u)
            d = {"chat_id": -5, "text": "hi"}
            events.observe(R, "emitted", d, {"update_id": 1, "message": {"message_id": 77, "chat": {"id": -5}}})
            self.assertTrue(until(lambda: fake_plugin.EVENTS))
            self.assertEqual(fake_plugin.EVENTS[0][:2], ("3001", "emitted"))
            self.assertEqual(fake_plugin.EVENTS[0][2]["message_id"], 77)
            self.assertNotIn("message_id", d); self.assertNotIn("message_id", seen[0])   # the agent's event and analytics: as they were
        finally:
            plugins.load(None)

    def test_the_plugin_sees_updates_requests_and_events(self):
        import fake_plugin
        for x in (fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS): x.clear()
        app, tg, base = self.boot("fake_plugin")
        self.assertEqual(self.dm(app, base, "hello PLUM-7"), 200)
        self.assertTrue(until(lambda: any(u.get("message", {}).get("text") == "hello PLUM-7" for b, a, u in fake_plugin.INBOUND)))
        self.assertEqual({(b, a) for b, a, _ in fake_plugin.INBOUND if b == "3001"}, {("3001", "telegram")})
        # every API request the bot made, with its answer: setWebhook at start, the not-set-up reply to the DM
        self.assertTrue(until(lambda: any(m == "sendMessage" and b == "3001" for b, a, m, p, r in fake_plugin.OUTBOUND)))
        sent = next(p for b, a, m, p, r in fake_plugin.OUTBOUND if m == "sendMessage" and b == "3001")
        self.assertEqual(sent["chat_id"], 52)
        self.assertTrue(any(m == "setWebhook" for b, a, m, p, r in fake_plugin.OUTBOUND))
        self.assertTrue(until(lambda: any(k == "log" and b == "3001" for b, k, d in fake_plugin.EVENTS)))
        # no hook's data holds a token (the fake's tokens are "<id>:token-of-<id>")
        dump = json.dumps([fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS], default=str)
        self.assertNotIn("token-of", dump); self.assertNotIn(MGR, dump)
        self.assertNotIn(app.BOTS["3001"].webhook_secret, dump); self.assertNotIn(app.BOTS["3001"].webhook_path, dump)

        # a tool call is an event: name, platform, time, ok
        t = app.BOTS["3001"]
        class Req:   # just enough of a request for H.tool_call's SSE answer
            headers = {}; wfile = io.BytesIO()
            def send_response(self, *a): pass
            def send_header(self, *a): pass
            def end_headers(self): pass
        app.H.tool_call(Req(), t, 1, {"name": "no_such_tool", "arguments": {"chat": "52"}}, "claude")
        self.assertTrue(until(lambda: any(k == "tool" and d["name"] == "no_such_tool" for b, k, d in fake_plugin.EVENTS)))
        tool = next(d for b, k, d in fake_plugin.EVENTS if k == "tool")
        self.assertEqual((tool["platform"], tool["ok"]), ("claude", False)); self.assertIn("seconds", tool)
        self.assertEqual(tool["chat"], "52")

        # its routes answer after the server's own; the server's paths stay the server's
        bots = json.loads(urllib.request.urlopen(f"{base}/fake/bots").read())
        self.assertEqual(bots[0]["id"], "3001"); self.assertEqual(bots[0]["owner"], "52")
        self.assertNotIn("token", json.dumps(bots))
        self.assertEqual(_post(f"{base}/fake/echo", b"ping")[2], b"ping")
        tg.chats = {("3001", "52"): {"id": 52, "type": "private", "first_name": "Ann", "username": "ann"}}
        g = json.loads(urllib.request.urlopen(f"{base}/fake/groups").read())
        self.assertEqual(g["groups"], {"mode": "mention", "groups": {}})
        self.assertEqual(g["owner"], {"name": "Ann", "username": "ann", "type": "private"})
        self.assertTrue(bots[0]["added"])
        self.assertEqual(json.loads(urllib.request.urlopen(f"{base}/fake/profile").read()), {"name": "Claude", "photo": False})
        self.assertEqual(_post(f"{base}/fake/boom", b"")[0], 500)
        self.assertEqual(_post(f"{base}/nothing-here", b"")[0], 404)
        code = _post(f"{base}/mcp", b"{}", method="GET")[0]
        self.assertEqual(code, 405)

    def test_an_owner_who_never_opened_the_bot_is_named_by_the_manager_bot(self):
        app, tg, base = self.boot("fake_plugin")
        mgr = MGR.split(":")[0]
        ann = {"id": 52, "type": "private", "first_name": "Ann", "last_name": "Lee", "username": "ann"}
        # the bot can't see its owner (they never opened it): the manager bot, which they started, names them
        tg.chats = {(mgr, "52"): ann}
        self.assertEqual(app._plugin_chat_info("3001", "52"), {"name": "Ann Lee", "username": "ann", "type": "private"})
        # the bot's own answer comes first; the manager bot isn't asked
        tg.chats = {("3001", "52"): dict(ann, username="ann_bot_view"), (mgr, "52"): ann}
        n = len(tg.by(mgr, "getChat"))
        self.assertEqual(app._plugin_chat_info("3001", "52")["username"], "ann_bot_view")
        self.assertEqual(len(tg.by(mgr, "getChat")), n)
        # someone else the bot can't see is never asked of the manager bot
        tg.chats = {(mgr, "77"): dict(ann, id=77)}
        with self.assertRaises(Exception): app._plugin_chat_info("3001", "77")
        self.assertEqual([p["chat_id"] for p in tg.by(mgr, "getChat")], ["52"])
        # nobody can say: it raises, so a plugin keeps the name it had
        tg.chats = {}
        with self.assertRaises(LookupError): app._plugin_chat_info("3001", "52")

    def test_the_manager_bots_chats_reach_the_plugin_and_its_tokens_never_do(self):
        import fake_plugin
        for x in (fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS): x.clear()
        app, tg, base = self.boot("fake_plugin")   # its managed_bot update: the manager fetched the new bot's token
        u = {"update_id": 2, "message": {"message_id": 11, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                         "from": {"id": 52, "first_name": "Ann"}, "text": "hi, I need help"}}
        mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}
        self.assertEqual(_post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(u).encode(), mh)[0], 200)
        self.assertTrue(until(lambda: any(b == "manager" and m == "sendMessage" for b, a, m, p, r in fake_plugin.OUTBOUND)))
        mine = [(a, u) for b, a, u in fake_plugin.INBOUND if b == "manager"]
        self.assertIn(("telegram", u), mine)
        self.assertTrue(any("managed_bot" in x for _, x in mine))
        sent = next((p, r) for b, a, m, p, r in fake_plugin.OUTBOUND if b == "manager" and m == "sendMessage")
        self.assertEqual(str(sent[0]["chat_id"]), "52"); self.assertTrue(sent[1]["ok"])
        # only its chats' requests: never getManagedBotToken (its answer is a token), its webhook or its profile
        self.assertTrue(tg.by(MGR.split(":")[0], "getManagedBotToken"))
        self.assertEqual({m for b, a, m, p, r in fake_plugin.OUTBOUND if b == "manager"} - {"sendMessage", "editMessageText",
                         "editMessageReplyMarkup", "answerCallbackQuery", "deleteMessage"}, set())
        dump = json.dumps([fake_plugin.INBOUND, fake_plugin.OUTBOUND], default=str)
        self.assertNotIn("token-of", dump); self.assertNotIn(MGR, dump); self.assertNotIn(app.AUTH.mhook, dump)
        # a bad secret: not the manager's update, and not the plugin's either
        n = len(fake_plugin.INBOUND)
        self.assertEqual(_post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(u).encode(), dict(mh, **{"X-Telegram-Bot-Api-Secret-Token": "x"}))[0], 403)
        time.sleep(0.2); self.assertEqual(len(fake_plugin.INBOUND), n)

    def test_a_broken_plugin_never_stops_delivery(self):
        import fake_plugin_bad
        fake_plugin_bad.CALLS.clear()
        app, tg, base = self.boot("fake_plugin_bad,not_installed_plugin")
        self.assertEqual(self.dm(app, base, "still delivered"), 200)
        self.assertTrue(until(lambda: tg.by("3001", "sendMessage")))   # the bot still answers (not set up yet)
        self.assertTrue(until(lambda: fake_plugin_bad.CALLS))

    def test_unset_nothing_runs(self):
        import fake_plugin
        for x in (fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS): x.clear()
        app, tg, base = self.boot(None)
        self.assertEqual(self.dm(app, base, "hi"), 200)
        from server import plugins
        self.assertFalse(plugins.ACTIVE)
        self.assertEqual((fake_plugin.INBOUND, fake_plugin.OUTBOUND, fake_plugin.EVENTS), ([], [], []))
        self.assertEqual(_post(f"{base}/fake/echo", b"x")[0], 404)


if __name__ == "__main__":
    unittest.main()
