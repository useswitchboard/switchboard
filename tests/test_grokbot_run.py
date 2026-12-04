"""GrokBot's run scripts against a fake Telegram API and a fake webhook: the poller (platforms/grokbot/run/poller.py)
and the CLI reply fallback (run/cli.py). The event JSON is the contract with every platform (the webhook body's
"event", and the Claude router's inbox.jsonl lines), so the exact events are pinned here. Never uses a real token.
"""
import json, os, shutil, subprocess, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fake_telegram import ROOT, FakeTelegram, clean_env

POLLER = os.path.join(ROOT, "platforms", "grokbot", "run", "poller.py")
SUPERVISE = os.path.join(ROOT, "platforms", "grokbot", "run", "supervise.sh")
CLI = os.path.join(ROOT, "platforms", "grokbot", "run", "cli.py")
OWNER, GROUP = 111, -1009
G = {"id": GROUP, "type": "supergroup", "title": "Team"}
ANN = {"id": OWNER, "first_name": "Ann", "username": "ann"}


class FakeWebhook(ThreadingHTTPServer):
    """Records POSTed bodies and their Authorization header; answers `fail` times with 500 first."""
    daemon_threads = True

    def __init__(self, fail=0, fail_status=500):
        self.posts = []; self.fail = fail; self.fail_status = fail_status; self.attempts = 0
        super().__init__(("127.0.0.1", 0), _Hook)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self): return f"http://127.0.0.1:{self.server_address[1]}/hook"


class _Hook(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.attempts += 1
        if self.server.fail > 0:
            self.server.fail -= 1; self.send_response(self.server.fail_status); self.end_headers(); return
        self.server.posts.append((self.headers.get("Authorization"), json.loads(body)))
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")


class TestGrokBotRun(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTelegram(); self.hook = FakeWebhook(); self.dir = tempfile.mkdtemp()
        json.dump({"dmPolicy": "allowlist", "allowFrom": [str(OWNER)], "owner": str(OWNER), "pending": {}, "identity_set": True},
                  open(f"{self.dir}/access.json", "w"))
        self.env = clean_env(TELEGRAM_API_BASE=self.tg.base, TELEGRAM_BOT_USERNAME="testbot", RELAY_STATE_DIR=self.dir,
                             RELAY_WEBHOOK_URL=self.hook.url, RELAY_WEBHOOK_SECRET="k3y", RELAY_DIRECT_ALLOW_HTTP="1")
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.kill(); self.p.wait()
        self.tg.shutdown(); self.hook.shutdown(); shutil.rmtree(self.dir, ignore_errors=True)

    def run_cli(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-I", CLI, *args], input=stdin, env=self.env, capture_output=True, text=True, timeout=30)

    def start_poller(self, **env):
        self.p = subprocess.Popen([sys.executable, "-I", POLLER], env=dict(self.env, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def events(self, n, timeout=20):
        end = time.time() + timeout
        while len(self.hook.posts) < n and time.time() < end: time.sleep(0.1)
        return [ev["event"] for _, ev in self.hook.posts]

    def write_direct(self, chat_id, url, secret):
        """A direct route the way a fresh install writes it: JSON map plus a mode-600 secret file."""
        folder = os.path.join(self.dir, "direct")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        path = os.path.join(self.dir, "direct_routes.json")
        routes = {}
        if os.path.exists(path):
            routes = json.load(open(path))
        routes[str(chat_id)] = url
        json.dump(routes, open(path, "w"))
        secret_path = os.path.join(folder, f"{chat_id}.secret")
        fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secret if secret.endswith("\n") else secret + "\n")
        os.chmod(secret_path, 0o600)

    def wait_posts(self, hook, n, timeout=20):
        end = time.time() + timeout
        while len(hook.posts) < n and time.time() < end: time.sleep(0.1)
        return hook.posts

    def test_import_has_no_side_effects(self):
        env = dict(self.env); env.pop("TELEGRAM_BOT_TOKEN")
        code = "import sys; sys.path.insert(0, %r); from relay import config, telegram, access, identity, events, handler, poller; print(config.TOKEN == '')" % ROOT
        r = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "True", r.stderr)
        r = subprocess.run([sys.executable, "-I", "-c", code], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "False"))
        self.assertEqual(self.tg.calls, [])

    def test_missing_token_or_webhook_fails_fast(self):
        env = dict(self.env); env.pop("TELEGRAM_BOT_TOKEN")
        r = subprocess.run([sys.executable, "-I", POLLER], env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(r.returncode, 0); self.assertIn("KeyError: 'TELEGRAM_BOT_TOKEN'", r.stderr)
        env = dict(self.env); env.pop("RELAY_WEBHOOK_URL")
        r = subprocess.run([sys.executable, "-I", POLLER], env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(r.returncode, 0); self.assertIn("RELAY_WEBHOOK_URL", r.stderr)
        self.assertEqual(self.tg.calls, [])

    def test_send_and_progress_cli(self):
        r = self.run_cli("progress", f"{OWNER}", stdin="working\n")
        self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stderr)
        r = self.run_cli("send", f"{GROUP}:77", stdin="**done**\nBUTTONS: A | B\n")
        self.assertEqual((r.returncode, r.stdout), (0, "sent\n"), r.stderr)
        rm = self.tg.find("sendRichMessage")[0]
        self.assertEqual((json.loads(rm["rich_message"]), rm["chat_id"], rm["message_thread_id"]), ({"markdown": "**done**"}, str(GROUP), "77"))
        self.assertEqual(json.loads(rm["reply_markup"]), {"inline_keyboard": [[{"text": "A", "callback_data": "A"}], [{"text": "B", "callback_data": "B"}]]})
        self.assertEqual(self.tg.find("sendMessage")[0]["text"], "⏳ working")

    def test_stop_drops_late_cli_replies_per_topic(self):
        """After /stop in a topic, the chat Bot's late send/progress there are dropped (still exit 0); other topics aren't."""
        self.start_poller()
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": ANN, "text": "/stop@testbot",
                                                  "is_topic_message": True, "message_thread_id": 77}})
        self.assertEqual(self.tg.wait_for("editMessageText", timeout=20)[0]["text"], "⏹ Stopped.")
        r = self.run_cli("send", f"{GROUP}:77", stdin="the late answer\n")
        self.assertEqual(r.returncode, 0, r.stderr); self.assertTrue(r.stdout.startswith("dropped: the user stopped this task"), r.stdout)
        r = self.run_cli("progress", f"{GROUP}:77", stdin="still going\n")
        self.assertTrue(r.stdout.startswith("dropped:"), r.stdout)
        self.assertEqual(self.run_cli("send", f"{GROUP}:88", stdin="other topic\n").stdout, "sent\n")
        texts = [json.loads(c["rich_message"])["markdown"] for c in self.tg.find("sendRichMessage")]
        self.assertNotIn("the late answer", texts); self.assertIn("other topic", texts)
        self.assertEqual([c["text"] for c in self.tg.find("sendMessage") if c["text"].startswith("⏳")], [])

    def test_dev_mode_tags_only_owner_dms(self):
        """RELAY_DEV_MODE=1 adds "dev": true to the owner's DMs only; other allowed DM users and groups are untouched."""
        a = json.load(open(f"{self.dir}/access.json")); a["allowFrom"].append("555"); json.dump(a, open(f"{self.dir}/access.json", "w"))
        self.tg.push(
            {"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "resync"}},
            {"update_id": 2, "message": {"message_id": 2, "chat": {"id": 555, "type": "private"}, "from": {"id": 555, "first_name": "Bo"}, "text": "resync"}},
            {"update_id": 3, "message": {"message_id": 3, "chat": G, "from": ANN, "text": "@testbot resync"}})
        self.start_poller(RELAY_DEV_MODE="1")
        self.assertEqual([(e["chat_id"], e.get("dev")) for e in self.events(3)], [(OWNER, True), (555, None), (GROUP, None)])

    def test_dev_mode_tags_only_owner_dm_taps(self):
        """RELAY_DEV_MODE=1 adds "dev": true (and the tapped message as reply_to) to the owner's DM button/approval taps only."""
        a = json.load(open(f"{self.dir}/access.json")); a["allowFrom"].append("555"); json.dump(a, open(f"{self.dir}/access.json", "w"))
        BO = {"id": 555, "first_name": "Bo"}
        self.tg.push(
            {"update_id": 1, "callback_query": {"id": "a", "from": ANN, "data": "Yes",
                                                "message": {"message_id": 9, "chat": {"id": OWNER, "type": "private"}, "text": "🛠️ Router: restart?"}}},
            {"update_id": 2, "callback_query": {"id": "b", "from": ANN, "data": "!✅ Approve",
                                                "message": {"message_id": 10, "chat": {"id": OWNER, "type": "private"}, "text": "🛠️ Router: archive?"}}},
            {"update_id": 3, "callback_query": {"id": "c", "from": BO, "data": "Yes",
                                                "message": {"message_id": 11, "chat": {"id": 555, "type": "private"}, "text": "Pick"}}},
            {"update_id": 4, "callback_query": {"id": "d", "from": ANN, "data": "Yes", "message": {"message_id": 12, "chat": G, "text": "Pick"}}})
        self.start_poller(RELAY_DEV_MODE="1")
        evs = self.events(4)
        self.assertEqual([(e["chat_id"], e["text"], e.get("dev")) for e in evs],
                         [(OWNER, "[button] Yes", True), (OWNER, "[approval] ✅ Approve", True), (555, "[button] Yes", None), (GROUP, "[button] Yes", None)])
        self.assertEqual([e.get("reply_to") for e in evs], ["🛠️ Router: restart?", "🛠️ Router: archive?", None, None])

    def test_failed_delivery_retries_the_same_update(self):
        self.hook.fail = 3   # the first delivery's 3 attempts all fail
        up = {"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "hi"}}
        self.tg.push(up); self.start_poller()
        end = time.time() + 30
        while self.hook.fail and time.time() < end: time.sleep(0.2)
        time.sleep(1)
        self.assertFalse(os.path.exists(f"{self.dir}/offset"))   # not advanced: Telegram sends the update again
        self.tg.push(up)   # (the fake API hands out each update once; the real one repeats it until the offset moves)
        self.assertEqual([e["text"] for e in self.events(1, timeout=30)], ["hi"])
        end = time.time() + 5
        while not os.path.exists(f"{self.dir}/offset") and time.time() < end: time.sleep(0.1)
        self.assertEqual(open(f"{self.dir}/offset").read(), "2")

    def test_second_poller_refuses_to_start(self):
        self.start_poller(); self.assertTrue(self.tg.wait_for("getUpdates"))
        r = subprocess.run([sys.executable, "-I", POLLER], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(r.returncode, 0); self.assertIn("poll.lock", r.stderr)

    def test_own_avatar_is_fitted_to_the_circle_on_first_setup(self):
        from test_avatar import rgba_png
        json.dump({"dmPolicy": "pairing", "allowFrom": [], "pending": {}}, open(f"{self.dir}/access.json", "w"))   # a fresh bot
        img = os.path.join(self.dir, "agent.png")
        open(img, "wb").write(rgba_png(60, 40, lambda x, y: (200, 50, 50, 255) if 5 <= x < 25 and 5 <= y < 35 else (0, 0, 0, 0)))
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "/start"}})
        self.start_poller(RELAY_PLATFORM="grokbot", RELAY_AVATAR=img)
        body = self.tg.wait_for("setMyProfilePhoto", timeout=20)[0]["_multipart"]
        png = body[body.index(b"\x89PNG"):]
        self.assertEqual(png[16:24], (1024).to_bytes(4, "big") * 2)   # IHDR: fitted to 1024x1024, not the raw 60x40
        self.assertEqual(self.tg.find("setMyName")[0]["name"], "GrokBot")

    def test_own_avatar_png_in_the_repo_is_used_without_relay_avatar(self):
        from test_avatar import rgba_png
        json.dump({"dmPolicy": "pairing", "allowFrom": [], "pending": {}}, open(f"{self.dir}/access.json", "w"))
        open(os.path.join(self.dir, "avatar.png"), "wb").write(rgba_png(40, 40, lambda x, y: (20, 200, 20, 255) if 10 <= x < 30 and 10 <= y < 30 else (0, 0, 0, 0)))
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "/start"}})
        self.start_poller(RELAY_PLATFORM="grokbot")
        body = self.tg.wait_for("setMyProfilePhoto", timeout=20)[0]["_multipart"]
        self.assertEqual(body[body.index(b"\x89PNG"):][16:24], (1024).to_bytes(4, "big") * 2)   # its own picture, fitted

    def test_webhook_events_unchanged(self):
        ups = [
            {"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "hello"}},
            {"update_id": 2, "message": {"message_id": 2, "chat": G, "from": {"id": 333, "first_name": "Eve", "last_name": "Smith", "username": "eve"},
                                         "text": "@testbot hi", "is_topic_message": True, "message_thread_id": 77,
                                         "reply_to_message": {"message_id": 77, "forum_topic_created": {"name": "Ops"}, "from": {"id": 1}}}},
            {"update_id": 3, "callback_query": {"id": "c", "from": ANN, "data": "Yes",
                                                "message": {"message_id": 9, "chat": {"id": OWNER, "type": "private"}, "text": "Pick"}}},
            {"update_id": 4, "callback_query": {"id": "d", "from": ANN, "data": "!✅ Approve", "message": {"message_id": 10, "chat": G, "text": "Ok?"}}},
            {"update_id": 5, "message": {"message_id": 5, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "/new"}},
            {"update_id": 6, "stopped_message_generation": {"chat": {"id": OWNER, "type": "private"}}},
            {"update_id": 7, "my_chat_member": {"chat": {"id": -5, "type": "group", "title": "New"}, "from": ANN,
                                                "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}}},
            {"update_id": 8, "my_chat_member": {"chat": {"id": -5, "type": "group", "title": "New"}, "from": ANN,
                                                "old_chat_member": {"status": "member"}, "new_chat_member": {"status": "left"}}},
            {"update_id": 9, "message": {"message_id": 9, "chat": {"id": 444, "type": "private"}, "from": {"id": 444, "first_name": "Zed"}, "text": "hi"}},
        ]
        self.tg.push(*ups)
        a = json.load(open(f"{self.dir}/access.json")); a["dmPolicy"] = "pairing"; json.dump(a, open(f"{self.dir}/access.json", "w"))
        self.start_poller()
        evs = self.events(6)
        end = time.time() + 10
        while not (os.path.exists(f"{self.dir}/offset") and open(f"{self.dir}/offset").read() == "10") and time.time() < end: time.sleep(0.1)
        expected = [
            '{"chat_id": 111, "from": "Ann @ann", "text": "hello"}',
            '{"chat_id": -1009, "group": "Team", "from": "Eve Smith @eve", "user_id": 333, "text": "@testbot hi", "thread_id": 77, "bot_title": "Helper", "topic": "Ops", "reply_to": "[non-text]"}',
            '{"chat_id": 111, "from": "Ann", "user_id": 111, "text": "[button] Yes"}',
            '{"chat_id": -1009, "from": "Ann", "user_id": 111, "text": "[approval] \\u2705 Approve", "by_owner": true, "group": "Team"}',
            '{"command": "new", "chat_id": 111, "from": "Ann"}',
            '{"command": "stop", "chat_id": 111, "from": "Stop button"}',
        ]
        # System events (group_added, group_removed, pairing_request) are handled by the poller and never posted.
        # Their JSON is pinned on the Claude side (test_relay_mcp: test_system_events_in_the_inbox_unchanged).
        self.assertEqual([json.dumps(e) for e in evs], expected)
        self.assertTrue(json.load(open(f"{self.dir}/access.json"))["pending"])   # the pairing request was still recorded
        self.assertEqual({auth for auth, _ in self.hook.posts}, {"Bearer k3y"})
        self.assertIn("update", self.hook.posts[0][1])
        self.assertEqual(open(f"{self.dir}/offset").read(), "10")
        cmds = json.loads(self.tg.find("setMyCommands")[0]["commands"])
        self.assertEqual([c["command"] for c in cmds], ["help", "settings", "new", "stop", "status", "mode", "newavatar"])

    def test_direct_route_posts_to_the_chat_webhook(self):
        """A listed chat skips the router. The bearer is that chat's secret, and the body stays {event, update}."""
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        posts = self.wait_posts(chat, 1)
        self.assertEqual(len(posts), 1, posts)
        auth, body = posts[0]
        self.assertEqual(auth, "Bearer chat-secret")
        self.assertEqual(body["event"]["chat_id"], GROUP)
        self.assertEqual(body["event"]["text"], "@testbot hi")
        self.assertIn("update", body)
        self.assertEqual(self.hook.posts, [])
        self.assertEqual(oct(os.stat(os.path.join(self.dir, "direct", f"{GROUP}.secret")).st_mode & 0o777), "0o600")

    def test_direct_and_router_deliveries_share_one_poller(self):
        """One batch: the routed group goes direct, the owner's DM stays on the router, and a system event for the routed group stays on the router."""
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.tg.push(
            {"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "dm"}},
            {"update_id": 2, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}},
            {"update_id": 3, "my_chat_member": {"chat": {"id": GROUP, "type": "supergroup", "title": "Team"}, "from": ANN,
                                                "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}}},
            {"update_id": 4, "message": {"message_id": 4, "chat": G, "from": ANN, "text": "/new@testbot"}})
        self.start_poller()
        self.events(2)
        router_events = [ev["event"] for _, ev in self.hook.posts]
        self.assertEqual(router_events[0]["text"], "dm")
        self.assertEqual(router_events[1].get("command"), "new")  # no "group" field: stays on the router (group_added isn't posted)
        self.assertTrue(all(auth == "Bearer k3y" for auth, _ in self.hook.posts))
        posts = self.wait_posts(chat, 1)
        self.assertEqual(posts[0][1]["event"]["text"], "@testbot hi")
        self.assertEqual(posts[0][0], "Bearer chat-secret")

    def test_system_events_are_handled_by_the_poller(self):
        """owner_claimed and group_removed are never posted, not even when the chat is listed; group_removed forgets the chat."""
        json.dump({"dmPolicy": "pairing", "allowFrom": [], "pending": {}}, open(f"{self.dir}/access.json", "w"))
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(OWNER, chat.url, "owner-secret")
        self.write_direct(-5, chat.url, "group-secret")
        self.tg.push(
            {"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "/start"}},
            {"update_id": 2, "my_chat_member": {"chat": {"id": -5, "type": "group", "title": "New"}, "from": ANN,
                                                "old_chat_member": {"status": "member"}, "new_chat_member": {"status": "left"}}})
        json.dump({"-5": {"id": "bot-1", "name": "Telegram: New"}}, open(f"{self.dir}/routes.json", "w"))
        self.start_poller()
        end = time.time() + 15
        while not (os.path.exists(f"{self.dir}/offset") and open(f"{self.dir}/offset").read() == "3") and time.time() < end: time.sleep(0.1)
        time.sleep(0.5)
        self.assertEqual((self.hook.posts, chat.posts), ([], []))
        self.assertEqual(json.load(open(f"{self.dir}/access.json"))["owner"], str(OWNER))
        self.assertEqual(json.load(open(f"{self.dir}/routes.json")), {})
        self.assertEqual(list(json.load(open(f"{self.dir}/direct_routes.json"))), [str(OWNER)])
        self.assertFalse(os.path.exists(f"{self.dir}/direct/-5.secret"))

    def test_supergroup_migration_keeps_the_chat_bot_and_its_direct_route(self):
        """A basic group that becomes a supergroup (new chat id) keeps its Bot, direct route and secret; no second welcome."""
        old, new = -4001, -1004001
        oldg, newg = {"id": old, "type": "group", "title": "Team"}, {"id": new, "type": "supergroup", "title": "Team"}
        a = json.load(open(f"{self.dir}/access.json")); a["groups"] = {str(old): {"title": "Team", "added_by": str(OWNER), "mode": "smart"}}
        json.dump(a, open(f"{self.dir}/access.json", "w"))
        json.dump({str(old): {"id": "bot-1", "name": "Telegram: Team"}}, open(f"{self.dir}/routes.json", "w"))
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(old, chat.url, "chat-secret")
        self.tg.push(
            {"update_id": 1, "my_chat_member": {"chat": newg, "from": ANN, "old_chat_member": {"status": "left"},
                                                "new_chat_member": {"status": "administrator"}}},
            {"update_id": 2, "message": {"message_id": 30, "date": 0, "chat": oldg, "from": ANN, "migrate_to_chat_id": new}},
            {"update_id": 3, "message": {"message_id": 1, "date": 0, "chat": newg, "from": ANN, "migrate_from_chat_id": old}},
            {"update_id": 4, "message": {"message_id": 2, "chat": newg, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        posts = self.wait_posts(chat, 1)
        self.assertEqual([(auth, body["event"]["chat_id"], body["event"]["text"]) for auth, body in posts], [("Bearer chat-secret", new, "@testbot hi")])
        self.assertEqual(self.hook.posts, [])   # group_migrated and the join are handled by the poller, never posted
        self.assertFalse([p for p in self.tg.find("sendMessage") if p["text"].startswith(("👋 Hi!", "✅ You added me"))])
        self.assertEqual(json.load(open(f"{self.dir}/routes.json")), {str(new): {"id": "bot-1", "name": "Telegram: Team"}})
        self.assertEqual(list(json.load(open(f"{self.dir}/direct_routes.json"))), [str(new)])
        self.assertEqual(sorted(os.listdir(f"{self.dir}/direct")), [f"{new}.secret"])
        self.assertEqual(json.load(open(f"{self.dir}/access.json"))["groups"], {str(new): {"title": "Team", "added_by": str(OWNER), "mode": "smart"}})
        r = self.run_cli("send", str(old), stdin="still here")   # a chat Bot that remembers the old id
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.tg.find("sendRichMessage")[-1]["chat_id"], str(new))

    def test_missing_or_empty_direct_secret_falls_back_to_the_router(self):
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        json.dump({str(GROUP): chat.url}, open(f"{self.dir}/direct_routes.json", "w"))
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        self.assertEqual(self.events(1)[0]["text"], "@testbot hi")
        self.assertEqual(self.hook.posts[0][0], "Bearer k3y")
        self.assertEqual(chat.posts, [])

    def test_direct_route_is_read_on_every_delivery(self):
        """Adding a route while the poller is running takes effect on the next event. No restart."""
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "first"}})
        self.start_poller()
        self.assertEqual(self.events(1)[0]["text"], "first")
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "later-secret")
        self.tg.push({"update_id": 2, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot later"}})
        posts = self.wait_posts(chat, 1)
        self.assertEqual(posts[0][0], "Bearer later-secret")
        self.assertEqual(posts[0][1]["event"]["text"], "@testbot later")
        self.assertEqual(len(self.hook.posts), 1)

    def test_direct_http_failure_falls_back_to_the_router(self):
        """A dead chat webhook must not hold the offset. After its retries, the event goes to the router."""
        chat = FakeWebhook(fail=3); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        ev = self.events(1, timeout=30)
        self.assertEqual(ev[0]["text"], "@testbot hi")
        self.assertEqual(self.hook.posts[0][0], "Bearer k3y")
        self.assertEqual(chat.posts, [])
        self.assertEqual(chat.attempts, 3)
        end = time.time() + 5
        while not os.path.exists(f"{self.dir}/offset") and time.time() < end: time.sleep(0.1)
        self.assertTrue(os.path.exists(f"{self.dir}/offset"))

    def test_direct_4xx_falls_back_without_the_long_retry(self):
        chat = FakeWebhook(fail=1, fail_status=404); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        ev = self.events(1, timeout=10)
        self.assertEqual(ev[0]["text"], "@testbot hi")
        self.assertEqual(chat.attempts, 1)
        self.assertEqual(self.hook.posts[0][0], "Bearer k3y")

    def test_target_falls_back_unless_the_route_is_usable(self):
        """The choice itself: system events, unknown chats, bad keys, bad URLs, empty secrets, and a broken file all stay on the router."""
        self.write_direct(GROUP, "http://127.0.0.1/chat", "s3cret")
        routes = json.load(open(f"{self.dir}/direct_routes.json"))
        routes.update({"5": "notaurl", "../x": "http://127.0.0.1/evil", "7": "http://127.0.0.1/empty"})
        json.dump(routes, open(f"{self.dir}/direct_routes.json", "w"))
        open(os.path.join(self.dir, "direct", "7.secret"), "w").write("  \n")
        open(os.path.join(self.dir, "x.secret"), "w").write("LEAKED")
        code = """
import importlib.util, os
spec = importlib.util.spec_from_file_location("grokbot_poller", os.environ["POLLER"])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
G = %d
url, sec = m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Helper"})
assert (url, sec) == ("http://127.0.0.1/chat", "s3cret"), (url, sec)
assert m.target({"chat_id": G, "text": "hi"}) == (m.WEBHOOK, m.SECRET)  # no group: not a direct route
assert m.target({"chat_id": G, "text": "hi", "owner_claimed": "1"}) == (m.WEBHOOK, m.SECRET)
assert m.target({"group_added": G, "group": "Team"}) == (m.WEBHOOK, m.SECRET)
assert m.target({"group_removed": -5}) == (m.WEBHOOK, m.SECRET)
assert m.target({"pairing_request": "ab", "from": "Zed"}) == (m.WEBHOOK, m.SECRET)
assert m.target({"chat_id": 999, "text": "x"}) == (m.WEBHOOK, m.SECRET)
assert m.target({"chat_id": "../x"}) == (m.WEBHOOK, m.SECRET)
assert m.target({"chat_id": 5}) == (m.WEBHOOK, m.SECRET)
assert m.target({"chat_id": 7}) == (m.WEBHOOK, m.SECRET)
assert m.target("nope") == (m.WEBHOOK, m.SECRET)
assert m.target({"text": "no chat"}) == (m.WEBHOOK, m.SECRET)
open(os.environ["RELAY_STATE_DIR"] + "/direct_routes.json", "w").write("{")
assert m.target({"chat_id": G, "text": "hi"}) == (m.WEBHOOK, m.SECRET)
print("ok")
""" % GROUP
        env = dict(self.env, POLLER=POLLER)
        r = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr + r.stdout)

    def write_name(self, chat_id, name):
        path = os.path.join(self.dir, "direct_names.json")
        names = {}
        if os.path.exists(path):
            names = json.load(open(path))
        if name is None:
            names.pop(str(chat_id), None)
        else:
            names[str(chat_id)] = name
        json.dump(names, open(path, "w"))

    def test_matching_saved_name_stays_on_the_chat_webhook(self):
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.write_name(GROUP, "Helper")
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        posts = self.wait_posts(chat, 1)
        self.assertEqual(posts[0][0], "Bearer chat-secret")
        self.assertEqual(posts[0][1]["event"]["bot_title"], "Helper")
        self.assertEqual(self.hook.posts, [])

    def test_renamed_title_sends_the_group_back_to_the_router(self):
        """The saved name stays put, so the old webhook stops getting events and the router can set the new Bot up."""
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.write_name(GROUP, "Old Title")
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        ev = self.events(1)[0]
        self.assertEqual(ev.get("bot_title"), "Helper")
        self.assertEqual(self.hook.posts[0][0], "Bearer k3y")
        self.assertEqual(chat.posts, [])
        self.assertEqual(json.load(open(f"{self.dir}/direct_names.json"))[str(GROUP)], "Old Title")

    def test_direct_route_without_a_name_latches_the_current_title(self):
        chat = FakeWebhook(); self.addCleanup(chat.shutdown)
        self.write_direct(GROUP, chat.url, "chat-secret")
        self.tg.push({"update_id": 1, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi"}})
        self.start_poller()
        posts = self.wait_posts(chat, 1)
        self.assertEqual(posts[0][1]["event"]["text"], "@testbot hi")
        self.assertEqual(json.load(open(f"{self.dir}/direct_names.json")), {str(GROUP): "Helper"})
        self.assertEqual(self.hook.posts, [])

    def test_target_reroutes_only_when_the_saved_bot_name_differs(self):
        """Title added, title removed, and a rename back to a previous name all go to the router. A saved name is not overwritten. Taps do not decide it."""
        self.write_direct(GROUP, "http://127.0.0.1/chat", "s3cret")
        self.write_name(GROUP, "Helper")
        code = r"""
import importlib.util, json, os
spec = importlib.util.spec_from_file_location("grokbot_poller", os.environ["POLLER"])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
G = %d
direct = "http://127.0.0.1/chat"
names = os.environ["RELAY_STATE_DIR"] + "/direct_names.json"
def saved():
    return json.load(open(names))[str(G)]
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Helper"})[0] == direct
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Ops"}) == (m.WEBHOOK, m.SECRET)
assert saved() == "Helper"
assert m.target({"chat_id": G, "group": "Team", "text": "hi"})[0] == direct  # no bot_title key: lookup failed, not a rename
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": ""}) == (m.WEBHOOK, m.SECRET)  # tag confirmed gone
assert m.target({"chat_id": G, "group": "Renamed", "text": "hi", "bot_title": ""}) == (m.WEBHOOK, m.SECRET)
assert m.target({"chat_id": G, "group": "Team", "text": "[button] Yes"})[0] == direct
assert m.target({"chat_id": G, "group": "Team", "text": "[approval] Yes", "by_owner": True})[0] == direct
assert m.target({"command": "new", "chat_id": G, "from": "Ann"}) == (m.WEBHOOK, m.SECRET)  # no group
# rename back onto a Bot name that already exists is still just a different tag
json.dump({str(G): "Telegram: Team"}, open(names, "w"))
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Helper"}) == (m.WEBHOOK, m.SECRET)
assert m.target({"chat_id": G, "group": "Renamed", "text": "hi", "bot_title": ""})[0] == direct  # group rename, still untagged
assert saved() == "Telegram: Team"
# Telegram's default "Admin" label is not a tag: same as untagged
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Admin"})[0] == direct
assert m.bot_name_for({"bot_title": "Admin"}, None, "Team") == "Telegram: Team"
# no saved name: latch the current one and keep the direct webhook
os.remove(names)
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Helper"})[0] == direct
assert saved() == "Helper"
assert m.target({"chat_id": G, "group": "Team", "text": "hi", "bot_title": "Helper"})[0] == direct
# the owner's DM stays on the router even if a direct route was written for that chat
json.dump({"111": "Nope"}, open(names, "w"))
assert m.target({"chat_id": 111, "text": "dm"}) == (m.WEBHOOK, m.SECRET)
print("ok")
""" % GROUP
        self.write_direct(111, "http://127.0.0.1/dm", "dm-secret")
        env = dict(self.env, POLLER=POLLER)
        r = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr + r.stdout)


    # ------------------------------------------------ bookkeeping done in code (no routine run spent on it)

    def sent_texts(self):
        out = [json.loads(c["rich_message"])["markdown"] for c in self.tg.find("sendRichMessage")]
        return out + [c["text"] for c in self.tg.find("sendMessage")]

    def test_router_body_carries_the_route_and_a_ready_handoff(self):
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "dm"}},
                     {"update_id": 2, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "@testbot hi", "is_topic_message": True,
                                                  "message_thread_id": 77}})
        self.start_poller()
        self.events(2)
        (_, dm), (_, grp) = self.hook.posts
        self.assertEqual(dm["route"], {"kind": "owner_dm"})
        r = grp["route"]
        self.assertEqual({k: r[k] for k in ("kind", "key", "group", "bot_name", "known_bot", "new_bot", "direct", "notify")},
                         {"kind": "handoff", "key": str(GROUP), "group": "Team", "bot_name": "Helper", "known_bot": None,
                          "new_bot": False, "direct": "missing", "notify": f"{GROUP}:77"})
        lines = r["handoff"].splitlines()
        self.assertEqual(lines[:7], ["HANDOFF", f"chat_id: {GROUP}", "group: Team", "bot_name: Helper", "bot_id: <BOT_ID>",
                                     "direct: missing", f"notify: {GROUP}:77"])
        self.assertTrue(lines[7].startswith("register: python3 -I ") and lines[7].endswith(f'direct set {GROUP} <WEBHOOK_URL> "Helper" --notify {GROUP}:77'), lines[7])
        self.assertEqual(json.loads(lines[8][len("EVENT "):])["text"], "@testbot hi")

    def test_known_bot_and_new_command(self):
        json.dump({str(GROUP): {"id": "bot-7", "name": "Helper"}}, open(f"{self.dir}/routes.json", "w"))
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": ANN, "text": "@testbot hi"}},
                     {"update_id": 2, "message": {"message_id": 2, "chat": G, "from": ANN, "text": "/new@testbot"}})
        self.start_poller()
        self.events(2)
        first, new = self.hook.posts[0][1]["route"], self.hook.posts[1][1]["route"]
        self.assertEqual(first["known_bot"], {"id": "bot-7", "name": "Helper"})
        self.assertEqual(new["handoff"].splitlines()[-1], f"NEW {GROUP}")   # a titled Bot is told to start over, not replaced

    def test_setup_notices_once_then_queued_then_quiet(self):
        self.tg.push(*[{"update_id": i, "message": {"message_id": i, "chat": G, "from": ANN, "text": f"@testbot m{i}"}} for i in (1, 2, 3)])
        self.start_poller()
        self.events(3)
        notices = [t for t in self.sent_texts() if t.startswith(("⚙️", "⏳"))]
        self.assertEqual(len(notices), 2, notices)
        self.assertIn('connecting it to my bot "Helper"', notices[0])
        self.assertEqual(notices[1], "⚙️ Still setting up… ⏳ Your message is queued.")

    def test_new_dm_gets_a_starting_notice_until_its_bot_exists(self):
        a = json.load(open(f"{self.dir}/access.json")); a["allowFrom"].append("555"); json.dump(a, open(f"{self.dir}/access.json", "w"))
        bo = {"id": 555, "type": "private"}
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "dm"}},
                     {"update_id": 2, "message": {"message_id": 2, "chat": bo, "from": {"id": 555, "first_name": "Bo"}, "text": "hi"}})
        self.start_poller()
        self.events(2)
        # in a DM it's the text of the Thinking… placeholder (sendMessageDraft), which then becomes the reply
        starting = [c for c in self.tg.find("sendMessage") + self.tg.find("sendMessageDraft") if c.get("text", "").startswith("⚙️ Starting a new session")]
        self.assertEqual({str(c["chat_id"]) for c in starting}, {"555"})   # not the owner's DM
        self.assertEqual(self.hook.posts[1][1]["route"]["bot_name"], "Telegram: Bo")

    def test_dm_with_a_bot_gets_no_starting_notice(self):
        a = json.load(open(f"{self.dir}/access.json")); a["allowFrom"].append("555"); json.dump(a, open(f"{self.dir}/access.json", "w"))
        json.dump({"555": {"id": "bot-9", "name": "Telegram: Bo"}}, open(f"{self.dir}/routes.json", "w"))
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": 555, "type": "private"}, "from": {"id": 555, "first_name": "Bo"}, "text": "hi"}})
        self.start_poller()
        self.events(1)
        self.assertFalse([t for t in self.sent_texts() if t.startswith("⚙️ Starting")])

    def test_status_is_answered_by_the_poller(self):
        json.dump({str(GROUP): {"id": "bot-7", "name": "Helper"}}, open(f"{self.dir}/routes.json", "w"))
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "/status"}},
                     {"update_id": 2, "message": {"message_id": 2, "chat": {"id": OWNER, "type": "private"}, "from": ANN, "text": "after"}})
        self.start_poller()
        self.assertEqual([e.get("text") for e in self.events(1)], ["after"])
        self.assertTrue(any(t.startswith("**Chats**") and "Helper" in t for t in self.sent_texts()), self.sent_texts())

    def test_group_tasks_carry_their_brief(self):
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": ANN, "text": "/groupdesc@testbot"}})
        self.start_poller()
        e = self.events(1)[0]
        self.assertEqual(e["command"], "groupdesc")
        self.assertIn(f"set_group_description with chat {GROUP}", e["brief"])

    def test_supervisor_stops_when_the_poller_cannot_run(self):
        env = dict(self.env); env.pop("RELAY_WEBHOOK_URL")
        r = subprocess.run(["bash", SUPERVISE], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2); self.assertIn("not restarting", r.stderr)
        self.assertFalse(os.path.exists(f"{self.dir}/supervisor.pid"))

    def test_install_checks_starts_and_stop_stops(self):
        from test_avatar import rgba_png
        run = os.path.join(ROOT, "platforms", "grokbot", "run")
        env = dict(self.env, RELAY_INSTALL_WAIT="2")
        r = subprocess.run(["bash", f"{run}/install.sh"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "FAILED: NEEDS_AVATAR", r.stdout + r.stderr)
        open(f"{self.dir}/avatar.png", "wb").write(rgba_png(40, 40, lambda x, y: (200, 50, 50, 255) if 10 <= x < 30 and 10 <= y < 30 else (0, 0, 0, 0)))
        try:
            r = subprocess.run(["bash", f"{run}/install.sh"], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.stdout.strip().splitlines()[-1], "INSTALLED", r.stdout + r.stderr)
            self.assertNotIn(env["TELEGRAM_BOT_TOKEN"], r.stdout + r.stderr)
            self.assertTrue(os.path.exists(f"{self.dir}/media/avatar.fitted.preview.png"))
            self.assertTrue(os.path.exists(f"{self.dir}/supervisor.pid"))
        finally:
            r = subprocess.run(["bash", f"{run}/stop.sh"], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "stopped")
        self.assertFalse(os.path.exists(f"{self.dir}/supervisor.pid"))

    # ------------------------------------------------ the CLI owns every routing file

    def test_cli_routes(self):
        self.assertEqual(self.run_cli("route", "get", str(GROUP)).stdout, "none\n")
        self.assertEqual(self.run_cli("route", "set", str(GROUP), "bot-1", "Telegram:", "Team").stdout, "ok\n")
        self.assertEqual(self.run_cli("route", "get", str(GROUP)).stdout, "bot-1\tTelegram: Team\n")
        self.assertEqual(self.run_cli("status").stdout, f"{GROUP}\tTelegram: Team\tbot-1\trouter\n")
        r = self.run_cli("route", "set", "not-a-chat", "x", "y")
        self.assertNotEqual(r.returncode, 0); self.assertIn("error", r.stderr)
        self.run_cli("route", "drop", str(GROUP))
        self.assertEqual(json.load(open(f"{self.dir}/routes.json")), {})

    def test_cli_direct_route_setup(self):
        r = self.run_cli("direct", "set", str(GROUP), "https://h/x", "Helper")
        self.assertNotEqual(r.returncode, 0)   # no secret yet
        self.env["ROUTINE_WEBHOOK_SECRET_ABC"] = "s3cr3t"
        r = self.run_cli("direct", "write-secret", str(GROUP))
        self.assertEqual(r.stdout, f"wrote direct/{GROUP}.secret from ROUTINE_WEBHOOK_SECRET_ABC\n"); self.assertNotIn("s3cr3t", r.stdout + r.stderr)
        self.env["ROUTINE_WEBHOOK_SECRET_DEF"] = "other"
        r = self.run_cli("direct", "write-secret", str(GROUP))
        self.assertNotEqual(r.returncode, 0); self.assertIn("ROUTINE_WEBHOOK_SECRET_ABC, ROUTINE_WEBHOOK_SECRET_DEF", r.stderr)
        self.assertNotIn("other", r.stderr)
        r = self.run_cli("direct", "set", str(GROUP), "https://h/x", "Helper", "--notify", f"{GROUP}:77", "--old-name", "Old Bot")
        self.assertEqual(r.stdout, "ok\n", r.stderr); self.assertNotIn("https://h/x", r.stdout + r.stderr)
        self.assertEqual(json.load(open(f"{self.dir}/direct_routes.json")), {str(GROUP): "https://h/x"})
        self.assertEqual(json.load(open(f"{self.dir}/direct_names.json")), {str(GROUP): "Helper"})
        self.assertEqual(open(f"{self.dir}/direct/{GROUP}.secret").read().strip(), "s3cr3t")
        rm = self.tg.find("sendRichMessage")[-1]
        self.assertEqual(rm["message_thread_id"], "77")
        self.assertIn("✅ Direct connection ready", json.loads(rm["rich_message"])["markdown"])
        self.assertIn('"Old Bot"', json.loads(rm["rich_message"])["markdown"])
        self.assertNotEqual(self.run_cli("direct", "set", str(GROUP), "ftp://h/x", "Helper").returncode, 0)
        self.run_cli("direct", "drop", str(GROUP))
        self.assertEqual(json.load(open(f"{self.dir}/direct_routes.json")), {})

    def test_cli_forget_and_approval_notice(self):
        self.env["ROUTINE_WEBHOOK_SECRET_ABC"] = "s3cr3t"
        self.run_cli("route", "set", str(GROUP), "bot-1", "Helper"); self.run_cli("direct", "write-secret", str(GROUP))
        self.run_cli("direct", "set", str(GROUP), "https://h/x", "Helper")
        self.assertEqual(self.run_cli("forget", str(GROUP)).stdout, f"forgot {GROUP} (1 route(s))\n")
        for f in ("routes.json", "direct_routes.json", "direct_names.json"):
            self.assertEqual(json.load(open(f"{self.dir}/{f}")), {}, f)
        self.assertFalse(os.path.exists(f"{self.dir}/direct/{GROUP}.secret"))
        r = self.run_cli("notice", "approval", str(GROUP), "Helper", "Team", "Switchboard")
        self.assertEqual(r.stdout, "sent\n", r.stderr)
        text = json.loads(self.tg.find("sendRichMessage")[-1]["rich_message"])["markdown"]
        self.assertIn("Yes, answer my Team Telegram chat when Switchboard sends you events.", text)
        self.assertIn('"Telegram: Team"', text)


if __name__ == "__main__":
    unittest.main()
