"""Someone who isn't the bot's owner writes to it while its agent is being set up, or set up again. How the setup goes is
the owner's to hear: anyone else gets what they get from a bot that's set up, that it's private, and never "I'm ready"."""
import shutil, sys, unittest
from unittest import mock

import setups
from setups import BOT, OWNER

STRANGER, FRIEND = 60, 61
PRIVATE, NOTE, READY = "so I only chat with my owner here", "⏳", "🟢"


class TestSetupStrangers(setups.WebServer, unittest.TestCase):
    ENV = {"RELAY_SHARE": "1"}

    def bot(self, creator=OWNER):
        def fit_out(t): t.agent_fn, t.creator_fn = lambda: "Claude", lambda: creator
        self.accounts.fit_out = fit_out; self.n = 0
        self.t = self.app.start_telegram_bot(BOT, f"{BOT}:made-up"); self.t.setup_done.join(10); return self.t

    def writes(self, who, text="hi"):
        self.n += 1
        self.t.take_update({"update_id": self.n, "message": {"message_id": self.n, "date": 1, "text": text, "chat": {"id": who, "type": "private"}, "from": {"id": who, "first_name": "Bo"}}})

    def told(self, who): return [str(p.get("text") or p.get("rich_message")) for m in ("sendMessage", "sendRichMessage") for p in self.tg.by(BOT, m) if str(p["chat_id"]) == str(who)]
    def heard(self, who, *parts):
        """What this chat was told, in order: each message has the next of these parts."""
        said = self.told(who); self.assertEqual(len(said), len(parts), said)
        for text, part in zip(said, parts): self.assertIn(part, text)

    def set_up(self, session="session_A"): self.t.call_tool("router_setup", {"session_id": session}, None, "claude")
    def allow(self, who): a = self.t.R.access.load(); a["allowFrom"].append(str(who)); self.t.R.access.save(a)

    def test_before_the_setup(self):
        for agent in ("Claude", "Grok Bot", "Muse", "ChatGPT", None):
            with self.subTest(agent):
                self.bot().agent = agent; self.writes(OWNER); self.writes(STRANGER); self.writes(STRANGER, "hello?"); self.heard(OWNER, NOTE); self.heard(STRANGER, PRIVATE)
                self.app.stop_bot(BOT); shutil.rmtree(self.t.dir, ignore_errors=True); self.tg.calls.clear()

    def test_once_its_ready(self):
        self.bot(); self.writes(OWNER); self.writes(STRANGER); self.set_up(); self.heard(OWNER, NOTE, READY); self.heard(STRANGER, PRIVATE)
        self.writes(STRANGER); self.heard(STRANGER, PRIVATE)   # and not told the same again after the setup

    def test_while_it_reconnects(self):
        self.bot(); self.writes(OWNER); self.set_up(); self.t.reconnect(); self.writes(STRANGER); self.writes(OWNER); self.set_up("session_B")
        self.heard(STRANGER, PRIVATE); self.heard(OWNER, NOTE, READY, "⏳ Reconnecting", READY)

    def test_claude_duets_waker(self):
        """It's set up, and what wakes it isn't running yet: that's said to whoever waits."""
        self.bot(); self.writes(STRANGER); self.t.waker_note(); self.heard(STRANGER, PRIVATE); self.assertEqual(len(self.told(OWNER)), 1)

    def test_someone_the_owner_let_in(self):
        """They get answers once it's set up, so they hear how that goes."""
        self.bot(); self.allow(FRIEND); self.writes(FRIEND); self.set_up(); self.heard(FRIEND, NOTE, READY)
        self.t.reconnect(); self.writes(FRIEND); self.set_up("session_B"); self.heard(FRIEND, NOTE, READY, "⏳ Reconnecting", READY)

    def test_a_bot_whose_owner_isnt_known(self):
        """Who writes first becomes its owner, so they're told."""
        self.bot(creator=None); self.writes(STRANGER); self.set_up(); self.heard(STRANGER, NOTE, READY)

    def test_where_others_ask_for_a_pairing_code(self):
        """It isn't private there: they get their code once it's set up, and nothing before."""
        self.bot(); a = self.t.R.access.load(); a["dmPolicy"] = "pairing"; self.t.R.access.save(a)
        self.writes(STRANGER); self.set_up(); self.heard(STRANGER); self.writes(STRANGER); self.heard(STRANGER, "Pairing code")

    def test_with_the_pointers_off(self):
        self.bot(); off = mock.patch.object(sys.modules["server.apps.share"], "ON", False); off.start(); self.addCleanup(off.stop)
        self.writes(STRANGER); self.set_up(); self.heard(STRANGER)


if __name__ == "__main__":
    unittest.main()
