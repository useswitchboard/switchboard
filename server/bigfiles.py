"""Files on their way through the server, in pieces: never a whole one in memory. Up to 20 MB each, several at once, and
every copy of one (as it arrived, decoded, joined to a form) took that again, until the server had no memory left.

* FromRequest: a request's JSON as it arrives, with the file in it decoded to disk (a Muse's upload).
* Form: a form with a file in it, read from disk while it's sent (to Telegram).
* save: a download, straight to disk.
* InBase64, pieces: a file inside a JSON answer (to an agent), read from disk while it's sent."""
import base64, binascii, hashlib, http.client, io, json, os, random, re, shutil, tempfile, uuid

PIECE = 64 * 1024   # divisible by 4: whole groups of base64
STEP = 48 * 1024    # what makes PIECE characters of base64


def size(data):
    """How large a file is: its bytes, or the open file."""
    return os.fstat(data.fileno()).st_size if hasattr(data, "fileno") else len(data)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while piece := f.read(PIECE): h.update(piece)
    return h.hexdigest()


class FromRequest:
    """feed() takes a request's body as it arrives. json is all of it but the file, "file": {"data": "<base64>"}, whose data is
    left empty there and is at path, decoded. path is None without a file, or when it isn't base64. close() deletes the file."""
    # The key that starts a file. Text can't look like it: inside a JSON string, each of these quotes has a backslash before it.
    DATA = re.compile(rb'[{,]\s{0,8}"data"\s{0,8}:\s{0,8}"')
    LONGEST = 40   # more characters than DATA can match: it may have arrived in two pieces
    NOT_BASE64 = bytes(set(range(256)) - set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="))

    def __init__(self):
        self.json, self.path, self._out, self._rest, self._found = bytearray(), None, None, b"", False

    def feed(self, piece):
        if self._out: return self._data(piece)
        at = max(0, len(self.json) - self.LONGEST); self.json += piece
        key = None if self._found else self.DATA.search(self.json, at)
        if not key: return
        data = bytes(self.json[key.end():]); del self.json[key.end():]
        self._found, self.path = True, os.path.join(tempfile.mkdtemp(prefix="sb-file-"), "file")
        self._out = open(self.path, "wb"); self._data(data)

    def _data(self, piece):
        text, end, after = piece.partition(b'"')   # base64 has no quote: this one ends it
        text = self._rest + text
        cut = len(text) - text.endswith(b"\\") if not end else len(text)   # an escape that arrived in two pieces
        text, held = text[:cut], text[cut:]
        if b"\\" in text: text = re.sub(rb"\\[nrt]", b"", text)   # line breaks; "\/" is a "/"
        text = text.translate(None, self.NOT_BASE64)
        whole = len(text) if end else len(text) - len(text) % 4
        self._rest = text[whole:] + held
        try: self._out.write(binascii.a2b_base64(text[:whole]))
        except binascii.Error: self.close(); self._out = open(os.devnull, "wb")   # the rest of it goes nowhere
        if end: self._out.close(); self._out = None; self.json += end + after

    def close(self):
        if self._out: self._out.close(); self._out = None
        if self.path: shutil.rmtree(os.path.dirname(self.path), ignore_errors=True); self.path = None


class Form:
    """A multipart/form-data body with one file, for urllib to read as it sends it. data: the file's bytes, or the open file."""

    def __init__(self, fields, field, name, data):
        b = "----relay" + str(random.randint(10**9, 10**10)); self.type = f"multipart/form-data; boundary={b}"
        head = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items())
        head = (head + f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                      "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{b}--\r\n".encode()
        self._parts = [io.BytesIO(head), data if hasattr(data, "read") else io.BytesIO(data), io.BytesIO(tail)]
        self._len = len(head) + size(data) + len(tail); self.seek(0)

    def __len__(self): return self._len

    def seek(self, at):
        """Back to the start (at is 0), to send it again."""
        for part in self._parts: part.seek(0)
        self._left = list(self._parts)

    def read(self, n):
        """n bytes, fewer only at the end: a small form goes out in one piece."""
        got = b""
        while self._left and len(got) < n:
            if more := self._left[0].read(n - len(got)): got += more
            else: self._left.pop(0)
        return got


def save(answer, path):
    """A download, to path: all of it or an error. answer: what urlopen returned."""
    part = f"{path}.{uuid.uuid4().hex}"   # two may ask for the same file at once
    try:
        with open(part, "wb") as out: shutil.copyfileobj(answer, out, PIECE)
        if getattr(answer, "length", None): raise http.client.IncompleteRead(b"", answer.length)   # read in pieces, http.client doesn't say so
        os.replace(part, path)
    finally:
        if os.path.exists(part): os.remove(part)
    return path


class InBase64:
    """A file on disk, where a JSON answer has it in base64. Only pieces() can write such an answer."""
    def __init__(self, path): self.path = path


def pieces(obj, clean=lambda text: text, before=b"", after=b""):
    """(how many bytes, the pieces) of obj as JSON, one piece if there's no file in it. clean: what the text, all but the files,
    goes through first. before, after: what comes with the first piece and the last."""
    files, mark = [], uuid.uuid4().hex
    def place(o):
        if not isinstance(o, InBase64): raise TypeError(f"{type(o).__name__} isn't JSON")
        files.append(o.path); return mark
    text = [t.encode() for t in clean(json.dumps(obj, default=place)).split(mark)]
    text[0] = before + text[0]; text[-1] += after
    length = sum(map(len, text)) + sum((os.path.getsize(p) + 2) // 3 * 4 for p in files)

    def go():
        yield text[0]
        for path, rest in zip(files, text[1:]):
            with open(path, "rb") as f:
                while piece := f.read(STEP): yield base64.b64encode(piece)
            yield rest
    return length, go()
