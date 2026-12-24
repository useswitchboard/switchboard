"""The sign-in's own pieces, with no server around them (server/hosted/account/oauth.py and bots.py): the person's first bot and
the ones after it, which agent and messaging app each record is for, and the page that asks which AI it is."""
import json, os, sys, tempfile, time, unittest, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server.hosted.account import bots, oauth   # noqa: E402


class TestBotCreated(unittest.TestCase):
    """A bot created through the manager bot is sb_owner_new (their first ever) or sb_bot_added (another one), on
    OAuth itself: no app, no Telegram calls on this path."""
    def setUp(self):
        self.an = oauth.analytics   # the analytics copy oauth uses
        os.environ["SB_ANALYTICS_DRY_RUN"] = "1"
        self.saved_token, self.an.TOKEN = self.an.TOKEN, "phc_test"; self.an.flush(); self.an.sent = []
        self.dir = tempfile.mkdtemp(); self.running = {}

    def tearDown(self):
        self.an.TOKEN, self.an.sent = self.saved_token, None

    def auth(self):
        return oauth.OAuth(self.dir, "https://cloud.test", lambda: dict(self.running), lambda *x: None)

    def create(self, a, user, bot):
        a._manager_update({"managed_bot": {"user": {"id": user}, "bot": {"id": bot, "username": f"b{bot}"}}})

    def events(self):
        self.an.flush()
        return [(e["event"], e["distinct_id"], e["properties"].get("bot_id"), e["properties"].get("bots"))
                for e in self.an.sent if e["event"] in ("sb_owner_new", "sb_bot_added")]

    def test_first_bot_then_another(self):
        a = self.auth()
        self.create(a, 70, 4001); self.create(a, 70, 4002)
        self.assertEqual(self.events(), [("sb_owner_new", "tg:70", "4001", None), ("sb_bot_added", "tg:70", "4002", 2)])
        self.assertEqual(json.load(open(a.file))["owners"], ["70"])

    def test_the_platform_of_a_waiting_sign_in(self):
        """Created while a sign-in waits for the bot: both events say which agent it is for, and the person keeps the
        first one. Created at the manager bot by themselves: no platform."""
        a = self.auth()
        a.logins["n1"] = {"status": "waiting_bot", "user": "70", "exp": time.time() + 60, "platform": "muse"}
        self.create(a, 70, 4001)
        a.logins["n1"]["platform"] = "claude"; self.create(a, 70, 4002)
        a.logins["n1"]["exp"] = time.time() - 1; self.create(a, 70, 4003)   # that sign-in expired
        self.create(a, 80, 4004)
        self.an.flush()
        got = [(e["event"], e["distinct_id"], e["properties"].get("platform"), e["properties"].get("$set_once"))
               for e in self.an.sent if e["event"] in ("sb_owner_new", "sb_bot_added")]
        self.assertEqual(got, [("sb_owner_new", "tg:70", "muse", {"first_platform": "muse"}),
                               ("sb_bot_added", "tg:70", "claude", {"first_platform": "claude"}),
                               ("sb_bot_added", "tg:70", None, None), ("sb_owner_new", "tg:80", None, None)])

    def test_a_deleted_only_bot_still_makes_them_an_owner(self):
        a = self.auth()
        self.create(a, 70, 4001); a.forget_bot("4001"); self.create(a, 70, 4002)
        self.assertEqual(self.events(), [("sb_owner_new", "tg:70", "4001", None), ("sb_bot_added", "tg:70", "4002", 1)])

    def test_a_change_to_a_known_bot_is_neither(self):
        """Telegram sends managed_bot again for a new token or a transfer: neither event."""
        a = self.auth()
        self.create(a, 70, 4001); self.create(a, 70, 4001); self.create(a, 80, 4001)
        self.running["4002"] = object(); self.create(a, 90, 4002)   # running, no creator on record (from before creators)
        self.assertEqual(self.events(), [("sb_owner_new", "tg:70", "4001", None)])

    def test_owners_are_seeded_from_the_creators_on_record(self):
        with open(os.path.join(self.dir, "oauth.json"), "w") as f:
            json.dump({"clients": {}, "tokens": {}, "grants": {}, "creators": {"4001": "70", "4002": "70", "4003": "80"}}, f)
        a = self.auth()
        self.assertEqual(json.load(open(a.file))["owners"], ["70", "80"])
        a.forget_bot("4003"); self.create(a, 80, 4004); self.create(a, 90, 4005)
        self.assertEqual(self.events(), [("sb_bot_added", "tg:80", "4004", 1), ("sb_owner_new", "tg:90", "4005", None)])

    def test_a_sign_in_with_no_bots(self):
        """It can't come about by itself (the last bot takes the sign-in with it), but the list has an answer for it."""
        self.assertEqual(bots.list_bots(self.auth(), {"id": "g", "user": "70", "bots": [], "platform": "claude"}, {}), "NO_BOT")

    def test_no_state_file_is_written_at_start(self):
        a = self.auth()
        self.assertFalse(os.path.exists(a.file))


class TestNoDefaults(unittest.TestCase):
    """No agent and no messaging app is the default: each sign-in and bot records its own."""
    def test_a_bot_is_in_the_app_that_names_it(self):
        self.assertEqual(oauth.bot_app("123"), "telegram"); self.assertEqual(oauth.bot_app("wa779"), "whatsapp")
        for b in ("x1", "wa", "waX", "", None): self.assertIsNone(oauth.bot_app(b), b)

    def test_an_unknown_app_is_no_agent(self):
        self.assertIsNone(bots.agent_of_grant({"platform": "somethingelse"}))
        self.assertEqual(bots.agent_of_grant({"platform": "claude"}), "Claude")

    def test_an_app_we_cant_tell_asks_which_ai(self):
        A = oauth.OAuth(tempfile.mkdtemp(), "https://cloud.test", lambda: {}, lambda *a: None); A.manager_username = "bot1000"
        code, reg = A.register(json.dumps({"redirect_uris": ["https://example.org/cb"]}).encode())
        cid = reg["client_id"]
        self.assertIsNone(A._platform_of(cid))
        q = urllib.parse.urlencode({"client_id": cid, "redirect_uri": "https://example.org/cb", "response_type": "code",
                                    "code_challenge_method": "S256", "code_challenge": "x" * 43, "state": "s"})
        code, kind, page = A.authorize(q); page = page.decode() if isinstance(page, bytes) else page
        self.assertIn("Which AI are you connecting?", page); self.assertIn("agent=chatgpt", page)
        for name in ("Claude Duet", "Codex", "Dots", "Grok Bot", "Grok Build", "Antigravity", "Muse"): self.assertIn(f'<span class="name">{name}</span>', page)   # every AI it runs
        code, kind, page = A.authorize(q + "&agent=chatgpt")
        self.assertEqual(next(v for v in A.logins.values() if v["client_id"] == cid)["agent"], "ChatGPT")

    def test_old_records_get_their_agent_and_app_once(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "oauth.json"), "w") as f:
            json.dump({"clients": {}, "creators": {}, "tokens": {"h": {"kind": "access", "user": "5", "grant": "g1", "exp": 9e9}, "older": {"kind": "access", "user": "6", "bot": "9001", "exp": 9e9}},
                       "grants": {"g1": {"user": "5", "bots": ["123"]}, "g2": {"user": "user:9", "platform": "chatgpt", "bots": ["wa77"]}}}, f)
        oauth.OAuth(d, "https://cloud.test", lambda: {}, lambda *a: None)   # loading the records migrates them
        stored = json.load(open(os.path.join(d, "oauth.json")))
        self.assertEqual(stored["tokens"]["h"]["platform"], "claude")
        self.assertEqual((stored["grants"]["g1"]["platform"], stored["grants"]["g1"]["app"]), ("claude", "telegram"))
        self.assertEqual((stored["grants"]["g2"]["platform"], stored["grants"]["g2"]["app"]), ("chatgpt", "whatsapp"))
        self.assertEqual(stored["grants"][stored["tokens"]["older"]["grant"]]["bots"], ["9001"])   # from before grants: the token named its bot


class TestChatGPTPieces(unittest.TestCase):
    def test_session_where_names_a_chatgpt_chat_not_a_claude_link(self):
        self.assertEqual(bots.session_where("chatgpt:k7f3qz"), "a ChatGPT chat (k7f3qz)")
        self.assertEqual(bots.session_where("cse_1"), "https://claude.ai/code/cse_1")
        self.assertEqual(bots.session_where("duet", duet=True), "Claude Duet")

    def test_a_chatgpt_grant_is_chatgpts_agent(self):
        self.assertEqual(bots.agent_of_grant({"platform": "chatgpt"}), "ChatGPT")
        self.assertEqual(bots.agent_of_grant({"platform": "claude"}), "Claude")
        self.assertIsNone(bots.agent_of_grant({}))   # no agent is the default


if __name__ == "__main__":
    unittest.main()
