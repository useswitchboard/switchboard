"""The 10-minute deleted-bot check, while Telegram can't be reached: it stops at the first bot with one log line,
instead of waiting for every bot's call to time out and logging a traceback for each."""
import os, tempfile, unittest, urllib.error

from test_cloud import MGR, load_app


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
        class Auth:
            def bot_deleted(self, bid):
                asked.append(bid); raise urllib.error.URLError(OSError(101, "Network is unreachable"))
        saved = app.BOTS.copy(), app.AUTH, app.log
        try:
            app.BOTS.clear(); app.BOTS.update({"111": object(), "222": object(), "333": object()})
            app.AUTH = Auth(); app.log = lambda *a: lines.append(" ".join(map(str, a)))
            app.forget_gone()
        finally:
            app.BOTS.clear(); app.BOTS.update(saved[0]); app.AUTH, app.log = saved[1], saved[2]
        self.assertEqual(len(asked), 1)   # not every bot, each waiting for its own timeout
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("deleted-bot check stopped: Telegram unreachable", lines[0])
        self.assertNotIn("Traceback", lines[0])


if __name__ == "__main__":
    unittest.main()
