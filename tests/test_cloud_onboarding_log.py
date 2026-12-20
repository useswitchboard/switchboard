"""Switchboard Cloud, offline: the server log tells how far each person got through onboarding, and whether each
manager-bot message reached them. Every step is one "onboard <user> [<bot>]: <step>" line; every manager message is
"manager → <chat> <what>: sent" or "failed: <Telegram's reason>". Ids and labels only, never what anyone wrote.
Uses test_cloud_managed_changes' set-up: a bot created, signed in, claimed, router up."""
import base64, hashlib, io, json, os, re, secrets, sys, time, unittest, urllib.parse, urllib.request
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
        self.app.log = cap; self.app.AUTH.log = cap   # bots get app.log when they start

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
        self.assertFalse(any("4321" in l for l in self.logs))

    # ------------------------------------------------------------ the sign-in's own steps
    def open_sign_in(self, uid):
        """A Claude sign-in page opened and taken to the manager bot by uid: (client id, verifier, nonce, page secret)."""
        _, _, reg = T._post(f"{self.base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]; v = secrets.token_urlsafe(40)
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "s"})
        page = urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        self.mgr({"message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": f"/start login_{nonce}"}})
        return cid, v, nonce, pg

    def approve(self, uid, nonce):
        for verb in ("ok", "go"):
            self.mgr({"callback_query": {"id": "c", "data": f"{verb}:{nonce}:{BOT}", "from": {"id": uid},
                                         "message": {"chat": {"id": uid}, "message_id": 9}}})

    def poll(self, nonce, pg): return json.loads(urllib.request.urlopen(f"{self.base}/authorize/poll?nonce={nonce}&page={pg}").read())

    def trade(self, cid, code, v):
        st, _, _ = T._post(f"{self.base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                           "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return st

    def oauth(self): return [l for l in self.logs if l.startswith("oauth: ") and "tokens issued" not in l]

    def test_each_sign_in_step_is_logged_by_its_id_alone(self):
        """A sign-in that stops partway (the page gone, the code never traded, a wrong verifier) says where it stopped,
        by a short id of its own: never the nonce, page secret, code or state."""
        self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        A = self.app.AUTH
        secrets_seen = []

        # 1. all the way: the page asks, the sign-in is approved, the page gets the code, the app trades it
        cid, v, nonce, pg = self.open_sign_in(OWNER); secrets_seen += [nonce, pg]
        self.assertEqual(self.poll(nonce, pg)["status"], "waiting_bot")
        sid = A.logins[nonce]["sid"]
        self.approve(OWNER, nonce)
        go = self.poll(nonce, pg)["go"]; code = parse_qs(urllib.parse.urlsplit(go).query)["code"][0]; secrets_seen.append(code)
        self.assertEqual(self.trade(cid, code, v), 200)
        self.assertEqual(self.trade(cid, code, v), 400)   # the app tries the same code again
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
        cid, v, nonce, pg = self.open_sign_in(OWNER); sid = A.logins[nonce]["sid"]; secrets_seen += [nonce, pg]
        self.approve(OWNER, nonce)
        code = parse_qs(urllib.parse.urlsplit(self.poll(nonce, pg)["go"]).query)["code"][0]; secrets_seen.append(code)
        self.assertEqual(self.trade(cid, code, "not-the-verifier"), 400)
        self.assertEqual(self.trade(cid, "no-such-code", v), 400)
        self.assertIn(f"oauth: sign-in {sid} approved (claude), its page never asked", self.oauth())
        self.assertIn(f"oauth: sign-in {sid} (claude): code refused, a PKCE verifier that doesn't match, 0s after its page got it", self.oauth())
        self.assertIn("oauth: code refused: no such code (wrong, or expired a while ago)", self.oauth())

        # 3. approved, but the page never came back for the code: it says so when it's dropped
        self.logs.clear()
        cid, v, nonce, pg = self.open_sign_in(OWNER); sid = A.logins[nonce]["sid"]; secrets_seen += [nonce, pg]
        self.poll(nonce, pg); self.approve(OWNER, nonce)
        A.logins[nonce]["exp"] = time.time() - 1
        self.assertEqual(self.poll(nonce, pg)["status"], "expired")   # the page comes back too late
        dropped = [l for l in self.oauth() if l.startswith(f"oauth: sign-in {sid} expired")]
        self.assertEqual(len(dropped), 1, self.oauth())
        self.assertTrue(dropped[0].startswith(f"oauth: sign-in {sid} expired (claude): approved, but its page never came back "
                                              f"for the code (its page last asked "), dropped)

        # 4. the page took the code back to the app, and the app never traded it
        self.logs.clear()
        cid, v, nonce, pg = self.open_sign_in(OWNER); sid = A.logins[nonce]["sid"]; secrets_seen += [nonce, pg]
        self.approve(OWNER, nonce)
        code = parse_qs(urllib.parse.urlsplit(self.poll(nonce, pg)["go"]).query)["code"][0]; secrets_seen.append(code)
        A.codes[code]["exp"] = time.time() - 1
        self.open_sign_in(OWNER)   # anything that prunes
        self.assertIn(f"oauth: sign-in {sid} (claude): its page went back to the app with the code, and the app never traded it",
                      self.oauth())

        # 5. a page that was away a while says how long
        self.logs.clear()
        cid, v, nonce, pg = self.open_sign_in(OWNER); sid = A.logins[nonce]["sid"]; secrets_seen += [nonce, pg]
        self.poll(nonce, pg); A.logins[nonce]["polled"] -= 60; self.poll(nonce, pg)
        self.assertIn(f"oauth: sign-in {sid}: its page is asking again after 60s (waiting_bot)", self.oauth())
        T._post(f"{self.base}/authorize/event", json.dumps({"nonce": nonce, "page": pg, "e": "hidden", "t": 12.4,
                                                            "status": "waiting_bot"}).encode(), {"Content-Type": "application/json"})
        self.assertIn(f"oauth: sign-in {sid}: page hidden at 12s (waiting_bot)", self.oauth())

        self.assertFalse([l for l in self.logs for x in secrets_seen if x in l])

    def register(self, name):
        _, _, reg = T._post(f"{self.base}/register", json.dumps({"redirect_uris": [T.CB], "client_name": name}).encode(),
                            {"Content-Type": "application/json"})
        return json.loads(reg)["client_id"]

    def refresh(self, token, client_id):
        """(status, error) of a refresh."""
        form = {"grant_type": "refresh_token", "refresh_token": token, **({"client_id": client_id} if client_id else {})}
        st, _, body = T._post(f"{self.base}/token", urllib.parse.urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return st, json.loads(body).get("error")

    def test_a_refused_refresh_names_the_app_once_a_minute(self):
        """A client retrying a dead refresh token: its line names the app (agent, registered name, id start), never
        the token, and comes once a minute with how many refusals it stands for."""
        cid = self.register("Some App")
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
        cid = self.register("Gone App")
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
        other = A._issue(self.register("Other App"), "333")["refresh_token"]   # a live token, sent with this app's id
        self.assertEqual(self.refresh(other, cid), (401, "invalid_client"))
        self.assertEqual(self.oauth()[2], f"oauth: refresh refused (claude; claude, app 'Gone App', client {cid[:8]}): a different app's client_id; "
                                          "the app has no sign-in left (invalid_client)")

    def test_an_app_with_no_sign_in_left_is_told_its_client_is_done(self):
        """While an app still has a sign-in, a dead token of it is invalid_grant (sign in again); once its last sign-in
        is gone, invalid_client, so it drops its registration and stops refreshing. The registration is kept, so the
        app can still sign in with it."""
        A = self.app.AUTH
        cid = self.register("Two Users")
        first, second = A._issue(cid, "111"), A._issue(cid, "222")
        A._issue(self.register("Other App"), "333")   # another app's live sign-in doesn't count for this one
        self.assertEqual(self.refresh(secrets.token_urlsafe(32), cid), (400, "invalid_grant"))
        st, _, r = T._post(f"{self.base}/token", urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": first["refresh_token"],
                           "client_id": cid}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200)   # a live sign-in refreshes as before
        self.assertEqual(self.refresh(first["refresh_token"], cid), (400, "invalid_grant"))   # rotated, but its app still has sign-ins
        d = A._load(); d["grants"] = {k: g for k, g in d["grants"].items() if g["client_id"] != cid}; A._save(d)   # both disconnected
        self.assertEqual(self.refresh(json.loads(r)["refresh_token"], cid), (401, "invalid_client"))
        self.assertEqual(self.refresh(second["refresh_token"], cid), (401, "invalid_client"))
        self.assertIn(cid, A._load()["clients"])
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": "c" * 43,
                                    "code_challenge_method": "S256", "state": "s"})
        self.assertEqual(urllib.request.urlopen(f"{self.base}/authorize?{q}").status, 200)   # it can sign in again

if __name__ == "__main__":
    unittest.main()
