"""A server at an address of its own sends every agent and person there, never to the hosted server: in the connector's
instructions, the guides in its tools, the greeting in the agents' prompts and the setup pages. (The test server's address
is not the hosted one.)"""
import json, unittest

from outside import PUBLIC, http
from hosted_outside import World

OURS = "mcp.useswitchboard.chat"


class TestOwnAddress(unittest.TestCase):
    def test_what_agents_and_people_read_names_this_server(self):
        read = {}
        with World() as w:
            s = w.start()
            for i, p in enumerate(("claude", "chatgpt", "grokbot")):
                me = w.sign_in(p, 60 + i, 4001 + i)
                read[p + " instructions"] = w.mcp(me["access"], "initialize", protocolVersion="2025-06-18")["result"]["instructions"]
                read[p + " tools"] = json.dumps(w.mcp(me["access"], "tools/list")["result"]["tools"], ensure_ascii=False)
                if p == "claude": read["router_setup"] = w.call(me, "router_setup", session_id="cse_1")
                if p == "grokbot": read["greeting, Grok Bot"] = w.call(me, "prompt", name="routine")
            muse = w.sign_in("muse", 63, 4004)
            read["greeting, Muse"] = w.muse(muse, "hooks")["prompts"]["handling"]
            for page in ("setup.md", "setup-muse.md", "muse/sb"): read[page] = http(f"{s.base}/{page}")[2].decode()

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
