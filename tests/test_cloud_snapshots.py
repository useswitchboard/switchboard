"""State snapshots in the database (server/storage/persist.py): sealed with CLOUD_KEY_SECRET, older unsealed ones still read and
then sealed, a snapshot that doesn't open never overwritten, and a restored file never written outside its dir."""
import base64, json, os, shutil, sys, tempfile, unittest, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_cloud_durable import FakeDB  # noqa: E402
from test_cloud import load_app  # noqa: E402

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

    def test_without_a_secret_snapshots_stay_unsealed(self):
        del os.environ["CLOUD_KEY_SECRET"]
        self.assertTrue(self.P.restore(self.dir("a", {"access.json": b"{}"}), "bot:1")); self.P.save("bot:1", force=True)
        self.assertEqual(self.db.files("bot:1"), {"access.json": base64.b64encode(b"{}").decode()})


if __name__ == "__main__":
    unittest.main()
