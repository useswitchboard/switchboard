"""Switchboard Cloud, offline: product analytics (server/analytics.py). With a PostHog token set, onboarding steps,
messages (delivered or skipped) and MCP tool calls become events, in MCP Analytics' documented shape for the MCP ones.
Ids, labels and timings only: nothing anyone wrote ever reaches an event. Without a token nothing is sent.
Uses test_cloud_managed_changes' set-up: a bot created, signed in, claimed, router up."""
import json, os, sys, time, unittest, urllib.parse, urllib.request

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

    def test_off_without_a_token(self):
        saved, analytics.TOKEN = analytics.TOKEN, ""
        try:
            n = analytics._q.qsize()
            analytics.capture("x", "tg:1", {})
            self.assertEqual(analytics._q.qsize(), n)
        finally: analytics.TOKEN = saved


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

        msgs = {e["properties"]["outcome"]: e["properties"] for e in self.events("sb_message")}
        self.assertEqual(msgs["delivered"]["chat_type"], "private"); self.assertTrue(msgs["delivered"]["from_owner"])
        self.assertEqual(msgs["skipped"]["chat_type"], "group"); self.assertFalse(msgs["skipped"]["from_owner"])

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
