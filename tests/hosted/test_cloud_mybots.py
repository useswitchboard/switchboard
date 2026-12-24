"""Switchboard Cloud, offline: the manager bot's /mybots. An owner sees each bot's status and can disconnect its
agent (every sign-in for it stops working), make it private in Telegram, or delete what Switchboard keeps for it.
Nobody else can do any of it. Its set-up is hosted_setups.OneBot: a bot created, signed in, claimed, router up."""
import json, os, sys, threading, time, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

STRANGER = 70


class TestMyBots(hosted_setups.OneBot, unittest.TestCase):
    def tap(self, uid, data): return signin.tap(self.base, self.tg, uid, data)

    def edits(self, uid): return [p for p in self.tg.by("1000", "editMessageText") if p["chat_id"] == str(uid)]

    def last_edit(self, uid):
        e = self.edits(uid); self.assertTrue(e, "no edit"); return e[-1]["text"], json.loads(e[-1].get("reply_markup", "{}"))

    def test_mybots_lists_status(self):
        self.set_up()
        signin.say(self.base, self.tg, OWNER, "/mybots")
        T._until(lambda: any(m.startswith("Your bots:") for m in self.to_manager(OWNER)))
        text = [m for m in self.to_manager(OWNER) if m.startswith("Your bots:")][-1]
        self.assertIn(f"@bot{BOT}: Claude listening 🟢", text)
        self.tap(OWNER, f"m:bot:{BOT}")
        text, kb = self.last_edit(OWNER)
        self.assertIn("🔓 Anyone can open it.", text)
        labels = [b["text"] for row in kb["inline_keyboard"] for b in row]
        self.assertEqual(labels, ["🔌 Disconnect Claude", "🔒 Make private", "🗑 Delete my data", "« All bots"])

    def test_stranger_cant_manage(self):
        t, tok = self.set_up()
        for verb in ("dis!", "del!", "priv"): self.tap(STRANGER, f"m:{verb}:{BOT}")
        said = [p.get("text") for p in self.tg.by("1000", "answerCallbackQuery")]
        self.assertEqual(said.count("That bot isn't yours."), 3)
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok}"), (str(OWNER), BOT))
        self.assertIn(BOT, self.app.BOTS); self.assertTrue(t.ready())
        self.assertEqual(self.tg.by("1000", "setManagedBotAccessSettings"), [])

    def test_disconnect(self):
        t, tok = self.set_up()
        self.tap(OWNER, f"m:dis:{BOT}")
        self.assertTrue(self.last_edit(OWNER)[0].startswith("Disconnect Claude from"))
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok}"), (str(OWNER), BOT))   # asking isn't doing
        self.call(tok, "next_events", wait_s=1, mcp_tool_timeout="2400000"); polled = t.last_poll; said = []
        loop = threading.Thread(target=lambda: said.append(self.call(tok, "next_events", wait_s=30))); loop.start()
        T._until(lambda: t.last_poll > polled)
        self.tap(OWNER, f"m:dis!:{BOT}")
        loop.join(5); self.assertTrue(said and said[0].startswith("SUPERSEDED"), said)   # its open call ends at once
        self.assertIsNone(self.app.AUTH.check(f"Bearer {tok}"))
        self.assertEqual(T._post(f"{self.base}/mcp", b"{}", {"Authorization": f"Bearer {tok}"})[0], 401)
        self.assertFalse(t.ready()); self.assertIsNone(self.app.AUTH.agent_of(BOT))
        self.assertEqual(t.owner(), str(OWNER))   # still theirs
        text, kb = self.last_edit(OWNER)
        self.assertIn("🔌 Claude is disconnected", text); self.assertIn("no agent connected yet", text)
        self.assertNotIn("🔌 Disconnect Claude", json.dumps(kb, ensure_ascii=False))
        # connecting again works
        tok2 = self.login(OWNER)
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok2}"), (str(OWNER), BOT))

    def test_a_muses_bot_goes_to_claude(self):
        """Disconnected from Muse, it's nobody's: it says so. Then Claude's: what comes in waits for Claude, not for Muse's hooks."""
        logs = []; signin.log_to(self.app, lambda *a: logs.append(" ".join(str(x) for x in a)))
        signin.sign_in(self.base, self.tg, OWNER, BOT, "muse")
        T._until(lambda: any("new bot onboarded" in l for l in logs)); self.assertTrue(self.app.BOTS[BOT].muse.active())
        says = lambda uid: [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(uid)]
        self.dm(77, "hi"); self.assertTrue(says(77)[0].startswith("⏳ Connecting Muse to me."))
        self.tap(OWNER, f"m:dis!:{BOT}")
        self.dm(78, "hi"); self.assertTrue(says(78)[0].startswith("⏳ I'm not set up yet."))
        tok = self.login(OWNER); self.call(tok, "router_setup", session_id="session_A")
        self.dm(OWNER, "for Claude"); self.assertIn("for Claude", self.call(tok, "next_events", wait_s=5, mcp_tool_timeout="2400000"))
        self.assertIn("🟢 I'm ready. Claude is listening: say hi!", says(78)); self.assertEqual(len(says(77)), 1)   # 77 waited for Muse

    def test_disconnecting_ends_what_was_on_its_way(self):
        """A code an app hasn't traded yet, an approved sign-in whose page hasn't come back, and another agent's request for the
        bot: disconnected (or its data deleted), none of them connects it again."""
        self.set_up()
        other = signin.sign_in(self.base, self.tg, OWNER, "3002")["access"]
        T._until(lambda: "3002" in self.app.BOTS and self.app.BOTS["3002"].username)
        request = json.loads(self.call(other, "add_bot", bot=f"@bot{BOT}")[len("CONFIRM "):])["request"]
        def approve():
            lg = signin.open_page(self.base); signin.say(self.base, self.tg, OWNER, f"/start login_{lg['nonce']}")
            for verb in ("ok", "go"): self.tap(OWNER, f"{verb}:{lg['nonce']}:{BOT}")
            return lg
        traded_late, page_away = approve(), approve()
        code = signin.approved(self.base, traded_late)[1]
        self.tap(OWNER, f"m:dis!:{BOT}")
        self.assertEqual(signin.trade(self.base, traded_late, code), (400, {"error": "invalid_grant"}))
        self.assertEqual(signin.poll(self.base, page_away), {"status": "expired"})
        self.assertEqual(self.tap(OWNER, f"add:{request}"), "This request has expired. Ask your agent again.")
        self.assertIsNone(self.app.AUTH.agent_of(BOT))

    def test_private_keeps_the_people_allowed(self):
        t, _ = self.set_up()
        a = t.R.access.load(); a["allowFrom"] = list(a.get("allowFrom") or []) + ["77"]; t.R.access.save(a)
        self.tap(OWNER, f"m:priv:{BOT}")
        p = self.tg.by("1000", "setManagedBotAccessSettings")[-1]
        self.assertEqual((p["user_id"], p["is_access_restricted"], json.loads(p["added_user_ids"])), (BOT, "true", [77]))
        self.assertIn("is private", self.last_edit(OWNER)[0])
        self.tap(OWNER, f"m:pub:{BOT}")
        p = self.tg.by("1000", "setManagedBotAccessSettings")[-1]
        self.assertEqual(p["is_access_restricted"], "false"); self.assertNotIn("added_user_ids", p)

    def test_delete_my_data(self):
        t, tok = self.set_up()
        self.tap(OWNER, f"m:del:{BOT}")
        self.assertIn(BOT, self.app.BOTS)   # asking isn't doing
        self.tap(OWNER, f"m:del!:{BOT}")
        T._until(lambda: BOT not in self.app.BOTS)
        self.assertIsNone(self.app.AUTH.creator(BOT)); self.assertIsNone(self.app.AUTH.check(f"Bearer {tok}"))
        self.assertTrue(t.stopped)
        self.assertFalse(os.path.exists(os.path.join(self.app.BASE, "bots", BOT)))
        self.assertTrue(self.last_edit(OWNER)[0].startswith("🗑 Done"))
        signin.say(self.base, self.tg, OWNER, "/mybots")
        T._until(lambda: any(m.startswith("You have no Switchboard bots") for m in self.to_manager(OWNER)))


if __name__ == "__main__":
    unittest.main()
