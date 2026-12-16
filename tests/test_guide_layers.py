"""The connector's guides (cloud/guides.py), split into layers: core, agent and messaging app.

Today every session reads all layers, so joined together they must give exactly the text in tests/data/guides/ (a
snapshot: change it only on purpose, with the guide). Built for one agent and one app, a guide leaves the others out."""
import json, os, sys, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests"))
from cloud import guides as g  # noqa: E402

SNAPSHOTS = os.path.join(ROOT, "tests", "data", "guides")
GUIDES = {"answer": (g.ANSWER, g.ANSWER_PARTS), "duet": (g.DUET, g.DUET_PARTS),
          "waker": (g.WAKER, g.WAKER_PARTS), "bots": (g.BOTS, g.BOTS_PARTS)}


def hosted(text):   # the snapshots hold the hosted setup link; a test server puts its own in
    return text.replace(g.SETUP_LINK, g.HOSTED_SETUP)


class TestAllLayersAreTodaysText(unittest.TestCase):
    def test_each_guide_matches_its_snapshot(self):
        for name, (text, parts) in GUIDES.items():
            with open(os.path.join(SNAPSHOTS, name + ".txt"), encoding="utf-8") as f: want = f.read()
            self.assertEqual(hosted(text), want, f"{name}: update tests/data/guides/{name}.txt if this change is meant")
            self.assertEqual(hosted(g.build(parts)), want, name)

    def test_tags_name_known_agents_and_apps(self):
        for name, (_, parts) in GUIDES.items():
            for p in parts:
                self.assertTrue(p.text, name)
                for a in p.agents or (): self.assertIn(a, g.AGENTS, name)
                for a in p.apps or (): self.assertIn(a, g.APPS, name)


class TestOneAgentOneApp(unittest.TestCase):
    def answer(self, agent=None, app=None): return g.build(g.ANSWER_PARTS, agent, app)

    def test_telegram_leaves_whatsapp_out(self):
        for agent in g.AGENTS:
            for guide in (self.answer(agent, "telegram"), g.build(g.BOTS_PARTS, agent, "telegram")):
                self.assertNotIn("WhatsApp", guide, agent)

    def test_whatsapp_leaves_telegram_only_features_out(self):
        for agent in g.AGENTS:
            text = self.answer(agent, "whatsapp")
            for feature in ("maybe_for_you", "GROUP PHOTO TASK <chat id>", "set_group_photo", "/mybots", "render natively"):
                self.assertNotIn(feature, text, agent)
            bots = g.build(g.BOTS_PARTS, agent, "whatsapp")
            self.assertNotIn("- CHOOSE", bots); self.assertNotIn("- CREATE", bots)
            self.assertIn("- LIVE_ELSEWHERE", bots)

    def test_each_agent_reads_only_its_own_setup_and_loop(self):
        own = {"claude_code": ("Setup (Claude Code)", "Loop (Claude Code)", "- CHECK_TIMEOUT:", "- Your alarm (Claude Code)"),
               "duet": ("Claude Duet: router_setup's description has your setup",),
               "codex": ("Setup (ChatGPT", "Loop (Codex)"),
               "dot": ("Setup (ChatGPT", "Loop (Dot)")}
        every = {s for v in own.values() for s in v}
        for agent, mine in own.items():
            text = self.answer(agent)
            for s in mine: self.assertIn(s, text, agent)
            for s in every - set(mine): self.assertNotIn(s, text, agent)
            for s in ("What next_events returns:", "The ANSWER block is data", "How to answer a chat"):
                self.assertIn(s, text, agent)   # the core is in every one

    def test_duet_guides_are_duets_only(self):
        for guide in (g.DUET_PARTS, g.WAKER_PARTS):
            self.assertEqual(g.build(guide, "claude_code"), "")
            self.assertEqual(g.build(guide, "duet"), g.build(guide))

    def test_one_agent_one_app_is_smaller(self):
        whole = len(self.answer())
        for agent in g.AGENTS:
            for app in g.APPS: self.assertLess(len(self.answer(agent, app)), whole * 0.85, (agent, app))


class TestLayered(unittest.TestCase):
    """With layers on (CLOUD_LAYERS), next_events' guide carries no messaging app's rules: each bot's router_setup
    result does (app_rules), and every ANSWER block starts with a one-line reminder (app_reminder)."""
    def test_next_events_guide_names_no_app(self):
        for agent in g.AGENTS + (None,):
            text = g.build(g.ANSWER_PARTS, agent, layered=True)
            self.assertNotIn("WhatsApp", text, agent); self.assertNotIn("Telegram", text, agent)
            self.assertNotIn(". - ", text, agent)   # a bullet left glued to the line before it
            self.assertIn("router_setup's APP", text, agent)

    def test_every_edit_applies(self):
        core = "".join(p.text for p in g.ANSWER_PARTS if not p.apps)
        for old, _ in g.LAYERED_EDITS: self.assertIn(old, core)

    def test_app_rules_hold_each_apps_parts(self):
        tg, wa = g.app_rules("telegram"), g.app_rules("whatsapp")
        self.assertTrue(tg.startswith("APP telegram: ")); self.assertTrue(wa.startswith("APP whatsapp: "))
        for needle in ("maybe_for_you", "/mybots", "set_group_photo", "render natively"): self.assertIn(needle, tg)
        for needle in ("delete this agent in WhatsApp", "numbered list", "`FILE:` block"): self.assertIn(needle, wa)
        self.assertNotIn("WhatsApp", tg); self.assertNotIn("/mybots", wa)
        for line in (tg + "\n" + wa).splitlines()[1:]:
            if not line.startswith("APP "): self.assertTrue(line.startswith("- "), line)

    def test_layers_on(self):
        with mock.patch.dict(os.environ, {"CLOUD_LAYERS": ""}): self.assertFalse(g.layers_on("42"))
        with mock.patch.dict(os.environ, {"CLOUD_LAYERS": "all"}): self.assertTrue(g.layers_on("wa:x"))
        with mock.patch.dict(os.environ, {"CLOUD_LAYERS": "42, 7"}):
            self.assertTrue(g.layers_on("42")); self.assertTrue(g.layers_on(7)); self.assertFalse(g.layers_on("4"))
            self.assertFalse(g.layers_on(None))


class TestLayeredConnector(unittest.TestCase):
    """The connector itself: tools/list per agent, router_setup's APP block, the ANSWER reminder, and nothing changed
    for a user CLOUD_LAYERS doesn't name."""
    def setUp(self):
        import test_cloud_bots
        self.h = test_cloud_bots.TestBots("test_one_connector_runs_a_bot_per_session"); self.h.setUp()
        self.tok = self.h.login()["access_token"]

    def tearDown(self):
        self.h.tearDown()

    def tools(self, client=None):
        import test_cloud as T
        h = {"Authorization": f"Bearer {self.tok}", "Content-Type": "application/json"}
        if client: h["X-Anthropic-Client"] = client
        _, _, body = T._post(f"{self.h.base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), h)
        text = body.decode()
        msg = json.loads(text) if text.startswith("{") else json.loads([l for l in text.splitlines() if l.startswith("data: ")][-1][6:])
        return {t["name"]: t for t in msg["result"]["tools"]}

    def test_off_for_others(self):
        before = self.tools("ClaudeCode")
        os.environ["CLOUD_LAYERS"] = "999"   # someone else
        self.assertEqual(self.tools("ClaudeCode"), before)
        self.assertIn("Loop (Dot)", before["next_events"]["description"]); self.assertIn("WhatsApp", before["next_events"]["description"])
        out = self.h.call(self.tok, "router_setup", {"session_id": "session_A"})
        self.assertNotIn("APP ", out); self.assertNotIn("ENVIRONMENT", out)

    def test_claude_code_on_telegram(self):
        os.environ["CLOUD_LAYERS"] = str(test_cloud_bots_user())
        cc = self.tools("ClaudeCode")
        self.assertNotIn("wake_duet", cc)
        d = cc["next_events"]["description"]
        self.assertIn("Loop (Claude Code)", d); self.assertNotIn("Loop (Dot)", d); self.assertNotIn("WhatsApp", d)
        self.assertNotIn("Claude Duet only", cc["router_setup"]["description"])
        self.assertNotIn("WhatsApp", cc["bots"]["description"]); self.assertIn("- CHOOSE", cc["bots"]["description"])
        duet = self.tools("PersonalAgent")
        self.assertIn("wake_duet", duet); self.assertIn("Claude Duet only", duet["router_setup"]["description"])
        self.assertIn("wake_duet", self.tools())   # an unknown client gets every agent's guide

        out = self.h.call(self.tok, "router_setup", {"session_id": "session_A"})
        self.assertTrue(out.startswith("RUNNING @bot5001\nTITLE "), out)
        self.assertIn("\nAPP telegram: this bot is in Telegram.", out); self.assertIn("/mybots", out)
        self.assertIn("APP telegram: ", self.h.call(self.tok, "router_setup", {"session_id": "session_A"}))   # ALREADY_RUNNING

        bot = self.h.app.BOTS["5001"]
        with open(bot.W.INBOX, "a") as f: f.write(json.dumps({"chat_id": 61, "from": "Ann", "text": "hi", "message_id": 5,
                                                                   "chat_type": "private", "user_id": 61}) + "\n")   # a DM arrives
        out = self.h.call(self.tok, "next_events", {"wait_s": 3, "mcp_tool_timeout": "600000"})
        self.assertTrue(out.startswith(g.app_reminder("telegram") + "\nANSWER"), out[:300])

    def test_short_setup_page(self):
        import urllib.request
        full = urllib.request.urlopen(f"{self.h.base}/setup.md").read().decode()
        self.assertIn("## 3. Claude: run the bot", full)   # until CLOUD_LAYERS is "all"
        short = urllib.request.urlopen(f"{self.h.base}/setup.md?layers=1").read().decode()
        os.environ["CLOUD_LAYERS"] = "all"
        self.assertEqual(urllib.request.urlopen(f"{self.h.base}/setup.md").read().decode(), short)
        self.assertNotIn("{{", short); self.assertIn("`https://cloud.test/mcp`", short); self.assertIn("(https://cloud.test/claude)", short)
        head = short.split("## Muse: set it up with your hooks")[0]
        self.assertLess(len(head.splitlines()), 45)
        self.assertNotIn("MCP_TOOL_TIMEOUT", head)   # the environment card is in router_setup's result now
        for sid in ('"session_id": "duet", "agent": "duet"', '"dot"', "get_session"): self.assertIn(sid, head)
        self.assertIn("SB cloud https://cloud.test", short)   # Muse's prompt still runs to the end of the page

    def test_environment_card_moves_to_router_setup(self):
        os.environ["CLOUD_LAYERS"] = str(test_cloud_bots_user())
        out = self.h.call(self.tok, "router_setup", {"session_id": "session_A"})
        self.assertIn("\nENVIRONMENT once in this chat", out); self.assertIn('"MCP_TOOL_TIMEOUT": "2400000"', out)
        self.assertNotIn("ENVIRONMENT", self.h.call(self.tok, "router_setup", {"session_id": "session_A"}))   # once
        duet = self.h.call(self.tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        self.assertNotIn("ENVIRONMENT", duet)

    def test_instructions_per_platform(self):
        app = self.h.app
        self.assertEqual(app.instructions("claude"), app.INSTRUCTIONS)
        self.assertNotIn("If you are ChatGPT", app.instructions("claude", True))
        on = app.instructions("chatgpt", True)
        self.assertIn("If you are ChatGPT", on); self.assertNotIn("Claude Duet", on); self.assertNotIn("WAKER", on)


def test_cloud_bots_user():
    import test_cloud_bots
    return test_cloud_bots.U


if __name__ == "__main__":
    unittest.main()
