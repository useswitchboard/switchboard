"""The connector's guides (server/connector/guides.py), split into layers: core, agent and messaging app.

Today every session reads all layers, so joined together they must give exactly the text in tests/data/guides/ (a
snapshot: change it only on purpose, with the guide). Built for one agent and one app, a guide leaves the others out."""
import json, os, sys, time, unittest, urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests"))
from server.connector import guides as g  # noqa: E402

SNAPSHOTS = os.path.join(ROOT, "tests", "data", "guides")
GUIDES = {"answer": (g.ANSWER, g.ANSWER_PARTS), "duet": (g.DUET, g.DUET_PARTS),
          "waker": (g.WAKER, g.WAKER_PARTS), "bots": (g.BOTS, g.BOTS_PARTS)}


def own_app(text):
    """A bots guide without its line about adding a bot in any app (meant to name them)."""
    return "\n".join(l for l in text.split("\n") if not l.startswith("- ADD "))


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
        sys.path.insert(0, ROOT)
        import importlib.util
        spec = importlib.util.spec_from_file_location("sb_prompts_t", os.path.join(ROOT, "server", "connector", "prompts.py"))
        P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)
        text = lambda m: P.render("grokbot/cloud_routine", BOT="@b", SETUP="https://x/setup.md", MESSENGER=m)   # named: no default
        tg, wa = g.for_app(text("Telegram"), "telegram"), g.for_app(text("WhatsApp"), "whatsapp")
        self.assertIn("render natively", tg); self.assertNotIn("WhatsApp", tg.split("If someone asks how to connect")[0])
        self.assertNotIn("render natively", wa); self.assertIn("Markdown headings, tables and code blocks become", wa)
        self.assertIn("never offer or mention them.", wa)
        self.assertNotIn("On WhatsApp", tg); self.assertNotIn("delete this agent", tg); self.assertIn("/mybots", tg)   # its own steps only
        self.assertNotIn("/mybots", wa); self.assertNotIn("On Telegram", wa); self.assertIn("disconnect you: delete this agent in WhatsApp", wa)
        self.assertIn('On WhatsApp: "Create another agent in WhatsApp', wa)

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
        self.assertNotIn("<!--", short)   # the files' notes for editors are never served

    def test_setup_page_from_agent_files(self):
        from server.connector import setup_page
        page = setup_page.layered()
        for agent in setup_page.AGENTS:   # every agent has its file, and its bullet is on the page, in order
            got = setup_page.parts(agent)
            self.assertIn("AGENTS", got, agent); self.assertIn(got["AGENTS"], page)
        order = [page.index(setup_page.parts(a)["AGENTS"]) for a in setup_page.AGENTS]
        self.assertEqual(order, sorted(order))
        hosts = [a for a in setup_page.AGENTS if "CONNECTORS" in setup_page.parts(a)]
        self.assertEqual(hosts, ["claude", "chatgpt", "grokbot"])   # the agents that host a connector
        self.assertNotIn("{{AGENTS}}", page); self.assertNotIn("{{CONNECTORS}}", page); self.assertNotIn("{{PAGES}}", page)
        self.assertTrue(page.rstrip().endswith("{{MUSE_SETUP}}"))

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
        self.assertEqual(h.app.AUTH.grant(f"Bearer {token}")["app"], "whatsapp")   # recorded with the sign-in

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
    """Step 5: one sign-in, bots in any app: add_bot links /add, where the person picks the app, then its own flow.
    Unless the app itself shows it's the sign-in's own person, the page needs a code the sign-in's existing bot sends."""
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

    def wa_codes(self, key):
        """{the bot it names: the 6-digit /add code} a WhatsApp agent sent its owner."""
        import re
        return {re.search(r"adds (.+?) to ", x).group(1): x[2:8] for x in self.h.texts(key) if "Switchboard page" in x}

    def tg_codes(self, bot):
        """{the bot it names: the 6-digit /add code} a Telegram bot sent its owner."""
        import re
        return {re.search(r"adds (.+?) to ", m["text"]).group(1): m["text"][2:8] for m in self.h.tg.by(bot, "sendMessage")
                if "Switchboard page" in (m.get("text") or "")}

    def wa_code(self, key, label):
        import test_cloud_whatsapp as W
        return W.wait(lambda: self.wa_codes(key).get(label))

    def say_mgr(self, uid, text, n=[100]):
        n[0] += 1
        self.mgr({"update_id": n[0], "message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid}, "text": text}})

    def new_bot(self, uid, bid, n=[400]):
        n[0] += 1
        self.mgr({"update_id": n[0], "managed_bot": {"user": {"id": uid}, "bot": {"id": bid, "username": f"bot{bid}"}}})

    def add(self, tok):
        out = self.h.tool(tok, "add_bot")
        self.assertTrue(out.startswith("ADD "), out)
        return json.loads(out[4:])

    def code(self, rid, code):
        from test_cloud import _post
        return json.loads(_post(f"{self.h.base}/add/code", json.dumps({"r": rid, "code": code}).encode(), {"Content-Type": "application/json"})[2])

    def status(self, rid):
        import urllib.request
        return json.loads(urllib.request.urlopen(f"{self.h.base}/add/poll?r={rid}").read())

    def connect_wa(self, key, login=None, expect=("connected", "updated")):
        import test_cloud_whatsapp as W
        from test_cloud import _post
        code, _, body = _post(f"{self.h.base}/whatsapp/key", json.dumps({"key": key, **({"login": login} if login else {})}).encode(),
                              {"Content-Type": "application/json"})
        self.assertEqual(code, 200, body); page = json.loads(body)["page"]; self.last_wa_page = page
        time.sleep(0.3); self.h.wa.say(key, "hi")
        self.assertIn(W.wait(lambda: self.h.status(page) if self.h.status(page) != "waiting" else None), expect)

    def tg_sign_in(self, uid, bid):
        import test_cloud as T
        self.new_bot(uid, bid)
        T._until(lambda: str(bid) in self.h.app.BOTS and self.h.app.BOTS[str(bid)].username)
        return self.token_for(str(uid), str(bid))

    def test_the_page_offers_each_app(self):
        import urllib.request
        tok = self.tg_sign_in(60, 5000)
        req = self.add(tok)
        self.assertTrue(req["link"].startswith("https://cloud.test/add?r=a_"), req)
        page = urllib.request.urlopen(f"{self.h.base}/add?r={req['request']}").read().decode()
        self.assertIn("Add a bot for Claude", page); self.assertIn("the Claude app at <b>claude.ai</b>", page)
        self.assertIn(f"https://t.me/bot1000?start=add_{req['request']}", page)
        self.assertIn(f"/whatsapp?add={req['request']}", page)
        self.assertIn("has expired", urllib.request.urlopen(f"{self.h.base}/add?r=a_forged").read().decode())
        tools = {t["name"]: t for t in __import__("test_cloud")._mcp(self.h.base, tok, "tools/list")["result"]["tools"]}
        self.assertNotIn("app", tools["add_bot"]["inputSchema"]["properties"])
        self.assertIn("- ADD ", tools["bots"]["description"]); self.assertNotIn("- CREATE ", tools["bots"]["description"])

    def test_telegram_sign_in_adds_a_telegram_bot_in_one_go(self):
        """Same app, same person: Telegram shows it's the sign-in's own user, so no code."""
        h = self.h
        tok = self.tg_sign_in(66, 5010)
        req = self.add(tok)
        self.say_mgr(67, f"/start add_{req['request']}")   # someone else opened the link first: that claims nothing
        self.say_mgr(66, f"/start add_{req['request']}")
        self.new_bot(66, 5011)
        import test_cloud as T
        T._until(lambda: "5011" in h.app.BOTS and h.app.BOTS["5011"].username)
        self.assertEqual(h.tool(tok, "add_bot", request=req["request"]), "ADDED @bot5011")
        self.assertEqual(self.tg_codes("5010"), {})

    def test_telegram_sign_in_adds_a_whatsapp_agent(self):
        import test_cloud_whatsapp as W
        h, wa = self.h, self.h.wa
        tok = self.tg_sign_in(61, 5001)
        os.environ["CLOUD_LAYERS"] = "61"   # only this Telegram user: the WhatsApp agent it adds is covered through its sign-in
        req = self.add(tok); rid = req["request"]
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))
        key = wa.agent(779, name="Cy")
        self.connect_wa(key, {"add": rid}, expect=("code",))
        labels = W.wait(lambda: list(self.tg_codes("5001")) or None)
        self.assertEqual(len(labels), 1); self.assertTrue(labels[0].startswith('a WhatsApp agent tagged "'), labels)
        tag = labels[0].split('"')[1]
        code = self.tg_codes("5001")[labels[0]]   # the sign-in's bot, in its own app, names what it adds
        import urllib.request
        page = urllib.request.urlopen(f"{h.base}/add?r={rid}&p={self.last_wa_page}").read().decode()
        self.assertIn(f"tagged <b>“{tag}”</b>", page)   # the page that got the key shows the same tag
        self.assertEqual(self.status(rid), {"status": "code"})   # nothing about the sign-in's bots, for whoever holds the link
        self.connect_wa(wa.agent(785, name="Xo"), {"add": rid}, expect=("code",))   # someone else's agent waits too...
        W.wait(lambda: len(self.tg_codes("5001")) == 2 or None)   # ...with its own code and tag
        bad = next(x for x in ("000000", "111111", "222222") if x not in self.tg_codes("5001").values())
        self.assertEqual(self.code(rid, bad), {"status": "wrong"})
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))
        self.assertEqual(self.code(rid, code), {"status": "done"})
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED wa779")
        import test_cloud as T
        T._until(lambda: h.app.AUTH.agent_of("wa779") == "Claude")
        self.assertIsNone(h.app.AUTH.agent_of("wa785"))
        self.assertTrue(h.said(key, "Connecting Claude to me")); self.assertFalse(any("/setup.md" in x for x in h.texts(key)))

        lines = {json.loads(l[4:])["bot"]: json.loads(l[4:]) for l in h.tool(tok, "bots").splitlines() if l.startswith("BOT ")}
        self.assertEqual(lines["@bot5001"]["app"], "telegram"); self.assertEqual(lines["wa779"]["app"], "whatsapp")
        self.assertIn("\nAPP telegram: ", h.tool(tok, "router_setup", session_id="s_tg", bot="@bot5001"))
        out = h.tool(tok, "router_setup", session_id="s_wa", bot="wa779")
        self.assertTrue(out.startswith("RUNNING "), out); self.assertIn("\nAPP whatsapp: ", out)

    def test_whatsapp_sign_in_adds_a_telegram_bot(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(780, name="Di"); self.connect_wa(key); tok = h.sign_in(key)
        rid = self.add(tok)["request"]
        self.say_mgr(62, f"/start add_{rid}")
        self.new_bot(62, 5002)
        code = self.wa_code(key, "the Telegram bot @bot5002")   # the sign-in's WhatsApp agent told its owner
        import test_cloud as T
        T._until(lambda: any("Type it on the Switchboard page" in (m.get("text") or "") for m in h.tg.by("1000", "sendMessage")))
        self.assertFalse(any("paste this link" in (m.get("text") or "") for m in h.tg.by("1000", "sendMessage")))
        self.assertTrue(h.tool(tok, "add_bot", request=rid).startswith("WAITING"))
        self.assertEqual(self.code(rid, code), {"status": "done"})
        T._until(lambda: h.app.AUTH.agent_of("5002") == "Claude")
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "ADDED @bot5002")
        self.assertEqual(h.app.BOTS["5002"].owner() or h.app.AUTH.creator("5002"), "62")   # each bot: its own app's owner
        self.assertIn("\nAPP telegram: ", h.tool(tok, "router_setup", session_id="s_tg2", bot="@bot5002"))

    def test_a_stranger_with_the_link_cant_finish_it(self):
        """The link leaked (say, into a group): whoever opens it picks a bot, but without the code from the owner's
        own bot it never joins the sign-in, and picking again doesn't reset the count."""
        h, wa = self.h, self.h.wa
        key = wa.agent(784, name="Hu"); self.connect_wa(key); tok = h.sign_in(key)
        rid = self.add(tok)["request"]
        self.say_mgr(65, f"/start add_{rid}")
        self.new_bot(65, 5005)
        code = self.wa_code(key, "the Telegram bot @bot5005")   # the owner sees it's not theirs
        self.new_bot(65, 5006)   # another bot gets its own code; the count of tries doesn't reset
        self.wa_code(key, "the Telegram bot @bot5006")
        wrong = next(x for x in ("000000", "111111", "222222") if x not in self.wa_codes(key).values())
        for _ in range(2): self.assertEqual(self.code(rid, wrong), {"status": "wrong"})
        self.assertEqual(self.code(rid, wrong), {"status": "expired"})
        self.assertEqual(self.code(rid, code), {"status": "expired"})   # too late, even with the right code
        self.assertEqual(h.tool(tok, "add_bot", request=rid), "EXPIRED")
        self.assertIsNone(h.app.AUTH.agent_of("5005"))

    def test_without_layers_add_bot_is_as_before(self):
        h, wa = self.h, self.h.wa
        os.environ["CLOUD_LAYERS"] = ""
        key = wa.agent(782, name="Fa"); self.connect_wa(key); tok = h.sign_in(key)
        self.assertIn("needs a Telegram sign-in", h.tool(tok, "add_bot"))

    def test_an_expired_add_is_not_connected(self):
        h, wa = self.h, self.h.wa
        key = wa.agent(783, name="Gi")
        from test_cloud import _post
        code, _, body = _post(f"{h.base}/whatsapp/key", json.dumps({"key": key, "login": {"add": "a_gone"}}).encode(), {"Content-Type": "application/json"})
        page = json.loads(body)["page"]; time.sleep(0.3); wa.say(key, "hi")
        import test_cloud_whatsapp as W
        self.assertEqual(W.wait(lambda: h.status(page) if h.status(page) != "waiting" else None), "expired")
        code, _, _ = _post(f"{h.base}/whatsapp/key", json.dumps({"key": key, "login": {"add": ["x"]}}).encode(), {"Content-Type": "application/json"})
        self.assertEqual(code, 200)   # a malformed id is no request, not a server error
        self.assertEqual(self.code(["x"], "1"), {"status": "expired"})
        _, _, body = _post(f"{h.base}/add/code", b"[]", {"Content-Type": "application/json"})
        self.assertEqual(json.loads(body), {"status": "expired"})


class TestCommandMenuRetries(unittest.TestCase):
    """server/apps/telegram/handler.set_commands on a bot of its own, against a scripted Telegram: what's left pending
    (COMMANDS_PENDING, for the cloud's 30-second loop) and what isn't."""

    def setUp(self):
        import tempfile, urllib.error, io
        from server.bot import load_relay
        d = tempfile.mkdtemp()
        json.dump({"owner": "42", "allowFrom": ["42"], "groups": {"-100": {"title": "T"}}}, open(os.path.join(d, "access.json"), "w"))
        self.R, _ = load_relay("menu1", "1:x", d)
        self.H = self.R.handler
        self.answers, self.calls = {}, []   # scope type -> HTTP code to answer (else ok)
        def call(method, **p):
            kind = json.loads(p["scope"])["type"]; self.calls.append(kind)
            code = self.answers.get(kind)
            if code: raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(json.dumps({"parameters": {"retry_after": 1}}).encode()))
            return {"ok": True}
        self.H.call = call; self.R.messenger.call = call
        self.H.COMMANDS_WAIT[0] = 0.0

    def test_all_taken_clears_pending(self):
        self.assertTrue(self.H.set_commands()); self.assertFalse(self.H.COMMANDS_PENDING[0])
        self.assertEqual(self.calls, ["all_private_chats", "all_group_chats", "chat_member"])

    def test_a_group_member_menu_turned_down_for_now_stays_pending(self):
        self.answers["chat_member"] = 502
        self.assertTrue(self.H.set_commands()); self.assertTrue(self.H.COMMANDS_PENDING[0])

    def test_one_refused_for_good_isnt_retried(self):
        self.answers["chat_member"] = 400   # a member who left: Telegram won't take it however often it's sent
        self.H.set_commands(); self.assertFalse(self.H.COMMANDS_PENDING[0])

    def test_during_a_429_wait_nothing_is_sent_and_a_full_update_stays_pending(self):
        self.answers["all_private_chats"] = 429
        self.assertFalse(self.H.set_commands()); self.answers.clear(); self.calls.clear()
        self.H.COMMANDS_PENDING[0] = False
        self.assertFalse(self.H.set_commands(private_only=True)); self.assertFalse(self.H.set_commands())
        self.assertEqual(self.calls, []); self.assertTrue(self.H.COMMANDS_PENDING[0])   # e.g. a group added meanwhile

    def test_a_429_in_the_group_sweep_stops_it(self):
        a = json.load(open(os.path.join(self.R.config.STATE, "access.json")))
        a["groups"] = {"-100": {}, "-200": {}, "-300": {}}; json.dump(a, open(os.path.join(self.R.config.STATE, "access.json"), "w"))
        self.answers["chat_member"] = 429
        self.assertTrue(self.H.set_commands())
        self.assertEqual(self.calls.count("chat_member"), 1)   # not one per group during Telegram's wait
        self.assertTrue(self.H.COMMANDS_PENDING[0])


class TestMenuRetryThread(unittest.TestCase):
    def test_the_loop_retries_the_menu_on_its_own_thread_one_at_a_time(self):
        from server.apps.telegram.bot import TelegramBot
        import threading
        gate, runs = threading.Event(), []
        t = TelegramBot.__new__(TelegramBot); t.username, t._menu_retry = "b", None
        t._retry_menu = lambda: (runs.append(1), gate.wait(5))
        t._housekeeping(); t._housekeeping()   # returns at once (the watchdog goes on), and no second one while it runs
        self.assertEqual(len(runs), 1); gate.set(); t._menu_retry.join(2)


class TestNoDefaults(unittest.TestCase):
    """No agent and no messaging app is the default: each sign-in and bot records its own."""
    def test_a_bot_is_in_the_app_that_names_it(self):
        from server.account.oauth import bot_app
        self.assertEqual(bot_app("123"), "telegram"); self.assertEqual(bot_app("wa779"), "whatsapp")
        for b in ("x1", "wa", "waX", "", None): self.assertIsNone(bot_app(b), b)

    def test_each_bot_kind_names_its_app(self):
        from server.bot import Bot
        from server.apps.telegram.bot import TelegramBot
        from server.apps.whatsapp.bot import WhatsAppBot
        self.assertIsNone(Bot.APP)   # the shared base is no app's
        self.assertEqual((TelegramBot.APP, WhatsAppBot.APP), ("telegram", "whatsapp"))

    def test_an_unknown_app_is_no_agent(self):
        from server.account import bots
        self.assertIsNone(bots.agent_of_grant({"platform": "somethingelse"}))
        self.assertEqual(bots.agent_of_grant({"platform": "claude"}), "Claude")

    def test_analytics_names_each_app(self):
        from server import analytics
        self.assertEqual(analytics.person("42"), "tg:42"); self.assertEqual(analytics.person("user:7"), "wa:user:7")

    def test_an_app_we_cant_tell_asks_which_ai(self):
        import tempfile
        from server.account.oauth import OAuth
        A = OAuth(tempfile.mkdtemp(), "https://cloud.test", lambda: {}, lambda *a: None); A.manager_username = "bot1000"
        code, reg = A.register(json.dumps({"redirect_uris": ["https://example.org/cb"]}).encode())
        cid = reg["client_id"]
        self.assertIsNone(A._platform_of(cid))
        q = urllib.parse.urlencode({"client_id": cid, "redirect_uri": "https://example.org/cb", "response_type": "code",
                                    "code_challenge_method": "S256", "code_challenge": "x" * 43, "state": "s"})
        os.environ["CLOUD_LAYERS"] = "all"
        try:
            code, kind, page = A.authorize(q); page = page.decode() if isinstance(page, bytes) else page
            self.assertIn("Which AI are you connecting?", page); self.assertIn("agent=chatgpt", page)
            code, kind, page = A.authorize(q + "&agent=chatgpt")
            self.assertEqual(next(v for v in A.logins.values() if v["client_id"] == cid)["agent"], "ChatGPT")
        finally:
            os.environ.pop("CLOUD_LAYERS", None)

    def test_the_relay_names_its_app_and_agent(self):
        import subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RELAY_", "TELEGRAM_"))}
        bot = f"import sys; sys.path.insert(0, {ROOT!r}); from server.relay import Relay; R = Relay.from_env(); "
        d = __import__("tempfile").mkdtemp()
        r = subprocess.run([sys.executable, "-I", "-c", bot], cwd=ROOT, env=dict(env, RELAY_STATE_DIR=d), capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0); self.assertIn("RELAY_MESSENGER isn't set", r.stderr)
        r = subprocess.run([sys.executable, "-I", "-c", bot + "print(R.config.MESSENGER_NAME)"], cwd=ROOT,
                           env=dict(env, RELAY_MESSENGER="whatsapp", RELAY_STATE_DIR=d), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "WhatsApp", r.stderr)
        r = subprocess.run([sys.executable, "-I", "-c", bot + "print(R.identity.platform(), R.identity.own_name())"], cwd=ROOT,
                           env=dict(env, RELAY_MESSENGER="telegram", RELAY_STATE_DIR=d),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "None Switchboard", r.stderr)   # no agent yet: not "Claude"

    def test_old_records_get_their_agent_and_app_once(self):
        import tempfile
        from server.account.oauth import OAuth
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "oauth.json"), "w") as f:
            json.dump({"clients": {}, "creators": {}, "tokens": {"h": {"kind": "access", "user": "5", "grant": "g1", "exp": 9e9}},
                       "grants": {"g1": {"user": "5", "bots": ["123"]}, "g2": {"user": "user:9", "platform": "chatgpt", "bots": ["wa77"]}}}, f)
        OAuth(d, "https://cloud.test", lambda: {}, lambda *a: None)   # loading the records migrates them
        stored = json.load(open(os.path.join(d, "oauth.json")))
        self.assertEqual(stored["tokens"]["h"]["platform"], "claude")
        self.assertEqual((stored["grants"]["g1"]["platform"], stored["grants"]["g1"]["app"]), ("claude", "telegram"))
        self.assertEqual((stored["grants"]["g2"]["platform"], stored["grants"]["g2"]["app"]), ("chatgpt", "whatsapp"))


def test_cloud_bots_user():
    import test_cloud_bots
    return test_cloud_bots.U


if __name__ == "__main__":
    if sys.argv[1:] == ["--update"]:
        with open(os.path.join(SNAPSHOTS, "layered.json"), "w", encoding="utf-8") as f:
            json.dump(layered_hashes(), f, indent=1, sort_keys=True); f.write("\n")
        sys.exit(0)
    unittest.main()
