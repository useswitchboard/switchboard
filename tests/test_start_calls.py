"""What a start asks Telegram: each thing once, nothing that the start knows already, and no command menu that Telegram has.
A server that starts many bots at once needs its time for the messages that come meanwhile."""
import json, tempfile, threading, unittest

import setups

SETUP = ("getMe", "setWebhook", "setMySettings", "setMyCommands")


class TestStartCalls(setups.WebServer, unittest.TestCase):
    def bot(self, state, known=None, bot="5001"):
        """One start of a bot on a folder of its state, as a new server does. Returns it and the calls it made."""
        n = len(self.tg.calls)
        t = self.app.TelegramBot(bot, f"{bot}:made-up", state, lambda *a: None, "webhook")
        t.known = known or {}; self.addCleanup(t.stop)
        t.start("https://bots.example"); t.setup_done.join(20); self.assertFalse(t.setup_done.is_alive())
        return t, [m for b, m, _ in self.tg.calls[n:] if b == bot and m in SETUP]

    def state(self, bot="5001", **access):
        """A folder with a bot's saved access list."""
        d = tempfile.mkdtemp(); t = self.app.TelegramBot(bot, f"{bot}:made-up", d, lambda *a: None, "webhook")
        t.R.access.save({"owner": "7", "allowFrom": ["7"], "groups": {"-100": {"title": "A"}, "-200": {"title": "B"}}, "pending": {}, **access})
        return d

    def test_each_thing_once(self):
        d = self.state()
        self.assertEqual(self.bot(d)[1], ["getMe", "setWebhook", "setMySettings"] + ["setMyCommands"] * 4)   # private chats, groups, and the owner's in each group
        t, calls = self.bot(d)
        self.assertEqual(calls, ["getMe", "setWebhook"])   # started again: Telegram has the rest
        self.assertEqual((t.username, t.R.handler.BOT, t.R.handler.COMMANDS_PENDING[0], t._menu_stale()), ("bot5001", "bot5001", False, False))

    def test_what_the_start_knows_isnt_asked(self):
        d = self.state(); self.bot(d)
        me = {"id": 5001, "is_bot": True, "username": "Known_Bot", "can_read_all_group_messages": True}
        t, calls = self.bot(d, {"me": me, "webhook": True})
        self.assertEqual((t.username, t.R.handler.BOT), ("Known_Bot", "known_bot"))
        self.assertEqual(calls, ["setWebhook"])   # nobody waited for this one. The same address, but new to Telegram, which then sends what waits there
        again = self.tg.by("5001", "setWebhook")[-1]["url"]; at, _, mark = again.partition("?")
        self.assertTrue(mark); self.assertTrue(at.endswith(t.webhook_path))
        self.assertEqual(self.bot(d, {"me": me})[1], ["setWebhook"])   # Telegram has another address: before the bot is up
        self.assertEqual(self.bot(d, {"webhook": True})[1], ["getMe", "setWebhook"])

    def test_the_next_try_asks_anew(self):
        d = self.state(); t = self.app.TelegramBot("5001", "5001:made-up", d, lambda *a: None, "webhook"); self.addCleanup(t.stop)
        t.known = {"me": {"id": 5001, "username": "old_name"}, "webhook": True}
        real, t.muse.start = t.muse.start, lambda: 1 / 0   # the first try fails part way
        with self.assertRaises(ZeroDivisionError): t.start("https://bots.example")
        t.muse.start = real; t.start("https://bots.example"); t.setup_done.join(20)
        self.assertEqual(t.username, "bot5001"); self.assertTrue(self.tg.by("5001", "setWebhook"))

    def test_only_a_changed_menu_is_sent(self):
        t, _ = self.bot(self.state()); menus = lambda: [p["scope"] for p in self.tg.by("5001", "setMyCommands")]
        n = len(menus()); self.assertTrue(t.R.handler.set_commands()); self.assertEqual(len(menus()), n)
        t.R.handler.NO_NEW = lambda: "remembers by itself"; self.assertTrue(t.R.handler.set_commands())
        self.assertEqual(len(menus()), n + 3)   # /new is in the private chats' and the owner's, not in everybody's
        t.R.handler.NO_NEW = lambda: None; t.R.handler.set_commands(); self.assertEqual(len(menus()), n + 6)
        t.R.access.save({**t.R.access.load(), "bot_id": 6001}); t.R.handler.set_commands()   # another bot, on the same state
        self.assertEqual(len(menus()), n + 10)

    def test_a_menu_that_was_turned_down_is_sent_again(self):
        d = self.state(); self.tg.refuse, self.tg.refuse_why = {"setMyCommands"}, "Bad Request: made up"
        t, _ = self.bot(d); self.tg.refuse = ()
        self.assertEqual(self.bot(d)[1].count("setMyCommands"), 4)

    def test_a_group_it_left_gets_its_menu_again(self):
        t, _ = self.bot(self.state()); mine = {"id": 5001, "is_bot": True}
        def moved(old, new):
            n = len(self.tg.calls)
            t.R.handler.on_membership({"chat": {"id": -100, "type": "group", "title": "A"}, "from": {"id": 7}, "date": 1,
                "old_chat_member": {"status": old, "user": mine}, "new_chat_member": {"status": new, "user": mine}}, {"update_id": 1})
            return [p["scope"] for b, m, p in self.tg.calls[n:] if m == "setMyCommands"]
        self.assertEqual(moved("member", "left"), [])
        again = moved("left", "member"); self.assertEqual(len(again), 1); self.assertIn("-100", again[0])

    def test_a_claim_during_the_start_has_the_last_word(self):
        """The start's own thread is sending the menu of a bot with no owner when the owner claims it."""
        t = self.app.TelegramBot("5001", "5001:made-up", tempfile.mkdtemp(), lambda *a: None, "webhook"); self.addCleanup(t.stop)
        real, held, go_on = t.R.handler._ok, threading.Event(), threading.Event(); self.addCleanup(go_on.set)
        def slow(args):   # the first menu is on its way while the claim comes
            if not held.is_set(): held.set(); go_on.wait(20)
            return real(args)
        t.R.handler._ok = slow
        t.start("https://bots.example"); self.assertTrue(held.wait(20))
        claim = threading.Thread(target=t.R.handler.make_owner, args=("7",), daemon=True); claim.start(); claim.join(1)
        go_on.set(); claim.join(20); t.setup_done.join(20); self.assertFalse(claim.is_alive() or t.setup_done.is_alive())
        private = [p["commands"] for p in self.tg.by("5001", "setMyCommands") if "all_private_chats" in p["scope"]]
        self.assertIn("new", [c["command"] for c in json.loads(private[-1])])

    def test_a_stopped_bot_doesnt_take_its_address_back(self):
        t, _ = self.bot(self.state()); t.stop(); n = len(self.tg.by("5001", "setWebhook"))
        t._finish_start({"username": "bot5001"}, webhook=True); self.assertEqual(len(self.tg.by("5001", "setWebhook")), n)


if __name__ == "__main__":
    unittest.main()
