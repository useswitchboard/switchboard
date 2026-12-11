"""Switchboard Cloud, offline: the server log tells how far each person got through onboarding, and whether each
manager-bot message reached them. Every step is one "onboard <user> [<bot>]: <step>" line; every manager message is
"manager → <chat> <what>: sent" or "failed: <Telegram's reason>". Ids and labels only, never what anyone wrote.
Uses test_cloud_managed_changes' set-up: a bot created, signed in, claimed, router up."""
import io, json, os, sys, unittest
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402
import test_cloud_managed_changes as MC   # noqa: E402
BOT, OWNER = MC.BOT, MC.OWNER

SECRET = "my bank PIN is 4321"


class RefusingH(MC.RotatingH):
    """The fake API, plus sendMessage refused for chats in server.refuse: {(bot, chat): Telegram's description}."""
    def do_POST(self):
        tok, method = self.path.split("/")[1:3]; bot = tok[3:].split(":")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        chat = {k: v[0] for k, v in parse_qs(body.decode(errors="replace")).items()}.get("chat_id")
        why = self.server.refuse.get((bot, chat)) if method == "sendMessage" else None
        if why:
            out = json.dumps({"ok": False, "error_code": 403, "description": why}).encode()
            self.send_response(403); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
            return
        self.rfile = io.BytesIO(body); self.headers.replace_header("Content-Length", str(len(body)))
        super().do_POST()


class TestOnboardingLog(MC.TestManagedBotChanges):
    test_new_bot_is_onboarded_once = test_new_token = test_new_owner = None   # those run in their own module

    def setUp(self):
        super().setUp()
        self.tg.RequestHandlerClass = RefusingH; self.tg.refuse = {}
        self.logs = []
        cap = lambda *a: self.logs.append(" ".join(str(x) for x in a))
        self.app.log = cap; self.app.AUTH.log = cap   # tenants get app.log when they start

    def lines(self, prefix): return [l for l in self.logs if l.startswith(prefix)]

    def test_each_step_is_logged_once_without_text(self):
        t, _ = self.set_up()
        self.dm(OWNER, SECRET); self.dm(OWNER, "again")
        T._until(lambda: any("first message to the bot" in l for l in self.logs))
        steps = [l.split(": ", 1)[1] for l in self.lines(f"onboard {OWNER}")]
        for s in ("bot created", "opened a sign-in from Claude, 1 bot(s) of theirs offered", "picked an existing bot",
                  "confirmed the existing bot", "connected to Claude", "agent signed in (claude)",
                  "first message to the bot"):
            self.assertEqual(steps.count(s), 1, (s, steps))
        self.assertIn(f"onboard {OWNER} [{BOT}]: bot created", self.logs)
        self.assertTrue(any(s.startswith("Claude set up, bot ready") for s in steps), steps)
        self.assertIn(f"manager → {OWNER} next steps: sent", self.logs)
        self.assertFalse(any("4321" in l or "again" in l for l in self.logs))

    def test_a_refused_manager_message_says_why(self):
        self.tg.refuse[("1000", "77")] = "Forbidden: bot was blocked by the user"
        self.mgr({"message": {"chat": {"id": 77, "type": "private"}, "from": {"id": 77}, "text": "hi"}})
        T._until(lambda: self.lines("manager → 77"))
        self.assertEqual(self.lines("manager → 77"), ["manager → 77 welcome: failed: Forbidden: bot was blocked by the user"])
        self.assertIn("onboard 77: started the manager bot, no bot yet", self.logs)

    def test_ready_notice_falls_back_to_the_manager_and_both_are_logged(self):
        why = "Forbidden: bot can't initiate conversation with a user"
        self.tg.refuse[(BOT, str(OWNER))] = why   # the creator never started their new bot
        self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.TENANTS and self.app.TENANTS[BOT].username)
        tok = self.login(OWNER)
        self.call(tok, "router_setup", session_id="session_A")
        self.call(tok, "route_set", key=str(OWNER), session_id="session_W", title="Owner")
        T._until(lambda: self.lines(f"manager → {OWNER} bot ready"))
        self.assertIn(f"[{BOT}] ready notice to {OWNER} failed: {why}", self.logs)
        self.assertEqual(self.lines(f"manager → {OWNER} bot ready"), [f"manager → {OWNER} bot ready: sent"])
        self.assertIn(f"onboard {OWNER} [{BOT}]: Claude set up, bot ready", self.logs)

    def test_first_group_is_logged_once(self):
        t, _ = self.set_up()
        for _ in range(2):
            self.n += 1
            T._post(f"{self.base}/tg/{BOT}/{t.webhook_path}", json.dumps({"update_id": self.n, "my_chat_member": {
                "chat": {"id": -100, "type": "supergroup", "title": SECRET}, "from": {"id": OWNER}, "date": 1,
                "new_chat_member": {"status": "member", "user": {"id": int(BOT)}}}}).encode(),
                {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})
        T._until(lambda: any("added the bot to a group" in l for l in self.logs))
        self.assertEqual(self.lines(f"onboard {OWNER} [{BOT}]: added the bot to a group"),
                         [f"onboard {OWNER} [{BOT}]: added the bot to a group"])
        self.assertFalse(any("4321" in l for l in self.logs))


if __name__ == "__main__":
    unittest.main()
