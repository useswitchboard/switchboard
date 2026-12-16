"""Getting started on WhatsApp: the page where a user pastes their agent's API key.

    GET  /whatsapp            the page
    POST /whatsapp/key        {"key": "..."}  -> {"page": ..., "status": ...}
    GET  /whatsapp/poll?page= {"status": "waiting" | "connected" | "updated" | "confirm" | "invalid" | "expired", ...}
    ("confirm": an agent's add_bot request, which the person now confirms in Telegram)

1. The key is checked at once (POST /statuses for a message id that can't exist: 400 code 131009 means the key works,
   without reading or marking anything). It's never shown again, logged, or returned.
2. The page says "send hi to your agent". A thread polls the key (GET /updates) until an entry names the agent: right
   away when the agent already has messages (a new key for a known agent), or when the "hi" comes in.
3. attach(key, agent, since) in cloud/app.py makes the agent's own tenant (one agent is one bot) (or gives the known agent its new key), whose own
   poller then answers the "hi" in WhatsApp. The page moves on by itself.
"Connect another agent" shows the form again: that agent gets a tenant of its own, answered by its own agent session.
"""
import html, json, os, secrets, ssl, threading, time, urllib.error, urllib.parse, urllib.request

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


class Onboarding:
    def __init__(self, attach, page_fn, log, has_key, login=None):
        """attach(key, agent, since, login) -> (tenant id, "connected" | "updated" | "other_agent");
        has_key(key) -> tenant id or None; login(tenant id, login) -> the agent a connector sign-in was approved for.
        `login` is {"nonce", "page"} when the key was pasted on the connector's sign-in page (cloud/oauth.py)."""
        self.attach, self.page_fn, self.log, self.has_key, self.login = attach, page_fn, log, has_key, login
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
            st = "confirm" if got == "confirm" else "connected" if got else "expired" if login.get("add") else "other_agent"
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
                tid, how = self.attach(key, agent, s["since"], login)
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

    def page(self, public, add=None, agent=None, host=None):
        """The page; with add (an agent's add_bot request, for `agent` at `host`), the agent connected here joins that
        agent's connector. The page names the app and host, as a sign-in does: holding the key is control of the agent."""
        warn = (f'<p class="lede">This connects your WhatsApp agent to the {html.escape(agent)} app at <b>{html.escape(host or "")}</b>, '
                f'with full control of it. Only if you just asked {html.escape(agent)} for this yourself.</p>') if add else ""
        confirm = (f'<p class="lede">One more tap: Switchboard&#39;s manager bot just asked you in Telegram. Confirm there, '
                   f'then go back to {html.escape(agent)}.</p></div><div hidden>') if add else ""
        body = f"""
<h1>{"Add a WhatsApp agent for " + html.escape(agent) if add else "Switchboard on WhatsApp"}</h1>{warn}
<div id="step1">
<p class="lede">1. In WhatsApp: <b>Settings → Agents → Create an agent</b>, and name it (for example "Claude").</p>
<p class="lede">2. Open the agent's chat, then <b>Chat info → API key</b>, copy the key and paste it here. Never paste it in a chat.</p>
<form id="f"><input id="k" type="password" autocomplete="off" placeholder="Agent API key" style="width:100%;padding:10px;font:inherit">
<button class="btn" type="submit">Connect</button></form>
<p class="lede" id="err" role="alert"></p>
</div>
<div id="step2" hidden><p class="lede">3. Now send <b>hi</b> to your agent in WhatsApp. This page moves on by itself.</p></div>
<div id="step3" hidden>
{confirm}<p class="lede" id="done">✅ Connected. Your agent answered you in WhatsApp with the next step: paste <b>{html.escape(public)}/setup.md</b>
into a Claude Code cloud session (claude.ai/code) or Grok Bot, and pick WhatsApp when it asks you to sign in.</p>
<p class="lede">One agent is one AI session. For another, create another agent in WhatsApp and <a href="#" id="more">connect it</a> too: it gets a session of its own.</p>
</div>
<script>
let page = null;
const $ = id => document.getElementById(id);
$("f").onsubmit = async e => {{
  e.preventDefault(); $("err").textContent = "";
  const r = await fetch("/whatsapp/key", {{method: "POST", headers: {{"Content-Type": "application/json"}},
                         body: JSON.stringify({{key: $("k").value.trim(){", login: {add: " + json.dumps(add) + "}" if add else ""}}})}});
  const j = await r.json(); $("k").value = "";
  if (!r.ok) {{ $("err").textContent = j.error || "Something went wrong."; return; }}
  page = j.page; show(j.status);
}};
function show(s) {{
  $("step1").hidden = s !== "form"; $("step2").hidden = s !== "waiting"; $("step3").hidden = !(s === "connected" || s === "updated" || s === "confirm");
  if (s === "updated") $("done").textContent = "✅ The agent's new key is saved. It's answering again.";
  if (s === "invalid" || s === "expired" || s === "error") {{ show("form"); $("err").textContent =
    s === "invalid" ? "WhatsApp stopped accepting that key. Copy the agent's current key and try again." : "That took too long. Paste the key again."; }}
}}
$("more").onclick = e => {{ e.preventDefault(); show("form"); }};
setInterval(async () => {{
  if (!page || $("step2").hidden) return;
  const j = await (await fetch("/whatsapp/poll?page=" + encodeURIComponent(page))).json(); show(j.status);
}}, 2000);
</script>"""
        return self.page_fn("WhatsApp", body)
