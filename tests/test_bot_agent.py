"""A Telegram bot takes its agent's looks, and says how its setup goes (server/apps/telegram/bot.py): its picture and menu for
each agent, what it tells its creator while it's being set up, and what it asks of Telegram when it starts."""
import json, os, threading, types, unittest, unittest.mock

import setups
from inside import ROOT, wait_for
from setups import BOT, OWNER


class TestTheAgentsLooks(setups.WebServer, unittest.TestCase):
    ENV = {"RELAY_SHARE": "1"}

    def setUp(self):
        super().setUp(); self.t = self.app.start_telegram_bot(BOT, f"{BOT}:made-up"); self.t.setup_done.join(10)
        self.photos = []; self.t._upload_photo = self.photos.append   # one that's sent as it is

    def offers_a_new_picture(self): return next("newavatar" in p["commands"] for p in reversed(self.tg.by(BOT, "setMyCommands")) if "status" in p["commands"])

    def test_each_agents_picture(self):
        """Its own mark, never a generated one, and the menu doesn't offer to generate one. Claude's is generated."""
        t = self.t; own = os.path.join(t.dir, "avatar.png")
        for agent, file in {"ChatGPT": "chatgpt", "Codex": "codex", "Dots": "dot", "Claude Duet": "duet", "Grok Build": "grokbuild", "Grok Bot": "grokbot"}.items():
            with self.subTest(agent):
                t.set_agent("Claude"); self.assertTrue(t.R.identity.generates_avatars()); wait_for(self.offers_a_new_picture, "Claude's menu")
                self.photos.clear(); t.set_agent(agent); self.assertFalse(t.R.identity.generates_avatars())
                mark = os.path.join(ROOT, "server", "static", file + "-avatar.png"); self.assertEqual(t.R.identity.own_avatar(), mark)
                with open(mark, "rb") as f: self.assertEqual(self.photos, [f.read()])
                wait_for(lambda: not self.offers_a_new_picture(), "a menu without /newavatar")
        # a Muse's, a Grok Bot's and Dots' own, once they gave one
        for agent in ("Muse", "Grok Bot", "Dots"):
            with self.subTest(agent):
                t.set_agent(agent); self.photos.clear()
                with open(own, "wb") as f: f.write(b"\x89PNG made up")
                t.apply_identity(); self.assertEqual(self.photos, [b"\x89PNG made up"])
        t.set_agent("Muse"); self.photos.clear(); self.assertFalse(t.R.identity.own_avatar()); t.apply_identity(); self.assertEqual(self.photos, [])   # it gave none yet: the bot's stays

    def test_the_next_agent_doesnt_get_the_last_ones_name_and_picture(self):
        t = self.t; t.set_agent("Muse")
        for name in ("name.txt", "avatar.png"):
            with open(os.path.join(t.dir, name), "w") as f: f.write("Nova")
        t.apply_identity(); self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "Nova")
        t.set_agent("Grok Bot"); self.assertEqual(self.tg.by(BOT, "setMyName")[-1]["name"], "Grok Bot"); self.assertFalse({"name.txt", "avatar.png"} & set(os.listdir(t.dir)))

    def test_a_bot_has_its_products_name(self):
        names, agents = {}, ("Claude", "Claude Duet", "ChatGPT", "Codex", "Dots", "Grok Bot", "Grok Build", "Antigravity", "Muse")
        for agent in agents: self.t.set_agent(agent); names[agent] = self.tg.by(BOT, "setMyName")[-1]["name"]
        self.assertEqual(names, {a: a for a in agents})

    def test_a_bot_with_an_old_name_keeps_it_until_its_agent_changes(self):
        """"GrokBot" and "Dot" were our names for them. A new picture alone, or a restart, doesn't rename the bot."""
        t = self.t; name = lambda: self.tg.by(BOT, "setMyName")[-1]["name"]
        for agent, old in (("Grok Bot", "GrokBot"), ("Dots", "Dot")):
            with self.subTest(agent):
                t.set_agent(agent); a = t.R.access.load(); a["name_set"] = old; t.R.access.save(a)
                t.R.messenger.call("setMyName", name=old); before = len(self.tg.by(BOT, "setMyName"))
                t.set_agent(agent); self.assertEqual(len(self.tg.by(BOT, "setMyName")), before)
                with open(os.path.join(t.dir, "avatar.png"), "wb") as f: f.write(b"\x89PNG made up")
                t.apply_identity(); self.assertEqual(name(), old)
                self.assertFalse(t.R.identity._named_by_owner())   # ours, so the next agent's name replaces it
                t.set_agent("Claude"); self.assertEqual(name(), "Claude")
                t.set_agent(agent); self.assertEqual(name(), agent)


class TestBeforeSetup(setups.WebServer, unittest.TestCase):
    ENV = {"RELAY_SHARE": "1"}

    def setUp(self):
        super().setUp(); self.t = self.app.start_telegram_bot(BOT, f"{BOT}:made-up"); self.t.setup_done.join(10)
        self.t.support_fn = lambda: "manager_bot"

    def writes(self, who=OWNER):
        """A message from them; returns what the bot has told them so far."""
        self.t.take_update({"update_id": 1, "message": {"message_id": 1, "chat": {"id": who, "type": "private"}, "from": {"id": who}, "text": "hi"}})
        return [p["text"] for p in self.tg.by(BOT, "sendMessage") if str(p["chat_id"]) == str(who)]

    def later(self, who=OWNER): self.t.noted[str(who)] -= 61

    def test_the_owner_hears_that_setup_is_still_in_progress(self):
        first = self.writes(); self.assertEqual(len(first), 1); self.assertTrue(first[0].startswith("⏳ Almost there"), first)
        self.assertEqual(len(self.writes()), 1)   # seconds later: not said again
        self.later(); said = self.writes(); self.assertEqual(len(said), 2)
        for part in ("still in progress", "didn't get your message", "Check Claude", "tap the button below"): self.assertIn(part, said[1])
        self.later(); self.assertEqual(len(self.writes()), 3)
        self.t.R.router.config_ = lambda: {"session_id": "s"}; self.later(); self.assertEqual(len(self.writes()), 3)   # set up: no more

    def test_without_a_manager_bot_there_is_no_support_line(self):
        self.t.support_fn = lambda: None; self.writes(); self.later(); self.assertNotIn("something is wrong", self.writes()[1]); self.assertEqual(self.buttons(), [None, None])

    def buttons(self, who=OWNER): return [json.loads(p["reply_markup"])["inline_keyboard"] if p.get("reply_markup") else None for p in self.tg.by(BOT, "sendMessage") if str(p["chat_id"]) == str(who)]

    def test_each_answer_has_the_way_to_support(self):
        """Such as to /help, which somebody whose setup didn't finish wrote to the bot."""
        need = [[{"text": "💬 I need help", "url": f"https://t.me/manager_bot?start=help_{BOT}"}]]
        self.writes(); self.later(); self.writes(); self.assertEqual(self.buttons(), [need, need])
        a = self.t.R.access.load(); a["allowFrom"].append("99"); self.t.R.access.save(a)
        self.writes(99); self.assertEqual(self.buttons(99), [None])   # it isn't their bot

    def test_help_has_the_way_to_support(self):
        """In the owner's own chat only: not for someone they let in, nor in a group."""
        sent = []; H = self.t.R.handler
        a = self.t.R.access.load(); a.update(owner=str(OWNER)); self.t.R.access.save(a)
        def help_in(chat, kind="private"):
            sent.clear(); H.owner_command({"message_id": 1, "chat": {"id": chat, "type": kind}, "from": {"id": OWNER}, "text": "/help"}, "/help"); return sent[0]
        with unittest.mock.patch.object(self.t.R.messenger, "call", lambda method, **p: sent.append(p) or {"ok": True, "result": {"message_id": 1}}):
            self.assertEqual(json.loads(help_in(OWNER)["reply_markup"])["inline_keyboard"][0][0], {"text": "💬 I need help", "url": f"https://t.me/manager_bot?start=help_{BOT}"})
            for chat, kind in ((99, "private"), (-100555, "supergroup")): self.assertNotIn("reply_markup", help_in(chat, kind))
            self.t.support_fn = lambda: None; self.assertNotIn("reply_markup", help_in(OWNER))   # your own server

    def test_someone_the_owner_let_in_is_told_once(self):
        self.writes(); a = self.t.R.access.load(); a["allowFrom"].append("99"); self.t.R.access.save(a)   # anyone else: test_setup_strangers.py
        self.writes(99); self.later(99); self.assertEqual(len(self.writes(99)), 1)


class TestItsStart(setups.WebServer, unittest.TestCase):
    ENV = {"RELAY_SHARE": "1"}

    def start(self): t = self.app.start_telegram_bot(BOT, f"{BOT}:made-up"); t.setup_done.join(10); return t

    def test_what_it_asks_telegram_for(self):
        """Its menu, its empty profile text and, once, to hear other bots in groups. Then a chat it works on shows "typing"."""
        t = self.start(); self.assertTrue(self.tg.by(BOT, "setMyCommands")); self.assertTrue(self.tg.by(BOT, "setMyDescription"))
        settings = self.tg.by(BOT, "setMySettings"); self.assertEqual([p["can_communicate_with_bots"] for p in settings], ["true"])
        with open(os.path.join(t.R.config.TYP, str(OWNER)), "w"): pass
        t.R.messenger._BUSY.set()   # as mark_typing does: an idle bot's loop sleeps
        wait_for(lambda: self.tg.by(BOT, "sendChatAction"), "typing")
        self.app.stop_bot(BOT); self.start(); self.assertEqual(len(self.tg.by(BOT, "setMySettings")), 1)

    def test_its_first_menu_is_its_agents(self):
        """Only Claude's offers to generate a picture: it's in the first menu, before the start names the agent to the bot."""
        def fit_out(t): said = iter(["Claude"]); t.agent_fn, t.creator_fn = lambda: next(said, None), lambda: OWNER
        self.accounts.fit_out = fit_out; self.start(); self.assertIn("newavatar", next(p["commands"] for p in self.tg.by(BOT, "setMyCommands") if "status" in p["commands"]))

    def test_a_duet_from_before_the_waker(self):
        """Its owner is asked, once, to set it up again."""
        d = self.start().dir; self.app.stop_bot(BOT); asked = lambda: sum("Switchboard update" in str(p) for _, _, p in self.tg.calls)
        with open(os.path.join(d, "router.json"), "w") as f: json.dump({"session_id": "duet", "duet": True}, f)
        for _ in range(2): self.start(); self.assertEqual(asked(), 1); self.app.stop_bot(BOT)

    def test_its_creator_wrote_first(self):
        """They were answered that it's being set up, so the bot doesn't say it again by itself."""
        t = self.start(); t.take_update({"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER, "first_name": "Ann"}, "text": "hi"}})
        t.setting_up_note(); self.assertEqual(len(self.tg.by(BOT, "sendMessage")), 1)

    def test_its_creator_hears_that_its_being_set_up_and_then_that_its_ready(self):
        """Telegram lets it write only once they started it, so it tries again for a while. Then they aren't told the same again."""
        heard = []; self.app.reports.listen(types.SimpleNamespace(ready_notice=lambda *a: heard.append(("ready", *a)), onboard_step=lambda *a: heard.append(a)))
        t = self.start(); told = []; t.on_ready = lambda t, told_: told.append((t.id, told_)); says = lambda: [p["text"][:1] for p in self.tg.by(BOT, "sendMessage")]
        self.tg.refuse = {"sendMessage"}; th = threading.Thread(target=t.setting_up_note, kwargs={"tries": 100, "every": 0.1}, daemon=True); th.start()
        wait_for(lambda: len(says()) > 1, "a second try"); self.assertLess(len(says()), 20); self.tg.refuse = (); th.join(10); n = len(says())
        self.assertEqual(t.waiting, {str(OWNER)})
        t.take_update({"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER, "first_name": "Ann"}, "text": "hi"}})
        t.setting_up_note(); self.assertEqual(len(says()), n)
        def bob(text): t.take_update({"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": 60, "type": "private"}, "from": {"id": 60, "first_name": "Bob"}, "text": text}})
        a = t.R.access.load(); a["allowFrom"].append("60"); t.R.access.save(a)   # let in by its owner
        bob("hi"); bob("hello?"); self.assertEqual([p["chat_id"] for p in self.tg.by(BOT, "sendMessage")[n:]], ["60"]); n += 1   # told once, and that it's ready too
        for _ in range(2): t.call_tool("router_setup", {"session_id": "session_A"}, None, "claude")
        self.assertEqual({p["chat_id"]: p["text"][:1] for p in self.tg.by(BOT, "sendMessage")[n:]}, {str(OWNER): "🟢", "60": "🟢"}); self.assertEqual(len(says()), n + 2)
        self.assertEqual(told, [(BOT, {str(OWNER), "60"})]); self.assertEqual(t.waiting, set())
        self.assertEqual(heard, [("ready", OWNER, BOT, True, "Claude")]); heard.clear()
        # and whoever counts hears of its owner's first message and its first group, once each
        def arrives(**what): t.take_update({"update_id": 2, **what})
        ann = {"id": OWNER, "first_name": "Ann"}; team = {"id": -1001, "type": "supergroup", "title": "Team"}
        for _ in range(2): arrives(message={"message_id": 2, "date": 1, "chat": {"id": OWNER, "type": "private"}, "from": ann, "text": "hi"})
        for _ in range(2): arrives(my_chat_member={"chat": team, "from": ann, "date": 1, "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}})
        self.assertEqual([(str(who), *rest) for who, *rest in heard], [(str(OWNER), "first message to the bot", BOT), (str(OWNER), "added the bot to a group", BOT)])


if __name__ == "__main__":
    unittest.main()
