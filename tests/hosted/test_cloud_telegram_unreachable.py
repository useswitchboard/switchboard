"""The 10-minute deleted-bot check, while Telegram can't be reached: it stops at the first bot with one log line,
instead of waiting for every bot's call to time out and logging a traceback for each."""
import contextlib, io, os, tempfile, unittest, urllib.error

import signin
from inside import FakeTG
from hosted_setups import load_app
from signin import MGR


class TestDeletedBotCheckOffline(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_"))}
        env.update(TELEGRAM_API_BASE="http://127.0.0.1:1", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=tempfile.mkdtemp(),
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent")
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_telegram_unreachable")

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_stops_at_the_first_network_error(self):
        app = self.app; asked = []; lines = []
        def unreachable(bid, ask): asked.append(bid); raise urllib.error.URLError(OSError(101, "Network is unreachable"))
        signin.on_bot_token(app, unreachable)
        app.BOTS.update({"111": object(), "222": object(), "333": object()})
        app.log = lambda *a: lines.append(" ".join(map(str, a)))
        app.forget_gone()
        self.assertEqual(len(asked), 1)   # not every bot, each waiting for its own timeout
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("deleted-bot check stopped: Telegram unreachable", lines[0])
        self.assertNotIn("Traceback", lines[0])

    def test_the_log_says_when_telegram_is_gone_and_when_its_back(self):
        app, tg, err = self.app, FakeTG(), io.StringIO(); self.addCleanup(tg.shutdown); app.log = lambda *a: None; app.BOTS["111"] = object()
        with contextlib.redirect_stderr(err):
            app.forget_gone(); app.forget_gone()
            os.environ["TELEGRAM_API_BASE"] = f"http://127.0.0.1:{tg.server_address[1]}"; app.forget_gone(); app.forget_gone()
        self.assertEqual([l.split(":")[0].split(" after")[0] for l in err.getvalue().splitlines()], ["Telegram unreachable", "Telegram reachable again"])


if __name__ == "__main__":
    unittest.main()
