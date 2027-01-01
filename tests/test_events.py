"""The chats that ChatGPT subscribed to a bot's messages (MCP events, server/connector/mcp_events.py). When
an event goes out, when it's sent again, and what ends a subscription. test_chatgpt.py has what an event holds."""
import json, os, sys, time, types, unittest

import inside as T
import setups
from setups import BOT, CODEX_UA, OWNER


class TestSubscriptions(setups.OwnBot, unittest.TestCase):
    AGENT = "chatgpt"

    def loaded(self): self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(map(str, a)))

    def setUp(self):
        super().setUp()
        self.dm(OWNER, "/start claim_" + setups.CLAIM); self.assertIn("RUNNING", self.use("router_setup", session_id="chat-a"))
        self.events, self.codes, self.answer = [], {}, b""   # codes: what a chat's address answers next, if not 200
        self.app.EVENTS.post = self.address

    def address(self, url, secret, sid, msg_id, body, timeout=10):
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        self.events.append(url[-1]); return self.codes.get(url[-1], [200]).pop(0), self.answer

    def use(self, tool, **a): return self.ucall(CODEX_UA, tool, **a)[0]
    def clock(self, of, **a): return T.Clock(sys.modules[of.__module__], **a)
    def look(self):
        """The server looks for new messages now, not in a second."""
        for _ in range(3): self.app.EVENTS.arrived.set(); time.sleep(0.05)

    def subscribe(self, chat, secret="whsec_" + "MDEy" * 8, method="events/subscribe", **more):
        return self.mcp(method, {"name": "bot.inbox", "arguments": {"bot": "@bot" + BOT}, **more,
                                 "delivery": {"mode": "webhook", "url": "https://8.8.8.8/" + chat, "secret": secret}})

    def kept(self):
        """The chats subscribed, as the server's folder has them."""
        with open(self.app.EVENTS.path) as f: subs = json.load(f)
        subs.pop("_revoked")
        return sorted(s["url"][-1] for s in subs.values())

    def test_what_ended_a_subscription_is_saved(self):
        """A restart brings none of them back."""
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

    def test_a_chat_that_subscribes_gets_what_already_waits(self):
        """At once, not five minutes after the last try, and once. A renewal sends nothing."""
        self.subscribe("a"); self.look(); self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event")
        self.subscribe("a"); self.look(); self.assertEqual(self.events, ["a"])
        self.subscribe("a", method="events/unsubscribe"); self.subscribe("b"); T.wait_for(lambda: self.events == ["a", "b"], "the waiting message")
        self.look(); self.assertEqual(self.events, ["a", "b"]); self.assertIn("hello", self.use("next_events"))
        self.subscribe("c"); self.look(); self.assertEqual(self.events, ["a", "b"])   # nothing waits

    def test_a_chat_connected_again_starts_with_no_subscription(self):
        """The same chat with a new sign-in: what it subscribed to with the old one ends, and it's told to subscribe anew. The same
        address may do that. Setting up again with the same sign-in ends nothing."""
        t = self.app.BOTS[BOT]; old = "it doesn't wake you any more"
        for agent in ("dot", "codex"):
            t.t_router_setup("chatgpt:x", agent=agent, take_over=True); self.app.EVENTS.revoked.clear(); self.subscribe("a"); mine = next(iter(self.app.EVENTS.subs.values()))["grant"]
            self.assertNotIn(old, t.t_router_setup("chatgpt:x", agent=agent, sign_in=mine)); self.assertEqual(self.kept(), ["a"])
            for _ in range(2): self.assertIn(old, t.t_router_setup("chatgpt:x", agent=agent, sign_in="new")); self.assertEqual(self.kept(), [])   # twice: Dots calls again for its picture
            self.assertIn("result", self.subscribe("a")); self.assertNotIn(old, t.t_router_setup("chatgpt:x", agent=agent, sign_in=mine)); self.assertEqual(self.kept(), ["a"])

    def test_a_chat_connected_again_that_only_asks_for_messages_is_told_to_set_up(self):
        """Dots says "I'm listening" and calls next_events, not router_setup: nothing would wake it. The messages stay for the setup."""
        t = self.app.BOTS[BOT]; ask = lambda who: t.next_events(lambda: None, chatgpt=True, sign_in=who)
        for agent in ("dot", "codex"):
            t.t_router_setup("chatgpt:x", agent=agent, take_over=True); self.app.EVENTS.revoked.clear(); self.subscribe("a"); mine = next(iter(self.app.EVENTS.subs.values()))["grant"]
            self.assertEqual(ask(mine), "NO ACTIONS"); self.dm(OWNER, "hello"); self.assertTrue(ask("new").startswith("ROUTER_NOT_SET_UP"))
            t.t_router_setup("chatgpt:x", agent=agent, sign_in="new"); self.assertIn("hello", ask("new"))   # its setup ended the old subscription
            self.subscribe("a"); self.assertEqual(ask(mine), "NO ACTIONS")

    def test_the_sign_in_is_never_the_models_say(self):
        self.subscribe("a"); self.use("router_setup", session_id="chat-a", sign_in="another"); self.assertEqual(self.kept(), ["a"])
        self.assertNotIn("ROUTER_NOT_SET_UP", self.use("next_events", sign_in="another"))

    def test_messages_nobody_picks_up_are_told_once(self):
        """However often their event is sent again, and after a restart too. A new message then gets the same note at once, instead
        of "typing". Once ChatGPT took them and answered, the next ones it misses are told again."""
        self.subscribe("a"); self.look(); self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event")
        t = self.app.BOTS[BOT]; clock = self.clock(self.app.Bot)
        def typing():
            """Whether the chat shows "typing" when it's next due."""
            n = len(self.tg.by(BOT, "sendChatAction")); t.R.messenger._REFRESHED.clear(); t.R.messenger.activity_tick(str(OWNER))
            return len(self.tg.by(BOT, "sendChatAction")) > n
        def notes(): return len([m for m in self.tg.by(BOT, "sendMessage") if "ChatGPT didn't pick up new messages" in m["text"]])
        def later(s): clock.ahead += s; self.look(); t._watchdog_tick()
        later(100); self.assertEqual(notes(), 0); self.assertTrue(typing())
        later(60); self.assertEqual(notes(), 1); self.assertFalse(typing())
        for n in (2, 3, 4):   # sent again, and missed again
            later(301); T.wait_for(lambda: len(self.events) == n, "the event again"); later(160); self.assertEqual(notes(), 1)
        self.dm(OWNER, "anyone?"); self.dm(OWNER, "hm"); self.assertEqual(notes(), 2); self.assertFalse(typing())   # at most once a minute
        t = self.restart(); self.look(); later(160); later(301); later(160); self.assertEqual(notes(), 2)
        self.assertIn("hello", self.use("next_events")); self.assertIsNone(t.away_note()); self.assertTrue(typing())
        self.assertIn("anyone?", self.use("next_events")); self.use("send", chat=str(OWNER), text="here"); self.assertIn("NO ACTIONS", self.use("next_events")); n = len(self.events)   # idle again
        self.dm(OWNER, "and now?"); T.wait_for(lambda: len(self.events) > n, "the next event"); self.assertTrue(typing())
        later(160); later(160); self.assertEqual(notes(), 3)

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

    def test_a_wrong_secret_is_refused_and_a_failed_event_sent_again_later(self):
        self.subscribe("a"); self.assertEqual(self.subscribe("a", secret="whsec_short")["error"]["code"], -32602)
        clock = self.clock(self.app.events.Events, by_hand=1)   # the first wait
        told = []; self.app.reports.listen(types.SimpleNamespace(event=lambda bot, kind, d: kind == "wake" and told.append((bot, d["try"], d["status"]))))
        self.codes["a"] = [500, 200]; self.dm(OWNER, "hello"); T.wait_for(lambda: self.events, "the event"); time.sleep(0.1)
        self.assertEqual(self.events, ["a"]); clock.turn(); T.wait_for(lambda: self.events == ["a", "a"], "the second try")
        T.wait_for(lambda: len(told) == 2, "its report"); self.assertEqual(told, [(BOT, 1, 500), (BOT, 2, 200)])

    def test_what_chatgpt_sends_along_is_reported_without_what_anyone_wrote(self):
        """Its answer to an event and what comes with the end of a subscription: the fields' names and a state, never a text, an id or a key."""
        told = []; self.app.reports.listen(types.SimpleNamespace(event=lambda bot, kind, d: told.append((bot, kind, d))))
        said = {"status": "ignored", "error": {"code": 4031, "type": "task_paused", "message": "hello from Dana"}, "user-8812": "x", "task_id": "abc", "user": 8812, "runs": []}
        self.answer = json.dumps(said).encode()
        self.subscribe("a"); self.dm(OWNER, "hello"); T.wait_for(lambda: [1 for t in told if t[1] == "wake"], "the event's report")
        self.assertEqual([(b, d["status"], d["answer"]) for b, kind, d in told if kind == "wake"], [(BOT, 200, {
            "status": "ignored", "error": {"code": 4031, "type": "task_paused", "message": "text (15)"}, "?": "text (1)", "task_id": "text (3)", "user": "number", "runs": []})])
        self.assertEqual(self.subscribe("a", method="events/unsubscribe", reason="paused", _meta={"openai/subject": "v1/Zx9", "openai/userLocation": {"city": "Haifa"}})["result"], {})
        ends = [d["line"] for _, kind, d in told if kind == "log" and "ended a subscription" in d.get("line", "")]
        self.assertEqual(ends, ['events: ChatGPT ended a subscription, and sent along {"reason": "paused", "_meta": {"openai/subject": "text (6)", "openai/userLocation": {"city": "text (5)"}}}'])
        for secret in ("Dana", "8812", "Zx9", "Haifa", "whsec_", "8.8.8.8"): self.assertNotIn(secret, json.dumps([d for _, kind, d in told if kind == "wake"] + ends))

    def test_the_shape_of_an_odd_answer(self):
        E = self.app.events
        self.assertIsNone(E._answer(b"")); self.assertEqual(E._answer(b"<html>"), "no JSON (6 bytes)"); self.assertEqual(E._answer(b"[" * 60000), "no JSON (60000 bytes)")
        self.assertEqual(E._answer(b'{"a": {"b": {"c": {"d": 1}}}}'), {"a": {"b": {"c": "object"}}})
        self.assertEqual(E.shape({"status": "Say hi to Dana", "reason": "sk1234", "code": 972501234567}), {"status": "text (14)", "reason": "text (6)", "code": "number"})


if __name__ == "__main__":
    unittest.main()
