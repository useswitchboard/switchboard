"""Switchboard Cloud, offline: Telegram sends the manager bot a managed_bot update when a bot is created through it,
and again when the bot's owner makes a new token or transfers the bot in BotFather. A known bot must not be onboarded
again: a new token is swapped into the running tenant, and a transfer starts the bot fresh for its new owner. The fake API here revokes a bot's old token once it has a new one."""
import json, os, sys, threading, time, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

NEW_OWNER = 60


class TestManagedBotChanges(hosted_setups.OneBot, unittest.TestCase):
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

    # ------------------------------------------------------------ a bot that starts
    def says(self): return [p["text"] for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER)]

    def test_a_bot_whose_start_was_cut_off_starts_with_telegrams_next_update(self):
        """The server stopped right after it noted who created the bot. The next update for it runs it, now and after a restart."""
        onboard, self.app.onboard = self.app.onboard, lambda *a: None
        self.managed_bot(OWNER); self.app.onboard = onboard; self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.BOTS); self.assertIn(BOT, self.app._registry())

    def test_a_new_bot_says_by_itself_that_its_agent_isnt_ready(self):
        signin.sign_in(self.base, self.tg, OWNER, BOT); T._until(self.says); self.assertTrue(self.says()[0].startswith("⏳ "), self.says())

    def test_a_bot_knows_its_agent_before_its_first_message(self):
        """Telegram has the bot's address before its start is through."""
        self.tg.meanwhile["setWebhook"] = lambda bot, p: bot == BOT and self.dm(OWNER, "/start")
        signin.sign_in(self.base, self.tg, OWNER, BOT, "muse"); T._until(self.says); self.assertTrue(self.says()[0].startswith("⏳ Connecting Muse to me."), self.says())

    def test_a_muse_that_picks_a_claudes_bot_gets_what_comes_next(self):
        self.set_up(); signin.tap(self.base, self.tg, OWNER, f"m:dis!:{BOT}")
        me = signin.sign_in(self.base, self.tg, OWNER, BOT, "muse", pick=True); T._until(lambda: self.app.BOTS[BOT].agent == "Muse")
        hooks, rang = self.muse(me, "hooks"), []
        # its hook asks for news and waits: only so many may, and one that ended leaves its place
        self.app.BELL_WAITS = threading.BoundedSemaphore(1)
        def ring(): rang.append(T.http(f"{self.base}/muse-bell/{hooks['bell']}/{hooks['lane']}")[2].split(b"\t")[0])
        self.dm(OWNER, "one"); ring(); waits = threading.Thread(target=ring); waits.start(); time.sleep(0.2); self.dm(OWNER, "two"); waits.join(10)
        self.assertEqual(rang, [b"wake", b"wake"]); out = self.muse(me, "take")["out"]; self.assertIn("one", out); self.assertIn("two", out)
        signin.tap(self.base, self.tg, OWNER, f"m:dis!:{BOT}")   # disconnected: its hook is nobody's
        self.assertEqual(T.http(f"{self.base}/muse-bell/{hooks['bell']}/{hooks['lane']}")[0], 404)

    def muse(self, me, cmd):
        code, _, body = T.http(f"{self.base}/muse/{cmd}", {"args": []}, {"Authorization": f"Bearer {me['access']}"})
        self.assertEqual(code, 200, body); return json.loads(body)


if __name__ == "__main__":
    unittest.main()
