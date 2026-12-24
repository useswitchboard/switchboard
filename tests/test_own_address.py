"""A server at an address of its own sends every agent and person there, never to the hosted server: in the connector's
instructions, the guides in its tools, the greeting in the agents' prompts and the setup pages. (The test server's address
is not the hosted one.)"""
import json, unittest

from outside import PUBLIC, World, http

OURS = "mcp.useswitchboard.chat"


class TestOwnAddress(unittest.TestCase):
    def test_what_agents_and_people_read_names_this_server(self):
        read = {}
        with World() as w:
            for p in ("claude", "chatgpt", "grokbot", "muse"):
                me = w.start_own(p)
                if p == "muse": read["greeting, Muse"] = w.muse(me, "hooks")["prompts"]["handling"]; continue
                read[p + " instructions"] = w.mcp(me["access"], "initialize", protocolVersion="2025-06-18")["result"]["instructions"]
                read[p + " tools"] = json.dumps(w.mcp(me["access"], "tools/list")["result"]["tools"], ensure_ascii=False)
                if p == "claude": read["router_setup"] = w.call(me, "router_setup", session_id="cse_1")
                if p == "grokbot": read["greeting, Grok Bot"] = w.call(me, "prompt", name="routine")
            for page in ("setup.md", "setup-muse.md", "muse/sb"): read[page] = http(f"{w.up.base}/{page}")[2].decode()

        for what, text in read.items():
            with self.subTest(what): self.assertNotIn(OURS, text)
        link = f"Set up {PUBLIC}/setup.md"
        for what in ("claude tools", "chatgpt tools", "greeting, Grok Bot", "greeting, Muse"):
            with self.subTest(what): self.assertIn(link, read[what])
        for what in ("claude instructions", "chatgpt instructions"):
            with self.subTest(what): self.assertIn(f"Setting it up: {PUBLIC}/setup.md", read[what])
        for what in ("setup.md", "setup-muse.md"):
            with self.subTest(what): self.assertIn(PUBLIC + "/", read[what])


if __name__ == "__main__":
    unittest.main()
