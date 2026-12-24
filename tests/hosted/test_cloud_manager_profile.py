"""The manager bot sets its own profile at start (server/hosted/account/oauth.py OAuth._profile): description, short description,
/start in its menu and no groups. Sent once, then only when Telegram has something else."""
import json, os, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests")); sys.path.insert(0, ROOT)
import inside   # noqa: E402
from inside import FakeTG   # noqa: E402
from signin import MGR   # noqa: E402
from server.hosted.account import oauth   # noqa: E402

MGR_ID = MGR.split(":")[0]


class TestManagerProfile(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTG(); self.saved = dict(os.environ)
        os.environ["TELEGRAM_API_BASE"] = f"http://127.0.0.1:{self.tg.server_address[1]}"

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved); self.tg.shutdown()

    def start(self):
        a = oauth.OAuth(tempfile.mkdtemp(), "https://cloud.example", dict, lambda *x: None, manager_token=MGR)
        a.start()
        end = time.time() + 10
        while time.time() < end and not self.tg.by(MGR_ID, "setMySettings"): time.sleep(0.05)
        time.sleep(0.2)
        return a

    def test_sets_profile_commands_and_no_groups(self):
        self.start()
        self.assertEqual(self.tg.by(MGR_ID, "setMyDescription")[-1]["description"], oauth.MANAGER_DESCRIPTION)
        self.assertEqual(self.tg.by(MGR_ID, "setMyShortDescription")[-1]["short_description"], oauth.MANAGER_SHORT)
        self.assertEqual(json.loads(self.tg.by(MGR_ID, "setMyCommands")[-1]["commands"]), oauth.MANAGER_COMMANDS)
        self.assertEqual(self.tg.by(MGR_ID, "setMySettings")[-1]["can_join_groups"], "false")
        self.assertLessEqual(len(oauth.MANAGER_DESCRIPTION), 512); self.assertLessEqual(len(oauth.MANAGER_SHORT), 120)

    def test_nothing_sent_when_already_set(self):
        real = inside.FakeH.do_POST
        def same(h):   # Telegram already has our profile, and the bot already can't join groups
            tok, method = h.path.split("/")[1:3]
            res = {"getMyDescription": {"description": oauth.MANAGER_DESCRIPTION},
                   "getMyShortDescription": {"short_description": oauth.MANAGER_SHORT},
                   "getMyCommands": oauth.MANAGER_COMMANDS,
                   "getMe": {"id": int(MGR_ID), "is_bot": True, "username": "mgr", "can_join_groups": False}}.get(method)
            if res is None: return real(h)
            h.rfile.read(int(h.headers.get("Content-Length", 0)))
            with h.server.lock: h.server.calls.append((tok[3:].split(":")[0], method, {}))
            out = json.dumps({"ok": True, "result": res}).encode()
            h.send_response(200); h.send_header("Content-Length", str(len(out))); h.end_headers(); h.wfile.write(out)
        inside.FakeH.do_POST = same
        try:
            self.start()
            end = time.time() + 10
            while time.time() < end and not self.tg.by(MGR_ID, "getMyCommands"): time.sleep(0.05)
            time.sleep(0.3)
        finally: inside.FakeH.do_POST = real
        for m in ("setMyDescription", "setMyShortDescription", "setMyCommands", "setMySettings"):
            self.assertEqual(self.tg.by(MGR_ID, m), [], m)


if __name__ == "__main__": unittest.main()
