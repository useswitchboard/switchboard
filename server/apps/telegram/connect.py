"""How a call to Telegram connects: it gives up soon and tries once more. Now and then a connection to api.telegram.org
doesn't open, and the next one does.
* Only opening the connection (TCP and the TLS handshake) is tried again. Nothing was sent by then, so no message can go
  out twice. Once the request may have been sent, a failure is the caller's.
* An upload has one more case: now and then a connection stops taking a file halfway, and a new one takes it at once. When
  nothing moved for a while it's sent again. Telegram can't have posted a file it has only a part of, so it isn't doubled.
* The error names every address tried. Python's own is only the last one's: "Network is unreachable" for IPv6, on a server
  that has none, hides why IPv4 failed.
"""
import functools, http.client, io, socket, ssl, urllib.error, urllib.request

from server import config

CTX = config.CTX or ssl.create_default_context()   # one for every call: making one loads all the certificates, some 4 ms of CPU

CONNECT_TIMEOUT = 5   # seconds for each address to connect, and for the TLS handshake. The caller's timeout is for the rest


class NotConnected(OSError):
    """The connection didn't open, so nothing was sent."""


class _Connection:
    """An http.client connection with its own time to connect, and an error that names each address.
    stall: how long a request may go without a byte taken while it's sent. None: the caller's timeout, for all of it."""

    def __init__(self, *a, stall=None, **kw):
        super().__init__(*a, **kw); self.stall = stall

    def connect(self):
        wait, self._failed, self._address = self.timeout, [], None
        self._create_connection, self.timeout = self._reach, min(self.timeout, CONNECT_TIMEOUT)
        try: super().connect()
        except OSError as e:
            if self._address: self._failed.append(f"{self._address}: {e}")   # it connected: the handshake failed
            raise NotConnected("; ".join(self._failed) or str(e)) from e     # neither: the name wasn't found
        finally: self.timeout = wait
        self.sock.settimeout(self.stall or wait)

    def getresponse(self):
        if self.stall and self.sock: self.sock.settimeout(self.timeout)   # all of it is sent
        return super().getresponse()

    def _reach(self, address, timeout, source_address):
        """socket.create_connection, keeping each address's error."""
        for *_, to in socket.getaddrinfo(*address, 0, socket.SOCK_STREAM):
            try: sock = socket.create_connection(to[:2], timeout, source_address)
            except OSError as e: self._failed.append(f"{to[0]}: {e}"); continue
            self._address = to[0]
            return sock
        raise OSError("no address could be reached")


class _HTTP(_Connection, http.client.HTTPConnection): pass
class _HTTPS(_Connection, http.client.HTTPSConnection): pass


def _twice(open_, body=None):
    """open_(), and once more, with a new connection, when the first one didn't open. body: an upload's, sent in pieces:
    then also when it stopped being taken (urllib gives a failure while sending as a URLError, and one after it as it is)."""
    try: return open_()
    except urllib.error.URLError as e:
        if body and isinstance(e.reason, TimeoutError): body.seek(0); return open_()
        if not isinstance(e.reason, NotConnected): raise
        first = str(e.reason)
    try: return open_()
    except urllib.error.URLError as e:
        if not isinstance(e.reason, NotConnected): raise
        second = str(e.reason)
        raise urllib.error.URLError(NotConnected(f"{first} (tried twice)" if first == second else f"{first}; second try: {second}")) from e


def _body(req): return req.data if getattr(req, "stall", None) else None
def _with(kind, req): return functools.partial(kind, stall=getattr(req, "stall", None))


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req): return _twice(lambda: self.do_open(_with(_HTTP, req), req), _body(req))


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req): return _twice(lambda: self.do_open(_with(_HTTPS, req), req, context=CTX), _body(req))


_opener = urllib.request.build_opener(_HTTPHandler, _HTTPSHandler)


def urlopen(req, data=None, timeout=20):
    """urllib.request.urlopen, connecting like this. It raises the same errors."""
    return _opener.open(req, data, timeout)


def upload(req, timeout, stall):
    """urlopen for a request with a file in it. stall: how long it may take none of it. timeout: for the answer."""
    size = len(req.data)
    req.data = io.BytesIO(req.data)   # http.client sends that in pieces, each with its own time
    req.add_header("Content-Length", str(size)); req.stall = stall
    return urlopen(req, timeout=timeout)
