"""Same from the outside: what each agent gets (its instructions, tools and setup page) and which addresses the server has
are what tests/data/outside says. A change there is a change every connected agent sees, so it has to be meant:
`python3 tests/outside.py --update` rewrites the record, and the pull request shows it. The sign-in's addresses are in
test_outside_sign_in.py. The guides inside the descriptions are recorded in tests/data/guides (test_guide_layers.py):
here they have only their name."""
import unittest

from outside import GREETING, MORE, PUBLIC, addresses, agent, answer, as_hosted, as_json, check_record, guide_names, http, lines, probe
from hosted_outside import World

SIGN_IN = ("/.well-known", "/authorize", "/register", "/token")   # in the other file's record
LIST_TOKEN = "made-up-list-token"
DEMO = {"CLOUD_DEMO_ENABLED": "1", "CLOUD_DEMO_URL": "https://demo.test", "CLOUD_DEMO_PASSWORD": "made-up-demo-password-for-tests",
        "CLOUD_DEMO_KEY": "made-up-demo-key-for-tests-only-0000"}


def differs(a, b):
    """The parts of b that aren't a's: usually a guide or two."""
    out = {k: v for k, v in b.items() if k != "tools" and v != a.get(k)}
    tools = {k: v for k, v in b["tools"].items() if v != a["tools"].get(k)}
    gone = sorted(set(a["tools"]) - set(b["tools"]))
    return dict(out, **({"tools": tools} if tools else {}), **({"without": gone} if gone else {}))


def record():
    """{file: text} of tests/data/outside, but the sign-in's."""
    out, guides = {}, guide_names()
    with World() as w:
        s = w.start(CLOUD_LIST_TOKEN=LIST_TOKEN)
        for i, p in enumerate(("claude", "chatgpt", "grokbot")):
            me = w.sign_in(p, 60 + i, 4001 + i)
            on_wa = w.sign_in_whatsapp(p, w.wa.agent(777 + i, user=f"user:{60 + i}", name="Ann"))
            got = agent(w, me["access"], guides)
            got["on WhatsApp, what differs"] = differs(got, agent(w, on_wa["access"], guides))
            if p == "claude": got["with the list-only token, what differs"] = differs(got, agent(w, LIST_TOKEN, guides))
            if p == "chatgpt": got["events"] = w.mcp(me["access"], "events/list")["result"]["events"]
            if p == "grokbot": got["prompts"] = {n: lines(as_hosted(w.call(me, "prompt", name=n), GREETING)) for n in ("setup", "routine")}
            out[p + ".json"] = as_json(got)
        me = w.sign_in("muse", 63, 4004); hooks = w.muse(me, "hooks"); hooks["bell"] = "(its own)"
        out["muse.json"] = as_json(dict(hooks, prompts={k: lines(as_hosted(v, GREETING)) for k, v in hooks["prompts"].items()}))
        for page in ("setup.md", "setup-muse.md"): out[page] = http(f"{s.base}/{page}")[2].decode()

        paths = [p for p in addresses() if not p.startswith(SIGN_IN)]
        got = probe(s.base, paths)
        got.update({k: answer(s.base, *k.split()) for k in MORE})
        got["GET /nowhere, in a browser"] = answer(s.base, "GET", "/nowhere", {"Accept": "text/html"})
        hook = w.tg.by(4001, "setWebhook")[-1]["url"][len(PUBLIC):]
        got["POST /tg/<bot>/<its secret path>, without Telegram's header"] = answer(s.base, "POST", hook)
        s = w.start(**DEMO)
        demo = {k: v for k, v in probe(s.base, paths).items() if v != got.get(k)}
        out["addresses.json"] = as_json({"addresses": got, "with the reviewer demo on, what differs": demo})
    return out


class TestOutside(unittest.TestCase):
    def test_agents_and_addresses_are_as_recorded(self):
        check_record(self, record())
