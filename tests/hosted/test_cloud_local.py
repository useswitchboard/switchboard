"""server/connector/local.py, offline: the local stdio server lists exactly what the hosted connector lists, and every tool call
points to the hosted connector."""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)


def run(*msgs):
    """Start `python3 -m server.connector.local` with a bare environment, send the messages, return the responses by id."""
    env = {"PATH": os.environ.get("PATH", ""), "HOME": tempfile.mkdtemp()}
    p = subprocess.run([sys.executable, "-m", "server.connector.local"], cwd=ROOT, env=env, capture_output=True, text=True,
                       input="".join(json.dumps(m) + "\n" for m in msgs), timeout=60)
    return {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}


class TestLocal(unittest.TestCase):
    def test_lists_what_the_hosted_connector_lists(self):
        out = run({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                  {"jsonrpc": "2.0", "method": "notifications/initialized"},
                  {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        init = out[1]["result"]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertEqual(init["serverInfo"]["name"], "switchboard")
        self.assertEqual(init["serverInfo"]["icons"][0]["src"], "https://mcp.useswitchboard.chat/icon.png")
        from server.hosted import start as app
        self.assertEqual(init["instructions"], app.INSTRUCTIONS.replace(app.PUBLIC + "/setup.md", app.HOSTED + "/setup.md"))
        tools = {t["name"]: t["inputSchema"]["properties"] for t in out[2]["result"]["tools"]}; names = list(tools)
        self.assertIn("next_events", names)
        self.assertIn("skip", names); self.assertNotIn("forward_worker_message", names)
        listed = json.dumps([init, out[2]["result"]], ensure_ascii=False)
        self.assertIn("Set up https://mcp.useswitchboard.chat/setup.md", listed)   # the guides' setup link: the hosted one
        for hidden in ("send_file", "start_polling"):
            self.assertNotIn(hidden, names)
        self.assertEqual(names[-2:], ["bots", "add_bot"]); self.assertIn("bot", tools["send"])   # the account's, as on the hosted one
        for t in out[2]["result"]["tools"]: self.assertIn("llm_model", t["inputSchema"]["properties"], t["name"])

    def test_tool_calls_point_to_the_hosted_connector(self):
        out = run({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "send", "arguments": {}}},
                  {"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
        self.assertTrue(out[1]["result"]["isError"])
        self.assertIn("https://mcp.useswitchboard.chat/mcp", out[1]["result"]["content"][0]["text"])
        self.assertEqual(out[2]["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
