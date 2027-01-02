"""A ChatGPT chat on Instant can't subscribe to a bot's messages, so nothing would ever wake it. Its calls look like Dots' by their
User-Agent, and were taken for them: the bot never got ready, and its owner was sent to Dots, which they may not use."""
import json, sys, unittest, unittest.mock

import inside as T
import setups
from setups import BOT, CODEX_UA, DOT_UA, OWNER

READY, MISSING = "🟢 I'm ready. ", "⚠️ Dots is connected, but new messages to this bot don't reach it yet"
SUBSCRIBE = {"name": "bot.inbox", "delivery": {"mode": "webhook", "url": "https://8.8.8.8/a", "secret": "whsec_" + "MDEy" * 8}}

# What came in _meta with the real ones' calls, 2 January 2027 (the values are made up): a chat on Instant, and Dots
INSTANT = {"openai/userAgent": "Mozilla/5.0 (Macintosh) Chrome/159", "openai/locale": "en-US", "openai/userLocation": {"country": "US"}, "timezone": "UTC",
           "timezone_offset_minutes": 0, "openai/subject": "s", "openai/session": "v1/x", "openai/organization": "o"}
DOTS = {"progressToken": 1, "callId": "c", "sessionId": "s", "windowId": "w", "itemId": "i", "traceparent": "t", "tracestate": "t",
        "openai/userLocation": {"country": "US"}, "openai/subject": "s", "openai/request_id": "r", "openai/session": "v1/x", "openai/organization": "o"}
REFUSED, WORK = "ON_INSTANT: ", "Is it on Medium already? Then choose **Work** at the top of ChatGPT.\n"
TELLS = "👉 Click **Instant** next to the message box, and choose **Medium** (or higher). Then send this here:\n```\nStart Switchboard\n```"


class TestInstant(setups.OwnBot, unittest.TestCase):
    AGENT = "chatgpt"

    def setUp(self):
        super().setUp(); self.dm(OWNER, "/start claim_" + setups.CLAIM); self.events = []; self.app.EVENTS.post = self.chatgpt
        self.clock = T.Clock(sys.modules["server.bot"]); self.t = self.app.BOTS[BOT]; self.tg.calls.clear()

    def chatgpt(self, url, secret, sid, msg_id, body, timeout=10):
        """ChatGPT's side of the events: it takes them all, and echoes the challenge."""
        b = json.loads(body)
        if b.get("type") == "verification": return 200, json.dumps({"challenge": b["challenge"]}).encode()
        self.events.append(b["data"].get("answer") or b["data"]["summary"]); return 200, b""
    def use(self, ua, meta, tool, **a):
        r = self.mcp("tools/call", {"name": tool, "arguments": a, "_meta": meta}, ua)["result"]; self.assertFalse(r.get("isError"), r); return r["content"][0]["text"]
    def instant(self, tool="router_setup", **a): return self.use(DOT_UA, INSTANT, tool, **(a or {"session_id": "e7q2nm"}))
    def medium(self, tool="router_setup", **a): return self.use(CODEX_UA, DOTS, tool, **(a or {"session_id": "e7q2nm"}))
    def subscribes(self): self.assertIn("result", self.mcp("events/subscribe", {**SUBSCRIBE, "arguments": {"bot": "@bot" + BOT}}))
    def said(self): return [m["text"] for m in self.tg.by(BOT, "sendMessage") if m["chat_id"] == str(OWNER) and m["text"].startswith(("🟢", "⚠️", "✅", "⏳"))]
    def runs(self): return self.t.R.router.config_().get("session_id"), self.t.chatgpt_kind()
    def later(self, s): self.clock.ahead += s; self.t._watchdog_tick(); self.t._watchdog_tick()

    def test_its_person_hears_what_to_change_and_then_it_works(self):
        out = self.instant(); self.assertTrue(out.startswith(REFUSED), out); self.assertIn(TELLS, out)
        self.assertNotIn("LISTEN", out); self.assertNotIn("PICTURE", out); self.assertEqual(self.runs(), (None, None)); self.assertEqual(self.tg.by(BOT, "setMyName"), [])   # it's nobody's yet, not Dots'
        self.later(300); self.assertEqual(self.said(), [])   # no word of Dots
        self.t.connect_note = ""; self.t.noted.clear()   # as on the hosted service
        self.dm(OWNER, "hello?"); self.assertIn("in ChatGPT, open a chat on Medium or higher (or Dots) and say:\nStart Switchboard\n", self.said()[-1])
        out = self.medium(); self.assertTrue(out.startswith("RUNNING @bot3001"), out); self.assertIn("LISTEN", out); self.subscribes()   # the same chat, with its level changed
        self.assertEqual(self.runs(), ("chatgpt:e7q2nm", "codex")); self.assertEqual([x for x in self.said() if x.startswith("🟢")], [READY + "ChatGPT is listening: say hi!"])

    def test_it_takes_no_bot_from_the_chat_that_runs_it(self):
        self.medium(session_id="k7f3qz"); self.subscribes()
        for more in ({}, {"bot": "@bot" + BOT}, {"take_over": True}): self.assertTrue(self.instant(session_id="e7q2nm", **more).startswith(REFUSED))
        self.assertEqual(self.runs(), ("chatgpt:k7f3qz", "codex")); self.assertTrue(self.t.events_on())

    def test_a_chat_that_listens_goes_on_when_it_is_changed_to_instant(self):
        """ChatGPT still runs its events on the level they were made with (seen 2 January 2027), so nothing is wrong."""
        self.medium(); self.subscribes(); out = self.instant(); self.assertTrue(out.startswith("ALREADY_RUNNING @bot3001: "), out); self.assertNotIn("LISTEN", out)
        self.assertEqual(self.runs(), ("chatgpt:e7q2nm", "codex")); self.assertTrue(self.t.events_on()); self.assertNotIn(REFUSED, self.instant("next_events", bot="@bot" + BOT))
        with self.app.EVENTS.lock: self.app.EVENTS.subs.clear()   # it ended: now this chat can't listen again on Instant
        self.assertTrue(self.instant().startswith(REFUSED)); self.assertEqual(self.runs(), ("chatgpt:e7q2nm", "codex"))

    def test_continue_in_a_chat_on_instant(self):
        """The messages that wait are handed over, and it hears that the next ones won't reach it. It isn't kept waiting for them."""
        self.medium(); self.dm(OWNER, "hello PLUM-1"); out = self.instant("next_events", bot="@bot" + BOT, wait_s=90)
        self.assertIn("PLUM-1", out); self.assertIn(TELLS, out); self.assertNotIn("NOT_SUBSCRIBED", out)

    def test_dots_is_still_dots(self):
        out = self.use(DOT_UA, DOTS, "router_setup", session_id="dot", name="Pip"); self.assertTrue(out.startswith("RUNNING @bot3001"), out); self.assertIn("LISTEN", out)
        self.assertEqual(self.runs(), ("chatgpt:dot", "dot")); self.later(61); self.assertTrue(self.said()[-1].startswith(MISSING))
        for meta in ({}, None, [], {**INSTANT, **DOTS}): self.assertEqual(self.app.chatgpt_kind(DOT_UA, meta), "dot", meta)   # nothing that says otherwise: Dots, as before
        self.assertEqual(self.app.chatgpt_kind(DOT_UA, INSTANT), "chat"); self.assertEqual(self.app.chatgpt_kind(CODEX_UA, INSTANT), "codex")

    def test_medium_did_not_help(self):
        """An account that still has ChatGPT's separate Work mode: its plain chat is no better on Medium. Asked again, it hears of Work too."""
        self.assertNotIn(WORK, self.instant()); out = self.instant(); self.assertTrue(out.startswith(REFUSED)); self.assertIn(WORK, out); self.assertEqual(out.count("```"), 2)
        again = self.app.CANT_LISTEN; (who,) = again; again[who] -= 3601; self.assertNotIn(WORK, self.instant())   # another day, another chat

    def test_the_model_cannot_say_which_chat_it_is(self):
        self.assertTrue(self.instant(session_id="e7q2nm", agent="codex").startswith(REFUSED)); self.assertNotIn("TypeError", self.medium("next_events", bot="@bot" + BOT, wait_s=1, plain=True))

    def test_a_bot_that_was_taken_for_dots_before(self):
        """Set up from a chat on Instant by the version before: its owner isn't sent to Dots any more, and gets it working in that chat."""
        self.t.t_router_setup("chatgpt:e7q2nm", agent="dot"); self.later(61); said = self.said()[-1]
        self.assertTrue(said.startswith("⚠️ New messages to this bot don't reach ChatGPT yet: a chat on Instant can't listen for them."), said); self.assertNotIn("Dots", said)
        sent = self.tg.by(BOT, "sendMessage")[-1]; (code,) = json.loads(sent["entities"]); raw = sent["text"].encode("utf-16-le")
        self.assertEqual(raw[2 * code["offset"]:2 * (code["offset"] + code["length"])].decode("utf-16-le"), "Start Switchboard")   # one tap copies it
        self.dm(OWNER, "hello PLUM-2"); self.assertIn("RUNNING @bot3001", self.medium()); self.subscribes(); T.wait_for(lambda: self.events, "what waited"); self.assertIn("PLUM-2", self.events[0])
        self.assertEqual(self.runs(), ("chatgpt:e7q2nm", "codex"))

    def test_its_owner_was_sent_to_dots_before(self):
        """The version before told them so. They hear once what really helps, in a new message that takes the old one's place."""
        sent = lambda: [m for m in self.tg.by(BOT, "sendMessage") if m["chat_id"] == str(OWNER)]
        bot = sys.modules["server.bot"]; self.t.t_router_setup("chatgpt:e7q2nm", agent="dot")
        with unittest.mock.patch.object(bot, "INSTANT_NOTE", bot.DOT_NOT_SUBSCRIBED_NOTE): self.later(61)
        with self.t.R.state.editing(bot.READY_FILE) as r: self.assertTrue(r.pop("instant_told"))   # that version didn't write it
        self.assertIn("open Dots", self.said()[-1]); n = len(sent())
        self.later(61); self.assertEqual(len(sent()), n + 1); self.assertTrue(self.said()[-1].startswith("⚠️ New messages to this bot don't reach ChatGPT yet"))
        self.assertEqual(len(self.tg.by(BOT, "deleteMessage")), 1)
        self.later(3600); self.assertEqual(len(sent()), n + 1)
        self.t.t_router_setup("chatgpt:dot", agent="dot"); self.later(61); self.assertIn("open Dots", self.said()[-1])   # Dots itself is told of Dots, once
        n = len(sent()); self.later(3600); self.assertEqual(len(sent()), n)


if __name__ == "__main__": unittest.main()
