"""The parts that used to be prompt instructions and are now code: the reply formatter, the prompt templates,
what next_events hands the bot's session, the state files, wait.py, the doctor, and the docs' tables against the code.
Never uses a real token.
"""
import ast, glob, json, os, re, shutil, subprocess, sys, tempfile, unittest

from fake_telegram import ROOT, FakeTelegram, clean_env, reply_text

sys.path.insert(0, ROOT)
from server.apps import format as fmt
from server.connector import prompts
from server.storage import state  # noqa: E402
from server.relay import Relay  # noqa: E402

WAIT = os.path.join(ROOT, "tests", "harness", "wait.py")
# the relay's modules: a bot's messaging, routing and state (not the service around it), and the agents' run files
RELAY_FILES = [os.path.join(ROOT, "server", p) for p in (
    "relay.py", "config.py", "apps/access.py", "apps/events.py", "apps/replies.py", "apps/format.py", "apps/identity.py",
    "apps/share.py", "apps/telegram/api.py", "apps/telegram/handler.py", "apps/whatsapp/api.py", "apps/whatsapp/handler.py",
    "apps/whatsapp/format.py", "agents/avatar.py", "connector/tools.py", "connector/router.py", "connector/history.py",
    "connector/prompts.py", "storage/state.py", "agents/claude/wait.py", "agents/grokbot/sink.py", "agents/muse/sink.py",
    "agents/muse/spool.py", "agents/muse/cli.py")]
# scripts in a user's own clone from before Switchboard was hosted only: the Muse setup stops that old poller
LEGACY_PATHS = {"platforms/muse/run/stop.sh"}
OWNER, GROUP = 111, -1009


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


def ev(**kw):
    """(raw line, event) the way wait.py hands inbox lines to the planner."""
    return json.dumps(kw), kw


class TempState(unittest.TestCase):
    """A private state dir for in-process tests: a bot of its own (server/relay.py), whose parts the tests use."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.R = Relay(self.dir, "telegram", "1:test")
        self.addCleanup(shutil.rmtree, self.dir, True)
        json.dump({"owner": str(OWNER), "allowFrom": [str(OWNER)]}, open(os.path.join(self.dir, "access.json"), "w"))


# ---------------------------------------------------------------- the reply formatter

class TestFormat(unittest.TestCase):
    def test_literal_newlines_become_real_ones_outside_code(self):
        self.assertEqual(fmt.normalize("**Hi**\\n\\nBody"), "**Hi**\n\nBody")
        self.assertEqual(fmt.normalize("run `a\\nb` now"), "run `a\\nb` now")
        self.assertEqual(fmt.normalize("```\nprint('a\\nb')\n```"), "```\nprint('a\\nb')\n```")

    def test_bullet_joined_items_become_a_list(self):
        self.assertEqual(fmt.normalize("**What's new**\nShipped login • fixed search • added exports"),
                         "**What's new**\n\n- Shipped login\n- fixed search\n- added exports")
        self.assertEqual(fmt.normalize("Today: a • b • c"), "Today:\n\n- a\n- b\n- c")
        self.assertEqual(fmt.normalize("• one\n• two"), "- one\n- two")

    def test_code_tables_and_buttons_are_left_alone(self):
        for text in ("| a • b | c |\n|---|---|", "BUTTONS: Yes • No | Later", "```\nx • y • z\n```", "use `a • b`"):
            self.assertEqual(fmt.normalize(text), text)

    def test_correct_text_is_unchanged(self):
        text = "**Title**\n\n- one\n- two\n\nDone."
        self.assertEqual(fmt.normalize(text), text)

    def test_plain_mode_keeps_markdown_markers(self):
        self.assertEqual(fmt.normalize("a\\nb", markdown=False), "a\nb")

    def test_single_newlines_become_hard_breaks(self):
        self.assertEqual(fmt.hard_breaks("line one\nline two\nline three"), "line one  \nline two  \nline three")
        self.assertEqual(fmt.hard_breaks("**Poem**\nRoses are red\n\nThe end"), "**Poem**  \nRoses are red\n\nThe end")
        self.assertEqual(fmt.hard_breaks("already  \nbroken\\\nhere"), "already  \nbroken\\\nhere")
        self.assertEqual(fmt.hard_breaks("trailing \nspace"), "trailing  \nspace")

    def test_prices_are_not_a_formula(self):
        """Telegram shows $…$ as a formula when the second $ comes right after another character: $300-$500 lost its signs."""
        for text, want in {
            "Range $300-$500 for it": r"Range \$300-\$500 for it",
            "High ($5,000) / Medium ($2,500)": r"High (\$5,000) / Medium (\$2,500)",
            "US$20 and C$18": r"US\$20 and C\$18",
            "$729→$749": r"\$729→\$749",
            "**$140(new)**, **$120(old)**": r"**\$140(new)**, **\$120(old)**",
            "From $5 (was $9$) odd": r"From \$5 (was \$9$) odd",
            "costs 5$, was 9$": "costs 5$, was 9$",
            "| A | ~$11 | ~$12 |": r"| A | ~\$11 | ~\$12 |",
            "$.50-$.75": r"\$.50-\$.75",
        }.items(): self.assertEqual(fmt.prices(text), want)

    def test_prices_leave_formulas_code_and_links_alone(self):
        for text in (r"Real math $x^2 + y^2$ here", r"$2x + 3 = 7$ and $5^2$", r"$\frac{1}{2}$ of $n$", "$$300-500$$", "$$\n5 + 5\n$$",
                     "`$48,580 ~ $48,860`", "```sh\necho $1-$2\n```", r"already \$300-\$500", "no money here", "",
                     "[shop](https://a.example/?min=$5-$9)", "https://a.example/?min=$5-$9"):
            self.assertEqual(fmt.prices(text), text)

    def test_hard_breaks_leave_other_blocks_alone(self):
        for text in ("one line", "", "a\n\nb", "```\nx = 1\ny = 2\n```", "~~~\nx\ny\n~~~", "- a\n- b\n* c\n1. d\n2) e",
                     "# Title\nbody", "Title\n=====", "Title\n---", "> quote\n> more", "| a | b |\n|---|---|\n| 1 | 2 |",
                     "a | b\n--- | :---:\n1 | 2", "<details>\n<summary>x</summary>\n</details>", "***", "$$\nE = mc^2\n$$",
                     "text[^1]\n[^1]: note"):
            self.assertEqual(fmt.hard_breaks(text), text, text)
        self.assertEqual(fmt.hard_breaks("Intro\n```\ncode\nmore\n```\nafter\nend"), "Intro\n```\ncode\nmore\n```\nafter  \nend")
        self.assertEqual(fmt.hard_breaks("Steps:\n- a\n- b"), "Steps:\n- a\n- b")


# ---------------------------------------------------------------- prompt templates

def all_templates():
    names = [os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "server", "connector", "templates", "*.md"))]
    for p in glob.glob(os.path.join(ROOT, "server", "agents", "*", "prompts", "*.md")):
        names.append(p.split(os.sep)[-3] + "/" + os.path.splitext(os.path.basename(p))[0])
    return sorted(names)


def code_block(md):
    m = re.search(r"\n```\n(.*?)\n```\n?\Z", md, re.S)
    return m.group(1) if m else None


class TestPrompts(unittest.TestCase):
    def test_every_template_renders(self):
        names = all_templates()
        self.assertGreater(len(names), 6)
        for name in names:
            with self.subTest(name):
                values = {v: f"<{v}>" for v in prompts.variables(name)}
                text = prompts.render(name, **values)
                self.assertNotIn("{{", text)
                self.assertTrue(text.strip())

    def test_one_prompt_serves_both_messengers(self):
        self.assertEqual(glob.glob(os.path.join(ROOT, "**", "*_whatsapp.md"), recursive=True), [])   # no per-messenger twins
        self.assertNotIn("MESSENGER", prompts.variables("grokbot/cloud_routine", "telegram"))
        self.assertIn("MESSENGER", prompts.variables("grokbot/cloud_routine"))   # no app named: the template needs it, no default
        for messenger, name in (("telegram", "Telegram"), ("whatsapp", "WhatsApp")):
            with self.subTest(messenger):
                for t in ("grokbot/cloud_routine", "grokbot/cloud_setup"):
                    first = prompts.render(t, messenger, **{v: f"<{v}>" for v in prompts.variables(t, messenger)}).splitlines()[0]
                    self.assertIn(name, first, t)   # the agent knows its messenger, for the format rules' WhatsApp line

    def test_missing_variables_are_an_error(self):
        with self.assertRaises(KeyError): prompts.render("grokbot/cloud_routine")

    def test_cli_prints_and_lists_variables(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "server", "connector", "prompts.py"), "grokbot/cloud_routine", "--vars"],
                           capture_output=True, text=True, timeout=20, env=dict(os.environ, RELAY_MESSENGER="telegram"))
        self.assertEqual(r.stdout.split(), ["BOT", "SETUP"])
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "server", "connector", "prompts.py"), "grokbot/cloud_routine", "BOT=@bot_s1", "SETUP=https://x.test/setup.md"],
                           capture_output=True, text=True, timeout=20, env=dict(os.environ, RELAY_MESSENGER="telegram"))
        self.assertIn("@bot_s1", r.stdout)

    def test_prompts_name_only_commands_and_tools_that_exist(self):
        """A prompt that runs a script names a file in the repo; one that calls a router tool names a real tool."""
        tools = set(re.findall(r'"name": "(\w+)"', read("server", "connector", "tools.py")))
        for name in all_templates():
            text = prompts.source(name)
            for path in re.findall(r"(?:/workspace/switchboard/|~/switchboard/|\s)((?:relay|platforms|cloud)/[\w/]+\.(?:py|sh))", text):
                if path in LEGACY_PATHS: continue
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)), f"{name}: {path}")
            for tool in re.findall(r"telegram-relay (?:tool )?(\w+)", text):
                if tool not in ("send", "MCP", "tools"): self.assertIn(tool, tools, f"{name}: {tool}")

    def test_no_prompt_or_doc_still_points_at_inline_templates(self):
        for path in glob.glob(os.path.join(ROOT, "**", "*.md"), recursive=True):
            text = open(path, encoding="utf-8").read()
            for stale in ("Routine prompt (template)", "Chat Bot prompt (template)", "Worker prompt (template)", "Router prompt (template", "run/wait.sh` running", "bash <dir>/platforms/claude/run/wait.sh"):
                self.assertNotIn(stale, text, path)


# ---------------------------------------------------------------- docs vs code

class TestDocsMatchCode(unittest.TestCase):
    NOT_ENV = set()

    def code_env_vars(self):
        found = set()
        for path in RELAY_FILES:
            found |= set(re.findall(r"\b((?:RELAY|TELEGRAM|WHATSAPP)_[A-Z0-9_]+)\b", open(path, encoding="utf-8").read()))
        return found - self.NOT_ENV

    def doc_env_vars(self):
        ref = read("server", "README.md")
        table = ref[ref.index("## Environment variables"):]
        table = table[:table.index("\n## ", 5)]
        return set(re.findall(r"`((?:RELAY|TELEGRAM|WHATSAPP)_[A-Z0-9_]+)`", "\n".join(l.split("|")[1] for l in table.splitlines() if l.startswith("| `"))))

    def test_every_env_var_in_the_code_is_documented(self):
        self.assertEqual(self.code_env_vars() - self.doc_env_vars(), set())

    def test_every_documented_env_var_exists(self):
        self.assertEqual(self.doc_env_vars() - self.code_env_vars(), set())

    def test_command_table_matches_the_menus(self):
        ref = read("docs", "messaging-apps", "telegram.md")
        table = ref[ref.index("## Commands"):ref.index("## Group photo and description")]
        documented = set(re.findall(r"`/(\w+)", table))
        menu = set(re.findall(r'"command": "(\w+)", "description"', read("server", "apps", "telegram", "handler.py")))
        self.assertGreater(len(menu), 8)
        self.assertEqual(menu - documented, set())
        handler = read("server", "apps", "telegram", "handler.py")
        for cmd in documented:
            self.assertRegex(handler, rf'["/]{cmd}\b', f"/{cmd} is documented but the handler doesn't know it")


class TestStateFiles(unittest.TestCase):
    """Every path the relay keeps in its state dir (the repo by default) is git-ignored and documented, so a new
    one never shows up as an uncommitted change (cloud sessions re-prompt the agent for those) or goes unmentioned."""
    PATTERNS = (   # group 1: the name; group 2: "/" when it's a folder
        r"\{(?:R\.config\.STATE|STATE|state_dir)\}/([\w.\-]+)(/?)",               # f"{R.config.STATE}/typing/{chat}"
        r"os\.path\.join\((?:R\.config\.STATE|STATE|D),\s*[\"']([\w.\-]+)()[\"']",  # os.path.join(R.config.STATE, "avatar.png")
        r"\"\$D\"?/([\w.\-]+)(/?)",                                            # shell: "$D/relay.log", "$D"/direct/*
    )

    def code_paths(self):
        """{name or dir/} for every state path written or read in the relay's modules (RELAY_FILES), found in the code."""
        found, sources = {}, []
        files = RELAY_FILES
        for p in files:
            src = open(p, encoding="utf-8").read()
            hits = [m.groups() for pat in self.PATTERNS for m in re.finditer(pat, src)]
            # wait.py: (os.path.join(D, n) for n in ("inbox.jsonl", "done", "sizecheck"))
            for m in re.finditer(r"os\.path\.join\((?:config\.)?(?:STATE|D), (\w+)\) for \1 in \(([^)]*)\)", src):
                hits += [(n, "") for n in re.findall(r"\"([^\"]+)\"", m.group(2))]
            if re.search(r'os\.path\.join\(R\.spool\.state_dir\(\), "muse"', src): hits.append(("muse", "/"))   # Muse's spool
            for name, slash in hits:
                found[name] = found.get(name, "") or slash
            sources.append(src)
        # a per-bot alias such as "TYP": f"{state_dir}/typing" is a folder when the code uses f"{R.config.TYP}/..." or
        # makedirs(R.config.TYP)
        for alias, name in (a for s in sources for a in re.findall(r"\"(\w+)\": f\"\{(?:R\.config\.STATE|state_dir)\}/([\w.\-]+)\"", s)):
            if any(re.search(rf"\{{R\.\w+\.{alias}\}}/|makedirs\(R\.\w+\.{alias}\b", s) for s in sources): found[name] = "/"
        # relay.state's helpers: path() / read_json() / write_json() / editing() take a name (a literal or one of
        # state's constants); path(os.path.join(NAME, ...)) is a folder of files
        def value(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str): return node.value
            name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)
            return getattr(state, name, None) if name else None
        for p in files:
            if not p.endswith(".py"): continue
            for node in ast.walk(ast.parse(open(p, encoding="utf-8").read())):
                if not isinstance(node, ast.Call) or not node.args: continue
                fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                if fn not in ("path", "read_json", "write_json", "editing"): continue
                arg = node.args[0]
                if fn == "path" and isinstance(arg, ast.Call) and getattr(arg.func, "attr", "") == "join" and arg.args:
                    if isinstance(value(arg.args[0]), str): found[value(arg.args[0])] = "/"
                elif isinstance(value(arg), str):
                    found.setdefault(value(arg), "")
        return {n + s for n, s in found.items()}

    def test_the_scan_finds_the_known_paths(self):
        paths = self.code_paths()
        for p in ("access.json", "routes.json", "router.json", "state.lock", "history/", "inbox.jsonl", "done",
                  "typing/", "quote/", "stopped/", "maybemsg/", "media/"):
            self.assertIn(p, paths)

    def test_every_state_path_is_git_ignored(self):
        if not shutil.which("git") or not os.path.exists(os.path.join(ROOT, ".git")):
            self.skipTest("git isn't available")
        paths = sorted(self.code_paths())
        probes = [p + "1" if p.endswith("/") else p for p in paths]   # a file inside each folder
        r = subprocess.run(["git", "-c", f"core.excludesFile={os.devnull}", "check-ignore", "--no-index", *probes],
                           cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        ignored = set(r.stdout.split())
        self.assertEqual([p for p, probe in zip(paths, probes) if probe not in ignored], [], "add these to .gitignore")

    def test_every_state_path_is_documented(self):
        ref = read("server", "README.md")
        line = next(l for l in ref.splitlines() if l.startswith("The runtime state lives in the repo folder"))
        documented = set(re.findall(r"`([\w.\-]+/?)`", line)) - {"RELAY_STATE_DIR"}
        code = {p for p in self.code_paths() if not p.endswith(".tmp")}   # temp files of atomic writes (*.tmp)
        self.assertEqual(sorted(code - documented), [], "add these to the state-file sentence in server/README.md")
        self.assertEqual(sorted(documented - code), [], "documented, but the code doesn't use them")


# ---------------------------------------------------------------- the bot's one session: what next_events hands it

class TestRouter(TempState):
    def setUp(self):
        super().setUp()
        self.R.router.setup("session_R")

    def test_not_set_up(self):
        os.remove(self.R.state.path("router.json"))
        with self.assertRaises(self.R.router.NotSetUp): self.R.router.answer([ev(chat_id=OWNER, text="hi")])

    def test_setup_records_the_session_and_points_known_chats_at_it(self):
        self.R.state.set_route("-1009", "session_old", "Team")
        self.R.router.setup("session_S")
        self.assertEqual(self.R.state.route("-1009"), {"id": "session_S", "name": "Team"})
        self.assertEqual(self.R.router.config_()["session_id"], "session_S"); self.assertFalse(self.R.router.duet())
        self.R.router.setup("duet", duet=True)
        self.assertTrue(self.R.router.duet())
        json.dump({"session_id": "duet", "solo": True}, open(self.R.state.path("router.json"), "w"))   # Duet, from before
        self.assertTrue(self.R.router.duet()); self.R.router.setup("session_S"); self.assertFalse(self.R.router.duet())

    def test_events_come_back_per_chat_with_their_history(self):
        out = self.R.router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="hi"), ev(chat_id=GROUP, group="Team", text="yo"),
                             ev(chat_id=OWNER, **{"from": "Ann"}, text="there")])
        self.assertTrue(out.startswith('ANSWER\nCHAT 111 "Ann" OWNER\n'), out)   # data only: the rules are in next_events' description
        self.assertIn('CHAT 111 "Ann" OWNER\nEVENT {"chat_id": 111, "from": "Ann", "text": "hi"}\nEVENT {"chat_id": 111, "from": "Ann", "text": "there"}', out)
        self.assertIn('CHAT -1009 "Team"\nEVENT', out)   # a group is not the owner's chat, even with the owner in it
        self.assertNotIn("\nHISTORY ", out)   # nothing earlier yet
        self.assertEqual(self.R.state.route("111"), {"id": "session_R", "name": "Ann"})   # so the session may answer it
        again = self.R.router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="again")])
        self.assertIn('HISTORY [{"from": "Ann", "text": "hi"}, {"from": "Ann", "text": "there"}]', again)

    def test_topics_have_their_own_key(self):
        out = self.R.router.answer([ev(chat_id=GROUP, thread_id=7, group="Team", topic="Ideas", text="x")])
        self.assertIn('CHAT -1009:7 "Team / Ideas"', out)

    def test_replies_join_the_history_and_new_starts_the_chat_over(self):
        self.R.router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="2+2?")])
        self.R.router.remember_reply("111", "4")
        out = self.R.router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="double it")])
        self.assertIn('HISTORY [{"from": "Ann", "text": "2+2?"}, {"from": "you", "text": "4"}]', out)
        out = self.R.router.answer([ev(chat_id=OWNER, command="new")])
        self.assertIn("NEW 111: the person started this chat over", out)
        self.assertNotIn("\nHISTORY ", self.R.router.answer([ev(chat_id=OWNER, text="hi")]))

    def test_an_unusual_line_break_in_a_message_keeps_the_history(self):
        for i, text in enumerate(("one", "two\u2028\u2029\x85more", "three")): self.R.history.remember("111", "Ann", text)
        self.assertEqual([m["text"] for m in self.R.history.recent("111")], ["one", "two\u2028\u2029\x85more", "three"])

    def test_a_history_that_an_older_version_broke_comes_back_without_that_message(self):
        self.R.history.remember("111", "Ann", "one"); p = self.R.history._path("111")
        with open(p, "a", encoding="utf-8") as f: f.write('{"t": 1, "from": "Ann", "text": "two\nmore"}\n')
        self.assertEqual([m["text"] for m in self.R.history.recent("111")], ["one"])
        self.R.history.remember("111", "Ann", "three"); self.assertEqual([m["text"] for m in self.R.history.recent("111")], ["one", "three"])

    def test_commands_and_group_events(self):
        sent = []
        out = self.R.router.answer([ev(chat_id=GROUP, command="status"), ev(chat_id=GROUP, command="stop")],
                            send_text=lambda k, t: sent.append((k, t)))
        self.assertEqual(sent, [("-1009", self.R.router.status_text())])
        self.assertIn("One Claude session answers every chat", sent[0][1]); self.assertIn("claude.ai/code/session_R", sent[0][1])
        self.assertIn("STOP -1009:", out)
        self.assertIsNone(self.R.router.answer([ev(group_added=GROUP, group="Team")]))   # nothing to answer yet
        self.assertEqual(self.R.state.route("-1009")["id"], "session_R")
        self.assertIsNone(self.R.router.answer([ev(group_removed=GROUP, group="Team")]))
        self.assertIsNone(self.R.state.route("-1009"))
        self.assertIsNone(self.R.router.answer([ev(owner_claimed=OWNER), ev(group_migrated="-1001009", old_chat_id=GROUP)]))

    def test_a_group_the_bot_is_added_to_and_one_it_leaves(self):
        """The session may write to a group nobody wrote in yet. What came from one that the bot left isn't handed over any more, nor kept."""
        self.assertIsNone(self.R.router.answer([ev(group_added=-1008, group="New")])); self.assertEqual(self.R.state.route("-1008"), {"id": "session_R", "name": "New"})
        self.R.router.answer([ev(chat_id=GROUP, group="Team", text="earlier")]); self.assertTrue(self.R.history.recent("-1009"))
        out = self.R.router.answer([ev(chat_id=GROUP, group="Team", text="yo"), ev(chat_id=OWNER, text="hi"), ev(group_removed=GROUP, group="Team")])
        self.assertIn("CHAT 111", out); self.assertNotIn("-1009", out); self.assertEqual(self.R.history.recent("-1009"), [])

    def test_group_tasks_go_to_the_group_itself(self):
        out = self.R.router.answer([ev(chat_id=GROUP, thread_id=3, group="Team", command="groupupdate", context=["Ann: hi"])])
        self.assertIn('CHAT -1009 "Team"', out)
        self.assertIn("GROUP PHOTO TASK -1009\ngroup: Team\nrecent chat:\n- Ann: hi", out)
        self.assertIn("GROUP DESCRIPTION TASK -1009", out)

    def test_smart_mode_messages_are_shown_but_not_remembered(self):
        out = self.R.router.answer([ev(chat_id=GROUP, group="Team", text="lunch?", maybe_for_you=True)])
        self.assertIn('"maybe_for_you": true', out)
        self.assertEqual(self.R.history.recent("-1009"), [])

    def test_only_chats_that_reached_the_bot_can_be_answered(self):
        with self.assertRaises(ValueError): self.R.router.check_target("-77")
        with self.assertRaises(ValueError): self.R.router.check_target("../x")
        self.R.router.answer([ev(chat_id=GROUP, group="Team", text="yo")])
        self.assertEqual(self.R.router.check_target("-1009:5"), "-1009:5")   # a topic of a group that wrote


# ---------------------------------------------------------------- state files

class TestSnapshotKeys(unittest.TestCase):
    def test_the_service_snapshot_key_stays_cloud(self):
        """Postgres holds the sign-ins and the bot list under the key "cloud" (each bot's under "bot:<id>"): renaming it
        would boot without them, so it stays "cloud" whatever the folders are called."""
        app = read("server", "app.py")
        keys = re.findall(r'(?:persist|saving)\.(?:save|save_now|restore)\((?:[^,()]+,\s*)?(f?"[^"]*")', app)
        self.assertIn('"cloud"', keys)
        self.assertEqual([k for k in keys if k != '"cloud"' and not k.startswith('f"bot:')], [])


class TestState(TempState):
    def test_routes_round_trip_and_legacy_values(self):
        json.dump({"111": "session_old", "-5": {"session_id": "s2", "title": "G"}}, open(self.R.state.path("routes.json"), "w"))
        self.assertEqual(self.R.state.routes(), {"111": {"id": "session_old", "name": ""}, "-5": {"id": "s2", "name": "G"}})
        self.R.state.set_route("-5:3", "s3", "G / t")
        self.assertEqual(self.R.state.keys_for("s2"), ["-5"]); self.assertEqual(sorted(self.R.state.drop_chat_routes("-5")), ["-5", "-5:3"])
        self.assertEqual(oct(os.stat(self.R.state.path("routes.json")).st_mode & 0o777), "0o600")

    def test_a_broken_file_is_never_overwritten(self):
        open(self.R.state.path("routes.json"), "w").write("{not json")
        with self.assertRaises(self.R.state.StateError): self.R.state.set_route("111", "s", "x")
        self.assertEqual(open(self.R.state.path("routes.json")).read(), "{not json")

    def test_bad_keys_and_urls_are_refused(self):
        for bad in ("abc", "1:2:3", ""):
            with self.assertRaises(ValueError): self.R.state.set_route(bad, "s", "x")

    def test_migrate_chat_moves_routes_once(self):
        self.R.state.set_route("-4001", "session_G", "Team"); self.R.state.set_route("-4001:3", "session_T", "Team / t")
        self.R.state.set_route("-1004001", "session_N", "Team"); self.R.state.set_route("111", "session_A", "Ann")
        rec = self.R.state.migrate_chat(-4001, -1004001)
        self.assertEqual(rec, {"to": "-1004001", "announced": False, "replaced": ["session_N"]})   # the old group's worker wins
        self.assertEqual(self.R.state.routes(), {"-1004001": {"id": "session_G", "name": "Team"}, "-1004001:3": {"id": "session_T", "name": "Team / t"},
                                          "111": {"id": "session_A", "name": "Ann"}})
        before = open(self.R.state.path("routes.json")).read()
        self.assertEqual(self.R.state.migrate_chat("-4001", "-1004001"), rec)   # the second service message: nothing changes
        self.assertEqual(open(self.R.state.path("routes.json")).read(), before)
        self.assertEqual((self.R.state.migrated_to("-4001"), self.R.state.migrated_from("-1004001")), ("-1004001", "-4001"))
        self.assertEqual((self.R.state.resolve("-4001"), self.R.state.resolve("-4001:3"), self.R.state.resolve("111")), ("-1004001", "-1004001:3", "111"))
        self.assertEqual(self.R.router.check_target("-4001"), "-1004001")
        self.R.state.mark_migration_announced("-4001"); self.assertTrue(json.load(open(self.R.state.path("migrated.json")))["-4001"]["announced"])
        self.R.state.forget_chat("-1004001")
        self.assertEqual((self.R.state.migrated_to("-4001"), self.R.state.resolve("-4001")), (None, "-4001"))


# ---------------------------------------------------------------- wait.py and the doctor (subprocesses)

class TestWait(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTelegram(); self.dir = tempfile.mkdtemp()
        json.dump({"owner": str(OWNER), "allowFrom": [str(OWNER)], "identity_set": True}, open(f"{self.dir}/access.json", "w"))
        self.env = clean_env(TELEGRAM_API_BASE=self.tg.base, TELEGRAM_BOT_USERNAME="testbot", RELAY_STATE_DIR=self.dir,
                             RELAY_WAIT_POLL_SECS="0.1")

    def tearDown(self):
        self.tg.shutdown(); shutil.rmtree(self.dir, ignore_errors=True)

    def wait(self, *args, **env):
        return subprocess.run([sys.executable, "-I", WAIT, *args], env=dict(self.env, **env), capture_output=True, text=True, timeout=30)

    def inbox(self, *events):
        with open(f"{self.dir}/inbox.jsonl", "a") as f:
            for e in events: f.write(json.dumps(e) + "\n")

    def test_prints_the_answer_block_and_advances(self):
        json.dump({"session_id": "session_R"}, open(f"{self.dir}/router.json", "w"))
        json.dump({"111": {"id": "session_R", "name": "Ann"}}, open(f"{self.dir}/routes.json", "w"))
        self.inbox({"chat_id": OWNER, "text": "hi"}, {"group_added": -5, "group": "X"})
        r = self.wait()
        self.assertTrue(r.stdout.startswith('ANSWER\nCHAT 111 "111" OWNER\nEVENT {"chat_id": 111, "text": "hi"}'), r.stdout + r.stderr)
        self.assertIn('EVENT {"chat_id": 111, "text": "hi"}', r.stdout)
        self.assertEqual(open(f"{self.dir}/done").read().strip(), "2")
        self.inbox({"command": "status", "chat_id": OWNER, "from": "Ann"})
        r = self.wait(RELAY_WAIT_MAX_SECS="1")
        self.assertEqual(r.stdout.strip(), "NO ACTIONS")   # /status was answered in code; nothing for the session
        self.assertIn("session_R", reply_text(self.tg.find("reply")[0]))

    def test_not_set_up_does_not_consume_events(self):
        self.inbox({"chat_id": OWNER, "text": "hi"})
        self.assertEqual(self.wait().stdout.strip(), "ROUTER_NOT_SET_UP")
        self.assertFalse(os.path.exists(f"{self.dir}/done") and open(f"{self.dir}/done").read().strip() == "1")


if __name__ == "__main__":
    unittest.main()
