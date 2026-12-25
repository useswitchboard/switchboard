"""server/connector/local.py as an MCP directory runs it, from this repo alone: what the directory sees, and that it neither uses the
network nor leaves anything behind. (tests/hosted/test_cloud_local.py compares it with the hosted connector.)"""
import json, unittest

from outside import listing

HOSTED = "https://mcp.useswitchboard.chat"


def ask(mid, method, **params): return {"jsonrpc": "2.0", "id": mid, "method": method, "params": params}


class TestLocalListing(unittest.TestCase):
    def test_what_a_directory_sees(self):
        out, wrong = listing(ask(1, "initialize", protocolVersion="2025-06-18"), {"jsonrpc": "2.0", "method": "notifications/initialized"},
                             ask(2, "tools/list"), ask(3, "ping"))
        self.assertEqual(wrong, [])
        self.assertEqual(sorted(out), [1, 2, 3])   # none for the notification
        init, tools = out[1]["result"], {t["name"]: t for t in out[2]["result"]["tools"]}
        self.assertEqual((init["protocolVersion"], init["capabilities"]), ("2025-06-18", {"tools": {}}))
        self.assertEqual((init["serverInfo"]["name"], init["serverInfo"]["icons"][0]["src"]), ("switchboard", HOSTED + "/icon.png"))
        self.assertIn(f"Setting it up: {HOSTED}/setup.md", init["instructions"])
        self.assertEqual(list(tools)[-2:], ["bots", "add_bot"])
        for name in ("send", "router_setup", "next_events", "skip", "wake_duet"): self.assertIn("bot", tools[name]["inputSchema"]["properties"], name)
        for name in ("send_file", "start_polling", "forward_worker_message"): self.assertNotIn(name, tools)   # not for agents
        for name, t in tools.items():
            self.assertTrue(t["description"] and t["title"] and t["annotations"], name)   # what a directory scores
            self.assertIn("llm_model", t["inputSchema"]["properties"], name)
        self.assertIn(f"Set up {HOSTED}/setup.md", json.dumps(out[2], ensure_ascii=False))   # the guides' setup link
        self.assertEqual(out[3]["result"], {})

    def test_a_tool_call_says_how_to_connect(self):
        out, wrong = listing(ask(1, "tools/call", name="send", arguments={"chat": "1", "text": "hi"}), ask(2, "resources/list"))
        self.assertEqual(wrong, [])
        self.assertTrue(out[1]["result"]["isError"])
        for link in ("/mcp", "/setup.md"): self.assertIn(HOSTED + link, out[1]["result"]["content"][0]["text"])
        self.assertEqual(out[2]["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
