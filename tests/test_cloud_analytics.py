"""Switchboard Cloud, offline: product analytics (server/analytics.py). With a PostHog token set, onboarding steps,
messages (delivered or skipped) and MCP tool calls become events, in MCP Analytics' documented shape for the MCP ones.
Ids, labels and timings only: nothing anyone wrote ever reaches an event. Without a token nothing is sent.
Uses test_cloud_managed_changes' set-up: a bot created, signed in, claimed, router up."""
import base64, hashlib, json, os, secrets, sys, tempfile, time, unittest, urllib.parse, urllib.request
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402
import test_cloud_managed_changes as MC   # noqa: E402
from server import analytics   # noqa: E402
BOT, OWNER = MC.BOT, MC.OWNER

SECRET = "my bank PIN is 4321"
GROUP = -100777


class TestStepKeys(unittest.TestCase):
    def test_step_texts_map_to_fixed_keys(self):
        k = analytics.step_key
        self.assertEqual(k("bot created"), ("bot_created", None, {}))
        self.assertEqual(k("opened a sign-in from Muse, 1 bot(s) of theirs offered"), ("signin_opened", "muse", {"bots": 1}))
        self.assertEqual(k("opened a sign-in from Grok Bot"), ("signin_opened", "grokbot", {}))
        self.assertEqual(k("connected to Claude"), ("agent_connected", "claude", {}))
        self.assertEqual(k("agent signed in (grokbot)"), ("agent_signed_in", "grokbot", {}))
        self.assertEqual(k("started the manager bot, has 2 bot(s)"), ("manager_started", None, {"bots": 2}))
        self.assertEqual(k("started the manager bot, no bot yet"), ("manager_started", None, {"bots": 0}))
        self.assertEqual(k("Grok Bot set up, bot ready, the bot told them"), ("bot_ready", "grokbot", {"bot_told_them": True}))
        self.assertEqual(k("opened an expired sign-in link"), ("signin_link_expired", None, {}))
        self.assertEqual(k("something new"), ("other", None, {}))

    def test_client_ip_is_the_first_public_forwarded_address(self):
        ip = lambda v: analytics.client_ip({"X-Forwarded-For": v} if v is not None else {})
        self.assertEqual(ip("8.8.4.4, 10.0.0.1"), "8.8.4.4")
        self.assertEqual(ip(" 2001:4860:4860::8844 "), "2001:4860:4860::8844")
        for none in (None, "", "10.0.0.1", "127.0.0.1", "192.168.1.2, 8.8.4.4", "not an ip", "unknown, 8.8.4.4"):
            self.assertIsNone(ip(none), none)

    def test_only_an_ip_places_an_event(self):
        saved, analytics.TOKEN = analytics.TOKEN, "phc_test"
        try:
            analytics.flush(); analytics.sent = []; os.environ["SB_ANALYTICS_DRY_RUN"] = "1"
            analytics.capture("a", "tg:1", {}); analytics.capture("b", "tg:1", {}, ip="8.8.4.4"); analytics.flush()
            a, b = (e["properties"] for e in analytics.sent)
            self.assertEqual((a.get("$geoip_disable"), a.get("$ip")), (True, None))
            self.assertEqual((b.get("$geoip_disable"), b.get("$ip")), (None, "8.8.4.4"))
        finally: analytics.TOKEN, analytics.sent = saved, None

    def test_site_visitor_is_only_the_websites_anonymous_id(self):
        """The website's posthog-js cookie for this project, its distinct_id only when it's posthog-js's anonymous UUID."""
        saved, analytics.TOKEN = analytics.TOKEN, "phc_k"
        try:
            ck = lambda d, key="phc_k": f"a=1; ph_{key}_posthog=" + urllib.parse.quote(json.dumps({"distinct_id": d}))
            u = "01a2945e-be33-7036-9439-09fb1f5befe7"
            self.assertEqual(analytics.site_visitor(ck(u)), u)
            self.assertEqual(analytics.site_visitor(ck(u.upper())), u)
            for bad in (ck("tg:123"), ck("signin_abc"), ck(u + "x"), ck(u, "phc_other"), "ph_phc_k_posthog=%7Bnot-json",
                        "ph_phc_k_posthog=" + urllib.parse.quote('"' + u + '"'), "", None):
                self.assertIsNone(analytics.site_visitor(bad), bad)
            analytics.TOKEN = ""
            self.assertIsNone(analytics.site_visitor(ck(u, "")))
        finally: analytics.TOKEN = saved

    def test_off_without_a_token(self):
        saved, analytics.TOKEN = analytics.TOKEN, ""
        try:
            n = analytics._q.qsize()
            analytics.capture("x", "tg:1", {})
            self.assertEqual(analytics._q.qsize(), n)
        finally: analytics.TOKEN = saved


class TestBotCreated(unittest.TestCase):
    """A bot created through the manager bot is sb_owner_new (their first ever) or sb_bot_added (another one), on
    OAuth itself: no app, no Telegram calls on this path."""
    def setUp(self):
        from server.account import oauth
        self.oauth, self.an = oauth, oauth.analytics   # the analytics copy oauth uses
        os.environ["SB_ANALYTICS_DRY_RUN"] = "1"
        self.saved_token, self.an.TOKEN = self.an.TOKEN, "phc_test"; self.an.flush(); self.an.sent = []
        self.dir = tempfile.mkdtemp(); self.running = {}

    def tearDown(self):
        self.an.TOKEN, self.an.sent = self.saved_token, None

    def auth(self):
        a = self.oauth.OAuth(self.dir, "https://cloud.test", lambda: dict(self.running), lambda *x: None)
        return a

    def create(self, a, user, bot):
        a._manager_update({"managed_bot": {"user": {"id": user}, "bot": {"id": bot, "username": f"b{bot}"}}})

    def events(self):
        self.an.flush()
        return [(e["event"], e["distinct_id"], e["properties"].get("bot_id"), e["properties"].get("bots"))
                for e in self.an.sent if e["event"] in ("sb_owner_new", "sb_bot_added")]

    def test_first_bot_then_another(self):
        a = self.auth()
        self.create(a, 70, 4001); self.create(a, 70, 4002)
        self.assertEqual(self.events(), [("sb_owner_new", "tg:70", "4001", None), ("sb_bot_added", "tg:70", "4002", 2)])
        self.assertEqual(json.load(open(a.file))["owners"], ["70"])

    def test_the_platform_of_a_waiting_sign_in(self):
        """Created while a sign-in waits for the bot: both events say which agent it is for, and the person keeps the
        first one. Created at the manager bot by themselves: no platform."""
        a = self.auth()
        a.logins["n1"] = {"status": "waiting_bot", "user": "70", "exp": time.time() + 60, "platform": "muse"}
        self.create(a, 70, 4001)
        a.logins["n1"]["platform"] = "claude"; self.create(a, 70, 4002)
        a.logins["n1"]["exp"] = time.time() - 1; self.create(a, 70, 4003)   # that sign-in expired
        self.create(a, 80, 4004)
        self.an.flush()
        got = [(e["event"], e["distinct_id"], e["properties"].get("platform"), e["properties"].get("$set_once"))
               for e in self.an.sent if e["event"] in ("sb_owner_new", "sb_bot_added")]
        self.assertEqual(got, [("sb_owner_new", "tg:70", "muse", {"first_platform": "muse"}),
                               ("sb_bot_added", "tg:70", "claude", {"first_platform": "claude"}),
                               ("sb_bot_added", "tg:70", None, None), ("sb_owner_new", "tg:80", None, None)])

    def test_a_deleted_only_bot_still_makes_them_an_owner(self):
        a = self.auth()
        self.create(a, 70, 4001); a.forget_bot("4001"); self.create(a, 70, 4002)
        self.assertEqual(self.events(), [("sb_owner_new", "tg:70", "4001", None), ("sb_bot_added", "tg:70", "4002", 1)])

    def test_a_change_to_a_known_bot_is_neither(self):
        """Telegram sends managed_bot again for a new token or a transfer: neither event."""
        a = self.auth()
        self.create(a, 70, 4001); self.create(a, 70, 4001); self.create(a, 80, 4001)
        self.running["4002"] = object(); self.create(a, 90, 4002)   # running, no creator on record (from before creators)
        self.assertEqual(self.events(), [("sb_owner_new", "tg:70", "4001", None)])

    def test_owners_are_seeded_from_the_creators_on_record(self):
        with open(os.path.join(self.dir, "oauth.json"), "w") as f:
            json.dump({"clients": {}, "tokens": {}, "grants": {}, "creators": {"4001": "70", "4002": "70", "4003": "80"}}, f)
        a = self.auth()
        self.assertEqual(json.load(open(a.file))["owners"], ["70", "80"])
        a.forget_bot("4003"); self.create(a, 80, 4004); self.create(a, 90, 4005)
        self.assertEqual(self.events(), [("sb_bot_added", "tg:80", "4004", 1), ("sb_owner_new", "tg:90", "4005", None)])

    def test_no_state_file_is_written_at_start(self):
        a = self.auth()
        self.assertFalse(os.path.exists(a.file))


class TestAnalyticsEvents(MC.TestManagedBotChanges):
    test_new_bot_is_onboarded_once = test_new_token = test_new_owner = None   # those run in their own module

    def setUp(self):
        super().setUp()
        os.environ["SB_ANALYTICS_DRY_RUN"] = "1"
        self.an = self.app.analytics   # the copy this test's app loaded (test_cloud.load_app imports cloud.* afresh)
        self.an.TOKEN = "phc_test"; self.an.flush(); self.an.sent = []

    def tearDown(self):
        self.an.TOKEN, self.an.sent = "", None
        super().tearDown()

    def events(self, name=None):
        self.an.flush()
        return [e for e in self.an.sent if name is None or e["event"] == name]

    def group_msg(self, uid, text):
        t = self.app.BOTS[BOT]; self.n += 1
        T._post(f"{self.base}/tg/{BOT}/{t.webhook_path}", json.dumps({"update_id": self.n, "message": {
            "message_id": self.n, "date": int(time.time()), "chat": {"id": GROUP, "type": "supergroup", "title": "Shop staff"},
            "from": {"id": uid, "first_name": "Staff"}, "text": text}}).encode(),
            {"X-Telegram-Bot-Api-Secret-Token": t.webhook_secret, "Content-Type": "application/json"})

    def test_onboarding_messages_and_tool_calls(self):
        t, tok = self.set_up()
        T._mcp(self.base, tok, "initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude-ai", "version": "1.0"}})
        self.dm(OWNER, SECRET)
        T._mcp(self.base, tok, "tools/call", {"name": "next_events", "arguments": {}})   # takes the message: not reported
        self.group_msg(555, "chairs delivered, payment " + SECRET)   # not addressed to the bot: skipped
        T._until(lambda: any(e["properties"].get("outcome") == "skipped" for e in self.events("sb_message")))

        steps = [e["properties"]["step"] for e in self.events("sb_onboard_step")]
        for s in ("bot_created", "signin_opened", "picked_existing_bot", "agent_connected", "agent_signed_in"):
            self.assertIn(s, steps)
        self.assertTrue(all(e["distinct_id"] == f"tg:{OWNER}" for e in self.events("sb_onboard_step")))
        self.assertTrue(self.events("sb_bot_onboarded"))
        owner_new = self.events("sb_owner_new")   # created, then picked and confirmed at sign-in: one first bot, nothing else
        self.assertEqual([(e["distinct_id"], e["properties"]["bot_id"]) for e in owner_new], [(f"tg:{OWNER}", BOT)])
        self.assertEqual(self.events("sb_bot_added"), [])

        msgs = {e["properties"]["outcome"]: e["properties"] for e in self.events("sb_message")}
        self.assertEqual(msgs["delivered"]["chat_type"], "private"); self.assertTrue(msgs["delivered"]["from_owner"])
        self.assertEqual(msgs["skipped"]["chat_type"], "group"); self.assertFalse(msgs["skipped"]["from_owner"])
        self.assertEqual(msgs["skipped"]["reason"], "not_addressed")
        connected = [e["properties"] for e in self.events("sb_onboard_step") if e["properties"]["step"] == "agent_connected"]
        self.assertTrue(connected and all(c["$set_once"] == {"first_platform": c["platform"]} for c in connected))

        # addressed to the bot by a member the owner's settings keep out: skipped too, and it says so
        acc = t.R.access.load(); acc["allowGroupMembers"] = False; t.R.access.save(acc)
        self.group_msg(555, f"@{t.R.handler.BOT} is the order ready?")
        T._until(lambda: any(e["properties"].get("reason") == "member_not_allowed" for e in self.events("sb_message")))
        kept_out = [e["properties"] for e in self.events("sb_message") if e["properties"].get("reason") == "member_not_allowed"]
        self.assertEqual([(k["outcome"], k["chat_type"], k["from_bot"]) for k in kept_out], [("skipped", "group", False)])

        init = self.events("$mcp_initialize")[0]["properties"]
        self.assertEqual((init["$mcp_client_name"], init["$mcp_server_name"]), ("claude-ai", "switchboard"))
        calls = self.events("$mcp_tool_call")
        self.assertTrue(calls)
        for e in calls:
            p = e["properties"]
            self.assertEqual(p["$mcp_source"], "posthog_mcp_analytics")
            self.assertIsInstance(p["$mcp_is_error"], bool); self.assertIsInstance(p["$mcp_duration_ms"], int)
            self.assertTrue(p["$session_id"].startswith("ses_")); self.assertEqual(e["distinct_id"], f"tg:{OWNER}")
            self.assertNotIn("$mcp_parameters", p); self.assertNotIn("$mcp_response", p)
        names = {e["properties"]["$mcp_tool_name"] for e in calls}
        self.assertIn("router_setup", names); self.assertNotIn("next_events", names)

        everything = json.dumps(self.events())
        for leak in ("4321", "chairs", "Shop staff", "Staff"):
            self.assertNotIn(leak, everything)

    def test_calling_model_is_captured_and_never_reaches_a_tool(self):
        t, tok = self.set_up()
        tools = T._mcp(self.base, tok, "tools/list")["result"]["tools"]
        for x in tools:   # every tool lists an optional llm_model, as PostHog's SDK adds it
            self.assertEqual(x["inputSchema"]["properties"]["llm_model"]["type"], "string", x["name"])
            self.assertNotIn("llm_model", x["inputSchema"].get("required", []))
        seen, orig = [], self.app.Account.call_tool
        self.app.Account.call_tool = lambda me, name, args, *a: (seen.append(dict(args)), orig(me, name, args, *a))[1]
        try:
            T._mcp(self.base, tok, "tools/call", {"name": "bots", "arguments": {"llm_model": "claude-opus-5-5"}})
            T._mcp(self.base, tok, "tools/call", {"name": "bots", "arguments": {"llm_model": "gpt-5.2"},
                                                  "_meta": {"x-codex-turn-metadata": {"model": "gpt-5.5-codex"}}})
            T._mcp(self.base, tok, "tools/call", {"name": "bots", "arguments": {"llm_model": " unknown "}})
        finally: self.app.Account.call_tool = orig
        self.assertEqual(len(seen), 3); self.assertTrue(all("llm_model" not in a for a in seen))
        got = [(e["properties"].get("$mcp_llm_model"), e["properties"].get("$mcp_llm_model_source"))
               for e in self.events("$mcp_tool_call") if e["properties"]["$mcp_tool_name"] == "bots"]
        self.assertEqual(got, [("claude-opus-5-5", "self_reported"), ("gpt-5.5-codex", "client_metadata"), (None, None)])

    def test_long_polls_are_reported_only_when_they_fail(self):
        for tool in ("next_events", "wake_duet"):
            for err in (None, "cancelled", "internal"):
                self.an.tool_call("tg:1", {}, tool, None, time.time(), err)
        calls = [(e["properties"]["$mcp_tool_name"], e["properties"]["$mcp_error_type"]) for e in self.events("$mcp_tool_call")]
        self.assertEqual(sorted(calls), [("next_events", "internal"), ("wake_duet", "internal")])

    def test_setup_page_fetch_is_reported_without_a_person(self):
        req = urllib.request.Request(f"{self.base}/setup.md?utm_source=llms.txt", headers={
            "User-Agent": "Claude-User (claude-code/2.1; +https://support.anthropic.com/)", "Referer": "https://claude.ai/chat/x"})
        urllib.request.urlopen(req).read()
        T._until(lambda: self.events("sb_setup_fetched")); e = self.events("sb_setup_fetched")[0]
        self.assertEqual({k: e["properties"][k] for k in ("$raw_user_agent", "referrer_host", "utm_source")},
                         {"$raw_user_agent": "Claude-User (claude-code/2.1; +https://support.anthropic.com/)", "referrer_host": "claude.ai", "utm_source": "llms.txt"})
        self.assertFalse(e["properties"]["$process_person_profile"])
        self.assertTrue(e["distinct_id"].startswith("setup_"))

    def page_event(self, nonce, pg, e, **x):
        st, _, _ = T._post(f"{self.base}/authorize/event", json.dumps(dict(nonce=nonce, page=pg, e=e, **x)).encode(),
                           {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)"})
        return st

    def test_sign_in_steps_and_its_page_are_reported_by_the_sign_ins_id(self):
        """sb_signin: each server-side step of a sign-in; sb_signin_page: what its page says happened in the browser.
        Both carry the sign-in's short id, never its nonce, page secret, code or state. Until Telegram names the person,
        the sign-in is its own id, with no person profile."""
        self.managed_bot(OWNER)
        T._until(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        _, _, reg = T._post(f"{self.base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        cid = json.loads(reg)["client_id"]; v = secrets.token_urlsafe(40)
        ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": T.CB, "code_challenge": ch,
                                    "code_challenge_method": "S256", "state": "the-apps-state"})
        visitor = "01a2945e-be33-7036-9439-09fb1f5befe7"   # the website's posthog-js id for this browser, in its cookie
        site_cookie = "sb_region=open; ph_phc_test_posthog=" + urllib.parse.quote(json.dumps({"distinct_id": visitor, "$device_id": visitor}))
        req = urllib.request.Request(f"{self.base}/authorize?{q}", headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)",
                                                                           "Cookie": site_cookie})
        page = urllib.request.urlopen(req).read().decode()
        nonce = page.split("start=login_")[1].split('"')[0]; pg = page.split("p=")[1].split('"')[1]
        sid = self.app.AUTH.logins[nonce]["sid"]
        browser = {"X-Forwarded-For": "8.8.4.4, 10.1.2.3"}   # the person's browser, as the proxy in front says
        poll = lambda: json.loads(urllib.request.urlopen(urllib.request.Request(
            f"{self.base}/authorize/poll?nonce={nonce}&page={pg}", headers=browser)).read())

        self.assertEqual(self.page_event(nonce, pg, "viewed", t=0.2, status=None), 204)
        poll()
        self.assertEqual(self.page_event(nonce, pg, "telegram_opened", t=3.1), 204)
        self.assertEqual(self.page_event(nonce, pg, "hidden", t=3.4), 204)
        # Telegram opened without the bot's chat: they tap the hint's "Open Telegram again", and the link gets there
        self.assertEqual(self.page_event(nonce, pg, "open_again_app_clicked", t=9.0), 204)
        self.mgr({"message": {"chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER}, "text": f"/start login_{nonce}"}})
        for verb in ("ok", "go"):
            self.mgr({"callback_query": {"id": "c", "data": f"{verb}:{nonce}:{BOT}", "from": {"id": OWNER},
                                         "message": {"chat": {"id": OWNER}, "message_id": 9}}})
        self.assertEqual(self.page_event(nonce, pg, "visible", t=41.0, status="waiting_bot"), 204)
        code = parse_qs(urllib.parse.urlsplit(poll()["go"]).query)["code"][0]
        self.assertEqual(self.page_event(nonce, pg, "going_back", t=44.0, status="approved"), 204)   # after its sign-in ended
        st, _, _ = T._post(f"{self.base}/token", urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cid,
                           "redirect_uri": T.CB, "code_verifier": v}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 200)

        # the page may say only its own events, by its own secrets, and only so many
        self.assertEqual(self.page_event(nonce, "not-its-page", "viewed"), 404)
        self.assertEqual(self.page_event("no-such-sign-in", pg, "viewed"), 404)
        self.assertEqual(self.page_event(nonce, pg, "typed_my_password"), 400)
        for _ in range(60): self.page_event(nonce, pg, "hidden")
        self.assertEqual(self.page_event(nonce, pg, "hidden"), 429)

        signin = [e for e in self.events("sb_signin") if e["properties"]["signin_id"] == sid]
        self.assertEqual([e["properties"]["step"] for e in signin],
                         ["opened", "page_asking", "at_manager_bot", "approved", "code_handed", "code_traded"])
        self.assertEqual({e["properties"]["platform"] for e in signin}, {"claude"})
        self.assertEqual(signin[0]["distinct_id"], f"signin_{sid}"); self.assertFalse(signin[0]["properties"]["$process_person_profile"])
        self.assertIn("iPhone", signin[0]["properties"]["$raw_user_agent"])
        self.assertIs(signin[0]["properties"]["site_cookie"], True)
        # once Telegram names them, the sign-in and the browser's website visits join them, once
        self.assertEqual([(e["distinct_id"], e["properties"]["$anon_distinct_id"]) for e in self.events("$identify")],
                         [(f"tg:{OWNER}", f"signin_{sid}"), (f"tg:{OWNER}", visitor)])
        self.assertTrue(all(e["distinct_id"] == f"tg:{OWNER}" for e in signin[2:]))
        self.assertGreaterEqual(signin[3]["properties"]["page_last_asked_s"], 0)
        # only "code_handed" places anyone: the person's browser, once the sign-in knows who they are
        self.assertEqual((signin[4]["properties"]["$ip"], signin[4]["distinct_id"]), ("8.8.4.4", f"tg:{OWNER}"))
        self.assertNotIn("$geoip_disable", signin[4]["properties"])
        others = [e for e in self.events() if e is not signin[4]]
        self.assertTrue(others and all(e["properties"].get("$geoip_disable") is True and "$ip" not in e["properties"] for e in others))

        pages = [e for e in self.events("sb_signin_page") if e["properties"]["signin_id"] == sid]
        self.assertEqual([e["properties"]["action"] for e in pages][:6],
                         ["viewed", "telegram_opened", "hidden", "open_again_app_clicked", "visible", "going_back"])
        self.assertEqual(pages[0]["distinct_id"], f"signin_{sid}")
        self.assertEqual(pages[4]["distinct_id"], f"tg:{OWNER}")
        self.assertEqual((pages[4]["properties"]["t"], pages[4]["properties"]["status"]), (41.0, "waiting_bot"))
        self.assertIn("iPhone", pages[0]["properties"]["$raw_user_agent"])

        everything = json.dumps(self.events())
        for leak in (nonce, pg, code, "the-apps-state", v, cid):
            self.assertNotIn(leak, everything)

    def test_every_page_has_session_replay_only_with_posthog_on(self):
        _, _, reg = T._post(f"{self.base}/register", json.dumps({"redirect_uris": [T.CB]}).encode(), {"Content-Type": "application/json"})
        q = urllib.parse.urlencode({"response_type": "code", "client_id": json.loads(reg)["client_id"], "redirect_uri": T.CB,
                                    "code_challenge": "x" * 43, "code_challenge_method": "S256", "state": "s"})
        open_page = lambda: urllib.request.urlopen(f"{self.base}/authorize?{q}").read().decode()
        page = open_page()
        cfg = json.loads(page.split("var SB_PH=")[1].split(";</script>")[0])
        sid = next(lg["sid"] for lg in self.app.AUTH.logins.values() if lg["sid"] == cfg["sid"])
        self.assertEqual(cfg, {"token": "phc_test", "api": "https://e.useswitchboard.chat", "sid": sid, "platform": "claude"})
        self.assertIn('src="/assets/replay.js?v=', page)
        js = urllib.request.urlopen(f"{self.base}/assets/replay.js").read().decode()
        self.assertIn("posthog.init(c.token", js); self.assertIn("persistence: 'memory'", js)
        # every other page the server serves is recorded too, under a fresh anonymous id
        for path in ("/add?r=nope", "/authorize?client_id=nope"):
            try: other = urllib.request.urlopen(f"{self.base}{path}").read().decode()
            except urllib.error.HTTPError as e: other = e.read().decode()
            self.assertIn('src="/assets/replay.js?v=', other, path)
            self.assertEqual(json.loads(other.split("var SB_PH=")[1].split(";</script>")[0]),
                             {"token": "phc_test", "api": "https://e.useswitchboard.chat"}, path)
        self.an.TOKEN = ""   # PostHog off: no replay either
        self.assertNotIn("replay.js", open_page())

    def test_the_which_ai_picker_is_reported(self):
        A = self.app.AUTH
        cid = A.register(json.dumps({"client_name": "Some App", "redirect_uris": ["https://app.example.org/cb", "https://b.example.org/x"]}).encode())[1]["client_id"]
        q = urllib.parse.urlencode({"client_id": cid, "redirect_uri": "https://app.example.org/cb", "response_type": "code",
                                    "code_challenge_method": "S256", "code_challenge": "x" * 43, "state": "s"})
        A.authorize(q); A.authorize(q + "&agent=chatgpt")
        got = self.events("sb_signin_picker")
        self.assertEqual([(e["properties"]["step"], e["properties"].get("platform")) for e in got], [("shown", None), ("picked", "chatgpt")])
        self.assertEqual(got[0]["properties"]["client_name"], "Some App")
        self.assertEqual(got[0]["properties"]["redirect_hosts"], ["app.example.org", "b.example.org"])
        self.assertTrue(all(e["distinct_id"] == f"client_{cid}" and e["properties"]["$process_person_profile"] is False for e in got))
        A.authorize(q.replace("app.example.org", "evil.example.org"))   # not its callback: no page, no event
        self.assertEqual(len(self.events("sb_signin_picker")), 2)

    def test_ready_notice_is_reported(self):
        self.set_up()
        T._until(lambda: self.events("sb_ready_notice"))
        self.assertIn("ok", self.events("sb_ready_notice")[0]["properties"])


if __name__ == "__main__":
    unittest.main()
