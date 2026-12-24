"""Getting started on WhatsApp: what's behind the page where a user pastes their agent's API key (the page itself is
whatsapp_page in server/hosted/start.py, the sign-in page's WhatsApp guide).

    GET  /whatsapp            the page
    POST /whatsapp/key        {"key": "..."}  -> {"page": ..., "status": ...}
    GET  /whatsapp/poll?page= {"status": "waiting" | "connected" | "updated" | "code" | "invalid" | "expired", ...}
    ("code": the WhatsApp half of an /add request: back to /add, for the code)

1. The key is checked at once (POST /statuses for a message id that can't exist: 400 code 131009 means the key works,
   without reading or marking anything). It's never shown again, logged, or returned.
2. The page says "send hi to your agent". A thread polls the key (GET /updates) until an entry names the agent: right
   away when the agent already has messages (a new key for a known agent), or when the "hi" comes in.
3. attach(key, agent, since, …) in server/hosted/start.py makes the agent's own tenant (one agent is one bot) (or gives the known agent its new key), whose own
   poller then answers the "hi" in WhatsApp. The page moves on by itself.
"Connect another agent" shows the form again: that agent gets a tenant of its own, answered by its own agent session.
"""
import json, os, secrets, ssl, threading, time, urllib.error, urllib.parse, urllib.request

SESSION_TTL = 3600
WAIT_S = int(os.environ.get("CLOUD_WA_ONBOARD_WAIT", "1800"))   # how long a pasted key waits for its first message
CTX = ssl.create_default_context()


def _base():
    return os.environ.get("WHATSAPP_API_BASE", "https://api.whatsapp.com").rstrip("/") + "/agent/v1"


def call(key, method, path, query=None, body=None, timeout=40):
    """(status, json or None). Never raises for an HTTP status; raises on a network error."""
    url = _base() + path + ("?" + urllib.parse.urlencode(query) if query else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            raw = r.read(); return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, None


def check_key(key):
    """"ok", "invalid" or "unreachable"."""
    if not key or len(key) > 512 or any(c.isspace() for c in key): return "invalid"
    try: st, js = call(key, "POST", "/statuses", body={"messaging_product": "whatsapp", "status": "read", "message_id": "wamid.switchboard"})
    except Exception: return "unreachable"
    code = ((js or {}).get("error") or {}).get("code")
    if st == 401 or code in (100, 190): return "invalid"
    if st == 400 and code == 131009: return "ok"
    return "ok" if st < 300 else "unreachable"


def _writer(js):
    """Who wrote the first message in this GET /updates answer (only the agent's creator can), or None."""
    return next((m["from"] for e in js.get("entry") or [] for c in e.get("changes") or []
                 for m in (c.get("value") or {}).get("messages") or [] if m.get("from")), None)


class Onboarding:
    def __init__(self, attach, log, has_key, login=None):
        """attach(key, agent, since, login, writer) -> (tenant id, "connected" | "updated" | "other_agent");
        has_key(key) -> tenant id or None; login(tenant id, login) -> the agent a connector sign-in was approved for.
        `login` is {"nonce", "page"} when the key was pasted on the connector's sign-in page (server/hosted/account/oauth.py)."""
        self.attach, self.log, self.has_key, self.login = attach, log, has_key, login
        self.sessions = {}   # page secret -> {status, since, exp, tenant, agent, name}
        self._lock = threading.Lock()

    def _clean(self):
        now = time.time()
        self.sessions = {k: v for k, v in self.sessions.items() if v["exp"] > now}

    def submit(self, body):
        try: req = json.loads(body or b"{}")
        except ValueError: return 400, {"error": "bad request"}
        key = str(req.get("key") or "").strip()
        login = req.get("login") if isinstance(req.get("login"), dict) else None   # a sign-in's {nonce, page}, or {add}
        tid = self.has_key(key)
        if tid:   # already connected: a sign-in from the page is approved for it at once
            got = (self.login(tid, login) if self.login else None) if login else True
            st = "code" if got == "code" else "connected" if got else "expired" if login.get("add") else "other_agent"
            return 200, {"status": st, "page": self._new(status=st, tenant=tid)}
        verdict = check_key(key)
        if verdict == "invalid":
            return 400, {"error": "WhatsApp didn't accept that key. In the agent's chat: Chat info → API key, copy it, and paste it here."}
        if verdict != "ok": return 503, {"error": "Couldn't reach WhatsApp. Try again in a minute."}
        page = self._new(status="waiting", since=int(time.time()))
        threading.Thread(target=self._watch, args=(page, key, login), daemon=True).start()
        self.log("whatsapp onboarding: key accepted, waiting for its first message")
        return 200, {"status": "waiting", "page": page}

    def _new(self, **kw):
        with self._lock:
            self._clean()
            page = secrets.token_urlsafe(24)
            self.sessions[page] = dict(kw, exp=time.time() + SESSION_TTL)
            return page

    def _watch(self, page, key, login=None):
        """Poll the key until an entry names its agent, then hand it to attach()."""
        s = self.sessions[page]; end = time.time() + WAIT_S
        while time.time() < end and page in self.sessions:
            try: st, js = call(key, "GET", "/updates", query={"offset": 0, "limit": 1, "timeout": 25}, timeout=60)
            except Exception: time.sleep(5); continue
            if st == 401 or (st == 400 and ((js or {}).get("error") or {}).get("code") in (100, 190)):
                s["status"] = "invalid"; return
            if st == 409 or st == 429 or st >= 500: time.sleep(10); continue
            agent = next((str(e["id"]) for e in ((js or {}).get("entry") or []) if e.get("id")), None) if st == 200 else None
            if not agent: continue
            try:
                tid, how = self.attach(key, agent, s["since"], login, _writer(js))
            except Exception as e:
                self.log("whatsapp onboarding: attach failed:", type(e).__name__); s["status"] = "error"; return
            s.update(status=how, tenant=tid, agent=agent, exp=time.time() + SESSION_TTL)
            self.log(f"whatsapp onboarding: agent {how} ({tid})")
            return
        s["status"] = "expired"

    def poll(self, query):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        s = self.sessions.get(q.get("page", ""))
        if not s: return {"status": "expired"}
        return {"status": s["status"]}
