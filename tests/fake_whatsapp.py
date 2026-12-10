"""A fake WhatsApp Agent Platform API for tests (stdlib HTTP server), built to Meta's developer manual
(Version 1, 2026-08-25). Section names in comments are the manual's. Never talks to the real API.

    wa = FakeWhatsApp()
    key = wa.agent(agent_id=777, user="user:12629418907409", name="Alex")   # a key for a new agent
    wa.say(key, "hello")                                                     # the creator writes in the agent chat
    wa.sent(key)                                                             # what the agent sent (POST /messages bodies)
"""
import email.parser, hashlib, base64, json, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# "Accepted media types"
ACCEPTED = {"image/jpeg": 5, "image/png": 5, "image/webp": 0.5, "video/mp4": 16, "video/3gpp": 16, "audio/aac": 16,
            "audio/mp4": 16, "audio/mpeg": 16, "audio/amr": 16, "audio/ogg": 16, "audio/opus": 16,
            "application/pdf": 16, "text/plain": 16, "application/msword": 16,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": 16, "application/vnd.ms-excel": 16,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": 16, "application/vnd.ms-powerpoint": 16,
            "application/vnd.openxmlformats-officedocument.presentationml.presentation": 16, "application/octet-stream": 16}
TYPE_MIMES = {"image": {"image/jpeg", "image/png"}, "sticker": {"image/webp"}}
SEND_TYPES = ("text", "image", "audio", "video", "document", "sticker")


class Agent:
    def __init__(self, agent_id, user, name):
        self.id, self.user, self.name = str(agent_id), user, name
        self.entries = []          # [(seq, kind, obj)]: kind "message" (inbound) or "status"
        self.seq = 1286            # "Statuses and messages share one per-agent sequence"
        self.sent = []             # POST /messages bodies, as received
        self.statuses = []         # POST /statuses bodies
        self.wamids = set()        # every wamid in this conversation (inbound and outbound)
        self.inbound = set()       # wamids the creator sent
        self.poll_gen = 0
        self.calls = {}            # endpoint -> [times] (rate limits)


class FakeWhatsApp(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, hold=1.0, rate_limits=True):
        super().__init__(("127.0.0.1", 0), Handler)
        self.keys = {}             # key -> Agent
        self.media = {}            # media id -> {"agent", "data", "mime"}
        self.cv = threading.Condition()
        self.hold = hold           # longest a long poll is held here, whatever `timeout` says (tests run fast)
        self.rate_limits = rate_limits
        self.fail = []             # [(method, path_prefix, status, code)]: the next matching call fails once
        self.log = []              # (method, path, status)
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @property
    def base(self): return f"http://127.0.0.1:{self.server_address[1]}"

    def handle_error(self, request, client_address): pass

    # ------------------------------------------------------------ test helpers
    def agent(self, agent_id=777, user="user:12629418907409", name="Alex", key=None):
        key = key or "WA-" + uuid.uuid4().hex
        self.keys[key] = Agent(agent_id, user, name); return key

    def rotate(self, key):
        """The person generated a new key: the old one stops working ("Authentication: Expiration")."""
        new = "WA-" + uuid.uuid4().hex
        self.keys[new] = self.keys.pop(key); return new

    def _push(self, a, kind, obj):
        with self.cv:
            a.entries.append((a.seq, kind, obj)); a.seq += 1; self.cv.notify_all()

    def say(self, key, text=None, ts=None, context=None, **msg):
        """The creator sends a message. text, or a full message (type=..., image={...}, ...). Returns its wamid."""
        a = self.keys[key]; wid = "wamid." + base64.b64encode(uuid.uuid4().bytes).decode().rstrip("=")
        m = {"from": a.user, "id": wid, "timestamp": str(int(ts if ts is not None else time.time()))}
        if text is not None: m.update(type="text", text={"body": text})
        m.update(msg)
        if context: m["context"] = {"id": context, "from": "agent:" + a.id if context not in a.inbound else a.user}
        a.wamids.add(wid); a.inbound.add(wid)
        self._push(a, "message", m); return wid

    def put_media(self, key, data, mime):
        """Media the creator attached: its id, as an inbound media object's id."""
        mid = str(uuid.uuid4()); self.media[mid] = {"agent": self.keys[key].id, "data": data, "mime": mime}; return mid

    def sent(self, key): return list(self.keys[key].sent)

    def statuses(self, key): return list(self.keys[key].statuses)

    def wait_sent(self, key, n=1, timeout=8):
        end = time.time() + timeout
        while len(self.keys[key].sent) < n and time.time() < end: time.sleep(0.02)
        return self.sent(key)

    def fail_next(self, method, path, status, code=None):
        self.fail.append((method, path, status, code))


def _err(status, code, message, details=None):
    e = {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "AFake" + uuid.uuid4().hex[:8]}
    if details: e["error_data"] = {"messaging_product": "whatsapp", "details": details}
    return status, {"error": e}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def reply(self, status, obj=None, raw=None, ctype="application/json"):
        body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
        self.send_response(status)
        if body: self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        if body: self.wfile.write(body)
        self.server.log.append((self.command, self.path, status))

    def agent(self):
        """("Authentication") 401/190 without a well-formed header; 400/100 for a key that isn't valid."""
        h = self.headers.get("Authorization") or ""
        if not h.startswith("Bearer ") or not h[7:].strip():
            return None, _err(401, 190, "(#190) Missing or malformed Authorization header")
        a = self.server.keys.get(h[7:].strip())
        if not a: return None, _err(400, 100, "(#100) Invalid API token")
        return a, None

    def limited(self, a, name, n):
        if not self.server.rate_limits: return False
        now = time.time(); q = [t for t in a.calls.get(name, []) if now - t < 60]
        if len(q) >= n: a.calls[name] = q; return True
        a.calls[name] = q + [now]; return False

    def injected(self, path):
        for i, (m, p, st, code) in enumerate(self.server.fail):
            if m == self.command and path.startswith(p):
                del self.server.fail[i]; return _err(st, code, f"(#{code}) injected failure")
        return None

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def route(self):
        u = urlparse(self.path); path = u.path
        if path.startswith("/lookaside/"): return self.download(path)
        if not path.startswith("/agent/v1/"): return 404, {"error": {"message": "not found"}}
        path = path[len("/agent/v1"):]
        a, err = self.agent()
        if err: return err
        inj = self.injected(path)
        if inj: return inj
        if self.command == "GET" and path == "/updates": return self.updates(a, parse_qs(u.query))
        if self.command == "POST" and path == "/messages": return self.messages(a)
        if self.command == "POST" and path == "/statuses": return self.statuses(a)
        if self.command == "POST" and path == "/media": return self.upload(a)
        if path.startswith("/media/") and self.command in ("GET", "DELETE"): return self.media_meta(a, path[7:])
        return 404, {"error": {"message": "unknown endpoint"}}

    def _go(self):
        try: r = self.route()
        except Exception as e: r = _err(500, 2, f"(#2) fake server error: {e}")
        if r is None: return
        st, obj = r
        if isinstance(obj, (bytes, bytearray)): self.reply(st, raw=bytes(obj), ctype="application/octet-stream")
        else: self.reply(st, obj)

    do_GET = do_POST = do_DELETE = _go

    # ------------------------------------------------------------ "2. Receive messages"
    def updates(self, a, q):
        def num(name, default):
            v = (q.get(name) or [None])[0]
            if v is None: return default
            try: return int(v)
            except ValueError: raise ValueError(name)
        try: offset, limit, timeout = num("offset", None), num("limit", 50), num("timeout", 15)
        except ValueError as e: return _err(400, 131009, f"(#131009) {e} must be an integer")
        if self.limited(a, "updates", 15): return _err(429, 130429, "(#130429) Too many requests")
        limit = 50 if limit <= 0 else min(limit, 100)
        timeout = max(0, min(timeout, 25))
        srv = self.server
        with srv.cv:
            if offset is None: offset = a.seq                 # the head at the moment the request arrives
            offset = max(0, offset)
            a.poll_gen += 1; gen = a.poll_gen
            end = time.time() + min(timeout, srv.hold)
            while True:
                if a.poll_gen != gen: return _err(409, 1752041, "(#1752041) A newer poll replaced this one")
                got = [e for e in a.entries if e[0] >= offset][:limit]
                if got or time.time() >= end: break
                srv.cv.wait(max(0.01, end - time.time()))
            if a.poll_gen != gen: return _err(409, 1752041, "(#1752041) A newer poll replaced this one")
        if not got: return 204, None
        msgs = [o for _, k, o in got if k == "message"]; sts = [o for _, k, o in got if k == "status"]
        users = sorted({m["from"] for m in msgs})
        contacts = [dict({"wa_id": u}, **({"profile": {"name": a.name}} if a.name else {})) for u in users]
        return 200, {"object": "whatsapp_agent_platform", "entry": [{"id": a.id, "changes": [{"field": "messages", "value": {
            "messaging_product": "whatsapp", "contacts": contacts, "messages": msgs, "statuses": sts}}]}],
            "next_offset": got[-1][0] + 1}

    # ------------------------------------------------------------ "1. Send a message"
    def messages(self, a):
        try: b = json.loads(self.body() or b"{}")
        except ValueError: return _err(400, 131009, "(#131009) Missing or malformed required fields")
        if b.get("messaging_product") != "whatsapp" or not b.get("to") or not b.get("type"):
            return _err(400, 131009, "(#131009) Missing or malformed required fields")
        to, t = str(b["to"]), b["type"]
        if not (to.startswith("user:") and to[5:].isdigit()):
            return _err(400, 131009, "(#131009) Missing or malformed required fields",
                        'Invalid participant format; expected "<type>:<int id>", where type = agent|user')
        if t == "reaction": return _err(400, 131009, "(#131009) reactions are receive-only")
        if t not in SEND_TYPES: return _err(400, 131009, "(#131009) Missing or malformed required fields")
        obj = b.get(t)
        if not isinstance(obj, dict): return _err(400, 131009, f"(#131009) {t} is required when type={t}")
        if t == "text":
            if not isinstance(obj.get("body"), str) or not obj["body"]: return _err(400, 131009, "(#131009) text.body is required")
            if len(obj["body"]) > 4096: return _err(400, 100, "text.body")
        else:
            m = self.server.media.get(str(obj.get("id")))
            if not m or m["agent"] != a.id: return _err(400, 131009, "(#131009) The media id is missing, unknown, or expired")
            if "caption" in obj:
                if t not in ("image", "video", "document"): return _err(400, 131009, f"(#131009) {t} has no caption")
                if len(obj["caption"]) > 1024: return _err(400, 100, f"{t}.caption")
            if t in TYPE_MIMES and m["mime"] not in TYPE_MIMES[t]:
                return _err(400, 131009, "(#131009) The media type cannot be sent", f"{m['mime']} can't be sent as {t}")
            if t == "image" and len(m["data"]) > 5 * 1024 * 1024: return _err(400, 131009, "(#131009) media too large for image")
        ctx = b.get("context")
        if ctx is not None:
            if not isinstance(ctx, dict) or not ctx.get("message_id"):
                return _err(400, 131009, "(#131009) context.message_id is required")
            if ctx["message_id"] not in a.wamids:
                return _err(400, 131009, "(#131009) context.message_id is not a wamid from this conversation")
        if to != a.user: return _err(403, 131005, "(#131005) The recipient is not the agent's creator")
        if self.limited(a, "messages", 12): return _err(429, 130429, "(#130429) Too many requests")
        wid = "wamid.OUT" + uuid.uuid4().hex
        a.sent.append(b); a.wamids.add(wid)
        return 200, {"messaging_product": "whatsapp", "contacts": [{"input": to, "wa_id": a.user}], "messages": [{"id": wid}]}

    # ------------------------------------------------------------ "3. Read receipts and typing indicator"
    def statuses(self, a):
        try: b = json.loads(self.body() or b"{}")
        except ValueError: return _err(400, 131009, "(#131009) Missing or malformed required fields")
        if b.get("messaging_product") != "whatsapp" or b.get("status") != "read" or not b.get("message_id"):
            return _err(400, 131009, "(#131009) Missing or malformed required fields")
        ti = b.get("typing_indicator")
        if ti is not None and (not isinstance(ti, dict) or ti.get("type") != "text"):
            return _err(400, 131009, "(#131009) typing_indicator.type must be text")
        if b["message_id"] not in a.wamids:
            return _err(400, 131009, "(#131009) Field \"message_id\" must be a wamid issued by this platform")
        if b["message_id"] not in a.inbound: return _err(403, 131005, "(#131005) The message was not sent by the agent's creator")
        if self.limited(a, "statuses", 12): return _err(429, 130429, "(#130429) Too many requests")
        a.statuses.append(b)
        return 200, {"success": True}

    # ------------------------------------------------------------ "4. Media"
    def upload(self, a):
        ctype = self.headers.get("Content-Type") or ""
        if not ctype.startswith("multipart/form-data"): return _err(400, 131009, "(#131009) multipart/form-data required")
        msg = email.parser.BytesParser().parsebytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + self.body())
        fields, file = {}, None
        for part in msg.get_payload() if msg.is_multipart() else []:
            name = part.get_param("name", header="content-disposition")
            if part.get_filename() is not None and name == "file": file = (part.get_payload(decode=True) or b"", part.get_content_type())
            else: fields[name] = (part.get_payload(decode=True) or b"").decode()
        if fields.get("messaging_product") != "whatsapp" or file is None:
            return _err(400, 131009, "(#131009) messaging_product and file are required")
        if self.limited(a, "media_post", 12): return _err(429, 130429, "(#130429) Too many requests")
        mime = fields.get("type") or file[1]
        if not mime or mime not in ACCEPTED: return _err(400, 131053, "(#131053) Media upload error", f"{mime} is not accepted")
        if len(file[0]) > ACCEPTED[mime] * 1024 * 1024:
            return _err(400, 131053, "(#131053) Media upload error", f"{len(file[0])} bytes is over the {ACCEPTED[mime]} MB limit")
        mid = str(uuid.uuid4()); self.server.media[mid] = {"agent": a.id, "data": file[0], "mime": mime}
        return 200, {"id": mid}

    def media_meta(self, a, mid):
        m = self.server.media.get(mid)
        if not m or m["agent"] != a.id: return _err(400, 100, "(#100) Unknown media id")
        if self.limited(a, "media_" + self.command.lower(), 12): return _err(429, 130429, "(#130429) Too many requests")
        if self.command == "DELETE":
            del self.server.media[mid]; return 200, {"success": True}
        return 200, {"url": f"{self.server.base}/lookaside/agent/v1/media/{mid}/content", "mime_type": m["mime"],
                     "sha256": hashlib.sha256(m["data"]).hexdigest(), "file_size": len(m["data"]), "id": mid,
                     "messaging_product": "whatsapp"}

    def download(self, path):
        a, err = self.agent()
        if err: return err
        mid = path.split("/")[-2]
        m = self.server.media.get(mid)
        if not m or m["agent"] != a.id: return _err(404, 100, "(#100) Unknown or expired media")
        return 200, m["data"]
