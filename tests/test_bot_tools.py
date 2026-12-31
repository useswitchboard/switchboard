"""A bot by itself (server/bot.py) lists its own tools and nothing about an account. What server/app.py hands each bot it
starts (ACCOUNT_EXTRAS: bots, add_bot and the `bot` argument) is in the lists that tests/data/outside records."""
import os, sys, tempfile, time, unittest

from inside import ROOT, FakeTG, wait_for

MESSAGES = {"send", "edit", "react", "progress", "skip", "claim", "fetch_image", "fetch_file", "set_group_description"}
SESSION = MESSAGES | {"set_group_photo", "router_setup", "next_events"}   # an agent session that runs the bot


class TestNothingHandedIn(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTG(); self.addCleanup(self.tg.server_close); self.addCleanup(self.tg.shutdown)
        os.environ.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        sys.path.insert(0, ROOT)
        from server.apps.telegram.bot import TelegramBot   # reads the address above when it's imported
        self.bot = TelegramBot("4001", "4001:made-up", tempfile.mkdtemp(), lambda *a: None)
        self.bot.start("https://cloud.test"); self.addCleanup(self.bot.stop)
        wait_for(lambda: not self.bot.setup_done.is_alive(), "the bot's start")

    def test_it_lists_its_own_tools_and_no_accounts(self):
        self.assertEqual(self.bot.username, "bot4001")   # it runs
        for platform, want in {"claude": SESSION | {"wake_duet"}, "chatgpt": SESSION,
                               "grokbot": MESSAGES | {"prompt", "identity", "webhook_key", "set_router_webhook", "setup_problem", "listen", "messages"},   # the last two for Grok Build, on this connector too
                               "grokbuild": MESSAGES | {"prompt", "listen", "messages"}, "antigravity": MESSAGES | {"prompt", "listen", "messages"}}.items():
            with self.subTest(platform):
                tools = self.bot.tools(platform, None if platform.startswith("grok") else platform, "telegram")
                self.assertEqual(sorted(t["name"] for t in tools), sorted(want))   # so neither bots nor add_bot
                self.assertEqual([t["name"] for t in tools if "bot" in t["inputSchema"]["properties"]], [])

    def test_what_it_says_and_offers_before_anyone_is_set_up(self):
        """The start names neither its agent nor its creator here."""
        self.bot.take_update({"update_id": 1, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 60, "type": "private"}, "from": {"id": 60, "first_name": "Ann"}, "text": "hi"}})
        self.assertTrue(self.tg.by("4001", "sendMessage")[-1]["text"].startswith("⏳")); self.assertTrue(os.path.isdir(self.bot.R.config.TYP))
        new = type(self.bot)("4002", "4002:made-up", tempfile.mkdtemp(), lambda *a: None); new._refresh_menu(); self.assertTrue(self.tg.by("4002", "setMyCommands"))
        new.creator_fn = lambda: 60; self.assertEqual(new.R.handler.CLAIMER(), 60)   # nobody else can claim it (handler.py)


if __name__ == "__main__": unittest.main()
