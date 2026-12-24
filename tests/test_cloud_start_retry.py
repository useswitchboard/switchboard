"""A bot whose start meets a network failure (a deploy's boot, a blip on the way to Telegram) is started again until it's
up. Each start gives it a new webhook address, so one left half started would get no messages until the next deploy."""
import os, tempfile, threading, time, unittest, urllib.error

import signin
from inside import MGR, Clock, FakeTG, load_app

DOWN = urllib.error.URLError(OSError(101, "Network is unreachable"))


def until(ok, timeout=10):
    end = time.time() + timeout
    while not ok():
        if time.time() > end: raise AssertionError("timed out")
        time.sleep(0.02)


class TestStartRetry(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ); self.tg = FakeTG()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "WHATSAPP_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, RELAY_SHARE="0",
                   CLOUD_STATE_DIR=tempfile.mkdtemp(), CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent")
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_start_retry"); self.app.START_RETRY_S = (0.05,)
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True)
        self.lines = []; self.app.log = lambda *a: self.lines.append(" ".join(map(str, a)))

    def tearDown(self):
        self.app.HANDED_OVER.set()   # ends any retry still waiting
        bots = list(self.app.BOTS.values())
        # A start goes on in the background (the bot's setup, the manager bot's profile). Cut off by the fake Telegram's
        # end, it logs that while Python exits, and Python then aborts the process although every test passed.
        for th in [t.setup_done for t in bots if t.setup_done] + [th for th in threading.enumerate() if th.name.endswith("(_profile)")]:
            th.join(10); self.assertFalse(th.is_alive(), f"{th.name} still runs")
        for t in bots: t.stop()
        self.tg.shutdown(); self.tg.server_close()
        os.environ.clear(); os.environ.update(self.saved)

    def fail_calls(self, method, times, error=DOWN):
        """The bots' next `times` calls of method fail. Returns the calls still to fail, [n]."""
        left, real = [times], self.app.TelegramBot._load_relay
        def load(bot, d):
            R, W = real(bot, d); call = R.messenger.call
            def flaky(m, **p):
                if m == method and left[0] > 0: left[0] -= 1; raise error
                return call(m, **p)
            R.messenger.call = flaky
            return R, W
        self.app.TelegramBot._load_relay = load
        return left

    def hooks(self, bid): return self.tg.by(bid, "setWebhook")

    def test_a_blip_before_the_webhook(self):
        app = self.app; self.fail_calls("setWebhook", 3)
        loops = []; real = app.TelegramBot._joins_loop
        app.TelegramBot._joins_loop = lambda t: (loops.append(t.id), real(t))
        t = app.start_telegram_bot("5001")
        self.assertIs(app.BOTS["5001"], t); self.assertEqual(self.hooks("5001"), [])
        until(lambda: t.setup_done)
        self.assertTrue(self.hooks("5001")[-1]["url"].endswith(t.webhook_path))   # the address this server answers at
        until(lambda: any("done after 3 more tries" in l for l in self.lines))
        time.sleep(0.2); self.assertEqual((len(self.hooks("5001")), loops), (1, ["5001"]))   # up once, its loops once
        self.assertFalse([l for l in self.lines if "Traceback" in l], self.lines)

    def test_it_waits_before_each_try(self):
        clock = Clock(self.app, by_hand=7); self.app.START_RETRY_S = (7,); left = self.fail_calls("setWebhook", 2)
        self.app.start_telegram_bot("5001"); time.sleep(0.1); self.assertEqual(left, [1])
        clock.turn(); until(lambda: left == [0]); time.sleep(0.1); self.assertEqual(self.hooks("5001"), [])
        clock.turn(); until(lambda: self.hooks("5001"))

    def test_no_token_at_boot_is_that_bots_trouble_only(self):
        app, left = self.app, [2]
        def token(bid, ask):
            if bid == "5001" and left[0] > 0: left[0] -= 1; raise DOWN
            return ask(bid)
        signin.on_bot_token(app, token)
        for b in ("5001", "5002"): app._register(b)
        app.boot()   # it used to raise, and the server never came up
        self.assertIn("5002", app.BOTS)
        until(lambda: self.hooks("5001"))
        self.assertTrue(self.hooks("5001")[-1]["url"].endswith(app.BOTS["5001"].webhook_path))

    def test_a_deleted_bot_is_forgotten_once_telegram_says_so(self):
        app, left = self.app, [1]
        def token(bid, ask):
            if left[0] > 0: left[0] -= 1; raise TimeoutError("timed out")
            return ask(bid)
        signin.on_bot_token(app, token); self.tg.deleted = {"5001"}; app._register("5001")
        app.boot(); until(lambda: "5001" not in app._registry()); self.assertNotIn("5001", app.BOTS)

    def test_the_first_getme_failing_keeps_group_mentions(self):
        self.fail_calls("getMe", 1)
        t = self.app.start_telegram_bot("5001"); self.assertEqual(t.R.handler.BOT, "bot5001")

    def test_a_refusal_is_not_retried(self):
        self.fail_calls("setWebhook", 99, urllib.error.HTTPError("u", 401, "Unauthorized", {}, None))
        self.app.start_telegram_bot("5001"); time.sleep(0.3)
        self.assertEqual(len([l for l in self.lines if "start failed" in l]), 1, self.lines); self.assertEqual(self.hooks("5001"), [])

    def test_no_retry_after_the_handover_or_once_forgotten(self):
        app = self.app; left = self.fail_calls("setWebhook", 10**6)
        app.start_telegram_bot("5001"); app.start_telegram_bot("5002"); until(lambda: left[0] < 10**6 - 4)
        app.forget_bot("5002"); app.HANDED_OVER.set(); time.sleep(0.3); left[0] = 0; time.sleep(0.3)
        self.assertEqual(self.hooks("5001") + self.hooks("5002"), [])   # the newer server's webhooks stay


if __name__ == "__main__":
    unittest.main()
