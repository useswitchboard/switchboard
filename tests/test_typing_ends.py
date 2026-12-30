"""A chat that no longer takes anything from the bot (the person blocked it, their account or the group is gone) stops showing
"typing" and "Thinking…": Telegram refuses each of them, and they went on for 15 minutes, every few seconds."""
import sys, time, unittest
from unittest import mock

from inside import _until
from setups import BOT, OWNER, OwnBot

GROUP, OTHER = -1001, -1002
BLOCKED = "Forbidden: bot was blocked by the user"


class TestTypingEnds(OwnBot, unittest.TestCase):
    def loaded(self):
        api = sys.modules["server.apps.telegram.api"]
        for name, s in (("TIME_SCALE", 0.01), ("TYPING_EVERY", 0.04), ("DRAFT_EVERY", 0.1)):
            p = mock.patch.object(api, name, s); p.start(); self.addCleanup(p.stop)

    def setUp(self): super().setUp(); self.t = self.set_up(); self.M = self.t.R.messenger

    def shown(self, chat, *methods):
        return [p for m in methods or ("sendChatAction", "sendMessageDraft") for p in self.tg.by(BOT, m) if p["chat_id"] == str(chat)]

    def goes_on(self, chat, *methods):
        for m in methods or ("sendChatAction",):
            n = len(self.shown(chat, m)); _until(lambda: len(self.shown(chat, m)) > n + 3, f"{m} to go on in {chat}")

    def ends(self, chat):
        """At most what was under way is still refused: then nothing is sent there."""
        n = len(self.shown(chat)); time.sleep(0.6); self.assertLessEqual(len(self.shown(chat)) - n, 2)
        n = len(self.shown(chat)); time.sleep(0.3); self.assertEqual(len(self.shown(chat)), n)

    def member(self, status, was):
        """The person blocks the bot ("kicked") or unblocks it ("member")."""
        me = {"id": int(BOT), "is_bot": True, "first_name": "B"}
        self.arrives(my_chat_member={"date": int(time.time()), "chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER, "first_name": "U"},
                                     "old_chat_member": {"status": was, "user": me}, "new_chat_member": {"status": status, "user": me}})

    def blocks(self): self.tg.closed[str(OWNER)] = BLOCKED; self.member("kicked", "member")
    def unblocks(self): self.tg.closed.pop(str(OWNER)); self.member("member", "kicked")

    def in_group(self, chat, **more):
        a = self.t.R.access.load(); a.setdefault("groups", {})[str(chat)] = {"title": "T", "added_by": str(OWNER)}; self.t.R.access.save(a)
        self.arrives(message={"message_id": self.n + 1, "date": int(time.time()), "text": f"@bot{BOT} hi", "chat": {"id": chat, "type": "supergroup", "title": "T"},
                              "from": {"id": OWNER, "first_name": "U"}, "entities": [{"type": "mention", "offset": 0, "length": len(f"@bot{BOT}")}], **more})

    def test_blocked_while_a_message_waits(self):
        self.dm(OWNER, "hello"); self.goes_on(OWNER, "sendChatAction", "sendMessageDraft")
        self.blocks(); self.ends(OWNER)

    def test_unblocked_it_shows_again(self):
        self.dm(OWNER, "hello"); self.goes_on(OWNER); self.blocks(); self.ends(OWNER)
        self.unblocks(); self.dm(OWNER, "me again"); self.goes_on(OWNER, "sendChatAction", "sendMessageDraft")
        self.call("send", chat=str(OWNER), text="hi"); self.assertIn("hi", str(self.tg.by(BOT, "reply")[-1])); self.ends(OWNER)

    def test_an_answer_after_the_unblock_goes_out(self):
        self.dm(OWNER, "hello"); self.goes_on(OWNER); self.blocks(); self.ends(OWNER)
        self.assertIn("hello", self.call("next_events", wait_s=2, mcp_tool_timeout="600000"))   # the message itself still waits for the agent
        self.unblocks(); self.call("send", chat=str(OWNER), text="late but here"); self.assertIn("late but here", str(self.tg.by(BOT, "reply")[-1]))

    def test_progress_after_the_block_does_not_bring_it_back(self):
        self.dm(OWNER, "hello"); self.goes_on(OWNER); self.blocks(); self.ends(OWNER)
        self.assertIn("blocked by the user", self.call("progress", chat=str(OWNER), text="searching")); self.ends(OWNER)

    def test_the_other_ways_a_chat_is_gone(self):
        """No update tells of a deleted account, and the one for a group can be missed: the refusal does."""
        for chat, why, more in ((OWNER, "Forbidden: user is deactivated", None), (GROUP, "Forbidden: the group chat was deleted", {}),
                                (OTHER, "Forbidden: bot was kicked from the supergroup chat", {"message_thread_id": 7, "is_topic_message": True})):
            with self.subTest(why):
                self.dm(chat, "hello") if more is None else self.in_group(chat, **more)
                self.goes_on(chat); self.tg.closed[str(chat)] = why; self.ends(chat)

    def test_another_chat_goes_on(self):
        self.dm(OWNER, "hello"); self.in_group(GROUP); self.goes_on(OWNER); self.goes_on(GROUP)
        self.blocks(); self.ends(OWNER); self.goes_on(GROUP)

    def test_another_refusal_does_not_end_it(self):
        """Too many requests, or Telegram having trouble: it passes, and the person still waits for an answer."""
        self.dm(OWNER, "hello"); self.goes_on(OWNER)
        for wait in (1, None):
            self.tg.refuse, self.tg.retry_after = {"sendChatAction", "sendMessageDraft"}, wait; self.goes_on(OWNER, "sendChatAction", "sendMessageDraft")
        self.tg.refuse = set(); self.goes_on(OWNER, "sendChatAction", "sendMessageDraft")


if __name__ == "__main__": unittest.main()
