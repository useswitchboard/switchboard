"""The connector's guides (server/connector/guides.py), split into layers: core, agent and messaging app.

A session reads the guides for its own agent, and each bot's app rules come with its router_setup result. Claude
Duet's guides are snapshots in tests/data/guides/, the rest hashes in layered.json: change them only on purpose, with
the guide. Built for one agent and one app, a guide leaves the others out."""
import json, os, sys, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests"))
import setups, signin  # noqa: E402
from inside import _mcp, _post, wait, wait_for  # noqa: E402
from server.config import HOSTED  # noqa: E402
from server.connector import guides as g  # noqa: E402

SNAPSHOTS = os.path.join(ROOT, "tests", "data", "guides")
GUIDES = {"duet": (g.DUET, g.DUET_PARTS), "waker": (g.WAKER, g.WAKER_PARTS)}   # Claude Duet's, with every app's lines
ALL_PARTS = {"answer": g.ANSWER_PARTS, "duet": g.DUET_PARTS, "waker": g.WAKER_PARTS, "bots": g.BOTS_PARTS}


def own_app(text):
    """A bots guide without its line about adding a bot in any app (meant to name them)."""
    return "\n".join(l for l in text.split("\n") if not l.startswith("- ADD "))


def hosted(text):   # the snapshots hold the hosted setup link; a test server puts its own in
    return text.replace(g.SETUP_LINK, HOSTED + "/setup.md")


class TestDuetGuides(unittest.TestCase):
    def test_each_guide_matches_its_snapshot(self):
        for name, (text, parts) in GUIDES.items():
            with open(os.path.join(SNAPSHOTS, name + ".txt"), encoding="utf-8") as f: want = f.read()
            self.assertEqual(hosted(text), want, f"{name}: update tests/data/guides/{name}.txt if this change is meant")
            self.assertEqual(hosted(g.build(parts)), want, name)

    def test_tags_name_known_agents_and_apps(self):
        for name, parts in ALL_PARTS.items():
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
            self.assertNotIn("- CREATE", bots)
            self.assertIn("- LIVE_ELSEWHERE", bots)
            self.assertIn("- CHOOSE", bots)   # a WhatsApp sign-in with a linked Telegram account chooses there too

    def test_each_agent_reads_only_its_own_setup_and_loop(self):
        own = {"claude_code": ("Setup (Claude Code)", "Loop (Claude Code)", "- CHECK_TIMEOUT:", "- Your alarm (Claude Code)"),
               "duet": ("Claude Duet: router_setup's description has your setup",),
               "codex": ("Setup (ChatGPT", "Loop (Codex)"),
               "dot": ("Setup (ChatGPT", "Loop (Dots)")}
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
    """next_events' guide carries no messaging app's rules: each bot's router_setup result does (app_rules), and
    every ANSWER block starts with a one-line reminder (app_reminder)."""
    def test_next_events_guide_names_no_app(self):
        for agent in g.AGENTS + (None,):
            text = g.build(g.ANSWER_PARTS, agent, layered=True)
            self.assertNotIn("WhatsApp", text, agent); self.assertNotIn("Telegram", text, agent)
            self.assertNotIn(". - ", text, agent)   # a bullet left glued to the line before it
            self.assertIn("router_setup's APP", text, agent)

    def test_no_other_agents_ways(self):
        """An agent's own guides name no other agent's tools or ways. The one line that lists every agent, for the
        person ("how to connect another agent"), is meant for all."""
        others = {"claude_code": ("Dot", "Codex", "waker", "ChatGPT", "Claude Duet runs"),   # "Dot" also catches "Dots"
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
        self.assertIn("then tap 🔌 Disconnect. ", tg)   # every agent reads this line, and the button names the bot's own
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



def layered_hashes():
    """sha256 (first 16 hex) of every layered guide: next_events' per agent, the bots guide per agent and app, each
    app's rules and reminder, and the environment card. `python3 -I tests/test_guide_layers.py --update` rewrites
    tests/data/guides/layered.json after a deliberate change."""
    import hashlib
    h = lambda t: hashlib.sha256(hosted(t).encode()).hexdigest()[:16]
    agents = g.AGENTS + tuple(g.GROUPS) + (None,)   # the groups are what the tool list serves
    out = {f"next_events/{a}": h(g.build(g.ANSWER_PARTS, a, layered=True)) for a in agents}
    out.update({f"bots/{a}/{app}": h(g.build(g.BOTS_PARTS, a, app, layered=True)) for a in agents for app in g.APPS})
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


class TestLayeredConnector(setups.OneBot, unittest.TestCase):
    """The connector itself: tools/list per agent, router_setup's APP block and the ANSWER reminder."""
    def setUp(self):
        super().setUp(); signin.wait_for_taps(self.app, 2)
        self.tok = signin.sign_in(self.base, self.tg, 61, "5001")["access"]
        wait_for(lambda: "5001" in self.app.BOTS and self.app.BOTS["5001"].username)

    def tools(self, client=None):
        h = {"Authorization": f"Bearer {self.tok}", "Content-Type": "application/json"}
        if client: h["X-Anthropic-Client"] = client
        _, _, body = _post(f"{self.base}/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), h)
        text = body.decode()
        msg = json.loads(text) if text.startswith("{") else json.loads([l for l in text.splitlines() if l.startswith("data: ")][-1][6:])
        return {t["name"]: t for t in msg["result"]["tools"]}

    def test_claude_code_on_telegram(self):
        # a client lists the tools once and every session on the connector keeps that list, so it is the same for
        # Claude Code, Claude Duet and any other Claude client: both Claude ways, and no other agent's
        cc = self.tools("ClaudeCode")
        self.assertEqual(self.tools("PersonalAgent"), cc); self.assertEqual(self.tools(), cc)
        self.assertIn("wake_duet", cc); self.assertIn("Claude Duet only", cc["router_setup"]["description"])
        d = cc["next_events"]["description"]
        self.assertIn("Loop (Claude Code)", d); self.assertIn("Setup (Claude Code)", d)
        for other in ("Loop (Dots)", "Loop (Codex)", "Setup (ChatGPT", "WhatsApp"): self.assertNotIn(other, d)
        self.assertNotIn("WhatsApp", own_app(cc["bots"]["description"])); self.assertIn("- CHOOSE", cc["bots"]["description"])

        out = self.call(self.tok, "router_setup", session_id="session_A")
        self.assertTrue(out.startswith("RUNNING @bot5001\nTITLE "), out)
        self.assertIn("\nAPP telegram: this bot is in Telegram.", out); self.assertIn("/mybots", out)
        self.assertIn("APP telegram: ", self.call(self.tok, "router_setup", session_id="session_A"))   # ALREADY_RUNNING

        bot = self.app.BOTS["5001"]
        with open(bot.W.INBOX, "a") as f: f.write(json.dumps({"chat_id": 61, "from": "Ann", "text": "hi", "message_id": 5,
                                                                   "chat_type": "private", "user_id": 61}) + "\n")   # a DM arrives
        out = self.call(self.tok, "next_events", wait_s=3, mcp_tool_timeout="600000")
        self.assertTrue(out.startswith(g.app_reminder("telegram") + "\nANSWER"), out[:300])

    def test_short_setup_page(self):
        import urllib.request
        short = urllib.request.urlopen(f"{self.base}/setup.md").read().decode()
        self.assertNotIn("{{", short); self.assertIn("`https://cloud.test/mcp`", short); self.assertIn("(https://cloud.test/claude)", short)
        head = short
        self.assertLess(len(head.splitlines()), 45)
        self.assertNotIn("MCP_TOOL_TIMEOUT", head)   # the environment card is in router_setup's result now
        for sid in ('"session_id": "duet", "agent": "duet"', '"dot"', "get_session"): self.assertIn(sid, head)
        self.assertNotIn("SB cloud", short)   # Muse's steps are a page of their own: /setup-muse.md
        self.assertNotIn("<!--", short)   # the files' notes for editors are never served

    def test_setup_page_from_agent_files(self):
        from server.connector import setup_page
        page = setup_page.page()
        for agent in setup_page.AGENTS:   # every agent has its file, and its bullet is on the page, in order
            got = setup_page.parts(agent)
            self.assertIn("AGENTS", got, agent); self.assertIn(got["AGENTS"], page)
        order = [page.index(setup_page.parts(a)["AGENTS"]) for a in setup_page.AGENTS]
        self.assertEqual(order, sorted(order))
        hosts = [a for a in setup_page.AGENTS if "CONNECTORS" in setup_page.parts(a)]
        self.assertEqual(hosts, ["claude", "duet", "chatgpt", "grokbot", "grokbuild"])   # the agents with their own connector line
        self.assertNotIn("{{AGENTS}}", page); self.assertNotIn("{{CONNECTORS}}", page); self.assertNotIn("{{PAGES}}", page)
        self.assertNotIn("Muse:", page.split("## Rules", 1)[1])   # Muse's steps are /setup-muse.md, not this page

    def test_environment_card_moves_to_router_setup(self):
        out = self.call(self.tok, "router_setup", session_id="session_A")
        self.assertIn("\nENVIRONMENT once in this chat", out); self.assertIn('"MCP_TOOL_TIMEOUT": "2400000"', out)
        self.assertNotIn("ENVIRONMENT", self.call(self.tok, "router_setup", session_id="session_A"))   # once
        duet = self.call(self.tok, "router_setup", session_id="duet", agent="duet")
        self.assertNotIn("ENVIRONMENT", duet)

    def test_instructions_per_platform(self):
        app = self.app
        self.assertNotIn("If you are ChatGPT", app.instructions("claude"))
        on = app.instructions("chatgpt")
        self.assertIn("If you are ChatGPT", on); self.assertNotIn("Claude Duet", on); self.assertNotIn("WAKER", on)


class TestLayeredWhatsApp(setups.WhatsApp, unittest.TestCase):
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
    def test_each_bot_kind_names_its_app(self):
        from server.bot import Bot
        from server.apps.telegram.bot import TelegramBot
        from server.apps.whatsapp.bot import WhatsAppBot
        self.assertIsNone(Bot.APP)   # the shared base is no app's
        self.assertEqual((TelegramBot.APP, WhatsAppBot.APP), ("telegram", "whatsapp"))

    def test_analytics_names_each_app(self):
        from server.hosted import analytics
        self.assertEqual(analytics.person("42"), "tg:42"); self.assertEqual(analytics.person("user:7"), "wa:user:7")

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

if __name__ == "__main__":
    if sys.argv[1:] == ["--update"]:
        with open(os.path.join(SNAPSHOTS, "layered.json"), "w", encoding="utf-8") as f:
            json.dump(layered_hashes(), f, indent=1, sort_keys=True); f.write("\n")
        sys.exit(0)
    unittest.main()
