"""Muse's run scripts against a fake Telegram API: the poller writing the spool (platforms/muse/run/poller.py), the CLI
the Muse hook workers run (take, send), the hook detector (run/hook.sh), and the token coming from a Muse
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
            if line in ("NOTHING", "POLLER DOWN"): items.append((line, None)); continue
            kind, _, rest = line.partition(" ")
            self.assertIn(kind, ("CHAT", "HISTORY", "EVENT"), line)
            items.append((kind, json.loads(rest)))
        return items

    def take(self, lane="switchboard-1"):
        r = self.cli("take", lane)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [(k, v) for k, v in self.data(r.stdout) if k != "POLLER DOWN"]

    def msg(self, uid, chat, text, **extra):
        return {"update_id": uid, "message": dict({"message_id": uid, "chat": chat, "from": ANN, "text": text}, **extra)}

    # ------------------------------------------------------------ the poller, the lanes and the history

    def test_each_chat_keeps_a_lane_and_its_history(self):
        self.start_poller()
        self.tg.push(self.msg(1, DM, "hello"))
        self.assertEqual(self.wait_queue("switchboard-1", 1)[0]["event"]["text"], "hello")
        self.tg.push(self.msg(2, G, "@testbot hi"))
        self.assertEqual(self.wait_queue("switchboard-2", 1)[0]["event"]["chat_id"], GROUP)   # the lane with fewest chats
        self.assertFalse(self.tg.find("sendMessage"))   # no "setting up a chat": nothing to set up
        items = self.take("switchboard-2")
        self.assertEqual([k for k, _ in items], ["CHAT", "EVENT"])
        self.assertEqual(items[0][1], {"chat": str(GROUP), "name": "Team"})
        self.assertEqual(self.take("switchboard-2"), [("NOTHING", None)])
        r = self.cli("send", str(GROUP), stdin="Hi Ann!")
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("sent", r.stdout)
        self.tg.push(self.msg(3, G, "@testbot and again"))
        self.wait_queue("switchboard-2", 1)
        items = self.take("switchboard-2")
        self.assertEqual([k for k, _ in items], ["CHAT", "HISTORY", "EVENT"])
        self.assertEqual([(m["from"], m["text"]) for m in items[1][1]["messages"]],
                         [("Ann @ann", "@testbot hi"), ("you", "Hi Ann!")])
        self.assertEqual(items[2][1]["text"], "@testbot and again")
        self.assertEqual(json.load(open(os.path.join(self.dir, "muse", "lanes.json"))), {str(OWNER): "switchboard-1", str(GROUP): "switchboard-2"})

    def test_a_burst_comes_in_one_take_and_typing_stops_when_the_worker_is_done(self):
        self.start_poller()
        for i in (1, 2, 3): self.tg.push(self.msg(i, G, f"@testbot q{i}"))
        lane = "switchboard-1"
        self.wait_queue(lane, 3)
        typing = os.path.join(self.dir, "typing", str(GROUP))
        self.assertTrue(os.path.exists(typing))
        self.assertEqual([v["text"] for k, v in self.take(lane) if k == "EVENT"], ["@testbot q1", "@testbot q2", "@testbot q3"])
        self.assertTrue(self.hook(lane).startswith("SILENT worker busy") or not self.queue(lane))
        self.cli("send", str(GROUP), stdin="All three at once")   # one reply for three questions
        self.assertTrue(os.path.exists(typing))                   # (one of three answered)
        self.assertEqual(self.take(lane), [("NOTHING", None)])
        self.assertFalse(os.path.exists(typing))                  # the worker is done: no endless "typing…"

    def test_edits_new_stop_status_and_removal(self):
        self.start_poller()
        self.tg.push(self.msg(1, G, "@testbot hi"))
        self.wait_queue("switchboard-1", 1); self.take()
        self.tg.push({"update_id": 2, "edited_message": {"message_id": 1, "chat": G, "from": ANN, "text": "@testbot hi there"}})
        self.assertTrue(self.wait_queue("switchboard-1", 1)[0]["event"].get("edited"))
        self.tg.push(self.msg(3, G, "/stop@testbot"))
        end = time.time() + 20
        while self.queue("switchboard-1") and time.time() < end: time.sleep(0.1)
        self.assertEqual(self.queue("switchboard-1"), [])   # /stop drops what was waiting
        stopped = os.path.join(self.dir, "stopped", str(GROUP))
        self.assertTrue(os.path.exists(stopped))
        self.tg.push(self.msg(31, G, "/groupdesc@testbot"))   # a new request: its result must not be dropped as late
        self.assertEqual(self.wait_queue("switchboard-1", 1)[0]["event"]["command"], "groupdesc")
        self.assertFalse(os.path.exists(stopped))
        self.take()
        self.assertIn('"text": "/groupdesc"', open(os.path.join(self.dir, "muse", "history", "n1009.jsonl")).read())
        self.tg.push(self.msg(4, G, "/status@testbot"))
        said = lambda: any("My Muse answers this chat" in json.dumps(c, ensure_ascii=False) for c in self.tg.find("sendRichMessage") + self.tg.find("sendMessage"))
        end = time.time() + 20
        while not said() and time.time() < end: time.sleep(0.1)
        self.assertTrue(said())
        self.assertFalse(any("Checking sessions" in json.dumps(c, ensure_ascii=False) for c in self.tg.find("sendMessage") + self.tg.find("sendRichMessage")))
        hist = os.path.join(self.dir, "muse", "history", "n1009.jsonl")
        self.assertTrue(os.path.exists(hist))
        self.tg.push(self.msg(5, G, "/new@testbot"))
        end = time.time() + 20
        while os.path.exists(hist) and time.time() < end: time.sleep(0.1)
        self.assertFalse(os.path.exists(hist))   # /new: the next worker starts without the old conversation
        self.tg.push(self.msg(6, G, "@testbot fresh"))
        self.wait_queue("switchboard-1", 1)
        self.assertEqual([k for k, _ in self.take()], ["CHAT", "EVENT"])
        self.tg.push({"update_id": 7, "my_chat_member": {"chat": G, "from": ANN, "date": 0,
                                                         "old_chat_member": {"user": {"id": 999}, "status": "member"},
                                                         "new_chat_member": {"user": {"id": 999}, "status": "left"}}})
        end = time.time() + 20
        while str(GROUP) in json.load(open(os.path.join(self.dir, "muse", "lanes.json"))) and time.time() < end: time.sleep(0.1)
        self.assertNotIn(str(GROUP), json.load(open(os.path.join(self.dir, "muse", "lanes.json"))))
        self.assertFalse(os.path.exists(hist))

    def test_a_new_bot_behind_old_state_gets_the_muse_name(self):
        a = json.load(open(f"{self.dir}/access.json"))
        self.start_poller(); self.tg.wait_for("getMe"); time.sleep(0.5)
        self.assertEqual(self.tg.find("setMyName"), [])   # the same bot (its id just recorded): no rename
        self.assertEqual(json.load(open(f"{self.dir}/access.json"))["bot_id"], 999)
        self.p.kill(); self.p.wait(); self.p = None
        json.dump(dict(a, bot_id=12345), open(f"{self.dir}/access.json", "w"))   # this state was another bot's
        self.start_poller()
        self.assertEqual(self.tg.wait_for("setMyName")[0]["name"], "Muse")
        end = time.time() + 20   # the poller saves access.json after setMyName (and the avatar) returns
        while not json.load(open(f"{self.dir}/access.json")).get("identity_set") and time.time() < end: time.sleep(0.1)
        acc = json.load(open(f"{self.dir}/access.json"))
        self.assertEqual((acc["bot_id"], acc["owner"], acc["identity_set"]), (999, str(OWNER), True))
        # The Muse's own name, when setup saved it: the owner called this one Mica.
        open(f"{self.dir}/name.txt", "w").write("Mica\n")
        r = self.cli("identity")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.tg.find("setMyName")[-1]["name"], "Mica")

    def test_hooks_are_written_for_every_lane(self):
        r = subprocess.run([os.path.join(os.path.dirname(CLI), "sb"), "hooks"], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(all(l.startswith("HOOK ") for l in lines))
        hooks = [json.loads(l[5:]) for l in lines]
        self.assertEqual([h["hook"] for h in hooks], ["switchboard-1", "switchboard-2", "switchboard-3"])
        self.assertTrue(all(os.path.isfile(h["script_path"]) and h["script_path"].startswith(self.home) for h in hooks))

    def test_poller_down_is_reported_on_the_first_lane_only(self):
        self.assertEqual(self.data(self.cli("take", "switchboard-1").stdout), [("POLLER DOWN", None)])
        self.assertEqual(self.data(self.cli("take", "switchboard-2").stdout), [("NOTHING", None)])
        self.assertTrue(self.cli("health").stdout.startswith("down"))
        self.assertNotEqual(self.cli("take", "sb-n1009").returncode, 0)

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

    def hook(self, queue="switchboard-1", dry="0"):
        runtime = os.path.join(self.home, "runtime.sh")
        open(runtime, "w").write('wake() { echo "WAKE $1 $2"; }\nsilent() { echo "SILENT $1 $2"; }\nlog() { :; }\n')
        script = f'set -euo pipefail\nsource {runtime}\nSB_QUEUE={queue}\nSB_FIRST=switchboard-1\nSB_STATE={self.dir}\nsource {HOOK}\n'
        r = subprocess.run(["bash", "-c", script], env=dict(self.env, HATCH_HOOK_DRY_RUN=dry), capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_hook_wakes_once_per_new_event_and_not_while_a_worker_is_busy(self):
        self.assertTrue(self.hook().startswith("SILENT"))
        q = os.path.join(self.dir, "muse", "q", "switchboard-1"); os.makedirs(q)
        open(os.path.join(q, "100.json"), "w").write("{}")
        self.assertEqual(self.hook(dry="1"), 'WAKE telegram {"lane":"switchboard-1","waiting":1}')
        self.assertTrue(self.hook().startswith("WAKE telegram"))     # a dry run didn't use up the wake
        self.assertTrue(self.hook().startswith("SILENT"))            # already woken for it
        busy = os.path.join(self.dir, "muse", "busy", "switchboard-1"); os.makedirs(os.path.dirname(busy)); open(busy, "w").close()
        open(os.path.join(q, "200.json"), "w").write("{}")
        self.assertTrue(self.hook().startswith("SILENT worker busy"))   # the running worker takes it itself
        old = time.time() - 600; os.utime(busy, (old, old))
        self.assertEqual(self.hook(), 'WAKE telegram {"lane":"switchboard-1","waiting":2}')   # that worker died

    @unittest.skipUnless(shutil.which("flock"), "needs flock(1)")
    def test_hook_reports_a_down_poller_only_when_switchboard_is_on(self):
        self.assertTrue(self.hook().startswith("SILENT"))
        os.makedirs(os.path.join(self.dir, "muse"), exist_ok=True); open(os.path.join(self.dir, "muse", "enabled"), "w").close()
        self.assertTrue(self.hook().startswith("WAKE poller down"))
        self.assertTrue(self.hook().startswith("SILENT"))                 # at most every 5 minutes
        self.assertTrue(self.hook("switchboard-2").startswith("SILENT"))  # only the first lane restarts it


if __name__ == "__main__":
    unittest.main()
