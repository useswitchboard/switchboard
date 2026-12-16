"""The typing indicator must not outlive the reply: a typing tick while the reply goes out would show
"typing" under the reply for ~5 s (Telegram keeps a chat action alive that long)."""
import itertools, os, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cloud.bot import load_relay  # noqa: E402  (a private copy of relay/, so this test's settings stay its own)


_ids = itertools.count(7771)


def _relay():
    bid = str(next(_ids))   # a fresh relay copy per test: copies are cached by bot id
    R, _ = load_relay(bid, f"{bid}:fake", tempfile.mkdtemp())
    T = R.messenger; calls = []
    def call(method, **p):
        calls.append(method)
        if method in ("sendRichMessage", "sendMessage"):
            T.activity_tick("42")   # the typing loop fires while the reply is going out
            return {"ok": True, "result": {"message_id": len(calls)}}
        return {"ok": True, "result": True}
    T.call = call
    return T, calls


class TestTypingSync(unittest.TestCase):   # a TestCase, so `unittest discover` (CI) runs it
    def test_no_typing_after_the_reply(self):
        T, calls = _relay()
        T.mark_typing("42")
        T._REFRESHED["42"] = [0, 0]   # the loop last sent "typing" long ago, so it is due now
        T.send("42", "Three European rivers: the Danube, the Rhine and the Seine.")
        sent = calls.index("sendMessage")   # the reply: plain, as it has no Markdown
        assert "sendChatAction" not in calls[sent:], calls
        assert not os.path.exists(os.path.join(T.TYP, "42"))   # nothing pending: indicators off


    def test_typing_resumes_when_more_is_pending(self):
        T, calls = _relay()
        T.mark_typing("42"); T.mark_typing("42")   # two requests, one answer
        T._REFRESHED["42"] = [0, 0]
        T.send("42", "First answer, the second one is still being worked on.")
        assert "sendChatAction" not in calls[calls.index("sendMessage"):]
        calls.clear()
        T._REFRESHED["42"][0] -= T.TYPING_EVERY   # TYPING_EVERY later
        T.activity_tick("42")
        assert "sendChatAction" in calls   # the second request still shows typing


    def test_typing_starts_with_the_request(self):
        T, calls = _relay()
        T.mark_typing("42")
        assert calls[:2] == ["sendChatAction", "sendMessageDraft"], calls   # typing first, then the Thinking… bubble
        calls.clear(); T.mark_typing("42")   # a second request moments later doesn't send typing again
        assert "sendChatAction" not in calls


if __name__ == "__main__":
    unittest.main()
