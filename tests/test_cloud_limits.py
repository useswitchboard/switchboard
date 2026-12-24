"""Switchboard Cloud's request limits, offline: a request can't make the server read an unbounded or oversized body, and
idle, stalled or too many connections can't hold its threads (see server/app.py: Server, WebHandler._body)."""
import json, os, shutil, socket, socketserver, struct, sys, tempfile, threading, time, types, unittest
from unittest import mock

from inside import MGR, FakeTG, _post, load_app


def raw(port, data, wait=5.0, whole=False):
    """Send raw bytes; return what the server answered (b"" if it just closed the connection). whole: until it closed it."""
    s = socket.create_connection(("127.0.0.1", port), timeout=wait)
    try:
        try: s.sendall(data)
        except OSError: return b""   # closed before we could send
        out = b""
        while True:
            try: c = s.recv(65536)
            except socket.timeout: break
            except ConnectionResetError: break   # closed at once: the same as a plain close here
            if not c: break
            out += c
            if b"\r\n\r\n" in out and not whole: break
        return out
    finally: s.close()


class TestCloudLimits(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg, self.dir = FakeTG(), tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=self.dir,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                   CLOUD_SOCKET_TIMEOUT="1", CLOUD_BODY_DEADLINE="1.5", CLOUD_MAX_CONNECTIONS="5")
        os.environ.clear(); os.environ.update(env)
        self.app = load_app("cloud_app_limits")
        os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = self.app.Server(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown(); self.tg.shutdown()
        os.environ.clear(); os.environ.update(self.saved)
        shutil.rmtree(self.dir, ignore_errors=True)

    def post(self, path, length, body=b""):
        return raw(self.port, f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n".encode() + body)

    def test_bad_lengths_are_refused(self):
        # a negative length used to pass the size check and read until the client stopped sending
        self.assertTrue(self.post("/register", "-1", b"x" * 1000).startswith(b"HTTP/1.1 400"))
        self.assertTrue(self.post("/register", "abc").startswith(b"HTTP/1.1 400"))
        self.assertTrue(self.post("/register", "1e9").startswith(b"HTTP/1.1 400"))

    def test_a_refused_body_is_never_read_as_the_next_request(self):
        inside = b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n"
        for length, code in (("abc", b"400"), (2 * 1024 * 1024, b"413")):
            out = raw(self.port, f"POST /register HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n".encode() + inside, whole=True)
            self.assertEqual([part[:3] for part in out.split(b"HTTP/1.1 ")[1:]], [code])
        # nor what comes after the time for a body is over
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5); out = b""
        s.sendall(b"POST /register HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n")
        try:
            for part in (b"x", b"x", b"x", b"x", inside, inside): time.sleep(0.4); s.sendall(part)
            while c := s.recv(65536): out += c
        except OSError: pass   # closed
        s.close(); self.assertEqual(out, b"")

    def test_a_client_that_leaves_before_the_answer_is_one_log_line(self):
        errors, logs = [], []
        self.srv.handle_error = lambda *a: errors.append(sys.exc_info()[0])   # where a traceback is printed
        self.app.log = lambda *a: logs.append(" ".join(map(str, a)))
        reached, left = threading.Event(), threading.Event()
        self.app.reports.listen(types.SimpleNamespace(setup_fetched=lambda *a: (reached.set(), left.wait(5))))   # the answer is ready once it left
        s = socket.create_connection(("127.0.0.1", self.port))
        s.sendall(b"GET /setup.md?key=secret HTTP/1.1\r\nHost: x\r\n\r\n"); self.assertTrue(reached.wait(5))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); s.close(); time.sleep(0.1); left.set()
        end = time.time() + 5
        while time.time() < end and not (logs or errors): time.sleep(0.02)
        self.assertEqual((errors, logs), ([], ["GET /setup.md: client went away before the answer"]))
        # an error of ours keeps its traceback, also a lost connection to someone else (Telegram)
        def lost(*a): raise ConnectionResetError("Telegram")
        self.app.muse_prompt = lost
        self.assertEqual(raw(self.port, b"GET /setup-muse.md HTTP/1.1\r\nHost: x\r\n\r\n"), b"")
        self.assertEqual((errors, len(logs)), ([ConnectionResetError], 1))

    def test_large_bodies_need_a_signed_in_muse(self):
        # 2 MB announced to an unauthenticated route: refused before a byte of it is read
        self.assertTrue(self.post("/register", 2 * 1024 * 1024).startswith(b"HTTP/1.1 413"))
        self.assertTrue(self.post("/tg/1/x", 2 * 1024 * 1024).startswith(b"HTTP/1.1 413"))
        self.assertTrue(self.post("/muse/send", 2 * 1024 * 1024).startswith(b"HTTP/1.1 413"))   # no Muse sign-in
        # a normal request still works
        code, _, body = _post(f"http://127.0.0.1:{self.port}/register", json.dumps({"redirect_uris": ["https://x.test/cb"]}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual(code, 201, body)

    def test_idle_and_stalled_connections_are_dropped(self):
        t = time.time()
        self.assertEqual(raw(self.port, b"", wait=6), b"")                    # connects, sends nothing
        self.assertLess(time.time() - t, 4)
        # announces 100 bytes and trickles them, one every 0.5 s (each read is within the socket timeout)
        s = socket.create_connection(("127.0.0.1", self.port), timeout=6)
        s.sendall(b"POST /register HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n")
        t, closed = time.time(), False
        for _ in range(12):
            time.sleep(0.5)
            try: s.sendall(b"x")
            except OSError: closed = True; break
            s.settimeout(0.01)
            try: closed = s.recv(1) == b""
            except (socket.timeout, BlockingIOError): pass
            except OSError: closed = True
            if closed: break
        s.close()
        self.assertTrue(closed); self.assertLess(time.time() - t, 4.5)

    def test_too_many_connections_are_closed(self):
        held = [socket.create_connection(("127.0.0.1", self.port)) for _ in range(5)]
        time.sleep(0.2)
        try:
            self.assertEqual(raw(self.port, b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n", wait=0.5), b"")   # a 6th: closed at once
        finally:
            for s in held: s.close()
        time.sleep(1.5)   # their threads end (the socket timeout ends any still reading)
        self.assertTrue(raw(self.port, b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 200"))

    def test_connections_that_got_no_thread_take_no_place(self):
        with mock.patch.object(socketserver.ThreadingMixIn, "process_request", side_effect=RuntimeError("can't start new thread")), \
             mock.patch.object(self.srv, "handle_error"):
            for _ in range(6): self.assertEqual(raw(self.port, b""), b"")
        self.assertTrue(raw(self.port, b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 200"))


if __name__ == "__main__":
    unittest.main()
