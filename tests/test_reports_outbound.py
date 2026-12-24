"""Every request a bot makes to its messaging app is reported (server/reports.py outbound), with what was sent and what came
back: one that works, one that's refused and one that gets no answer. The plugins record them all, so one that goes missing
is a gap nobody sees. And whether Telegram can be reached (server/apps/telegram/reach.py) follows from the same answers."""
import contextlib, io, os, sys, tempfile, types, unittest, urllib.error
from unittest import mock

from fake_whatsapp import FakeWhatsApp
from inside import ROOT, FakeTG

sys.path.insert(0, ROOT)
from server import reports  # noqa: E402
from server.apps.telegram import reach  # noqa: E402
from server.relay import Relay  # noqa: E402

NOWHERE = "http://127.0.0.1:1/"   # nothing listens there: refused, like no route


class Outbound(unittest.TestCase):
    def setUp(self):
        self.got = []; reports.listen(types.SimpleNamespace(outbound=lambda *a: self.got.append(a))); self.addCleanup(reports.listen)
        quiet = contextlib.redirect_stderr(io.StringIO()); quiet.__enter__(); self.addCleanup(quiet.__exit__, None, None, None)

    def relay(self, api, *a, **kw):
        """A bot whose app is the fake one."""
        with mock.patch.dict(os.environ, api): return Relay(tempfile.mkdtemp(), *a, **kw)

    def reported(self, *want):
        """One report, and it holds this."""
        self.assertEqual(self.got, [want]); self.got.clear()


class TestTelegram(Outbound):
    # a call, and an upload: (its method, making it, what's reported as sent)
    ASKS = (("sendMessage", lambda T: T.call("sendMessage", chat_id=50, text="a made-up text"), {"chat_id": 50, "text": "a made-up text"}),
            ("sendDocument", lambda T: T.upload("sendDocument", "document", "notes.txt", b"made-up notes", chat_id=50),
             {"chat_id": 50, "document": {"name": "notes.txt", "size": 13}}))   # never the file itself

    def each(self, down):
        """Each of ASKS, with a bot of its own; Telegram couldn't be reached until now (down), or could."""
        tg = FakeTG(); self.addCleanup(tg.shutdown); self.addCleanup(reach.ok)
        for method, ask, sent in self.ASKS:
            R = self.relay({"TELEGRAM_API_BASE": f"http://127.0.0.1:{tg.server_address[1]}"}, "telegram", "3001:made-up")
            if down: reach.failed(OSError("a made-up outage"))
            else: reach.ok()
            self.assertEqual(bool(reach.down_since()), down, method); yield tg, R, method, ask, sent

    def test_one_that_works(self):
        for tg, R, method, ask, sent in self.each(down=True):
            answer = ask(R.messenger); self.assertTrue(answer["ok"] and answer["result"]["message_id"])
            self.reported(R, "telegram", method, sent, answer); self.assertIsNone(reach.down_since(), f"Telegram answered {method}: it's reachable again")

    def test_one_that_telegram_refuses(self):
        for tg, R, method, ask, sent in self.each(down=True):
            tg.refuse, tg.refuse_why = {method}, "Bad Request: chat not found"
            with self.assertRaises(urllib.error.HTTPError): ask(R.messenger)
            self.reported(R, "telegram", method, sent, {"ok": False, "error_code": 400, "description": "Bad Request: chat not found",
                                                        "error": "HTTPError: HTTP Error 400: Bad Request: chat not found"})
            self.assertIsNone(reach.down_since(), f"it refused {method}, which is an answer: it's reachable again")

    def test_one_that_gets_no_answer(self):
        for tg, R, method, ask, sent in self.each(down=False):
            R.config.API = NOWHERE
            with self.assertRaises(urllib.error.URLError) as e: ask(R.messenger)
            self.reported(R, "telegram", method, sent, {"error": f"URLError: {e.exception}"}); self.assertTrue(reach.down_since(), method)


class TestWhatsApp(Outbound):
    BODY = {"messaging_product": "whatsapp", "to": "user:65", "type": "text", "text": {"body": "a made-up text"}}

    def setUp(self):
        super().setUp(); self.wa = FakeWhatsApp(rate_limits=False); self.addCleanup(self.wa.shutdown); self.key = self.wa.agent(777, user="user:65")
        self.R = self.relay({"WHATSAPP_API_BASE": self.wa.base}, "whatsapp", whatsapp_keys=[self.key])

    def ask(self): return self.R.messenger.request(self.key, "POST", "/messages", body=self.BODY)

    def was_reported(self, result): self.reported(self.R, "whatsapp", "POST", {"path": "/messages", "body": self.BODY}, result)   # never the key

    def test_one_that_works(self):
        status, answer = self.ask(); self.assertEqual((status, len(self.wa.sent(self.key))), (200, 1)); self.was_reported({"status": 200, "result": answer})

    def test_one_that_whatsapp_refuses(self):
        self.wa.fail_next("POST", "/messages", 403, 131005)
        with self.assertRaises(self.R.messenger.WAError): self.ask()
        self.was_reported({"status": 403, "error": {"message": "(#131005) injected failure", "type": "OAuthException", "code": 131005, "fbtrace_id": mock.ANY}})

    def test_one_that_gets_no_answer(self):
        self.R.config.WA_BASE = NOWHERE
        with self.assertRaises(urllib.error.URLError) as e: self.ask()
        self.was_reported({"error": f"URLError: {e.exception}"})


if __name__ == "__main__":
    unittest.main()
