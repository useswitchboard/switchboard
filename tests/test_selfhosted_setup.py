"""The setup command (python3 -m server setup, server/selfhosted/setup.py) and the setup pages of a self-hosted server: what
setup asks, writes and says, that the server starts from what it wrote, and that each agent's page is right for a server with a
key. A token that Telegram refuses stops setup and the start; a Telegram that can't be reached doesn't stop the server."""
import base64, contextlib, io, json, os, re, subprocess, sys, tempfile, unittest, urllib.parse
from unittest import mock

import setups
from inside import http
from outside import PUBLIC, ROOT, Server, World, said, talk, until
from setups import BOT, CLAIM, KEY, OWNER, RotatingH, RotatingTG

sys.path.insert(0, ROOT)
from server.selfhosted import folder, setup  # noqa: E402

TOKEN, NEW_TOKEN, OTHER_BOT = f"{BOT}:made-up-token", f"{BOT}:made-up-newer-token", "3002:made-up-other-token"
AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "muse")
ADDRESS = "https://own.test"


def refuse_others(tg, token):
    """Telegram takes only this token for the token's bot."""
    tg.RequestHandlerClass, tg.seen, tg.current = RotatingH, [], {token.split(":")[0]: token}


def command(home, *args, api="http://127.0.0.1:9", **more):
    """python3 -m server …, with no terminal and nothing typed -> (how it ended, what it said)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SWITCHBOARD_", "CLOUD_", "PORT", "TELEGRAM_"))}
    env.update(SWITCHBOARD_HOME=home, TELEGRAM_API_BASE=api, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-W", "ignore", "-m", "server", *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=60, start_new_session=True, **more)
    return p.returncode, p.stdout


class Setup(unittest.TestCase):
    """setup, with the answers a test gives it."""
    def setUp(self):
        self.tg, self.home = RotatingTG(), os.path.join(tempfile.mkdtemp(), "own")
        env = mock.patch.dict(os.environ, SWITCHBOARD_HOME=self.home, TELEGRAM_API_BASE=f"http://127.0.0.1:{self.tg.server_address[1]}"); env.start(); self.addCleanup(env.stop)
        os.environ.pop("PORT", None)
        self.addCleanup(self.tg.server_close); self.addCleanup(self.tg.shutdown)

    def run_setup(self, *typed, argv=()):
        """Returns everything it said and asked. Nothing it asked is left unanswered, and no answer is left."""
        out, answers = [], iter(typed)
        def ask(question): out.append(question); return next(answers)
        def secret(question): self.hidden += 1; return ask(question)
        self.hidden = 0
        setup.main(list(argv), ask, secret, out.append)
        self.assertEqual(list(answers), []); text = "\n".join(out)
        for x in (TOKEN, NEW_TOKEN, OTHER_BOT): self.assertNotIn(x.split(":")[1], text)
        return text

    def config(self):
        with open(os.path.join(self.home, "config.json")) as f: return json.load(f)


class TestSetup(Setup):
    def test_what_it_writes(self):
        text = self.run_setup(f" {TOKEN}\n", "1", ""); got = self.config()
        self.assertEqual({k: got[k] for k in ("agent", "token", "address")}, {"agent": "claude", "token": TOKEN, "address": ""}); self.assertEqual(folder.read(), got)
        self.assertEqual([os.stat(p).st_mode & 0o777 for p in (self.home, os.path.join(self.home, "config.json"))], [0o700, 0o600])
        self.assertEqual(os.listdir(self.home), ["config.json"]); self.assertEqual(self.hidden, 1)   # the token isn't shown as it's typed
        for part in (f"That's @bot{BOT}.", f"https://t.me/bot{BOT}?start=claim_{got['claim']}\n", f"switchboard http://localhost:8765/mcp/{got['key']}\n", "Set up http://localhost:8765/setup.md"): self.assertIn(part, text)
        self.assertLess(text.index("claim_"), text.index("     python3 -m server")); self.assertEqual(text.count(got["key"]), 1); self.assertNotIn("skip this", text)
        self.assertTrue(text.endswith("what you send before doesn't reach your agent."))
        os.remove(os.path.join(self.home, "config.json")); self.run_setup(TOKEN, "1", ""); self.assertFalse({got["key"], got["claim"]} & set(self.config().values()))   # made anew each time

    def test_the_last_step_of_each_agent(self):
        words = {"claude": ("claude.ai/settings/connectors", "session at https://claude.ai/code:"), "duet": ("claude.ai/settings/connectors", "to Claude Duet:"), "chatgpt": ("No authentication", "in a Work chat:"),
                 "codex": ("No authentication", "in a Codex thread:"), "dot": ("No authentication", "to Dots:"), "grokbot": ("Run on: Grok Bot's computer", "to Grok Bot:"),
                 "grokbuild": ("https://grok.com/dashboard/plugins?mcp=add", "with Cloud selected:"), "muse": ("never into the chat", "to Muse:")}
        for n, agent in enumerate(AGENTS, 1):
            with self.subTest(agent):
                with contextlib.suppress(FileNotFoundError): os.remove(os.path.join(self.home, "config.json"))
                text = self.run_setup(TOKEN, str(n), ADDRESS + "/"); got = self.config(); self.assertEqual((got["agent"], got["address"]), (agent, ADDRESS))
                for part in (*words[agent], f"Set up {ADDRESS}/setup.md", got["key"] if agent == "muse" else f"{ADDRESS}/mcp/{got['key']}\n"): self.assertIn(part, text)
                self.assertEqual(text.count(got["key"]), 1); self.assertEqual("/mcp/" in text, agent != "muse")

    def test_grok_build_on_this_computer(self):
        """Without a public address, the app there gets the connector by a link that holds its address, for its chats on this computer."""
        for system, opens in (("darwin", "open"), ("linux", "xdg-open")):
            with self.subTest(system), mock.patch.object(sys, "platform", system):
                text = self.run_setup(TOKEN, "7", ""); got = self.config(); self.assertEqual((got["agent"], got["address"]), ("grokbuild", ""))
                link = urllib.parse.parse_qs(re.search(rf'\n     {opens} "cursor://\S+/mcp/install\?(\S+)"\n', text).group(1))
                self.assertEqual(json.loads(base64.b64decode(link["config"][0])), {"url": f"http://localhost:8765/mcp/{got['key']}"}); self.assertNotIn("grok.com", text)
                self.assertIn("Set up http://localhost:8765/setup.md", text); os.remove(os.path.join(self.home, "config.json"))

    def test_answers_it_cannot_use(self):
        """It says so, and asks again. Only Claude Code and Grok Build can do without a public address."""
        self.tg.current[BOT] = TOKEN
        text = self.run_setup("", "not a token", NEW_TOKEN, TOKEN, "", "0", "9", "Muse", "8", "", "-", "http://own.test", ADDRESS + "/mcp", "own.test", ADDRESS)
        self.assertEqual(text.count("Telegram doesn't accept that token. Copy it again from @BotFather."), 3); self.assertEqual(text.count("It starts with https://"), 5)
        self.assertIn("Muse needs one.", text); self.assertEqual((self.config()["agent"], self.config()["token"]), ("muse", TOKEN))
        self.assertEqual({tok for tok, _, _ in self.tg.seen}, {TOKEN})   # and what isn't a token was sent nowhere

    def test_again(self):
        """Enter keeps an answer. The key changes with the agent's app, the claim code with the bot."""
        self.run_setup(TOKEN, "1", ADDRESS); first = self.config()
        text = self.run_setup("", "", ""); self.assertEqual(self.config(), first); self.assertNotIn("new key", text)
        for part in (f"Enter keeps @bot{BOT}", "Enter keeps Claude Code", f"Enter keeps {ADDRESS}", "skip this if it's yours already", first["key"]): self.assertIn(part, text)
        self.run_setup(NEW_TOKEN, "2", ""); self.assertEqual(self.config(), dict(first, token=NEW_TOKEN, agent="duet"))   # a new token of the same bot, and an agent of the same app
        self.run_setup("", "1", "-"); self.assertEqual(self.config(), dict(first, token=NEW_TOKEN, address=""))
        text = self.run_setup("", "3", ADDRESS); got = self.config(); self.assertNotEqual(got["key"], first["key"]); self.assertIn("The server has a new key", text); self.assertEqual(got, dict(first, token=NEW_TOKEN, agent="chatgpt", key=got["key"]))
        text = self.run_setup(OTHER_BOT, "", ""); new = self.config(); self.assertNotEqual(new["claim"], first["claim"]); self.assertEqual(new, dict(got, token=OTHER_BOT, claim=new["claim"]))
        self.assertIn("https://t.me/bot3002?start=claim_" + new["claim"], text); self.assertNotIn("skip this", text)

    def test_a_token_replaced_since(self):
        self.run_setup(TOKEN, "1", ""); self.tg.current[BOT] = NEW_TOKEN
        text = self.run_setup("", NEW_TOKEN, "", ""); self.assertIn("doesn't accept the token you gave before", text); self.assertEqual(self.config()["token"], NEW_TOKEN)

    def test_a_folder_with_a_mistake_in_it(self):
        """The rest of it is kept."""
        had = setups.own_folder(self.home, token=TOKEN, address="http://own.test"); self.run_setup("", "", ""); self.assertEqual(self.config(), dict(had, address=""))
        had = setups.own_folder(self.home, token=TOKEN, agent=5, mode=0o644); self.run_setup("", "1", ""); self.assertEqual(self.config(), dict(had, agent="claude"))
        self.assertEqual(os.stat(os.path.join(self.home, "config.json")).st_mode & 0o777, 0o600)
        for text in ("", "[]", "{", "\xff"):
            with open(os.path.join(self.home, "config.json"), "w", encoding="latin-1") as f: f.write(text)
            self.run_setup(TOKEN, "1", ""); self.assertNotIn(KEY, folder.read()["key"])

    def test_it_changes_nothing_when_it_is_stopped_or_telegram_is_away(self):
        had = setups.own_folder(self.home, token=TOKEN)
        for stop in (KeyboardInterrupt, EOFError):
            with self.assertRaisesRegex(folder.Unusable, "Nothing was changed"): setup.main([], mock.Mock(side_effect=stop), lambda q: OTHER_BOT, lambda t: None)
        with mock.patch.dict(os.environ, TELEGRAM_API_BASE="http://127.0.0.1:9"), self.assertRaisesRegex(folder.Unusable, "^Telegram can't be reached") as e: self.run_setup()
        self.assertNotIn(TOKEN, str(e.exception)); self.tg.refuse = ("getMe",)   # an answer that isn't about the token
        with self.assertRaisesRegex(folder.Unusable, "^Telegram can't be reached"): self.run_setup()
        self.assertEqual(self.config(), had)

    def test_a_new_key(self):
        had = setups.own_folder(self.home, "muse", token=TOKEN); text = self.run_setup(argv=["--new-key"]); got = self.config()
        self.assertNotEqual(got["key"], KEY); self.assertEqual(got, dict(had, key=got["key"])); self.assertIn(got["key"], text); self.assertNotIn(KEY, text); self.assertEqual(self.tg.calls, [])
        with self.assertRaisesRegex(folder.Unusable, "^usage: "): self.run_setup(argv=["--newkey"])
        os.remove(os.path.join(self.home, "config.json"))
        with self.assertRaisesRegex(folder.Unusable, "isn't set up"): self.run_setup(argv=["--new-key"])

    def test_the_command(self):
        self.assertEqual(command(self.home, "setup", "--more"), (1, "usage: python3 -m server setup [--new-key]\n"))
        code, text = command(self.home, "setup"); self.assertEqual(code, 1); self.assertIn("This sets up a Switchboard server", text); self.assertIn("\nStopped. Nothing was changed.\n", text); self.assertNotIn("Traceback", text)
        self.assertFalse(os.path.exists(self.home))


class TestFromSetupToAnAnswer(Setup):
    def start(self, w):
        """python3 -m server, on the folder as setup left it."""
        if w.up: w.servers.remove(w.up); w.up.stop()
        w.up = Server(w, ROOT, None, {}, w.home); w.servers.append(w.up); own = self.config()
        self.addCleanup(lambda log=w.up.log: [self.assertNotIn(own[x], "".join(log)) for x in ("key", "token", "claim")])
        return {"platform": own["agent"], "access": own["key"], "user": OWNER, "bot": BOT, "claim": own["claim"]}

    def test_two_commands_and_a_link(self):
        with World() as w:
            self.home = w.home; os.environ.update(SWITCHBOARD_HOME=w.home, TELEGRAM_API_BASE=f"http://127.0.0.1:{w.tg.server_address[1]}")
            link = re.search(r"\?start=(\S+)", self.run_setup(TOKEN, "1", ADDRESS)).group(1)
            w.tg.push(BOT, *({"update_id": n, "message": {"message_id": n, "date": 1, "text": text, "chat": {"id": who, "type": "private"}, "from": {"id": who, "first_name": "Ann"}}}
                             for n, who, text in ((1, 99, "hi"), (2, 99, "/start claim_" + CLAIM), (3, OWNER, "/start " + link), (4, 98, "/start " + link), (5, 97, "hi"))))   # before the first start
            w.n = 10; me = self.start(w); until(lambda: w.told(BOT, OWNER), "the bot to answer its owner")
            self.assertEqual(w.told(BOT, OWNER), ["⏳ Almost there: now connect Claude Code to me, as the last step in your terminal says. I'll message you here when I'm ready."])
            said(w.call(me, "router_setup", session_id="madeup1"), "RUNNING "); w.call(me, "next_events", mcp_tool_timeout="2400000", wait_s=1); until(lambda: any("I'm ready" in x for x in w.told(BOT, OWNER)), "the bot to say it's ready"); talk(w, "claude", me, "remember 7", "noted")
            self.assertEqual((w.told(BOT, 99), w.told(BOT, 98)), ([], w.told(BOT, 97)))   # nothing for a stranger before the owner. After that, the link is a message like any other

            old = me["access"]; self.run_setup(argv=["--new-key"]); self.assertEqual(http(f"{w.up.base}/mcp/{old}", {})[0], 202)   # until the server starts again
            me = self.start(w); self.assertEqual(http(f"{w.up.base}/mcp/{old}", {})[0], 404)
            said(w.call(me, "router_setup", session_id="madeup1"), "ALREADY_RUNNING "); talk(w, "claude", me, "what number?", "7")   # the owner, the chats and the session stay


class TestATokenTelegramRefuses(unittest.TestCase):
    def test_the_server_says_so_and_stops(self):
        with World() as w:
            refuse_others(w.tg, NEW_TOKEN); setups.own_folder(w.home, token=TOKEN)
            self.assertEqual(command(w.home, "0", api=f"http://127.0.0.1:{w.tg.server_address[1]}"),
                             (1, "Telegram doesn't accept the bot's token: it was replaced, or the bot was deleted. Run: python3 -m server setup\n"))


class TestTelegramAway(setups.OwnBot, unittest.TestCase):
    def test_the_server_goes_on_trying(self):
        self.app.stop_bot(BOT); os.environ["TELEGRAM_API_BASE"] = "http://127.0.0.1:9"
        with contextlib.redirect_stderr(io.StringIO()) as log: self.app.accounts.start_bots()
        self.assertIn("trying again until it starts", log.getvalue()); self.assertIn(BOT, self.app.BOTS)


class TestTheSetupPages(unittest.TestCase):
    def test_each_agent_has_its_own(self):
        """It names this server and nothing that only the hosted one has, and it doesn't hold the key."""
        only = {"claude": "Claude Code on a computer", "duet": "Claude Duet", "chatgpt": "ChatGPT in a Work chat", "codex": "ChatGPT in a Codex thread", "dot": "Dots", "grokbot": "Grok Bot", "grokbuild": "Grok Build", "muse": "Muse"}
        with World() as w:
            for agent in AGENTS:
                with self.subTest(agent):
                    w.start_own(agent); page, muse = (http(f"{w.up.base}/{p}")[2].decode() for p in ("setup.md", "setup-muse.md"))
                    for text in (page, muse):
                        self.assertIn(PUBLIC, text); self.assertNotRegex(text, r"(?i)sign.?in|signed|log(ging)? in|manager bot|mybots|useswitchboard|oauth|/authorize|/token|whatsapp|\{\{|<!--")
                        for x in (KEY, CLAIM, f"token-of-{BOT}"): self.assertNotIn(x, text)
                    self.assertIn(f"`{PUBLIC}/mcp/<key>`", page); self.assertIn(f"is set up for {folder.NAMES[agent]}.", page)
                    self.assertEqual({a for a in AGENTS if f"- **{only[a]}**" in page.split("## 2.")[0]}, {agent})
                    self.assertRegex(page.split("## 2.")[1].split("## Rules")[0], r"\n- \*\*" + {"codex": "ChatGPT", "dot": "ChatGPT", "chatgpt": "ChatGPT", "claude": "Claude"}.get(agent, only[agent]))
                    self.assertIn('auth_scheme "api_key", placement "bearer_header"', muse)


if __name__ == "__main__": unittest.main()
