"""One way to sign a person in, for every test: the app and the person do it over HTTP and the fake Telegram, as in life.

    me = signin.sign_in(base, tg, user=60, bot="4001")              # Claude's sign-in; the person creates the bot
    me = signin.sign_in(base, tg, 60, "4001", "grokbot", pick=True)  # Grok Bot's; they pick a bot they have
    me["access"], me["refresh"], me["client"]

A test about one step takes the steps itself: open_page, say or tap (to the manager bot), create_bot, poll, approved,
trade. The last part answers what tests ask about sign-ins. Besides the sign-in's own tests (test_sign_in_apart.py lists
them), only this file touches the server's sign-in object, app.AUTH: when that changes, no other test has to."""
import base64, hashlib, itertools, json, re, secrets, sys, time, urllib.parse

from inside import MGR, Clock, _post, http, wait_for

PUBLIC = "https://cloud.test"   # the server's own address in links: it doesn't exist
CALLBACKS = {"claude": "https://claude.ai/api/mcp/auth_callback", "chatgpt": "https://chatgpt.com/connector/oauth/made-up",
             "grokbot": "https://www.cursor.com/agents/mcp/oauth/callback",   # Grok Bot's connector registers Cursor's
             "grokbuild": "https://www.cursor.com/agents/mcp/oauth/callback",   # and so does Grok Build's: the resource marks it
             "antigravity": "https://antigravity.google.com/oauth/callback",
             "muse": "https://muse.example/oauth/callback"}   # whatever Muse registers: the resource, not the host, marks it
RESOURCES = {"muse": PUBLIC + "/muse", "grokbuild": PUBLIC + "/grok-build"}   # the agents with a connector address of their own
_ids = itertools.count(1)


# ---------------------------------------------------------------- the app
def register(base, platform="claude", name=None, *more):
    """The app registers itself (more: other return addresses it names). Returns its client id."""
    code, _, body = http(base + "/register", {"redirect_uris": [CALLBACKS[platform], *more], **({"client_name": name} if name else {})})
    assert code == 201, (code, body)
    return json.loads(body)["client_id"]


def link(base, platform="claude", client=None, **query):
    """Where the app sends the person to sign in ("url"), and what it keeps for itself until they're back."""
    client, v = client or register(base, platform), secrets.token_urlsafe(40)
    q = {"response_type": "code", "client_id": client, "redirect_uri": CALLBACKS[platform], "code_challenge_method": "S256", "state": "made-up",
         "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode(),
         **({"resource": RESOURCES[platform]} if platform in RESOURCES else {}), **query}
    return {"platform": platform, "client": client, "verifier": v, "url": base + "/authorize?" + urllib.parse.urlencode(q)}


def open_page(base, platform="claude", client=None, headers=None, **query):
    """The app sends the person to the sign-in page. Returns what comes with it that the app or the page then needs; "code" is
    the one to send in WhatsApp."""
    got = link(base, platform, client, **query)
    code, head, body = http(got["url"], headers=headers); page = body.decode()
    got.update(status=code, headers=head, html=page)
    if "start=login_" in page:
        wa = re.search(r"Send it <b>(\d{4} \d{4})</b> in WhatsApp", page)
        got.update(nonce=page.split("start=login_")[1].split('"')[0], page=page.split("p=")[1].split('"')[1], code=wa and wa.group(1))
    return got


def poll(base, lg, headers=None):
    """What the sign-in page hears when it asks."""
    return json.loads(http(base + f"/authorize/poll?nonce={lg['nonce']}&page={lg['page']}", headers=headers)[2])


def approved(base, lg):
    """What the page hears once the sign-in is approved, and the code in it. It hears it once."""
    said = {}
    wait_for(lambda: said.update(poll(base, lg)) or "go" in said, "the sign-in's approval", 20)
    assert said["status"] == "approved" and said["go"].startswith(CALLBACKS[lg["platform"]] + "?"), said
    return said, urllib.parse.parse_qs(urllib.parse.urlsplit(said["go"]).query)["code"][0]


def token(base, **form):
    """POST /token -> (status, answer)."""
    code, _, body = http(base + "/token", urllib.parse.urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    return code, json.loads(body)


def trade(base, lg, code, **form):
    """The app trades the page's code for its tokens -> (status, answer)."""
    return token(base, **{"grant_type": "authorization_code", "code": code, "client_id": lg["client"],
                          "redirect_uri": CALLBACKS[lg["platform"]], "code_verifier": lg["verifier"], **form})


def finish(base, lg):
    """The page of an approved sign-in returns to the app, which trades the code. Returns the app's tokens."""
    st, t = trade(base, lg, approved(base, lg)[1])
    assert st == 200, (st, t)
    return {"platform": lg["platform"], "client": lg["client"], "access": t["access_token"], "refresh": t["refresh_token"]}


def refresh(base, me):
    """The app trades its refresh token, as it does every day. Returns the status and the answer."""
    st, t = token(base, grant_type="refresh_token", refresh_token=me["refresh"], client_id=me["client"])
    if st == 200: me.update(access=t["access_token"], refresh=t["refresh_token"])
    return st, t


# ---------------------------------------------------------------- the person, in Telegram
def manager_hook(tg):
    """Where Telegram sends the manager bot's updates, as the server asked it to: (path, headers)."""
    hook = tg.by(MGR.split(":")[0], "setWebhook")[-1]
    return urllib.parse.urlsplit(hook["url"]).path, {"X-Telegram-Bot-Api-Secret-Token": hook["secret_token"], "Content-Type": "application/json"}


def manager_chat(tg, user):
    """What the person sees in their chat with the manager bot, oldest first: each message as last edited."""
    return [m["text"] for m in tg.chat(MGR.split(":")[0], user).values()]


def to_manager(base, tg, **update):
    """Telegram sends the manager bot an update. Returns the status the server answered."""
    path, headers = manager_hook(tg)
    return _post(base + path, json.dumps({"update_id": next(_ids), **update}).encode(), headers)[0]


def say(base, tg, user, text):
    """The person writes to the manager bot. Opening a link to it is `/start <what the link says>`."""
    return to_manager(base, tg, message={"message_id": next(_ids), "date": int(time.time()), "chat": {"id": user, "type": "private"},
                                         "from": {"id": user, "first_name": "Ann"}, "text": text})


def tap(base, tg, user, data):
    """The person taps a button of the manager bot's (or sends its data without having the button: a forged tap). Returns
    what pops up ("": nothing). Every tap is answered, once: until then Telegram shows the button as working."""
    q, seen = f"c{next(_ids)}", tg.chat(MGR.split(":")[0], user)
    message_id = next((i for i, m in reversed(seen.items()) if json.dumps(data) in m.get("reply_markup", "")), 9)
    to_manager(base, tg, callback_query={"id": q, "data": data, "from": {"id": user, "first_name": "Ann"},
                                         "message": {"chat": {"id": user}, "message_id": message_id}})
    said = [p.get("text", "") for p in tg.by(MGR.split(":")[0], "answerCallbackQuery") if p["callback_query_id"] == q]
    assert len(said) == 1, f"the tap on {data} got {len(said)} answers"
    return said[0]


def create_bot(base, tg, user, bot):
    """The person creates a bot through the manager bot. With a sign-in of theirs waiting, that approves it."""
    return to_manager(base, tg, managed_bot={"user": {"id": user, "first_name": "Ann"}, "bot": {"id": int(bot), "username": f"bot{bot}"}})


def sign_in(base, tg, user, bot, platform="claude", pick=False):
    """A whole sign-in: the person opens the manager bot from the page and creates the bot there, or (pick) picks one they
    have and confirms the app it goes to. Returns the app's tokens."""
    lg = open_page(base, platform); say(base, tg, user, f"/start login_{lg['nonce']}")
    if pick:
        for verb in ("ok", "go"): tap(base, tg, user, f"{verb}:{lg['nonce']}:{bot}")
    else: create_bot(base, tg, user, bot)
    return finish(base, lg)


# ---------------------------------------------------------------- the person, in WhatsApp
def sign_in_whatsapp(base, wa, key, platform="claude"):
    """A whole sign-in approved in WhatsApp: the person sends the page's code to their agent, which names the app and asks,
    and says yes. Returns the app's tokens."""
    app, agent = {"claude": ("Claude at claude.ai", "Claude"), "chatgpt": ("ChatGPT", "ChatGPT")}[platform]
    heard = lambda part: wait_for(lambda: any(part in m["text"]["body"] for m in wa.sent(key) if m.get("type") == "text"), repr(part))
    lg = open_page(base, platform); wa.say(key, lg["code"]); heard("This code connects " + app)
    time.sleep(0.3); wa.say(key, "yes"); heard(f"✅ {agent} is connected to this agent")
    return finish(base, lg)


def with_key(base, lg, key):
    """The person pastes their WhatsApp agent's key on the sign-in page. Returns what the page hears."""
    code, _, body = http(base + "/whatsapp/key", {"key": key, "login": {"nonce": lg["nonce"], "page": lg["page"]}})
    assert code == 200, (code, body)
    return json.loads(body)["status"]


# ---------------------------------------------------------------- what the server knows about its sign-ins (app.AUTH)
def grant_of(app, access):
    """The sign-in an access token belongs to (its user, bots, platform and messaging app), or None."""
    return app.AUTH.grant(f"Bearer {access}")


def holder_of(app, access):
    """Whose an access token is, and its (first) bot: (user, bot), or None."""
    return app.AUTH.check(f"Bearer {access}")


def platform_of(app, access):
    """Which agent an access token went to: "claude", "chatgpt", "grokbot", "grokbuild", "antigravity", "muse", or None."""
    return app.AUTH.platform(f"Bearer {access}")


def agent_of(app, bot):
    """The agent on record for a bot, or None."""
    return app.AUTH.agent_of(bot)


def new_bot_page(app, request):
    """What the page of an agent's add_bot request offers: its agent, host and apps, or None once it's gone."""
    return app.AUTH.add_page(request)


def hold_code(app, query):
    """The browser came back to the server from a sign-in of a chat's script, with this query. Whether it's held for it."""
    return app.AUTH.hold_code(query)


def creator_of(app, bot):
    """Who created a bot, or None."""
    return app.AUTH.creator(bot)


def is_deleted(app, bot):
    """Whether Telegram says the bot was deleted."""
    return app.AUTH.bot_deleted(bot)


def on_bot_token(app, fetch):
    """From here on the server gets a managed bot's token from fetch(bot, ask), so a test can count it, slow it down or
    make it fail; ask(bot) asks Telegram, as the server does."""
    ask = app.AUTH.managed_token
    app.AUTH.managed_token = lambda bot: fetch(bot, ask)


def log_to(app, log):
    """The server's log lines, the sign-in's too, go to log. A bot gets it when it starts."""
    app.log = app.AUTH.log = log


def module(app):
    """The sign-in's module as this server loaded it, for its limits (MAX_LOGINS, ...)."""
    return sys.modules[type(app.AUTH).__module__]


def clock(app):
    """The sign-in's clock: put it `ahead` and what expires has expired."""
    return Clock(module(app))


def wait_for_taps(app, seconds):
    """How long a tool call waits for a tap in Telegram. Returns those calls' clock."""
    app.bots.WAIT = seconds; return Clock(app.bots)
