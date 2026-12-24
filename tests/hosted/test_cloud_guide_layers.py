"""What agents read, where the hosted server decides it: a WhatsApp sign-in's guides, the setup page, and choosing a bot in Telegram."""
import sys, time, unittest

import hosted_setups, signin
from inside import ROOT, _mcp, http, wait

sys.path.insert(0, ROOT)
from server.connector import guides as g  # noqa: E402


def own_app(text):
    """A bots guide without its line about adding a bot in any app (meant to name them)."""
    return "\n".join(l for l in text.split("\n") if not l.startswith("- ADD "))


class TestLayeredWhatsApp(hosted_setups.WhatsApp, unittest.TestCase):
    """A WhatsApp agent: its APP block, the reminder, the bots guide for a WhatsApp sign-in, and the
    clear error for what WhatsApp can't do."""
    def test_whatsapp_agent(self):
        h, wa = self, self.wa
        key = wa.agent(778, name="Bo")
        _, j = h.paste(key); time.sleep(0.3); wa.say(key, "hi")
        wait(lambda: h.status(j["page"]) if h.status(j["page"]) != "waiting" else None)
        token = h.sign_in(key)
        self.assertEqual(signin.grant_of(h.app, token)["app"], "whatsapp")   # recorded with the sign-in

        tools = {t["name"]: t for t in _mcp(h.base, token, "tools/list")["result"]["tools"]}
        bots = tools["bots"]["description"]
        self.assertIn("- LIVE_ELSEWHERE", bots); self.assertNotIn("Telegram bot", own_app(bots))
        self.assertNotIn("WhatsApp", tools["next_events"]["description"])

        out = h.tool(token, "router_setup", session_id="session_router")
        self.assertTrue(out.startswith("RUNNING "), out)
        self.assertIn("\nAPP whatsapp: this bot is in WhatsApp.", out); self.assertNotIn("/mybots", out)
        wa.say(key, "build me a site")
        out = h.tool(token, "next_events", wait_s=10)
        self.assertTrue(out.startswith(g.app_reminder("whatsapp") + "\nANSWER\nCHAT 778 "), out[:200])
        r = _mcp(h.base, token, "tools/call", {"name": "edit", "arguments": {"chat": "778", "message_id": "wamid.x", "text": "x"}})
        text = "".join(c.get("text", "") for c in r["result"]["content"])
        self.assertIn("WhatsApp", text); self.assertIn("can't be edited", text)


class TestLayeredConnector(hosted_setups.OneBot, unittest.TestCase):
    def test_where_the_setup_page_sends_people(self):
        page = http(self.base + "/setup.md")[2].decode()
        self.assertNotIn("{{", page); self.assertIn("`https://cloud.test/mcp`", page); self.assertIn("(https://cloud.test/claude)", page)

    def test_a_telegram_bot_that_runs_elsewhere_is_chosen_there(self):
        """CHOOSE, not LIVE_ELSEWHERE: the menu is in the manager bot's chat."""
        _, tok = self.set_up(); tools = {t["name"]: t for t in _mcp(self.base, tok, "tools/list")["result"]["tools"]}
        self.assertNotIn("WhatsApp", own_app(tools["bots"]["description"])); self.assertIn("- CHOOSE", tools["bots"]["description"])
        self.assertIn("/mybots", self.call(tok, "router_setup", session_id="session_A"))


class TestNames(unittest.TestCase):
    def test_analytics_names_each_app(self):
        from server.hosted import analytics
        self.assertEqual(analytics.person("42"), "tg:42"); self.assertEqual(analytics.person("user:7"), "wa:user:7")


if __name__ == "__main__":
    unittest.main()
