"""Telegram lets a bot write first only to someone who opened its chat. So every notice to a bot's owner goes another way when
it's refused for that (Bot.other_way: the manager bot, on the hosted server), and new code that forgets it fails here.
The watchdog's alerts have tests of their own (test_watchdog.py)."""
import ast, os, pathlib, time, unittest

import setups
from setups import BOT, OWNER, _until

ROOT = pathlib.Path(__file__).resolve().parent.parent
NEVER, BLOCKED = "Bad Request: chat not found", "Forbidden: bot was blocked by the user"
SENDS = {"sendMessage", "sendRichMessage", "sendPhoto", "sendDocument"}
OWNER_NAMES = {"owner", "creator", "creator_fn", "owner_chat"}
# Functions that send, name the owner and don't call other_way, each with why that's right. WhatsApp has none of this: its
# owner is whoever wrote to the agent first, so that chat is always open.
FINE = {
    ("server/apps/telegram/bot.py", "became_ready"): "on_ready gets who was told, and the hosted side tells the creator",
    ("server/apps/telegram/bot.py", "setting_up_note"): "it tries until they open the chat, and the manager bot has just sent them there",
    ("server/apps/telegram/bot.py", "_not_ready_reply"): "it answers a message, so the chat is open",
    ("server/apps/telegram/bot.py", "_held_reply"): "it answers a message, so the chat is open",
    ("server/apps/telegram/bot.py", "tell_owner"): "an /add code: the hosted side asks the manager bot first",
    ("server/apps/telegram/bot.py", "_owner_alert"): "_alert, which calls it, goes another way",
    ("server/apps/telegram/handler.py", "_welcome"): "it sends to the group, and to the owner with tell_owner",
}


class TestOwnerNeverOpenedTheBot(setups.OwnBot, unittest.TestCase):
    def loaded(self): self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(str(x) for x in a))

    def closed(self, why=NEVER, goes=True):
        """The bot, set up, its owner's chat closed to it. What goes another way is in self.went."""
        t = self.set_up(); self.went = []; t.tell_through = lambda t_, text: (self.went.append(text), goes)[1]
        real = t.R.messenger.call
        def call(method, **p):   # the owner's chat refuses, groups don't
            self.tg.refuse, self.tg.refuse_why = (SENDS if str(p.get("chat_id")) == str(OWNER) else ()), why
            try: return real(method, **p)
            finally: self.tg.refuse = ()
        t.R.messenger.call = call
        return t

    def member(self, old, new, by=OWNER, chat=-55, kind="group"):
        self.arrives(my_chat_member={"date": int(time.time()), "chat": {"id": chat, "type": kind, "title": "Fam"}, "from": {"id": by, "first_name": "Eve"},
                                     "old_chat_member": {"status": old, "user": {"id": int(BOT)}}, "new_chat_member": {"status": new, "user": {"id": int(BOT)}}})

    def test_groups(self):
        t = self.closed(); t.R.handler.privacy_on = lambda: False
        self.member("left", "member"); _until(lambda: self.went, "the notice")
        # the manager bot can't take the taps of the bot's buttons: no question about the mode, and it doesn't count as asked
        self.assertEqual(self.went, ["✅ You added me to “Fam”. I'm ready there."]); self.assertNotIn("mode_offered", t.R.access.load())
        self.member("member", "left", by=77); self.assertEqual(self.went[1:], ["ℹ️ I was removed from “Fam” by Eve."])
        self.member("left", "member", by=77, chat=-56); self.assertEqual(len(self.went), 3); self.assertIn("tried to add me to “Fam”", self.went[2])
        self.member("left", "administrator", chat=-1057, kind="channel"); self.assertEqual(len(self.went), 4); self.assertIn("channels aren't supported", self.went[3])

    def test_privacy_mode(self):
        t = self.closed(); t.R.handler.privacy_on = lambda: True
        self.member("left", "member"); self.assertEqual(len(self.went), 2); self.assertIn("My privacy mode is on", self.went[1])

    def test_an_owner_who_blocked_the_bot_is_left_alone(self):
        t = self.closed(BLOCKED); t.R.handler.privacy_on = lambda: True
        self.member("left", "member"); t.waker_note(); self.assertEqual(self.went, [])

    def test_an_open_chat_gets_it_from_the_bot_alone(self):
        t = self.set_up(); went = []; t.tell_through = lambda t_, text: went.append(text); t.R.handler.privacy_on = lambda: False; self.tg.calls.clear()
        self.member("left", "member"); said = [p for p in self.tg.by(BOT, "sendMessage") if p["chat_id"] == str(OWNER)]
        self.assertEqual(len(said), 1); self.assertTrue(said[0]["text"].startswith("✅ You added me to “Fam”. When should I reply in groups?")); self.assertIn("reply_markup", said[0])
        self.assertEqual(went, []); self.assertTrue(t.R.access.load()["mode_offered"])

    def test_claude_duets_waker(self):
        t = self.closed(); t.waiting.add("78"); t.waker_note()
        self.assertEqual(len(self.went), 1); self.assertIn("waker", self.went[0])   # the owner's alone, not of who else waits
        self.assertEqual(sum("told another way" in l for l in self.logs), 1)

    def test_claude_duet_from_before_the_waker(self):
        for goes in (True, False):
            t = self.closed(goes=goes); t.duet = lambda: True
            try: os.remove(t.R.state.path("legacy_update.json"))
            except FileNotFoundError: pass
            t._legacy_update(); t._legacy_update()
            self.assertEqual(len(self.went), 1); self.assertIn("Switchboard update: one step needed", self.went[0]); self.assertNotIn("**", self.went[0]); self.assertNotIn("`", self.went[0])
            self.assertEqual(sum("asked another way" in l for l in self.logs), 1)   # once, for the one that went
            self.tearDown(); logs = self.logs; self.setUp(); self.logs[:] = logs

    def test_grok_bots_update(self):
        for goes, kept in ((True, True), (False, "unreachable")):
            t = self.closed(goes=goes)
            with t.grok._edit() as g: g.clear(); g.update(router={"url": "http://127.0.0.1:1/", "key": "k"}, v=1)
            t.grok.start(); t.grok.start(); self.assertEqual(len(self.went), 1); self.assertIn("one step needed", self.went[0]); self.assertNotIn("```", self.went[0])
            self.assertEqual(t.grok._load()["update_sent"], kept); self.tearDown(); self.setUp()

    def test_grok_bots_message_that_is_too_long(self):
        t = self.closed(); d = {"chat_id": "-55", "group": "Fam", "text": "x"}
        t.grok.too_long(d); t.grok.too_long(d); self.assertEqual(len(self.went), 1); self.assertIn("I couldn't read a message in", self.went[0])   # once a day


class TestEveryNoticeHasAnotherWay(unittest.TestCase):
    def test_who_sends_to_the_owner(self):
        found = set()
        for path in sorted((ROOT / "server").rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            if name.startswith("server/apps/whatsapp/"): continue
            for f in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and self.sends(f) and self.names(f) & OWNER_NAMES and not self.names(f) & {"other_way", "OTHER_WAY"}:
                    found.add((name, f.name))
        self.assertEqual(found - set(FINE), set(), "sends to the owner with no other way when they never opened the bot's chat: use R.handler.tell_owner or "
                                                   "Bot.other_way (AGENTS.md, Rules), or say in FINE why it needs none")
        self.assertEqual(set(FINE) - found, set(), "no longer needed in FINE")

    def names(self, f):
        return {n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else n.arg for n in ast.walk(f) if isinstance(n, (ast.Name, ast.Attribute, ast.arg))}

    def sends(self, f):
        calls = [n for n in ast.walk(f) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        return any(c.func.attr in ("send", "say") or c.func.attr in ("call", "upload") and c.args and getattr(c.args[0], "value", None) in SENDS for c in calls)


if __name__ == "__main__":
    unittest.main()
