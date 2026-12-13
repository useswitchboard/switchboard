"""The parts that used to be prompt instructions and are now code: the reply formatter, the prompt templates,
the Claude router's planner, the state files, wait.py, the doctor, and the docs' tables against the code.
Never uses a real token.
"""
import ast, glob, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

from fake_telegram import ROOT, FakeTelegram, clean_env

sys.path.insert(0, ROOT)
from relay import config, format as fmt, prompts, router, state  # noqa: E402

WAIT = os.path.join(ROOT, "tests", "harness", "wait.py")
# scripts in a user's own clone from before Switchboard was hosted only: the Muse setup stops that old poller
LEGACY_PATHS = {"platforms/muse/run/stop.sh"}
OWNER, GROUP = 111, -1009


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


def ev(**kw):
    """(raw line, event) the way wait.py hands inbox lines to the planner."""
    return json.dumps(kw), kw


class TempState(unittest.TestCase):
    """A private state dir for in-process tests (relay.state reads config.STATE on every call)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.object(config, "STATE", self.dir); p.start(); self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)
        json.dump({"owner": str(OWNER), "allowFrom": [str(OWNER)]}, open(os.path.join(self.dir, "access.json"), "w"))

    def setup_router(self, sid="session_R"):
        return router.setup(sid)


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
    names = [os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "relay", "templates", "*.md"))]
    for p in glob.glob(os.path.join(ROOT, "platforms", "*", "prompts", "*.md")):
        names.append(p.split(os.sep)[-3] + "/" + os.path.splitext(os.path.basename(p))[0])
    return sorted(names)


def code_block(md):
    m = re.search(r"\n```\n(.*?)\n```\n?\Z", md, re.S)
    return m.group(1) if m else None


class TestPrompts(unittest.TestCase):
    def test_every_template_renders(self):
        names = all_templates()
        self.assertGreater(len(names), 15)
        for name in names:
            with self.subTest(name):
                values = {v: f"<{v}>" for v in prompts.variables(name)}
                text = prompts.render(name, **values)
                self.assertNotIn("{{", text)
                self.assertTrue(text.strip())

    def test_one_prompt_serves_both_messengers(self):
        from unittest import mock
        self.assertEqual(glob.glob(os.path.join(ROOT, "**", "*_whatsapp.md"), recursive=True), [])   # no per-messenger twins
        self.assertNotIn("MESSENGER", prompts.variables("grokbot/cloud_routine"))
        for messenger, name in (("telegram", "Telegram"), ("whatsapp", "WhatsApp")):
            with self.subTest(messenger), mock.patch.object(config, "MESSENGER", messenger):
                for t in ("claude/worker", "grokbot/cloud_routine", "grokbot/cloud_chat_bot"):
                    first = prompts.render(t, **{v: f"<{v}>" for v in prompts.variables(t)}).splitlines()[0]
                    self.assertIn(name, first, t)   # the agent knows its messenger, for the format rules' WhatsApp line
                self.assertIn("WhatsApp has no groups", prompts.render("claude/worker", **{v: "x" for v in prompts.variables("claude/worker")}))

    def test_missing_variables_are_an_error(self):
        with self.assertRaises(KeyError): prompts.render("claude/worker", CHAT_ID="1")

    def test_cli_prints_and_lists_variables(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "relay", "prompts.py"), "claude/summary_request", "--vars"],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.split(), ["SESSION_ID"])
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "relay", "prompts.py"), "claude/summary_request", "SESSION_ID=s1"],
                           capture_output=True, text=True, timeout=20)
        self.assertIn("SUMMARY s1", r.stdout)

    def test_prompts_name_only_commands_and_tools_that_exist(self):
        """A prompt that runs a script names a file in the repo; one that calls a router tool names a real tool."""
        tools = set(re.findall(r'"name": "(\w+)"', read("relay", "server.py")))
        for name in all_templates():
            text = prompts.source(name)
            for path in re.findall(r"(?:/workspace/switchboard/|~/switchboard/|\s)((?:relay|platforms)/[\w/]+\.(?:py|sh))", text):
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
        for path in glob.glob(os.path.join(ROOT, "relay", "*.py")) + glob.glob(os.path.join(ROOT, "platforms", "*", "run", "*.*")):
            found |= set(re.findall(r"\b((?:RELAY|TELEGRAM|WHATSAPP)_[A-Z0-9_]+)\b", open(path, encoding="utf-8").read()))
        return found - self.NOT_ENV

    def doc_env_vars(self):
        ref = read("docs", "REFERENCE.md")
        table = ref[ref.index("## Environment variables"):]
        table = table[:table.index("\n## ", 5)]
        return set(re.findall(r"`((?:RELAY|TELEGRAM|WHATSAPP)_[A-Z0-9_]+)`", "\n".join(l.split("|")[1] for l in table.splitlines() if l.startswith("| `"))))

    def test_every_env_var_in_the_code_is_documented(self):
        self.assertEqual(self.code_env_vars() - self.doc_env_vars(), set())

    def test_every_documented_env_var_exists(self):
        self.assertEqual(self.doc_env_vars() - self.code_env_vars(), set())

    def test_command_table_matches_the_menus(self):
        ref = read("docs", "REFERENCE.md")
        table = ref[ref.index("## Commands"):ref.index("## Repo layout")]
        documented = set(re.findall(r"`/(\w+)", table))
        menu = set(re.findall(r'"command": "(\w+)", "description"', read("relay", "handler.py")))
        self.assertGreater(len(menu), 8)
        self.assertEqual(menu - documented, set())
        handler = read("relay", "handler.py")
        for cmd in documented:
            self.assertRegex(handler, rf'["/]{cmd}\b', f"/{cmd} is documented but the handler doesn't know it")


class TestStateFiles(unittest.TestCase):
    """Every path the relay keeps in its state dir (the repo by default) is git-ignored and documented, so a new
    one never shows up as an uncommitted change (cloud sessions re-prompt the agent for those) or goes unmentioned."""
    PATTERNS = (   # group 1: the name; group 2: "/" when it's a folder
        r"\{(?:config\.)?STATE\}/([\w.\-]+)(/?)",                              # f"{STATE}/typing/{chat}", f"{STATE}/offset"
        r"os\.path\.join\((?:config\.)?(?:STATE|D),\s*[\"']([\w.\-]+)()[\"']",  # os.path.join(STATE, "avatar.png")
        r"\"\$D\"?/([\w.\-]+)(/?)",                                            # shell: "$D/relay.log", "$D"/direct/*
    )

    def code_paths(self):
        """{name or dir/} for every state path written or read in relay/ and platforms/*/run/, found in the code."""
        found, sources = {}, []
        files = glob.glob(os.path.join(ROOT, "relay", "*.py")) + glob.glob(os.path.join(ROOT, "platforms", "*", "run", "*.*"))
        for p in files:
            src = open(p, encoding="utf-8").read()
            hits = [m.groups() for pat in self.PATTERNS for m in re.finditer(pat, src)]
            # wait.py: (os.path.join(D, n) for n in ("inbox.jsonl", "done", "sizecheck"))
            for m in re.finditer(r"os\.path\.join\((?:config\.)?(?:STATE|D), (\w+)\) for \1 in \(([^)]*)\)", src):
                hits += [(n, "") for n in re.findall(r"\"([^\"]+)\"", m.group(2))]
            if re.search(r'os\.path\.join\(state_dir\(\), "muse"', src): hits.append(("muse", "/"))   # Muse's spool
            for name, slash in hits:
                found[name] = found.get(name, "") or slash
            sources.append(src)
        # an alias such as config.TYP = f"{STATE}/typing" is a folder when the code uses f"{TYP}/..." or makedirs(TYP)
        for alias, name in (a for s in sources for a in re.findall(r"^(\w+) = f\"\{STATE\}/([\w.\-]+)\"$", s, re.M)):
            if any(re.search(rf"\{{{alias}\}}/|makedirs\({alias}\b", s) for s in sources): found[name] = "/"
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
        for p in ("access.json", "routes.json", "router.json", "state.lock", "direct/", "inbox.jsonl", "done",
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
        ref = read("docs", "REFERENCE.md")
        line = next(l for l in ref.splitlines() if l.startswith("The runtime state lives in the repo folder"))
        documented = set(re.findall(r"`([\w.\-]+/?)`", line)) - {"RELAY_STATE_DIR"}
        code = {p for p in self.code_paths() if not p.endswith(".tmp")}   # temp files of atomic writes (*.tmp)
        self.assertEqual(sorted(code - documented), [], "add these to the state-file sentence in docs/REFERENCE.md")
        self.assertEqual(sorted(documented - code), [], "documented, but the code doesn't use them")


# ---------------------------------------------------------------- the Claude router's planner

class TestRouterPlan(TempState):
    def test_not_set_up(self):
        with self.assertRaises(router.NotSetUp): router.plan([ev(chat_id=OWNER, text="hi")])

    def test_new_chat_creates_a_worker_with_every_event_of_the_batch(self):
        self.setup_router()
        acts = router.plan([ev(chat_id=GROUP, group="Team", text="a"), ev(chat_id=GROUP, group="Team", text="b")])
        self.assertEqual(len(acts), 1); a = acts[0]
        self.assertEqual(a["tool"], "create_session")
        self.assertEqual(a["args"], {"title": "Telegram: Team", "model": "opus", "tags": ["telegram"],
                                     "extra_allowed_tools": ["mcp__claude-code-remote__send_message", "mcp__telegram-relay__fetch_image", "mcp__telegram-relay__fetch_file"]})
        prompt = a["text"][1]
        self.assertIn("REPLY -1009", prompt); self.assertIn("session_R", prompt)
        self.assertTrue(prompt.endswith('EVENT {"chat_id": -1009, "group": "Team", "text": "a"}\nEVENT {"chat_id": -1009, "group": "Team", "text": "b"}'))
        self.assertEqual(a["then"], ['telegram-relay route_set {"key": "-1009", "session_id": "<new session id>", "title": "Team"}'])
        self.assertEqual(state.routes(), {})   # saved only by the route_set call, after the session exists

    def test_new_worker_is_announced_once_per_chat(self):
        self.setup_router(); state.set_route("111", "session_A", "Ann")
        told = []
        router.plan([ev(chat_id=GROUP, group="Team", text="a"), ev(chat_id=GROUP, group="Team", text="b"),
                     ev(chat_id=OWNER, text="hi"), ev(chat_id=GROUP, group="Team", thread_id=7, text="t")], starting=told.append)
        self.assertEqual(told, ["-1009", "-1009:7"])   # not the routed DM, and once per new worker

    def test_new_worker_is_not_announced_for_smart_mode(self):
        self.setup_router(); told = []
        acts = router.plan([ev(chat_id=GROUP, group="Team", text="a", maybe_for_you=True)], starting=told.append)
        self.assertEqual(len(acts), 1); self.assertEqual(told, [])
        router.plan([ev(chat_id=GROUP, group="Team", text="a", maybe_for_you=True), ev(chat_id=GROUP, group="Team", text="@bot hi")],
                    starting=told.append)
        self.assertEqual(told, ["-1009"])   # a mention in the same batch still announces it

    def test_routed_chat_gets_one_message_and_a_recovery_call(self):
        self.setup_router(); state.set_route("111", "session_W", "Ann")
        acts = router.plan([ev(chat_id=OWNER, text="hi"), ev(chat_id=OWNER, text="more")])
        self.assertEqual([(a["tool"], a["args"]) for a in acts], [("send_message", {"session_id": "session_W"})])
        out = router.render(acts)
        self.assertIn('EVENT {"chat_id": 111, "text": "hi"}\nEVENT {"chat_id": 111, "text": "more"}', out)
        self.assertIn('if it fails: telegram-relay worker_lost {"session_id": "session_W"} with message: the same text', out)

    def test_topics_have_their_own_key(self):
        self.setup_router()
        a = router.plan([ev(chat_id=GROUP, group="Team", thread_id=7, topic="Ops", text="x")])[0]
        self.assertEqual(a["args"]["title"], "Telegram: Team / Ops")
        self.assertIn('"key": "-1009:7"', a["then"][0])
        self.assertIn("REPLY -1009:7", a["text"][1])

    def test_commands(self):
        self.setup_router(); state.set_route("-1009", "session_G", "Team"); state.set_route("-1009:7", "session_T", "Team / Ops")
        state.set_route("111", "session_A", "Ann")
        sent = []
        acts = router.plan([ev(command="stop", chat_id=GROUP, from_="x"), ev(command="status", chat_id=GROUP),
                            ev(command="new", chat_id=GROUP, thread_id=7)], send_text=lambda k, t: sent.append((k, t)))
        self.assertEqual([(a["tool"], a["args"]) for a in acts],
                         [("interrupt_session", {"session_id": "session_G"}), ("archive_session", {"session_id": "session_T"})])
        self.assertEqual(sent[0][0], "-1009"); self.assertIn("Team / Ops", sent[0][1])   # a group's status covers its topics
        self.assertNotIn("Ann", sent[0][1])   # other chats are private
        self.assertEqual(sorted(state.routes()), ["-1009", "111"])

    def test_group_removed_drops_routes_and_archives_unshared_workers(self):
        self.setup_router()
        state.set_route("-1009", "session_G", "Team"); state.set_route("-1009:7", "session_G", "Team / Ops"); state.set_route("111", "session_A", "Ann")
        acts = router.plan([ev(group_removed=GROUP, group="Team")])
        self.assertEqual([(a["tool"], a["args"]) for a in acts], [("archive_session", {"session_id": "session_G"})])
        self.assertEqual(list(state.routes()), ["111"])

    def test_group_migrated_needs_nothing_unless_it_replaced_a_worker(self):
        self.setup_router(); state.set_route("-1004001", "session_G", "Team"); state.set_route("111", "session_A", "Ann")
        self.assertEqual(router.plan([ev(group_migrated=-1004001, old_chat_id=-4001, group="Team")]), [])
        acts = router.plan([ev(group_migrated=-1004001, old_chat_id=-4001, group="Team", replaced=["session_N", "session_A"])])
        self.assertEqual([(a["tool"], a["args"]) for a in acts], [("archive_session", {"session_id": "session_N"})])   # session_A still has a route

    def test_system_events_need_nothing(self):
        self.setup_router()
        self.assertEqual(router.plan([ev(owner_claimed="111", **{"from": "Ann"})]), [])
        self.assertEqual(router.plan([ev(pairing_request="abc")]), [])

    def test_group_added_opens_the_groups_worker_ahead(self):
        self.setup_router()
        acts = router.plan([ev(group_added=-5, group="X")], starting=lambda k: self.fail("no Starting note on a join"))
        self.assertEqual([a["tool"] for a in acts], ["create_session"])
        self.assertTrue(acts[0]["text"][1].endswith(router.AHEAD))
        self.assertIn('"key": "-5"', acts[0]["then"][0])
        state.set_route("-5", "session_X", "X")
        self.assertEqual(router.plan([ev(group_added=-5, group="X")]), [])   # it already has a worker

    def test_sizecheck_marker(self):
        self.setup_router(); state.set_route("111", "session_A", "Ann"); state.set_route("-1009", "session_A", "Team")
        acts = router.plan(["SIZECHECK_DUE", ev(status="Polling stopped: 409")])
        self.assertEqual([a["tool"] for a in acts], ["get_session", "telegram-relay size_check"])
        self.assertEqual(acts[0]["args"], {"session_id": "session_A"})   # one check per worker, not per key

    def test_group_tasks_go_to_the_chat_level_worker(self):
        self.setup_router(); state.set_route("-1009", "session_G", "Team")
        a = router.plan([ev(command="groupdesc", chat_id=GROUP, thread_id=7, group="Team", context=["Bo: hi"])])[0]
        self.assertEqual(a["args"], {"session_id": "session_G"})
        self.assertIn("GROUPDESC -1009", a["text"][1]); self.assertIn("Bo: hi", a["text"][1])

    def test_render_nothing(self):
        self.assertEqual(router.render([]), "NO ACTIONS")

    def test_setup_after_a_handoff_tells_the_workers(self):
        self.setup_router("session_OLD"); state.set_route("111", "session_A", "Ann"); state.set_route("-1009", "session_A", "Team")
        acts = self.setup_router("session_NEW")
        self.assertEqual([(a["args"], a["text"][1].split("\n")[0]) for a in acts], [({"session_id": "session_A"}, "ROUTER session_NEW")])
        self.assertEqual(self.setup_router("session_NEW"), [])

    def test_size_check_and_successor(self):
        self.setup_router(); state.set_route("111", "session_A", "Ann"); state.set_route("-1009", "session_B", "Team")
        results = [{"id": "session_A", "status_bucket": "review_ready", "external_metadata": {"context_usage": {"used_tokens": 200000}}},
                   {"id": "session_B", "status_bucket": "working", "external_metadata": {"context_usage": {"used_tokens": 900000}}}]
        acts = router.size_check(results)
        self.assertEqual([a["args"] for a in acts], [{"session_id": "session_A"}])
        self.assertIn("SUMMARY session_A", acts[0]["text"][1])
        a = router.successor("session_A", "Ann likes short answers")[0]
        self.assertEqual(a["tool"], "create_session"); self.assertIn("Ann likes short answers", a["text"][1])
        self.assertEqual(a["then"], ['telegram-relay route_replace {"old": "session_A", "new": "<new session id>"}',
                                     'archive_session {"session_id": "session_A"}'])

    def test_worker_lost_recreates_with_the_failed_message(self):
        self.setup_router(); state.set_route("-1009", "session_G", "Team"); state.set_route("-1009:7", "session_G", "Team / Ops")
        acts = router.worker_lost("session_G", "EVENT {}")
        self.assertEqual(state.routes(), {})
        self.assertEqual(acts[0]["args"]["title"], "Telegram: Team"); self.assertTrue(acts[0]["text"][1].endswith("EVENT {}"))
        self.assertEqual(router.worker_lost("session_G", "x"), [])

    def test_worker_messages_are_parsed(self):
        self.assertEqual(router.parse_worker_message("REPLY 111\n**hi**\nthere"), ("REPLY", "111", "**hi**\nthere"))
        self.assertEqual(router.parse_worker_message("REPLY 111 hi"), ("REPLY", "111", "hi"))
        self.assertEqual(router.parse_worker_message("CLAIM -1009:7 42"), ("CLAIM", "-1009:7", "42"))
        self.assertEqual(router.parse_worker_message("SKIP"), ("SKIP", None, ""))
        kind, arg, body = router.parse_worker_message("REPLY -1009 claim=42\n**yes**")
        self.assertEqual(router.split_claim(body), ("42", "**yes**"))
        self.assertEqual(router.split_claim("claim=42"), ("42", ""))
        self.assertEqual(router.split_claim("**hi**\nclaim=42"), (None, "**hi**\nclaim=42"))   # only at the start
        self.assertEqual(router.split_claim("claim=me later"), (None, "claim=me later"))
        for bad in ("hello", "REPLY", ""):
            with self.assertRaises(ValueError): router.parse_worker_message(bad)

    def test_only_routed_chats_can_be_answered(self):
        state.set_route("111", "session_A", "Ann")
        self.assertEqual(router.check_target("111"), "111")
        with self.assertRaises(ValueError): router.check_target("222")
        with self.assertRaises(ValueError): router.check_target("111; rm")


# ---------------------------------------------------------------- solo mode: Claude Duet answers every chat itself

class TestRouterSolo(TempState):
    def setUp(self):
        super().setUp()
        router.setup("duet", solo=True)

    def test_solo_is_recorded_and_undone_by_a_claude_router(self):
        self.assertTrue(router.solo())
        state.set_route("111", "duet", "Ann")
        router.setup("session_R")   # a Claude Code session takes over
        self.assertFalse(router.solo())
        self.assertEqual(state.routes(), {})   # each chat's next message starts a worker

    def test_events_come_back_per_chat_with_the_brief_once(self):
        out = router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="hi"), ev(chat_id=GROUP, group="Team", text="yo"),
                             ev(chat_id=OWNER, **{"from": "Ann"}, text="there")])
        self.assertTrue(out.startswith("ANSWER\nYou are Claude Duet"))
        self.assertIn('CHAT 111 "Ann" OWNER\nEVENT {"chat_id": 111, "from": "Ann", "text": "hi"}\nEVENT {"chat_id": 111, "from": "Ann", "text": "there"}', out)
        self.assertIn('CHAT -1009 "Team"\nEVENT', out)   # a group is not the owner's chat, even with the owner in it
        self.assertNotIn("\nHISTORY ", out)   # nothing earlier yet
        self.assertEqual(state.route("111"), {"id": "duet", "name": "Ann"})   # so REPLY 111 through forward_worker_message works
        again = router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="again")])
        self.assertNotIn("You are Claude Duet", again)   # the brief comes back only after RELAY_SOLO_BRIEF_EVERY
        self.assertIn('HISTORY [{"from": "Ann", "text": "hi"}, {"from": "Ann", "text": "there"}]', again)

    def test_replies_join_the_history_and_new_clears_it(self):
        router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="2+2?")])
        router.remember_reply("111", "4")
        out = router.answer([ev(chat_id=OWNER, **{"from": "Ann"}, text="double it")])
        self.assertIn('HISTORY [{"from": "Ann", "text": "2+2?"}, {"from": "you", "text": "4"}]', out)
        self.assertIsNone(router.answer([ev(chat_id=OWNER, command="new")]))
        self.assertNotIn("\nHISTORY ", router.answer([ev(chat_id=OWNER, text="hi")]))

    def test_commands_and_group_events(self):
        sent = []
        out = router.answer([ev(chat_id=GROUP, command="status"), ev(chat_id=GROUP, command="stop")],
                            send_text=lambda k, t: sent.append((k, t)))
        self.assertEqual(sent, [("-1009", router.SOLO_STATUS)])
        self.assertIn("STOP -1009:", out)
        self.assertIsNone(router.answer([ev(group_added=GROUP, group="Team")]))
        self.assertEqual(state.route("-1009")["id"], "duet")
        self.assertIsNone(router.answer([ev(group_removed=GROUP, group="Team")]))
        self.assertIsNone(state.route("-1009"))
        self.assertIsNone(router.answer(["SIZECHECK_DUE", ev(owner_claimed=OWNER)]))

    def test_smart_mode_messages_are_shown_but_not_remembered(self):
        out = router.answer([ev(chat_id=GROUP, group="Team", text="lunch?", maybe_for_you=True)])
        self.assertIn('"maybe_for_you": true', out)
        from relay import history
        self.assertEqual(history.recent("-1009"), [])


# ---------------------------------------------------------------- state files

class TestState(TempState):
    def test_routes_round_trip_and_legacy_values(self):
        json.dump({"111": "session_old", "-5": {"session_id": "s2", "title": "G"}}, open(state.path("routes.json"), "w"))
        self.assertEqual(state.routes(), {"111": {"id": "session_old", "name": ""}, "-5": {"id": "s2", "name": "G"}})
        state.set_route("-5:3", "s3", "G / t")
        self.assertEqual(state.keys_for("s2"), ["-5"]); self.assertEqual(sorted(state.drop_chat_routes("-5")), ["-5", "-5:3"])
        self.assertEqual(oct(os.stat(state.path("routes.json")).st_mode & 0o777), "0o600")

    def test_a_broken_file_is_never_overwritten(self):
        open(state.path("routes.json"), "w").write("{not json")
        with self.assertRaises(state.StateError): state.set_route("111", "s", "x")
        self.assertEqual(open(state.path("routes.json")).read(), "{not json")

    def test_bad_keys_and_urls_are_refused(self):
        for bad in ("abc", "1:2:3", ""):
            with self.assertRaises(ValueError): state.set_route(bad, "s", "x")
        self.assertFalse(state.allowed_url("http://example.com/x"))
        self.assertTrue(state.allowed_url("https://example.com/x"))

    def test_direct_set_needs_the_secret_and_forget_clears_everything(self):
        with self.assertRaises(ValueError): state.direct_set("-5", "https://h/x", "Bot")
        state.write_secret("-5", "s3cret"); state.set_setup_notice("-5", {"stage": "announced", "bot": "Bot"})
        state.direct_set("-5", "https://h/x", "Bot")
        self.assertEqual(state.direct_route("-5"), ("https://h/x", "s3cret"))
        self.assertIsNone(state.setup_notice("-5"))
        self.assertEqual(oct(os.stat(state.secret_path("-5")).st_mode & 0o777), "0o600")
        state.set_route("-5", "bot-1", "Bot"); state.forget_chat("-5")
        self.assertEqual((state.direct_route("-5"), state.routes(), os.path.exists(state.secret_path("-5"))), ((None, None), {}, False))

    def test_migrate_chat_moves_routes_and_direct_files_once(self):
        state.set_route("-4001", "session_G", "Team"); state.set_route("-4001:3", "session_T", "Team / t")
        state.set_route("-1004001", "session_N", "Team"); state.set_route("111", "session_A", "Ann")
        state.write_secret("-4001", "s3cret"); state.direct_set("-4001", "https://h/x", "Bot"); state.set_setup_notice("-4001", "announced")
        rec = state.migrate_chat(-4001, -1004001)
        self.assertEqual(rec, {"to": "-1004001", "announced": False, "replaced": ["session_N"]})   # the old group's worker wins
        self.assertEqual(state.routes(), {"-1004001": {"id": "session_G", "name": "Team"}, "-1004001:3": {"id": "session_T", "name": "Team / t"},
                                          "111": {"id": "session_A", "name": "Ann"}})
        self.assertEqual((state.direct_route("-1004001"), state.direct_name("-1004001"), state.setup_notice("-1004001")),
                         (("https://h/x", "s3cret"), "Bot", "announced"))
        self.assertEqual((state.direct_route("-4001"), os.path.exists(state.secret_path("-4001"))), ((None, None), False))
        before = open(state.path("routes.json")).read()
        self.assertEqual(state.migrate_chat("-4001", "-1004001"), rec)   # the second service message: nothing changes
        self.assertEqual(open(state.path("routes.json")).read(), before)
        self.assertEqual((state.migrated_to("-4001"), state.migrated_from("-1004001")), ("-1004001", "-4001"))
        self.assertEqual((state.resolve("-4001"), state.resolve("-4001:3"), state.resolve("111")), ("-1004001", "-1004001:3", "111"))
        self.assertEqual(router.check_target("-4001"), "-1004001")
        state.mark_migration_announced("-4001"); self.assertTrue(json.load(open(state.path("migrated.json")))["-4001"]["announced"])
        state.forget_chat("-1004001")
        self.assertEqual((state.migrated_to("-4001"), state.resolve("-4001")), (None, "-4001"))


# ---------------------------------------------------------------- wait.py and the doctor (subprocesses)

class TestWait(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTelegram(); self.dir = tempfile.mkdtemp()
        json.dump({"owner": str(OWNER), "allowFrom": [str(OWNER)], "identity_set": True}, open(f"{self.dir}/access.json", "w"))
        self.env = clean_env(TELEGRAM_API_BASE=self.tg.base, TELEGRAM_BOT_USERNAME="testbot", RELAY_STATE_DIR=self.dir,
                             RELAY_BATCH_SECS="0.2", RELAY_UNFINISHED_SECS="0.2", RELAY_WAIT_POLL_SECS="0.1")

    def tearDown(self):
        self.tg.shutdown(); shutil.rmtree(self.dir, ignore_errors=True)

    def wait(self, *args, **env):
        return subprocess.run([sys.executable, "-I", WAIT, *args], env=dict(self.env, **env), capture_output=True, text=True, timeout=30)

    def inbox(self, *events):
        with open(f"{self.dir}/inbox.jsonl", "a") as f:
            for e in events: f.write(json.dumps(e) + "\n")

    def test_prints_actions_and_advances(self):
        json.dump({"session_id": "session_R"}, open(f"{self.dir}/router.json", "w"))
        json.dump({"111": {"id": "session_A", "name": "Ann"}}, open(f"{self.dir}/routes.json", "w"))
        self.inbox({"chat_id": OWNER, "text": "hi"}, {"group_added": -5, "group": "X"})
        r = self.wait()
        self.assertTrue(r.stdout.startswith('ACTIONS\n1. send_message {"session_id": "session_A"}'), r.stdout + r.stderr)
        self.assertIn('EVENT {"chat_id": 111, "text": "hi"}', r.stdout)
        self.assertEqual(open(f"{self.dir}/done").read().strip(), "2")
        self.inbox({"command": "status", "chat_id": OWNER, "from": "Ann"})
        r = self.wait(RELAY_WAIT_MAX_SECS="1")
        self.assertEqual(r.stdout.strip(), "NO ACTIONS")   # /status was answered in code; nothing for the router
        self.assertIn("Ann", self.tg.find("sendRichMessage")[0]["rich_message"])

    def test_not_set_up_does_not_consume_events(self):
        self.inbox({"chat_id": OWNER, "text": "hi"})
        self.assertEqual(self.wait().stdout.strip(), "ROUTER_NOT_SET_UP")
        self.assertFalse(os.path.exists(f"{self.dir}/done") and open(f"{self.dir}/done").read().strip() == "1")



if __name__ == "__main__":
    unittest.main()
