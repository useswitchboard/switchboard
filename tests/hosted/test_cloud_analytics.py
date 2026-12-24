"""Switchboard Cloud, offline: product analytics (server/hosted/analytics.py). With a PostHog token set, onboarding steps,
messages (delivered or skipped) and MCP tool calls become events, in MCP Analytics' documented shape for the MCP ones.
Ids, labels and timings only: nothing anyone wrote ever reaches an event. Without a token nothing is sent.
Its set-up is hosted_setups.OneBot: a bot created, signed in, claimed, router up."""
import json, os, signal, sys, threading, time, unittest, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import inside as T   # noqa: E402
import hosted_setups, signin   # noqa: E402
from setups import BOT, OWNER   # noqa: E402
from server.hosted import analytics   # noqa: E402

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

    def test_events_reach_posthog_by_themselves(self):
        got = []
        class PostHog(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
        srv = HTTPServer(("127.0.0.1", 0), PostHog); threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.shutdown); analytics.flush()
        env = {k: v for k, v in os.environ.items() if k != "SB_ANALYTICS_DRY_RUN"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.multiple(analytics, TOKEN="phc_test", HOST=f"http://127.0.0.1:{srv.server_address[1]}"):
            analytics.capture("a", "tg:1"); T.wait_for(lambda: got, "PostHog to get it")
        self.assertEqual([(path, b["api_key"], [e["event"] for e in b["batch"]]) for path, b in got], [("/batch/", "phc_test", ["a"])])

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


class TestAnalyticsEvents(hosted_setups.OneBot, unittest.TestCase):
    def setUp(self):
        super().setUp()
        os.environ["SB_ANALYTICS_DRY_RUN"] = "1"
        self.an = self.app.analytics   # the copy this test's app loaded (load_app imports server.* afresh)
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
        client = {"Authorization": f"Bearer {tok}", "User-Agent": "Claude-User", "X-Anthropic-Client": "ClaudeAI", "MCP-Protocol-Version": "2025-06-18"}
        for method, params in (("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude-ai", "version": "1.0"}}),
                               ("tools/call", {"name": "react", "arguments": {"chat": str(OWNER), "message_id": 1, "emoji": "👍"}})):
            T.http(f"{self.base}/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, client)
        self.dm(OWNER, SECRET)
        T._mcp(self.base, tok, "tools/call", {"name": "next_events", "arguments": {}})   # takes the message: not reported
        self.group_msg(555, "chairs delivered, payment " + SECRET)   # not addressed to the bot: skipped
        T._until(lambda: any(e["properties"].get("outcome") == "skipped" for e in self.events("sb_message")))

        steps = [e["properties"]["step"] for e in self.events("sb_onboard_step")]
        for s in ("bot_created", "signin_opened", "picked_existing_bot", "agent_connected", "agent_signed_in"):
            self.assertIn(s, steps)
        self.assertTrue(all(e["distinct_id"] == f"tg:{OWNER}" for e in self.events("sb_onboard_step")))
        self.assertEqual({e["properties"].get("bot_id") for e in self.events("sb_onboard_step") if e["properties"]["step"] in ("bot_created", "agent_connected")}, {BOT})
        self.assertTrue(self.events("sb_bot_onboarded"))
        owner_new = self.events("sb_owner_new")   # created, then picked and confirmed at sign-in: one first bot, nothing else
        self.assertEqual([(e["distinct_id"], e["properties"]["bot_id"]) for e in owner_new], [(f"tg:{OWNER}", BOT)])
        self.assertEqual(self.events("sb_bot_added"), [])

        msgs = {e["properties"]["outcome"]: e["properties"] for e in self.events("sb_message")}
        self.assertEqual(msgs["delivered"]["chat_type"], "private"); self.assertTrue(msgs["delivered"]["from_owner"])
        self.assertEqual(msgs["skipped"]["chat_type"], "group"); self.assertFalse(msgs["skipped"]["from_owner"])
        self.assertEqual(msgs["skipped"]["reason"], "not_addressed")
        self.assertEqual((msgs["delivered"]["platform"], msgs["delivered"].get("smart_mode")), ("claude", None))
        connected = [e["properties"] for e in self.events("sb_onboard_step") if e["properties"]["step"] == "agent_connected"]
        self.assertTrue(connected and all(c["$set_once"] == {"first_platform": c["platform"]} for c in connected))

        # addressed to the bot by a member the owner's settings keep out: skipped too, and it says so
        acc = t.R.access.load(); acc["allowGroupMembers"] = False; t.R.access.save(acc)
        self.group_msg(555, f"@{t.R.handler.BOT} is the order ready?")
        T._until(lambda: any(e["properties"].get("reason") == "member_not_allowed" for e in self.events("sb_message")))
        kept_out = [e["properties"] for e in self.events("sb_message") if e["properties"].get("reason") == "member_not_allowed"]
        self.assertEqual([(k["outcome"], k["chat_type"], k["from_bot"]) for k in kept_out], [("skipped", "group", False)])

        # a group where the agent decides which messages are for it
        acc = t.R.access.load(); acc["groups"] = {str(GROUP): {"mode": "smart"}}; t.R.access.save(acc); self.group_msg(OWNER, "who opens tomorrow?")
        T._until(lambda: any(e["properties"].get("smart_mode") is True for e in self.events("sb_message")))

        init = self.events("$mcp_initialize")[0]["properties"]
        self.assertEqual((init["$mcp_client_name"], init["$mcp_client_version"], init["$mcp_server_name"]), ("claude-ai", "1.0", "switchboard"))
        calls = self.events("$mcp_tool_call")
        react = next(e["properties"] for e in calls if e["properties"]["$mcp_tool_name"] == "react")
        self.assertEqual([react.get(k) for k in ("$mcp_client_user_agent", "$mcp_vendor_client", "$mcp_protocol_version", "bot_id")],
                         ["Claude-User", "ClaudeAI", "2025-06-18", BOT])
        self.assertIn("emoji", react["$mcp_tool_description"])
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

    def test_a_call_its_app_gave_up_on_is_reported(self):
        t, tok = self.set_up(); signin.wait_for_taps(self.app, 0); request = json.loads(self.call(tok, "add_bot")[4:])["request"]
        clock = signin.wait_for_taps(self.app, 600); wait = T.OpenCall(self.base, tok, "add_bot", request=request); T._until(lambda: wait.pings); wait.cut()
        def gave_up(): clock.ahead += 4; return [e["properties"]["$mcp_tool_name"] for e in self.events("$mcp_tool_call") if e["properties"].get("$mcp_error_type") == "cancelled"]
        self.assertEqual(T.wait_for(gave_up), ["add_bot"])

    def test_a_server_that_hands_over_or_stops_sends_what_it_has(self):
        """While PostHog is slow to answer, events wait."""
        busy, go_on = threading.Event(), threading.Event(); self.addCleanup(go_on.set)
        class Sent(list):
            def extend(self, batch):
                if threading.current_thread().name == "analytics": busy.set(); go_on.wait(20)
                super().extend(batch)
        self.an.sent = Sent(); self.an.capture("first", "tg:1"); self.assertTrue(busy.wait(10))
        with mock.patch.object(os, "_exit") as gone:
            for name, end in (("handover", self.app.hand_over), ("stop", lambda: signal.raise_signal(signal.SIGTERM))):
                self.an.capture(name, "tg:1"); end(); self.assertEqual(self.an.sent[-1]["event"], name)
        gone.assert_called_once_with(0)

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
        client = dict.fromkeys(("platform", "session", "protocol", "version", "user_agent", "vendor"))
        for tool in ("next_events", "wake_duet"):
            for err in (None, "cancelled", "internal", "validation"):
                self.an.tool_called(1, None, tool, None, time.time(), err, None, **client)
        T._until(lambda: len(self.events("$mcp_tool_call")) >= 4)   # the sending thread may still hold the first
        calls = [(e["properties"]["$mcp_tool_name"], e["properties"]["$mcp_error_type"]) for e in self.events("$mcp_tool_call")]
        self.assertEqual(sorted(calls), [(t, e) for t in ("next_events", "wake_duet") for e in ("internal", "validation")])

    def test_a_call_with_wrong_arguments_is_the_agents_mistake_and_any_other_failure_is_ours(self):
        t, tok = self.set_up(); chat = str(OWNER)
        def call(args):
            n = len(self.events("$mcp_tool_call"))
            r = T._mcp(self.base, tok, "tools/call", {"name": "send", "arguments": args})["result"]
            self.assertTrue(r["isError"], r)
            T._until(lambda: len(self.events("$mcp_tool_call")) > n)
            p = self.events("$mcp_tool_call")[-1]["properties"]
            self.assertTrue(p["$mcp_is_error"]); return p["$mcp_error_type"]
        self.assertEqual(call({"chat": chat, "text": "hi", "reply_to": "5"}), "validation")   # not an argument of send
        self.assertEqual(call({"chat": chat}), "validation")                                  # text is required
        self.assertEqual(call({"chat": "999", "text": "hi"}), "internal")                     # it fits, and is refused
        def broken(**args): raise TypeError("our own bug")
        with mock.patch.dict(t.funcs, send=broken):
            self.assertEqual(call({"chat": chat, "text": "hi"}), "internal")

    def test_setup_page_fetch_is_reported_without_a_person(self):
        req = urllib.request.Request(f"{self.base}/setup.md?utm_source=llms.txt", headers={
            "User-Agent": "Claude-User (claude-code/2.1; +https://support.anthropic.com/)", "Referer": "https://claude.ai/chat/x"})
        urllib.request.urlopen(req).read()
        T._until(lambda: self.events("sb_setup_fetched")); e = self.events("sb_setup_fetched")[0]
        self.assertEqual({k: e["properties"][k] for k in ("$raw_user_agent", "referrer_host", "utm_source")},
                         {"$raw_user_agent": "Claude-User (claude-code/2.1; +https://support.anthropic.com/)", "referrer_host": "claude.ai", "utm_source": "llms.txt"})
        self.assertFalse(e["properties"]["$process_person_profile"])
        self.assertTrue(e["distinct_id"].startswith("setup_"))
        T.http(f"{self.base}/setup-muse.md"); T._until(lambda: len(self.events("sb_setup_fetched")) == 2)
        self.assertEqual([e["properties"]["page"] for e in self.events("sb_setup_fetched")], ["short", "muse"])

    def replay(self, page):
        """What a page's session replay starts with."""
        return json.loads(page.split("var SB_PH=")[1].split(";</script>")[0])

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
        visitor = "01a2945e-be33-7036-9439-09fb1f5befe7"   # the website's posthog-js id for this browser, in its cookie
        site_cookie = "sb_region=open; ph_phc_test_posthog=" + urllib.parse.quote(json.dumps({"distinct_id": visitor, "$device_id": visitor}))
        lg = signin.open_page(self.base, state="the-apps-state", headers={
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)", "Cookie": site_cookie})
        nonce, pg = lg["nonce"], lg["page"]
        sid = self.replay(lg["html"])["sid"]
        browser = {"X-Forwarded-For": "8.8.4.4, 10.1.2.3"}   # the person's browser, as the proxy in front says
        poll = lambda: signin.poll(self.base, lg, browser)

        self.assertEqual(self.page_event(nonce, pg, "viewed", t=0.2, status=None), 204)
        poll()
        self.assertEqual(self.page_event(nonce, pg, "telegram_opened", t=3.1), 204)
        self.assertEqual(self.page_event(nonce, pg, "hidden", t=3.4), 204)
        # Telegram opened without the bot's chat: they tap the hint's "Open Telegram again", and the link gets there
        self.assertEqual(self.page_event(nonce, pg, "open_again_app_clicked", t=9.0), 204)
        signin.say(self.base, self.tg, OWNER, f"/start login_{nonce}")
        for verb in ("ok", "go"): signin.tap(self.base, self.tg, OWNER, f"{verb}:{nonce}:{BOT}")
        self.assertEqual(self.page_event(nonce, pg, "visible", t=41.0, status="waiting_bot"), 204)
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(poll()["go"]).query)["code"][0]
        self.assertEqual(self.page_event(nonce, pg, "going_back", t=44.0, status="approved"), 204)   # after its sign-in ended
        self.assertEqual(signin.trade(self.base, lg, code)[0], 200)

        # the page may say only its own events, by its own secrets, and only so many
        self.assertEqual(self.page_event(nonce, "not-its-page", "viewed"), 404)
        self.assertEqual(self.page_event("no-such-sign-in", pg, "viewed"), 404)
        self.assertEqual(self.page_event(nonce, pg, "typed_my_password"), 400)
        for _ in range(60): self.page_event(nonce, pg, "hidden")
        self.assertEqual(self.page_event(nonce, pg, "hidden"), 429)

        steps = [e for e in self.events("sb_signin") if e["properties"]["signin_id"] == sid]
        self.assertEqual([e["properties"]["step"] for e in steps],
                         ["opened", "page_asking", "at_manager_bot", "approved", "code_handed", "code_traded"])
        self.assertEqual({e["properties"]["platform"] for e in steps}, {"claude"})
        self.assertEqual(steps[0]["distinct_id"], f"signin_{sid}"); self.assertFalse(steps[0]["properties"]["$process_person_profile"])
        self.assertIn("iPhone", steps[0]["properties"]["$raw_user_agent"])
        self.assertIs(steps[0]["properties"]["site_cookie"], True)
        # once Telegram names them, the sign-in and the browser's website visits join them, once
        self.assertEqual([(e["distinct_id"], e["properties"]["$anon_distinct_id"]) for e in self.events("$identify")],
                         [(f"tg:{OWNER}", f"signin_{sid}"), (f"tg:{OWNER}", visitor)])
        self.assertTrue(all(e["distinct_id"] == f"tg:{OWNER}" for e in steps[2:]))
        self.assertGreaterEqual(steps[3]["properties"]["page_last_asked_s"], 0)
        # only "code_handed" places anyone: the person's browser, once the sign-in knows who they are
        self.assertEqual((steps[4]["properties"]["$ip"], steps[4]["distinct_id"]), ("8.8.4.4", f"tg:{OWNER}"))
        self.assertNotIn("$geoip_disable", steps[4]["properties"])
        others = [e for e in self.events() if e is not steps[4]]
        self.assertTrue(others and all(e["properties"].get("$geoip_disable") is True and "$ip" not in e["properties"] for e in others))

        pages = [e for e in self.events("sb_signin_page") if e["properties"]["signin_id"] == sid]
        self.assertEqual([e["properties"]["action"] for e in pages][:6],
                         ["viewed", "telegram_opened", "hidden", "open_again_app_clicked", "visible", "going_back"])
        self.assertEqual(pages[0]["distinct_id"], f"signin_{sid}")
        self.assertEqual(pages[4]["distinct_id"], f"tg:{OWNER}")
        self.assertEqual((pages[4]["properties"]["t"], pages[4]["properties"]["status"]), (41.0, "waiting_bot"))
        self.assertIn("iPhone", pages[0]["properties"]["$raw_user_agent"])

        everything = json.dumps(self.events())
        for leak in (nonce, pg, code, "the-apps-state", lg["verifier"], lg["client"]):
            self.assertNotIn(leak, everything)

    def test_where_a_sign_in_stopped_is_reported(self):
        self.managed_bot(OWNER); T._until(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username)
        clock = signin.clock(self.app); self.events(); self.an.sent.clear()

        def approve():
            lg = signin.open_page(self.base); signin.say(self.base, self.tg, OWNER, f"/start login_{lg['nonce']}")
            for verb in ("ok", "go"): signin.tap(self.base, self.tg, OWNER, f"{verb}:{lg['nonce']}:{BOT}")
            return lg

        def reported():
            """What was reported of each step since the last look."""
            keep = ("reason", "stopped_at", "page_asked", "silent_s", "status", "after_approval_s", "after_handed_s")
            got = [(e["properties"]["step"], {k: v for k, v in e["properties"].items() if k in keep}) for e in self.events("sb_signin")]
            self.an.sent.clear(); return got

        lg = signin.open_page(self.base); signin.poll(self.base, lg); clock.ahead += 60; signin.poll(self.base, lg)   # its page was away
        self.assertEqual(reported()[1:], [("page_asking", {"status": "new"}), ("page_asking_again", {"status": "new", "silent_s": 60})])
        clock.ahead += 601; signin.poll(self.base, lg)   # nobody went to Telegram
        self.assertEqual(reported(), [("expired", {"stopped_at": "before_manager_bot", "page_asked": True})])
        lg = approve(); clock.ahead += 5; code = signin.approved(self.base, lg)[1]; clock.ahead += 3; reported()   # the app sends a wrong verifier, then tries again
        for _ in range(2): self.assertEqual(signin.trade(self.base, lg, code, code_verifier="wrong")[0], 400)
        self.assertEqual(reported(), [("code_refused", {"reason": "verifier", "after_handed_s": 3}), ("code_refused", {"reason": "already_traded"})])
        lg = approve(); clock.ahead += 5; signin.approved(self.base, lg)   # the app never trades the code
        self.assertEqual(reported()[-1], ("code_handed", {"after_approval_s": 5}))
        clock.ahead += 121; signin.poll(self.base, lg); signin.poll(self.base, lg)
        self.assertEqual(reported(), [("code_never_traded", {})])   # said once

    def test_the_page_is_the_persons_from_the_moment_telegram_names_them(self):
        self.managed_bot(OWNER); lg = signin.open_page(self.base)
        self.page_event(lg["nonce"], lg["page"], "telegram_opened"); signin.say(self.base, self.tg, OWNER, f"/start login_{lg['nonce']}")
        self.page_event(lg["nonce"], lg["page"], "left", persisted=True)
        first, left = self.events("sb_signin_page")
        self.assertTrue(first["distinct_id"].startswith("signin_")); self.assertEqual(left["distinct_id"], f"tg:{OWNER}")
        self.assertEqual((first["properties"].get("persisted"), left["properties"]["persisted"]), (None, True))

    def test_every_page_has_session_replay_only_with_posthog_on(self):
        page = signin.open_page(self.base)["html"]
        sid = self.events("sb_signin")[-1]["properties"]["signin_id"]   # the page's sign-in, as the server reports it
        self.assertEqual(self.replay(page), {"token": "phc_test", "api": "https://e.useswitchboard.chat", "sid": sid, "platform": "claude"})
        self.assertIn('src="/assets/replay.js?v=', page)
        js = urllib.request.urlopen(f"{self.base}/assets/replay.js").read().decode()
        self.assertIn("posthog.init(c.token", js); self.assertIn("persistence: 'memory'", js)
        # every other page the server serves is recorded too, under a fresh anonymous id
        for path in ("/add?r=nope", "/authorize?client_id=nope"):
            try: other = urllib.request.urlopen(f"{self.base}{path}").read().decode()
            except urllib.error.HTTPError as e: other = e.read().decode()
            self.assertIn('src="/assets/replay.js?v=', other, path)
            self.assertEqual(self.replay(other),
                             {"token": "phc_test", "api": "https://e.useswitchboard.chat"}, path)
        self.an.TOKEN = ""   # PostHog off: no replay either
        self.assertNotIn("replay.js", signin.open_page(self.base)["html"])

    def test_the_which_ai_picker_is_reported(self):
        app = {"client_name": "Some App", "redirect_uris": ["https://app.example.org/cb", "https://b.example.org/x"]}
        cid = json.loads(T.http(f"{self.base}/register", app)[2])["client_id"]
        ask = lambda host="app", **q: signin.open_page(self.base, client=cid, redirect_uri=f"https://{host}.example.org/cb", **q)
        ask(); ask(agent="chatgpt")
        got = self.events("sb_signin_picker")
        self.assertEqual([(e["properties"]["step"], e["properties"].get("platform")) for e in got], [("shown", None), ("picked", "chatgpt")])
        self.assertEqual(got[0]["properties"]["client_name"], "Some App")
        self.assertEqual(got[0]["properties"]["redirect_hosts"], ["app.example.org", "b.example.org"])
        self.assertTrue(all(e["distinct_id"] == f"client_{cid}" and e["properties"]["$process_person_profile"] is False for e in got))
        ask("evil")   # not its callback: no page, no event
        self.assertEqual(len(self.events("sb_signin_picker")), 2)

    def test_ready_notice_is_reported(self):
        self.set_up()
        T._until(lambda: self.events("sb_ready_notice"))
        self.assertIn("ok", self.events("sb_ready_notice")[0]["properties"])

    def test_a_removed_bot_is_reported_with_why_and_whose_it_was(self):
        removed = lambda: [(e["distinct_id"], e["properties"]["reason"]) for e in self.events("sb_bot_removed")]
        self.set_up(); self.app.on_new_bot(BOT, "51", "bot3001", before=str(OWNER))   # handed to someone else: it was the old owner's
        T._until(removed); self.assertEqual(removed(), [(f"tg:{OWNER}", "transferred")])
        T._until(lambda: BOT in self.app.BOTS); self.app.forget_bot(BOT)
        self.assertEqual(removed()[1:], [("tg:51", "deleted_in_telegram")])
        self.app.forget_bot(BOT, "named in CLOUD_FORGET"); self.assertEqual(len(removed()), 2, "it was gone already")


class TestAnalyticsOnWhatsApp(hosted_setups.WhatsApp, unittest.TestCase):
    """One person is one person, whichever of their bots an event is about, and whatever the sign-in is kept under."""
    def setUp(self):
        super().setUp(); os.environ["SB_ANALYTICS_DRY_RUN"] = "1"
        self.watch()

    def watch(self): self.an = self.app.analytics; self.an.TOKEN = "phc_test"; self.an.flush(); self.an.sent = []

    def tearDown(self): self.an.TOKEN, self.an.sent = "", None; super().tearDown()

    def events(self, name):
        self.an.flush()
        return [e for e in self.an.sent if e["event"] == name]

    def test_whose_events_are_whose(self):
        key = self.wa.agent(777, user="user:65"); lg = signin.open_page(self.base, "claude")
        signin.with_key(self.base, lg, key); self.wa.say(key, "hi"); said, code = signin.approved(self.base, lg)
        tok = signin.trade(self.base, lg, code)[1]["access_token"]
        self.assertEqual(signin.grant_of(self.app, tok)["user"], "wa777", "the sign-in itself is kept as it was")
        wait = lambda name, n=1: T._until(lambda: len(self.events(name)) >= n)
        T._until(lambda: "wa777" in self.app.BOTS and self.app.BOTS["wa777"].owner())   # the sign-in is done a moment before its bot runs and has read "hi"
        self.tool(tok, "router_setup", session_id="session_A"); wait("$mcp_tool_call")
        steps = lambda: [e["properties"]["step"] for e in self.events("sb_onboard_step")]
        for text in ("one", "two"): self.wa.say(key, text)
        wait("sb_message", 2); self.assertEqual(steps().count("first_dm"), 1); self.assertEqual(steps().count("bot_ready"), 1)
        self.assertEqual([e["properties"]["from_owner"] for e in self.events("sb_message")], [True, True])
        self.an.flush(); self.assertEqual({e["distinct_id"] for e in self.an.sent if not e["distinct_id"].startswith("signin_")}, {"wa:user:65"})

        self.app._wa_writers.clear()   # as after a restart: the bot itself knows its owner
        self.an.sent = []; self.tool(tok, "bots"); wait("$mcp_tool_call")
        self.assertEqual({e["distinct_id"] for e in self.an.sent}, {"wa:user:65"})
        self.app.forget_bot("wa777", "every WhatsApp key stayed rejected")
        self.assertEqual([(e["distinct_id"], e["properties"]) for e in self.events("sb_bot_removed")],
                         [("wa:user:65", {"bot_id": "wa777", "reason": "keys_rejected", "platform": "claude", "$geoip_disable": True})])

    def test_a_bot_from_before_doesnt_get_a_first_message_again(self):
        key = self.wa.agent(777, user="user:65"); self.connect(key); self.tool(self.sign_in(key), "router_setup", session_id="session_A")
        with self.app.BOTS["wa777"].R.state.editing("cloud_ready.json") as r: self.assertEqual(r.pop("first_dm"), 0)   # an older server's says nothing of it
        self.wa.say(key, "one"); T._until(lambda: self.events("sb_message"))
        self.assertNotIn("first_dm", [e["properties"]["step"] for e in self.events("sb_onboard_step")])


if __name__ == "__main__":
    unittest.main()
