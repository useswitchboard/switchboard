"""Muse's run scripts against a fake Telegram API: the poller writing the spool (platforms/muse/run/poller.py), the CLI
the Muse agents run (take, route set, send), the hook detector (run/hook.sh), and the token coming from a Muse
connection surrogate instead of the environment. Never uses a real token.
"""
import json, os, shutil, subprocess, sys, tempfile, time, unittest

from fake_telegram import FAKE_TOKEN, ROOT, FakeTelegram, clean_env

RUN = os.path.join(ROOT, "platforms", "muse", "run")
POLLER, CLI, HOOK = (os.path.join(RUN, n) for n in ("poller.py", "cli.py", "hook.sh"))
OWNER, GROUP = 111, -1009
G = {"id": GROUP, "type": "supergroup", "title": "Team"}
ANN = {"id": OWNER, "first_name": "Ann", "username": "ann"}
DM = {"id": OWNER, "type": "private"}

# A stand-in for Muse's /opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py: it hands out the fake
# token as the "surrogate", so the fake API accepts it, and records the call.
FAKE_HELPER = '''
import os
def url_with_surrogate_path_segment(url_template, credential_name, *, entry_name="access_token", allowed_hosts):
    open(os.environ["HELPER_LOG"], "a").write(credential_name + " " + ",".join(allowed_hosts) + "\\n")
    if credential_name != "custom.telegram-bot": raise RuntimeError("missing access_token surrogate")
    import urllib.parse
    return url_template.replace("{}", urllib.parse.quote(%r, safe=""), 1)   # quoted, like Muse's helper
''' % FAKE_TOKEN


class TestMuseRun(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTelegram(); self.dir = tempfile.mkdtemp(); self.home = tempfile.mkdtemp()
        json.dump({"dmPolicy": "allowlist", "allowFrom": [str(OWNER)], "owner": str(OWNER), "pending": {}, "identity_set": True},
                  open(f"{self.dir}/access.json", "w"))
        self.env = clean_env(TELEGRAM_API_BASE=self.tg.base, TELEGRAM_BOT_USERNAME="testbot", RELAY_STATE_DIR=self.dir,
                             RELAY_MUSE_HOOKS=os.path.join(self.home, "hooks", "scripts"), HOME=self.home)
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.kill(); self.p.wait()
        self.tg.shutdown(); shutil.rmtree(self.dir, ignore_errors=True); shutil.rmtree(self.home, ignore_errors=True)

    def cli(self, *args, stdin="", **env):
        return subprocess.run([sys.executable, "-I", CLI, *args], input=stdin, env=dict(self.env, **env), capture_output=True, text=True, timeout=30)

    def start_poller(self, **env):
        self.p = subprocess.Popen([sys.executable, "-I", POLLER], env=dict(self.env, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def queue(self, name):
        d = os.path.join(self.dir, "muse", "q", name)
        return [json.load(open(os.path.join(d, n))) for n in sorted(os.listdir(d)) if n.endswith(".json")] if os.path.isdir(d) else []

    def wait_queue(self, name, n, timeout=20):
        end = time.time() + timeout
        while len(self.queue(name)) < n and time.time() < end: time.sleep(0.1)
        return self.queue(name)

    def data(self, out):
        """take's output as [(kind, value)]: every line is a keyword and one JSON value, no prose."""
        items = []
        for line in out.strip().splitlines():
            kind, _, rest = line.partition(" ")
            self.assertIn(kind, ("EVENT", "HANDOFF", "NEW", "FORGET", "STOP", "START_OVER", "WAITING"), line)
            items.append((kind, json.loads(rest)))
        return items

    def msg(self, uid, chat, text, **extra):
        return {"update_id": uid, "message": dict({"message_id": uid, "chat": chat, "from": ANN, "text": text}, **extra)}

    # ------------------------------------------------------------ the poller and the spool

    def test_owner_dm_goes_to_the_main_queue(self):
        self.start_poller()
        self.tg.push(self.msg(1, DM, "hello"))
        rec = self.wait_queue("switchboard", 1)[0]
        self.assertEqual(rec["route"], {"kind": "owner_dm"})
        self.assertEqual((rec["event"]["chat_id"], rec["event"]["text"]), (OWNER, "hello"))

    def test_new_group_is_a_handoff_then_its_own_queue(self):
        self.start_poller()
        self.tg.push(self.msg(1, G, "@testbot hi"))
        rec = self.wait_queue("switchboard", 1)[0]
        self.assertEqual(rec["route"], {"kind": "handoff", "key": str(GROUP), "name": "Telegram: Team", "hook": "sb-n1009", "notify": str(GROUP)})
        self.assertTrue(any("Setting up a chat" in c.get("text", "") for c in self.tg.wait_for("sendMessage")), self.tg.find("sendMessage"))
        # The main chat sees the HANDOFF once; the event stays queued until route set moves it.
        # take prints data only (Muse stops before acting on an exec result that reads like instructions).
        self.assertEqual(self.data(self.cli("take", "switchboard").stdout), [("HANDOFF", {"chat": str(GROUP), "name": "Telegram: Team"})])
        self.assertEqual(self.data(self.cli("take", "switchboard").stdout), [("WAITING", {"chat": str(GROUP)})])
        r = self.cli("route", "set", str(GROUP), "chat-uuid-1", "Telegram: Team")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual({k: out[k] for k in ("chat", "side_chat", "hook", "previous")},
                         {"chat": str(GROUP), "side_chat": "chat-uuid-1", "hook": "sb-n1009", "previous": None})
        self.assertTrue(os.path.isfile(out["script_path"]) and out["script_path"].startswith(self.home))
        self.assertTrue(self.hook("sb-n1009").startswith("SILENT"))    # the briefing takes the moved event, not the hook
        self.assertEqual(self.queue("switchboard"), [])
        items = self.data(self.cli("take", "sb-n1009").stdout)
        self.assertEqual([(k, v["chat_id"], v["text"]) for k, v in items], [("EVENT", GROUP, "@testbot hi")])
        self.assertEqual(self.cli("take", "sb-n1009").stdout.strip(), "NOTHING")
        # The next message goes straight to the side chat's queue.
        self.tg.push(self.msg(2, G, "@testbot again"))
        self.assertEqual(self.wait_queue("sb-n1009", 1)[0]["route"], {"kind": "chat", "key": str(GROUP)})

    def test_new_status_and_removal_of_a_routed_chat(self):
        self.cli("route", "set", str(GROUP), "chat-uuid-1", "Telegram: Team")
        self.start_poller()
        self.tg.push(self.msg(1, G, "/status@testbot"))
        self.assertTrue(any("Telegram: Team" in c.get("text", "") or "Telegram: Team" in c.get("rich_message", "")
                            for c in self.tg.wait_for("sendRichMessage") + self.tg.find("sendMessage")))
        self.tg.push(self.msg(2, G, "/new@testbot"))
        rec = self.wait_queue("switchboard", 1)[0]
        self.assertFalse(any("Checking sessions" in json.dumps(c, ensure_ascii=False)
                             for c in self.tg.find("sendMessage") + self.tg.find("sendRichMessage")))   # the status alone

        self.assertEqual(rec["route"]["kind"], "new"); self.assertEqual(rec["route"]["old_chat"], "chat-uuid-1")
        self.assertEqual(self.data(self.cli("take", "switchboard").stdout), [("NEW", {"chat": str(GROUP), "name": "Telegram: Team"})])
        # Until the new side chat exists, the chat's messages are held: the old side chat must not answer them.
        self.tg.push(self.msg(3, G, "@testbot what did I ask before?"))
        self.assertEqual(len(self.wait_queue("hold-n1009", 1)), 1); self.assertEqual(self.queue("sb-n1009"), [])
        self.tg.push(self.msg(4, G, "/new@testbot"))   # a second /new meanwhile changes nothing
        end = time.time() + 20
        while sum("fresh session" in json.dumps(c, ensure_ascii=False) for c in self.tg.find("sendMessage") + self.tg.find("sendRichMessage")) < 2 and time.time() < end:
            time.sleep(0.1)
        time.sleep(0.3)
        r = self.cli("route", "set", str(GROUP), "chat-uuid-2", "Telegram: Team")
        self.assertEqual(json.loads(r.stdout)["previous"], "chat-uuid-1")   # the main chat re-points the hook, archives it
        self.assertEqual([q["event"]["text"] for q in self.queue("sb-n1009")], ["@testbot what did I ask before?"])
        self.assertEqual(self.queue("hold-n1009"), []); self.assertEqual(self.queue("switchboard"), [])
        self.assertTrue(self.hook("sb-n1009").startswith("SILENT"))   # the new side chat's briefing takes it
        self.cli("take", "sb-n1009")
        self.tg.push({"update_id": 3, "my_chat_member": {"chat": G, "from": ANN, "date": 0,
                                                         "old_chat_member": {"user": {"id": 999}, "status": "member"},
                                                         "new_chat_member": {"user": {"id": 999}, "status": "left"}}})
        rec = self.wait_queue("switchboard", 1)[0]
        self.assertEqual((rec["route"]["kind"], rec["route"]["old_chat"], rec["route"]["hook"]), ("forget", "chat-uuid-2", "sb-n1009"))
        self.assertEqual(self.data(self.cli("take", "switchboard").stdout),
                         [("FORGET", {"chat": str(GROUP), "hook": "sb-n1009", "side_chat": "chat-uuid-2"})])

    def test_main_chat_output_is_data(self):
        r = subprocess.run([os.path.join(os.path.dirname(CLI), "sb"), "hook-main"], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["hook"], "switchboard"); self.assertTrue(os.path.isfile(out["script_path"]))
        self.start_poller()
        self.tg.push(self.msg(1, DM, "hello"))
        self.wait_queue("switchboard", 1)
        self.tg.push(self.msg(2, DM, "/stop"))
        self.tg.push(self.msg(3, DM, "/new"))
        self.wait_queue("switchboard", 3)
        items = self.data(self.cli("take", "switchboard").stdout)
        self.assertEqual([k for k, _ in items], ["EVENT", "STOP", "START_OVER"])
        self.assertEqual(items[1][1], {"target": str(OWNER)})

    def test_poller_down_is_reported_to_the_main_chat(self):
        self.assertIn("POLLER DOWN", self.cli("take", "switchboard").stdout)
        self.assertTrue(self.cli("health").stdout.startswith("down"))

    # ------------------------------------------------------------ the token from a Muse connection

    def test_token_from_a_muse_connection_surrogate(self):
        helpers = tempfile.mkdtemp(); log = os.path.join(helpers, "log")
        open(os.path.join(helpers, "dynamic_credentials.py"), "w").write(FAKE_HELPER)
        env = dict(self.env); env.pop("TELEGRAM_BOT_TOKEN")
        env.update(RELAY_CREDENTIAL_HELPERS=helpers, HELPER_LOG=log)
        r = subprocess.run([sys.executable, "-I", CLI, "send", str(OWNER)], input="hi", env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("sent", r.stdout)
        self.assertEqual(open(log).read().split(), ["custom.telegram-bot", "127.0.0.1"])
        # No connection saved yet: a clear error, and no call goes out.
        env["RELAY_TOKEN_CREDENTIAL"] = "custom.other"
        n = len(self.tg.calls)
        r = subprocess.run([sys.executable, "-I", CLI, "send", str(OWNER)], input="hi", env=env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0); self.assertIn("no bot token", r.stderr); self.assertNotIn(FAKE_TOKEN, r.stderr)
        self.assertEqual(len(self.tg.calls), n)
        shutil.rmtree(helpers, ignore_errors=True)

    def test_poller_without_a_token_exits_2(self):
        env = dict(self.env); env.pop("TELEGRAM_BOT_TOKEN"); env["RELAY_CREDENTIAL_HELPERS"] = "/nonexistent"
        r = subprocess.run([sys.executable, "-I", POLLER], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 2); self.assertIn("no bot token", r.stderr)

    # ------------------------------------------------------------ the hook detector

    def hook(self, queue="switchboard", dry="0"):
        runtime = os.path.join(self.home, "runtime.sh")
        open(runtime, "w").write('wake() { echo "WAKE $1 $2"; }\nsilent() { echo "SILENT $1 $2"; }\nlog() { :; }\n')
        script = f'set -euo pipefail\nsource {runtime}\nSB_QUEUE={queue}\nSB_STATE={self.dir}\nsource {HOOK}\n'
        r = subprocess.run(["bash", "-c", script], env=dict(self.env, HATCH_HOOK_DRY_RUN=dry), capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_hook_wakes_once_per_new_event(self):
        self.assertTrue(self.hook().startswith("SILENT"))
        q = os.path.join(self.dir, "muse", "q", "switchboard"); os.makedirs(q)
        open(os.path.join(q, "100.json"), "w").write("{}")
        self.assertEqual(self.hook(dry="1"), 'WAKE telegram {"queue":"switchboard","waiting":1}')
        self.assertTrue(self.hook().startswith("WAKE telegram"))     # a dry run didn't use up the wake
        self.assertTrue(self.hook().startswith("SILENT"))            # already woken for it
        open(os.path.join(q, "200.json"), "w").write("{}")
        self.assertEqual(self.hook(), 'WAKE telegram {"queue":"switchboard","waiting":2}')

    @unittest.skipUnless(shutil.which("flock"), "needs flock(1)")
    def test_hook_reports_a_down_poller_only_when_switchboard_is_on(self):
        self.assertTrue(self.hook().startswith("SILENT"))
        os.makedirs(os.path.join(self.dir, "muse"), exist_ok=True); open(os.path.join(self.dir, "muse", "enabled"), "w").close()
        self.assertTrue(self.hook().startswith("WAKE poller down"))
        self.assertTrue(self.hook().startswith("SILENT"))            # at most every 5 minutes
        self.assertTrue(self.hook("sb-n1009").startswith("SILENT"))  # side chats never restart it


if __name__ == "__main__":
    unittest.main()
