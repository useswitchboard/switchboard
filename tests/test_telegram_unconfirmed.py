"""A message Telegram doesn't confirm (server/apps/telegram/api.py): an agent's goes out once more, and then the agent is told.
Only a refusal of the text itself is a reason to send it in another format."""
import io, itertools, json, os, re, sys, tempfile, threading, time, unittest, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.relay import Relay  # noqa: E402
from server.apps.telegram import api, handler, reach  # noqa: E402

_ids = itertools.count(7710)
GROUP = "-100"
FILE = "FILE: a.txt\n<<<\nhi\n>>>"
MARKUP = (400, "Bad Request: can't parse entities")
SAME = (400, "Bad Request: message is not modified")
UNSURE = {"slow": "slow", "cut": "cut", "502": (502, "Bad Gateway")}   # after each of these the message may be in the chat


class Telegram(ThreadingHTTPServer):
    """does: {method: what its next calls get, in order; then "ok"}. "slow" and "cut" post the message, and the answer comes too
    late or not at all. (code, description) is a refusal: a 5xx one posts it, a 4xx one doesn't. A number is a 429 with that wait."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler); self.does, self.calls, self.chat, self.mid = {}, [], [], 0
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def handle_error(self, *a): pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        tg, method = self.server, self.path.split("/")[-1]; body = self.rfile.read(int(self.headers["Content-Length"]))
        p = {"file": body.decode(errors="replace")} if self.headers["Content-Type"].startswith("multipart/") else {k: v[0] for k, v in parse_qs(body.decode()).items()}
        do = tg.does[method].pop(0) if tg.does.get(method) else "ok"; code, out = 200, {"ok": True, "result": {"id": 1, "username": "testbot", "can_read_all_group_messages": True} if method == "getMe" else True}
        tg.calls.append((method, p, time.time()))
        if isinstance(do, int): code, out = 429, {"ok": False, "error_code": 429, "description": f"Too Many Requests: retry after {do}", "parameters": {"retry_after": do}}
        elif isinstance(do, tuple): code, out = do[0], {"ok": False, "error_code": do[0], "description": do[1]}
        if (code == 200 or code >= 500) and method in ("sendMessage", "sendRichMessage", "sendDocument", "sendPhoto"):
            tg.mid += 1; tg.chat.append((method, p)); out = out if code >= 500 else {"ok": True, "result": {"message_id": tg.mid}}
        if do == "cut": self.close_connection = True; return
        if do == "slow": time.sleep(0.6)
        out = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


class TestUnconfirmed(unittest.TestCase):
    def setUp(self):
        self.addCleanup(reach.ok)
        for name, v in (("CALL_TIMEOUT", 0.3), ("SEND_TIMEOUT", 0.3), ("UPLOAD_TIMEOUT", 0.3), ("TIME_SCALE", 0.1), ("OUTBOX_RETRY", 0.5)):
            p = mock.patch.object(api, name, v); p.start(); self.addCleanup(p.stop)

    def bot(self, **does):
        tg = Telegram(); self.addCleanup(tg.server_close); self.addCleanup(tg.shutdown); tg.does = {k: list(v) for k, v in does.items()}
        R = Relay(tempfile.mkdtemp(), "telegram", f"{next(_ids)}:fake"); R.config.API = f"http://127.0.0.1:{tg.server_address[1]}/botfake/"
        return R, tg

    def file(self, R, name="a.txt"):
        os.makedirs(f"{R.config.STATE}/media", exist_ok=True); path = f"{R.config.STATE}/media/{name}"
        with open(path, "w") as f: f.write("hi")
        return path

    def agent(self, R, call):
        """What the agent hears."""
        try: return str(call())
        except Exception as e: return f"error: {R.config.describe(e)}"

    def told(self, said): self.assertIn("may have arrived", said); self.assertIn("Don't send it again", said)

    def replies(self):
        """(name, the method it uses, how the agent sends it): a reply with and without Markdown, and a file in both tools."""
        return (("rich", "sendRichMessage", lambda R: R.tools.t_send(GROUP, "**hi** there")), ("plain", "sendMessage", lambda R: R.tools.t_send(GROUP, "hi there")),
                ("caption", "sendDocument", lambda R: R.tools.t_send(GROUP, f"**here** it is\n{FILE}")), ("send_file", "sendDocument", lambda R: R.tools.t_send_file(GROUP, self.file(R), "here")))

    def test_a_slow_confirmation_is_waited_for_and_logged(self):
        """SWI-70: Telegram was slow to confirm a reply, and the same text went out again as HTML."""
        for name, method, send in self.replies()[:2]:
            with self.subTest(name), mock.patch.object(api, "SEND_TIMEOUT", 5), mock.patch.object(api, "SLOW", 0.5), mock.patch("sys.stderr", io.StringIO()) as log:
                R, tg = self.bot(**{method: ["slow"]}); self.assertRegex(self.agent(R, lambda: send(R)), "^sent 1 message"); self.assertEqual(len(tg.chat), 1)
                self.assertRegex(log.getvalue(), r"\[\d+\] Telegram confirmed a message after 1s")

    def test_no_clear_answer_sends_the_same_once_more(self):
        for name, method, send in self.replies():
            for do, get in UNSURE.items():
                with self.subTest(name, answer=do):
                    R, tg = self.bot(**{method: [get]}); self.assertRegex(self.agent(R, lambda: send(R)), "^sent")
                    self.assertEqual([m for m, _ in tg.chat], [method] * 2); strip = lambda p: re.sub(r"----relay\d+", "", str(p)); self.assertEqual(strip(tg.chat[0][1]), strip(tg.chat[1][1]))

    def test_after_the_second_it_stops_and_says_so(self):
        for name, method, send in self.replies():
            for then in "slow", 5, 300:   # 5, 300: too many requests, and the first one may be there
                with self.subTest(name, then=then):
                    R, tg = self.bot(**{method: ["slow"] + [then] * 4}); self.told(self.agent(R, lambda: send(R))); self.assertLessEqual(len(tg.chat), 2)
                    self.assertEqual(len(tg.calls), {"slow": 2, 5: 3, 300: 2}[then])

    def test_the_rest_of_a_long_reply_still_comes(self):
        R, tg = self.bot(sendMessage=["slow", "slow"]); self.told(self.agent(R, lambda: R.tools.t_send(GROUP, "a" * 4000 + "\n" + "b" * 4000)))
        self.assertEqual([p["text"][0] for _, p in tg.chat], ["a", "a", "b"])

    def test_it_counts_as_an_answer(self):
        """Nothing is left "typing", and the next reply doesn't quote the message this one answered."""
        R, tg = self.bot(sendRichMessage=["slow", "slow"]); R.messenger.mark_typing(GROUP); self.agent(R, lambda: R.tools.t_send(GROUP, "**hi**"))
        self.assertEqual(R.replies._pending(GROUP), 0)

    def test_too_many_requests_waits_and_sends_the_same_once(self):
        for text, method in ("**hi** there", "sendRichMessage"), ("hi there", "sendMessage"):
            with self.subTest(method):
                R, tg = self.bot(**{method: [5]}); self.assertRegex(self.agent(R, lambda: R.tools.t_send(GROUP, text)), "^sent 1 message")
                (a, _, t1), (b, _, t2) = tg.calls; self.assertEqual((a, b), (method, method)); self.assertGreaterEqual(t2 - t1, 0.5); self.assertEqual(len(tg.chat), 1)
        for call in (lambda R, f: R.tools.t_send(GROUP, f"**here**\n{FILE}")), (lambda R, f: R.tools.t_send_file(GROUP, f, "here")):
            R, tg = self.bot(sendDocument=[5]); path = self.file(R); self.assertRegex(self.agent(R, lambda: call(R, path)), "^sent")
            self.assertGreaterEqual(tg.calls[1][2] - tg.calls[0][2], 0.5); self.assertEqual(len(tg.chat), 1)

    def test_a_long_wait_is_the_agents_to_know(self):
        """Nothing was sent, and the agent hears how long Telegram asks to wait. We don't go on knocking."""
        R, tg = self.bot(sendRichMessage=[300] * 3, sendMessage=[300] * 3); said = self.agent(R, lambda: R.tools.t_send(GROUP, "**hi**"))
        self.assertIn("retry after 300", said); self.assertEqual((len(tg.calls), tg.chat), (1, []))

    def test_refused_markup_still_goes_out_in_another_format(self):
        R, tg = self.bot(sendRichMessage=[MARKUP]); self.assertRegex(self.agent(R, lambda: R.tools.t_send(GROUP, "**hi**")), "^sent 1 message")
        self.assertEqual([(m, p["text"], p.get("parse_mode")) for m, p in tg.chat], [("sendMessage", "<b>hi</b>", "HTML")])
        R, tg = self.bot(sendRichMessage=[MARKUP], sendMessage=[MARKUP]); self.agent(R, lambda: R.tools.t_send(GROUP, "**hi**"))
        self.assertEqual([(p["text"], p.get("parse_mode")) for _, p in tg.chat], [("hi", None)])
        R, tg = self.bot(sendDocument=[MARKUP]); self.agent(R, lambda: R.tools.t_send(GROUP, f"**here**\n{FILE}"))
        self.assertEqual(len(tg.chat), 1); self.assertNotIn("parse_mode", tg.chat[0][1]["file"])

    def test_what_waits_in_the_outbox_goes_the_same_way(self):
        for do, posts in ("slow", 2), (5, 1):
            with self.subTest(do):
                R, tg = self.bot(sendRichMessage=[do]); api_ = R.config.API; R.config.API = "http://127.0.0.1:1/botfake/"
                self.assertIn("queued", self.agent(R, lambda: R.tools.t_send(GROUP, "**hi**"))); R.config.API = api_
                end = time.time() + 5
                while R.messenger._OUTBOX and time.time() < end: time.sleep(0.02)
                self.assertFalse(R.messenger._OUTBOX); self.assertEqual(len(tg.chat), posts)

    def test_a_long_one_from_the_outbox_never_starts_over(self):
        """Telegram asks for a wait after its first part: the first part isn't sent again."""
        R, tg = self.bot(sendMessage=["ok", 300]); api_ = R.config.API; R.config.API = "http://127.0.0.1:1/botfake/"
        self.agent(R, lambda: R.tools.t_send(GROUP, "a" * 4000 + "\n" + "b" * 4000)); R.config.API = api_
        end = time.time() + 5
        while R.messenger._OUTBOX and time.time() < end: time.sleep(0.02)
        self.assertEqual([p["text"][0] for _, p in tg.chat], ["a"])

    def test_a_long_one_cut_off_by_an_outage_never_starts_over(self):
        """Its first part arrived, then the network went: queued whole, the first part came again."""
        R, tg = self.bot(); real = R.messenger.call
        def call(method, **p):
            if p.get("text", "").startswith("b"): raise urllib.error.URLError(OSError(101, "Network is unreachable"))
            return real(method, **p)
        R.messenger.call = call; said = self.agent(R, lambda: R.tools.t_send(GROUP, "a" * 4000 + "\n" + "b" * 4000))
        self.assertIn("error", said); self.assertFalse(R.messenger._OUTBOX); self.assertEqual([p["text"][0] for _, p in tg.chat], ["a"])

    def test_our_own_messages_come_once(self):
        """/help and the like, a group's welcome, and the note to a member who writes too often."""
        for name, do in UNSURE.items():
            with self.subTest(name):
                R, tg = self.bot(sendRichMessage=[do]); self.agent(R, lambda: R.handler.send(GROUP, "**hi**")); self.assertEqual(len(tg.chat), 1)
                R, tg = self.bot(sendMessage=[do]); R.handler.BOT = "testbot"; handler._welcome(R, int(GROUP), "Team", "Ann", None, {}); self.assertEqual(len(tg.chat), 1)
                R, tg = self.bot(sendMessage=[do]); R.handler.BOT = "testbot"; R.access.save({**R.access.load(), "allowFrom": ["1"], "owner": "1"}); R.access.rate_ok = lambda *a: (False, 5)
                R.handler.handle({"update_id": 1, "message": {"message_id": 1, "date": 0, "chat": {"id": int(GROUP), "type": "group", "title": "Team"}, "from": {"id": 2, "first_name": "Eve"}, "text": "@testbot hi"}})
                self.assertEqual(["You've hit the limit" in p["text"] for _, p in tg.chat], [True])
        R, tg = self.bot(sendMessage=[MARKUP]); R.handler.BOT = "testbot"; handler._welcome(R, int(GROUP), "Team", "Ann", None, {}); self.assertEqual(len(tg.chat), 1)

    def test_an_edit_keeps_its_formatting(self):
        """The same text once more ("message is not modified"), or no clear answer: it went on as plain text, tags and all."""
        for do in SAME, "slow", (502, "Bad Gateway"), 5:
            with self.subTest(do):
                R, tg = self.bot(editMessageText=[do]); self.agent(R, lambda: R.tools.t_edit(GROUP, 7, "<b>hi</b>"))
                self.assertEqual([p.get("parse_mode") for _, p, _ in tg.calls], ["HTML"])
        R, tg = self.bot(editMessageText=[MARKUP]); self.assertEqual(self.agent(R, lambda: R.tools.t_edit(GROUP, 7, "<b>hi")), "edited"); self.assertEqual(len(tg.calls), 2)

    def test_a_status_message_stays_one(self):
        """An edit of "⏳ …" that failed for any reason left the old one in the group for good, with a new one under it."""
        for do in SAME, "slow", (502, "Bad Gateway"), 5:
            with self.subTest(do):
                R, tg = self.bot(editMessageText=[do])
                for _ in range(2): self.assertEqual(self.agent(R, lambda: R.tools.t_progress(GROUP, "reading")), "ok")
                self.assertEqual(len(tg.chat), 1)
        R, tg = self.bot(editMessageText=[(400, "Bad Request: message to edit not found")])
        for _ in range(2): R.tools.t_progress(GROUP, "reading")
        self.assertEqual(len(tg.chat), 2)   # somebody deleted it: a new one


if __name__ == "__main__": unittest.main()
