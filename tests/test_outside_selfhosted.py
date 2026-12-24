"""The self-hosted server from the outside (python3 -m server, server/selfhosted/), next to the hosted one's record: every agent
gets what tests/data/outside says the hosted server gives it, but for the `llm_model` argument. What differs otherwise, its
addresses and setup pages, is in selfhosted.json, which `python3 tests/outside.py --update` rewrites."""
import json, os, unittest

from outside import GREETING, MORE, RECORD, World, addresses, agent, answer, as_hosted, as_json, check_record, guide_names, http, lines, probe
from setups import KEY

AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "muse")
THE_KEY, MODEL = "<the key>", "llm_model"
# What an address is asked with the key, by the agent it's for
WITH_KEY = {"claude": ("GET /mcp/" + KEY, "POST /mcp/" + KEY, "DELETE /mcp/" + KEY, "POST /muse/bots"), "muse": ("GET /mcp/" + KEY, "POST /mcp/" + KEY, "POST /muse/bots")}


def hosted(name):
    """What the hosted server's record says."""
    with open(os.path.join(RECORD, name), encoding="utf-8") as f: return f.read() if name.endswith(".md") else json.load(f)


def record():
    """{file: text} of tests/data/outside, the self-hosted server's."""
    out, had = {}, hosted("addresses.json")["addresses"]
    with World() as w:
        for name in ("claude", "muse"):
            w.start_own(name); base, key = w.up.base, {"Authorization": "Bearer " + KEY}
            got = {**probe(base, addresses()), **{k: answer(base, *k.split()) for k in (*MORE, "GET /mcp/x", "POST /mcp/x")}}
            got = {k: v for k, v in got.items() if v != had.get(k)}   # the rest answers as on the hosted server
            got.update({f"{k.replace(KEY, THE_KEY)}, with the key": answer(base, *k.split(), key) for k in WITH_KEY[name]})
            if name == "claude": first = got
            else: got = {k: v for k, v in got.items() if v != first.get(k)}
            out["addresses" if name == "claude" else "addresses, when its agent is Muse"] = got
        had = [*hosted("setup.md").split("\n"), *hosted("setup-muse.md").split("\n")]
        def new(page): got = [ln for ln in http(f"{w.up.base}/{page}")[2].decode().split("\n") if ln not in had]; had.extend(got); return got
        out["setup-muse.md, the lines the hosted server doesn't have"] = new("setup-muse.md")
        out["setup.md for each agent, the lines that neither the hosted server nor an agent above has"] = pages = {}
        for name in AGENTS: w.start_own(name); pages[name] = new("setup.md")
    return {"selfhosted.json": as_json(out)}


class TestOutsideSelfHosted(unittest.TestCase):
    maxDiff = None

    def test_addresses_and_pages_are_as_recorded(self): check_record(self, record())

    def test_an_agent_gets_what_the_hosted_server_gives_it(self):
        guides = guide_names()
        with World() as w:
            for p, bot in (("claude", 4001), ("chatgpt", 4002), ("grokbot", 4003)):   # as test_outside.py names them
                me, want = w.start_own(p, token=f"{bot}:made-up"), hosted(p + ".json"); got = agent(w, KEY, guides); asked = 0
                for t in want["tools"].values(): asked += t["inputSchema"]["properties"].pop(MODEL, None) is not None
                self.assertTrue(asked, "the hosted server asks for the model, or this test compares nothing")
                self.assertEqual(got, {k: want[k] for k in ("initialize", "tools")}); self.assertEqual(list(got["tools"]), list(want["tools"]))
                if p == "chatgpt": self.assertEqual(w.mcp(KEY, "events/list")["result"]["events"], want["events"])
                if p == "grokbot": self.assertEqual({n: lines(as_hosted(w.call(me, "prompt", name=n), GREETING)) for n in want["prompts"]}, want["prompts"])
            me, want = w.start_own("muse", token="4004:made-up"), hosted("muse.json"); w.claim(me); hooks = w.muse(me, "hooks"); hooks["bell"] = want["bell"]
            self.assertEqual(dict(hooks, prompts={k: lines(as_hosted(v, GREETING)) for k, v in hooks["prompts"].items()}), want)


if __name__ == "__main__": unittest.main()
