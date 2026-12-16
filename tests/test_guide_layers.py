"""The connector's guides (cloud/guides.py), split into layers: core, agent and messaging app.

Today every session reads all layers, so joined together they must give exactly the text in tests/data/guides/ (a
snapshot: change it only on purpose, with the guide). Built for one agent and one app, a guide leaves the others out."""
import json, os, sys, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests"))
from cloud import guides as g  # noqa: E402

SNAPSHOTS = os.path.join(ROOT, "tests", "data", "guides")
GUIDES = {"answer": (g.ANSWER, g.ANSWER_PARTS), "duet": (g.DUET, g.DUET_PARTS),
          "waker": (g.WAKER, g.WAKER_PARTS), "bots": (g.BOTS, g.BOTS_PARTS)}


def own_app(text):
    """A bots guide without its lines about adding a bot in the other app (meant to name it)."""
    return "\n".join(l for l in text.split("\n") if not l.startswith(("A bot in the other app", "- CONNECT_WHATSAPP", "- LINK_TELEGRAM")))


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

    def test_no_other_agents_ways(self):
        """An agent's own guides name no other agent's tools or ways. The one line that lists every agent, for the
        person ("how to connect another agent"), is meant for all."""
        others = {"claude_code": ("Dot", "Codex", "waker", "ChatGPT", "Claude Duet runs"),
                  "codex": ("CHECK_TIMEOUT:", "get_session", "Duet", "waker", "Claude Code session"),
                  "dot": ("CHECK_TIMEOUT:", "get_session", "Duet", "waker", "Claude Code session")}
        for agent, words in others.items():
            for parts in (g.ANSWER_PARTS, g.BOTS_PARTS):
                text = "\n".join(l for l in g.build(parts, agent, layered=True).split("\n")
                                 if "connect another agent" not in l)
                for w in words: self.assertNotIn(w, text, (agent, w))

    def test_every_agent_edit_applies(self):
        for agent, edits in g.AGENT_EDITS.items():
            whole = g.build(g.ANSWER_PARTS, agent) + g.build(g.BOTS_PARTS, agent)
            for old, _ in edits: self.assertIn(old, whole, (agent, old))

    def test_every_edit_applies(self):
        core = "".join(p.text for p in g.ANSWER_PARTS + g.BOTS_PARTS if not p.apps)
        for old, _ in g.LAYERED_EDITS: self.assertIn(old, core)

    def test_app_rules_hold_each_apps_parts(self):
        tg, wa = g.app_rules("telegram"), g.app_rules("whatsapp")
        self.assertTrue(tg.startswith("APP telegram: ")); self.assertTrue(wa.startswith("APP whatsapp: "))
        for needle in ("maybe_for_you", "/mybots", "set_group_photo", "render natively"): self.assertIn(needle, tg)
        for needle in ("delete this agent in WhatsApp", "numbered list", "`FILE:` block"): self.assertIn(needle, wa)
        self.assertNotIn("WhatsApp", tg); self.assertNotIn("/mybots", wa)
        for line in (tg + "\n" + wa).splitlines()[1:]:
            if not line.startswith("APP "): self.assertTrue(line.startswith("- "), line)

    def test_format_rules_for_one_app(self):
        sys.path.insert(0, os.path.join(ROOT, "relay"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("sb_prompts_t", os.path.join(ROOT, "relay", "prompts.py"))
        P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)
        text = P.render("grokbot/cloud_routine", BOT="@b", SETUP="https://x/setup.md")
        tg, wa = g.for_app(text, "telegram"), g.for_app(text, "whatsapp")
        self.assertIn("render natively", tg); self.assertNotIn("WhatsApp", tg.split("If someone asks how to connect")[0])
        self.assertNotIn("render natively", wa); self.assertIn("Markdown headings, tables and code blocks become", wa)
        self.assertIn("never offer or mention them.", wa)

    def test_layers_on(self):
        with mock.patch.dict(os.environ, {"CLOUD_LAYERS": ""}): self.assertFalse(g.layers_on("42"))
        with mock.patch.dict(os.environ, {"CLOUD_LAYERS": "all"}): self.assertTrue(g.layers_on("wa:x"))
        with mock.patch.dict(os.environ, {"CLOUD_LAYERS": "42, 7"}):
            self.assertTrue(g.layers_on("42")); self.assertTrue(g.layers_on(7)); self.assertFalse(g.layers_on("4"))
            self.assertFalse(g.layers_on(None))


def layered_hashes():
    """sha256 (first 16 hex) of every layered guide: next_events' per agent, the bots guide per agent and app, each
    app's rules and reminder, and the environment card. `python3 -I tests/test_guide_layers.py --update` rewrites
    tests/data/guides/layered.json after a deliberate change."""
    import hashlib
    h = lambda t: hashlib.sha256(hosted(t).encode()).hexdigest()[:16]
    out = {f"next_events/{a}": h(g.build(g.ANSWER_PARTS, a, layered=True)) for a in g.AGENTS + (None,)}
    out.update({f"bots/{a}/{app}": h(g.build(g.BOTS_PARTS, a, app, layered=True)) for a in g.AGENTS + (None,) for app in g.APPS})
    out.update({f"app_rules/{app}": h(g.app_rules(app)) for app in g.APPS})
    out.update({f"app_reminder/{app}": h(g.app_reminder(app)) for app in g.APPS})
    out["env_card"] = h(g.ENV_CARD)
    return out


class TestLayeredSnapshot(unittest.TestCase):
    def test_each_layered_guide_is_deliberate(self):
        with open(os.path.join(SNAPSHOTS, "layered.json"), encoding="utf-8") as f: want = json.load(f)
        got = layered_hashes()
        changed = sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))
        self.assertEqual(changed, [], "these guides changed: if that's meant, run python3 -I tests/test_guide_layers.py --update")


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
        self.assertNotIn("WhatsApp", own_app(cc["bots"]["description"])); self.assertIn("- CHOOSE", cc["bots"]["description"])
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


class TestLayeredWhatsApp(unittest.TestCase):
    """A WhatsApp agent with layers on: its APP block, the reminder, the bots guide for a WhatsApp sign-in, and the
    clear error for what WhatsApp can't do."""
    def setUp(self):
        import test_cloud_whatsapp
        self.h = test_cloud_whatsapp.TestCloudWhatsApp("test_onboarding_sign_in_rotation_and_a_second_agent"); self.h.setUp()
        os.environ["CLOUD_LAYERS"] = "all"

    def tearDown(self):
        self.h.tearDown()

    def test_whatsapp_agent(self):
        from test_cloud import _mcp
        import test_cloud_whatsapp as W
        h, wa = self.h, self.h.wa
        key = wa.agent(778, name="Bo")
        _, j = h.paste(key); time.sleep(0.3); wa.say(key, "hi")
        W.wait(lambda: h.status(j["page"]) if h.status(j["page"]) != "waiting" else None)
        token = h.sign_in(key)
        user = h.app.AUTH.grant(f"Bearer {token}")["user"]
        self.assertEqual(g.app_of(user), "whatsapp", user)

        tools = {t["name"]: t for t in _mcp(h.base, token, "tools/list")["result"]["tools"]}
        bots = tools["bots"]["description"]
        self.assertNotIn("- CHOOSE", bots); self.assertIn("- LIVE_ELSEWHERE", bots); self.assertNotIn("Telegram bot", own_app(bots))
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


class TestOneSignInBothApps(unittest.TestCase):
    """Step 5: one sign-in runs a Telegram bot and a WhatsApp agent. A Telegram sign-in adds a WhatsApp agent (its key
    pasted on /whatsapp?add=, never in a chat); a WhatsApp sign-in links a Telegram user and adds a Telegram bot."""
    def setUp(self):
        import test_cloud_whatsapp
        self.h = test_cloud_whatsapp.TestCloudWhatsApp("test_onboarding_sign_in_rotation_and_a_second_agent"); self.h.setUp()
        os.environ["CLOUD_LAYERS"] = "all"; self.h.app.bots.WAIT = 2

    def tearDown(self):
        self.h.tearDown()

    def mgr(self, u):
        from test_cloud import _post
        A = self.h.app.AUTH
        _post(f"{self.h.base}/tg-manager/{A.mhook}", json.dumps(u).encode(),
              {"X-Telegram-Bot-Api-Secret-Token": A.mhook_header, "Content-Type": "application/json"})

    def token_for(self, user, bot=None):
        """A connector sign-in for `user` (a Telegram id, or a WhatsApp tenant's owner) holding `bot`."""
        from test_cloud import CB, _post
        _, _, reg = _post(f"{self.h.base}/register", json.dumps({"redirect_uris": [CB]}).encode(), {"Content-Type": "application/json"})
        return self.h.app.AUTH._issue(json.loads(reg)["client_id"], user, "claude", bot=bot)["access_token"]

    def code_sent(self, key):
        """The 6-digit link code the WhatsApp agent sent its owner."""
        import re, test_cloud_whatsapp as W
        return W.wait(lambda: next((re.search(r"\d{6}", x).group(0) for x in self.h.texts(key) if "code to link" in x), None))

    def say_mgr(self, uid, text, n=[100]):
        n[0] += 1
        self.mgr({"update_id": n[0], "message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": text}})

    def tap(self, uid, data, n=[200]):
        n[0] += 1
        self.mgr({"update_id": n[0], "callback_query": {"id": "c", "data": data, "from": {"id": uid},
                                                         "message": {"chat": {"id": uid}, "message_id": 9}}})

    def connect_wa(self, key, login=None, expect=("connected", "updated")):
        import test_cloud_whatsapp as W
        from test_cloud import _post
        code, _, body = _post(f"{self.h.base}/whatsapp/key", json.dumps({"key": key, **({"login": login} if login else {})}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual(code, 200, body); page = json.loads(body)["page"]
        time.sleep(0.3); self.h.wa.say(key, "hi")
        self.assertIn(W.wait(lambda: self.h.status(page) if self.h.status(page) != "waiting" else None), expect)

    def test_telegram_sign_in_adds_a_whatsapp_agent(self):
        import urllib.request
        h, wa = self.h, self.h.wa
        self.mgr({"update_id": 1, "managed_bot": {"user": {"id": 61}, "bot": {"id": 5001, "username": "bot5001"}}})
        import test_cloud as T
        T._until(lambda: "5001" in h.app.BOTS and h.app.BOTS["5001"].username)
        tok = self.token_for("61", "5001")
        os.environ["CLOUD_LAYERS"] = "61"   # only this Telegram user: the WhatsApp agent it adds is covered through its sign-in

        out = h.tool(tok, "add_bot", app="whatsapp")
        self.assertTrue(out.startswith("CONNECT_WHATSAPP "), out)
        req = json.loads(out[len("CONNECT_WHATSAPP "):])
        self.assertTrue(req["link"].startswith("https://cloud.test/whatsapp?add=w_"), req)
        page = urllib.request.urlopen(f"{h.base}/whatsapp?add={req['request']}").read().decode()
        self.assertIn("Add a WhatsApp agent for Claude", page); self.assertIn("the Claude app at <b>claude.ai</b>", page)
        self.assertIn("Switchboard on WhatsApp", urllib.request.urlopen(f"{h.base}/whatsapp?add=w_forged").read().decode())

        self.assertTrue(h.tool(tok, "add_bot", request=req["request"]).startswith("WAITING"))
        key = wa.agent(779, name="Cy")
        self.connect_wa(key, {"add": req["request"]}, expect=("confirm",))
        import test_cloud as T
        T._until(lambda: any("Connect a WhatsApp agent" in (m.get("text") or "") for m in h.tg.by("1000", "sendMessage")))
        ask = next(m for m in h.tg.by("1000", "sendMessage") if "Connect a WhatsApp agent" in (m.get("text") or ""))
        self.assertEqual(str(ask["chat_id"]), "61")   # asked in the sign-in's own Telegram
        data = json.loads(ask["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        self.assertTrue(data.endswith(":wa779"))   # the button names the agent it confirms
        other = wa.agent(785, name="Xo")   # a second paste of the same link can't swap in another agent
        self.connect_wa(other, {"add": req["request"]}, expect=("expired",))
        self.tap(61, data.rsplit(":", 1)[0] + ":wa785"); time.sleep(0.5)
        self.assertIsNone(h.app.AUTH.agent_of("wa785"))
        self.tap(99, data)   # someone else can't confirm it
        time.sleep(0.5); self.assertTrue(h.tool(tok, "add_bot", request=req["request"]).startswith("WAITING"))
        self.tap(61, data)
        T._until(lambda: h.app.AUTH.agent_of("wa779") == "Claude")
        self.assertEqual(h.tool(tok, "add_bot", request=req["request"]), "ADDED wa779")
        self.assertTrue(h.said(key, "Connecting Claude to me")); self.assertFalse(any("/setup.md" in x for x in h.texts(key)))
        self.assertEqual(h.app.AUTH.agent_of("wa779"), "Claude")

        lines = {json.loads(l[4:])["bot"]: json.loads(l[4:]) for l in h.tool(tok, "bots").splitlines() if l.startswith("BOT ")}
        self.assertEqual(lines["@bot5001"]["app"], "telegram"); self.assertEqual(lines["wa779"]["app"], "whatsapp")

        tg = h.tool(tok, "router_setup", session_id="s_tg", bot="@bot5001")
        self.assertIn("\nAPP telegram: ", tg)
        out = h.tool(tok, "router_setup", session_id="s_wa", bot="wa779")
        self.assertTrue(out.startswith("RUNNING "), out); self.assertIn("\nAPP whatsapp: ", out)

    def test_whatsapp_sign_in_adds_a_telegram_bot(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(780, name="Di")
        self.connect_wa(key)
        tok = h.sign_in(key)
        self.assertIn("confirmed in Telegram", h.tool(tok, "add_bot"))   # WhatsApp agents: confirmed in a Telegram it doesn't have yet

        out = h.tool(tok, "add_bot", app="telegram")
        self.assertTrue(out.startswith("LINK_TELEGRAM "), out)
        req = json.loads(out[len("LINK_TELEGRAM "):])
        self.assertEqual(req["link"], f"https://t.me/bot1000?start=link_{req['request']}")
        self.mgr({"update_id": 2, "message": {"chat": {"id": 62, "type": "private"}, "from": {"id": 62}, "text": f"/start link_{req['request']}"}})
        import test_cloud as T
        T._until(lambda: any("asked for a Telegram bot" in (m.get("text") or "") for m in h.tg.by("1000", "sendMessage")))
        self.assertIsNone(h.app.AUTH.grant(f"Bearer {tok}")["telegram"])   # Start alone links nothing: a bot must be picked
        self.mgr({"update_id": 3, "managed_bot": {"user": {"id": 62}, "bot": {"id": 5002, "username": "bot5002"}}})
        T._until(lambda: "5002" in h.app.BOTS and h.app.BOTS["5002"].username)
        code = self.code_sent(key)   # the sign-in's own WhatsApp agent sent its owner the code
        self.assertTrue(h.tool(tok, "add_bot", request=req["request"]).startswith("WAITING"))
        self.assertIsNone(h.app.AUTH.grant(f"Bearer {tok}")["telegram"])
        self.say_mgr(62, code)
        T._until(lambda: h.app.AUTH.grant(f"Bearer {tok}")["telegram"] == "62")
        self.assertEqual(h.tool(tok, "add_bot", request=req["request"]), "ADDED @bot5002")
        self.assertEqual(h.app.BOTS["5002"].owner(), "62")   # owner per bot: its own app's user

        tools = {t["name"]: t for t in T._mcp(h.base, tok, "tools/list")["result"]["tools"]}
        self.assertIn("app", tools["add_bot"]["inputSchema"]["properties"])
        self.assertIn("- CHOOSE", tools["bots"]["description"])   # linked to Telegram: choosing happens there now
        self.assertEqual(h.tool(tok, "add_bot", app="telegram").split(" ")[0], "CREATE")   # linked: no second link step
        self.assertEqual(h.tool(tok, "add_bot").split(" ")[0], "CREATE")   # and Telegram is its app now, as the guide says
        out = h.tool(tok, "router_setup", session_id="s_tg2", bot="@bot5002")
        self.assertIn("\nAPP telegram: ", out)

    def test_without_layers_add_bot_is_as_before(self):
        h, wa = self.h, self.h.wa
        os.environ["CLOUD_LAYERS"] = ""
        key = wa.agent(782, name="Fa"); self.connect_wa(key); tok = h.sign_in(key)
        self.assertIn("needs a Telegram sign-in", h.tool(tok, "add_bot", app="whatsapp"))

    def test_an_expired_add_is_not_connected(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(783, name="Gi")
        from test_cloud import _post
        code, _, body = _post(f"{h.base}/whatsapp/key", json.dumps({"key": key, "login": {"add": "w_gone"}}).encode(), {"Content-Type": "application/json"})
        page = json.loads(body)["page"]; time.sleep(0.3); wa.say(key, "hi")
        import test_cloud_whatsapp as W
        self.assertEqual(W.wait(lambda: h.status(page) if h.status(page) != "waiting" else None), "expired")
        code, _, _ = _post(f"{h.base}/whatsapp/key", json.dumps({"key": key, "login": {"add": ["x"]}}).encode(), {"Content-Type": "application/json"})
        self.assertEqual(code, 200)   # a malformed id is no request, not a server error

    def test_a_link_belongs_to_one_telegram_user(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(781, name="Ed"); self.connect_wa(key); tok = h.sign_in(key)
        rid = json.loads(h.tool(tok, "add_bot", app="telegram")[len("LINK_TELEGRAM "):])["request"]
        self.mgr({"update_id": 4, "message": {"chat": {"id": 63, "type": "private"}, "from": {"id": 63}, "text": f"/start link_{rid}"}})
        import test_cloud as T
        T._until(lambda: any(str(m.get("chat_id")) == "63" for m in h.tg.by("1000", "sendMessage")))
        self.mgr({"update_id": 5, "message": {"chat": {"id": 64, "type": "private"}, "from": {"id": 64}, "text": f"/start link_{rid}"}})
        T._until(lambda: any("expired" in (m.get("text") or "") for m in h.tg.by("1000", "sendMessage") if str(m.get("chat_id")) == "64"))
        self.mgr({"update_id": 6, "managed_bot": {"user": {"id": 64}, "bot": {"id": 5003, "username": "bot5003"}}})   # not theirs to add
        time.sleep(1); self.assertIsNone(h.app.AUTH.grant(f"Bearer {tok}")["telegram"])
        self.mgr({"update_id": 7, "managed_bot": {"user": {"id": 63}, "bot": {"id": 5004, "username": "bot5004"}}})
        code = self.code_sent(key)
        self.say_mgr(63, code)
        T._until(lambda: h.app.AUTH.grant(f"Bearer {tok}")["telegram"] == "63")
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED @bot5004")

    def test_a_stranger_with_the_link_cant_finish_it(self):
        """The link leaked (say, into a group): whoever opens it picks a bot, but without the code from the owner's
        WhatsApp agent it never joins the sign-in."""
        h, wa = self.h, self.h.wa
        key = wa.agent(784, name="Hu"); self.connect_wa(key); tok = h.sign_in(key)
        rid = json.loads(h.tool(tok, "add_bot", app="telegram")[len("LINK_TELEGRAM "):])["request"]
        self.say_mgr(65, f"/start link_{rid}")
        self.mgr({"update_id": 300, "managed_bot": {"user": {"id": 65}, "bot": {"id": 5005, "username": "bot5005"}}})
        code = self.code_sent(key)
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(2): self.say_mgr(65, wrong)
        self.mgr({"update_id": 301, "managed_bot": {"user": {"id": 65}, "bot": {"id": 5006, "username": "bot5006"}}})
        time.sleep(0.5)   # picking again sends no new code and keeps the count
        import re
        self.assertEqual(sum(1 for x in h.texts(key) if "code to link" in x), 1)
        self.say_mgr(65, wrong)
        import test_cloud as T
        T._until(lambda: any("has expired" in (m.get("text") or "") for m in h.tg.by("1000", "sendMessage") if str(m.get("chat_id")) == "65"))
        self.say_mgr(65, code)   # too late, even with the right code
        time.sleep(0.5)
        self.assertIsNone(h.app.AUTH.grant(f"Bearer {tok}")["telegram"])
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "EXPIRED")


def test_cloud_bots_user():
    import test_cloud_bots
    return test_cloud_bots.U


if __name__ == "__main__":
    if sys.argv[1:] == ["--update"]:
        with open(os.path.join(SNAPSHOTS, "layered.json"), "w", encoding="utf-8") as f:
            json.dump(layered_hashes(), f, indent=1, sort_keys=True); f.write("\n")
        sys.exit(0)
    unittest.main()
