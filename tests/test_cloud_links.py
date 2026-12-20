"""Switchboard Cloud, offline: linked accounts. One person, several Telegram accounts and WhatsApp numbers, one
connector sign-in (server/account/oauth.py, "linked accounts"). The first /add code a second account's bot needs links
that account; after that it adds bots with no code, and the choose-a-bot menu goes to every Telegram account of theirs."""
import json, os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T             # noqa: E402
import test_guide_layers as GL     # noqa: E402

A, B, C = 70, 71, 72   # the sign-in's Telegram account, the person's second one, and a stranger


class TestLinkedAccounts(unittest.TestCase):
    pass


for _n in ("setUp", "tearDown", "mgr", "token_for", "wa_codes", "tg_codes", "wa_code", "say_mgr", "new_bot", "add", "code",
           "status", "connect_wa", "tg_sign_in"):
    setattr(TestLinkedAccounts, _n, getattr(GL.TestOneSignInBothApps, _n))


def _sent(h, uid):
    """What the manager bot sent this Telegram account."""
    return [m for m in h.tg.by("1000", "sendMessage") if str(m.get("chat_id")) == str(uid)]


def _rows(m):
    return [r[0] for r in json.loads(m["reply_markup"])["inline_keyboard"]]


def _tap(t, uid, data, mid=1, n=[900]):
    n[0] += 1
    t.mgr({"update_id": n[0], "callback_query": {"id": f"c{n[0]}", "data": data, "from": {"id": uid},
                                                 "message": {"chat": {"id": uid}, "message_id": mid}}})


class _Steps:
    @staticmethod
    def link_b(t, tok, bot):
        """B adds `bot` through /add; A's bot sends the code; it's typed: the bot joins, and B is linked."""
        h = t.h
        rid = t.add(tok)["request"]
        t.say_mgr(B, f"/start add_{rid}")
        t.new_bot(B, bot)
        label = f"the Telegram bot @bot{bot}"
        T._until(lambda: label in t.tg_codes("5100"))
        msg = next(m["text"] for m in h.tg.by("5100", "sendMessage") if label in (m.get("text") or ""))
        t.assertIn("links the account that added it to your Switchboard sign-in", msg)
        t.assertEqual(t.code(rid, t.tg_codes("5100")[label]), {"status": "done"})
        t.assertEqual(h.tool(tok, "add_bot", request=rid), f"ADDED @bot{bot}")
        return rid


class LinkedTelegram(TestLinkedAccounts):
    def test_a_second_telegram_account_links_once_then_chooses_bots(self):
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        grant = auth.grant(f"Bearer {tok}")
        self.assertEqual(auth.people(grant), [f"tg:{A}"])

        _Steps.link_b(self, tok, 5101)
        self.assertEqual(auth.people(grant), [f"tg:{A}", f"tg:{B}"])
        self.assertTrue(any("now linked to your Switchboard sign-in" in m["text"] for m in _sent(h, A)))
        self.assertTrue(any("This account is now linked" in m["text"] for m in _sent(h, B)))

        # the second bot from B: no code
        n = len(self.tg_codes("5100"))
        rid = self.add(tok)["request"]
        self.say_mgr(B, f"/start add_{rid}")
        self.new_bot(B, 5102)
        T._until(lambda: "5102" in h.app.BOTS and h.app.BOTS["5102"].username)
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED @bot5102")
        self.assertEqual(len(self.tg_codes("5100")), n)

        # choosing a session's bot: the menu goes to A and to B, and asking again is the same choice
        out = h.tool(tok, "router_setup", session_id="s1")
        self.assertTrue(out.startswith("CHOOSE "), out)
        req = json.loads(out[7:])
        self.assertEqual(set(req), {"link", "request"})   # nothing about bots for the agent to suggest
        menu_a = [m for m in _sent(h, A) if "needs a bot for this session" in m["text"]]
        menu_b = [m for m in _sent(h, B) if "needs a bot for this session" in m["text"]]
        self.assertEqual((len(menu_a), len(menu_b)), (1, 1))
        self.assertEqual([r["text"] for r in _rows(menu_b[0])][:3], ["✅ Use @bot5100", "✅ Use @bot5101", "✅ Use @bot5102"])
        again = h.tool(tok, "router_setup", session_id="s1")
        self.assertEqual(json.loads(again[7:])["request"], req["request"])
        self.assertEqual(len([m for m in _sent(h, A) if "needs a bot for this session" in m["text"]]), 1)   # no second menu

        # B opens the link the agent showed: the menu, not "expired"; a stranger is told it's not theirs
        self.say_mgr(B, f"/start pick_{req['request']}")
        self.assertIn("needs a bot for this session", _sent(h, B)[-1]["text"])
        self.say_mgr(C, f"/start pick_{req['request']}")
        self.assertEqual(_sent(h, C)[-1]["text"], auth.OTHER_ACCOUNT)
        _tap(self, C, _rows(menu_b[0])[1]["callback_data"])
        self.assertTrue(h.tool(tok, "router_setup", session_id="s1", request=req["request"]).startswith(("WAITING", "CHOOSE")))

        # B taps: the session runs that bot, and A's menu says it was chosen from another account
        _tap(self, B, _rows(menu_b[0])[1]["callback_data"])
        out = h.tool(tok, "router_setup", session_id="s1", request=req["request"])
        self.assertTrue(out.startswith("RUNNING @bot5101"), out)
        edits = [e for e in h.tg.by("1000", "editMessageText") if str(e.get("chat_id")) == str(A)]
        self.assertTrue(any(e["text"].startswith("✅ Chosen from another of your accounts: @bot5101") for e in edits), edits)

    def test_links_survive_a_new_sign_in_and_unlink_from_mybots(self):
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        _Steps.link_b(self, tok, 5101)
        tok2 = self.token_for(str(A), "5100")   # a new sign-in with A: a new grant, the same person
        self.assertEqual(auth.people(auth.grant(f"Bearer {tok2}")), [f"tg:{A}", f"tg:{B}"])

        self.say_mgr(A, "/mybots")
        rows = _rows(_sent(h, A)[-1])
        self.assertEqual(rows[-1]["text"], "🔗 Linked accounts")
        _tap(self, A, "m:links:")
        view = h.tg.by("1000", "editMessageText")[-1]
        self.assertIn("Linked with this account", view["text"])
        self.assertEqual(_rows(view)[0]["callback_data"], f"m:unl:tg:{B}")
        _tap(self, C, f"m:unl:tg:{B}")   # not linked with B: can't unlink it
        self.assertEqual(auth.people(auth.grant(f"Bearer {tok}")), [f"tg:{A}", f"tg:{B}"])
        _tap(self, A, f"m:unl:tg:{B}")
        self.assertEqual(auth.people(auth.grant(f"Bearer {tok}")), [f"tg:{A}"])

        # unlinked: B's next bot needs a code again
        rid = self.add(tok)["request"]
        self.say_mgr(B, f"/start add_{rid}")
        self.new_bot(B, 5103)
        T._until(lambda: "the Telegram bot @bot5103" in self.tg_codes("5100"))
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))

    def test_not_linked_is_told_so_not_expired(self):
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        self.new_bot(A, 5104); T._until(lambda: "5104" in h.app.BOTS and h.app.BOTS["5104"].username)
        h.tool(tok, "router_setup", session_id="s1", bot="@bot5100")
        out = h.tool(tok, "router_setup", session_id="s2")
        self.assertTrue(out.startswith("CHOOSE "), out)
        rid = json.loads(out[7:])["request"]
        self.say_mgr(B, f"/start pick_{rid}")
        self.assertEqual(_sent(h, B)[-1]["text"], auth.OTHER_ACCOUNT)
        self.assertNotIn("expired", _sent(h, B)[-1]["text"])
        menu = [m for m in _sent(h, A) if "needs a bot for this session" in m["text"]][-1]
        _tap(self, B, _rows(menu)[0]["callback_data"])
        self.assertTrue(h.tool(tok, "router_setup", session_id="s2", request=rid).startswith(("WAITING", "CHOOSE")))


class LinkedWhatsApp(TestLinkedAccounts):
    def test_a_whatsapp_number_links_and_then_adds_agents_with_no_code(self):
        import test_cloud_whatsapp as W
        h, wa, auth = self.h, self.h.wa, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        grant = auth.grant(f"Bearer {tok}")
        key = wa.agent(790, user="user:555000790", name="Ed"); self.connect_wa(key)   # an agent of theirs, whose owner said hi
        owner = h.app.BOTS["wa790"].owner()
        self.assertTrue(owner)
        rid = self.add(tok)["request"]
        self.connect_wa(key, {"add": rid}, expect=("code",))
        label = W.wait(lambda: next(iter(self.tg_codes("5100")), None))
        self.assertEqual(self.code(rid, self.tg_codes("5100")[label]), {"status": "done"})
        self.assertIn(f"wa:{owner}", auth.people(grant))

        # a new agent of the same number: it joins once its first message names its owner, with no code to type
        rid = self.add(tok)["request"]
        key2 = wa.agent(791, user=owner, name="Fa")
        self.connect_wa(key2, {"add": rid}, expect=("code", "connected"))
        T._until(lambda: h.tool(tok, "add_bot", request=rid).startswith("ADDED"))

        # /unlink from the number undoes it
        wa.say(key, "/unlink")
        T._until(lambda: f"wa:{owner}" not in auth.people(grant))
        self.assertTrue(W.wait(lambda: h.said(key, "Unlinked") or None))

    def test_a_whatsapp_sign_in_with_a_linked_telegram_account_chooses_in_telegram(self):
        h, wa, auth = self.h, self.h.wa, self.h.app.AUTH
        key = wa.agent(792, name="Gu"); self.connect_wa(key); tok = h.sign_in(key)
        grant = auth.grant(f"Bearer {tok}")
        rid = self.add(tok)["request"]
        self.say_mgr(B, f"/start add_{rid}")
        self.new_bot(B, 5105)
        code = self.wa_code(key, "the Telegram bot @bot5105")
        self.assertEqual(self.code(rid, code), {"status": "done"})
        self.assertEqual(auth.tg_accounts(grant), [str(B)])
        h.tool(tok, "router_setup", session_id="s1", bot="wa792")
        out = h.tool(tok, "router_setup", session_id="s2")
        self.assertTrue(out.startswith("CHOOSE "), out)   # not WHICH_BOT: B has Telegram
        self.assertTrue(any("needs a bot for this session" in m["text"] for m in _sent(h, B)))


if __name__ == "__main__":
    unittest.main()
