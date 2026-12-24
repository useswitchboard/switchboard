"""tests/lost_code.py on a tiny made-up server: which lost statements no test notices, and that nothing the tests started is left."""
import json, os, shutil, tempfile, unittest

import lost_code
from inside import wait_for

SERVER = '''"""A made-up server."""
kept, told = {}, []


def save(k, v):
    kept[k] = v
    told.append(k); told.append(k)
    log("saved", k)


def forget(k):
    del kept[k]; told.clear()


def log(*a): print(*a)
'''
TEST = '''import subprocess, sys, unittest
from server import app


class Test(unittest.TestCase):
    def test_save(self):
        left = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        with open(%r, "a") as f: f.write(f"{left.pid}\\n")
        app.save("a", 1); self.assertEqual(app.kept, {"a": 1}); self.assertIn("a", app.told)
'''


class TestLostCode(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.root); self.left = os.path.join(self.root, "left")
        lost_code.write(self.root, {"server/app.py": SERVER.encode(), "tests/test_app.py": (TEST % self.left).encode(), lost_code.RECORD: json.dumps({
            "server/app.py": {"forget: told.clear()": "harmless: made up"}, "server/old.py": {"save: told.append(k) #2": "harmless: made up"}}).encode()})

    def check(self, *wanted, **how):
        lost, gone, moved = lost_code.check(self.root, wanted, 2, os.path.join(self.root, "kept"), lambda x: None, **how)
        return [(s.line, s.text, n) for s, n in lost], gone, moved

    def test_what_no_test_notices(self):
        """One of two that do the same, and one that no test runs. Not what's in the record, nor what's only logged."""
        every, second = (("server/app.py", 1, 99), ("server/old.py", 1, 99)), "save: told.append(k) #2"
        found = [(7, "save: told.append(k)", 1), (7, second, 1), (12, "forget: del kept[k]", 0)], [("server/old.py", second)], {second}
        self.assertEqual(self.check(*every), found)
        with open(self.left) as f: pids = f.read().split()
        self.assertEqual(len(pids), 5)   # as it is, twice without what's noticed, once without each of the others that it runs
        self.assertEqual(self.check(*every), found)   # from what it kept: nothing runs again
        with open(self.left) as f: self.assertEqual(f.read().split(), pids)
        for pid in pids: wait_for(lambda: self.ended(int(pid)), "what the test started to end")
        self.assertEqual(self.check(("server/app.py", 12, 12))[0], found[0][2:])

    def test_the_hosted_folders_tests_count_too(self):
        lost_code.write(self.root, {"tests/hosted/test_more.py": b"""import unittest
from server import app


class Test(unittest.TestCase):
    def test_forget(self): app.kept["a"] = 1; app.forget("a"); self.assertEqual(app.kept, {})
"""})
        self.assertEqual(self.check(("server/app.py", 12, 12))[0], [])
        self.assertEqual(self.check(("server/app.py", 12, 12), public=True)[0], [(12, "forget: del kept[k]", 0)])   # but not without that folder

    @staticmethod
    def ended(pid):
        try: os.kill(pid, 0)
        except ProcessLookupError: return True


if __name__ == "__main__": unittest.main()
