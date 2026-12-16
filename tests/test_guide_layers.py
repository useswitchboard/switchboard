"""The connector's guides (cloud/guides.py), split into layers: core, agent and messaging app.

Today every session reads all layers, so joined together they must give exactly the text in tests/data/guides/ (a
snapshot: change it only on purpose, with the guide). Built for one agent and one app, a guide leaves the others out."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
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


if __name__ == "__main__":
    unittest.main()
