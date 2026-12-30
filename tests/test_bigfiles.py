"""Large files go through the server in pieces (server/bigfiles.py): 20 MB each way, for every agent, without 20 MB of memory.
The server, the fake Telegram, the fake WhatsApp and the agent share this process, so none of them may hold a whole file."""
import base64, contextlib, gc, hashlib, http.client, json, os, re, shutil, socket, tempfile, threading, tracemalloc, unittest
from unittest import mock

import setups
from fake_whatsapp import FakeWhatsApp, Handler
from inside import FakeH, FakeTG, _post, _until
from server.bigfiles import Form, FromRequest
from setups import KEY, OWNER

MB = 1024 * 1024
LARGE = 20 * MB          # what a Muse may send, and the most that Telegram gives a bot
ROOM = 4 * MB            # what one of them may take while it goes through. It was 80 MB and more
BLOCK = os.urandom(48 * 1024 + 3)   # divisible by 3: its base64 can be put in a row


def made(size):
    """A file of that size, in pieces."""
    while size > 0: yield BLOCK[:size]; size -= len(BLOCK)


def sha(pieces):
    h = hashlib.sha256()
    for p in pieces: h.update(p)
    return h.hexdigest()


class TG(FakeTG):
    """Telegram, with files. files: what arrived, (method, fields, name, size, sha256). gives: how large the file is that getFile
    has. cut: its download breaks off there. hold: an upload is answered once this is set. bad: the first files are refused so."""
    def __init__(self):
        super().__init__(); self.RequestHandlerClass = H
        self.files, self.gives, self.cut, self.hold, self.arrived, self.bad = [], LARGE, None, None, 0, []


class H(FakeH):
    def do_GET(self):
        srv = self.server; self.send_response(200); self.send_header("Content-Length", str(srv.gives)); self.end_headers()
        for p in made(srv.gives if srv.cut is None else srv.cut): self.wfile.write(p)
        self.close_connection = True

    def answer(self, code, **out):
        out = json.dumps(out).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

    def do_POST(self):
        method, form, srv = self.path.split("/")[2], self.headers.get("Content-Type", ""), self.server
        if method == "getFile":
            self.rfile.read(int(self.headers["Content-Length"]))
            return self.answer(200, ok=True, result={"file_path": "documents/made-up.bin", "file_size": srv.gives})
        if not form.startswith("multipart/"): return super().do_POST()
        left, line, fields = int(self.headers["Content-Length"]), b"", {}
        end = f"\r\n--{form.split('boundary=')[1]}--\r\n".encode()
        while True:
            head = b""
            while not head.endswith(b"\r\n\r\n"): line = self.rfile.readline(); left -= len(line); head += line
            key = re.search(rb'name="([^"]+)"(?:; filename="([^"]+)")?', head)
            if key[2]: break
            line = self.rfile.readline(); left -= len(line); fields[key[1].decode()] = line.decode().strip()
        h, size, left = hashlib.sha256(), left - len(end), left - len(end)
        while left: piece = self.rfile.read(min(65536, left)); h.update(piece); left -= len(piece)
        assert self.rfile.read(len(end)) == end
        srv.files.append((method, fields, key[2].decode(), size, h.hexdigest())); srv.arrived += 1
        if srv.hold: srv.hold.wait(30)
        if srv.bad: return self.answer(400, ok=False, error_code=400, description=srv.bad.pop())
        self.answer(200, ok=True, result={"message_id": 7})


class Large:
    """With an OwnBot: requests with a large file in them."""
    TG = TG

    @contextlib.contextmanager
    def room(self, most=ROOM):
        """What happens in here takes at most that much memory at any moment, more than before."""
        gc.collect(); tracemalloc.start(1); self.addCleanup(tracemalloc.stop)
        try:
            tracemalloc.reset_peak(); before = tracemalloc.get_traced_memory()[0]
            yield
            self.assertLess(tracemalloc.get_traced_memory()[1] - before, most)
        finally: tracemalloc.stop()

    def ask(self, path, size=None, name="film.mp4", token=KEY, **req):
        """A Muse's request as its SB makes it, with a file of that size. (status, headers, the open answer)"""
        body = json.dumps(dict(req, file=None if size is None else {"name": name, "data": "@"}, bot=None)).encode()
        before, _, after = body.partition(b"@")
        length = len(body) if size is None else len(before) + (size + 2) // 3 * 4 + len(after)
        c = http.client.HTTPConnection(self.base.split("//")[1], timeout=60); self.addCleanup(c.close)
        c.putrequest("POST", path); c.putheader("Content-Length", str(length)); c.putheader("Authorization", "Bearer " + token); c.endheaders()
        c.send(before)
        if size is not None:
            for p in made(size): c.send(base64.b64encode(p))
        c.send(after)
        return c.getresponse()

    def said(self, *a, **kw):
        r = self.ask(*a, **kw); self.assertEqual(r.status, 200); return json.load(r)

    def file_in(self, r, key):
        """(the answer without its file, how large the file is, its sha256): the file is the JSON string after this key."""
        rest, h, size, text = b"", hashlib.sha256(), 0, b""
        key = f'"{key}": "'.encode()
        while key not in text:
            piece = r.read1(4096); self.assertTrue(piece, text[:300]); text += piece
        text, _, rest = text.partition(key)
        while True:
            data, end, after = rest.partition(b'"'); cut = len(data) if end else len(data) - len(data) % 4
            got = base64.b64decode(data[:cut], validate=True); h.update(got); size += len(got)
            if end: return text + key + b'"' + after + r.read(), size, h.hexdigest()
            piece = r.read1(65536); self.assertTrue(piece); rest = data[cut:] + piece

    def left_over(self): return [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("sb-file-")]

    def no_file_left(self): _until(lambda: not self.left_over(), "the file to go")   # just after the answer

    def setUp(self):
        tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)   # its own, to see what stays there
        p = mock.patch.object(tempfile, "tempdir", tmp); p.start(); self.addCleanup(p.stop)
        super().setUp()


class TestMuse(Large, setups.MuseBot, unittest.TestCase):
    def test_a_large_file_to_telegram(self):
        with self.room():
            out = self.said("/muse/send-file", LARGE, "my film (1).mp4", args=[str(OWNER), 'it says "data": "x"'], stdin="")
        self.assertEqual(out, {"out": "sent file, message_id=7"})
        method, fields, name, size, got = self.tg.files[-1]
        self.assertEqual((method, name, size, got), ("sendDocument", "my_film__1_.mp4", LARGE, sha(made(LARGE))))
        self.assertEqual((fields["chat_id"], fields["caption"]), (str(OWNER), 'it says "data": "x"'))
        self.no_file_left()

    def test_several_at_once_as_when_the_muse_gave_up_on_the_ones_before(self):
        self.tg.hold = threading.Event(); self.addCleanup(self.tg.hold.set); out = []
        with self.room(3 * ROOM):
            each = [threading.Thread(target=lambda: out.append(self.said("/muse/send-file", LARGE, args=[str(OWNER)], stdin=""))) for _ in range(3)]
            for t in each: t.start()
            _until(lambda: self.tg.arrived == 3, "all three to be at Telegram", 60)
            self.tg.hold.set()
            for t in each: t.join(60)
        self.assertEqual(out, [{"out": "sent file, message_id=7"}] * 3); self.no_file_left()

    def test_a_picture_that_telegram_takes_only_as_a_file(self):
        self.tg.bad = ["Bad Request: PHOTO_INVALID_DIMENSIONS"]
        self.assertEqual(self.said("/muse/send-file", 3 * MB, "a.png", args=[str(OWNER)], stdin=""), {"out": "sent file, message_id=7"})
        self.assertEqual([(f[0], f[4]) for f in self.tg.files[-2:]], [("sendPhoto", sha(made(3 * MB))), ("sendDocument", sha(made(3 * MB)))])   # whole, both times

    def test_a_file_that_is_too_large_or_empty(self):
        with self.room(): self.assertEqual(self.said("/muse/send-file", LARGE + 1, args=[str(OWNER)], stdin=""), {"error": "file larger than 20MB"})
        self.assertEqual(self.said("/muse/send-file", 0, args=[str(OWNER)], stdin=""), {"error": "no file in the request"})
        self.assertEqual(self.said("/muse/send-file", None, args=[str(OWNER)], stdin=""), {"error": "no file in the request"})
        self.assertEqual(self.tg.files, []); self.no_file_left()

    def test_the_server_opens_no_path_that_a_request_names(self):
        for file in ({"name": "a", "path": "/etc/hostname"}, {"name": "a", "path": "/etc/hostname", "data": ""}):
            code, _, body = _post(self.base + "/muse/send-file", json.dumps({"args": [str(OWNER)], "file": file}).encode(), {"Authorization": "Bearer " + KEY})
            self.assertEqual((code, json.loads(body)), (200, {"error": "no file in the request"}))
        self.assertEqual(self.tg.files, [])

    def test_a_file_name_stays_in_its_folder(self):
        for name, there in (("../../x.txt", "x.txt"), ("..", "file"), ("", "file")):
            self.assertIn("out", self.said("/muse/send-file", 10, name, args=[str(OWNER)], stdin=""))
            self.assertEqual(self.tg.files[-1][2], there)

    def test_a_long_text_isnt_kept_either(self):
        """It's refused, and the rest of it isn't taken for the next request."""
        s = socket.create_connection(self.srv.server_address, timeout=5); self.addCleanup(s.close)
        s.sendall(b'POST /muse/send HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer ' + KEY.encode() + b'\r\nContent-Length: 3000000\r\n\r\n' + b"x" * (self.app.SMALL_BODY + 1))
        got = b""
        while piece := s.recv(65536): got += piece   # until the server closes it
        self.assertTrue(got.startswith(b"HTTP/1.1 413 "), got)

    def test_who_isnt_a_muse_of_ours_leaves_no_file(self):
        self.assertEqual(self.ask("/muse/send-file", 1000, token="nope", args=[], stdin="").status, 401)
        self.no_file_left()

    def test_a_muse_that_leaves_halfway_leaves_no_file(self):
        s = socket.create_connection(self.srv.server_address)
        s.sendall(b'POST /muse/send-file HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer ' + KEY.encode() + b'\r\nContent-Length: 1000000\r\n\r\n{"file": {"name": "a", "data": "QUJD')
        _until(self.left_over, "the file to begin"); s.close(); self.no_file_left()
        self.assertEqual(self.tg.files, [])

    def test_a_large_file_from_telegram(self):
        with self.room(): rest, size, got = self.file_in(self.ask("/muse/fetch-file", args=["BQACAgIAAxkBAAI"], stdin=""), "data")
        self.assertEqual((size, got), (LARGE, sha(made(LARGE))))
        self.assertEqual(json.loads(rest)["file"], {"name": mock.ANY, "data": ""})

    def test_a_download_that_breaks_off_is_an_error(self):
        self.tg.gives, self.tg.cut = 3 * MB, 1 * MB
        self.assertIn("IncompleteRead", self.said("/muse/fetch-file", args=["BQACAgIAAxkBAAI"], stdin="")["error"])
        self.assertEqual(os.listdir(os.path.join(self.t.dir, "media")), [])   # no half file either

    def test_its_own_picture(self):
        with mock.patch.object(self.t.R.identity, "setup_identity"): out = self.said("/muse/identity", 5000, "avatar.png", args=[], stdin="Nova")
        self.assertEqual(out, {"out": "identity set"})
        with open(os.path.join(self.t.dir, "avatar.png"), "rb") as f: self.assertEqual(f.read(), b"".join(made(5000)))


class TestOtherAgents(Large, setups.OwnBot, unittest.TestCase):
    """fetch_file and fetch_image, for all that come through the connector."""
    def ask_tool(self, tool):
        return self.ask("/mcp/" + KEY, None, jsonrpc="2.0", id=1, method="tools/call", params={"name": tool, "arguments": {"file_id": "BQACAgIAAxkBAAI"}})

    def test_a_file_too_large_for_the_connector(self):
        self.set_up()
        with self.room(): out = self.ask_tool("fetch_file").read()
        self.assertIn(f"{LARGE} bytes, too large to pass through the connector", out.decode())

    def test_the_largest_that_passes(self):
        self.set_up(); self.tg.gives = 8_000_000
        for tool, key in (("fetch_file", "blob"), ("fetch_image", "data")):
            with self.subTest(tool):
                with self.room(): rest, size, got = self.file_in(self.ask_tool(tool), key)
                self.assertEqual((size, got), (8_000_000, sha(made(8_000_000))))
                self.assertTrue(rest.startswith(b": ping\n\nevent: message\ndata: ") and rest.endswith(b"\n\n"))
                self.assertIn("content", json.loads(rest.split(b"data: ", 1)[1])["result"])

    def test_text_comes_as_text(self):
        p = os.path.join(tempfile.mkdtemp(), "notes.txt"); t = self.set_up(); t.R.messenger.fetch_by_id = lambda *a: p
        for text, whole in (("é\r\nb\n" * 1000, True), ("é" * 400_000, True), ("é" * 400_001, False)):
            with open(p, "w", encoding="utf-8", newline="") as f: f.write(text)
            got = t.t_fetch_file("BQACAgIAAxkBAAI")[0]
            self.assertEqual(got["type"], "text" if whole else "resource")
            if whole: self.assertEqual(got["text"], "notes.txt:\n" + text)


class WhatsApp(Handler):
    """The fake WhatsApp, but a download is made as it's sent. The media's "data" is its size."""
    def media_meta(self, a, mid):
        size = self.server.media[mid]["data"]
        return 200, {"url": f"{self.server.base}/lookaside/agent/v1/media/{mid}/content", "mime_type": "video/mp4", "sha256": self.server.sha or sha(made(size)), "file_size": size}

    def download(self, path):
        size = self.server.media[path.split("/")[-2]]["data"]
        self.send_response(200); self.send_header("Content-Length", str(size)); self.end_headers()
        for p in made(size): self.wfile.write(p)


class TestWhatsApp(unittest.TestCase):
    room = Large.room

    def setUp(self):
        self.wa = FakeWhatsApp(); self.wa.RequestHandlerClass, self.wa.sha = WhatsApp, None; self.addCleanup(self.wa.server_close); self.addCleanup(self.wa.shutdown)
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.key = self.wa.agent(); self.wa.media["made-up-media"] = {"agent": "777", "data": LARGE, "mime": "video/mp4"}
        from server.relay import Relay   # today's copy: a test that starts a server imports them all again
        with mock.patch.dict(os.environ, WHATSAPP_API_BASE=self.wa.base): self.R = Relay(self.d, "whatsapp", whatsapp_keys=[self.key])

    def test_a_large_file_from_whatsapp(self):
        with self.room(): path = self.R.messenger.fetch_by_id("made-up-media", "file", ".bin")
        with open(path, "rb") as f: self.assertEqual(sha(iter(lambda: f.read(65536), b"")), sha(made(LARGE)))
        self.assertTrue(path.endswith(".mp4"))

    def test_a_file_that_isnt_what_whatsapp_says(self):
        self.wa.sha = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "doesn't match its SHA-256"): self.R.messenger.fetch_by_id("made-up-media")
        self.assertEqual(os.listdir(os.path.join(self.d, "media")), [])


class TestFromRequest(unittest.TestCase):
    """The file in a request's JSON, however the request arrives."""
    def read(self, body, step):
        r = FromRequest(); self.addCleanup(r.close)
        for i in range(0, len(body), step): r.feed(body[i:i + step])
        data = None
        if r.path:
            with open(r.path, "rb") as f: data = f.read()
        return json.loads(bytes(r.json)), data

    def test_in_pieces_of_any_size(self):
        data = bytes(range(256)) * 3 + b"/?"
        b64 = base64.b64encode(data).decode()
        for file, got in (({"name": "a", "data": b64}, data), ({"data": b64, "name": "a"}, data), ({"name": "a", "data": ""}, b""), ({"name": "a"}, None), (None, None)):
            for more in ({}, {"args": ['{"data": "QUJD"}', ', "data": "', "\\"], "stdin": '"file": {"data": "QUJD"}\\'}):
                req = dict(more, file=file, bot="@b"); want = dict(req, file=dict(file, data="") if file and "data" in file else file)
                for body in (json.dumps(req), json.dumps(req, indent=2), json.dumps(req, separators=(",", ":")), json.dumps(req).replace("/", "\\/")):
                    for step in (1, 2, 3, 7, 64, 5000): self.assertEqual(self.read(body.encode(), step), (want, got), (body[:90], step))

    def test_with_line_breaks(self):
        b64 = base64.encodebytes(BLOCK[:300]).decode()
        for step in (1, 5, 1000): self.assertEqual(self.read(json.dumps({"file": {"data": b64}}).encode(), step)[1], BLOCK[:300])

    def test_what_isnt_base64_is_no_file(self):
        for step in (1, 1000): self.assertEqual(self.read(b'{"file": {"name": "a", "data": "QUJDR"}, "bot": null}', step), ({"file": {"name": "a", "data": ""}, "bot": None}, None))



class TestForm(unittest.TestCase):
    def test_what_goes_out(self):
        for data in (b"", b"hi", BLOCK[:20000]):
            with tempfile.TemporaryFile() as f:
                f.write(data); f.flush()
                for given in (data, f):
                    form = Form({"chat_id": "1", "caption": "\u05e9\U0001f44b"}, "document", "a.pdf", given); b = form.type.split("=")[1]
                    want = (f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n1\r\n--{b}\r\nContent-Disposition: form-data; name="caption"\r\n\r\n\u05e9\U0001f44b\r\n'
                            f'--{b}\r\nContent-Disposition: form-data; name="document"; filename="a.pdf"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + data + f"\r\n--{b}--\r\n".encode()
                    for _ in range(2):   # sent again: from its start
                        got = list(iter(lambda: form.read(8192), b"")); form.seek(0)
                        self.assertEqual((b"".join(got), len(form)), (want, len(want)))
                        self.assertEqual([len(g) for g in got[:-1]], [8192] * (len(got) - 1))   # full pieces: a small form is one write


if __name__ == "__main__":
    unittest.main()
