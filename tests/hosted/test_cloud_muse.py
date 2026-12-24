"""Muse on the hosted server, offline: a Muse connection signing in with OAuth (dynamic registration, resource
<cloud>/muse) and creating its bot through the manager bot, and what `SB` gets with that sign-in: its bots, another bot,
and what the log says. test_muse.py has what it does with a bot. Uses the fake Telegram API from inside.py; never a real
token."""
import json, os, subprocess, sys, tempfile, threading, time, unittest, urllib.request
import unittest.mock
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signin  # noqa: E402
from inside import FakeTG, _post, wait_for  # noqa: E402
from hosted_setups import load_app  # noqa: E402
from signin import MGR  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLI = os.path.join(ROOT, "server", "agents", "muse", "sb.py")   # the Muse-side SB the cloud serves at /muse/sb


class TestCloudMuse(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved)

    def test_muse_signs_in(self):
        tg = FakeTG(); d = tempfile.mkdtemp(); home = tempfile.mkdtemp(); hooks = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_", "SB_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{tg.server_address[1]}", MANAGER_BOT_TOKEN=MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        app = load_app("cloud_app_muse_test")
        os.makedirs(app.CLOUD_DIR, exist_ok=True)
        app.boot()
        muse_mod = sys.modules["server.agents.muse"]
        self.addCleanup(setattr, muse_mod, "HOLD", muse_mod.HOLD); muse_mod.HOLD = 0.2   # a bell with nothing new waits 15 s
        logs = []; signin.log_to(app, lambda *a: logs.append(" ".join(str(x) for x in a)))
        slow = app.TelegramBot._privacy_off   # the setup after the webhook takes seconds in Telegram: as long here
        app.TelegramBot._privacy_off = lambda t: (time.sleep(1.5), slow(t))[1]
        self.addCleanup(setattr, app.TelegramBot, "_privacy_off", slow)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        self.assertNotIn("PLATFORM", "".join(k for k in os.environ if k == "RELAY_PLATFORM"))   # loading Muse's modules leaks no env

        # Muse's connection registers itself and opens /authorize for the resource <cloud>/muse
        meta = json.loads(urllib.request.urlopen(f"{base}/.well-known/oauth-protected-resource/muse").read())
        self.assertEqual(meta["resource"], "https://cloud.test/muse")
        lg = signin.open_page(base, "muse", scope="switchboard"); page = lg["html"]
        self.assertIn("Plug the cord into <b>Telegram</b> to connect Muse.", page)
        self.assertIn('href="/assets/muse-mark.svg"', page)
        self.assertIn(b"<title>Muse</title>", urllib.request.urlopen(f"{base}/assets/muse-mark.svg").read())

        # Ann (52) opens the manager bot from it and creates a bot: creating it is the approval
        signin.say(base, tg, 52, f"/start login_{lg['nonce']}")
        ask = tg.by("1000", "sendMessage")[-1]
        self.assertTrue(ask["text"].startswith("Let's create a new Telegram bot for Muse"))
        self.assertIn("/muse_", json.loads(ask["reply_markup"])["inline_keyboard"][0][0]["url"])
        signin.create_bot(base, tg, 52, "3001")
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
        me = signin.finish(base, lg); first_tokens = me["access"], me["refresh"]
        self.assertEqual(signin.platform_of(app, me["access"]), "muse")
        wait_for(t.muse.active, "the Muse on"); self.assertEqual(signin.agent_of(app, "3001"), "Muse")
        wait_for(lambda: tg.by("3001", "setMyName"), "the bot's name")
        self.assertEqual(tg.by("3001", "setMyName")[-1]["name"], "Muse"); self.assertEqual(t.agent, "Muse")
        wait_for(lambda: any(p.get("can_communicate_with_bots") == "true" for p in tg.by("3001", "setMySettings")), "bot-to-bot on")
        self.assertFalse(t.ready())   # until the Muse's hooks are set up
        self.assertEqual(signin.refresh(base, me)[0], 200); key = me["access"]
        self.assertEqual(signin.platform_of(app, key), "muse")   # a refreshed token is still Muse's
        self.assertEqual(_post(f"{base}/mcp", b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                               {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})[0], 403)

        # only this server writes its address into the script it serves, and names its connection as every setup did
        prompt = urllib.request.urlopen(f"{base}/setup-muse.md").read().decode()
        self.assertIn("SB cloud https://cloud.test switchboard-cloud-cloud-test .", prompt); self.assertIn('resource "https://cloud.test/muse"', prompt)
        self.assertIn('request_api_access with provider "switchboard-cloud-cloud-test"', prompt)   # a server of its own: its own connection
        self.assertEqual(urllib.request.urlopen(f"{base}/muse/sb").read(), open(CLI, "rb").read())
        with unittest.mock.patch.dict(os.environ, CLOUD_PUBLIC_URL=app.HOSTED), unittest.mock.patch.dict(sys.modules):
            theirs = load_app("cloud_app_muse_hosted"); self.assertEqual(theirs.MUSE_SB, app.muse_sb(app.HOSTED))
            self.assertIn("SB cloud https://mcp.useswitchboard.chat switchboard-cloud .", theirs.muse_prompt())

        sb_env = dict(env, SB_HOME=home, SB_CLOUD_TOKEN=key, RELAY_MUSE_HOOKS=hooks)
        def sb(*args, stdin="", **extra):
            r = subprocess.run([sys.executable, "-I", CLI, *args], input=stdin, capture_output=True, text=True, timeout=60,
                               env=dict(sb_env, **extra))
            return r.returncode, r.stdout.strip(), r.stderr.strip()

        self.assertEqual(sb("status")[0], 1)   # no cloud chosen yet
        self.assertEqual(sb("cloud", "https://evil.test/x")[0], 1)
        self.assertEqual(sb("cloud", base), (0, f"CLOUD {base}", ""))
        self.assertEqual(sb("status", SB_CLOUD_TOKEN="wrong")[:2], (3, "NEEDS_LOGIN"))
        no_such = "oauth: muse status refused, NEEDS_LOGIN: no such token (wrong, already rotated, or expired a while ago)"
        self.assertIn(no_such, logs)
        code, out, err = sb("status")
        self.assertEqual(out.splitlines()[0], 'BOT {"username": "bot3001"}', err)

        # the account's bots; @bot names which one a command is for
        self.assertEqual(sb("bots")[1], 'BOT {"bot": "@bot3001", "state": "free", "session": "Muse", "connected": true}')
        self.assertIn("[3001] muse bots: 1 connected, 1 of them free; 0 not connected", logs)   # setup's first command
        self.assertEqual(sb("@other", "status")[0], 1)
        self.assertIn("[3001] muse status: NOT_CONNECTED, a bot this sign-in doesn't have", logs)
        self.assertEqual(sb("@bot3001", "status")[1].splitlines()[0], 'BOT {"username": "bot3001"}')
        code, out, err = sb("@nobody", "status")
        self.assertEqual(code, 1); self.assertIn('NOT_CONNECTED {"bot": "@nobody"}', err)

        # set up: the bot itself says it's ready, under the Muse's own name; the manager bot doesn't
        open(os.path.join(home, "name.txt"), "w").write("Nova\n")
        code, out, err = sb("@bot3001", "identity"); self.assertEqual(code, 0, err)
        code, out, err = sb("@bot3001", "hooks"); self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out[5:])["told"])   # the bot told its creator it's ready, so setup doesn't ask them to /start it
        self.assertTrue(t.ready())
        wait_for(lambda: any(m["text"] == "🟢 I'm ready. Nova is listening: say hi!" for m in tg.by("3001", "sendMessage")), "the ready note")
        self.assertFalse(any("is ready" in m["text"] for m in tg.by("1000", "sendMessage")))   # from the bot, not the manager
        # Ann owns it already (its creator): her messages reach the Muse with no claim step
        self.assertEqual(t.owner(), "52")
        self.assertEqual(_post(f"{base}/tg/3001/{t.webhook_path}", json.dumps({"update_id": 6, "message": {"message_id": 2, "date": int(time.time()),
              "chat": {"id": 52, "type": "private"}, "from": {"id": 52, "first_name": "Ann"}, "text": "hello"}}).encode(),
              {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})[0], 200)
        self.assertIn('"hello"', sb("@bot3001", "take")[1])
        self.assertEqual(sb("bots")[1], 'BOT {"bot": "@bot3001", "state": "live", "session": "Muse", "connected": true}')

        # another Muse chat gets a bot of its own, in one tap: no sign-in again
        code, out, err = sb("new-bot")
        self.assertTrue(out.startswith("ADD "), (out, err))
        req = json.loads(out[4:]); self.assertIn("https://cloud.test/add?r=", req["link"])
        self.assertIn("[3001] muse new-bot: ADD", logs)

        # a Claude token can't drive the Muse endpoints
        st = _post(f"{base}/muse/status", b"{}", {"Authorization": "Bearer nope"})[0]
        self.assertEqual(st, 401)
        self.assertEqual(logs.count(no_such), 1)   # the same reason again within a minute: no second line
        for secret in (key, *first_tokens, "/add?r="):
            self.assertFalse([ln for ln in logs if secret in ln])

        srv.shutdown(); tg.shutdown()


if __name__ == "__main__":
    unittest.main()
