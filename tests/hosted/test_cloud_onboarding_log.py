"""Switchboard Cloud, offline: the server log tells how far each person got through onboarding, and whether each
manager-bot message reached them. Every step is one "onboard <user> [<bot>]: <step>" line; every manager message is
"manager → <chat> <what>: sent" or "failed: <Telegram's reason>". Ids and labels only, never what anyone wrote.
Its set-up is hosted_setups.OneBot: a bot created, signed in, claimed, router up."""
import io, json, os, re, secrets, sys, time, unittest
from unittest import mock
from urllib.parse import parse_qs

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402

SECRET = "my bank PIN is 4321"
WORDS = "bank PIN"   # what the logs are searched for. Not the digits: a log line holds numbers of its own (an update's age in seconds was 179814321x once)


class RefusingH(setups.RotatingH):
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


class TestOnboardingLog(hosted_setups.OneBot, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tg.RequestHandlerClass = RefusingH; self.tg.refuse = {}
        self.logs = []
        signin.log_to(self.app, lambda *a: self.logs.append(" ".join(str(x) for x in a)))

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
        self.assertFalse(any(WORDS in l or "again" in l for l in self.logs))

    def test_a_refused_manager_message_says_why(self):
        self.tg.refuse[("1000", "77")] = "Forbidden: bot was blocked by the user"
        signin.say(self.base, self.tg, 77, "hi")
        T._until(lambda: self.lines("manager → 77"))
        self.assertEqual(self.lines("manager → 77"), ["manager → 77 welcome: failed: Forbidden: bot was blocked by the user"])
        self.assertIn("onboard 77: started the manager bot, no bot yet", self.logs)

    def test_ready_notice_falls_back_to_the_manager_and_both_are_logged(self):
        why = "Forbidden: bot can't initiate conversation with a user"
        self.tg.refuse[(BOT, str(OWNER))] = why   # the creator never started their new bot
        self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        tok = self.login(OWNER)
        self.call(tok, "router_setup", session_id="session_A")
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
        self.assertFalse(any(WORDS in l for l in self.logs))

    # ------------------------------------------------------------ the sign-in's own steps
    def open_sign_in(self, uid):
        """A Claude sign-in page opened and taken to the manager bot by uid."""
        lg = signin.open_page(self.base); signin.say(self.base, self.tg, uid, f"/start login_{lg['nonce']}"); return lg

    def approve(self, uid, lg):
        for verb in ("ok", "go"): signin.tap(self.base, self.tg, uid, f"{verb}:{lg['nonce']}:{BOT}")

    def poll(self, lg): return signin.poll(self.base, lg)

    def trade(self, lg, code, **form): return signin.trade(self.base, lg, code, **form)[0]

    def oauth(self): return [l for l in self.logs if l.startswith("oauth: ") and "tokens issued" not in l]

    def test_each_sign_in_step_is_logged_by_its_id_alone(self):
        """A sign-in that stops partway (the page gone, the code never traded, a wrong verifier) says where it stopped,
        by a short id of its own: never the nonce, page secret, code or state."""
        self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        A = self.app.AUTH
        secrets_seen = []

        # 1. all the way: the page asks, the sign-in is approved, the page gets the code, the app trades it
        lg = self.open_sign_in(OWNER); secrets_seen += [lg["nonce"], lg["page"]]
        self.assertEqual(self.poll(lg)["status"], "waiting_bot")
        sid = A.logins[lg["nonce"]]["sid"]
        self.approve(OWNER, lg)
        _, code = signin.approved(self.base, lg); secrets_seen.append(code)
        self.assertEqual(self.trade(lg, code), 200)
        self.assertEqual(self.trade(lg, code), 400)   # the app tries the same code again
        self.assertEqual(self.oauth()[:7], [
            f"oauth: sign-in {sid} opened (claude)",
            f"oauth: sign-in {sid} at the manager bot, waiting for a bot to be created or picked",
            f"oauth: sign-in {sid}: its page is asking (waiting_bot)",
            f"oauth: sign-in {sid} approved (claude), its page last asked 0s ago",
            f"oauth: sign-in {sid} (claude): code handed to its page 0s after approval, the page now goes back to the app",
            f"oauth: sign-in {sid} (claude): code traded 0s after its page got it",
            f"oauth: code refused: sign-in {sid}'s code was already traded (claude)"])
        self.assertIn(f"onboard {OWNER} [{BOT}]: agent signed in (claude)", self.logs)

        # 2. a wrong verifier, and a code that doesn't exist
        self.logs.clear()
        lg = self.open_sign_in(OWNER); sid = A.logins[lg["nonce"]]["sid"]; secrets_seen += [lg["nonce"], lg["page"]]
        self.approve(OWNER, lg)
        _, code = signin.approved(self.base, lg); secrets_seen.append(code)
        self.assertEqual(self.trade(lg, code, code_verifier="not-the-verifier"), 400)
        self.assertEqual(self.trade(lg, "no-such-code"), 400)
        self.assertIn(f"oauth: sign-in {sid} approved (claude), its page never asked", self.oauth())
        self.assertIn(f"oauth: sign-in {sid} (claude): code refused, a PKCE verifier that doesn't match, 0s after its page got it", self.oauth())
        self.assertIn("oauth: code refused: no such code (wrong, or expired a while ago)", self.oauth())

        # 3. approved, but the page never came back for the code: it says so when it's dropped
        self.logs.clear()
        lg = self.open_sign_in(OWNER); sid = A.logins[lg["nonce"]]["sid"]; secrets_seen += [lg["nonce"], lg["page"]]
        self.poll(lg); self.approve(OWNER, lg)
        A.logins[lg["nonce"]]["exp"] = time.time() - 1
        self.assertEqual(self.poll(lg)["status"], "expired")   # the page comes back too late
        dropped = [l for l in self.oauth() if l.startswith(f"oauth: sign-in {sid} expired")]
        self.assertEqual(len(dropped), 1, self.oauth())
        self.assertTrue(dropped[0].startswith(f"oauth: sign-in {sid} expired (claude): approved, but its page never came back "
                                              f"for the code (its page last asked "), dropped)

        # 4. the page took the code back to the app, and the app never traded it
        self.logs.clear()
        lg = self.open_sign_in(OWNER); sid = A.logins[lg["nonce"]]["sid"]; secrets_seen += [lg["nonce"], lg["page"]]
        self.approve(OWNER, lg)
        _, code = signin.approved(self.base, lg); secrets_seen.append(code)
        A.codes[code]["exp"] = time.time() - 1
        self.open_sign_in(OWNER)   # anything that prunes
        self.assertIn(f"oauth: sign-in {sid} (claude): its page went back to the app with the code, and the app never traded it",
                      self.oauth())

        # 5. a page that was away a while says how long
        self.logs.clear()
        lg = self.open_sign_in(OWNER); sid = A.logins[lg["nonce"]]["sid"]; secrets_seen += [lg["nonce"], lg["page"]]
        self.poll(lg); A.logins[lg["nonce"]]["polled"] -= 60; self.poll(lg)
        self.assertIn(f"oauth: sign-in {sid}: its page is asking again after 60s (waiting_bot)", self.oauth())
        T._post(f"{self.base}/authorize/event", json.dumps({"nonce": lg["nonce"], "page": lg["page"], "e": "hidden", "t": 12.4,
                                                            "status": "waiting_bot"}).encode(), {"Content-Type": "application/json"})
        self.assertIn(f"oauth: sign-in {sid}: page hidden at 12s (waiting_bot)", self.oauth())

        self.assertFalse([l for l in self.logs for x in secrets_seen if x in l])

    def refresh(self, refresh_token, client_id):
        """(status, error) of a refresh."""
        st, t = signin.token(self.base, grant_type="refresh_token", refresh_token=refresh_token, **({"client_id": client_id} if client_id else {}))
        return st, t.get("error")

    def test_a_refused_muse_command_says_why(self):
        """And whose it was, when the token still says."""
        me = signin.sign_in(self.base, self.tg, OWNER, BOT, "muse")
        A, key = self.app.AUTH, me["access"]
        def refused(headers, path="bots"):
            n = len(self.logs); self.assertEqual(T._post(f"{self.base}/muse/{path}", b"{}", headers)[0], 401)
            return [ln for ln in self.logs[n:] if "NEEDS_LOGIN" in ln]
        self.assertEqual(refused({}), ["oauth: muse bots refused, NEEDS_LOGIN: no token sent"])
        self.assertEqual(refused({}), [])   # the same reason again within a minute: no second line
        h = A._h(key); real = A._load
        def changed(**kw):   # the stored token as it would be then
            d = json.loads(json.dumps(real())); d["tokens"][h].update(kw); return d
        whose = f"(?, app '?', client {me['client'][:8]}; bots {BOT})"
        for kw, why in (({"exp": 1}, "expired"), ({"platform": "claude"}, "a claude token, not Muse's")):
            with mock.patch.object(A, "_load", lambda kw=kw: changed(**kw)):
                self.assertEqual(refused({"Authorization": f"Bearer {key}"}), [f"oauth: muse bots refused, NEEDS_LOGIN {whose}: {why}"])
        A.refused.clear()
        self.assertEqual(refused({}, "x%0Aforged"), ["oauth: muse ? refused, NEEDS_LOGIN: no token sent"])   # never a caller's text
        self.assertFalse([ln for ln in self.logs if key in ln or me["refresh"] in ln])

    def test_a_refused_refresh_names_the_app_once_a_minute(self):
        """A client retrying a dead refresh token: its line names the app (agent, registered name, id start), never
        the token, and comes once a minute with how many refusals it stands for."""
        cid = signin.register(self.base, name="Some App")
        self.app.AUTH._issue(cid, "111")   # the app still has a sign-in: the dead token alone is refused
        dead = secrets.token_urlsafe(32)
        why = "no such token (wrong, already rotated, or expired a while ago)"
        line = f"oauth: refresh refused (?; claude, app 'Some App', client {cid[:8]}): {why}"
        self.logs.clear()
        for _ in range(3): self.assertEqual(self.refresh(dead, cid), (400, "invalid_grant"))
        self.assertEqual(self.oauth(), [line])   # three refusals, one line
        self.app.AUTH.refused[(cid, why)][0] -= 61   # a minute on
        self.assertEqual(self.refresh(dead, cid), (400, "invalid_grant"))
        self.assertEqual(len(self.oauth()), 2)
        self.assertRegex(self.oauth()[1], rf"^{re.escape(line)}, 3 refusals in 6\ds$")
        self.assertEqual(self.refresh(dead, "not-registered"), (401, "invalid_client"))
        self.assertEqual(self.refresh(dead, None), (400, "invalid_grant"))   # no app named: only the token is refused
        self.assertEqual(self.oauth()[2:], [f"oauth: refresh refused (?; unregistered client not-regi): {why}; the app has no sign-in left (invalid_client)",
                                            f"oauth: refresh refused (?; no client_id): {why}"])
        self.assertFalse([l for l in self.logs if dead in l])

    def test_an_app_with_no_sign_in_left_is_logged_once_a_day(self):
        """An app with no sign-in left may retry forever whatever it's told (Muse does): one line a day, with the
        count. Another reason from the same app is still logged at once."""
        A = self.app.AUTH
        cid = signin.register(self.base, name="Gone App")
        dead = secrets.token_urlsafe(32)
        why = "no such token (wrong, already rotated, or expired a while ago)"
        line = f"oauth: refresh refused (?; claude, app 'Gone App', client {cid[:8]}): {why}; the app has no sign-in left (invalid_client)"
        self.logs.clear()
        for _ in range(3): self.assertEqual(self.refresh(dead, cid), (401, "invalid_client"))
        A.refused[(cid, why)][0] -= 3600   # an hour on: still the one line
        self.assertEqual(self.refresh(dead, cid), (401, "invalid_client"))
        self.assertEqual(self.oauth(), [line])
        A.refused[(cid, why)][0] -= 86400 - 3600 + 1   # a day on
        self.assertEqual(self.refresh(dead, cid), (401, "invalid_client"))
        self.assertEqual(self.oauth(), [line, f"{line}, 4 refusals in 24h"])
        other = A._issue(signin.register(self.base, name="Other App"), "333")["refresh_token"]   # a live token, sent with this app's id
        self.assertEqual(self.refresh(other, cid), (401, "invalid_client"))
        self.assertEqual(self.oauth()[2], f"oauth: refresh refused (claude; claude, app 'Gone App', client {cid[:8]}): a different app's client_id; "
                                          "the app has no sign-in left (invalid_client)")

    def test_an_app_with_no_sign_in_left_is_told_its_client_is_done(self):
        """While an app still has a sign-in, a dead token of it is invalid_grant (sign in again); once its last sign-in
        is gone, invalid_client, so it drops its registration and stops refreshing. The registration is kept, so the
        app can still sign in with it."""
        A = self.app.AUTH
        cid = signin.register(self.base, name="Two Users")
        first, second = A._issue(cid, "111"), A._issue(cid, "222")
        A._issue(signin.register(self.base, name="Other App"), "333")   # another app's live sign-in doesn't count for this one
        self.assertEqual(self.refresh(secrets.token_urlsafe(32), cid), (400, "invalid_grant"))
        st, new = signin.token(self.base, grant_type="refresh_token", refresh_token=first["refresh_token"], client_id=cid)
        self.assertEqual(st, 200)   # a live sign-in refreshes as before
        self.assertEqual(self.refresh(first["refresh_token"], cid), (400, "invalid_grant"))   # rotated, but its app still has sign-ins
        d = A._load(); d["grants"] = {k: g for k, g in d["grants"].items() if g["client_id"] != cid}; A._save(d)   # both disconnected
        self.assertEqual(self.refresh(new["refresh_token"], cid), (401, "invalid_client"))
        self.assertEqual(self.refresh(second["refresh_token"], cid), (401, "invalid_client"))
        self.assertIn(cid, A._load()["clients"])
        self.assertEqual(signin.open_page(self.base, client=cid)["status"], 200)   # it can sign in again

if __name__ == "__main__":
    unittest.main()
