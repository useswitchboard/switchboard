"""Switchboard Cloud with Muse, offline: a Muse connection signing in with OAuth (dynamic registration, resource
<cloud>/muse) and creating its bot through the manager bot, then the real `SB` (server/agents/muse/cli.py) in cloud
mode: hooks that ask the bell, take, send, files, status.
Uses the fake Telegram API from test_cloud.py; never a real token."""
import base64, hashlib, json, os, secrets, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud import MGR, FakeTG, _post, load_app  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "server", "agents", "muse", "sb.py")   # the Muse-side SB the cloud serves at /muse/sb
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

    def test_muse_end_to_end(self):
        tg = FakeTG(); d = tempfile.mkdtemp(); home = tempfile.mkdtemp(); hooks = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "SB_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_muse_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        slow = app.TelegramBot._privacy_off   # the setup after the webhook takes seconds in Telegram: as long here
        app.TelegramBot._privacy_off = lambda t: (time.sleep(1.5), slow(t))[1]
        self.addCleanup(setattr, app.TelegramBot, "_privacy_off", slow)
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
        self.assertIn("Plug the cord into <b>Telegram</b> to connect Muse.", page)
        self.assertIn('href="/assets/muse-mark.svg"', page)
        self.assertIn(b"<title>Muse</title>", urllib.request.urlopen(f"{base}/assets/muse-mark.svg").read())
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]

        # Ann (52) opens the manager bot from it and creates a bot: creating it is the approval
        mgr(2, message={"chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": f"/start login_{nonce}"})
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Let's create a new Telegram bot for Muse"))
        self.assertIn("/muse_", json.loads(ask["reply_markup"])["inline_keyboard"][0][0]["url"])
        mgr(3, managed_bot={"user": {"id": 52, "first_name": "Ann"}, "bot": {"id": 3001, "username": "bot3001"}})
        wait_for(lambda: "3001" in app.BOTS, "the new bot")
        t = app.BOTS["3001"]
        wait_for(lambda: tg.by("3001", "setWebhook"), "the webhook")
        self.assertTrue(t.muse.active())   # on once the webhook is: the events of the setup's seconds go to the Muse too
        self.assertFalse(any(m["text"].startswith("✅") for m in tg.by("1000", "sendMessage")))   # the bot says what's next
        self.assertFalse(any("Approve" in m.get("reply_markup", "") for m in tg.by("1000", "sendMessage")))
        # Telegram opens the new bot and sends /start: it says Muse is being connected, and where to go
        _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps({"update_id": 1, "message": {"message_id": 1, "date": int(time.time()),
              "chat": {"id": 52, "type": "private"}, "from": {"id": 52}, "text": "/start"}}).encode(),
              {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        self.assertTrue(tg.by("3001", "sendMessage")[-1]["text"].startswith("⏳ Connecting Muse to me. Go back to Muse"))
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
        wait_for(lambda: any(p.get("can_communicate_with_bots") == "true" for p in tg.by("3001", "setMySettings")), "bot-to-bot on")
        self.assertFalse(t.ready())   # until the Muse's hooks are set up
        st, _, ref = _post(f"{base}/token", urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": toks["refresh_token"],
                                                                   "client_id": cid}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        key = json.loads(ref)["access_token"]
        self.assertEqual(app.AUTH.platform(f"Bearer {key}"), "muse")   # a refreshed token is still Muse's
        self.assertEqual(_post(f"{base}/mcp", b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                               {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})[0], 403)

        # /setup.md, the link every agent gets, sends Muse to /setup-muse.md: its script and hooks stay off the shared page
        setup = urllib.request.urlopen(f"{base}/setup.md").read().decode()
        self.assertIn("**Muse** (Meta's agent): no connector. Fetch https://cloud.test/setup-muse.md and follow it.", setup)
        for muse_only in ("curl", "hooks.add", "You are my Muse", "Their own words"): self.assertNotIn(muse_only, setup)
        prompt = urllib.request.urlopen(f"{base}/setup-muse.md").read().decode()
        self.assertIn("SB cloud https://cloud.test", prompt); self.assertIn('resource "https://cloud.test/muse"', prompt)
        self.assertTrue(prompt.rstrip().endswith("don't post here about Telegram messages, unless one needs me here."))
        self.assertIn("never the older one where the hook's worker answers Telegram itself", prompt)   # so nobody reverts it
        for gone in ("/muse", "/muse/setup.txt"):
            with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(f"{base}{gone}")
        self.assertIn('api_hosts ["cloud.test"]', prompt); self.assertNotIn("{{", setup + prompt)
        self.assertIn("From here on, SB means  ~/switchboard-cloud/sb BOT", prompt); self.assertNotIn("~/switchboard/cloud/muse/sb", prompt)
        self.assertNotIn("POLLER DOWN", prompt); self.assertIn("switchboard-telegram-requests-<bot>", prompt)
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

        # the account's bots; @bot names which one a command is for
        self.assertEqual(sb("bots")[1], 'BOT {"bot": "@bot3001", "state": "free", "session": "Muse", "connected": true}')
        self.assertEqual(sb("@bot3001", "status")[1].splitlines()[0], 'BOT {"username": "bot3001"}')
        code, out, err = sb("@nobody", "status")
        self.assertEqual(code, 1); self.assertIn('NOT_CONNECTED {"bot": "@nobody"}', err)

        # no hooks before the bot has the Muse's name and picture (setup step 5)
        code, out, err = sb("@bot3001", "hooks")
        self.assertEqual(code, 1); self.assertIn("NO_IDENTITY", err)
        # SB identity: the bot takes the Muse's own name (one its owner gave it, not "Muse") and its own picture
        import struct, zlib
        def png(w, h):
            raw = b"".join(b"\x00" + b"\xff\x80\x00" * w for _ in range(h))
            chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        open(os.path.join(home, "avatar.png"), "wb").write(png(64, 64))
        open(os.path.join(home, "name.txt"), "w").write("Nova\n")
        names, photos = len(tg.by("3001", "setMyName")), len(tg.by("3001", "setMyProfilePhoto"))
        code, out, err = sb("@bot3001", "identity")
        self.assertEqual((code, out), (0, "identity set"), err)
        self.assertEqual(tg.by("3001", "setMyName")[names:][-1]["name"], "Nova")
        self.assertEqual(len(tg.by("3001", "setMyProfilePhoto")), photos + 1)   # its own picture, uploaded

        # hooks: two per bot, named after it: the relay, asking the bell about the bot's one lane (the stub holds no key),
        # and the fallback, which watches the bot's pending requests. Each comes with its prompt, filled in by the cloud
        code, out, err = sb("@bot3001", "hooks")
        self.assertEqual(code, 0, err)
        lines = [json.loads(l[5:]) for l in out.splitlines()]
        self.assertEqual([h["hook"] for h in lines], ["switchboard-bot3001", "switchboard-telegram-requests-bot3001"])
        self.assertTrue(lines[0]["script_path"].endswith("/switchboard-bot3001.sh"))
        req = os.path.join(home, "requests", "bot3001")
        self.assertEqual(sorted(os.listdir(req)), ["HANDLING.md", "done", "pending", "processing", "prompts"])
        relay_p, queue_p = (open(h["prompt_path"]).read() for h in lines)
        self.assertIn("~/switchboard-cloud/sb @bot3001 queue", relay_p); self.assertIn("You answer nothing yourself", relay_p)
        self.assertIn("~/switchboard-cloud/sb @bot3001 dispatch", queue_p)
        handling = open(os.path.join(req, "HANDLING.md")).read()
        self.assertIn("SB means  ~/switchboard-cloud/sb @bot3001", handling); self.assertIn("~/switchboard-cloud/requests/bot3001/pending/", handling)
        self.assertNotIn("{{", relay_p + queue_p + handling)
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
        def qhook():
            return subprocess.run(["bash", lines[1]["script_path"]], capture_output=True, text=True, timeout=30,
                                  env=dict(env, HATCH_HOOK_RUNTIME=runtime)).stdout.strip()
        self.assertEqual(qhook(), 'SILENT nothing stale {"waiting": 0}')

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
        code, out, err = sb("@bot3001", "take")
        self.assertEqual(code, 0, err)
        self.assertNotIn("POLLER DOWN", out)
        self.assertEqual(json.loads(out.splitlines()[0][5:])["chat"], "52")
        ev = json.loads([l for l in out.splitlines() if l.startswith("EVENT ")][0][6:])
        self.assertEqual((ev["text"], ev["message_id"]), ("hello", 2))   # its id: SB send --reply-to, react and edit take it
        dm["update_id"], dm["message"]["message_id"], dm["message"]["text"] = 7, 3, "you there?"
        _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(dm).encode(), hh)
        self.assertEqual(hook(), 'SILENT worker busy {"waiting": 1}')
        code, out, err = sb("send", "52", stdin="**Hi Ann**\n\nYes!")
        self.assertTrue(out.startswith("sent"), (out, err))
        self.assertTrue(any(p.get("chat_id") == "52" for p in tg.by("3001", "reply") + tg.by("3001", "sendMessage")))
        code, out, err = sb("take", "switchboard-1")   # a worker set up before one lane per bot still works
        self.assertIn('"you there?"', out); self.assertIn("HISTORY", out); self.assertIn("Hi Ann", out)
        self.assertEqual(sb("@bot3001", "take")[1], "NOTHING")

        # a mention in a group carries its message_id too, and SB send --reply-to quotes that message
        grp = {"id": -100555, "type": "supergroup", "title": "Team"}
        gu = {"update_id": 8, "message": {"message_id": 41, "date": int(time.time()), "chat": grp,
                                          "from": {"id": 52, "first_name": "Ann"}, "text": "@bot3001 test"}}
        self.assertEqual(_post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(gu).encode(), hh)[0], 200)
        ev = json.loads([l for l in sb("@bot3001", "take")[1].splitlines() if l.startswith("EVENT ")][0][6:])
        self.assertEqual((ev["chat_id"], ev["group"], ev["message_id"]), (-100555, "Team", 41))
        code, out, err = sb("send", "-100555", "--reply-to", "41", stdin="On it")
        self.assertTrue(out.startswith("sent"), (out, err))
        sent = [p for p in tg.by("3001", "reply") + tg.by("3001", "sendMessage") if p.get("chat_id") == "-100555" and "reply_parameters" in p]
        self.assertEqual(json.loads(sent[-1]["reply_parameters"])["message_id"], 41)

        # the relay: SB queue takes the new events into one request file per target and prints the summary that wakes
        # the Muse chat; a message already handed over is never written twice
        gu["update_id"], gu["message"]["message_id"], gu["message"]["text"] = 9, 42, "@bot3001 check Search Console"
        _post(f"{base}/tg/3001/{t.webhook_path}", json.dumps(gu).encode(), hh)
        code, out, err = sb("@bot3001", "queue")
        self.assertEqual(code, 0, err)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("TELEGRAM REQUESTS WAITING: process the pending request file(s) "), out)
        self.assertIn(f"in {home}/requests/bot3001/pending/ now, as {home}/requests/bot3001/HANDLING.md says, reply on Telegram", first)   # ~/switchboard-cloud/… on a Muse
        self.assertIn("- -100555 (Team): Ann: @bot3001 check Search Console", out)
        files = os.listdir(os.path.join(req, "pending")); self.assertEqual(len(files), 1)
        r = json.load(open(os.path.join(req, "pending", files[0])))
        self.assertEqual((r["target"], r["chat"]["name"], r["events"][0]["message_id"], r["events"][0]["text"]), ("-100555", "Team", 42, "@bot3001 check Search Console"))
        self.assertTrue(r["history"]); self.assertIn("created_at", r)
        self.assertEqual(sb("@bot3001", "queue")[1], "NOTHING")
        t.muse.S.put(t.muse.S.LANE, {"event": dict(r["events"][0])})   # the same message again (a retried take)
        self.assertEqual(sb("@bot3001", "queue")[1], "NOTHING")
        self.assertEqual(len(os.listdir(os.path.join(req, "pending"))), 1)
        # the fallback wakes only once a request has waited over a minute, and dispatch hands it over
        self.assertEqual(qhook(), 'SILENT nothing stale {"waiting": 1}')
        f = os.path.join(req, "pending", files[0]); os.utime(f, (time.time() - 120, time.time() - 120))
        self.assertEqual(qhook(), 'WAKE stale requests {"waiting": 1, "stale": 1}')
        code, out, err = sb("@bot3001", "dispatch")
        self.assertTrue(out.startswith(f"TELEGRAM REQUESTS WAITING: process the processing request file(s) {files[0]} in "), (out, err))
        self.assertEqual(os.listdir(os.path.join(req, "processing")), files)
        self.assertEqual(qhook(), 'SILENT nothing stale {"waiting": 0}'); self.assertEqual(sb("@bot3001", "dispatch")[1], "NOTHING")
        self.assertEqual(sb("bots")[1], 'BOT {"bot": "@bot3001", "state": "live", "session": "Muse", "connected": true}')

        # another Muse chat gets a bot of its own, in one tap: no sign-in again
        code, out, err = sb("new-bot")
        self.assertTrue(out.startswith("ADD "), (out, err))
        req = json.loads(out[4:]); self.assertIn("https://cloud.test/add?r=", req["link"])

        # files go up in the request
        f = os.path.join(home, "note.txt"); open(f, "w").write("hi")
        code, out, err = sb("send-file", "52", f, "a note")
        self.assertTrue(out.startswith("sent"), (out, err))
        # files someone sent come down in the response, saved under ~/switchboard/files
        src = os.path.join(tempfile.mkdtemp(), "file-abc.pdf"); open(src, "wb").write(b"%PDF-1.4 hello")
        t.R.messenger.fetch_by_id = lambda fid, *a: src
        code, out, err = sb("fetch-file", "BQACAgIAAxkBAAI")
        self.assertEqual((code, out), (0, os.path.join(home, "files", "file-abc.pdf")), err)
        self.assertEqual(open(out, "rb").read(), b"%PDF-1.4 hello")
        self.assertEqual(sb("bogus")[0], 1)

        # a Claude token can't drive the Muse endpoints
        st = _post(f"{base}/muse/status", b"{}", {"Authorization": "Bearer nope"})[0]
        self.assertEqual(st, 401)

        # after a restart the bot still spools for Muse; events left in an old lane move to the bot's one lane
        t.muse.S.put("switchboard-2", {"event": {"chat_id": 52, "text": "late"}})
        t.R.events.set_emit(None); t.muse.start()
        self.assertEqual(t.muse.S.pending("switchboard-2"), [])
        self.assertIn('"late"', sb("@bot3001", "take")[1])
        self.assertIs(t.R.events.EMIT_SINK, t.muse.P.deliver)
        srv.shutdown(); tg.shutdown()


if __name__ == "__main__":
    unittest.main()
