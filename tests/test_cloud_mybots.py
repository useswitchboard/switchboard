"""Switchboard Cloud, offline: the manager bot's /mybots. An owner sees each bot's status and can disconnect its
agent (every sign-in for it stops working), make it private in Telegram, or delete what Switchboard keeps for it.
Nobody else can do any of it. Uses test_cloud_managed_changes' set-up: a bot created, signed in, claimed, router up."""
import json, os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402
import test_cloud_managed_changes as MC   # noqa: E402
BOT, OWNER = MC.BOT, MC.OWNER

STRANGER = 70


class TestMyBots(MC.TestManagedBotChanges):
    test_new_bot_is_onboarded_once = test_new_token = test_new_owner = None   # those run in their own module

    def tap(self, uid, data):
        self.mgr({"callback_query": {"id": f"q{self.n}", "data": data, "from": {"id": uid},
                                     "message": {"chat": {"id": uid}, "message_id": 42}}})

    def edits(self, uid): return [p for p in self.tg.by("1000", "editMessageText") if p["chat_id"] == str(uid)]

    def last_edit(self, uid):
        e = self.edits(uid); self.assertTrue(e, "no edit"); return e[-1]["text"], json.loads(e[-1].get("reply_markup", "{}"))

    def test_mybots_lists_status(self):
        self.set_up()
        self.mgr({"message": {"chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER}, "text": "/mybots"}})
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
        self.assertIn(BOT, self.app.TENANTS); self.assertTrue(t.ready())
        self.assertEqual(self.tg.by("1000", "setManagedBotAccessSettings"), [])

    def test_disconnect(self):
        t, tok = self.set_up()
        self.tap(OWNER, f"m:dis:{BOT}")
        self.assertTrue(self.last_edit(OWNER)[0].startswith("Disconnect Claude from"))
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok}"), (str(OWNER), BOT))   # asking isn't doing
        self.tap(OWNER, f"m:dis!:{BOT}")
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
        self.assertIn(BOT, self.app.TENANTS)   # asking isn't doing
        self.tap(OWNER, f"m:del!:{BOT}")
        T._until(lambda: BOT not in self.app.TENANTS)
        self.assertIsNone(self.app.AUTH.creator(BOT)); self.assertIsNone(self.app.AUTH.check(f"Bearer {tok}"))
        self.assertTrue(t.stopped)
        self.assertFalse(os.path.exists(os.path.join(self.app.BASE, "bots", BOT)))
        self.assertTrue(self.last_edit(OWNER)[0].startswith("🗑 Done"))
        self.mgr({"message": {"chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER}, "text": "/mybots"}})
        T._until(lambda: any(m.startswith("You have no Switchboard bots") for m in self.to_manager(OWNER)))


if __name__ == "__main__":
    unittest.main()
