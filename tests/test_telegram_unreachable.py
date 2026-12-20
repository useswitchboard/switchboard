"""When the server can't reach Telegram (no route, TLS handshake timing out), an agent's reply waits in the bot's outbox
and goes out once Telegram answers again, the agent is told so, and the outage is logged once, not per call."""
import contextlib, io, itertools, os, sys, tempfile, time, unittest, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.relay import Relay  # noqa: E402
from server.apps.replies import Queued  # noqa: E402
from server.apps.telegram import api, reach  # noqa: E402

api.OUTBOX_RETRY = 0.05   # the outbox tries again every 50 ms here
_ids = itertools.count(8810)
SENDS = ("sendRichMessage", "sendMessage", "sendDocument")


def _relay():
    """A bot whose Telegram calls go to a fake: net["up"] False makes every call fail like the 2026-12-20 outage."""
    R = Relay(tempfile.mkdtemp(), "telegram", f"{next(_ids)}:fake")
    T = R.messenger; calls = []; net = {"up": True, "refuse": None}
    def call(method, **p):
        calls.append((method, p))
        if not net["up"]: raise urllib.error.URLError(OSError(101, "Network is unreachable"))
        if net["refuse"] == method: raise urllib.error.HTTPError("", 400, "Bad Request: message is too long", {}, None)
        return {"ok": True, "result": {"message_id": len(calls)}} if method in SENDS else {"ok": True, "result": True}
    T.call = call
    return R, T, calls, net


def _sent(calls): return [p.get("text") or p.get("rich_message") for m, p in calls if m in SENDS]


def _wait(cond, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        if cond(): return True
        time.sleep(0.02)
    return False


class TestTelegramUnreachable(unittest.TestCase):
    def tearDown(self): reach.ok()   # one state for the process: leave it reachable

    def test_reply_waits_and_goes_out_when_telegram_is_back(self):
        R, T, calls, net = _relay()
        net["up"] = False
        with self.assertRaises(Queued) as q: T.send("-100", "first reply")
        assert "queued" in str(q.exception) and "Don't send it again" in str(q.exception)
        assert [m for m, _ in calls if m in SENDS] == ["sendMessage"], calls   # one try: no plain-text fallback
        calls.clear()
        with self.assertRaises(Queued): T.send("-100", "second reply")
        assert not [m for m, _ in calls if m in SENDS], calls   # behind the first: not even tried
        assert len(T._OUTBOX) == 2
        net["up"] = True
        assert _wait(lambda: not T._OUTBOX), T._OUTBOX
        assert _sent(calls) == ["first reply", "second reply"], calls   # in order
        assert _wait(lambda: not T._OUTBOX_RUN[0])                   # and the thread is done

    def test_no_format_fallbacks_while_offline(self):
        R, T, calls, net = _relay()
        net["up"] = False
        with self.assertRaises(Queued): T.send("-100", "a **rich** reply")
        assert [m for m, _ in calls if m in SENDS] == ["sendRichMessage"], calls   # not HTML, then plain, too
        net["up"] = True
        assert _wait(lambda: not T._OUTBOX)
        assert [m for m, _ in calls if m in SENDS] == ["sendRichMessage", "sendRichMessage"]

    def test_a_refusal_is_not_queued(self):
        R, T, calls, net = _relay()
        net["refuse"] = "sendMessage"   # Telegram answered: that's not the network
        with self.assertRaises(urllib.error.HTTPError): T.send("-100", "plain", parse_mode="none")
        assert not T._OUTBOX

    def test_relay_notices_are_not_queued(self):
        R, T, calls, net = _relay()
        net["up"] = False
        with self.assertRaises(urllib.error.URLError) as e: T.send("-100", "/help text", claim_pending=False)
        assert not isinstance(e.exception, Queued) and not T._OUTBOX

    def test_stopped_work_is_dropped_from_the_outbox(self):
        R, T, calls, net = _relay()
        net["up"] = False
        with self.assertRaises(Queued): T.send("-100", "an answer to stopped work")
        R.replies.mark_stopped("-100"); calls.clear()
        net["up"] = True
        assert _wait(lambda: not T._OUTBOX)
        assert not _sent(calls), calls

    def test_the_send_tool_tells_the_agent(self):
        R, T, calls, net = _relay()
        net["up"] = False
        out = R.tools.t_send("-100", "hello")
        assert out.startswith("Telegram can't be reached"), out
        net["up"] = True
        assert _wait(lambda: not T._OUTBOX)

    def test_the_outage_is_logged_once(self):
        R = Relay(tempfile.mkdtemp(), "telegram", f"{next(_ids)}:fake")
        R.config.API = "http://127.0.0.1:1/botfake/"   # nothing listens there: refused, like no route
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for _ in range(3):
                with self.assertRaises(urllib.error.URLError): R.messenger.call("getMe")
            assert reach.down_since()
            reach.ok(); reach.ok()   # Telegram answered (twice): one line
        lines = err.getvalue().strip().splitlines()
        assert len(lines) == 2, lines
        assert lines[0].startswith("Telegram unreachable: ") and "reachable again" in lines[1] and "(3 calls failed)" in lines[1], lines


if __name__ == "__main__":
    unittest.main()
