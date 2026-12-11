"""Switchboard Cloud with Muse, offline: a Muse connection signing in with OAuth (dynamic registration, resource
<cloud>/muse) and creating its bot through the manager bot, then the real `SB` (platforms/muse/run/cli.py) in cloud
mode: hooks that ask the bell, take, send, files, status.
Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, json, os, secrets, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _post, load_app  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "cloud", "muse_sb.py")   # the Muse-side SB the cloud serves at /muse/sb
MUSE_CB = "https://muse.example/oauth/callback"   # whatever Muse registers: the resource, not the host, marks it


def wait_for(pred, what):
    for _ in range(100):
        if pred(): return
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


class TestCloudMuse(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_muse_sign_in_finishes_without_the_page(self):
        """2026-12-11: a Muse asked for six sign-ins in 22 minutes. Each was approved in Telegram, but only the sign-in
        page's redirect hands the code to Muse, and people go from Telegram back to Muse, not to the page: five codes
        never left the server, so Muse's connection stayed signed out and it started again. Now Muse's approval carries
        a "↩️ Finish in Muse" button that does the page's redirect, and the page asks again as soon as it's back."""
        tg = FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "SB_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_muse_finish_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        lines = []; log = app.AUTH.log
        app.AUTH.log = lambda *a: (lines.append(" ".join(str(x) for x in a)), log(*a))
        app.boot()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}
        def mgr(n, **u): _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(dict(u, update_id=n)).encode(), mh)
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a): return None
        opener = urllib.request.build_opener(NoRedirect)
        def get(url):   # a link the cloud made (https://cloud.test/…), opened on this test server
            url = url.replace("https://cloud.test", base)
            try: r = opener.open(url); return r.status, r.headers, r.read().decode()
            except urllib.error.HTTPError as e: return e.code, e.headers, e.read().decode()
        _, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [MUSE_CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]

        def sign_in(n):
            """Muse's connection card opens /authorize; returns (nonce, page secret, PKCE verifier)."""
            v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
            q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": MUSE_CB, "code_challenge": ch,
                                        "code_challenge_method": "S256", "state": f"s{n}", "resource": "https://cloud.test/muse"})
            page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
            self.assertIn("After Telegram, come back to this page", page)
            return page.split("start=login_")[1].split('"')[0], page.split("p=")[1].split('"')[1], v

        def trade(go, v):
            code = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
            return _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                                                                 "redirect_uri": MUSE_CB, "code_verifier": v}).encode(),
                         {"Content-Type": "application/x-www-form-urlencoded"})

        # the first sign-in creates the bot; Telegram opens it, and the page is gone: the bot offers the way back
        nonce, pg, v = sign_in(1)
        mgr(1, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        mgr(2, managed_bot={"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}})
        wait_for(lambda: "3001" in app.TENANTS and tg.by("3001", "setWebhook"), "the new bot")
        t = app.TENANTS["3001"]
        _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps({"update_id": 1, "message": {"message_id": 1, "date": int(time.time()),
              "chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": "/start"}}).encode(),
              {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        hi = tg.by("3001", "sendMessage")[-1]
        fin = json.loads(hi["reply_markup"])["inline_keyboard"][0][0]
        self.assertEqual(fin["text"], "↩️ Finish in Muse")
        st, h, _ = get(fin["url"])
        self.assertEqual(st, 302); self.assertTrue(h["Location"].startswith(MUSE_CB + "?code="))
        self.assertEqual(trade(h["Location"], v)[0], 200)
        self.assertIn("oauth: code handed to the app (muse, by the finish link)", lines)
        self.assertIn("Already done", get(fin["url"])[2])   # tapped again: nothing more to hand
        self.assertEqual(json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["status"], "expired")

        # a later sign-in with the bot Ann has: the approval in the manager bot carries the button
        nonce, pg, v = sign_in(2)
        mgr(3, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        mgr(4, callback_query={"id": "q1", "from": {"id": 52}, "data": f"ok:{nonce}:3001", "message": {"message_id": 7, "chat": {"id": 52}}})
        mgr(5, callback_query={"id": "q2", "from": {"id": 52}, "data": f"go:{nonce}:3001", "message": {"message_id": 7, "chat": {"id": 52}}})
        done = tg.by("1000", "editMessageText")[-1]
        self.assertIn("Tap ↩️ Finish in Muse below", done["text"])
        url = json.loads(done["reply_markup"])["inline_keyboard"][0][0]["url"]
        self.assertIn("isn't valid", get(url.replace(f"page={pg}", "page=wrong"))[2])   # the page secret is needed
        # the link tapped again in Telegram before finishing: still offers the button
        mgr(6, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        again = tg.by("1000", "sendMessage")[-1]
        self.assertIn("Already done", again["text"]); self.assertIn("/authorize/finish?", again["reply_markup"])
        st, h, _ = get(url)
        self.assertEqual(st, 302)
        st, _, tok = trade(h["Location"], v)
        self.assertEqual(st, 200, tok); self.assertEqual(app.AUTH.platform("Bearer " + json.loads(tok)["access_token"]), "muse")
        self.assertEqual(trade(h["Location"], v)[0], 400)   # a code works once, and the log says why it didn't
        self.assertIn("oauth: code refused: unknown or used code", lines)
        self.assertFalse(any(json.loads(tok)["access_token"] in l for l in lines))   # never a token in the log

        # the page and the button both work, whichever comes first: once the page took it, no button
        nonce, pg, v = sign_in(3)
        mgr(7, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        mgr(8, callback_query={"id": "q3", "from": {"id": 52}, "data": f"go:{nonce}:3001", "message": {"message_id": 8, "chat": {"id": 52}}})
        url = json.loads(tg.by("1000", "editMessageText")[-1]["reply_markup"])["inline_keyboard"][0][0]["url"]
        go = json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        self.assertEqual(trade(go, v)[0], 200)
        self.assertIn("Already done", get(url)[2])
        mgr(9, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        self.assertNotIn("reply_markup", tg.by("1000", "sendMessage")[-1])

    def test_muse_end_to_end(self):
        tg = FakeTG(); d = tempfile.mkdtemp(); home = tempfile.mkdtemp(); hooks = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "SB_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_muse_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        slow = app.Tenant._privacy_off   # the setup after the webhook takes seconds in Telegram: as long here
        app.Tenant._privacy_off = lambda t: (time.sleep(1.5), slow(t))[1]
        self.addCleanup(setattr, app.Tenant, "_privacy_off", slow)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        mh = {"X-Telegram-Bot-Api-Secret-Token": app.AUTH.mhook_header, "Content-Type": "application/json"}
        self.assertNotIn("PLATFORM", "".join(k for k in os.environ if k == "RELAY_PLATFORM"))   # loading Muse's modules leaks no env

        def mgr(n, **u): _post(f"{base}/tg-manager/{app.AUTH.mhook}", json.dumps(dict(u, update_id=n)).encode(), mh)

        # Muse's connection registers itself and opens /authorize for the resource <cloud>/muse
        meta = json.loads(urllib.request.urlopen(f"{base}/.well-known/oauth-protected-resource/muse").read())
        self.assertEqual(meta["resource"], "https://cloud.test/muse")
        _, _, reg = _post(f"{base}/register", json.dumps({"redirect_uris": [MUSE_CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]
        v = secrets.token_urlsafe(40); ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": MUSE_CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s", "resource": "https://cloud.test/muse",
                                    "scope": "switchboard"})
        page = urllib.request.urlopen(f"{base}/authorize?{q}").read().decode()
        self.assertIn("Connect Muse to your Switchboard bot", page)
        self.assertIn('href="/assets/muse-mark.svg"', page)
        self.assertIn(b"<title>Muse</title>", urllib.request.urlopen(f"{base}/assets/muse-mark.svg").read())
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]

        # Ann (52) opens the manager bot from it and creates a bot: creating it is the approval
        mgr(2, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Let's create a new Telegram bot for Muse"))
        self.assertIn("/muse_", json.loads(ask["reply_markup"])["inline_keyboard"][0][0]["url"])
        mgr(3, managed_bot={"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}})
        wait_for(lambda: "3001" in app.TENANTS, "the new bot")
        t = app.TENANTS["3001"]
        wait_for(lambda: tg.by("3001", "setWebhook"), "the webhook")
        self.assertTrue(t.muse.active())   # on once the webhook is: the events of the setup's seconds go to the Muse too
        self.assertFalse(any(m["text"].startswith("✅") for m in tg.by("1000", "sendMessage")))   # the bot says what's next
        self.assertFalse(any("Approve" in m.get("reply_markup", "") for m in tg.by("1000", "sendMessage")))
        # Telegram opens the new bot and sends /start: it says Muse is being connected, and where to go
        _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps({"update_id": 1, "message": {"message_id": 1, "date": int(time.time()),
              "chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": "/start"}}).encode(),
              {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        hi = tg.by("3001", "sendMessage")[-1]
        self.assertTrue(hi["text"].startswith("⏳ Connecting Muse to me. Tap ↩️ Finish in Muse"))   # the page hasn't taken it back yet
        self.assertIn("/authorize/finish?", json.loads(hi["reply_markup"])["inline_keyboard"][0][0]["url"])
        go = json.loads(urllib.request.urlopen(f"{base}/authorize/poll?nonce={nonce}&page={pg}").read())["go"]
        code = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]
        st, _, tok = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                                                                   "redirect_uri": MUSE_CB, "code_verifier": v}).encode(),
                           {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200, tok)
        toks = json.loads(tok); key = toks["access_token"]
        self.assertEqual(app.AUTH.platform(f"Bearer {key}"), "muse")
        wait_for(t.muse.active, "the Muse on"); self.assertEqual(app.AUTH.agent_of("3001"), "Muse")
        wait_for(lambda: tg.by("3001", "setMyName"), "the bot's name")
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "Muse"); self.assertEqual(t.agent, "Muse")
        self.assertFalse(t.ready())   # until the Muse's hooks are set up
        st, _, ref = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": toks["refresh_token"],
                                                                   "client_id": cid}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        key = json.loads(ref)["access_token"]
        self.assertEqual(app.AUTH.platform(f"Bearer {key}"), "muse")   # a refreshed token is still Muse's
        self.assertEqual(_post(f"{base}/mcp", b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                               {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})[0], 403)

        # Muse's setup is section 7 of /setup.md, the link Claude and Grok Bot get; there's no separate page
        setup = urllib.request.urlopen(f"{base}/setup.md").read().decode()
        self.assertIn("**Muse** (Meta's agent): Muse doesn't use a connector. Go to section 7.", setup)
        prompt = setup.split("## 7. Muse: set it up with your hooks", 1)[1]
        self.assertIn("SB cloud https://cloud.test", prompt); self.assertIn('resource "https://cloud.test/muse"', prompt)
        self.assertTrue(setup.rstrip().endswith(prompt.rstrip()))   # the worker prompt runs "to the end of this message"
        for gone in ("/muse", "/muse/setup.txt"):
            with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(f"{base}{gone}")
        self.assertIn('api_hosts ["cloud.test"]', prompt); self.assertIn("You are my Muse", prompt); self.assertNotIn("{{", setup)
        self.assertIn("SB means ~/switchboard-cloud/sb", prompt); self.assertNotIn("~/switchboard/platforms/muse/run/sb", prompt)
        self.assertNotIn("POLLER DOWN", prompt); self.assertIn("   - NOTHING: you're done.", prompt)
        self.assertEqual(urllib.request.urlopen(f"{base}/muse/sb").read(), open(CLI, "rb").read())

        sb_env = dict(env, SB_HOME=home, SB_CLOUD_TOKEN=key, RELAY_MUSE_HOOKS=hooks)
        def sb(*args, stdin="", **extra):
            r = subprocess.run([sys.executable, "-I", CLI, *args], input=stdin, capture_output=True, text=True, timeout=60,
                               env=dict(sb_env, **extra))
            return r.returncode, r.stdout.strip(), r.stderr.strip()

        self.assertEqual(sb("status")[0], 1)   # no cloud chosen yet
        self.assertEqual(sb("cloud", "https://evil.test/x")[0], 1)
        self.assertEqual(sb("cloud", base), (0, f"CLOUD {base}", ""))
        self.assertEqual(sb("status", SB_CLOUD_TOKEN="wrong")[:2], (3, "NEEDS_LOGIN"))
        code, out, err = sb("status")
        self.assertEqual(out.splitlines()[0], 'BOT {"username": "bot3001"}', err)

        # hooks: one stub per lane that asks the bell; the stub holds no key
        code, out, err = sb("hooks")
        self.assertEqual(code, 0, err)
        lines = [json.loads(l[5:]) for l in out.splitlines()]
        self.assertEqual([h["hook"] for h in lines], ["switchboard-1", "switchboard-2", "switchboard-3"])
        self.assertTrue(t.ready())
        wait_for(lambda: any(m["text"] == "🟢 I'm ready. Muse is listening: say hi!" for m in tg.by("3001", "sendMessage")), "the ready note")
        self.assertFalse(any("is ready" in m["text"] for m in tg.by("1000", "sendMessage")))   # from the bot, not the manager
        stub = open(lines[0]["script_path"]).read()
        self.assertNotIn(key, stub); self.assertIn(f"{base}/muse-bell/{t.muse.bell}/switchboard-1", stub)

        runtime = os.path.join(home, "runtime.sh")
        open(runtime, "w").write('wake() { echo "WAKE $1 $2"; }\nsilent() { echo "SILENT $1 $2"; }\nlog() { :; }\n')
        def hook(dry="0"):
            return subprocess.run(["bash", lines[0]["script_path"]], capture_output=True, text=True, timeout=30,
                                  env=dict(env, HATCH_HOOK_RUNTIME=runtime, HATCH_HOOK_DRY_RUN=dry)).stdout.strip()
        self.assertEqual(hook(), 'SILENT nothing new {"waiting": 0}')

        # Ann DMs the bot: she already owns it (its creator), so /start is only the help text (no wake); "hello" goes to her chat's lane and the bell rings once
        hh = {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"}
        dm = {"update_id": 5, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 52, "type": "private"},
                                          "from": {"id": 52, "first_name": "Ann"}, "text": "/start"}}
        self.assertEqual(_post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(dm).encode(), hh)[0], 200)
        self.assertEqual(t.owner(), "52")
        self.assertEqual(hook(), 'SILENT nothing new {"waiting": 0}')
        dm["update_id"], dm["message"]["message_id"], dm["message"]["text"] = 6, 2, "hello"
        self.assertEqual(_post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(dm).encode(), hh)[0], 200)
        self.assertEqual(hook(dry="1"), 'WAKE telegram {"lane": "switchboard-1", "waiting": 1}')   # a dry run marks nothing
        self.assertEqual(hook(), 'WAKE telegram {"lane": "switchboard-1", "waiting": 1}')
        self.assertEqual(hook(), 'SILENT nothing new {"waiting": 1}')
        self.assertEqual(urllib.request.urlopen(f"{base}/muse-bell/{t.muse.bell}/switchboard-2").read().decode().split("\t")[0], "silent")
        self.assertEqual(_post(f"{base}/muse-bell/wrong/switchboard-1", method="GET")[0], 404)

        # the worker takes it (no POLLER DOWN: the cloud is the poller) and answers
        code, out, err = sb("take", "switchboard-1")
        self.assertEqual(code, 0, err)
        self.assertNotIn("POLLER DOWN", out)
        self.assertEqual(json.loads(out.splitlines()[0][5:])["chat"], "52")
        self.assertEqual(json.loads([l for l in out.splitlines() if l.startswith("EVENT ")][0][6:])["text"], "hello")
        dm["update_id"], dm["message"]["message_id"], dm["message"]["text"] = 7, 3, "you there?"
        _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(dm).encode(), hh)
        self.assertEqual(hook(), 'SILENT worker busy {"waiting": 1}')
        code, out, err = sb("send", "52", stdin="**Hi Ann**\n\nYes!")
        self.assertTrue(out.startswith("sent"), (out, err))
        self.assertTrue(any(p.get("chat_id") == "52" for p in tg.by("3001", "sendRichMessage") + tg.by("3001", "sendMessage")))
        code, out, err = sb("take", "switchboard-1")
        self.assertIn('"you there?"', out); self.assertIn("HISTORY", out); self.assertIn("Hi Ann", out)
        self.assertEqual(sb("take", "switchboard-1")[1], "NOTHING")

        # files go up in the request
        f = os.path.join(home, "note.txt"); open(f, "w").write("hi")
        code, out, err = sb("send-file", "52", f, "a note")
        self.assertTrue(out.startswith("sent"), (out, err))
        # files someone sent come down in the response, saved under ~/switchboard/files
        src = os.path.join(tempfile.mkdtemp(), "file-abc.pdf"); open(src, "wb").write(b"%PDF-1.4 hello")
        t.R.telegram.fetch_by_id = lambda fid, *a: src
        code, out, err = sb("fetch-file", "BQACAgIAAxkBAAI")
        self.assertEqual((code, out), (0, os.path.join(home, "files", "file-abc.pdf")), err)
        self.assertEqual(open(out, "rb").read(), b"%PDF-1.4 hello")
        self.assertEqual(sb("bogus")[0], 1)

        # a Claude token can't drive the Muse endpoints
        st = _post(f"{base}/muse/status", b"{}", {"Authorization": "Bearer nope"})[0]
        self.assertEqual(st, 401)

        # after a restart the bot still spools for Muse
        t.R.events.set_emit(None); t.muse.start()
        self.assertIs(t.R.events.EMIT_SINK, t.muse.P.deliver)
        srv.shutdown(); tg.shutdown()


if __name__ == "__main__":
    unittest.main()
