"""Grok Bot on the hosted server, offline: a bot created through the manager bot, Grok Bot's connector signing in (it
registers Cursor's OAuth callback), a second bot, and picking a bot again after its routine is gone. test_grokbot.py has
what it does with a bot. Uses the fake Telegram API from inside.py; never a real token."""
import json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signin  # noqa: E402
from inside import FakeTG, Routine, _post, call, wait_for  # noqa: E402
from hosted_setups import load_app  # noqa: E402
from signin import MGR  # noqa: E402


class TestCloudGrokBot(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_grokbot_signs_in(self):
        tg, router = FakeTG(), Routine()
        d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0", RELAY_DIRECT_ALLOW_HTTP="1")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_grok_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        # Ann (52) creates a bot through the manager bot
        signin.create_bot(base, tg, 52, "3001")
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the tenant")
        t = app.BOTS["3001"]
        hook_hdr = {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"}

        def to_bot(u): return _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(u).encode(), hook_hdr)[0]

        # Grok Bot's connector signs in: it registers Cursor's callback (and a localhost one, which is dropped)
        lg = signin.open_page(base, "grokbot", signin.register(base, "grokbot", "Cursor", "http://localhost:8787/callback"))
        self.assertIn("Plug the cord into <b>Telegram</b> to connect Grok Bot.", lg["html"])
        signin.say(base, tg, 52, f"/start login_{lg['nonce']}")
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Connect Grok Bot to your bot"))
        kb = json.loads(ask["reply_markup"])["inline_keyboard"]
        self.assertEqual(kb[0][0]["text"], "✅ Use @bot3001"); self.assertEqual(kb[1][0]["text"], "🤖 Create a new bot instead")   # their bot, not connected to anything yet
        for data in (kb[0][0]["callback_data"], "go:" + kb[0][0]["callback_data"][3:]): signin.tap(base, tg, 52, data)   # confirmed
        me = signin.finish(base, lg)
        self.assertEqual(signin.platform_of(app, me["access"]), "grokbot")
        # approving names the bot GrokBot with Grok Bot's own mark, uploaded as it is (not a generated picture)
        for _ in range(100):
            if tg.by("3001", "setMyName") and tg.by("3001", "setMyProfilePhoto"): break
            time.sleep(0.1)
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "GrokBot")
        self.assertEqual(len(tg.by("3001", "setMyProfilePhoto")), 1)
        # a refreshed token is still Grok Bot's
        st, ref = signin.refresh(base, me)
        self.assertEqual(st, 200, ref)
        tok = me["access"]
        self.assertEqual(signin.platform_of(app, tok), "grokbot")

        # its routine is set up: the bot is live, under the Bot's own name
        call(base, tok, "identity", name="SB Grok C")
        call(base, tok, "webhook_key")
        self.assertEqual(call(base, tok, "set_router_webhook", url=router.url), ("ok: Telegram events now wake that routine", False))

        # a second Grok Bot on the same connector sees the bot live, so it gets a new one instead of taking it over
        self.assertIn('"state": "live"', call(base, tok, "bots")[0])
        out = call(base, tok, "add_bot")[0]
        self.assertTrue(out.startswith("ADD "), out); self.assertIn("https://cloud.test/add?r=", out)

        # Ann created the bot, so it's hers before she writes (no claim step to spend her first DM on). /start gets the
        # help text (handled in code, no wake)
        self.assertEqual(t.owner(), "52")
        self.assertFalse(any("You're now this bot's owner" in json.dumps(m) for m in tg.by("3001", "reply")))
        dm = {"update_id": 5, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                          "from": {"id": 52, "first_name": "Ann"}, "text": "/start"}}
        self.assertEqual(to_bot(dm), 200); self.assertEqual(t.owner(), "52"); self.assertEqual(router.posts, [])
        # Ann signs a new Bot in and picks this bot in the manager bot (its old routine is gone). Her pick counts,
        # though the old routine is still on record: the bot shows free, so the new Bot sets it up instead of asking
        # for a new bot
        app.on_connected("3001", "Grok Bot")
        wait_for(lambda: t.reconnecting(), "the reconnect")
        self.assertIn('"state": "free"', call(base, tok, "bots")[0])
        # its new routine makes it live again, and the bot says so
        says = lambda: [m["text"] for m in tg.by("3001", "sendMessage")]; n = len(says())
        call(base, tok, "webhook_key")
        self.assertEqual(call(base, tok, "set_router_webhook", url=router.url)[1], False)
        self.assertFalse(t.reconnecting()); self.assertIn('"state": "live"', call(base, tok, "bots")[0])
        self.assertEqual([m for m in says()[n:] if m.startswith("🟢 I'm ready.")], ["🟢 I'm ready. SB Grok C is listening: say hi!"])
        srv.shutdown(); tg.shutdown(); router.shutdown()


if __name__ == "__main__":
    unittest.main()
