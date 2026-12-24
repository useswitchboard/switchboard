"""What monitoring sends: every event a fake PostHog gets while someone signs in, makes a bot, talks to it and deletes it, on
Telegram and on WhatsApp. tests/hosted/data/monitoring.json is the record: each event, its fields, and whose event it is
("distinct_id"). What's different on each run is a placeholder there, such as "(seconds)". After a change that's meant:

    python3 tests/hosted/test_monitoring.py --update

No event may hold anything anyone wrote, a name, a token or a secret: that's checked on every event as it was sent."""
import collections, difflib, json, os, re, sys, unittest, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tests/
import signin  # noqa: E402
from inside import http  # noqa: E402
from signin import MGR  # noqa: E402
from outside import ROOT, as_json, until  # noqa: E402
from hosted_outside import World  # noqa: E402

RECORD = os.path.join(ROOT, "tests", "hosted", "data", "monitoring.json")
PROJECT, VISITOR = "phc_made_up", "00000000-0000-4000-8000-000000000001"   # and the website's id for this browser
NAME, ASKED, ANSWERED, FAILED = "Made-Up Name", "my made-up secret question", "the made-up secret answer", "a made-up text that can't be sent"


class Walk:
    """One person's way through the server. steps: {step: [its events]}."""
    def __init__(self, w, platform="claude"):
        self.w, self.platform, self.steps, self.seen, self.n = w, platform, {}, 0, 0
        self.secrets = {"the manager bot's token": MGR, "their name": NAME, "their message": ASKED, "the answer": ANSWERED, "the failed text": FAILED}
        w.start(POSTHOG_PROJECT_TOKEN=PROJECT, POSTHOG_HOST="https://posthog.test")

    def events(self): return [e for host, _, body in list(self.w.posts) if host == "posthog.test" for e in json.loads(body)["batch"]]

    def new(self): return self.events()[self.seen:]

    def heard(self, *names):
        """Wait for events that the server sends in its own time. (The others are on their way before a request is answered.)"""
        for name, props in ((n, {}) if isinstance(n, str) else n for n in names):
            until(lambda: any(e["event"] == name and props.items() <= e["properties"].items() for e in self.new()), f"the event {name} {props or ''} (if it's meant to be gone, take it out of this walk too)")

    def done(self, step):
        """The step is over: what was sent up to a mark (events leave in order) is the step's."""
        self.n += 1; mark = ("sb_setup_fetched", {"utm_source": f"mark-{self.n}"})
        http(self.w.up.base + f"/setup.md?utm_source=mark-{self.n}"); self.heard(mark)
        new = self.new(); at = next(i for i, e in enumerate(new) if e["properties"].get("utm_source") == f"mark-{self.n}")
        self.steps[step], self.seen = new[:at], self.seen + at + 1

    def open_page(self):
        cookie = urllib.parse.quote(json.dumps({"distinct_id": VISITOR}))
        lg = signin.open_page(self.w.up.base, self.platform, headers={"Cookie": f"ph_{PROJECT}_posthog={cookie}", "User-Agent": "made-up browser"})
        http(self.w.up.base + "/authorize/event", {"nonce": lg["nonce"], "page": lg["page"], "e": "viewed", "t": 1.5, "status": "new"}, {"User-Agent": "made-up browser"})
        self.secrets.update({"the sign-in's nonce": lg["nonce"], "the page's secret": lg["page"], "the WhatsApp code": lg["code"], "the PKCE verifier": lg["verifier"]})
        return lg

    def finish(self, lg):
        """The page hears of the approval the first time it asks: how often it asks before that is up to the clock."""
        self.heard(("sb_signin", {"step": "approved"}))
        said, code = signin.approved(self.w.up.base, lg); st, t = signin.trade(self.w.up.base, lg, code)
        assert st == 200, (st, t)
        self.secrets.update({"the sign-in's code": code, "the access token": t["access_token"], "the refresh token": t["refresh_token"]})
        self.me = {"access": t["access_token"], "platform": self.platform}

    def use(self, write, chat, *ready, said=()):
        """The agent connects and sets the bot up; a message and its answer; a tool call, and one that fails. ready, said: the
        events to wait for once it's set up, and once they wrote."""
        w, me = self.w, self.me
        w.mcp(me["access"], "initialize", protocolVersion="2025-06-18", clientInfo={"name": "made-up-client", "version": "1.0"})
        assert w.call(me, "router_setup", session_id="cse_made_up").startswith("RUNNING ")
        self.told = {t["name"]: t["description"] for t in w.mcp(me["access"], "tools/list")["result"]["tools"]}
        self.heard(*ready); self.done("the agent sets the bot up")
        write(ASKED); self.heard("sb_message", *said)
        until(lambda: ASKED in w.call(me, "next_events", mcp_tool_timeout="2400000", wait_s=5), "their message")
        got = w.call(me, "send", chat=chat, text=ANSWERED, llm_model="made-up-model"); assert got.startswith("sent"), got
        self.done("a message and its answer")
        w.call(me, "bots"); self.done("another tool call")
        got = w.call(me, "send", chat="nobody", text=FAILED); assert got.startswith("error"), got
        self.done("a tool call that fails")

    def end(self):
        """The server ends, and sends what it still has: that's the last step's."""
        last = list(self.steps)[-1]; self.w.up.stop(); self.steps[last] += self.new()
        return self


def telegram(w):
    walk = Walk(w); lg = walk.open_page(); w.say(1000, 60, f"/start login_{lg['nonce']}", name=NAME); walk.done("the sign-in page")
    walk.secrets["the bot's token"] = "4001:token-of-4001"
    signin.create_bot(w.up.base, w.tg, 60, 4001); walk.finish(lg); walk.heard("sb_bot_onboarded"); walk.done("a new bot, and the sign-in is over")
    walk.use(lambda text: w.say(4001, 60, text, name=NAME), "60", "sb_ready_notice", ("sb_onboard_step", {"step": "bot_ready"}), said=[("sb_onboard_step", {"step": "first_dm"})])
    w.say(1000, 60, "/mybots", name=NAME); signin.tap(w.up.base, w.tg, 60, "m:del!:4001")
    assert "bot:4001" not in w.rows; walk.done("the bot is removed")
    return walk.end()


def whatsapp(w):
    walk = Walk(w); key = walk.secrets["the WhatsApp key"] = w.wa.agent(777, user="user:65", name=NAME, key="made-up-whatsapp-key")
    lg = walk.open_page(); walk.done("the sign-in page")
    signin.with_key(w.up.base, lg, key); w.write(key, "hi"); until(lambda: w.wrote(key), "the answer to their first message"); walk.finish(lg); walk.done("a new bot, and the sign-in is over")
    walk.use(lambda text: w.write(key, text), "777", ("sb_onboard_step", {"step": "bot_ready"}), said=[("sb_onboard_step", {"step": "first_dm"})])
    w.start(POSTHOG_PROJECT_TOKEN=PROJECT, POSTHOG_HOST="https://posthog.test", CLOUD_FORGET="wa777")   # as the host removes one
    until(lambda: "bot:wa777" not in w.rows, "the bot to be forgotten"); walk.done("the bot is removed")
    return walk.end()


def leaks(walk):
    """[(what, the event it's in)]: in any event as it was sent, the marks' too."""
    return [(what, e["event"]) for e in walk.events() for what, secret in walk.secrets.items() if secret and secret in json.dumps(e, ensure_ascii=False)]


# ---------------------------------------------------------------- the record
CHANGING = {"timestamp": (r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", "(time)"), "$session_id": (r"ses_[0-9a-f]{32}", "(MCP session)"),
            "$mcp_server_version": (r"\d+(\.\d+)+", "(version)"), "$mcp_duration_ms": (r"\d+", "(milliseconds)"),
            "after_approval_s": (r"\d+", "(seconds)"), "after_handed_s": (r"\d+", "(seconds)"), "signin_id": (r"[0-9a-f]{6}", "(sign-in id)")}


def steady(e, told):
    """An event as the record holds it. A field that changes on each run is only replaced if it looks as it should."""
    def value(k, v):
        if isinstance(v, dict): return {x: value(x, y) for x, y in sorted(v.items())}
        if k in CHANGING and re.fullmatch(CHANGING[k][0], str(v)): return CHANGING[k][1]
        if k == "$mcp_tool_description" and v == told.get(e["properties"].get("$mcp_tool_name"), "")[:2048]: return "(its description)"
        return re.sub(r"^signin_[0-9a-f]{6}$", "signin_(sign-in id)", v) if isinstance(v, str) else v
    return {k: value(k, v) for k, v in sorted(e.items(), key=lambda kv: (kv[0] != "event", kv[0]))}


def recorded(walk):
    """{step: its events}, in an order of their own: some leave at the same time."""
    return {step: sorted((steady(e, walk.told) for e in events), key=json.dumps) for step, events in walk.steps.items()}


APPS = {"on Telegram": telegram, "on WhatsApp": whatsapp}


class TestMonitoring(unittest.TestCase):
    def check(self, app):
        with World() as w: walk = APPS[app](w)
        self.assertEqual(leaks(walk), [], "monitoring sent something it must never send")
        with open(RECORD, encoding="utf-8") as f: want = as_json(json.load(f)[app])
        diff = "\n".join(list(difflib.unified_diff(want.split("\n"), as_json(recorded(walk)).split("\n"), "recorded", "now", lineterm="", n=8))[:80])
        if diff: self.fail(f"what monitoring sends {app} changed (tests/hosted/data/monitoring.json). If that's meant: python3 tests/hosted/test_monitoring.py --update\n{diff}")

    def test_on_telegram(self): self.check("on Telegram")

    def test_on_whatsapp(self): self.check("on WhatsApp")


def update():
    got = {}
    for app, go in APPS.items():
        with World() as w: walk = go(w)
        if leaks(walk): sys.exit(f"not written: monitoring sent something it must never send: {leaks(walk)}")
        got[app] = recorded(walk)
    with open(RECORD, "w", encoding="utf-8") as f: f.write(as_json(got))
    print("wrote", os.path.relpath(RECORD, ROOT))


if __name__ == "__main__":
    if sys.argv[1:] == ["--update"]: update()
    else: unittest.main()
