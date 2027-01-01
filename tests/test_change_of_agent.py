"""A bot whose agent goes, or is picked again: what the start asks of the bot (Bot.reconnect, Bot.disconnect) and what the people
who write to it see meanwhile."""
import json, time, unittest

import setups
from inside import Routine, wait_for
from setups import BOT, CLAIM, OWNER


class TestSessions(setups.OwnBot, unittest.TestCase):
    def bot_says(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER)]

    def next(self, wait_s=2): return self.call("next_events", wait_s=wait_s, mcp_tool_timeout="2400000")

    def test_picked_again_while_its_session_is_gone(self):
        t = self.set_up(); self.dm(OWNER, "hello"); self.assertIn("ANSWER", self.next())
        t.last_poll = time.time() - 3600; t._watchdog_tick(); t.last_poll = time.time(); t._watchdog_tick()   # down, and back
        t.last_poll = time.time() - 3600; t._watchdog_tick(); before = len(self.bot_says()); self.assertTrue(self.bot_says()[-1].startswith("⚠️"))
        t.waiting.add("77")   # someone who was told before the first setup
        t.reconnect(); self.assertTrue(t.reconnecting()); self.assertEqual(t.waiting, set())
        self.assertIn("reconnecting…", t.status()); self.assertEqual(t.router_state()[0], "free")
        # the old session isn't reported while a new one is on its way. DMs are kept, and the chat is told once what's going on
        t._watchdog_tick(); self.dm(OWNER, "are you there?"); self.dm(OWNER, "hi again")
        said = self.bot_says()[before:]; self.assertEqual(len(said), 1, said); self.assertTrue(said[0].startswith("⏳ Reconnecting Claude to me."), said)
        # the new one: "I'm ready" once more, no "back", and it gets the messages from the gap
        self.call("router_setup", session_id="session_B"); self.assertFalse(t.reconnecting())
        self.assertEqual(self.bot_says()[before:].count("🟢 I'm ready. Claude is listening: say hi!"), 1)
        t._watchdog_tick(); out = self.next(); self.assertIn("are you there?", out); self.assertIn("hi again", out); t._watchdog_tick()
        self.assertFalse([m for m in self.bot_says()[before:] if m.startswith(("⚠️", "✅"))], self.bot_says())
        t.last_poll = time.time() - 3600; t._watchdog_tick(); self.assertIn("https://claude.ai/code/session_B", self.bot_says()[-1])   # watched as usual

    def test_a_new_session_isnt_down_before_its_first_listen(self):
        """The last one stopped long ago, and nobody picked the bot again: a new session just sets itself up."""
        t = self.set_up(); self.next(1); t.last_poll = time.time() - 3600; t.watch = {"since": time.time() - 3600}
        self.call("router_setup", session_id="session_C"); t._watchdog_tick(); self.assertFalse([m for m in self.bot_says() if m.startswith("⚠️")])

    def test_a_new_session_says_how_long_it_can_wait(self):
        """Its app may cut a long call off, so it's asked for its limit before its first one."""
        t = self.set_up(); self.assertAlmostEqual(t.R.state.read_json("client_timeout.json")["router_since"], time.time(), delta=60)
        self.assertTrue(self.call("next_events", wait_s=1).startswith("CHECK_TIMEOUT")); self.assertEqual(self.next(1), "NO ACTIONS")

    def test_the_same_session_that_was_told_down(self):
        """Its next listen is its setup's: no "back" on top of "I'm ready", also when it never sets up again."""
        t = self.set_up(); self.next(1); t.last_poll = time.time() - 3600; t._watchdog_tick(); n = len(self.bot_says())
        t.reconnect(); self.assertNotIn("back_pending", t.R.router.config_()); self.assertEqual(t.R.router.config_()["down_alerted"], "session_A")
        t.reconnected(); t.last_poll = time.time(); t._watchdog_tick(); self.assertEqual(len(self.bot_says()), n)

    def test_the_same_session_picked_again_is_watched_again(self):
        """Told down, then signed in again and set up by the same session: it isn't down before its first listen, and its
        next outage is told, as is its return."""
        t = self.set_up(); self.next(1)
        def gone(): t.last_poll = time.time() - 3600; t.watch = {"since": time.time() - 3600}; t._watchdog_tick()
        for told_down in (True, False):   # also when nobody was told before the sign-in
            with self.subTest(told_down=told_down):
                if told_down: gone(); self.assertTrue(self.bot_says()[-1].startswith("⚠️"))
                else: t.last_poll = time.time() - 3600
                t.reconnect(); before = len(self.bot_says()); self.call("router_setup", session_id="session_A"); t._watchdog_tick()
                self.next(1); t._watchdog_tick(); said = self.bot_says()[before:]
                self.assertEqual([m[:12] for m in said], ["🟢 I'm ready."[:12]], said)
                gone(); t._watchdog_tick(); said = self.bot_says()[before + 1:]
                self.assertEqual(len(said), 1, said); self.assertIn("https://claude.ai/code/session_A", said[0])
                self.next(1); t._watchdog_tick(); self.assertEqual(len(self.bot_says()), before + 2)
                self.assertEqual(self.owner_sees("🟢", "⚠️")[-1], "🟢 I was disconnected, and now I'm connected again. All good.")

    def test_a_session_that_takes_its_bot_back_is_watched_again(self):
        """Told down, replaced by another session, then set up again: its next outage is told."""
        t = self.set_up(); self.next(1); t.last_poll = time.time() - 3600; t._watchdog_tick()
        self.call("router_setup", session_id="session_B"); self.call("router_setup", session_id="session_A", take_over=True); self.next(1)
        before = len(self.bot_says()); t.last_poll = time.time() - 3600; t._watchdog_tick()
        said = self.bot_says()[before:]; self.assertEqual(len(said), 1, said); self.assertIn("session_A", said[0])

    def test_a_muse_takes_a_bot_that_runs(self):
        """What comes next is kept for its hooks, without a restart."""
        t = self.set_up(); t.muse.activate(); self.dm(OWNER, "for the Muse"); self.assertEqual(len(t.muse.S.pending(t.muse.S.LANE)), 1)

    def test_disconnected(self):
        """Its session's open call ends, and nobody runs the bot. Its owner stays."""
        t = self.set_up(); self.next(1); self.assertIn("listening", t.status())
        polled = t.last_poll; call = self.open("next_events", wait_s=30, mcp_tool_timeout="2400000")
        wait_for(lambda: t.last_poll > polled, "the call to wait"); t.waiting.add("77")   # its first ping comes before it waits
        t0 = time.time(); t.disconnect(); call.text(); self.assertLess(time.time() - t0, 15)
        self.assertEqual((t.agent, t.ready(), t.waiting, t.owner()), (None, False, set(), str(OWNER))); self.assertEqual(t.status(), "no agent connected yet")


class TestMuse(setups.OwnBot, unittest.TestCase):
    AGENT = "muse"

    def test_a_muse_that_was_disconnected_gets_nothing_more(self):
        """What comes waits for the next agent instead, and the old hook's bell is gone."""
        self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]; wait_for(t.muse.active, "the Muse on"); bell = t.muse.bell
        self.assertEqual(t.R.events.EMIT_SINK, t.muse.deliver); self.assertIsNotNone(self.app._bell_bot(bell))
        t.disconnect(); self.assertFalse(t.muse.active()); self.assertIsNone(self.app._bell_bot(bell)); self.assertIsNone(t.muse.bell)
        self.assertEqual(t.R.events.EMIT_SINK, t.R.tools.event_sink)


class TestGrokBot(setups.OwnBot, unittest.TestCase):
    AGENT, ENV = "grokbot", {"RELAY_DIRECT_ALLOW_HTTP": "1"}

    def setUp(self):
        super().setUp(); self.hook = Routine(); self.addCleanup(self.hook.shutdown)
        self.dm(OWNER, "/start claim_" + CLAIM); self.set_routine()

    def set_routine(self): self.call("webhook_key"); self.assertIn("ok", self.call("set_router_webhook", url=self.hook.url))

    def test_picked_again_it_is_free_until_its_new_routine(self):
        t = self.app.BOTS[BOT]; ready = lambda: sum(m["text"].startswith("🟢 I'm ready.") for m in self.tg.by(BOT, "sendMessage"))
        self.assertIn('"state": "live"', self.call("bots")); self.assertEqual(ready(), 1)
        t.reconnect(); self.assertIn('"state": "free"', self.call("bots")); self.assertEqual(ready(), 1)
        self.set_routine(); self.assertIn('"state": "live"', self.call("bots")); self.assertEqual(ready(), 2)   # and it says so again

    def test_a_grok_build_chat_takes_it_over_and_gives_it_back(self):
        """They share a connector. The bot takes the new agent's name, also under a start that does nothing about it, and its
        messages go to the new one only."""
        t = self.app.BOTS[BOT]; name = lambda: self.tg.by(BOT, "setMyName")[-1]["name"]
        def listen():
            for _ in range(2): out = self.call("listen", chat_id="bc-1", take_over=True)   # the first says what to tell the person
            self.assertTrue(out.startswith("LISTENING"), out[:200]); self.assertEqual((t.agent, name()), ("Grok Build", "Grok Build"))
        with t.grok._edit() as g: g["held_from"] = 1   # messages waited for an old routine: the chat gets them now, not the next routine
        listen(); self.assertNotIn("held_from", t.grok._load()); self.dm(OWNER, "for the chat"); self.assertIn("for the chat", self.call("messages")); self.assertEqual(self.hook.posts, [])
        self.assertFalse(t.grok.active()); self.assertIsNone(t.grok.P.WEBHOOK); self.assertNotIn("webhook", t.R.router.config_())
        self.call("identity", name="Nova"); self.assertEqual((t.agent, name()), ("Grok Bot", "Nova"))   # Grok Bot sets it up again, its name first
        listen(); self.set_routine(); self.assertEqual((t.agent, name()), ("Grok Bot", "Grok Bot")); self.assertTrue(self.call("messages").startswith("STOP"))
        self.dm(OWNER, "for the routine"); wait_for(lambda: self.hook.posts, "the routine's wake"); self.assertIn("for the routine", json.loads(self.hook.posts[-1][1])["answer"])


if __name__ == "__main__":
    unittest.main()
