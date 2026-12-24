"""Reports (server/reports.py): the core says what happened, and whoever started the server decides who listens. A listener
that fails is logged and skipped: the message still reaches the agent, and the next listener still hears of it."""
import ast, contextlib, glob, io, os, sys, types, unittest
from unittest import mock

import setups
from inside import ROOT, wait_for
from setups import BOT, OWNER

sys.path.insert(0, ROOT)
from server import analytics, reports  # noqa: E402
from server.apps.telegram import reach  # noqa: E402

CORE = ("server/bot.py", "server/relay.py", "server/apps/**/*.py", "server/connector/**/*.py", "server/agents/**/*.py")
SAID = "a made-up question"


class Hears:
    """A listener that keeps what it hears: [(report, what it holds)]."""
    def __init__(self): self.got = []

    def __getattr__(self, name):
        if name.startswith("_") or name == "enabled": raise AttributeError(name)
        return lambda *a, **kw: self.got.append((name, a, kw))

    def names(self): return {name for name, _, _ in self.got}


class Fails(Hears):
    """A listener where every report fails, with an error that quotes what it was told."""
    def __getattr__(self, name):
        heard = super().__getattr__(name)
        def fail(*a, **kw): heard(*a, **kw); raise RuntimeError(f"it can't take {a} {kw}")
        return fail


class TestReports(unittest.TestCase):
    def tearDown(self): reports.listen()

    def test_with_no_listener_a_report_does_nothing(self):
        self.assertFalse(reports.heard("message")); reports.event("1", "log", {}); reports.telegram_reachable(5, 2)

    def test_a_listener_hears_what_it_has_a_function_for_while_its_on(self):
        got = []; on = types.SimpleNamespace(event=lambda *a: got.append(a), enabled=lambda: True)
        reports.listen(on); reports.event("1", "log", {}); reports.telegram_unreachable("made-up reason")
        self.assertEqual(got, [("1", "log", {})]); self.assertEqual((reports.heard("event"), reports.heard("message")), (True, False))
        on.enabled = lambda: False; reports.event("2", "log", {}); self.assertEqual(len(got), 1); self.assertFalse(reports.heard("event"))

    def test_one_that_cant_say_whether_its_on_is_skipped(self):
        hears = Hears(); broken = types.SimpleNamespace(event=lambda *a: None, enabled=lambda: 1 / 0); reports.listen(broken, hears)
        with contextlib.redirect_stderr(io.StringIO()) as err: reports.event("1", "log", {})
        self.assertEqual(hears.got, [("event", ("1", "log", {}), {})]); self.assertIn("SimpleNamespace.enabled failed: ZeroDivisionError (test_reports.py:", err.getvalue())

    def test_analytics_hears_of_an_outage_of_telegram_once(self):
        """No person's event, whichever bot's calls failed. (test_monitoring.py has what else analytics sends.)"""
        reports.listen(analytics)
        with mock.patch.object(analytics, "TOKEN", "phc_test"), mock.patch.object(analytics, "capture") as sent, contextlib.redirect_stderr(io.StringIO()):
            for _ in range(3): reach.failed(OSError(101, "Network is unreachable"))
            reach.ok(); reach.ok()
        self.assertEqual(sent.call_args_list, [
            mock.call("sb_telegram_unreachable", "switchboard-server", {"reason": "[Errno 101] Network is unreachable"}, person_profile=False),
            mock.call("sb_telegram_reachable", "switchboard-server", {"seconds": 0, "failed_calls": 3}, person_profile=False)])

    def test_the_core_knows_no_listener(self):
        """test_border.py holds the analytics to it; this, the plugins too."""
        found = []
        for p in (p for where in CORE for p in glob.glob(os.path.join(ROOT, where), recursive=True)):
            with open(p, encoding="utf-8") as f: tree = ast.parse(f.read())
            for n in ast.walk(tree):
                names = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    [n.module or ""] + [f"{n.module}.{a.name}" for a in n.names] if isinstance(n, ast.ImportFrom) else []
                found += [f"{os.path.relpath(p, ROOT)}:{n.lineno}" for x in names if x.startswith(("server.analytics", "server.plugins"))]
        self.assertEqual(found, [], "the core reports what happened with server/reports.py")


class TestAFailingListener(setups.OneBot, unittest.TestCase):
    def test_it_never_stops_a_message(self):
        t, tok = self.set_up(); fails, hears = Fails(), Hears(); self.app.reports.listen(fails, hears)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.dm(OWNER, SAID)
            wait_for(lambda: SAID in self.call(tok, "next_events", mcp_tool_timeout="2400000", wait_s=5), "their message, at the agent")
            self.assertTrue(self.call(tok, "send", chat=str(OWNER), text="a made-up answer").startswith("sent"))
        self.assertTrue(any("a made-up answer" in str(p) for p in self.tg.by(BOT, "reply")), "the answer didn't reach Telegram")
        for who in (fails, hears): self.assertLessEqual({"inbound", "outbound", "event", "bot_event", "message"}, who.names())
        said = [ln for ln in err.getvalue().splitlines() if ln.startswith("[reports] ")]
        self.assertTrue(any(ln.startswith("[reports] Fails.message failed: RuntimeError (test_reports.py:") for ln in said), said[:5])
        self.assertNotIn(SAID, "".join(said)); self.assertNotIn("a made-up answer", "".join(said))


if __name__ == "__main__":
    unittest.main()
