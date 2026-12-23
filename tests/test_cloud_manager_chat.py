"""Switchboard Cloud, offline: a person's chat with the manager bot, as they see it: each message as last edited, its buttons,
and what pops up when they tap. What expired, or isn't theirs, is refused and says so. And the log has each step they took,
which is how support sees where someone got stuck. Its set-up is setups.OneBot, plus the log."""
import json, os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inside as T   # noqa: E402
import setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

SECOND, THIRD, STRANGER = "3002", "3003", 70


class ManagerChat(setups.OneBot):
    def setUp(self):
        super().setUp()
        self.logs = []; signin.log_to(self.app, lambda *a: self.logs.append(" ".join(str(x) for x in a)))
        signin.wait_for_taps(self.app, 1); self.clock = signin.clock(self.app)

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
    def open_sign_in(self, uid, platform="claude"):
        """A sign-in's page, opened and taken to the manager bot by uid."""
        lg = signin.open_page(self.base, platform); self.say(uid, f"/start login_{lg['nonce']}"); return lg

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
        self.assertEqual(self.chat(OWNER)[-1], "This sign-in link has expired. Start again from Claude, ChatGPT, Grok Bot or Muse.")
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
    def tool(self, tok, name, **a): return self.call(tok, name, **a)

    def asked(self, tok, name="add_bot", **a):
        """What an agent's add_bot or router_setup asks its person for: (the word, the request's id)."""
        word, _, rest = self.tool(tok, name, **a).partition(" "); return word, json.loads(rest)["request"]

    def test_an_agent_asks_for_a_bot_they_have(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND); self.bot(STRANGER, THIRD); self.steps(OWNER)
        word, rid = self.asked(tok, bot=f"@bot{SECOND}")
        self.assertEqual(word, "CONFIRM")
        self.press(OWNER, f"✅ Connect @bot{SECOND}")
        self.assertEqual(self.chat(OWNER)[-1], f"✅ Claude is connected to @bot{SECOND}. Go back to Claude to finish.")
        self.assertEqual(self.tool(tok, "add_bot", request=rid), f"ADDED @bot{SECOND}")
        T._until(lambda: self.app.BOTS[SECOND].agent == "Claude")
        self.assertEqual(self.steps(OWNER), [f"[{SECOND}]: asked Claude to connect an existing bot", f"[{SECOND}]: added a bot to Claude"])
        self.assertEqual(self.tap(OWNER, f"add:{rid}"), "This request has expired. Ask your agent again.")   # done already

    def test_an_agent_asks_for_a_bot_another_ai_takes_meanwhile(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND)
        _, rid = self.asked(tok, bot=f"@bot{SECOND}")
        signin.sign_in(self.base, self.tg, OWNER, SECOND, "chatgpt", pick=True)
        self.assertEqual(self.tap(OWNER, f"add:{rid}"), "That bot isn't yours to connect.")
        self.assertTrue(self.tool(tok, "add_bot", request=rid).startswith("WAITING"))

    def test_an_agent_asks_for_a_new_bot_and_they_pick_one_they_have(self):
        self.bot(OWNER); tok = self.login(OWNER); self.bot(OWNER, SECOND); self.bot(STRANGER, THIRD); self.steps(OWNER)
        _, rid = self.asked(tok)
        self.assertEqual(self.tap(OWNER, f"ad:{rid}:{SECOND}"), "This request has expired. Ask your agent again.")   # before they opened its link
        self.say(OWNER, f"/start add_{rid}")
        self.assertEqual(list(self.buttons(OWNER)), [f"✅ Use @bot{SECOND}", "🤖 Create a new bot"])
        self.assertEqual(self.tap(OWNER, f"ad:{rid}:{THIRD}"), "That bot isn't yours to connect.")
        self.press(OWNER, f"✅ Use @bot{SECOND}")
        self.assertEqual(self.chat(OWNER)[-1], f"✅ Claude is connected to @bot{SECOND}. Go back to Claude to finish.")
        self.assertEqual(self.tool(tok, "add_bot", request=rid), f"ADDED @bot{SECOND}")
        T._until(lambda: self.app.BOTS[SECOND].agent == "Claude")
        self.assertEqual(self.steps(OWNER)[0], "asked Claude for another bot")

    def test_two_agents_ask_and_the_bots_name_says_whose_it_is(self):
        """The person opens both links, and creates the bot from the first one: it goes to that agent, not to the last that asked."""
        self.bot(OWNER); claude = self.login(OWNER)
        chatgpt = signin.sign_in(self.base, self.tg, OWNER, SECOND, "chatgpt")["access"]
        (_, first), (_, last) = self.asked(claude), self.asked(chatgpt)
        self.say(OWNER, f"/start add_{first}"); link = self.buttons(OWNER)["🤖 Create a new bot"]
        self.say(OWNER, f"/start add_{last}")
        signin.to_manager(self.base, self.tg, managed_bot={"user": {"id": OWNER}, "bot": {"id": int(THIRD), "username": link.split("/")[-1].split("?")[0]}})
        T._until(lambda: THIRD in self.app.BOTS and self.app.BOTS[THIRD].username)
        self.assertEqual(self.tool(claude, "add_bot", request=first), f"ADDED @bot{THIRD}")
        self.assertTrue(self.tool(chatgpt, "add_bot", request=last).startswith("WAITING"))


if __name__ == "__main__":
    unittest.main()
