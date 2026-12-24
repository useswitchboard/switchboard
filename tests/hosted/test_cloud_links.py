"""Switchboard Cloud, offline: one sign-in with bots in any app (/add), and linked accounts: one person, several Telegram
accounts and WhatsApp numbers, one connector sign-in (server/hosted/account/oauth.py, "linked accounts"). An account that isn't
linked asks: the sign-in's Telegram accounts get Approve and Decline, and Approve links it. After that it adds bots
without asking, and the choose-a-bot menu goes to every Telegram account of theirs. A sign-in with no Telegram account
links by an /add code."""
import json, os, re, sys, threading, time, unittest, urllib.request

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T        # noqa: E402
import hosted_setups, signin     # noqa: E402

A, B, C, D = 70, 71, 72, 79   # the sign-in's Telegram account, the person's second one, and two strangers (D: no @username)


class Adding:
    """The server with WhatsApp on (self.h), and the steps of adding bots to a sign-in."""
    def setUp(self):
        self.h = hosted_setups.WhatsApp(); self.h.setUp()
        self.h.app.bots.WAIT = 2

    def tearDown(self):
        self.h.tearDown()

    def token_for(self, user, bot=None):
        """A connector sign-in for `user` (a Telegram id, or a WhatsApp tenant's owner) holding `bot`."""
        return self.h.app.AUTH._issue(signin.register(self.h.base), user, "claude", bot=bot)["access_token"]

    def wa_codes(self, key):
        """{the bot it names: the 6-digit /add code} a WhatsApp agent sent its owner."""
        return {re.search(r"adds (.+?) to ", x).group(1): x[2:8] for x in self.h.texts(key) if "Switchboard page" in x}

    def tg_codes(self, bot):
        """{the bot it names: the 6-digit /add code} a Telegram bot sent its owner."""
        return {re.search(r"adds (.+?) to ", m["text"]).group(1): m["text"][2:8] for m in self.h.tg.by(bot, "sendMessage")
                if "Switchboard page" in (m.get("text") or "")}

    def wa_code(self, key, label):
        return T.wait(lambda: self.wa_codes(key).get(label))

    def say_mgr(self, uid, text): signin.say(self.h.base, self.h.tg, uid, text)

    def new_bot(self, uid, bid): signin.create_bot(self.h.base, self.h.tg, uid, bid)

    def add(self, tok):
        out = self.h.tool(tok, "add_bot")
        self.assertTrue(out.startswith("ADD "), out)
        return json.loads(out[4:])

    def code(self, rid, code):
        return json.loads(T._post(f"{self.h.base}/add/code", json.dumps({"r": rid, "code": code}).encode(), {"Content-Type": "application/json"})[2])

    def status(self, rid):
        return json.loads(urllib.request.urlopen(f"{self.h.base}/add/poll?r={rid}").read())

    def connect_wa(self, key, login=None, expect=("connected", "updated"), first="hi"):
        code, _, body = T._post(f"{self.h.base}/whatsapp/key", json.dumps({"key": key, **({"login": login} if login else {})}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual(code, 200, body); page = json.loads(body)["page"]; self.last_wa_page = page
        time.sleep(0.3); self.h.wa.say(key, first)
        self.assertIn(T.wait(lambda: self.h.status(page) if self.h.status(page) != "waiting" else None), expect)

    def tg_sign_in(self, uid, bid):
        self.new_bot(uid, bid)
        T._until(lambda: str(bid) in self.h.app.BOTS and self.h.app.BOTS[str(bid)].username)
        return self.token_for(str(uid), str(bid))


class TestOneSignInBothApps(Adding, unittest.TestCase):
    """Step 5: one sign-in, bots in any app: add_bot links /add, where the person picks the app, then its own flow.
    Unless the app itself shows it's the sign-in's own person, the page needs a code the sign-in's existing bot sends."""
    def test_the_page_offers_each_app(self):
        tok = self.tg_sign_in(60, 5000)
        req = self.add(tok)
        self.assertTrue(req["link"].startswith("https://cloud.test/add?r=a_"), req)
        page = urllib.request.urlopen(f"{self.h.base}/add?r={req['request']}").read().decode()
        self.assertIn("A new bot for Claude at <b>claude.ai</b>. Only if you just asked Claude for this yourself.", page)
        self.assertIn(f"https://t.me/bot1000?start=add_{req['request']}", page)
        self.assertIn('id="wa-pick"', page); self.assertIn('id="wa-steps"', page)   # WhatsApp: the sign-in's guide, on this page
        self.assertIn(f'add: "{req["request"]}"', page)   # its key goes in for this request (static/wa-guide.js)
        self.assertIn('id="scene"', page); self.assertIn("/assets/signin.js", page)   # the sign-in's board and cords
        self.assertIn('id="ask"', page); self.assertIn('id="no"', page)   # waiting for the owner's Approve, and their Decline
        self.assertIn("It expired. Ask your agent for a new one.", urllib.request.urlopen(f"{self.h.base}/add?r=a_forged").read().decode())
        tools = {t["name"]: t for t in T._mcp(self.h.base, tok, "tools/list")["result"]["tools"]}
        self.assertNotIn("app", tools["add_bot"]["inputSchema"]["properties"])
        self.assertIn("- ADD ", tools["bots"]["description"]); self.assertNotIn("- CREATE ", tools["bots"]["description"])

    def test_telegram_sign_in_adds_a_telegram_bot_in_one_go(self):
        """Same app, same person: Telegram shows it's the sign-in's own user, so no code."""
        h = self.h
        tok = self.tg_sign_in(66, 5010)
        req = self.add(tok)
        self.say_mgr(67, f"/start add_{req['request']}")   # someone else opened the link first: that claims nothing
        self.say_mgr(66, f"/start add_{req['request']}")
        self.new_bot(66, 5011)
        T._until(lambda: "5011" in h.app.BOTS and h.app.BOTS["5011"].username)
        self.assertEqual(h.tool(tok, "add_bot", request=req["request"]), "ADDED @bot5011")
        self.assertEqual(self.tg_codes("5010"), {})

    def test_telegram_sign_in_adds_a_whatsapp_agent(self):
        h, wa = self.h, self.h.wa
        tok = self.tg_sign_in(61, 5001)
        req = self.add(tok); rid = req["request"]
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))
        key = wa.agent(779, name="Cy")
        self.connect_wa(key, {"add": rid}, expect=("code",))   # on to /add, which shows the wait for the owner's Approve
        asks = lambda: [m for m in h.tg.by("1000", "sendMessage") if str(m.get("chat_id")) == "61" and '"lk:' in (m.get("reply_markup") or "")]
        T.wait(lambda: asks() or None)
        self.assertEqual(len(asks()), 1); self.assertIn(' wants to add a WhatsApp agent tagged "', asks()[0]["text"])
        tag = asks()[0]["text"].split('tagged "')[1].split('"')[0]   # the manager bot names what it adds
        self.assertEqual(self.tg_codes("5001"), {})   # no code: the sign-in has Telegram, so Approve / Decline
        page = urllib.request.urlopen(f"{h.base}/add?r={rid}&p={self.last_wa_page}").read().decode()
        self.assertIn(f"tagged <b>“{tag}”</b>", page)   # the page that got the key shows the same tag
        self.assertEqual(self.status(rid), {"status": "ask"})   # nothing about the sign-in's bots, for whoever holds the link
        self.connect_wa(wa.agent(785, name="Xo"), {"add": rid}, expect=("code",))   # someone else's agent waits too...
        T.wait(lambda: len(asks()) == 2 or None)   # ...with its own request and tag
        kb = lambda m: json.loads(m["reply_markup"])["inline_keyboard"][0]
        tap = lambda data: signin.tap(h.base, h.tg, 61, data)
        tap(kb(asks()[1])[1]["callback_data"])   # declined: that one isn't theirs
        self.assertEqual(self.status(rid), {"status": "ask"})
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))
        tap(kb(asks()[0])[0]["callback_data"])
        self.assertEqual(self.status(rid), {"status": "done"})
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED wa779")
        T._until(lambda: h.app.AUTH.agent_of("wa779") == "Claude")
        self.assertIsNone(h.app.AUTH.agent_of("wa785"))
        self.assertTrue(h.said(key, "Connecting Claude to me")); self.assertFalse(any("/setup.md" in x for x in h.texts(key)))

        lines = {json.loads(l[4:])["bot"]: json.loads(l[4:]) for l in h.tool(tok, "bots").splitlines() if l.startswith("BOT ")}
        self.assertEqual(lines["@bot5001"]["app"], "telegram"); self.assertEqual(lines["wa779"]["app"], "whatsapp")
        self.assertIn("\nAPP telegram: ", h.tool(tok, "router_setup", session_id="s_tg", bot="@bot5001"))
        out = h.tool(tok, "router_setup", session_id="s_wa", bot="wa779")
        self.assertTrue(out.startswith("RUNNING "), out); self.assertIn("\nAPP whatsapp: ", out)

    def test_whatsapp_sign_in_adds_a_telegram_bot(self):
        h, wa, logs = self.h, self.h.wa, []; signin.log_to(h.app, lambda *a: logs.append(" ".join(map(str, a))))
        key = wa.agent(780, name="Di"); self.connect_wa(key); tok = h.sign_in(key)
        rid = self.add(tok)["request"]
        self.say_mgr(62, f"/start add_{rid}")
        self.new_bot(62, 5002)
        code = self.wa_code(key, "the Telegram bot @bot5002")   # the sign-in's WhatsApp agent told its owner
        T._until(lambda: any("Type it on the Switchboard page" in m for m in signin.manager_chat(h.tg, 62)))
        self.assertFalse(any("paste this link" in m for m in signin.manager_chat(h.tg, 62)))
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))
        self.assertEqual(self.code(rid, code), {"status": "done"})
        T._until(lambda: h.app.BOTS["5002"].agent == "Claude")
        me = wa.keys[key].user; self.assertEqual([l for l in logs if l.startswith("onboard ") and "code" in l],
                                                 [f"onboard {me}: sent an add code", f"onboard {me}: linked another Telegram account (code)"])
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED @bot5002")
        self.assertEqual(h.app.BOTS["5002"].owner() or h.app.AUTH.creator("5002"), "62")   # each bot: its own app's owner
        self.assertIn("\nAPP telegram: ", h.tool(tok, "router_setup", session_id="s_tg2", bot="@bot5002"))

    def test_a_stranger_with_the_link_cant_finish_it(self):
        """The link leaked (say, into a group): whoever opens it picks a bot, but without the code from the owner's
        own bot it never joins the sign-in, and picking again doesn't reset the count."""
        h, wa = self.h, self.h.wa
        key = wa.agent(784, name="Hu"); self.connect_wa(key); tok = h.sign_in(key)
        rid = self.add(tok)["request"]
        self.say_mgr(65, f"/start add_{rid}")
        self.new_bot(65, 5005)
        code = self.wa_code(key, "the Telegram bot @bot5005")   # the owner sees it's not theirs
        self.new_bot(65, 5006)   # another bot gets its own code; the count of tries doesn't reset
        other = self.wa_code(key, "the Telegram bot @bot5006")
        # Fake WhatsApp shows each message before the onboarding thread records its code.
        self.assertTrue(T.wait(lambda: all(c in h.app.AUTH.adds[rid]["cands"] for c in (code, other))))
        wrong = next(x for x in ("000000", "111111", "222222") if x not in self.wa_codes(key).values())
        for _ in range(2): self.assertEqual(self.code(rid, wrong), {"status": "wrong"})
        self.assertEqual(self.code(rid, wrong), {"status": "expired"})
        self.assertEqual(self.code(rid, code), {"status": "expired"})   # too late, even with the right code
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "EXPIRED")
        self.assertIsNone(h.app.AUTH.agent_of("5005"))

    def test_an_expired_add_is_not_connected(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(783, name="Gi")
        code, _, body = T._post(f"{h.base}/whatsapp/key", json.dumps({"key": key, "login": {"add": "a_gone"}}).encode(), {"Content-Type": "application/json"})
        page = json.loads(body)["page"]; time.sleep(0.3); wa.say(key, "hi")
        self.assertEqual(T.wait(lambda: h.status(page) if h.status(page) != "waiting" else None), "expired")
        code, _, _ = T._post(f"{h.base}/whatsapp/key", json.dumps({"key": key, "login": {"add": ["x"]}}).encode(), {"Content-Type": "application/json"})
        self.assertEqual(code, 200)   # a malformed id is no request, not a server error
        self.assertEqual(self.code(["x"], "1"), {"status": "expired"})
        _, _, body = T._post(f"{h.base}/add/code", b"[]", {"Content-Type": "application/json"})
        self.assertEqual(json.loads(body), {"status": "expired"})


class TestLinkedAccounts(Adding, unittest.TestCase):
    def setUp(self):
        super().setUp()
        chats = self.h.tg.chats = getattr(self.h.tg, "chats", {})   # what the manager bot sees of each person (getChat)
        for uid in (A, B, C, D, 80, 81, 82, 83, 84):   # D has no @username
            chats[("1000", str(uid))] = {"id": uid, "type": "private", "first_name": f"Person{uid}",
                                         **({} if uid == D else {"username": f"user{uid}"})}


def _sent(h, uid):
    """What the manager bot sent this Telegram account."""
    return [m for m in h.tg.by("1000", "sendMessage") if str(m.get("chat_id")) == str(uid)]


def _rows(m):
    return [r[0] for r in json.loads(m["reply_markup"])["inline_keyboard"]]


def _asks(h, uid):
    """The requests (Approve / Decline) the manager bot sent this account."""
    return [m for m in _sent(h, uid) if '"lk:' in (m.get("reply_markup") or "")]


def _answer(t, uid, ask, yes=True):
    _tap(t, uid, json.loads(ask["reply_markup"])["inline_keyboard"][0][0 if yes else 1]["callback_data"])


def _edits(h, uid):
    return [e["text"] for e in h.tg.by("1000", "editMessageText") if str(e.get("chat_id")) == str(uid)]


def _tap(t, uid, data): signin.tap(t.h.base, t.h.tg, uid, data)


class _Steps:
    @staticmethod
    def link_b(t, tok, bot):
        """B adds `bot` through /add; A gets Approve / Decline naming B and the bot, and approves: the bot joins, and B
        is linked. A stranger can't answer it for A."""
        h, auth = t.h, t.h.app.AUTH
        rid = t.add(tok)["request"]
        n = len(_asks(h, A))
        t.say_mgr(B, f"/start add_{rid}")
        t.new_bot(B, bot)
        T._until(lambda: str(bot) in h.app.BOTS and h.app.BOTS[str(bot)].username)   # Telegram said its name, which answers show
        T._until(lambda: len(_asks(h, A)) > n)
        ask = _asks(h, A)[-1]
        t.assertIn(f"👤 Person{B} (@user{B}) wants to add the Telegram bot @bot{bot} to Claude (", ask["text"])
        t.assertIn("and to use your Switchboard sign-in", ask["text"])
        t.assertEqual(t.tg_codes("5100"), {})   # no code any more: the buttons
        t.assertEqual(t.status(rid), {"status": "ask"})
        t.assertEqual(_sent(h, B)[-1]["text"], auth.ASKED)
        _answer(t, C, ask)   # not A's: changes nothing
        t.assertEqual(t.status(rid), {"status": "ask"})
        _answer(t, A, ask)
        t.assertEqual(t.status(rid), {"status": "done"})
        t.assertEqual(h.tool(tok, "add_bot", request=rid), f"ADDED @bot{bot}")
        t.assertTrue(any(e.startswith(f"✅ Approved: the Telegram bot @bot{bot} is added, and @user{B} is linked") for e in _edits(h, A)))
        return rid


class LinkedTelegram(TestLinkedAccounts):
    def test_a_second_telegram_account_links_once_then_chooses_bots(self):
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        grant = auth.grant(f"Bearer {tok}")
        self.assertEqual(auth.people(grant), [f"tg:{A}"])

        _Steps.link_b(self, tok, 5101)
        self.assertEqual(auth.people(grant), [f"tg:{A}", f"tg:{B}"])
        self.assertTrue(any(m["text"].startswith("✅ Approved. This account is now linked") for m in _sent(h, B)))

        # the second bot from B: nothing to approve
        n = len(_asks(h, A))
        rid = self.add(tok)["request"]
        self.say_mgr(B, f"/start add_{rid}")
        self.new_bot(B, 5102)
        T._until(lambda: "5102" in h.app.BOTS and h.app.BOTS["5102"].username)
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED @bot5102")
        self.assertEqual(len(_asks(h, A)), n)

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

        # B opens the link the agent showed: the menu, not "expired"; a stranger with the link has to ask, and A declines
        self.say_mgr(B, f"/start pick_{req['request']}")
        self.assertIn("needs a bot for this session", _sent(h, B)[-1]["text"])
        self.say_mgr(C, f"/start pick_{req['request']}")
        self.assertEqual(_sent(h, C)[-1]["text"], auth.ASKED)
        _answer(self, A, _asks(h, A)[-1], yes=False)
        self.assertEqual(_sent(h, C)[-1]["text"], auth.DECLINED)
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

        # unlinked: B's next bot needs A's Approve again
        rid = self.add(tok)["request"]
        self.say_mgr(B, f"/start add_{rid}")
        self.new_bot(B, 5103)
        T._until(lambda: "@bot5103" in _asks(h, A)[-1]["text"])
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))

    def _choice(self):
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        self.new_bot(A, 5104); T._until(lambda: "5104" in h.app.BOTS and h.app.BOTS["5104"].username)
        h.tool(tok, "router_setup", session_id="s1", bot="@bot5100")
        out = h.tool(tok, "router_setup", session_id="s2")
        self.assertTrue(out.startswith("CHOOSE "), out)
        return tok, json.loads(out[7:])["request"]

    def test_an_account_not_linked_asks_and_gets_the_menu_once_approved(self):
        h, auth = self.h, self.h.app.AUTH
        tok, rid = self._choice()
        self.say_mgr(B, f"/start pick_{rid}")
        self.assertEqual(_sent(h, B)[-1]["text"], auth.ASKED)   # not "expired", and no code to fetch
        ask = _asks(h, A)[-1]
        self.assertIn(f"👤 Person{B} (@user{B}) wants to choose a bot for a Claude session (", ask["text"])
        self.assertNotIn("No @username", ask["text"])
        self.say_mgr(B, f"/start pick_{rid}")   # asking again sends A nothing new
        self.assertEqual(len(_asks(h, A)), 1)
        menu = [m for m in _sent(h, A) if "needs a bot for this session" in m["text"]][-1]
        _tap(self, B, _rows(menu)[0]["callback_data"])   # A's menu's button, from B: not yet
        self.assertTrue(h.tool(tok, "router_setup", session_id="s2", request=rid).startswith(("WAITING", "CHOOSE")))

        _answer(self, A, ask)
        self.assertIn(f"tg:{B}", auth.people(auth.grant(f"Bearer {tok}")))
        self.assertIn(f"✅ Approved: @user{B} is linked to your Switchboard sign-in. See /mybots to unlink it.", _edits(h, A))
        self.assertTrue(_sent(h, B)[-2]["text"].startswith("✅ Approved. This account is now linked"))
        menu_b = _sent(h, B)[-1]
        self.assertIn("needs a bot for this session", menu_b["text"])   # the choice it asked for, at once
        _tap(self, B, _rows(menu_b)[0]["callback_data"])
        self.assertTrue(h.tool(tok, "router_setup", session_id="s2", request=rid).startswith("RUNNING"))
        _answer(self, A, ask)   # answered already
        self.assertEqual(h.tg.by("1000", "answerCallbackQuery")[-1].get("text"), "This request has expired.")

    def test_declined_it_cant_ask_again_for_a_while(self):
        h, auth = self.h, self.h.app.AUTH
        tok, rid = self._choice()
        self.say_mgr(D, f"/start pick_{rid}")
        ask = _asks(h, A)[-1]
        self.assertIn(f"👤 Person{D} (no @username) wants to choose a bot", ask["text"])
        self.assertIn("No @username: names are easy to copy", ask["text"])
        _answer(self, A, ask, yes=False)
        self.assertEqual(_sent(h, D)[-1]["text"], auth.DECLINED)
        self.assertTrue(any(e.startswith(f"❌ Declined: Person{D} can't ask again for an hour.") for e in _edits(h, A)))
        self.assertEqual(auth.people(auth.grant(f"Bearer {tok}")), [f"tg:{A}"])
        self.say_mgr(D, f"/start pick_{rid}")
        self.assertEqual(_sent(h, D)[-1]["text"], auth.DECLINED)
        self.assertEqual(len(_asks(h, A)), 1)   # no new request

    def test_a_leaked_link_cant_flood_the_owner(self):
        h, auth = self.h, self.h.app.AUTH
        tok, rid = self._choice()
        for uid in range(80, 85): self.say_mgr(uid, f"/start pick_{rid}")
        self.assertEqual(len(_asks(h, A)), 3)
        self.assertEqual(_sent(h, 84)[-1]["text"], auth.ASK_FAILED)


class LinkedWhatsApp(TestLinkedAccounts):
    def test_a_whatsapp_number_links_and_then_adds_agents_with_no_code(self):
        h, wa, auth = self.h, self.h.wa, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        grant = auth.grant(f"Bearer {tok}")
        key = wa.agent(790, user="user:555000790", name="Ed"); self.connect_wa(key)   # an agent of theirs, whose owner said hi
        owner = T.wait(h.app.BOTS["wa790"].owner)   # the page says connected before the bot has handled the hi
        self.assertTrue(owner)
        rid = self.add(tok)["request"]
        self.connect_wa(key, {"add": rid}, expect=("code",))   # on to /add, which shows the wait
        ask = T.wait(lambda: (_asks(h, A) or [None])[-1])
        self.assertIn(f"👤 The WhatsApp number ending {owner[-4:]} wants to add ", ask["text"])
        self.assertEqual(self.status(rid), {"status": "ask"})
        _answer(self, A, ask)
        self.assertEqual(self.status(rid), {"status": "done"})
        self.assertIn(f"wa:{owner}", auth.people(grant))
        self.assertTrue(T.wait(lambda: h.said(key, "Approved. This account is now linked") or None))

        # a new agent of the same number: it joins once its first message names its owner, with nothing to approve
        rid = self.add(tok)["request"]
        key2 = wa.agent(791, user=owner, name="Fa")
        self.connect_wa(key2, {"add": rid}, expect=("code", "connected"))
        self.assertTrue(T.wait(lambda: self.status(rid) == {"status": "done"}))
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("ADDED"))

        # one more of theirs, connected by itself: the agent sees it among their bots, not yet its own
        self.connect_wa(wa.agent(797, user=owner, name="Jo")); self.assertEqual(T.wait(h.app.BOTS["wa797"].owner), owner)
        self.assertIn('"bot": "wa797", "state": "free"', h.tool(tok, "bots"))

        # /unlink from the number undoes it, saved before it says so
        db = hosted_setups.FakeDB().attach(h.app); wa.say(key, "/unlink")
        self.assertTrue(h.said(key, "Unlinked"))
        self.assertNotIn(f"wa:{owner}", auth.people(grant)); self.assertTrue(db.has_all(h.app, "cloud"))

    def a_code(self): return signin.open_page(self.h.base)["code"]   # an agent's first message that doesn't tell who owns it: a sign-in's code

    def test_a_linked_numbers_agent_joins_once_it_says_who_it_is(self):
        h, auth, user = self.h, self.h.app.AUTH, "user:555000794"
        tok = self.tg_sign_in(A, 5100); auth.link(auth.grant(f"Bearer {tok}")["id"], f"wa:{user}")
        rid, key = self.add(tok)["request"], h.wa.agent(794, user=user, name="Hal")
        self.connect_wa(key, {"add": rid}, expect=("code",), first=self.a_code())
        self.assertEqual(self.status(rid), {"status": "ask"})
        db = hosted_setups.FakeDB().attach(h.app); h.wa.say(key, "hi")
        self.assertTrue(T.wait(lambda: self.status(rid) == {"status": "done"}))
        self.assertEqual(_edits(h, A), ["✅ Added: it came from one of your own linked accounts."])
        T.wait_for(lambda: db.has_all(h.app, "cloud"), "the sign-in to be saved with its new bot")

    def test_a_linked_numbers_agent_that_is_here_already_joins_at_once(self):
        h, auth, user = self.h, self.h.app.AUTH, "user:555000796"
        tok = self.tg_sign_in(A, 5100); auth.link(auth.grant(f"Bearer {tok}")["id"], f"wa:{user}")
        rid, key = self.add(tok)["request"], h.wa.agent(796, user=user, name="Hal")
        self.connect_wa(key, first="/unlink"); self.assertTrue(h.said(key, "Unlinked"))   # its number is out again, and linked anew:
        auth.link(auth.grant(f"Bearer {tok}")["id"], f"wa:{user}")
        db = hosted_setups.FakeDB().attach(h.app)
        self.assertEqual(self.paste_for(key, rid), "connected")
        T.wait_for(lambda: db.has_all(h.app, "cloud"), "the sign-in to be saved with its new bot")

    def paste_for(self, key, rid):
        """A connected agent's key, pasted for an agent's /add request. Returns what the page hears."""
        return json.loads(T.http(f"{self.h.base}/whatsapp/key", {"key": key, "login": {"add": rid}})[2])["status"]

    def test_an_agent_that_waits_for_approval_says_who_is_coming(self):
        h = self.h; tok = self.tg_sign_in(A, 5100)
        key = h.wa.agent(798, name="Ina"); self.connect_wa(key, first=self.a_code())
        self.assertEqual(self.paste_for(key, self.add(tok)["request"]), "code")
        h.wa.say(key, "hi"); self.assertTrue(h.said(key, "Connecting Claude to me")); self.assertFalse(any("/setup.md" in x for x in h.texts(key)))

    def test_the_code_links_a_number_that_said_hi_after_it_was_sent(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(792, name="Gu"); self.connect_wa(key); tok = h.sign_in(key)
        rid, new = self.add(tok)["request"], wa.agent(795, user="user:555000795", name="Kim")
        self.connect_wa(new, {"add": rid}, expect=("code",), first=self.a_code())
        code = T.wait(lambda: list(self.wa_codes(key).values()))[0]
        wa.say(new, "hi"); self.assertTrue(h.said(new, "Connecting Claude to me"))
        self.assertEqual(self.code(rid, code), {"status": "done"})
        self.assertTrue(h.said(new, "This account is now linked to a Switchboard sign-in"))

    def add_agent_when_hi_is_handled(self, when, linked):
        """A new WhatsApp agent added through /add, with its owner's first message handled `when`: "before" the request
        looks up the agent's owner, or while the owner is being "asked". linked: its number is already linked with the
        sign-in. Returns (token, request, number)."""
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100)
        user, handled = "user:555000793", threading.Event()
        if linked: auth.link(auth.grant(f"Bearer {tok}")["id"], f"wa:{user}")
        known, finish, ask = auth.wa_owner_known, auth.finish_wa_add, auth._ask_link

        def wa_owner_known(*a): known(*a); handled.set()

        def finish_wa_add(*a):
            if when == "before": self.assertTrue(handled.wait(10))
            return finish(*a)

        def ask_link(*a, **k):
            got = ask(*a, **k)
            if when == "asked": self.assertTrue(handled.wait(10))
            return got
        auth.wa_owner_known, auth.finish_wa_add, auth._ask_link = wa_owner_known, finish_wa_add, ask_link
        rid = self.add(tok)["request"]
        key = h.wa.agent(793, user=user, name="Hal")
        self.connect_wa(key, {"add": rid}, expect=("connected",) if linked else ("code",))
        self.assertEqual(h.app.BOTS["wa793"].owner(), user)
        return tok, rid, user

    def test_a_linked_numbers_agent_joins_when_its_hi_is_handled_before_the_request_looks(self):
        tok, rid, _ = self.add_agent_when_hi_is_handled("before", linked=True)   # the page said connected, not expired
        self.assertEqual(self.status(rid), {"status": "done"})
        self.assertTrue(self.h.tool(tok, "add_bot", request=rid).startswith("ADDED"))
        self.assertEqual(_asks(self.h, A), [])

    def test_a_linked_numbers_agent_joins_when_its_hi_is_handled_while_the_owner_is_asked(self):
        tok, rid, _ = self.add_agent_when_hi_is_handled("asked", linked=True)
        self.assertEqual(self.status(rid), {"status": "done"})   # nothing left to approve
        self.assertTrue(self.h.tool(tok, "add_bot", request=rid).startswith("ADDED"))
        self.assertEqual(_edits(self.h, A), ["✅ Added: it came from one of your own linked accounts."])

    def test_a_new_numbers_approve_names_it_when_its_hi_is_handled_while_the_owner_is_asked(self):
        h, auth = self.h, self.h.app.AUTH
        tok, rid, user = self.add_agent_when_hi_is_handled("asked", linked=False)
        self.assertEqual(self.status(rid), {"status": "ask"})
        named = _edits(h, A)
        self.assertEqual(len(named), 1, named)
        self.assertIn(f"👤 The WhatsApp number ending {user[-4:]} wants to add ", named[0])
        _answer(self, A, _asks(h, A)[-1])
        self.assertEqual(self.status(rid), {"status": "done"})
        self.assertIn(f"wa:{user}", auth.people(auth.grant(f"Bearer {tok}")))   # approving it links the number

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

    def test_a_code_typed_the_moment_it_arrives_counts(self):
        """The owner has the code while the server is still busy sending it."""
        h, auth = self.h, self.h.app.AUTH
        key = h.wa.agent(792, name="Gu"); self.connect_wa(key); tok = h.sign_in(key)
        rid, tell, typed = self.add(tok)["request"], auth.owner_tell, []

        def owner_tell(*a):
            auth.owner_tell = tell   # only this one message
            went = tell(*a)
            typed.append(self.code(rid, self.wa_code(key, "the Telegram bot @bot5105")))
            return went
        auth.owner_tell = owner_tell
        self.say_mgr(B, f"/start add_{rid}"); self.new_bot(B, 5105)
        self.assertEqual(T.wait(lambda: typed), [{"status": "done"}])
        self.assertEqual(auth.tg_accounts(auth.grant(f"Bearer {tok}")), [str(B)])
        self.assertFalse([m["text"] for m in _sent(h, B) if m["text"].startswith("Last step")])   # it's done already
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("ADDED"))

    def test_a_code_that_couldnt_be_sent_isnt_waited_for(self):
        h, auth = self.h, self.h.app.AUTH
        key = h.wa.agent(792, name="Gu"); self.connect_wa(key); tok = h.sign_in(key)
        rid, tried = self.add(tok)["request"], []
        auth.owner_tell = lambda grant, text: tried.append(text)   # None: none of its bots could tell the owner
        self.say_mgr(B, f"/start add_{rid}"); self.new_bot(B, 5105)
        text = T.wait(lambda: tried)[0]
        T.wait_for(lambda: self.status(rid) == {"status": "waiting"}, "the page to stop waiting for a code")
        self.assertFalse(auth.add_waiting("5105"))
        self.assertEqual(self.code(rid, text[2:8]), {"status": "expired"})   # the code nobody got adds nothing
        self.assertEqual(auth.tg_accounts(auth.grant(f"Bearer {tok}")), [])

    def test_an_approve_counts_while_the_other_account_is_still_being_asked(self):
        h, auth = self.h, self.h.app.AUTH
        tok = self.tg_sign_in(A, 5100); auth.link(auth.grant(f"Bearer {tok}")["id"], f"tg:{B}")
        rid, tell, asked = self.add(tok)["request"], auth.tell, []

        def tell_slowly(uid, text, what="message", **kw):
            if what == "link request":
                asked.append(str(uid))
                if len(asked) == 2: _answer(self, A, _asks(h, A)[-1])   # A approves before B's copy is out
            return tell(uid, text, what=what, **kw)
        auth.tell = tell_slowly
        self.say_mgr(C, f"/start add_{rid}"); self.new_bot(C, 5106)
        T.wait_for(lambda: self.status(rid) == {"status": "done"}, "the approved bot to be added")
        self.assertEqual(asked, [str(A), str(B)])
        self.assertTrue(_edits(h, A)[-1].startswith("✅ Approved: the Telegram bot @bot5106 is added"), _edits(h, A))
        self.assertNotIn(auth.ASKED, [m["text"] for m in _sent(h, C)])   # answered already
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("ADDED"))


if __name__ == "__main__":
    unittest.main()
