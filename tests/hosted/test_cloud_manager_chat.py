"""Switchboard Cloud, offline: a person's chat with the manager bot, as they see it: each message as last edited, its buttons,
and what pops up when they tap. What expired, or isn't theirs, is refused and says so. And the log has each step they took,
which is how support sees where someone got stuck. Its set-up is hosted_setups.OneBot, plus the log."""
import json, os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

SECOND, THIRD = "3002", "3003"
OTHER, STRANGER = 71, 70   # another account of the owner's, and someone else


class ManagerChat(hosted_setups.OneBot):
    def setUp(self):
        super().setUp()
        self.logs = []; signin.log_to(self.app, lambda *a: self.logs.append(" ".join(str(x) for x in a)))
        signin.wait_for_taps(self.app, 0); self.clock = signin.clock(self.app)

    def say(self, uid, text): signin.say(self.base, self.tg, uid, text)
    def tap(self, uid, data): return signin.tap(self.base, self.tg, uid, data)
    def chat(self, uid): return signin.manager_chat(self.tg, uid)

    def buttons(self, uid):
        """The buttons under the last message of a person's chat, {label: its data or link}."""
        last = list(self.tg.chat("1000", uid).values())[-1]
        return {b["text"]: b.get("callback_data") or b["url"] for row in json.loads(last["reply_markup"])["inline_keyboard"] for b in row}

    def press(self, uid, label): return self.tap(uid, self.buttons(uid)[label])

    def steps(self, uid):
        """The steps the log has for a person since the last look."""
        got = [l.split(" ", 2)[2] for l in self.logs if l.startswith(f"onboard {uid}")]; self.logs.clear(); return got

    def bot(self, uid, bot=BOT):
        """A bot the person made from the manager bot, with no AI yet."""
        signin.create_bot(self.base, self.tg, uid, bot)
        T._until(lambda: any(m.startswith(f"🤖 @bot{bot} is created.") for m in self.chat(uid)))

    def create(self, uid, link, bot):
        """The person opens a "create a new bot" link, keeps the name it suggests, and creates it."""
        signin.to_manager(self.base, self.tg, managed_bot={"user": {"id": uid}, "bot": {"id": int(bot), "username": link.split("/")[-1].split("?")[0]}})
        T._until(lambda: bot in self.app.BOTS and self.app.BOTS[bot].username)

    def open_sign_in(self, uid, platform="claude"):
        """A sign-in's page, opened and taken to the manager bot by uid."""
        lg = signin.open_page(self.base, platform); self.say(uid, f"/start login_{lg['nonce']}"); return lg

    def asked(self, tok, name="add_bot", **a):
        """What an agent's add_bot or router_setup asks its person for: (the word, the request's id)."""
        word, _, rest = self.call(tok, name, **a).partition(" "); return word, json.loads(rest)["request"]

    def page(self, rid):
        """What the page of an agent's request hears when it asks."""
        return json.loads(T.http(f"{self.base}/add/poll?r={rid}")[2])["status"]


class TestManagerChat(ManagerChat, unittest.TestCase):
    def test_from_the_first_start_to_the_bot_list(self):
        self.say(OWNER, "/start")
        self.assertIn("🤖 Create your bot", self.buttons(OWNER))
        self.bot(OWNER)
        self.say(OWNER, "/start")
        self.assertTrue(self.chat(OWNER)[-1].startswith(f"Your Switchboard bot: @bot{BOT}."))
        self.press(OWNER, "⚙️ Manage your bots")
        self.assertTrue(self.chat(OWNER)[-1].startswith("Your bots:"))
        self.assertEqual(list(self.buttons(OWNER)), [f"⚙️ @bot{BOT}", "🤖 Create another bot"])
        self.press(OWNER, f"⚙️ @bot{BOT}"); self.assertTrue(self.chat(OWNER)[-1].startswith(f"@bot{BOT}\n"))
        self.press(OWNER, "« All bots"); self.assertTrue(self.chat(OWNER)[-1].startswith("Your bots:"))
        self.say(OWNER, "/mybots")
        self.assertEqual(self.steps(OWNER), ["started the manager bot, no bot yet", f"[{BOT}]: bot created", "started the manager bot, has 1 bot(s)", "opened /mybots"])

    # ------------------------------------------------------------ a sign-in's buttons
    def test_a_sign_in_link_opened_twice_leaves_one_menu(self):
        """The page's "Open again" sends the same link a second time: the chat keeps one menu, the newest, and it works."""
        self.bot(OWNER)
        before = len(self.chat(OWNER))
        lg = self.open_sign_in(OWNER)
        first = list(self.tg.chat("1000", OWNER))[-1]
        self.say(OWNER, f"/start login_{lg['nonce']}")
        ids = list(self.tg.chat("1000", OWNER))
        self.assertEqual((len(ids), first in ids), (before + 1, False))   # the first menu is gone, the second is there
        self.press(OWNER, f"✅ Use @bot{BOT}")   # the question replaces the menu, in the same message
        self.say(OWNER, f"/start login_{lg['nonce']}")   # the link once more: the question goes, a menu comes
        self.assertEqual(len(self.chat(OWNER)), before + 1)
        self.press(OWNER, f"✅ Use @bot{BOT}"); self.press(OWNER, f"✅ Connect @bot{BOT}")
        self.assertTrue(self.chat(OWNER)[-1].startswith(f"✅ Claude is connected to @bot{BOT}."))
        self.assertEqual(len(self.chat(OWNER)), before + 1)

    def test_a_sign_in_that_is_over_says_so(self):
        self.bot(OWNER); self.steps(OWNER)
        lg = self.open_sign_in(OWNER); use = self.buttons(OWNER)[f"✅ Use @bot{BOT}"]
        self.assertEqual(self.tap(STRANGER, use), "This sign-in has expired. Start again from Claude.")   # not theirs
        self.press(OWNER, f"✅ Use @bot{BOT}"); self.press(OWNER, f"✅ Connect @bot{BOT}")
        self.assertTrue(self.chat(OWNER)[-1].startswith(f"✅ Claude is connected to @bot{BOT}.\n\nGo back to Claude to finish"))
        self.say(OWNER, f"/start login_{lg['nonce']}")   # the link again
        self.assertEqual(self.chat(OWNER)[-1], f"✅ Already done: Claude is connected to @bot{BOT}. Go back to Claude to finish the setup.")
        self.assertEqual(self.steps(OWNER), ["opened a sign-in from Claude, 1 bot(s) of theirs offered", f"[{BOT}]: picked an existing bot",
                                             f"[{BOT}]: confirmed the existing bot", f"[{BOT}]: connected to Claude",
                                             f"[{BOT}]: opened a sign-in link that already went through"])
        lg = self.open_sign_in(OWNER); use = f"✅ Use @bot{BOT}"; self.steps(OWNER)
        self.clock.ahead += 601
        self.assertEqual(self.press(OWNER, use), "This sign-in has expired. Start again from Claude.")
        self.say(OWNER, f"/start login_{lg['nonce']}")
        self.assertEqual(self.chat(OWNER)[-1], "This sign-in link has expired. Start again from Claude, ChatGPT, Grok Bot, Grok Build or Muse.")
        self.assertEqual(self.steps(OWNER), ["opened an expired sign-in link"])

    def test_a_sign_in_takes_only_a_bot_of_theirs_that_no_other_ai_has(self):
        self.bot(OWNER); self.login(OWNER)   # Claude has it
        self.bot(STRANGER, SECOND)
        lg = self.open_sign_in(OWNER, "chatgpt"); before = self.chat(OWNER)
        self.assertEqual(list(self.buttons(OWNER)), ["🤖 Create a new bot"])   # so neither is offered; an old or made-up button:
        self.assertEqual(self.tap(OWNER, f"ok:{lg['nonce']}:{BOT}"), "That bot is connected to Claude.")
        self.assertEqual(self.tap(OWNER, f"go:{lg['nonce']}:{SECOND}"), "That bot isn't yours to connect.")
        self.assertEqual((signin.poll(self.base, lg)["status"], self.chat(OWNER)), ("waiting_bot", before))

    def test_a_tap_on_a_message_too_old_to_edit_is_answered_in_a_new_one(self):
        self.bot(OWNER); lg = self.open_sign_in(OWNER)
        signin.to_manager(self.base, self.tg, callback_query={"id": "old", "data": f"go:{lg['nonce']}:{BOT}", "from": {"id": OWNER}})   # no message in it
        self.assertEqual(self.chat(OWNER)[-1], f"✅ Claude is connected to @bot{BOT}.")

    # ------------------------------------------------------------ an agent asks for a bot
    def test_an_agent_asks_for_a_bot_they_have(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND); self.bot(STRANGER, THIRD); self.steps(OWNER)
        word, rid = self.asked(tok, bot=f"@bot{SECOND}")
        self.assertEqual(word, "CONFIRM")
        self.press(OWNER, f"✅ Connect @bot{SECOND}")
        self.assertEqual(self.chat(OWNER)[-1], f"✅ Claude is connected to @bot{SECOND}. Go back to Claude to finish.")
        self.assertEqual(self.call(tok, "add_bot", request=rid), f"ADDED @bot{SECOND}")
        T._until(lambda: self.app.BOTS[SECOND].agent == "Claude")
        self.assertEqual(self.steps(OWNER), [f"[{SECOND}]: asked Claude to connect an existing bot", f"[{SECOND}]: added a bot to Claude"])
        self.assertEqual(self.tap(OWNER, f"add:{rid}"), "This request has expired. Ask your agent again.")   # done already

    def test_an_agent_asks_for_a_bot_another_ai_takes_meanwhile(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND)
        _, rid = self.asked(tok, bot=f"@bot{SECOND}")
        signin.sign_in(self.base, self.tg, OWNER, SECOND, "chatgpt", pick=True)
        self.assertEqual(self.tap(OWNER, f"add:{rid}"), "That bot isn't yours to connect.")
        self.assertTrue(self.call(tok, "add_bot", request=rid).startswith("WAITING"))

    def test_an_agent_asks_for_a_new_bot_and_they_pick_one_they_have(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND); self.bot(STRANGER, THIRD); self.steps(OWNER)
        _, rid = self.asked(tok)
        self.assertEqual(self.tap(OWNER, f"ad:{rid}:{SECOND}"), "This request has expired. Ask your agent again.")   # before they opened its link
        self.say(OWNER, f"/start add_{rid}")
        self.assertEqual(list(self.buttons(OWNER)), [f"✅ Use @bot{SECOND}", "🤖 Create a new bot"])
        self.assertEqual(self.tap(OWNER, f"ad:{rid}:{THIRD}"), "That bot isn't yours to connect.")
        self.press(OWNER, f"✅ Use @bot{SECOND}")
        self.assertEqual(self.chat(OWNER)[-1], f"✅ Claude is connected to @bot{SECOND}. Go back to Claude to finish.")
        self.assertEqual(self.call(tok, "add_bot", request=rid), f"ADDED @bot{SECOND}")
        T._until(lambda: self.app.BOTS[SECOND].agent == "Claude")
        self.assertEqual(self.steps(OWNER)[0], "asked Claude for another bot")

    def test_two_agents_ask_and_the_bots_name_says_whose_it_is(self):
        """The person opens both links, and creates the bot from the first one: it goes to that agent, not to the last that asked."""
        self.bot(OWNER); claude = self.login(OWNER)
        chatgpt = signin.sign_in(self.base, self.tg, OWNER, SECOND, "chatgpt")["access"]
        (_, first), (_, last) = self.asked(claude), self.asked(chatgpt)
        self.say(OWNER, f"/start add_{first}"); link = self.buttons(OWNER)["🤖 Create a new bot"]
        self.say(OWNER, f"/start add_{last}")
        self.create(OWNER, link, THIRD)
        self.assertEqual(self.call(claude, "add_bot", request=first), f"ADDED @bot{THIRD}")
        self.assertTrue(self.call(chatgpt, "add_bot", request=last).startswith("WAITING"))

    def test_a_request_is_over_after_ten_minutes(self):
        self.bot(OWNER); tok = self.login(OWNER)
        (_, opened), (_, other) = self.asked(tok), self.asked(tok); self.say(OWNER, f"/start add_{opened}")
        self.assertEqual(self.page(opened), "waiting")
        self.clock.ahead += 601
        self.assertEqual((self.page(opened), self.call(tok, "add_bot", request=other)), ("expired", "EXPIRED"))
        self.assertEqual(self.tap(OWNER, f"ad:{opened}:{BOT}"), "This request has expired. Ask your agent again.")

    def test_only_so_many_requests_wait_and_the_ones_that_are_over_dont_count(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND)
        self.call(tok, "router_setup", session_id="session_A")
        ask = {"a new bot": lambda: self.call(tok, "add_bot"), "theirs": lambda: self.call(tok, "add_bot", bot=f"@bot{SECOND}"),
               "a choice": lambda: self.call(tok, "router_setup", session_id="session_B")}
        with mock.patch.object(signin.module(self.app), "MAX_LOGINS", 1):
            for what, word in (("a new bot", "ADD"), ("theirs", "CONFIRM"), ("a choice", "CHOOSE"), ("a new bot", "ADD")):
                self.assertEqual(ask[what]().split(" ")[0], word)
                self.assertIn("too many bots are being added right now", ask["a new bot"]())
                self.clock.ahead += 601

    # ------------------------------------------------------------ choosing a session's bot
    def test_choosing_a_bot(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND); self.bot(STRANGER, THIRD)
        self.call(tok, "router_setup", session_id="session_A"); self.steps(OWNER)
        word, rid = self.asked(tok, "router_setup", session_id="session_B")
        self.assertEqual((word, self.steps(OWNER)), ("CHOOSE", ["asked to choose a bot for Claude (2 of theirs offered)"]))
        self.assertEqual(self.tap(OWNER, f"pick:{rid}:{THIRD}"), "That bot isn't yours to connect.")
        self.press(OWNER, f"✅ Use @bot{SECOND}")
        self.assertEqual(self.chat(OWNER)[-1], f"✅ @bot{SECOND} now runs in that Claude session.")
        self.assertTrue(self.call(tok, "router_setup", session_id="session_B", request=rid).startswith(f"RUNNING @bot{SECOND}"))
        self.assertEqual(self.steps(OWNER)[0], f"[{SECOND}]: picked a bot for Claude")

    def test_a_choice_nobody_made_gives_way_to_a_newer_one(self):
        self.bot(OWNER); tok = self.login(OWNER); self.call(tok, "router_setup", session_id="session_A")
        self.asked(tok, "router_setup", session_id="session_B"); self.clock.ahead += 601
        self.asked(tok, "router_setup", session_id="session_B")
        old, new = self.chat(OWNER)[-2:]
        self.assertEqual(old, "This choice expired: a newer one is below."); self.assertIn("Claude needs a bot for this session", new)
        link = self.buttons(OWNER)["🤖 Create a new bot"]; self.create(OWNER, link, SECOND)
        self.assertEqual(self.chat(OWNER)[-1], f"✅ @{link.split('/')[-1].split('?')[0]} now runs in that Claude session.")


class TestAnotherAccount(ManagerChat, unittest.TestCase):
    """An account that isn't the sign-in's asks to use it, and the sign-in's says yes or no."""
    def setUp(self):
        super().setUp()
        self.bot(OWNER); self.tok = self.login(OWNER); self.bot(OWNER, SECOND); self.call(self.tok, "router_setup", session_id="session_A")
        self.tg.chats = {("1000", str(OWNER)): {"id": OWNER, "type": "private", "first_name": "Ann", "username": "ann"}}

    def choice(self, session="session_B"):
        """An agent's session asks its person to choose a bot. Returns the request's id."""
        return self.asked(self.tok, "router_setup", session_id=session)[1]

    def answer(self, label, uid=OWNER, which=-1):
        """The person taps Approve or Decline on a request of another account (the last one). Returns what pops up."""
        ask = [m for m in self.tg.chat("1000", uid).values() if '"lk:' in m.get("reply_markup", "")][which]
        return self.tap(uid, next(b["callback_data"] for b in json.loads(ask["reply_markup"])["inline_keyboard"][0] if label in b["text"]))

    ASKED = "Asked the owner of this Switchboard sign-in to let this account use it"

    def link(self, uid=OTHER):
        """The account asks to make a choice, and the sign-in's says yes. Returns the choice's request id."""
        rid = self.choice(); self.say(uid, f"/start pick_{rid}"); self.answer("Approve"); return rid

    def test_approved_it_makes_the_choice(self):
        rid = self.choice(); self.steps(OWNER)
        self.say(OTHER, f"/start pick_{rid}")
        self.assertTrue(self.chat(OTHER)[-1].startswith(self.ASKED))
        self.assertEqual(self.steps(OWNER), ["a choice was opened from an account that isn't linked", "an account asked to use the sign-in"])
        self.assertEqual(self.tap(OTHER, self.buttons(OWNER)["✅ Approve"]), "That isn't yours to answer.")
        self.assertTrue(self.tap(OTHER, f"pick:{rid}:{SECOND}").startswith(self.ASKED)); self.steps(OWNER)   # nor may it choose yet
        self.assertEqual(self.answer("Approve"), "")
        self.assertEqual(self.steps(OWNER), ["approved an account's request", "linked another Telegram account (approved)"])
        self.press(OTHER, f"✅ Use @bot{SECOND}")
        self.assertEqual(self.steps(OTHER), [f"[{SECOND}]: picked a bot for Claude, from a linked account"])
        self.assertEqual(self.chat(OWNER)[-2], f"✅ Chosen from another of your accounts: @bot{SECOND} now runs in that Claude session.")

    def test_approved_too_late_it_hears_so(self):
        rid = self.choice(); self.say(OTHER, f"/start pick_{rid}")
        menu = next(m for m in self.tg.chat("1000", OWNER).values() if '"pick:' in m.get("reply_markup", ""))
        self.tap(OWNER, json.loads(menu["reply_markup"])["inline_keyboard"][1][0]["callback_data"])   # they choose themselves
        self.answer("Approve")
        self.assertEqual(self.chat(OTHER)[-1], "That choice is no longer waiting: ask your agent again.")

    def test_declined_it_can_ask_again_after_an_hour(self):
        self.say(OTHER, f"/start pick_{self.choice()}"); self.steps(OWNER)
        self.answer("Decline")
        self.assertEqual(self.steps(OWNER), ["declined an account's request"])
        for later, hears in ((0, "The owner of this Switchboard sign-in declined"), (3601, self.ASKED)):
            self.clock.ahead += later; self.say(OTHER, f"/start pick_{self.choice()}")
            self.assertTrue(self.chat(OTHER)[-1].startswith(hears), self.chat(OTHER)[-1])

    def test_a_request_that_reached_nobody_is_sent_again(self):
        rid = self.choice()
        self.tg.refuse = {"sendMessage"}; self.say(OTHER, f"/start pick_{rid}"); self.tg.refuse = ()   # they blocked the manager bot a while
        n = len(self.chat(OWNER)); self.say(OTHER, f"/start pick_{rid}")
        self.assertIn("wants to choose a bot for a Claude session", self.chat(OWNER)[n])

    def test_requests_nobody_answered_make_room_after_ten_minutes(self):
        rid = self.choice()
        for uid in (81, 82, 83, 84): self.say(uid, f"/start pick_{rid}")
        self.assertTrue(self.chat(84)[-1].startswith("Couldn't ask the owner"))   # three wait already
        self.clock.ahead += 601; self.say(84, f"/start pick_{self.choice()}")
        self.assertTrue(self.chat(84)[-1].startswith(self.ASKED))

    def bot_for(self, uid, bot):
        """An agent asks for a new bot, and this account opens the link and creates it. Returns the request's id."""
        rid = self.asked(self.tok)[1]; self.say(uid, f"/start add_{rid}")
        self.create(uid, self.buttons(uid)["🤖 Create a new bot"], bot); return rid

    def test_a_bot_it_adds(self):
        rid = self.bot_for(OTHER, THIRD); name = self.app.BOTS[THIRD].username
        self.assertEqual(self.page(rid), "ask")
        self.assertEqual(self.answer("Approve"), "")
        self.assertEqual((self.page(rid), self.call(self.tok, "add_bot", request=rid)), ("done", f"ADDED @{name}"))
        self.assertIn("✅ Claude is connected to @", self.chat(OTHER)[-1])
        T._until(lambda: self.app.BOTS[THIRD].agent == "Claude")

    def test_a_bot_it_adds_declined(self):
        rid = self.bot_for(OTHER, THIRD); self.answer("Decline")
        self.assertEqual((self.page(rid), self.call(self.tok, "add_bot", request=rid)), ("declined", "EXPIRED"))

    def test_a_bot_it_adds_that_another_ai_took_meanwhile(self):
        rid = self.bot_for(OTHER, THIRD)
        signin.sign_in(self.base, self.tg, OTHER, THIRD, "chatgpt", pick=True)
        self.answer("Approve")
        self.assertIn("the request had expired, so the Telegram bot", self.chat(OWNER)[-1])
        self.assertEqual((self.page(rid), self.call(self.tok, "add_bot", request=rid)), ("expired", "EXPIRED"))

    def test_two_of_their_accounts_answer_at_once_and_the_first_decides(self):
        self.link(); self.say(STRANGER, f"/start pick_{self.choice('session_C')}")
        said = []
        def other_declines(*a): del self.tg.meanwhile["answerCallbackQuery"]; said.append(self.answer("Decline", OTHER))
        self.tg.meanwhile["answerCallbackQuery"] = other_declines
        self.assertEqual(self.answer("Approve"), ""); self.assertEqual(said, ["This request has expired."])
        self.assertIn("Claude needs a bot for this session", self.chat(STRANGER)[-1])

    def test_unlinking(self):
        self.link(); self.say(OTHER, "/mybots"); self.press(OTHER, "🔗 Linked accounts"); self.steps(OTHER)
        self.assertEqual(list(self.buttons(OTHER)), ["Unlink @ann", "Unlink this account", "« All bots"])
        self.assertEqual(self.tap(STRANGER, f"m:unl:tg:{OTHER}"), "That account isn't linked with this one.")
        self.press(OTHER, "Unlink this account")
        self.assertEqual(self.steps(OTHER), ["unlinked an account"])
        self.assertTrue(self.chat(OTHER)[-1].startswith("🔗 This account is unlinked"))
        self.say(OTHER, f"/start pick_{self.choice('session_C')}"); self.assertTrue(self.chat(OTHER)[-1].startswith(self.ASKED))

    def test_an_account_moves_to_another_persons_sign_in(self):
        """One account is one person: linked to someone else's sign-in, it's out of this one, which hears of it."""
        self.link(); self.bot(STRANGER, THIRD)
        theirs = signin.sign_in(self.base, self.tg, STRANGER, THIRD, pick=True)["access"]
        rid = json.loads(self.call(theirs, "add_bot")[4:])["request"]
        self.say(OTHER, f"/start add_{rid}"); self.create(OTHER, self.buttons(OTHER)["🤖 Create a new bot"], "3004")
        self.answer("Approve", STRANGER)
        self.assertEqual(self.chat(OWNER)[-1], "One of the accounts linked with yours was linked to another Switchboard sign-in instead.")
        self.say(OTHER, f"/start pick_{self.choice('session_C')}"); self.assertTrue(self.chat(OTHER)[-1].startswith(self.ASKED))


if __name__ == "__main__":
    unittest.main()
