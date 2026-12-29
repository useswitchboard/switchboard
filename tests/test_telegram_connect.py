"""How a call to Telegram connects (server/apps/telegram/connect.py): it gives up on a connection soon and tries once more,
but never once the request may have been sent, and the error names every address tried."""
import http.client, itertools, os, re, socket, ssl, struct, sys, tempfile, threading, time, unittest, urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.relay import Relay  # noqa: E402
from server.config import no_network  # noqa: E402
from server.apps.replies import Queued  # noqa: E402
from server.apps.telegram import api, connect, reach  # noqa: E402

_ids = itertools.count(8910)
OK = b'{"ok": true, "result": {"message_id": 7}}'
V4, V6 = "192.0.2.1", "2001:db8::1"   # addresses that exist only in documentation
NO_ROUTE = OSError(101, "Network is unreachable")
BIG = 12_000_000   # more than the sockets' buffers hold, so that sending it waits for the other side


class Telegram:
    """Takes connections and does with each what `does` says, the last one for all that follow: "answer", "late" (answers
    after 0.6 s), "silent" (reads, never answers), "reset" (reads the request, then cuts the connection), "whole" (reads the
    whole request, however long, then answers) or "slow" (the same, a piece every 0.05 s)."""

    def __init__(self, *does):
        self.does, self.connections, self.requests, self.whole, self._open = list(does), 0, [], 0, []
        self.sock = socket.create_server(("127.0.0.1", 0)); self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try: c, _ = self.sock.accept()
            except OSError: return
            do = self.does[min(self.connections, len(self.does) - 1)]
            self.connections += 1; self._open.append(c)
            threading.Thread(target=self._serve, args=(c, do), daemon=True).start()

    def _serve(self, c, do):
        try:
            got = c.recv(65536)
            if got.startswith(b"POST"): self.requests.append(got)
            if do == "silent": return
            if do == "reset":
                c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); c.close(); return
            if do == "late": time.sleep(0.6)
            if do in ("whole", "slow"):
                size = int(re.search(rb"(?i)content-length: (\d+)", got).group(1)); have = len(got.partition(b"\r\n\r\n")[2])
                while have < size:
                    if do == "slow": time.sleep(0.05)
                    more = c.recv(65536)
                    if not more: return
                    have += len(more)
                self.whole += 1
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(OK) + OK); c.close()
        except OSError: pass

    def close(self):
        self.sock.close()
        for c in self._open: c.close()


class SecondHandshakeWorks(ssl.SSLContext):
    """The first handshake is a real one, with a server that doesn't answer it. After it there's no TLS, so that the test
    needs no certificate."""
    def __new__(cls): return super().__new__(cls, ssl.PROTOCOL_TLS_CLIENT)
    def __init__(self): self.handshakes = 0
    def wrap_socket(self, sock, **kw):
        self.handshakes += 1
        return super().wrap_socket(sock, **kw) if self.handshakes == 1 else sock


class TestTelegramConnect(unittest.TestCase):
    def setUp(self):
        self.addCleanup(reach.ok)   # one state for the process: leave it reachable
        self._patch(connect, "CONNECT_TIMEOUT", 0.3)

    def _patch(self, *a, **kw):
        p = mock.patch.object(*a, **kw); self.addCleanup(p.stop); return p.start()

    def _bot(self, *does, scheme="http"):
        tg = Telegram(*does); self.addCleanup(tg.close)
        R = Relay(tempfile.mkdtemp(), "telegram", f"{next(_ids)}:fake")
        R.config.API = f"{scheme}://127.0.0.1:{tg.port}/botfake/"
        return R, R.messenger, tg

    def _connections(self, *outcomes):
        """Each try to connect fails with the error given, or connects (None). Returns the addresses tried."""
        real, left, tried = socket.create_connection, list(outcomes), []
        def create(address, *a, **kw):
            tried.append(address[0]); e = left.pop(0) if left else None
            if e: raise e
            return real(address, *a, **kw)
        self._patch(socket, "create_connection", create)
        return tried

    def _addresses(self, *ips):
        self._patch(socket, "getaddrinfo", lambda host, port, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, port)) for ip in ips])

    def test_a_connection_that_fails_once_is_tried_again(self):
        R, T, tg = self._bot("answer")
        tried = self._connections(NO_ROUTE)
        self.assertEqual(T.send("-100", "hello"), [7])
        self.assertEqual(len(tried), 2 + len(tg.requests) - 1)   # one more than the calls that were made
        self.assertEqual(sum(b"sendMessage" in r for r in tg.requests), 1)
        self.assertFalse(T._OUTBOX)
        self.assertIsNone(reach.down_since())   # not an outage

    def test_the_blip_seen_on_render(self):
        """The commonest one there: IPv4 doesn't answer, IPv6 has no route, and the next try connects at once."""
        R, T, tg = self._bot("answer")
        self._addresses("127.0.0.1", V6)
        tried = self._connections(TimeoutError("timed out"), NO_ROUTE)
        self.assertTrue(T.call("sendMessage", chat_id="-100", text="hello")["ok"])
        self.assertEqual(tried, ["127.0.0.1", V6, "127.0.0.1"])
        self.assertEqual(len(tg.requests), 1)
        self.assertIsNone(reach.down_since())   # not an outage

    def test_a_handshake_that_times_out_is_tried_again(self):
        R, T, tg = self._bot("silent", "answer", scheme="https")
        ctx = self._patch(connect, "CTX", SecondHandshakeWorks())
        t0 = time.time()
        self.assertTrue(T.call("getMe")["ok"])
        self.assertLess(time.time() - t0, 3)   # CONNECT_TIMEOUT, not CALL_TIMEOUT
        self.assertEqual((ctx.handshakes, tg.connections, len(tg.requests)), (2, 2, 1))

    def test_every_call_uses_one_tls_context(self):
        """Making one loads all the certificates, which takes far more CPU than the rest of a call."""
        R, T, tg = self._bot("silent", scheme="https")
        used = []
        def wrap(ctx, sock, **kw): used.append(ctx); raise TimeoutError("timed out")
        self._patch(ssl.SSLContext, "wrap_socket", wrap)
        for _ in range(2):
            with self.assertRaises(urllib.error.URLError): T.call("getMe")
        self.assertEqual(len(used), 4)   # two calls, two tries each
        self.assertTrue(all(c is connect.CTX for c in used))

    def test_a_failed_handshake_names_the_address(self):
        R, T, tg = self._bot("silent", scheme="https")
        with self.assertRaises(urllib.error.URLError) as e: T.call("getMe")
        self.assertRegex(str(e.exception.reason), r"^127\.0\.0\.1: .*timed out.* \(tried twice\)$")
        self.assertEqual(tg.connections, 2)
        self.assertTrue(no_network(e.exception))

    def test_two_failures_and_the_reply_waits_in_the_outbox(self):
        R, T, tg = self._bot("answer")
        self._patch(api, "OUTBOX_RETRY", 0.05)
        T.stream_draft = lambda *a, **kw: None   # only the reply's own call
        tried = self._connections(NO_ROUTE, NO_ROUTE)
        with self.assertRaises(Queued): T.send("-100", "hello")
        self.assertEqual(len(tried), 2)
        self.assertEqual(tg.requests, [])
        end = time.time() + 5
        while T._OUTBOX and time.time() < end: time.sleep(0.02)
        self.assertFalse(T._OUTBOX)
        self.assertEqual(sum(b"sendMessage" in r for r in tg.requests), 1)

    def test_no_answer_is_not_tried_again(self):
        R, T, tg = self._bot("silent", "answer")
        self._patch(api, "CALL_TIMEOUT", 0.4)
        with self.assertRaises(TimeoutError) as e: T.call("sendMessage", chat_id="-100", text="hello")
        self.assertFalse(no_network(e.exception))
        self.assertEqual((tg.connections, len(tg.requests)), (1, 1))

    def test_a_connection_cut_after_the_request_is_not_tried_again(self):
        R, T, tg = self._bot("reset", "answer")
        with self.assertRaises(OSError): T.call("sendMessage", chat_id="-100", text="hello")
        self.assertEqual((tg.connections, len(tg.requests)), (1, 1))

    def test_a_request_that_fails_while_it_is_sent_is_not_tried_again(self):
        R, T, tg = self._bot("answer")
        tried = self._connections()
        def cut(conn, data):
            if conn.sock is None: conn.connect()
            raise TimeoutError("The write operation timed out")
        self._patch(http.client.HTTPConnection, "send", cut)
        with self.assertRaises(urllib.error.URLError): T.call("sendMessage", chat_id="-100", text="hello")
        self.assertEqual(len(tried), 1)

    def test_a_slow_answer_still_has_the_whole_call_timeout(self):
        R, T, tg = self._bot("late")   # later than CONNECT_TIMEOUT
        self.assertTrue(T.call("getMe")["ok"])
        self.assertEqual(tg.connections, 1)

    def test_an_upload_is_tried_again_too(self):
        R, T, tg = self._bot("answer")
        tried = self._connections(NO_ROUTE)
        self.assertTrue(T.upload("sendDocument", "document", "a.txt", b"hi", chat_id="-100")["ok"])
        self.assertEqual((len(tried), len(tg.requests)), (2, 1))

    def test_an_upload_that_stops_moving_is_sent_again(self):
        """Telegram took no more of a file for 120 s, and the agent was told it failed. Sent again, it went through at once."""
        R, T, tg = self._bot("silent", "whole")
        self._patch(api, "UPLOAD_STALL", 0.4)
        t0 = time.time()
        self.assertTrue(T.upload("sendDocument", "document", "a.pdf", b"x" * BIG, chat_id="-100")["ok"])
        self.assertLess(time.time() - t0, 5)   # not UPLOAD_TIMEOUT
        self.assertEqual((tg.connections, tg.whole), (2, 1))   # the file went out once
        self.assertIsNone(reach.down_since())

    def test_a_slow_upload_that_keeps_moving_is_not_given_up(self):
        R, T, tg = self._bot("slow")
        self._patch(api, "UPLOAD_STALL", 0.6)
        t0 = time.time()
        self.assertTrue(T.upload("sendDocument", "document", "a.pdf", b"x" * BIG, chat_id="-100")["ok"])
        self.assertGreater(time.time() - t0, 0.6)
        self.assertEqual((tg.connections, tg.whole), (1, 1))

    def test_an_upload_that_stops_moving_twice_is_an_error(self):
        R, T, tg = self._bot("silent")
        self._patch(api, "UPLOAD_STALL", 0.3)
        with self.assertRaises(urllib.error.URLError): T.upload("sendDocument", "document", "a.pdf", b"x" * BIG, chat_id="-100")
        self.assertEqual(tg.connections, 2)

    def test_an_upload_waiting_for_its_answer_is_not_sent_again(self):
        """All of it was sent, so Telegram may have posted the file: a second one would be a double."""
        R, T, tg = self._bot("silent")
        self._patch(api, "UPLOAD_STALL", 0.2); self._patch(api, "UPLOAD_TIMEOUT", 0.6)
        t0 = time.time()
        with self.assertRaises(TimeoutError): T.upload("sendDocument", "document", "a.txt", b"hi", chat_id="-100")
        self.assertGreater(time.time() - t0, 0.5)   # the answer has UPLOAD_TIMEOUT, not UPLOAD_STALL
        self.assertEqual(tg.connections, 1)

    def test_the_error_names_every_address(self):
        R, T, tg = self._bot("answer")
        self._addresses(V4, V6)
        tried = self._connections(TimeoutError("timed out"), NO_ROUTE, TimeoutError("timed out"), NO_ROUTE)
        with self.assertRaises(urllib.error.URLError) as e: T.call("getMe")
        self.assertEqual(tried, [V4, V6, V4, V6])
        self.assertEqual(str(e.exception.reason), f"{V4}: timed out; {V6}: [Errno 101] Network is unreachable (tried twice)")

    def test_the_error_has_both_tries_when_they_differ(self):
        R, T, tg = self._bot("answer")
        self._addresses(V4)
        self._connections(TimeoutError("timed out"), NO_ROUTE)
        with self.assertRaises(urllib.error.URLError) as e: T.call("getMe")
        self.assertEqual(str(e.exception.reason), f"{V4}: timed out; second try: {V4}: [Errno 101] Network is unreachable")

    def test_a_name_that_is_not_found_says_so(self):
        R, T, tg = self._bot("answer")
        self._patch(socket, "getaddrinfo", side_effect=socket.gaierror(8, "Name not known"))
        with self.assertRaises(urllib.error.URLError) as e: T.call("getMe")
        self.assertEqual(str(e.exception.reason), "[Errno 8] Name not known (tried twice)")


if __name__ == "__main__":
    unittest.main()
