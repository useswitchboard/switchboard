"""Who answers each address of the hosted server, and in which order they're tried: the handover to a newer server before
anything else, then the reviewer demo's, the server's own and the sign-in's, and a plugin's last. What each one says is in
tests/data/outside/."""
import sys, unittest
from unittest import mock

import hosted_setups, signin
from inside import http

BROWSER = {"Accept": "text/html"}
# Every address: the status of its answer to someone who isn't signed in and sends nothing it asks for.
ALWAYS = {"GET /mcp": 405, "GET /icon.png": 200, "GET /favicon.ico": 200, "GET /setup": 200, "GET /setup.md": 200, "GET /setup-muse.md": 200,
          "GET /muse/sb": 200, "GET /muse-bell/x/y": 404, "POST /mcp": 401, "POST /muse/bots": 401, "POST /muse/x": 401, "POST /tg/3001/x": 404,
          "POST /grok-avatar/3001/x": 404, "POST /dot-avatar/3001/x": 404,
          "GET /claude": 200, "GET /duet": 200, "GET /assets/signin.js": 200, "GET /authorize": 400, "GET /authorize/poll": 200, "GET /add": 200,
          "GET /add/poll": 200, "GET /.well-known/oauth-authorization-server": 200, "GET /.well-known/oauth-protected-resource": 200,
          "GET /.well-known/oauth-protected-resource/mcp": 200, "POST /authorize/event": 400, "POST /register": 400, "POST /token": 400, "POST /add/code": 200}
WHATSAPP = {"GET /whatsapp": 200, "GET /whatsapp/poll": 200, "POST /whatsapp/key": 400}
DEMO = {"GET /review": 200, "GET /test-setup.md": 200, "GET /review/authorize": 400, "POST /review": 403, "POST /review/authorize": 403, "POST /review/logout": 403}
NOBODYS = ("GET /nowhere", "GET /mcp/x", "GET /muse/x", "GET /muse-bell/x", "GET /assets/x.js", "GET /_handover", "GET /token", "GET /tg/3001/x",
           "POST /nowhere", "POST /mcp/x", "POST /muse", "POST /setup.md", "POST /healthz", "POST /authorize", "POST /tg-manager/x", "POST /tg/3001")
# These answer after a handover too: they change nothing, but for a second handover.
STAY = {"GET /healthz": 200, "HEAD /icon.png": 200, "HEAD /favicon.ico": 200, "HEAD /healthz": 405, "HEAD /mcp": 405, "HEAD /nowhere": 405,
        "DELETE /mcp": 200, "DELETE /mcp/x": 404, "DELETE /nowhere": 404, "POST /_handover": 404}


class Addresses(hosted_setups.OneBot):
    def codes(self, requests, headers=None):
        """{"GET /x": the status of its answer}."""
        return {r: http(self.base + r.split()[1], b"{}" if r.startswith("POST") else None, headers, method=r.split()[0])[0] for r in requests}

    def hand_over(self): return http(self.base + "/_handover", b"", {"X-Switchboard-Handover": self.app.HANDOVER_KEY})


class TestAddresses(Addresses, unittest.TestCase):
    def test_nothing_is_under_the_connectors_address(self):
        """/mcp takes a sign-in, never a key in the address. /mcp/<anything> is a 404 like any other address the server
        doesn't have, for someone who's signed in too."""
        under = [f"{method} /mcp/{rest}" for method in ("GET", "POST", "DELETE") for rest in ("", "made-up-key", "made-up-key/more", "made-up-key?bot=1")]
        signed_in = {"Authorization": "Bearer " + self.set_up()[1]}
        self.assertEqual(self.codes(["POST /mcp"]), {"POST /mcp": 401}); self.assertEqual(self.codes(["POST /mcp"], signed_in), {"POST /mcp": 202})
        for who, headers in (("nobody", None), ("someone signed in", signed_in)):
            with self.subTest(who): self.assertEqual(self.codes(under, headers), dict.fromkeys(under, 404))
        code, sent, page = http(self.base + "/mcp/made-up-key", headers=BROWSER)
        self.assertEqual((code, sent["Content-Type"]), (404, "text/html; charset=utf-8")); self.assertIn(b"Nothing is plugged in here", page)
        self.assertEqual(http(self.base + "/mcp/made-up-key")[2], b"")

    def test_after_a_handover(self):
        """Every GET and POST is told to come back, also at an address the server doesn't have: the newer server answers
        them. But for /healthz, a second /_handover, and a POST whose length is wrong, which is refused before its address is
        looked at. HEAD and DELETE answer as before: neither changes anything."""
        t, tok = self.set_up()
        before = {**ALWAYS, **dict.fromkeys([*NOBODYS, *WHATSAPP, *DEMO], 404)}   # this server has neither WhatsApp nor the demo
        self.assertEqual(self.codes(STAY), STAY); self.assertEqual(self.codes(before), before)

        for length, code in (("x", 400), (str(self.app.SMALL_BODY + 1), 413)):   # with the right key, but its length comes first
            self.assertEqual(http(self.base + "/_handover", b"", {"X-Switchboard-Handover": self.app.HANDOVER_KEY, "Content-Length": length})[0], code)
        self.assertEqual(self.codes(["GET /setup.md"]), {"GET /setup.md": 200})
        self.assertEqual(self.hand_over()[::2], (200, b'{"ok": true}'))
        self.assertEqual(self.codes(STAY), STAY); self.assertEqual(self.codes(before), dict.fromkeys(before, 503))
        for method, data in (("GET", None), ("POST", b"{}")):
            code, sent, body = http(self.base + "/mcp", data, {"Authorization": f"Bearer {tok}", **BROWSER}, method=method)   # someone signed in too
            self.assertEqual((code, sent["Retry-After"], sent["Content-Type"], body), (503, "5", "application/json", b'{"error":"restarting"}'))
        self.assertEqual(self.hand_over()[0], 200)
        self.assertEqual(http(self.base + "/nowhere", b"", {"Content-Length": "x"})[0], 400)
        self.assertEqual(http(self.base + "/nowhere", b"", {"Content-Length": str(self.app.SMALL_BODY + 1)})[0], 413)

    def test_the_page_for_a_browser_is_only_for_what_nobody_has(self):
        """Someone who opens an address the server doesn't have gets a page. An app that posts there gets an empty answer, and
        what the server has answers as it always does."""
        for r, page in (("GET /nowhere", True), ("POST /nowhere", False), ("DELETE /nowhere", False), ("GET /mcp", False), ("GET /muse-bell/x/y", False), ("GET /healthz", False)):
            with self.subTest(r):
                sent, body = http(self.base + r.split()[1], b"{}" if r.startswith("POST") else None, BROWSER, method=r.split()[0])[1:]
                self.assertEqual((b"Nothing is plugged in here" in body, sent["Content-Type"] == "text/html; charset=utf-8"), (page, page))


class TestAddressesWithEverythingOn(Addresses, unittest.TestCase):
    """The same with WhatsApp, the reviewer demo, and a plugin that would answer any address."""
    ENV = {"CLOUD_KEY_SECRET": "made-up-key-secret-for-tests-only", "WHATSAPP_API_BASE": "http://127.0.0.1:9", "CLOUD_DEMO_ENABLED": "1", "CLOUD_DEMO_URL": "https://127.0.0.1",
           "CLOUD_DEMO_PASSWORD": "made-up-demo-password-for-tests", "CLOUD_DEMO_KEY": "made-up-demo-key-for-tests-only-0000"}

    def setUp(self):
        super().setUp(); self.asked = []
        def answers(method, path, query, headers, body): self.asked.append(f"{method} {path}"); return 299, {"Content-Type": "text/plain"}, b"the plugin's"
        on = mock.patch.object(sys.modules["server.hosted.plugins"], "http", answers); on.start(); self.addCleanup(on.stop)

    def test_a_plugin_comes_last_and_the_handover_first(self):
        path, headers = signin.manager_hook(self.tg); manager = f"POST {path}"
        have = {**ALWAYS, **WHATSAPP, **DEMO, manager: 403}
        self.assertEqual(self.codes(have), have); self.assertEqual(self.codes(STAY), STAY); self.assertEqual(self.asked, [])
        self.assertEqual(http(self.base + path, b"not json", headers)[0], 400)
        self.assertEqual(self.codes(NOBODYS), dict.fromkeys(NOBODYS, 299)); self.assertEqual(self.asked, list(NOBODYS))
        self.assertEqual(http(self.base + "/nowhere", headers=BROWSER)[2], b"the plugin's")

        self.assertEqual(self.hand_over()[0], 200); self.asked.clear(); every = [*have, *NOBODYS]
        self.assertEqual(self.codes(every), dict.fromkeys(every, 503)); self.assertEqual(self.codes(STAY), STAY); self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
