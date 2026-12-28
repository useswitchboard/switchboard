"""The self-hosted server on WhatsApp from the outside, next to the same server on Telegram (test_outside_selfhosted.py): what
differs in how its addresses answer and in its setup pages is in selfhosted-whatsapp.json, which `python3 tests/outside.py --update`
rewrites. Which tools it lists is the same; the texts in them are the guides that tests/data/guides holds."""
import unittest

from outside import MORE, World, addresses, agent, answer, as_json, check_record, guide_names, http, probe
from setups import KEY, own_whatsapp

AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "gemini")
WITH_KEY = ("GET /mcp/" + KEY, "POST /mcp/" + KEY, "DELETE /mcp/" + KEY, "POST /muse/bots")


def start(w, name, key): own_whatsapp(w.home, key, name); w.start_on_folder()


def answers(w):
    base = w.up.base
    return {**probe(base, addresses()), **{k: answer(base, *k.split()) for k in MORE}, **{k.replace(KEY, "<the key>") + ", with the key": answer(base, *k.split(), {"Authorization": "Bearer " + KEY}) for k in WITH_KEY}}


def page(w): return http(w.up.base + "/setup.md")[2].decode().split("\n")


def record():
    """{file: text} of tests/data/outside, this server's."""
    pages, seen = {}, []
    with World() as w:
        key = w.wa.agent()
        for name in AGENTS:
            w.start_own(name); on_telegram = page(w)
            if name == "claude": had = answers(w)
            start(w, name, key); pages[name] = [ln for ln in page(w) if ln not in on_telegram and ln not in seen]; seen += pages[name]
            if name == "claude": got = answers(w)
    return {"selfhosted-whatsapp.json": as_json({"addresses, the ones that answer differently": {k: [had.get(k), got.get(k)] for k in {**had, **got} if had.get(k) != got.get(k)},
                                                 "setup.md for each agent, the lines that neither the server on Telegram nor an agent above has": pages})}


class TestOutsideSelfHostedWhatsApp(unittest.TestCase):
    maxDiff = None

    def test_addresses_and_pages_are_as_recorded(self): check_record(self, record())

    def test_an_agent_gets_the_same_tools(self):
        with World() as w:
            key = w.wa.agent()
            for name in ("claude", "chatgpt", "grokbot", "grokbuild", "gemini"):
                with self.subTest(name):
                    w.start_own(name); want = agent(w, KEY, guide_names()); start(w, name, key); got = agent(w, KEY, guide_names())
                    self.assertEqual(got["initialize"], want["initialize"]); self.assertEqual(list(got["tools"]), list(want["tools"]))
                    for t in got["tools"]: self.assertEqual(got["tools"][t]["inputSchema"], want["tools"][t]["inputSchema"], t)


if __name__ == "__main__": unittest.main()
