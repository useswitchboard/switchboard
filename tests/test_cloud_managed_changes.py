"""Switchboard Cloud, offline: Telegram sends the manager bot a managed_bot update when a bot is created through it,
and again when the bot's owner makes a new token or transfers the bot in BotFather. A known bot must not be onboarded
again: a new token is swapped into the running tenant, and a transfer starts the bot fresh for its new owner. The fake API here revokes a bot's old token once it has a new one."""
import json, os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inside as T   # noqa: E402
import setups   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

NEW_OWNER = 60


class TestManagedBotChanges(setups.OneBot, unittest.TestCase):
    def test_new_bot_is_onboarded_once(self):
        self.managed_bot(OWNER)
        T._until(lambda: any("is created" in m for m in self.to_manager(OWNER)))
        self.assertEqual(self.app.AUTH.creator(BOT), str(OWNER))
        self.assertTrue(self.tg.with_token(f"{BOT}:token-of-{BOT}", "setWebhook"))
        created = self.to_manager(OWNER)
        self.assertEqual(len(created), 1); self.assertTrue(created[0].startswith(f"🤖 @bot{BOT} is created."), created)
        # the same update again (nothing changed): no second "created", no other message
        self.managed_bot(OWNER); time.sleep(0.5)
        self.assertEqual(self.to_manager(OWNER), created)

    def test_new_token(self):
        t, tok = self.set_up()
        new = f"{BOT}:rotated"
        self.tg.current[BOT] = new   # the owner made a new token in BotFather: the old one is refused from now on
        self.managed_bot(OWNER)
        T._until(lambda: self.tg.with_token(new, "setWebhook"))
        hook = self.tg.with_token(new, "setWebhook")[-1]
        self.assertEqual(hook["url"], f"https://cloud.test/tg/{BOT}/{t.webhook_path}")
        self.assertEqual(hook["secret_token"], t.webhook_secret)
        T._until(lambda: any(m.startswith("🔑") for m in self.to_manager(OWNER)))
        self.assertIs(self.app.BOTS[BOT], t)                                   # the same tenant, state kept
        self.assertEqual(len([m for m in self.to_manager(OWNER) if "is created" in m]), 1)   # no second "created"
        # the bot works again: its calls go out with the new token
        before = len(self.tg.with_token(new, "sendMessage"))
        self.call(tok, "send", chat=str(OWNER), text="still here")
        sent = self.tg.with_token(new, "sendMessage")[before:] + self.tg.with_token(new, "sendRichMessage")
        self.assertTrue(any("still here" in json.dumps(p) for p in sent), sent)
        self.assertEqual(t.owner(), str(OWNER)); self.assertTrue(t.ready())    # owner, router: as they were
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok}"), (str(OWNER), BOT))
        self.assertNotIn(new, t.redact(f"x {new} y"))

    def test_new_owner(self):
        """A transfer starts the bot fresh: nothing of the old owner's carries over, and the new owner is onboarded."""
        t, tok = self.set_up()
        a = t.R.access.load(); a["allowFrom"] = list(a.get("allowFrom") or []) + ["77"]; t.R.access.save(a)   # someone they allowed
        old_dir = t.R.state.path("")
        newtok = f"{BOT}:after-transfer"
        self.tg.current[BOT] = newtok   # a transfer and a new token in one update
        self.managed_bot(NEW_OWNER)
        T._until(lambda: any("is created" in m for m in self.to_manager(NEW_OWNER)))

        # the old owner's sign-in no longer works, their tenant is stopped and its data gone
        self.assertIsNone(self.app.AUTH.check(f"Bearer {tok}"))
        self.assertEqual(T._post(f"{self.base}/mcp", b"{}", {"Authorization": f"Bearer {tok}"})[0], 401)
        self.assertTrue(t.stopped)
        self.assertIsNone(self.app.AUTH.agent_of(BOT))
        # a fresh tenant for the new owner, with the new token: theirs from the start (its creator), nobody else allowed,
        # no router or routes
        t2 = self.app.BOTS[BOT]
        self.assertIsNot(t2, t)
        self.assertEqual(self.app.AUTH.creator(BOT), str(NEW_OWNER))
        a2 = t2.R.access.load()
        self.assertEqual(a2.get("owner"), str(NEW_OWNER)); self.assertEqual(a2.get("allowFrom"), [str(NEW_OWNER)])
        self.assertFalse(t2.ready()); self.assertEqual(t2.R.state.routes(), {})
        self.assertTrue(self.tg.with_token(newtok, "setWebhook"))
        # told: the new owner as for a new bot, the old owner in one line
        self.assertIn("https://cloud.test/setup.md", [m for m in self.to_manager(NEW_OWNER) if "is created" in m][0])
        self.assertTrue(any("belongs to someone else" in m for m in self.to_manager(OWNER)))

        # the new owner signs in and gets the bot
        tok2 = self.login(NEW_OWNER)
        self.assertEqual(self.app.AUTH.check(f"Bearer {tok2}"), (str(NEW_OWNER), BOT))
        self.assertEqual(self.call(tok2, "router_setup", session_id="session_N").splitlines()[0], "RUNNING @" + self.app.BOTS[BOT].username)
        self.assertEqual(self.app.BOTS[BOT].R.state.route(str(NEW_OWNER))["id"], "session_N")   # the new owner's DM

if __name__ == "__main__":
    unittest.main()
