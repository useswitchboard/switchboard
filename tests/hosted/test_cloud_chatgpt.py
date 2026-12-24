"""ChatGPT's custom connector signs in on the hosted server, offline: it registers a chatgpt.com callback, its token is
ChatGPT's, and the bot takes its name and mark. test_chatgpt.py has what it does then. Uses the fake Telegram API from
inside.py; never a real token."""
import json, os, sys, tempfile, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signin  # noqa: E402
from inside import FakeTG, wait_for  # noqa: E402
from hosted_setups import load_app  # noqa: E402
from signin import MGR  # noqa: E402


class TestCloudChatGPT(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_chatgpt_signs_in(self):
        tg = FakeTG()
        d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_chatgpt_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        # Ann (52) creates a bot through the manager bot
        signin.create_bot(base, tg, 52, "3001")
        wait_for(lambda: "3001" in app.BOTS and app.BOTS["3001"].username, "the tenant")

        # ChatGPT's connector signs in: it registers a chatgpt.com callback, as client "ChatGPT"
        lg = signin.open_page(base, "chatgpt", signin.register(base, "chatgpt", "ChatGPT")); page = lg["html"]
        self.assertIn("to connect ChatGPT.", page)
        self.assertIn("chatgpt-mark.svg", page)
        self.assertEqual(urllib.request.urlopen(f"{base}/assets/chatgpt-mark.svg").status, 200)
        signin.say(base, tg, 52, f"/start login_{lg['nonce']}")
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Connect ChatGPT to your bot"), ask["text"])
        self.assertIn("chatgpt.com", ask["text"])
        kb = json.loads(ask["reply_markup"])["inline_keyboard"]
        self.assertEqual(kb[0][0]["text"], "✅ Use @bot3001")
        self.assertIn("name=ChatGPT", kb[1][0]["url"])   # a new bot from here is named for ChatGPT
        for data in (kb[0][0]["callback_data"], "go:" + kb[0][0]["callback_data"][3:]): signin.tap(base, tg, 52, data)
        tok = signin.finish(base, lg)["access"]
        self.assertEqual(signin.platform_of(app, tok), "chatgpt")
        self.assertEqual(signin.agent_of(app, "3001"), "ChatGPT")
        wait_for(lambda: tg.by("3001", "setMyName"), "the bot's name")
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "ChatGPT")
        wait_for(lambda: tg.by("3001", "setMyProfilePhoto"), "the bot's picture")   # ChatGPT's mark, not a generated one
        srv.shutdown(); tg.shutdown()


if __name__ == "__main__":
    unittest.main()
