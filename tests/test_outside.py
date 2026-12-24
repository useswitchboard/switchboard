"""Same from the outside: what each agent gets (its instructions, tools and setup page) and which addresses the server has
are what tests/data/outside says. A change there is a change every connected agent sees, so it has to be meant:
`python3 tests/outside.py --update` rewrites the record, and the pull request shows it. The sign-in's addresses are in
test_outside_sign_in.py. The guides inside the descriptions are recorded in tests/data/guides (test_guide_layers.py):
here they have only their name."""
import hashlib, json, os, unittest

from outside import PUBLIC, ROOT, World, addresses, answer, as_json, check_record, http, lines, probe

SIGN_IN = ("/.well-known", "/authorize", "/register", "/token")   # in the other file's record
LIST_TOKEN = "made-up-list-token"
GREETING = "in about 5 minutes: paste `Set up "   # the greeting's setup link (connector/templates/greeting.md)
GUIDES = os.path.join(ROOT, "tests", "data", "guides")
# Addresses that hold an id or a secret, and other methods: recorded whatever they answer
MORE = ("GET /nowhere", "POST /nowhere", "GET /assets/signin.js", "GET /muse-bell/x/telegram", "POST /muse/take", "POST /tg/4001/x", "POST /tg-manager/x",
        "POST /grok-avatar/4001/x", "POST /dot-avatar/4001/x", "POST /_handover", "HEAD /icon.png", "HEAD /setup.md", "DELETE /mcp",
        "DELETE /nowhere", "PUT /mcp", "OPTIONS /mcp")
DEMO = {"CLOUD_DEMO_ENABLED": "1", "CLOUD_DEMO_URL": "https://demo.test", "CLOUD_DEMO_PASSWORD": "made-up-demo-password-for-tests",
        "CLOUD_DEMO_KEY": "made-up-demo-key-for-tests-only-0000"}


def as_hosted(text, before):
    """text with the hosted server's setup link where the test server put its own after `before`: the record holds what
    the hosted server says (test_own_address.py checks that another server says its own)."""
    return text.replace(before + PUBLIC + "/setup.md", before + "https://mcp.useswitchboard.chat/setup.md")


def guide_names():
    """{hash: name} of the guides tests/data/guides holds."""
    with open(os.path.join(GUIDES, "layered.json"), encoding="utf-8") as f: out = {h: k for k, h in sorted(json.load(f).items(), reverse=True)}
    for name in ("duet", "waker"):
        with open(os.path.join(GUIDES, name + ".txt"), encoding="utf-8") as f: out[hashlib.sha256(f.read().encode()).hexdigest()[:16]] = name + ".txt"
    return out


def tool(t, guides):
    """A tool as the record holds it: all of it, with the guide in its description by name."""
    what, _, guide = t["description"].partition("\n\n")
    if not guide: return t
    h = hashlib.sha256(guide.replace(PUBLIC + "/setup.md", "https://mcp.useswitchboard.chat/setup.md").encode()).hexdigest()[:16]
    if h not in guides: raise AssertionError(f"{t['name']}'s guide isn't in tests/data/guides. If it changed on purpose, update that first: "
                                             "python3 -I tests/test_guide_layers.py --update (duet.txt and waker.txt: by hand)")
    return dict(t, description=what, guide=guides[h])


def agent(w, token, guides):
    """What an agent on /mcp is told when it connects, and its tools."""
    hello = w.mcp(token, "initialize", protocolVersion="2025-06-18")["result"]
    if not hello["serverInfo"].pop("version"): raise AssertionError("the server names no version")   # a release changes it
    return {"initialize": dict(hello, instructions=lines(as_hosted(hello["instructions"], "Setting it up: "))),
            "tools": {t["name"]: tool(t, guides) for t in w.mcp(token, "tools/list")["result"]["tools"]}}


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
