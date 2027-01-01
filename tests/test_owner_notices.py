"""Telegram lets a bot write first only to someone who opened its chat. So every notice to a bot's owner goes another way when
it's refused for that (the manager bot, on the hosted server). One function decides that, tell_owner, and new code that
sends to the owner without it fails here.
The watchdog's alerts have tests of their own (test_watchdog.py)."""
import ast, os, pathlib, time, unittest

import setups
from setups import BOT, OWNER, _until

ROOT = pathlib.Path(__file__).resolve().parent.parent
NEVER, BLOCKED = "Bad Request: chat not found", "Forbidden: bot was blocked by the user"
SENDS = {"sendMessage", "sendRichMessage", "sendPhoto", "sendDocument"}
OWNER_NAMES = {"owner", "creator", "creator_fn", "owner_chat"}
# Functions that send by themselves and name the owner, each with why that's right. WhatsApp has none of this: its
# owner is whoever wrote to the agent first, so that chat is always open.
FINE = {
    ("server/apps/telegram/bot.py", "became_ready"): "on_ready gets who was told, and the hosted side tells the creator",
    ("server/apps/telegram/bot.py", "setting_up_note"): "it tries until they open the chat, and the manager bot has just sent them there",
    ("server/apps/telegram/bot.py", "tell_setting_up"): "the same, for a bot that is set up again: they hear it there when they write",
    ("server/apps/telegram/bot.py", "_not_ready_reply"): "it answers a message, so the chat is open",
    ("server/apps/telegram/handler.py", "tell_owner"): "the one function that decides the way",
    ("server/apps/telegram/handler.py", "_welcome"): "it sends to the group, and to the owner with tell_owner",
    ("server/apps/telegram/bot.py", "waker_note"): "it sends to who else waits, and to the owner with tell_owner",
    ("server/agents/grokbot/__init__.py", "too_long"): "it answers a message, and tells the owner with tell_owner",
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
        self.member("left", "member"); self.assertEqual(self.went, ["✅ You added me to “Fam”.\n\n⚠️ My privacy mode is on, so there I only see /send@bot3001 and replies to me. "
                                     "To fix it: open @BotFather → /setprivacy → @bot3001 → Disable, then remove me from the group and add me back."])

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
            self.assertEqual(len(self.went), 1); self.assertIn("Switchboard update: one step needed", self.went[0]); self.assertNotIn("**", self.went[0]); self.assertIn("Paste this in #switchboard-router in Claude Duet:\n```\nSet up ", self.went[0])   # what to copy keeps its marks, and only that
            self.assertEqual(sum("owner asked to set up again" in l for l in self.logs), 1)   # once, for the one that went
            self.tearDown(); logs = self.logs; self.setUp(); self.logs[:] = logs

    def test_an_owners_command_that_fails_in_a_group(self):
        t = self.set_up(); t.R.identity.generates_avatars = lambda: True; t.R.identity.set_avatar = lambda **k: None
        def broken(*a): raise RuntimeError("no such luck")
        may, t.R.messenger.set_group_photo = [False], broken
        t.R.messenger.can_change_info = lambda chat: may[0]; t.R.messenger.fetch_image = lambda m: "x"
        square = t.R.handler.handle.__globals__["square_image"]; t.R.handler.handle.__globals__["square_image"] = lambda src: b"x"
        self.addCleanup(t.R.handler.handle.__globals__.__setitem__, "square_image", square)
        def said(text, **chat):
            self.tg.calls.clear(); self.dm(OWNER, text, **chat); return [(p["chat_id"], p["text"]) for p in self.tg.by(BOT, "sendMessage")]
        fam, me = {"id": -55, "type": "group", "title": "Fam"}, str(OWNER)
        for cmd in ("/groupphoto", "/groupdesc", "/refreshgroup"):
            ((there, text),) = said(cmd, **fam); self.assertEqual(there, "-55"); self.assertIn("An admin here has to make me an admin first", text)   # they can do it, and the owner has no special power there
        self.assertEqual(said("/newavatar", **fam), [(me, "⚠️ Couldn't set a new profile picture, sorry.")])
        self.assertEqual(said("/newavatar"), [(me, "⚠️ Couldn't set a new profile picture, sorry.")])   # and in their own chat, there
        may[0] = True; self.tg.calls.clear()
        self.arrives(message={"message_id": 900, "date": int(time.time()), "text": "/groupphoto", "chat": fam, "from": {"id": OWNER, "first_name": "U"},
                              "reply_to_message": {"message_id": 1, "photo": [{"file_id": "p"}]}})
        self.assertEqual([(p["chat_id"], p["text"]) for p in self.tg.by(BOT, "sendMessage")], [(me, "⚠️ Couldn't set the group photo of “Fam”: no such luck")])

    def test_grok_bots_update(self):
        for goes, kept in ((True, True), (False, "unreachable")):
            t = self.closed(goes=goes)
            with t.grok._edit() as g: g.clear(); g.update(router={"url": "http://127.0.0.1:1/", "key": "k"}, v=1)
            t.grok.start(); t.grok.start(); self.assertEqual(len(self.went), 1); self.assertIn("one step needed", self.went[0]); self.assertIn(":\n```\nSet up https://cloud.test/setup.md\n```\n", self.went[0])
            self.assertEqual(t.grok._load()["update_sent"], kept); self.tearDown(); self.setUp()

    def test_one_message_for_a_problem_that_goes_on(self):
        t = self.set_up(); self.tg.calls.clear(); did = lambda: [(m, p.get("text")) for m in ("sendMessage", "editMessageText", "deleteMessage") for p in self.tg.by(BOT, m)]
        note = t.retell_owner("one"); self.assertEqual(did(), [("sendMessage", "one")])
        self.assertEqual(t.retell_owner("two", note), note); self.assertEqual(did(), [("sendMessage", "one")])   # they know
        self.tg.calls.clear(); again = t.retell_owner("three", dict(note, at=time.time() - 86401)); self.assertEqual(did(), [("sendMessage", "three"), ("deleteMessage", None)]); self.assertNotEqual(again["id"], note["id"])   # a day later: a new one in its place
        self.tg.calls.clear(); self.tg.refuse, self.tg.refuse_why = {"deleteMessage"}, "Bad Request: message can't be deleted"   # older than 48 hours: it stays, and the owner still hears it
        t.retell_owner("three", dict(note, at=1)); self.assertEqual(did(), [("sendMessage", "three"), ("deleteMessage", None)])
        self.tg.calls.clear(); self.tg.refuse, self.tg.refuse_why = {"sendMessage"}, "Forbidden: bot was blocked by the user"   # the new one doesn't arrive: the one before stays, and is still the one the next takes the place of
        self.assertEqual(t.retell_owner("three", dict(note, at=1))["id"], note["id"]); self.assertEqual(self.tg.by(BOT, "deleteMessage"), [])
        self.tg.calls.clear(); self.tg.refuse = (); t.retell_owner("solved", note, over=True); self.assertEqual(did(), [("sendMessage", "solved"), ("deleteMessage", None)])   # news too
        self.tg.calls.clear(); t.retell_owner("over", {"at": 1}, over=True); self.assertEqual(did(), [])   # told another way: nothing to take the place of
        t.retell_owner("again", {"at": time.time() - 86000}); self.assertEqual(did(), []); t.retell_owner("again", {"at": time.time() - 86401}); self.assertEqual(did(), [("sendMessage", "again")])   # nor to take away: once a day

    def test_grok_bots_message_that_is_too_long(self):
        t = self.closed(); d = {"chat_id": "-55", "group": "Fam", "from": "Eve", "text": "x"}; self.tg.calls.clear()
        t.grok.too_long(d); t.grok.too_long(d); self.assertEqual(len(self.went), 1); self.assertIn("I can't read long messages", self.went[0])   # once a day
        self.assertEqual([p["chat_id"] for m in SENDS for p in self.tg.by(BOT, m)].count("-55"), 2)   # and each time, whoever wrote hears it there


# Who tells the owner something without server/outage.py, each with why that's no alert that the agent stopped
NO_OUTAGE = {
    ("server/outage.py", "tell"): "the one that decides", ("server/outage.py", "back"): "the one that decides", ("server/outage.py", "tapped"): "the one that decides",
    ("server/agents/grokbot/__init__.py", "start"): "an update that its owner makes, once",
    ("server/agents/muse/quiet.py", "_old_job"): "what to paste to repair it, once per bot, after the question went unanswered",
    ("server/apps/telegram/bot.py", "_app_reply"): "it answers their message", ("server/apps/telegram/bot.py", "tell_owner"): "it is tell_owner",
    ("server/apps/telegram/bot.py", "waker_note"): "a step of the setup",
    ("server/apps/telegram/handler.py", "_welcome"): "a group", ("server/apps/telegram/handler.py", "on_membership"): "a group",
    ("server/apps/telegram/handler.py", "_failed"): "it answers their command", ("server/apps/telegram/handler.py", "owner_command"): "it answers their command",
    ("server/apps/telegram/handler.py", "tell_owner_instead"): "for retell_owner", ("server/apps/whatsapp/bot.py", "retell_owner"): "any other problem that goes on",
    ("server/bot.py", "_legacy_update"): "an update that its owner makes, once",
}


class TestEveryNoticeHasAnotherWay(unittest.TestCase):
    def test_an_alert_that_the_agent_stopped_goes_through_outage(self):
        found = set()
        for path in sorted((ROOT / "server").rglob("*.py")):
            for f in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(f, ast.FunctionDef) and any(isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "tell_owner" for n in ast.walk(f)): found.add((path.relative_to(ROOT).as_posix(), f.name))
        self.assertEqual(found - set(NO_OUTAGE), set(), "that the agent stopped is for Bot.outage to tell (AGENTS.md, Rules). If this is something else, say in NO_OUTAGE what")
        self.assertEqual(set(NO_OUTAGE) - found, set(), "no longer needed in NO_OUTAGE")

    def test_who_sends_to_the_owner(self):
        found = set()
        for path in sorted((ROOT / "server").rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            if name.startswith("server/apps/whatsapp/"): continue
            for f in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and self.sends(f) and self.names(f) & OWNER_NAMES:
                    found.add((name, f.name))
        self.assertEqual(found - set(FINE), set(), "sends to the owner by itself: use tell_owner (AGENTS.md, Rules), or say in FINE why it needn't")
        self.assertEqual(set(FINE) - found, set(), "no longer needed in FINE")

    def test_a_second_wording_is_only_for_a_text_with_buttons(self):
        """The other way passes the bot's words on and says whose they are, so a notice needs one wording. Only a text that asks
        for a tap has another one (other), as the taps reach the bot alone."""
        found = set()
        for path in sorted((ROOT / "server").rglob("*.py")):
            for c in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not (isinstance(c, ast.Call) and getattr(c.func, "attr", getattr(c.func, "id", "")) in ("tell_owner", "tell_owner_instead")): continue
                given = {k.arg for k in c.keywords}
                if "other" in given and "reply_markup" not in given: found.add((path.relative_to(ROOT).as_posix(), c.lineno))
        self.assertEqual(found, set(), "a second wording (other=) without buttons: write the notice once, as the bot says it")

    def names(self, f):
        return {n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else n.arg for n in ast.walk(f) if isinstance(n, (ast.Name, ast.Attribute, ast.arg))}

    def sends(self, f):
        calls = [n for n in ast.walk(f) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        return any(c.func.attr in ("send", "say") or c.func.attr in ("call", "upload") and c.args and getattr(c.args[0], "value", None) in SENDS for c in calls)


if __name__ == "__main__":
    unittest.main()
