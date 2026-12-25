"""server/connector/local.py lists what the hosted connector lists for a directory (the list-only token), but for the optional
llm_model argument, which the hosted server adds to every tool. (tests/test_local_listing.py has the rest.)"""
import unittest

from hosted_outside import World
from inside import PUBLIC
from outside import listing

TOKEN = "made-up-list-token"


class TestLocal(unittest.TestCase):
    def test_lists_what_the_hosted_connector_lists_but_llm_model(self):
        with World() as w:
            w.start(CLOUD_LIST_TOKEN=TOKEN); w.sign_in("claude", 60, 4001)   # the listing needs a bot that runs
            hosted = [w.mcp(TOKEN, "initialize", protocolVersion="2025-06-18")["result"], w.mcp(TOKEN, "tools/list")["result"]["tools"]]
        out, wrong = listing({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                             {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, CLOUD_PUBLIC_URL=PUBLIC)
        self.assertEqual(wrong, [])
        for t in hosted[1]: self.assertTrue(t["inputSchema"]["properties"].pop("llm_model", None), t["name"])
        self.maxDiff = None
        self.assertEqual([out[1]["result"], out[2]["result"]["tools"]], hosted)


if __name__ == "__main__":
    unittest.main()
