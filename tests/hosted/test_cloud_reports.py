"""What the hosted server adds to the core's reports (test_reports.py): analytics listens, and a tool call says whose it was and
which AI model made it."""
import contextlib, io, sys, unittest
from unittest import mock

import hosted_setups
from inside import ROOT, http, wait_for
from setups import BOT, OWNER

sys.path.insert(0, ROOT)
from server import reports  # noqa: E402
from server.hosted import analytics  # noqa: E402
from server.apps.telegram import reach  # noqa: E402


class TestAnalyticsListens(unittest.TestCase):
    def tearDown(self): reports.listen()

    def test_analytics_hears_of_an_outage_of_telegram_once(self):
        """No person's event, whichever bot's calls failed. (test_monitoring.py has what else analytics sends.)"""
        reports.listen(analytics)
        with mock.patch.object(analytics, "TOKEN", "phc_test"), mock.patch.object(analytics, "capture") as sent, contextlib.redirect_stderr(io.StringIO()):
            for _ in range(3): reach.failed(OSError(101, "Network is unreachable"))
            reach.ok(); reach.ok()
        self.assertEqual(sent.call_args_list, [
            mock.call("sb_telegram_unreachable", "switchboard-server", {"reason": "[Errno 101] Network is unreachable"}, person_profile=False),
            mock.call("sb_telegram_reachable", "switchboard-server", {"seconds": 0, "failed_calls": 3}, person_profile=False)])


class TestWhoCalled(hosted_setups.OneBot, unittest.TestCase):
    def test_the_person_and_the_model(self):
        t, tok = self.set_up(); got = []
        class Hears:
            def connected(self, *a, **kw): got.append(("connected", a[:2]))
            def tool_called(self, user, bot, tool, description, started, error, model, **kw): got.append((tool, (user, bot, model)))
        self.app.reports.listen(Hears())
        def ask(method, **params):
            code, _, body = http(self.base + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, {"Authorization": f"Bearer {tok}"}); self.assertEqual(code, 200); return body
        ask("initialize", protocolVersion="2025-06-18", clientInfo={"name": "MadeUp", "version": "1"}, capabilities={})
        self.assertIn(b"@bot3001", ask("tools/call", name="bots", arguments={"llm_model": "made-up-model", "session_id": "s"}))
        ask("tools/call", name="react", arguments={"chat": "1", "message_id": 1, "emoji": "x"})
        wait_for(lambda: len(got) == 3, "the reports")
        self.assertEqual(got, [("connected", (str(OWNER), BOT)), ("bots", (str(OWNER), None, ("made-up-model", "self_reported"))), ("react", (str(OWNER), BOT, (None, None)))])


if __name__ == "__main__":
    unittest.main()
