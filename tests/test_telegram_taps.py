"""A question with buttons on Telegram gets one answer (server/apps/telegram/handler.py): the first tap that reaches the agent. The
buttons go away then, but the person can tap again before that shows, or when Telegram couldn't be reached to remove them."""
import itertools, json, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.relay import Relay  # noqa: E402

ANN, BEN = {"id": 11, "first_name": "Ann"}, {"id": 12, "first_name": "Ben"}
DM, GROUP = {"id": 11, "type": "private"}, {"id": -100, "type": "supergroup", "title": "Team"}
_ids = itertools.count(8810)
EDITS = ("editMessageText", "editMessageReplyMarkup")


class TestTaps(unittest.TestCase):
    def setUp(self):
        self.dir, self.n, self.calls, self.down, self.got, self.away = tempfile.mkdtemp(), 0, [], [], [], 0
        with open(f"{self.dir}/access.json", "w") as f: json.dump({"dmPolicy": "allowlist", "allowFrom": ["11"], "owner": "11", "pending": {}, "groups": {"-100": {}}}, f)
        self.start()

    def start(self):
        self.R = Relay(self.dir, "telegram", f"{next(_ids)}:fake"); p = mock.patch.object(self.R.messenger, "call", self.telegram); p.start(); self.addCleanup(p.stop)
        self.R.events.set_emit(self.agent)

    def telegram(self, method, **p):
        self.calls.append((method, p))
        if method in self.down: raise OSError("The handshake operation timed out")
        return {"ok": True, "result": {"message_id": 1}}

    def agent(self, d, u):
        if self.away: self.away -= 1; raise self.R.events.DeliveryError("down")
        self.got.append((u["callback_query"]["message"]["message_id"], d["text"]))

    def tap(self, data, who=ANN, chat=DM, mid=90):
        self.n += 1; u = {"update_id": self.n, "callback_query": {"id": f"cb{self.n}", "from": who, "data": data, "message": {"message_id": mid, "chat": chat, "text": "Do it?"}}}
        self.R.handler.handle(u); return u

    def toasts(self): return [p.get("text") for m, p in self.calls if m == "answerCallbackQuery"]
    def edits(self): return [p.get("text") for m, p in self.calls if m in EDITS]

    # what happened to people
    def test_an_approval_tapped_again_as_its_buttons_stayed(self):
        """The second tap also removes the buttons that stayed."""
        self.down = EDITS; self.tap("!✅ Approve", chat=GROUP); self.down = []; self.calls.clear(); self.tap("!✅ Approve", chat=GROUP)
        self.assertEqual(self.got, [(90, "[approval] ✅ Approve")]); self.assertEqual(self.edits(), ["Do it?\n\n🔐 Approved: ✅ Approve (by Ann)"])

    def test_a_quick_double_tap(self):
        self.tap("Yes", chat=GROUP); self.tap("Yes", chat=GROUP); self.assertEqual(self.got, [(90, "[button] Yes")]); self.assertEqual(self.toasts(), ["✅ Yes"] * 2)

    def test_another_option_tapped_meanwhile(self):
        """The first one counts. The person sees which one that was."""
        self.down = EDITS; self.tap("!✅ Approve"); self.down = []; self.calls.clear(); self.tap("!❌ Deny")
        self.assertEqual(self.got, [(90, "[approval] ✅ Approve")]); self.assertEqual((self.toasts(), self.edits()), (["✅ ✅ Approve"], ["Do it?\n\n🔐 Approved: ✅ Approve"]))

    # the same with something more
    def test_two_people_in_a_group(self):
        self.tap("Yes", chat=GROUP); self.tap("No", who=BEN, chat=GROUP); self.assertEqual(self.got, [(90, "[button] Yes")])

    def test_a_tap_after_a_restart(self):
        self.down = EDITS; self.tap("!✅ Approve"); self.start(); self.tap("!✅ Approve"); self.assertEqual(self.got, [(90, "[approval] ✅ Approve")])

    def test_the_agent_couldnt_be_reached_at_the_first_tap(self):
        """That tap isn't an answer yet. Telegram brings it again, and the person may tap again before that."""
        self.away = 1
        with self.assertRaises(self.R.events.DeliveryError): self.tap("Yes")
        self.tap("Yes"); self.n = 0; self.tap("Yes"); self.assertEqual(self.got, [(90, "[button] Yes")])

    def test_the_first_tap_comes_again_before_the_second(self):
        self.away = 1
        with self.assertRaises(self.R.events.DeliveryError): self.tap("Yes")
        self.n = 0; self.tap("Yes"); self.tap("No"); self.assertEqual(self.got, [(90, "[button] Yes")]); self.assertEqual(self.R.replies._pending("11"), 1)

    def test_the_list_of_answers_stays_short(self):
        for i in range(210): self.tap("Yes", mid=1000 + i)
        self.tap("Yes", mid=1209); self.assertEqual((len(self.got), len(self.R.state.read_json("answered.json", {}))), (210, 200))

    # what must stay
    def test_every_question_gets_its_answer(self):
        """The same option on another message, and the same message id in another chat."""
        self.tap("Yes"); self.tap("Yes", mid=91); self.tap("Yes", chat=GROUP); self.assertEqual(self.got, [(90, "[button] Yes"), (91, "[button] Yes"), (90, "[button] Yes")])

    def test_new_buttons_on_the_same_message_are_a_new_question(self):
        """An agent that shows its next step in the same message (the edit tool)."""
        self.tap("Next"); self.R.tools.t_edit("11", 90, "Step 2", buttons=["Next"]); self.tap("Next"); self.assertEqual(self.got, [(90, "[button] Next")] * 2)

    def test_a_text_the_agent_wrote_since_stays(self):
        self.down = EDITS; self.tap("Yes"); self.down = []; self.R.tools.t_edit("11", 90, "Done!"); self.calls.clear(); self.tap("Yes")
        self.assertEqual((len(self.got), self.edits()), (1, []))

    def test_who_may_not_answer_changes_nothing(self):
        self.tap("!✅ Approve", who=BEN, chat=GROUP); self.tap("!✅ Approve", chat=GROUP); self.assertEqual(self.got, [(90, "[approval] ✅ Approve")])


if __name__ == "__main__": unittest.main()
