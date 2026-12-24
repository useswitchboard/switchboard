"""Switchboard Cloud, offline: the chats that ChatGPT subscribed to a bot's messages (MCP events, server/connector/mcp_events.py). What
ended a subscription is saved in the database, and a sign-in that lost the bot ends its own. test_events.py has the rest."""
import base64, json, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402
from setups import BOT, CODEX_UA, OWNER, ucall   # noqa: E402


class TestSubscriptions(hosted_setups.OneBot, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tok = signin.sign_in(self.base, self.tg, OWNER, BOT, "chatgpt")["access"]; T.wait_for(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        self.assertIn("RUNNING", ucall(self.base, self.tok, CODEX_UA, "router_setup", session_id="chat-a")[0])
        self.db, self.events, self.codes = hosted_setups.FakeDB().attach(self.app), [], {}   # codes: what a chat's address answers next, if not 200
        self.app.EVENTS.post = self.address

    def address(self, url, secret, sid, msg_id, body, timeout=10):
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        self.events.append(url[-1]); return self.codes.get(url[-1], [200]).pop(0), b""

    def use(self, tool, **a): return ucall(self.base, self.tok, CODEX_UA, tool, **a)[0]
    def clock(self, of, **a): return T.Clock(sys.modules[of.__module__], **a)
    def subscribe(self, chat, secret="whsec_" + "MDEy" * 8, method="events/subscribe", **more):
        return T._mcp(self.base, self.tok, method, {"name": "bot.inbox", "arguments": {"bot": "@bot" + BOT}, **more,
                                                   "delivery": {"mode": "webhook", "url": "https://8.8.8.8/" + chat, "secret": secret}})

    def kept(self):
        """The chats subscribed, as the database has them."""
        subs = json.loads(base64.b64decode(self.db.files("cloud", self.app.persist)["events.json"])); subs.pop("_revoked")
        return sorted(s["url"][-1] for s in subs.values())

    def test_what_ended_a_subscription_is_saved(self):
        """In the database: a deploy brings none of them back."""
        for chat in "ab": self.subscribe(chat)
        self.assertEqual(self.kept(), ["a", "b"]); self.assertEqual(os.stat(self.app.EVENTS.path).st_mode & 0o777, 0o600)   # it holds secrets
        self.assertEqual(self.subscribe("a", method="events/unsubscribe")["result"], {}); self.assertEqual(self.kept(), ["b"])
        self.codes["b"] = [410]; self.dm(OWNER, "hello"); T.wait_for(lambda: self.kept() == [], "the chat that said it's gone to be dropped")
        self.subscribe("c"); self.app.BOTS[BOT].t_router_setup("chatgpt:chat-b", agent="codex", take_over=True); self.assertEqual(self.kept(), [])

    def test_an_expired_subscription_gets_nothing_and_goes(self):
        self.subscribe("a", ttlMs=60_000); self.subscribe("b", ttlMs=None); clock = self.clock(self.app.events.Events)
        clock.ahead = 61; self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event")
        self.assertEqual(self.kept(), ["b"]); self.assertEqual(self.events, ["b"])

    def test_a_subscription_of_a_sign_in_that_lost_the_bot_goes(self):
        """Disconnected in /mybots, connected again and set up by the same chat: what it subscribed to before doesn't wake it too."""
        self.subscribe("a"); signin.tap(self.base, self.tg, OWNER, f"m:dis!:{BOT}")
        self.tok = signin.sign_in(self.base, self.tg, OWNER, BOT, "chatgpt", pick=True)["access"]
        self.assertIn("RUNNING", self.use("router_setup", session_id="chat-a")); self.subscribe("b")
        self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event"); self.assertEqual((self.kept(), self.events), (["b"], ["b"]))


if __name__ == "__main__":
    unittest.main()
