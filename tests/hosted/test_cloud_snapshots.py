"""State snapshots in the database (server/hosted/persist.py): sealed with CLOUD_KEY_SECRET, older unsealed ones still read and
then sealed, a snapshot that doesn't open never overwritten, a restored file never written outside its dir, a deleted bot's
snapshot gone for good, and what changed saved by itself."""
import base64, json, os, re, shutil, sys, tempfile, types, unittest, zlib

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside  # noqa: E402
from inside import Clock, wait_for  # noqa: E402
from hosted_setups import FakeDB, load_app  # noqa: E402

SECRET, OTHER = "a-test-secret-of-32-characters!!", "another-secret-of-32-characters!"
NOTE = "my bank PIN is 4321"


def unsealed(files):
    return base64.b64encode(zlib.compress(json.dumps({k: base64.b64encode(v).decode() for k, v in files.items()}).encode())).decode()


class TestSnapshots(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ); self.tmp = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="postgresql://u:p@db.fake/db", CLOUD_KEY_SECRET=SECRET)
        self.P = load_app("cloud_app_snapshots").persist
        self.db = FakeDB(); self.P._sql = self.db.sql; self.P.log = lambda *a: None

    def tearDown(self):
        os.environ.clear(); os.environ.update(self.saved); shutil.rmtree(self.tmp, ignore_errors=True)

    def dir(self, name, files=None):
        d = os.path.join(self.tmp, name); os.makedirs(d, exist_ok=True)
        for rel, data in (files or {}).items():
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True); open(os.path.join(d, rel), "wb").write(data)
        return d

    def test_saved_sealed_and_restored(self):
        a = self.dir("a", {"access.json": b'{"owner": "42"}', "inbox.jsonl": NOTE.encode()})
        self.assertTrue(self.P.restore(a, "bot:1")); self.P.save("bot:1", force=True)
        row = self.db.rows["bot:1"]
        self.assertTrue(row.startswith("v1."))
        self.assertNotIn(b"4321", base64.urlsafe_b64decode(row[3:]))   # (it's compressed too: open it to be sure it's there)
        inside = json.loads(zlib.decompress(self.P.keybox.open_bytes(row, self.P.PURPOSE)))
        self.assertEqual(base64.b64decode(inside["inbox.jsonl"]).decode(), NOTE)
        self.assertIsNone(self.P.keybox.open_(row))   # a snapshot box isn't a WhatsApp key box
        b = self.dir("b"); self.assertTrue(self.P.restore(b, "bot:1"))
        self.assertEqual(open(os.path.join(b, "inbox.jsonl")).read(), NOTE)
        self.db.rows["bot:1"] = row[:-6] + ("AAAAAA" if row[-6:] != "AAAAAA" else "BBBBBB")   # altered in the database
        self.assertFalse(self.P.restore(self.dir("c"), "bot:1"))

    def test_another_secret_never_overwrites_it(self):
        self.assertTrue(self.P.restore(self.dir("a", {"access.json": b"{}"}), "bot:1")); self.P.save("bot:1", force=True)
        row = self.db.rows["bot:1"]
        os.environ["CLOUD_KEY_SECRET"] = OTHER
        d = self.dir("b")
        self.assertFalse(self.P.restore(d, "bot:1"))
        self.assertEqual(os.listdir(d), [])                           # nothing restored
        self.P.save_all(force=True); self.assertEqual(self.db.rows["bot:1"], row)   # and nothing saved over it

    def test_an_unsealed_snapshot_from_before_is_read_then_sealed(self):
        self.db.rows["bot:1"] = unsealed({"access.json": b'{"owner": "42"}'})
        d = self.dir("a"); self.assertTrue(self.P.restore(d, "bot:1"))
        self.assertEqual(json.load(open(os.path.join(d, "access.json"))), {"owner": "42"})
        self.assertEqual(os.stat(os.path.join(d, "access.json")).st_mode & 0o777, 0o600)   # ids and keys: only the server's to read
        self.P.save_all(); self.assertTrue(self.db.rows["bot:1"].startswith("v1."))   # at the next save, not in 10 min

    def test_restored_paths_stay_inside_the_dir(self):
        outside = os.path.join(self.tmp, "escaped.txt")
        self.db.rows["bot:1"] = unsealed({"../escaped.txt": b"x", "a/../../escaped.txt": b"x", outside: b"x",
                                          "routes.json": b"{}", "direct/1.secret": b"k"})
        d = self.dir("a"); os.symlink(self.tmp, os.path.join(d, "link"))
        self.db.rows["bot:2"] = unsealed({"link/escaped.txt": b"x"})
        self.assertTrue(self.P.restore(d, "bot:1")); self.assertTrue(self.P.restore(d, "bot:2"))
        self.assertFalse(os.path.exists(outside))
        self.assertTrue(os.path.exists(os.path.join(d, "routes.json"))); self.assertTrue(os.path.exists(os.path.join(d, "direct/1.secret")))

    def test_only_a_changed_dir_is_sealed_and_saved(self):
        dirs = [self.dir(f"d{i}", {"access.json": b"{}"}) for i in range(5)]
        for i, d in enumerate(dirs): self.assertTrue(self.P.restore(d, f"bot:{i}"))
        self.assertEqual(self.P.save_all(force=True), 5)
        sealed, seal = [], self.P.keybox.seal_bytes
        self.P.keybox.seal_bytes = lambda *a, **k: sealed.append(1) or seal(*a, **k)
        try:
            self.db.writes.clear()
            self.assertEqual((self.P.save_all(force=True), sealed, self.db.writes), (0, [], []))   # nothing changed
            open(os.path.join(dirs[3], "access.json"), "w").write('{"owner": "42"}')
            self.assertEqual((self.P.save_all(force=True), sealed, self.db.writes), (1, [1], ["bot:3"]))
        finally: self.P.keybox.seal_bytes = seal

    def test_a_restored_dir_is_saved_again_only_once_it_changes(self):
        self.P.restore(self.dir("a", {"access.json": b"{}"}), "bot:1"); self.P.save("bot:1", force=True); self.db.writes.clear()
        b = os.path.join(self.tmp, "b"); self.assertTrue(self.P.restore(b, "bot:1"))   # the next server's: no such dir yet
        self.P.save_all(force=True); self.assertEqual(self.db.writes, [])
        new = os.path.join(self.tmp, "new"); self.assertTrue(self.P.restore(new, "bot:2")); self.assertTrue(os.path.isdir(new))   # nothing saved: a dir to start in

    def test_what_only_matters_right_now_isnt_saved(self):
        """Who is typing, a Thinking… placeholder, files people sent: gone after a restart, and never in the database."""
        d = self.dir("a", {"access.json": b"{}", "typing/42": b"1", "thinking/42": b"1", "media/photo.jpg": b"x", "history/42.jsonl": b"{}", "routes.json.tmp": b"{}"})
        self.P.restore(d, "bot:1"); self.P.save("bot:1", force=True)
        self.assertEqual(set(self.db.files("bot:1", self.P)), {"access.json", "history/42.jsonl"})

    def test_a_deleted_bots_snapshot_is_gone_and_stays_gone(self):
        for k in ("bot:1", "bot:2"): self.P.restore(self.dir(k[4:], {"inbox.jsonl": NOTE.encode()}), k)
        self.P.save_all(force=True); self.P.forget("bot:1")
        self.assertEqual(set(self.db.rows), {"bot:2"})
        self.dir("1", {"inbox.jsonl": b"written while it stopped"}); self.P.save_all(force=True); self.P.save_now("bot:1")
        self.assertEqual(set(self.db.rows), {"bot:2"})

    def test_a_new_database_gets_its_table_whatever_is_asked_first(self):
        for ask in (lambda P: P.keys("bot:"), lambda P: P.restore(self.dir("a"), "bot:1"), lambda P: P.forget("bot:1")):
            P, db = load_app("cloud_app_new_database").persist, FakeDB(); P._sql = db.sql; P.log = lambda *a: None
            ask(P); self.assertTrue(db.table)

    def test_what_changed_is_saved_by_itself(self):
        """Without a tool that saves at once, a deploy or a signal: a change is saved within half a minute."""
        self.P.restore(self.dir("a", {"access.json": b"{}"}), "bot:1")
        clock = Clock(self.P, by_hand=30); self.P.signal = types.SimpleNamespace(signal=lambda *a: None, SIGTERM=15)
        self.P.start(); self.assertEqual(self.db.rows, {})
        clock.turn(); wait_for(lambda: "bot:1" in self.db.rows, "the save")

    def test_the_service_snapshot_key_stays_cloud(self):
        """Postgres holds the sign-ins and the bot list under the key "cloud" (each bot's under "bot:<id>"): renaming it
        would boot without them. (test_codified.py: the web server's part.)"""
        with open(os.path.join(inside.ROOT, "server", "hosted", "start.py"), encoding="utf-8") as f:
            keys = re.findall(r'(?:persist|saving)\.(?:save|save_now|restore)\((?:[^,()]+,\s*)?(f?"[^"]*")', f.read())
        self.assertIn('"cloud"', keys)
        self.assertEqual([k for k in keys if k != '"cloud"' and not k.startswith('f"bot:')], [])

    def test_without_a_secret_snapshots_stay_unsealed(self):
        del os.environ["CLOUD_KEY_SECRET"]
        self.assertTrue(self.P.restore(self.dir("a", {"access.json": b"{}"}), "bot:1")); self.P.save("bot:1", force=True)
        self.assertEqual(self.db.files("bot:1"), {"access.json": base64.b64encode(b"{}").decode()})


if __name__ == "__main__":
    unittest.main()
