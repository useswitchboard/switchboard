"""Open app registration (/register, server/hosted/account/oauth.py OAuth.register) can't grow the saved state without bound: each
registration is small, apps that never finish a sign-in are dropped after an hour, and only so many may wait at once."""
import importlib.util, json, os, shutil, tempfile, time, unittest

_spec = importlib.util.spec_from_file_location("sb_oauth_register_t", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "server", "hosted", "account", "oauth.py"))
oauth = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(oauth)   # stdlib only: no path changes for other tests

CB = "https://claude.ai/api/mcp/auth_callback"


class TestRegister(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.auth = oauth.OAuth(self.dir, "https://cloud.test", dict, lambda *a: None)
        self.cap = oauth.MAX_UNUSED_CLIENTS; oauth.MAX_UNUSED_CLIENTS = 20

    def tearDown(self):
        oauth.MAX_UNUSED_CLIENTS = self.cap
        shutil.rmtree(self.dir, ignore_errors=True)

    def reg(self, **req):
        return self.auth.register(json.dumps(req).encode())

    def clients(self): return self.auth._load()["clients"]

    def test_bad_registrations_are_refused(self):
        self.assertEqual(self.reg(redirect_uris=[CB])[0], 201)
        for bad in (["https://a.test/" + "x" * 600],                          # too long
                    [f"https://a{i}.test/cb" for i in range(6)],              # too many
                    ["https://a.test/cb\r\nSet-Cookie: x=1"],                 # header injection
                    ["https://a.test/cb two"],                                # spaces
                    "https://a.test/cb", [], [7]):
            self.assertEqual(self.reg(redirect_uris=bad)[0], 400, bad)
        self.assertEqual(self.auth.register(b"[1, 2]")[0], 400)
        self.assertEqual(len(self.clients()), 1)

    def test_unused_apps_expire_and_are_capped(self):
        for _ in range(20): self.assertEqual(self.reg(redirect_uris=[CB])[0], 201)
        self.assertEqual(self.reg(redirect_uris=[CB])[0], 429)           # the 21st waits
        used = next(iter(self.clients()))
        self.auth._issue(used, "42", "2001")                              # one of them signs someone in: kept
        d = self.auth._load()
        for c in d["clients"].values(): c["at"] -= 2 * 3600               # two hours pass
        legacy = "c_legacy"; d["clients"][legacy] = {"redirect_uris": [CB], "name": "", "at": 0}   # saved before "used"
        d["tokens"]["h"] = {"kind": "refresh", "client_id": legacy, "user": "1", "bot": "1", "exp": time.time() + 99}
        self.auth._save(d)
        self.assertEqual(self.reg(redirect_uris=[CB])[0], 201)            # the unused ones are gone, so there's room
        self.assertEqual(len(self.clients()), 3)                          # the used one, the legacy one, the new one
        self.assertIn(used, self.clients()); self.assertIn(legacy, self.clients())

    def test_expired_sign_ins_are_dropped(self):
        cid = self.reg(redirect_uris=[CB])[1]["client_id"]; self.auth._issue(cid, "42", "claude"); d = self.auth._load()
        for t in d["tokens"].values(): t["exp"] = time.time() - 1
        self.auth._save(d); self.auth._issue(cid, "43", "claude"); d = self.auth._load()
        self.assertEqual([{r["user"] for r in d[k].values()} for k in ("tokens", "grants")], [{"43"}, {"43"}])

    def test_no_sign_in_without_a_manager_bot(self):
        """Its name comes from Telegram at boot: until then the page says so."""
        cid = self.reg(redirect_uris=[CB])[1]["client_id"]
        code, _, page = self.auth.authorize(f"response_type=code&client_id={cid}&redirect_uri={CB}&code_challenge={'c' * 43}&code_challenge_method=S256")
        self.assertEqual(code, 503); self.assertIn("Sign-in unavailable", str(page))

    def test_waiting_sign_ins_are_bounded(self):
        self.auth.manager_username = "mgr_bot"
        cid = self.reg(redirect_uris=[CB])[1]["client_id"]
        q = lambda **kw: "&".join(f"{k}={v}" for k, v in {**dict(response_type="code", client_id=cid, redirect_uri=CB,
                                                               code_challenge="c" * 43, code_challenge_method="S256", state="s"), **kw}.items())
        self.assertEqual(self.auth.authorize(q(state="s" * 2000))[0], 302)   # a huge state is refused (sent back as an error)
        self.assertEqual(self.auth.authorize(q(code_challenge="c"))[0], 302)  # so is a challenge that isn't a SHA-256 one
        logins = oauth.MAX_LOGINS; oauth.MAX_LOGINS = 3
        try:
            for _ in range(3): self.assertEqual(self.auth.authorize(q())[0], 200)
            self.assertEqual(self.auth.authorize(q())[0], 503)
            for lg in self.auth.logins.values(): lg["exp"] = time.time() - 1   # they expire
            self.assertEqual(self.auth.authorize(q())[0], 200)
        finally: oauth.MAX_LOGINS = logins


if __name__ == "__main__":
    unittest.main()
