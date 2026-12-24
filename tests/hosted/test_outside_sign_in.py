"""Same from the outside, the sign-in: the addresses an app finds and uses to sign someone in, and what each answers, are
what tests/hosted/data/outside/sign-in.json says. Apps that are signed in now keep using these addresses and their tokens, so
a change there has to be meant: `python3 tests/outside.py --update` rewrites the record. This file is apart from
test_outside.py because the sign-in is a part of its own."""
import json, os, re, unittest, urllib.parse

import signin
from signin import CALLBACKS
from hosted_outside import World
from outside import addresses, answer, as_json, check_record, http, probe

RECORD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "outside")
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def record():
    """{file: text}: every sign-in address as it answers to anyone, then a whole sign-in, step by step."""
    got = {}
    with World() as w:
        s = w.start(); secret = {}   # a made-up value -> its name in the record

        def named(obj):
            text = json.dumps(obj, ensure_ascii=False)
            for value, name in secret.items(): text = text.replace(value, name)
            return json.loads(text)

        def step(what, method, path, body=b"{}", **headers):
            if isinstance(body, dict): body, headers = urllib.parse.urlencode(body).encode(), {**FORM, **headers}
            got[what] = named(answer(s.base, method, path, {k.replace("_", "-"): v for k, v in headers.items()}, body)); return got[what]

        def page(what, lg):
            """The sign-in page: which agent it's for, and the ways to approve it."""
            secret.update({lg["nonce"]: "<nonce>"} if "nonce" in lg else {})
            code, head, text = lg["status"], lg["headers"], lg["html"]
            got[what] = named({"status": code, "location": head.get("Location"), "page": re.findall(r"<(?:title|h1)[^>]*>(.*?)</", text, re.S),
                               "agent": re.findall(r'SB=\{.*?agent: "(.*?)"', text), "telegram": sorted(set(re.findall(r'https://t\.me/[^"]+', text))),
                               "whatsapp": bool(lg.get("code"))})
            return lg

        # to anyone: every sign-in address in the server's code, and the ones apps build themselves
        got["to anyone"] = probe(s.base, [p for p in addresses() if p.startswith(("/.well-known", "/authorize", "/register", "/token"))]
                                 + ["/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource/muse",
                                    "/.well-known/oauth-authorization-server/mcp", "/.well-known/openid-configuration"])
        for path in ("/mcp", "/muse/take"):
            step(f"{path} without a token", "POST", path)
            step(f"{path} with a wrong token", "POST", path, Authorization="Bearer made-up")

        # an app registers
        for what, ask in (("an app", {"redirect_uris": [CALLBACKS["claude"], "http://localhost:1/callback"], "client_name": "Made up"}),
                          ("an app with no https address", {"redirect_uris": ["http://localhost:1/callback"]}), ("not an app", [])):
            code, _, body = http(s.base + "/register", ask); body = json.loads(body)
            if "client_id" in body: body.update(client_id="<client>", client_id_issued_at="<now>")
            got["registers: " + what] = {"status": code, "body": body}

        # the sign-in page, for each app and for ones that ask wrongly
        client = {p: signin.register(s.base, p, p) for p in CALLBACKS}
        secret.update({c: f"<client {p}>" for p, c in client.items()})
        lg = {p: page(f"page for {p}", signin.open_page(s.base, p, c)) for p, c in client.items()}
        page("page for an app nobody registered", signin.open_page(s.base, "claude", "c_made-up"))
        page("page with another return address", signin.open_page(s.base, "claude", client["claude"], redirect_uri="https://claude.ai/other"))
        page("page without PKCE", signin.open_page(s.base, "claude", client["claude"], code_challenge=""))
        page("page with plain PKCE", signin.open_page(s.base, "claude", client["claude"], code_challenge_method="plain"))
        other = json.loads(http(s.base + "/register", {"redirect_uris": ["https://app.example/callback"]})[2])["client_id"]
        page("page for an app we can't tell", signin.open_page(s.base, "claude", other, redirect_uri="https://app.example/callback"))
        page("the same, once the person says it's Claude", signin.open_page(s.base, "claude", other, redirect_uri="https://app.example/callback", agent="claude"))

        # the person approves, and the app gets its tokens
        got["the page asks, before"] = signin.poll(s.base, lg["claude"])
        got["the page asks, with another page's secret"] = signin.poll(s.base, dict(lg["claude"], page=lg["chatgpt"]["page"]))

        def code_for(lg, user, bot):
            w.say(1000, user, f"/start login_{lg['nonce']}")
            w.update(1000, managed_bot={"user": {"id": user}, "bot": {"id": bot, "username": f"bot{bot}"}})
            said, code = signin.approved(s.base, lg); secret[code] = "<code>"
            return said, code
        said, code = code_for(lg["claude"], 60, 4001)
        got["the page asks, once approved"] = named(said)
        got["the page asks again"] = signin.poll(s.base, lg["claude"])
        trade = {"grant_type": "authorization_code", "code": code, "client_id": client["claude"], "redirect_uri": CALLBACKS["claude"],
                 "code_verifier": lg["claude"]["verifier"]}

        def tokens(what, **form):
            st, t = signin.token(s.base, **form); shown = dict(t)
            for k in ("access_token", "refresh_token"):
                if k in t: shown[k] = f"<{k}>"
            got[what] = {"status": st, "body": shown}; return t
        t = tokens("token for the code", **trade)
        tokens("token for the same code again", **trade)
        _, code = code_for(lg["chatgpt"], 61, 4002)
        tokens("token with another verifier", **dict(trade, code=code, client_id=client["chatgpt"], redirect_uri=CALLBACKS["chatgpt"]))
        tokens("token of an unknown kind", grant_type="password")
        tokens("refresh by another app", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=client["muse"])
        new = tokens("refresh", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=client["claude"])
        tokens("refresh with the old token", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=client["claude"])

        # what a token opens
        ping = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
        for what, token in (("the new token", new["access_token"]), ("the first token, after a refresh", t["access_token"]),
                            ("a refresh token", new["refresh_token"])):
            step(f"/mcp with {what}", "POST", "/mcp", ping, Authorization=f"Bearer {token}")
        step("/muse/bots with Claude's token", "POST", "/muse/bots", Authorization=f"Bearer {new['access_token']}")
        _, code = code_for(lg["muse"], 63, 4004)
        muse = tokens("token for Muse", grant_type="authorization_code", code=code, client_id=client["muse"], redirect_uri=CALLBACKS["muse"],
                      code_verifier=lg["muse"]["verifier"])
        step("/mcp with Muse's token", "POST", "/mcp", ping, Authorization=f"Bearer {muse['access_token']}")
        step("/muse/bots with Muse's token", "POST", "/muse/bots", Authorization=f"Bearer {muse['access_token']}")["body"] = "(its bots)"
    return {"sign-in.json": as_json(got)}


class TestOutsideSignIn(unittest.TestCase):
    def test_the_sign_in_is_as_recorded(self):
        check_record(self, record(), RECORD)
