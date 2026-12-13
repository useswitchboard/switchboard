"""Switchboard Cloud, offline: Telegram sends the manager bot a managed_bot update when a bot is created through it,
and again when the bot's owner makes a new token or transfers the bot in BotFather. A known bot must not be onboarded
again: a new token is swapped into the running tenant, and a transfer starts the bot fresh for its new owner. The fake API here revokes a bot's old token once it has a new one."""
import base64, hashlib, io, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402

BOT, OWNER, NEW_OWNER = "3001", 50, 60


class RotatingTG(T.FakeTG):
    """test_cloud's fake, plus tokens that change: current[bot] is the bot's token; any other token of it is refused."""
    def __init__(self):
        self.current, self.seen = {}, []   # seen: (token, method, params)
        super().__init__()
        self.RequestHandlerClass = RotatingH

    def with_token(self, tok, method): return [p for t, m, p in self.seen if t == tok and m == method]


class RotatingH(T.FakeH):
    def do_POST(self):
        tok, method = self.path.split("/")[1:3]; tok = tok[3:]; bot = tok.split(":")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        srv = self.server
        if bot in srv.current and tok != srv.current[bot]:   # a revoked token
            out = json.dumps({"ok": False, "error_code": 401, "description": "Unauthorized"}).encode()
            self.send_response(401); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
            return
        p = {} if self.headers.get("Content-Type", "").startswith("multipart/") else {k: v[0] for k, v in parse_qs(body.decode()).items()}
        with srv.lock: srv.seen.append((tok, method, p))
        if method == "getManagedBotToken" and p.get("user_id") in srv.current:
            out = json.dumps({"ok": True, "result": srv.current[p["user_id"]]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
            return
        self.rfile = io.BytesIO(body)
        super().do_POST()


class TestManagedBotChanges(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = RotatingTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=T.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        self.app = T.load_app("cloud_app_managed_changes"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.n = 100

    def tearDown(self):
        for t in self.app.TENANTS.values(): t.stopped = True
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    # ------------------------------------------------------------ helpers
    def mgr(self, u):
        self.n += 1
        T._post(f"{self.base}/tg-manager/{self.app.AUTH.mhook}", json.dumps(dict(u, update_id=self.n)).encode(),
                {"X-Telegram-Bot-Api-Secret-Token": self.app.AUTH.mhook_header, "Content-Type": "application/json"})

    def managed_bot(self, user):
        self.mgr({"managed_bot": {"user": {"id": user, "first_name": "U"}, "bot": {"id": int(BOT), "username": f"bot{BOT}"}}})

    def to_manager(self, user): return [p["text"] for p in self.tg.by("1000", "sendMessage") if p["chat_id"] == str(user)]

    def login(self, uid, visitor=None):
        """A Claude sign-in by uid that picks the bot. Returns the access token. visitor: the website's PostHog id the
        sign-in page found in this browser's cookie (it sends it with its polls)."""
        base = self.base
        _, _, reg = T._post(f"{base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]; v = secrets.token_urlsafe(40)
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        if visitor: urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}&v={visitor}").read()
        self.mgr({"message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": f"/start login_{nonce}"}})
        for verb in ("ok", "go"):   # pick the bot, then confirm the app it goes to
            self.mgr({"callback_query": {"id": "c", "data": f"{verb}:{nonce}:{BOT}", "from": {"id": uid},
                                         "message": {"chat": {"id": uid}, "message_id": 9}}})
        go = json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        c = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
        _, _, tok = T._post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": c, "client_id": cid,
                            "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return json.loads(tok)["access_token"]

    def call(self, tok, name, **a):
        return T._mcp(self.base, tok, "tools/call", {"name": name, "arguments": a})["result"]["content"][0]["text"]

    def dm(self, uid, text):
        t = self.app.TENANTS[BOT]; self.n += 1
        T._post(f"{self.base}/tg/{BOT}/{t.webhook_path}", json.dumps({"update_id": self.n, "message": {
            "message_id": self.n, "date": int(time.time()), "chat": {"id": uid, "type": "private"},
            "from": {"id": uid, "first_name": "U"}, "text": text}}).encode(),
            {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})

    def set_up(self):
        """The bot is created (the new-bot path, as before), signed in, claimed by its owner and its router set up."""
        self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.TENANTS and self.app.TENANTS[BOT].username)
        T._until(lambda: any("is created" in m for m in self.to_manager(OWNER)))
        tok = self.login(OWNER)
        self.call(tok, "router_setup", session_id="session_A")
        self.call(tok, "route_set", key=str(OWNER), session_id="session_W", title="Owner")
        self.dm(OWNER, "/start")   # the owner claims the bot (once it's set up)
        t = self.app.TENANTS[BOT]
        self.assertEqual(t.owner(), str(OWNER)); self.assertTrue(t.ready())
        return t, tok

    # ------------------------------------------------------------ tests
    def test_new_bot_is_onboarded_once(self):
        self.managed_bot(OWNER)
        T._until(lambda: any("is created" in m for m in self.to_manager(OWNER)))
        self.assertEqual(self.app.AUTH.creator(BOT), str(OWNER))
        self.assertTrue(self.tg.with_token(f"{BOT}:token-of-{BOT}", "setWebhook"))
        created = self.to_manager(OWNER)
        self.assertEqual(len(created), 1); self.assertTrue(created[0].startswith(f"🤖 @bot{BOT} is created."), created)
        # the same update again (nothing changed): no second "created", no other message
        self.managed_bot(OWNER); time.sleep(0.5)
        self.assertEqual(self.to_manager(OWNER), created)

    def test_new_token(self):
        t, tok = self.set_up()
        new = f"{BOT}:rotated"
        self.tg.current[BOT] = new   # the owner made a new token in BotFather: the old one is refused from now on
        self.managed_bot(OWNER)
        T._until(lambda: self.tg.with_token(new, "setWebhook"))
        hook = self.tg.with_token(new, "setWebhook")[-1]
        self.assertEqual(hook["url"], f"https://cloud.test/tg/{BOT}/{t.webhook_path}")
        self.assertEqual(hook["secret_token"], t.webhook_secret)
        T._until(lambda: any(m.startswith("🔑") for m in self.to_manager(OWNER)))
        self.assertIs(self.app.TENANTS[BOT], t)                                   # the same tenant, state kept
        self.assertEqual(len([m for m in self.to_manager(OWNER) if "is created" in m]), 1)   # no second "created"
        # the bot works again: its calls go out with the new token
        before = len(self.tg.with_token(new, "sendMessage"))
        self.call(tok, "send", chat=str(OWNER), text="still here")
        sent = self.tg.with_token(new, "sendMessage")[before:] + self.tg.with_token(new, "sendRichMessage")
        self.assertTrue(any("still here" in json.dumps(p) for p in sent), sent)
        self.assertEqual(t.owner(), str(OWNER)); self.assertTrue(t.ready())    # owner, router: as they were
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok}"), (str(OWNER), BOT))
        self.assertNotIn(new, t.redact(f"x {new} y"))

    def test_new_owner(self):
        """A transfer starts the bot fresh: nothing of the old owner's carries over, and the new owner is onboarded."""
        t, tok = self.set_up()
        a = t.R.access.load(); a["allowFrom"] = list(a.get("allowFrom") or []) + ["77"]; t.R.access.save(a)   # someone they allowed
        old_dir = t.R.state.path("")
        newtok = f"{BOT}:after-transfer"
        self.tg.current[BOT] = newtok   # a transfer and a new token in one update
        self.managed_bot(NEW_OWNER)
        T._until(lambda: any("is created" in m for m in self.to_manager(NEW_OWNER)))

        # the old owner's sign-in no longer works, their tenant is stopped and its data gone
        self.assertIsNone(self.app.AUTH.check(f"Bearer {tok}"))
        self.assertEqual(T._post(f"{self.base}/mcp", b"{}", {"Authorization": f"Bearer {tok}"})[0], 401)
        self.assertTrue(t.stopped)
        self.assertIsNone(self.app.AUTH.agent_of(BOT))
        # a fresh tenant for the new owner, with the new token: theirs from the start (its creator), nobody else allowed,
        # no router or routes
        t2 = self.app.TENANTS[BOT]
        self.assertIsNot(t2, t)
        self.assertEqual(self.app.AUTH.creator(BOT), str(NEW_OWNER))
        a2 = t2.R.access.load()
        self.assertEqual(a2.get("owner"), str(NEW_OWNER)); self.assertEqual(a2.get("allowFrom"), [str(NEW_OWNER)])
        self.assertFalse(t2.ready()); self.assertEqual(t2.R.state.routes(), {})
        self.assertTrue(self.tg.with_token(newtok, "setWebhook"))
        # told: the new owner as for a new bot, the old owner in one line
        self.assertIn("https://cloud.test/setup.md", [m for m in self.to_manager(NEW_OWNER) if "is created" in m][0])
        self.assertTrue(any("belongs to someone else" in m for m in self.to_manager(OWNER)))

        # the new owner signs in and gets the bot
        tok2 = self.login(NEW_OWNER)
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok2}"), (str(NEW_OWNER), BOT))
        self.assertEqual(self.call(tok2, "router_setup", session_id="session_N").count("create_session"), 1)

if __name__ == "__main__":
    unittest.main()
