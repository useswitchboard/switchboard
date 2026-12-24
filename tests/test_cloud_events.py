"""Switchboard Cloud, offline: the chats that ChatGPT subscribed to a bot's messages (MCP events, server/connector/mcp_events.py). When
an event goes out, when it's sent again, and what ends a subscription. test_cloud_chatgpt.py has what an event holds."""
import base64, json, os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inside as T   # noqa: E402
import setups, signin   # noqa: E402
from setups import BOT, CODEX_UA, OWNER, ucall   # noqa: E402


class TestSubscriptions(setups.OneBot, unittest.TestCase):
    def setUp(self):
        super().setUp(); self.logs = []; signin.log_to(self.app, lambda *a: self.logs.append(" ".join(map(str, a))))
        self.tok = signin.sign_in(self.base, self.tg, OWNER, BOT, "chatgpt")["access"]; T.wait_for(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        self.assertIn("RUNNING", ucall(self.base, self.tok, CODEX_UA, "router_setup", session_id="chat-a")[0])
        self.db, self.events, self.codes = T.FakeDB().attach(self.app), [], {}   # codes: what a chat's address answers next, if not 200
        self.app.EVENTS.post = self.address

    def address(self, url, secret, sid, msg_id, body, timeout=10):
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        self.events.append(url[-1]); return self.codes.get(url[-1], [200]).pop(0), b""

    def use(self, tool, **a): return ucall(self.base, self.tok, CODEX_UA, tool, **a)[0]
    def clock(self, of, **a): return T.Clock(sys.modules[of.__module__], **a)
    def look(self):
        """The server looks for new messages now, not in a second."""
        for _ in range(3): self.app.EVENTS.arrived.set(); time.sleep(0.05)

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

    def test_an_event_goes_out_as_the_message_comes(self):
        arrived = self.app.EVENTS.arrived; wait, looks = arrived.wait, []
        arrived.wait = lambda seconds: (looks.append(1), wait())   # no look every second
        self.subscribe("a"); T.wait_for(lambda: looks, "the last look"); self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event")
        time.sleep(0.2); self.assertLess(len(looks), 5)   # and then it waits again

    def test_an_event_nobody_picked_up_is_sent_again_every_five_minutes(self):
        self.subscribe("a"); self.look(); self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event"); clock = self.clock(self.app.Bot)
        for n in (2, 3):
            clock.ahead += 301; self.look(); T.wait_for(lambda: len(self.events) == n, "the event again")
            self.look(); self.assertEqual(len(self.events), n)
        self.assertEqual([l for l in self.logs if "events loop" in l], [])

    def test_after_an_answer_events_wait_only_for_the_call_it_asked_for(self):
        """An answer asks the chat for one more next_events, which gets what comes next. Once that ended, or the chat just looked, events go on."""
        self.subscribe("a"); sys.modules[self.app.Bot.__module__].LINGER_DUE_S = 1000
        for n, more in enumerate(({"wait_s": 3}, {}), 1):
            self.dm(OWNER, f"question {n}"); T.wait_for(lambda: len(self.events) == n, "the event")
            self.assertIn(f"question {n}", self.use("next_events")); self.assertIn("NEXT: ", self.use("send", chat=str(OWNER), text="answer"))
            self.assertTrue(self.use("next_events", **more).startswith("NO ACTIONS"))
        self.dm(OWNER, "question 3"); T.wait_for(lambda: len(self.events) == 3, "the event")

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

    def test_a_wrong_secret_is_refused_and_a_failed_event_sent_again_later(self):
        self.subscribe("a"); self.assertEqual(self.subscribe("a", secret="whsec_short")["error"]["code"], -32602)
        clock = self.clock(self.app.events.Events, by_hand=1)   # the first wait
        self.codes["a"] = [500, 200]; self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event"); time.sleep(0.1)
        self.assertEqual(self.events, ["a"]); clock.turn(); T.wait_for(lambda: self.events == ["a", "a"], "the second try")


if __name__ == "__main__":
    unittest.main()
