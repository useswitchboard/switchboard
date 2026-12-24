"""Bot.keep_state: the nine places in the core where a change must outlive a crash call it, and what that means is the
start's choice (the hosted server's: a copy to the database). A bot whose start sets nothing does the same work and saves
nowhere. Uses the fakes; never a real token."""
import os, sys, tempfile, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_whatsapp import FakeWhatsApp  # noqa: E402
from inside import FakeTG, load_app  # noqa: E402
import setups  # noqa: E402


class TestKeepState(unittest.TestCase):
    def setUp(self):
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        self.tg, self.wa = FakeTG(), FakeWhatsApp(hold=0.3)
        self.addCleanup(self.tg.shutdown); self.addCleanup(self.wa.shutdown)
        env = {k: v for k, v in saved.items() if not k.startswith(("TELEGRAM_", "WHATSAPP_", "RELAY_", "CLOUD_", "DATABASE_", "RENDER_"))}
        env.update(TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}", WHATSAPP_API_BASE=self.wa.base,
                   CLOUD_STATE_DIR=tempfile.mkdtemp(), RELAY_CA_BUNDLE="/nonexistent", RELAY_SHARE="0",
                   CLOUD_KEY_SECRET="a-test-secret-of-32-characters!!")
        os.environ.clear(); os.environ.update(env)

    def places(self, keep=None):
        """Two new bots, one in each app, with nothing set (or only keep_state: keep(bot) makes it), taken through the
        nine places. Yields each place's (name, bot, what it does, whether that's done)."""
        app = load_app("cloud_app_keep_state")
        key = self.wa.agent(777, name="Ann")
        t = app.TelegramBot("3001", "3001:token-of-3001", tempfile.mkdtemp(), lambda *a: None)
        w = app.WhatsAppBot("wa777", [key], tempfile.mkdtemp(), lambda *a: None)
        for bot in (t, w):
            if keep: bot.keep_state = keep(bot)
        self.saving = setups.Saving(); app.hand_in(setups.Accounts(), self.saving)   # there's somewhere to save: only a bot whose start asks for it does
        w.H.say = lambda *a: None   # nothing has reached it through WhatsApp, so there is nowhere to send to
        st, kid = t.R.state, w.Wa.key_id(key)
        router = lambda: st.read_json(st.ROUTER, {})
        rejected = lambda: w.H.key_state(kid).get("rejected_at")

        out = []
        yield ("a routing tool", t, lambda: out.append(t.call_tool("webhook_key", {}, None, "grokbot")), lambda: out[0].startswith("KEY "))

        def down():
            with st.editing(st.ROUTER) as r: r["session_id"] = "session_x"
            t.watch["since"] = 0; t._watchdog_tick()
        yield ("the router is down", t, down, lambda: router().get("down_alerted") == "session_x")

        def back():
            t.last_poll = time.time(); t._watchdog_tick()
        yield ("the router is back", t, back, lambda: "down_alerted" not in router())

        def reject():
            w.H.loop = lambda *a, **k: "invalid"; w._run_loop(key)
        yield ("a rejected key", w, reject, rejected)
        yield ("accepted again", w, lambda: w._accepted(kid), lambda: not rejected())

        yield ("the owner's first message", w, lambda: w._intercept("777", {"from": "user:1", "type": "text", "text": {"body": "hi"}}, "Ann"),
               lambda: w.owner() == "user:1")

        yield ("Muse's own memory", t, lambda: t.muse.set_own_memory(True), lambda: t.muse.own_memory)
        yield ("Muse on", t, t.muse.activate, t.muse.active)
        yield ("a Muse command", t, lambda: t.muse.command("hooks", []), t.muse.ready)

    def test_with_nothing_set_they_work_and_save_nowhere(self):
        for name, bot, do, done in self.places():
            with self.subTest(name):
                do(); self.assertTrue(done())
        self.assertEqual(self.saving.asked, [])

    def test_each_asks_the_start_once_its_change_is_on_disk(self):
        kept = []
        for name, bot, do, done in self.places(lambda bot: lambda: kept.append(bot.id)):
            with self.subTest(name):
                del kept[:]; do(); self.assertEqual(kept, [bot.id]); self.assertTrue(done())


if __name__ == "__main__": unittest.main()
