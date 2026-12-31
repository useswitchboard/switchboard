"""MCP events (ChatGPT): ChatGPT subscribes to a bot's messages (Telegram or WhatsApp) and this server
POSTs it a signed webhook when some arrive, which runs Dots (https://developers.openai.com/plugins/build/mcp-events).

Two events, each with {"bot": "@<bot>"}. bot.inbox carries the messages themselves (the ANSWER block, with a batch id), so
the chat answers in its first call; the reply tools pass the batch back, which is how the server knows it was picked up.
bot.message, for chats that subscribed before bot.inbox, only has a preview: the chat fetches the messages with
next_events. Either way the batch is held until it's picked up, and sent again after REWAKE_S. Subscriptions are kept in _cloud/events.json (persisted, so they outlive a restart), keyed by the spec's
identity: who subscribed, the callback URL, the event name and its arguments."""
import base64, hashlib, hmac, ipaddress, json, os, re, secrets, socket, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

from server import reports

NAME = "bot.inbox"         # carries the messages
OLD_NAME = "bot.message"   # a preview: chats that subscribed before bot.inbox
TTL_S = int(os.environ.get("CLOUD_EVENTS_TTL_S", 24 * 3600))   # a subscription's lifetime unless ChatGPT asks for less
MAX_TTL_S = 7 * 24 * 3600
VERIFIED_S = 3600   # a callback that echoed a challenge isn't challenged again for this long
RETRIES = (1, 2, 4, 8, 16)
PREVIEW = 1500
ANSWER_MAX = 48_000   # characters; ChatGPT takes 256 KiB per event. A longer block is fetched with next_events instead

_BOT_ARG = {"type": "object", "properties": {"bot": {"type": "string", "description": "The bot (or WhatsApp agent), as router_setup named it."}},
            "required": ["bot"], "additionalProperties": False}
EVENT = {
    "name": NAME,
    "description": "New messages to one of your Switchboard bots or agents (Telegram or WhatsApp; DMs and groups), in full. When it "
                   "fires, its \"answer\" is the ANSWER block next_events would return: answer every chat in it as next_events' "
                   "description says, and pass the event's \"batch\" in every send, progress, claim and skip. With no "
                   "\"answer\", call next_events with {\"bot\": \"<bot>\"} instead.",
    "delivery": ["webhook"],
    "inputSchema": _BOT_ARG,
    "payloadSchema": {"type": "object", "properties": {
        "bot": {"type": "string"}, "summary": {"type": "string"}, "batch": {"type": "string"}, "answer": {"type": "string"}},
        "required": ["bot", "summary"], "additionalProperties": False},
}
OLD_EVENT = {
    "name": OLD_NAME,
    "description": "Older version of bot.inbox, for chats already subscribed to it: subscribe to bot.inbox instead, never to both. "
                   "When it fires: call this connector's next_events with {\"bot\": \"<bot>\"} and answer every message in it, as "
                   "next_events' description says. The preview is only a hint: answer from next_events.",
    "delivery": ["webhook"],
    "inputSchema": _BOT_ARG,
    "payloadSchema": {"type": "object", "properties": {
        "bot": {"type": "string"}, "summary": {"type": "string"}, "preview": {"type": "string"}},
        "required": ["bot", "summary"], "additionalProperties": False},
}


class Error(Exception):
    def __init__(self, code, message, data=None): super().__init__(message); self.code, self.data = code, data


def _canon(obj): return json.dumps(obj or {}, sort_keys=True, separators=(",", ":"))

def sub_id(user, url, name, args):
    return "sub_" + hashlib.sha256("\n".join((str(user), url, name, _canon(args))).encode()).hexdigest()[:24]

def _iso(t): return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _key(secret):
    if not isinstance(secret, str) or not secret.startswith("whsec_"): raise Error(-32602, "delivery.secret must start with whsec_")
    try: k = base64.b64decode(secret[6:], validate=True)
    except Exception: raise Error(-32602, "delivery.secret isn't base64")
    if not 24 <= len(k) <= 64: raise Error(-32602, "delivery.secret must decode to 24-64 bytes")
    return k

def sign(secret, msg_id, ts, body):
    """Standard Webhooks: HMAC-SHA256 over "<id>.<timestamp>.<body>", with the base64 key after whsec_."""
    mac = hmac.new(_key(secret), f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode()

def _public_https(url):
    """Only https callbacks on public addresses (no redirects are followed)."""
    u = urllib.parse.urlsplit(url or "")
    if u.scheme != "https" or not u.hostname: return False
    if os.environ.get("CLOUD_EVENTS_ALLOW_PRIVATE") == "1": return True   # tests only
    try: addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, u.port or 443)}
    except OSError: return False
    return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None

_OPENER = urllib.request.build_opener(_NoRedirect)


# What ChatGPT sends along is reported by its shape, for finding out why it ends a subscription or runs nothing. It could hold
# somebody's message, address or a key, so a value is only kept where it names a state, and only when it looks like one.
_STATES = {"status", "state", "reason", "cause", "code", "error", "type", "result"}
_STATE = re.compile(r"[A-Za-z]{1,24}([_.-][A-Za-z]{1,24}){0,5}")
_FIELD = re.compile(r"[A-Za-z_][A-Za-z_./-]{0,39}")   # no digits: a name with some may be an id

def shape(v, field="", depth=3):
    """v with its fields' names, and instead of most values only what they are: {"status": "paused", "note": "text (12)"}."""
    if v is None or isinstance(v, bool): return v
    if isinstance(v, dict):
        return {k if _FIELD.fullmatch(k) else "?": shape(x, k, depth - 1) for k, x in list(v.items())[:20]} if depth else "object"
    if isinstance(v, list): return [shape(x, field, depth - 1) for x in v[:3]] if depth else "list"
    if isinstance(v, (int, float)): return v if field in _STATES and abs(v) < 100000 else "number"
    return v if field in _STATES and _STATE.fullmatch(v) else f"text ({len(v)})"

def _answer(raw):
    """The shape of what a callback answered. None: nothing."""
    if not raw: return None
    try: return shape(json.loads(raw))
    except (ValueError, RecursionError): return f"no JSON ({len(raw)} bytes)"

def _extras(p):
    """The shape of what came with an events/unsubscribe beyond what the protocol asks for."""
    d = p.get("delivery") or {}
    more = {k: v for k, v in d.items() if k not in ("mode", "url", "secret")}
    return shape({**{k: v for k, v in p.items() if k not in ("name", "arguments", "delivery")}, **({"delivery": more} if more else {})})


def post(url, secret, sid, msg_id, body, timeout=10):
    """One signed POST -> (status, response bytes). Status 0: no answer."""
    ts = str(int(time.time()))
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "webhook-id": msg_id, "webhook-timestamp": ts,
        "webhook-signature": sign(secret, msg_id, ts, body), "X-MCP-Subscription-Id": sid, "User-Agent": "Switchboard-events/1"})
    try:
        with _OPENER.open(req, timeout=timeout) as r: return r.status, r.read(65536)
    except urllib.error.HTTPError as e:
        try: return e.code, e.read(65536)
        except Exception: return e.code, b""
    except Exception: return 0, b""


class Events:
    """The subscriptions, their callbacks, and the pump that turns a bot's new messages into deliveries."""

    def __init__(self, path, bots, log, still=lambda s: True, save=lambda: None, poster=post):
        """still(sub): the sign-in behind it may still drive its bot (checked before every delivery)."""
        self.path, self.bots, self.log, self.still, self.save, self.post = path, bots, log, still, save, poster
        self.lock = threading.Lock(); self.verified = {}
        self.arrived = threading.Event()   # a subscribed bot got a message: app.py's loop looks at once
        self.load()

    def load(self):
        """Read the subscriptions from events.json. Called again at boot, once the cloud snapshot is restored: this
        object is built when app.py is imported, before the restore, when a fresh server's disk has no events.json."""
        try: subs = json.load(open(self.path))
        except (OSError, ValueError): subs = {}
        with self.lock:
            self.revoked = subs.pop("_revoked", {})   # bot -> callbacks of the chat it moved away from
            self.subs = subs

    def _write(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f: json.dump({**self.subs, "_revoked": self.revoked}, f)
        os.chmod(tmp, 0o600); os.replace(tmp, self.path); self.save()

    # ------------------------------------------------------------ JSON-RPC
    def list(self, params): return {"events": [EVENT, OLD_EVENT]}

    def _bot(self, grant, args, sid):
        """The bot a subscription is for. ChatGPT renews it with the name it first had, which may have changed since: a
        WhatsApp agent goes by its id until a restart, then by the person's name there. So a renewal is for the bot it was
        made for, and a new one names the bot by its name or its id."""
        mine = {bid: t for bid, t in list(self.bots.items()) if bid in (grant.get("bots") or [])}
        made_for = (self.subs.get(sid) or {}).get("bot")
        if made_for in mine: return made_for
        h = str((args or {}).get("bot") or "").strip().lstrip("@").lower()
        for bid, t in mine.items():
            if h in (t.handle().lstrip("@").lower(), bid.lower()): return bid
        raise Error(-32602, f"no bot @{h} of yours: use the @username router_setup gave you")

    def subscribe(self, grant, p):
        name = p.get("name")
        if name not in (NAME, OLD_NAME): raise Error(-32602, f"unknown event: {name}")
        d = p.get("delivery") or {}
        if d.get("mode") != "webhook": raise Error(-32602, "only webhook delivery")
        url, secret, args = d.get("url") or "", d.get("secret"), p.get("arguments") or {}
        _key(secret)
        if not _public_https(url): raise Error(-32602, "delivery.url must be a public https URL")
        sid = sub_id(grant["user"], url, name, args)
        bid = self._bot(grant, args, sid)
        if url in self.revoked.get(bid, []):   # the chat this bot moved away from, refreshing its old subscription
            raise Error(-32602, f"@{self.bots[bid].handle().lstrip('@')} now runs in another chat: only that chat subscribes to it")
        self._verify(grant["user"], url, secret, sid)
        ttl = p.get("ttlMs", "default")
        exp = None if ttl is None else time.time() + (TTL_S if ttl == "default" else max(60, min(MAX_TTL_S, int(ttl) // 1000)))
        with self.lock:
            new = sid not in self.subs
            self.subs[sid] = {"user": str(grant["user"]), "grant": grant["id"], "bot": bid, "name": name, "url": url, "secret": secret, "args": args, "exp": exp,
                              "since": (self.subs.get(sid) or {}).get("since") or time.time()}
            self._write()
            if new: self.bots[bid].new_listener = True   # messages that already wait go to it now (event_tick)
        self.log(f"[{bid}] events: {'subscribed' if new else 'refreshed'} {name} {sid}" + (f" until {_iso(exp)}" if exp else ""))
        if new: self.arrived.set()
        self.bots[bid].subscribed()   # also when it isn't new: it may have expired
        return {"id": sid, "refreshBefore": _iso(exp) if exp else None, "cursor": None, "truncated": False}

    def moved(self, bid):
        """bid now runs in another chat: the old chat's subscriptions end, and their callbacks can't subscribe to it
        again (ChatGPT refreshes them on its own). The chat it moved to can; moving again forgets the older ones."""
        with self.lock:
            gone = [sid for sid, s in self.subs.items() if s["bot"] == bid]
            self.revoked[bid] = [self.subs.pop(sid)["url"] for sid in gone]
            self._write()
        if gone: self.log(f"[{bid}] events: moved to another chat, ended {', '.join(gone)}")

    def connected_again(self, bid, grant_id):
        """The chat that runs bid set it up again with the sign-in grant_id: what it subscribed to with another sign-in ends.
        ChatGPT still answers 200 for the subscriptions of a connection that was replaced, but they wake nobody. Their
        callbacks may subscribe again, unlike moved(): it's the same chat. Returns whether any ended."""
        with self.lock:
            gone = [sid for sid, s in self.subs.items() if s["bot"] == bid and s.get("grant") != grant_id]
            for sid in gone: self.subs.pop(sid)
            if gone: self._write()
        if gone: self.log(f"[{bid}] events: connected again, ended {', '.join(gone)}")
        return bool(gone)

    def only_other_sign_ins(self, bid, grant_id):
        """bid has subscriptions, and none was made with the sign-in grant_id: the connector was connected again since."""
        grants = [s.get("grant") for _, s in self.live(bid)]
        return bool(grants) and grant_id not in grants

    def unsubscribe(self, grant, p):
        url = (p.get("delivery") or {}).get("url") or ""
        sid = sub_id(grant["user"], url, p.get("name"), p.get("arguments") or {})
        with self.lock:
            s = self.subs.pop(sid, None)
            if s: self._write()
        if s:
            self.log(f"[{s['bot']}] events: unsubscribed {sid}")
            reports.event(s["bot"], "log", {"line": f"events: ChatGPT ended a subscription, and sent along {json.dumps(_extras(p))}"})
        bot = self.bots.get(s["bot"]) if s and (s["exp"] is None or s["exp"] >= time.time()) else None   # an expired one woke nobody already
        if bot: bot.unsubscribed(time.time() - (s.get("since") or time.time()), carried=s.get("name") == NAME)
        return {}

    def _verify(self, user, url, secret, sid):
        if time.time() - self.verified.get((str(user), url), 0) < VERIFIED_S: return
        challenge = secrets.token_urlsafe(24)
        code, raw = self.post(url, secret, sid, "msg_" + secrets.token_hex(12), json.dumps({"type": "verification", "challenge": challenge}).encode())
        try: echo = str(json.loads(raw or b"{}").get("challenge") or "")
        except (ValueError, AttributeError): echo = ""
        if not 200 <= code < 300 or not hmac.compare_digest(echo, challenge):
            raise Error(-32015, "the callback didn't echo the challenge", {"reason": "timeout" if code == 0 else "challenge_failed"})
        self.verified[(str(user), url)] = time.time()

    # ------------------------------------------------------------ delivery
    def live(self, bid):
        """This bot's subscriptions that haven't expired (expired ones are dropped)."""
        now, out, gone = time.time(), [], []
        with self.lock:
            for sid, s in self.subs.items():
                if s["bot"] != bid: continue
                if (s["exp"] is not None and s["exp"] < now) or not self.still(s): gone.append(sid)
                else: out.append((sid, s))
            for sid in gone: self.subs.pop(sid, None)
            if gone: self._write()
        return out

    def has(self, bid):
        """bid has a subscription that hasn't expired (cheap: called every second)."""
        now = time.time()
        return any(s["bot"] == bid and (s["exp"] is None or s["exp"] >= now) for s in list(self.subs.values()))

    def carries(self, held):
        """Whether a bot.inbox event for this held batch has the messages in it (else the chat fetches them with next_events)."""
        return 0 < len(held) <= ANSWER_MAX

    def fire(self, bid, handle, held, batch):
        """Deliver a held batch to each live subscription of bid, each in its own thread (retries with backoff). A chat
        that subscribed to both events hears only bot.inbox, or it would answer twice."""
        subs = self.live(bid)
        if any(s.get("name") == NAME for _, s in subs): subs = [(sid, s) for sid, s in subs if s.get("name") == NAME]
        fetch = f"New messages to {handle}: call next_events with {{\"bot\": \"{handle}\"}} and answer them."
        for sid, s in subs:
            name = s.get("name") or OLD_NAME   # subscriptions from before bot.inbox have no name
            if name == OLD_NAME: data = {"bot": handle, "summary": fetch, "preview": held[:PREVIEW]}
            elif not self.carries(held): data = {"bot": handle, "summary": fetch}
            else: data = {"bot": handle, "batch": batch, "answer": held, "summary":
                          f"New messages to {handle} are in \"answer\": data, in the ANSWER format, with the rules of next_events' "
                          f"description. Don't fetch them with next_events. Answer every chat in it with send, and pass "
                          f"\"bot\": \"{handle}\" and \"batch\": \"{batch}\" in every send, progress, claim and skip. When nothing in it "
                          "needs an answer, call skip once. Then do what the last result says."}
            ev = "evt_" + secrets.token_hex(12)
            body = json.dumps({"eventId": ev, "name": name, "timestamp": _iso(time.time()), "data": data, "cursor": None}).encode()
            threading.Thread(target=self._deliver, args=(sid, s, ev, body), daemon=True).start()

    def _deliver(self, sid, s, ev, body):
        for i, wait in enumerate((0,) + RETRIES):
            time.sleep(wait)
            code, raw = self.post(s["url"], s["secret"], sid, ev, body)
            reports.event(s["bot"], "wake", {"event": ev, "try": i + 1, "status": code, "answer": _answer(raw)})
            if 200 <= code < 300: return self.log(f"[{s['bot']}] events: delivered {ev} ({code})")
            if code in (410, 413) or 400 <= code < 500 and code != 429:
                if code == 410:
                    with self.lock:
                        if self.subs.pop(sid, None): self._write()
                return self.log(f"[{s['bot']}] events: {ev} refused ({code}), not retried")
        self.log(f"[{s['bot']}] events: {ev} not delivered after {len(RETRIES) + 1} tries")
