"""How the hosted server answers some addresses that nothing else checks: /mcp/<anything>, which isn't one, and every kind of
address once this server has handed over to a newer one (POST /_handover). What the others say is in tests/data/outside/."""
import unittest

import setups
from inside import http

BROWSER = {"Accept": "text/html"}


class TestAddresses(setups.OneBot, unittest.TestCase):
    def codes(self, requests, headers=None):
        """{"GET /x": the status of its answer}."""
        return {r: http(self.base + r.split()[1], b"{}" if r.startswith("POST") else None, headers, method=r.split()[0])[0] for r in requests}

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
        t, tok = self.set_up(); key = {"X-Switchboard-Handover": self.app.HANDOVER_KEY}
        stays = {"GET /healthz": 200, "HEAD /icon.png": 200, "HEAD /favicon.ico": 200, "HEAD /healthz": 405, "HEAD /mcp": 405,
                 "DELETE /mcp": 200, "DELETE /mcp/x": 404, "DELETE /nowhere": 404, "POST /_handover": 404}
        before = {"GET /mcp": 405, "GET /mcp/x": 404, "GET /nowhere": 404, "GET /icon.png": 200, "GET /assets/signin.js": 200, "GET /setup.md": 200,
                  "GET /setup-muse.md": 200, "GET /muse/sb": 200, "GET /muse-bell/x/y": 404, "GET /claude": 200, "GET /add": 200, "GET /authorize": 400,
                  "GET /authorize/poll": 200, "GET /.well-known/oauth-authorization-server": 200, "GET /_handover": 404,
                  "POST /mcp": 401, "POST /mcp/x": 404, "POST /nowhere": 404, "POST /muse/bots": 401, "POST /token": 400, "POST /register": 400,
                  "POST /authorize/event": 400, "POST /add/code": 200, "POST /tg/3001/x": 404, "POST /tg-manager/x": 404, "POST /grok-avatar/3001/x": 404}
        self.assertEqual(self.codes(stays), stays); self.assertEqual(self.codes(before), before)

        self.assertEqual(http(self.base + "/_handover", b"", key)[::2], (200, b'{"ok": true}'))
        self.assertEqual(self.codes(stays), stays); self.assertEqual(self.codes(before), dict.fromkeys(before, 503))
        for method, data in (("GET", None), ("POST", b"{}")):
            code, sent, body = http(self.base + "/mcp", data, {"Authorization": f"Bearer {tok}", **BROWSER}, method=method)   # someone signed in too
            self.assertEqual((code, sent["Retry-After"], sent["Content-Type"], body), (503, "5", "application/json", b'{"error":"restarting"}'))
        self.assertEqual(http(self.base + "/_handover", b"", key)[0], 200)
        self.assertEqual(http(self.base + "/nowhere", b"", {"Content-Length": "x"})[0], 400)
        self.assertEqual(http(self.base + "/nowhere", b"", {"Content-Length": str(self.app.SMALL_BODY + 1)})[0], 413)


if __name__ == "__main__":
    unittest.main()
