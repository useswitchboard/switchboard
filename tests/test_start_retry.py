"""A bot whose start meets a network failure (a deploy's boot, a blip on the way to Telegram) is started again until it's
up. One left half started would get no messages until the next deploy."""
import time, unittest, urllib.error

import setups
from inside import Clock

DOWN = urllib.error.URLError(OSError(101, "Network is unreachable"))


def until(ok, timeout=10):
    end = time.time() + timeout
    while not ok():
        if time.time() > end: raise AssertionError("timed out")
        time.sleep(0.02)


class TestStartRetry(setups.WebServer, unittest.TestCase):
    def setUp(self):
        super().setUp(); self.app.START_RETRY_S = (0.05,)
        self.lines = []; self.app.log = lambda *a: self.lines.append(" ".join(map(str, a)))

    def start(self, bot="5001"): return self.app.start_telegram_bot(bot, f"{bot}:made-up")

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
        t = self.start()
        self.assertIs(app.BOTS["5001"], t); self.assertEqual(self.hooks("5001"), [])
        until(lambda: t.setup_done)
        self.assertTrue(self.hooks("5001")[-1]["url"].endswith(t.webhook_path))   # the address this server answers at
        until(lambda: any("done after 3 more tries" in l for l in self.lines))
        time.sleep(0.2); self.assertEqual((len(self.hooks("5001")), loops), (1, ["5001"]))   # up once, its loops once
        self.assertFalse([l for l in self.lines if "Traceback" in l], self.lines)

    def test_it_waits_before_each_try(self):
        clock = Clock(self.app, by_hand=7); self.app.START_RETRY_S = (7,); left = self.fail_calls("setWebhook", 2)
        self.start(); time.sleep(0.1); self.assertEqual(left, [1])
        clock.turn(); until(lambda: left == [0]); time.sleep(0.1); self.assertEqual(self.hooks("5001"), [])
        clock.turn(); until(lambda: self.hooks("5001"))

    def test_the_first_getme_failing_keeps_group_mentions(self):
        self.fail_calls("getMe", 1)
        t = self.start(); until(lambda: t.setup_done); self.assertEqual((t.R.handler.BOT, t.username), ("bot5001", "bot5001"))

    def test_a_refusal_is_not_retried(self):
        self.fail_calls("setWebhook", 99, urllib.error.HTTPError("u", 401, "Unauthorized", {}, None))
        self.start(); time.sleep(0.3)
        self.assertEqual(len([l for l in self.lines if "start failed" in l]), 1, self.lines); self.assertEqual(self.hooks("5001"), [])

    def test_no_retry_after_the_handover_or_once_stopped(self):
        app = self.app; left = self.fail_calls("setWebhook", 10**6)
        self.start(); self.start("5002"); until(lambda: left[0] < 10**6 - 4)
        app.stop_bot("5002"); app.HANDED_OVER.set(); time.sleep(0.3); left[0] = 0; time.sleep(0.3)
        self.assertEqual(self.hooks("5001") + self.hooks("5002"), [])   # the newer server's webhooks stay


if __name__ == "__main__":
    unittest.main()
