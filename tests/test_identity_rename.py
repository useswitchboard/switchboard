"""A rename Telegram turns down for now (429) is kept and set once its wait is over (relay/identity.py)."""
import io, json, os, sys, tempfile, time, unittest, urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("RELAY_STATE_DIR", tempfile.mkdtemp())
from relay import identity


def too_many(wait):
    return urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO(json.dumps({"parameters": {"retry_after": wait}}).encode()))


class TestRename(unittest.TestCase):
    def test_429_is_kept_and_retried_after_the_wait(self):
        calls, answers = [], [too_many(30), None]
        def call(method, **p):
            calls.append((method, p)); r = answers.pop(0)
            if r: raise r
        a = {}
        with mock.patch.object(identity, "call", call), mock.patch.object(identity, "save", lambda a: None):
            self.assertFalse(identity._set_name(a, "Arik"))
            self.assertEqual(a["name_pending"][0], "Arik"); self.assertNotIn("name_set", a)
            self.assertFalse(identity.retry_name(a)); self.assertEqual(len(calls), 1)   # still waiting: no call
            a["name_pending"][1] = time.time() - 1
            self.assertTrue(identity.retry_name(a))
        self.assertEqual((a.get("name_set"), a.get("name_pending")), ("Arik", None))
        self.assertEqual(calls[-1], ("setMyName", {"name": "Arik"}))

    def test_other_errors_go_up(self):
        def call(method, **p): raise urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b"{}"))
        with mock.patch.object(identity, "call", call):
            with self.assertRaises(urllib.error.HTTPError): identity._set_name({}, "Arik")


if __name__ == "__main__": unittest.main()
