"""A bot that moves between Claude Duet and Claude Code sessions on the hosted server: the person chooses in Telegram, in the
manager bot's chat. And what Duet makes of a bot that the sign-in named Claude. test_duet.py has how Duet answers."""
import json, os, sys, tempfile, threading, time, unittest
from http.server import ThreadingHTTPServer

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402

U = 60


class TestDuet(unittest.TestCase):
    def setUp(self):
        self.saved = dict(os.environ)
        self.tg = T.FakeTG(); d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", MANAGER_BOT_TOKEN=signin.MGR, CLOUD_STATE_DIR=d,
                   CLOUD_PUBLIC_URL="https://cloud.test", RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0")
        os.environ.clear(); os.environ.update(env)
        self.app = hosted_setups.load_app("cloud_app_duet"); os.makedirs(self.app.CLOUD_DIR, exist_ok=True); self.app.boot()
        signin.wait_for_taps(self.app, 2)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown(); os.environ.clear(); os.environ.update(self.saved)

    def tap(self, button): signin.tap(self.base, self.tg, U, button["callback_data"])

    def login(self):
        """A sign-in from claude.ai (Duet uses the account's connector) that creates bot 4001. Returns the token."""
        tok = signin.sign_in(self.base, self.tg, U, "4001")["access"]
        T._until(lambda: "4001" in self.app.BOTS and self.app.BOTS["4001"].username)   # Telegram said its name, which answers show
        return tok

    def call(self, tok, name, args):
        return T._mcp(self.base, tok, "tools/call", {"name": name, "arguments": args})["result"]["content"][0]["text"]

    def test_a_name_its_owner_chose_stays(self):
        self.tg.names = {"4001": "Jarvis"}   # renamed in Telegram's Create Bot dialog
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertEqual(t.agent, "Claude Duet")
        self.assertEqual(self.tg.by("4001", "setMyName"), [])   # neither Claude nor Claude Duet replaced it
        self.assertEqual(len(self.tg.by("4001", "setMyProfilePhoto")), 2)   # the picture still follows the agent

    def move_here(self, tok, sid):
        """router_setup from session sid for a bot live elsewhere: the person taps Move in the manager bot."""
        out = self.call(tok, "router_setup", {"session_id": sid})
        self.assertTrue(out.startswith("CHOOSE "), out)
        req = json.loads(out[7:])["request"]
        menu = self.tg.by("1000", "sendMessage")[-1]
        tap = json.loads(menu["reply_markup"])["inline_keyboard"][0][0]
        self.assertEqual(tap["text"], "↪️ Move @bot4001 here")
        self.tap(tap)
        return menu, self.call(tok, "router_setup", {"session_id": sid, "request": req})

    def test_a_claude_code_router_takes_over_from_duet(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertEqual(self.tg.by("4001", "setMyName")[-1]["name"], "Claude Duet")   # not Claude's, from the sign-in
        self.assertEqual(len(self.tg.by("4001", "setMyProfilePhoto")), 2)   # Claude's at sign-in, then Duet's icon
        # Duet is listening: a Claude Code session gets the bot only once the person moves it, in Telegram
        menu, out = self.move_here(tok, "session_B")
        self.assertIn("https://claude.ai/code/session_B", menu["text"])
        self.assertFalse(t.duet())
        self.assertEqual(out.splitlines()[0], "RUNNING @bot4001")
        self.assertEqual(t.R.state.route(str(U))["id"], "session_B")   # every chat is the new session's now
        self.assertEqual(self.tg.by("4001", "setMyName")[-1]["name"], "Claude")   # and the bot is Claude's again
        self.assertEqual(t.agent, "Claude")
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("NOT_DUET "))   # and Duet's waker is told to stop

    def test_duet_gets_no_menu_to_move_its_own_bot(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"}).startswith("RUNNING @bot4001"))
        t.waker_poll = time.time()   # that chat's waker is waiting for messages
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"}), "DUET_RUNNING @bot4001")
        self.assertNotIn("CHOOSE", self.call(tok, "router_setup", {"agent": "duet"}))   # also when it leaves session_id out

    def test_duet_chooses_its_bot_in_telegram_too(self):
        tok = self.login()
        self.call(tok, "router_setup", {"session_id": "session_A"})   # a Claude Code session runs the bot
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertTrue(out.startswith("CHOOSE "), out)
        menu = self.tg.by("1000", "sendMessage")[-1]
        self.assertTrue(menu["text"].startswith("Claude Duet needs a bot for this session:\nClaude Duet"), menu["text"])
        rows = [r[0] for r in json.loads(menu["reply_markup"])["inline_keyboard"]]
        self.assertTrue(rows[-1]["url"].endswith("?name=Claude%20Duet"), rows[-1])   # a new bot is named for Duet

    def test_the_manager_bot_names_duet_when_duet_asks_for_a_bot(self):
        tok = self.login()
        signin.create_bot(self.base, self.tg, U, "4002")   # another bot of theirs, which the sign-in doesn't have
        T._until(lambda: "4002" in self.app.BOTS and self.app.BOTS["4002"].username)
        out = self.call(tok, "add_bot", {"bot": "@bot4002", "agent": "duet"})
        self.assertTrue(out.startswith("CONFIRM "), out)
        ask = self.tg.by("1000", "sendMessage")[-1]
        self.assertEqual(ask["text"], "Connect @bot4002 to the Claude app at claude.ai? It gets full control of the bot.\n\n"
                                      "Only if you just asked Claude Duet for this yourself.")
        self.tap(json.loads(ask["reply_markup"])["inline_keyboard"][0][0])
        self.assertEqual(self.call(tok, "add_bot", {"request": json.loads(out[8:])["request"]}), "ADDED @bot4002")
        self.assertEqual(self.tg.by("1000", "editMessageText")[-1]["text"],
                         "✅ Claude Duet is connected to @bot4002. Go back to Claude Duet to finish.")
        # a new bot, or one picked from the link: the menu and the answer name Duet too
        rid = json.loads(self.call(tok, "add_bot", {"agent": "duet"})[4:])["request"]
        signin.say(self.base, self.tg, U, "/start add_" + rid)
        self.assertTrue(self.tg.by("1000", "sendMessage")[-1]["text"].startswith("Claude Duet asked for a Telegram bot. Which one should it run?\n\nFor the Claude app at "))
    def test_duet_is_offered_the_bot_it_ran_before_a_new_sign_in(self):
        """The connector was removed and added again, and the new sign-in took another bot, which a Claude Code session
        runs. Duet's bot from before still has Duet's session on record: it's offered, and a tap brings it back."""
        old = self.login(); t = self.app.BOTS["4001"]
        self.assertTrue(self.call(old, "router_setup", {"session_id": "duet", "agent": "duet"}).startswith("RUNNING @bot4001"))
        tok = signin.sign_in(self.base, self.tg, U, "4002")["access"]
        T._until(lambda: "4002" in self.app.BOTS and self.app.BOTS["4002"].username)
        self.assertEqual(signin.grant_of(self.app, tok)["bots"], ["4002"])
        self.call(tok, "router_setup", {"session_id": "session_A", "bot": "@bot4002"})
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertTrue(out.startswith("CHOOSE "), out)
        rows = [r[0] for r in json.loads(self.tg.by("1000", "sendMessage")[-1]["reply_markup"])["inline_keyboard"]]
        self.assertEqual([r["text"] for r in rows], ["↪️ Move @bot4002 here", "✅ Use @bot4001", "🤖 Create a new bot"])
        self.tap(rows[1])
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet", "request": json.loads(out[7:])["request"]})
        self.assertIn("@bot4001", out.splitlines()[0])
        self.assertEqual(signin.grant_of(self.app, tok)["bots"], ["4002", "4001"])
        self.assertTrue(t.duet())
        self.assertEqual(self.app.BOTS["4002"].R.router.config_()["session_id"], "session_A")   # the session's bot stayed its own

    def test_a_tap_during_the_wait_sets_the_bot_up_and_a_session_that_never_waited_gets_it_too(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.call(tok, "router_setup", {"session_id": "session_A"})
        menus = lambda: [m for m in self.tg.by("1000", "sendMessage") if "needs a bot" in m["text"]]
        # session B: router_setup sends the menu and waits; the tap comes during that wait, so it returns RUNNING
        signin.wait_for_taps(self.app, 10)
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "router_setup", {"session_id": "session_B"})))
        th.start(); T._until(lambda: menus())
        tap = json.loads(menus()[-1]["reply_markup"])["inline_keyboard"][0][0]
        self.tap(tap)
        th.join(15)
        self.assertEqual(box["out"].splitlines()[0], "RUNNING @bot4001")
        self.assertEqual(t.R.router.config_()["session_id"], "session_B")
        # the same button again: expired, and nothing moves
        self.tap(tap)
        self.assertIn("expired", self.tg.by("1000", "answerCallbackQuery")[-1].get("text", ""))
        # session C's wait ends before the tap (it shows the link): its next plain router_setup picks the choice up
        signin.wait_for_taps(self.app, 1)
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_C"}).startswith("CHOOSE "))
        tap = json.loads(menus()[-1]["reply_markup"])["inline_keyboard"][0][0]
        self.tap(tap)
        self.assertEqual(self.call(tok, "router_setup", {"session_id": "session_C"}).splitlines()[0], "RUNNING @bot4001")
        # and that choice moves the bot once: B asking again doesn't get it back
        self.assertTrue(self.call(tok, "router_setup", {"session_id": "session_B"}).startswith("CHOOSE "))

    def test_a_router_whose_bot_moved_away_is_told_so(self):
        tok = self.login()
        self.call(tok, "router_setup", {"session_id": "session_A"})
        self.call(tok, "next_events", {})   # the first call asks for the timeout
        box = {}
        th = threading.Thread(target=lambda: box.update(out=self.call(tok, "next_events", {"mcp_tool_timeout": "60000", "wait_s": 20})))
        th.start(); time.sleep(0.5)
        self.move_here(tok, "session_B")
        self.call(tok, "next_events", {"wait_s": 1})   # the new session starts listening
        th.join(10)
        self.assertTrue(box["out"].startswith("MOVED "), box["out"])
        self.assertEqual(json.loads(box["out"][6:].split("\n")[0]), {"bot": "@bot4001", "session": "https://claude.ai/code/session_B"})


if __name__ == "__main__":
    unittest.main()
