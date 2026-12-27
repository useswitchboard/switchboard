"""Message text stays out of the server logs: next_events is logged by its kind and size, and an event dropped for
want of a sink by its chat and fields (server/app.py _result_kind, server/apps/events.py emit)."""
import contextlib, io, os, sys, tempfile, unittest

from fake_telegram import ROOT
from inside import load_app

sys.path.insert(0, ROOT)
from server.relay import Relay  # noqa: E402

SECRET = "my bank PIN is 4321"


class TestLogs(unittest.TestCase):
    def test_next_events_is_logged_by_kind_only(self):
        app = load_app("cloud_app_logs")
        kind = lambda text: app._result_kind({"content": [{"type": "text", "text": text}]})
        out = f'ACTIONS\n1. telegram-relay send {{"chat": "42", "text": "{SECRET}"}}'
        self.assertEqual(kind(out), f"ACTIONS ({len(out)} chars)")
        self.assertEqual(kind("NO ACTIONS"), "NO ACTIONS (10 chars)")
        self.assertEqual(kind(SECRET), f"text ({len(SECRET)} chars)")   # anything else: never quoted
        self.assertEqual(app._result_kind({"content": [{"type": "image", "data": "x"}]}), "image")

    def test_a_dropped_event_is_logged_without_its_text(self):
        events = Relay(tempfile.mkdtemp(), "telegram", "1:x").events
        events.EMIT_SINK = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err): events.emit({"chat_id": 42, "from": "Ann", "text": SECRET}, {})
        self.assertIn("chat 42", err.getvalue()); self.assertNotIn("4321", err.getvalue())


    def test_each_telegram_update_is_logged_by_kind_and_age_only(self):
        load_app("cloud_app_logs_updates")
        from server.apps.telegram.bot import update_line
        now = 1_000_000
        start = {"update_id": 7, "message": {"date": now - 95, "chat": {"id": 42, "type": "private"},
                                             "from": {"id": 42, "first_name": "Ann", "username": "ann"}, "text": "/start@bot x"}}
        self.assertEqual(update_line(start, False, now), "update 7: message (private, /start), 95s old, agent not set up yet")
        said = dict(start, message=dict(start["message"], text=SECRET, chat={"id": -5, "type": "supergroup", "title": "Team"}))
        line = update_line(said, True, now)
        self.assertEqual(line, "update 7: message (supergroup), 95s old")
        for private in ("4321", "Ann", "ann", "Team", "-5", "42"): self.assertNotIn(private, line)
        self.assertEqual(update_line({"update_id": 8, "callback_query": {"data": SECRET, "message": {"date": now, "chat": {"type": "private"}}}}, True, now),
                         "update 8: callback_query (private)")
        self.assertEqual(update_line({"update_id": 9, "my_chat_member": {"chat": {"type": "group"}, "date": now - 2}}, True, now),
                         "update 9: my_chat_member (group), 2s old")
        stop = {"update_id": 10, "stopped_message_generation": {"chat": {"id": 42, "type": "private", "first_name": "Ann"}, "draft_id": 77}}
        self.assertEqual(update_line(stop, True, now), "update 10: stopped_message_generation (private, draft 77)")


if __name__ == "__main__":
    unittest.main()
