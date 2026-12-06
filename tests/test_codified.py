"""The parts that used to be prompt instructions and are now code: the reply formatter, the prompt templates,
the Claude router's planner, the state files, wait.py, the doctor, and the docs' tables against the code.
Never uses a real token.
"""
import ast, glob, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

from fake_telegram import ROOT, FakeTelegram, clean_env

sys.path.insert(0, ROOT)
from relay import config, format as fmt, prompts, router, state  # noqa: E402

WAIT = os.path.join(ROOT, "platforms", "claude", "run", "wait.py")
DOCTOR = os.path.join(ROOT, "relay", "doctor.py")
STATE_CLI = os.path.join(ROOT, "relay", "state.py")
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
        with mock.patch.object(router, "_repo_url", return_value="https://github.com/o/r"):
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

    def test_missing_variables_are_an_error(self):
        with self.assertRaises(KeyError): prompts.render("claude/worker", CHAT_ID="1")

    def test_cli_prints_and_lists_variables(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "relay", "prompts.py"), "claude/summary_request", "--vars"],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.split(), ["SESSION_ID"])
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "relay", "prompts.py"), "claude/summary_request", "SESSION_ID=s1"],
                           capture_output=True, text=True, timeout=20)
        self.assertIn("SUMMARY s1", r.stdout)

    def test_setup_pages_show_their_template_exactly(self):
        for page, name in (("platforms/claude/SETUP_PROMPT.md", "claude/router_setup"), ("platforms/grokbot/SETUP_PROMPT.md", "grokbot/setup"),
                           ("platforms/muse/SETUP_PROMPT.md", "muse/setup")):
            with self.subTest(page):
                self.assertEqual(code_block(read(page)), prompts.render(name))

    def test_notify_variant_adds_the_callback(self):
        text = prompts.render("claude/router_setup_notify", SETUP_SESSION_ID="session_S")
        self.assertTrue(text.startswith(prompts.render("claude/router_setup")))
        self.assertIn('notify_session_id "session_S"', text)

    def test_prompts_name_only_commands_and_tools_that_exist(self):
        """A prompt that runs a script names a file in the repo; one that calls a router tool names a real tool."""
        tools = set(re.findall(r'"name": "(\w+)"', read("relay", "server.py")))
        cli = read("platforms", "grokbot", "run", "cli.py")
        for name in all_templates():
            text = prompts.source(name)
            for path in re.findall(r"(?:/workspace/switchboard/|~/switchboard/|\s)((?:relay|platforms)/[\w/]+\.(?:py|sh))", text):
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)), f"{name}: {path}")
            for tool in re.findall(r"telegram-relay (?:tool )?(\w+)", text):
                if tool not in ("send", "MCP", "tools"): self.assertIn(tool, tools, f"{name}: {tool}")
            for sub in re.findall(r"CLI ((?:route|direct|notice) [\w-]+)", text):
                self.assertIn(f'["{sub.split()[0]}", "{sub.split()[1]}"]', cli, f"{name}: cli {sub}")

    def test_no_prompt_or_doc_still_points_at_inline_templates(self):
        for path in glob.glob(os.path.join(ROOT, "**", "*.md"), recursive=True):
            text = open(path, encoding="utf-8").read()
            for stale in ("Routine prompt (template)", "Chat Bot prompt (template)", "Worker prompt (template)", "Router prompt (template", "run/wait.sh` running", "bash <dir>/platforms/claude/run/wait.sh"):
                self.assertNotIn(stale, text, path)


# ---------------------------------------------------------------- docs vs code

class TestDocsMatchCode(unittest.TestCase):
    NOT_ENV = {"RELAY_DOWN"}   # a wait.py marker, not a setting

    def code_env_vars(self):
        found = set()
        for path in glob.glob(os.path.join(ROOT, "relay", "*.py")) + glob.glob(os.path.join(ROOT, "platforms", "*", "run", "*.*")):
            found |= set(re.findall(r"\b((?:RELAY|TELEGRAM)_[A-Z0-9_]+)\b", open(path, encoding="utf-8").read()))
        return found - self.NOT_ENV

    def doc_env_vars(self):
        ref = read("docs", "REFERENCE.md")
        table = ref[ref.index("## Environment variables"):]
        table = table[:table.index("\n## ", 5)]
        return set(re.findall(r"`((?:RELAY|TELEGRAM)_[A-Z0-9_]+)`", "\n".join(l.split("|")[1] for l in table.splitlines() if l.startswith("| `"))))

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
        for p in ("access.json", "routes.json", "router.json", "state.lock", "direct/", "offset", "inbox.jsonl", "done",
                  "poll.lock", "supervisor.pid", "relay.log", "typing/", "quote/", "stopped/", "maybemsg/", "media/"):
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
                                     "extra_allowed_tools": ["mcp__claude-code-remote__send_message", "mcp__telegram-relay__fetch_image", "mcp__telegram-relay__fetch_file"], "source_url": "https://github.com/o/r"})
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

    def test_new_worker_is_not_announced_for_smart_mode_or_dev_events(self):
        self.setup_router(); told = []
        acts = router.plan([ev(chat_id=GROUP, group="Team", text="a", maybe_for_you=True), ev(chat_id=OWNER, text="x", dev=True)],
                           starting=told.append)
        self.assertEqual(len(acts), 2); self.assertEqual(told, [])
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

    def test_owner_claimed_tells_the_setup_session_once(self):
        with mock.patch.object(router, "_repo_url", return_value=""): router.setup("session_R", notify_session_id="session_S")
        acts = router.plan([ev(owner_claimed="111", **{"from": "Ann"})])
        self.assertEqual((acts[0]["args"], acts[0]["text"][1]), ({"session_id": "session_S"}, "OWNER CLAIMED"))
        self.assertEqual(router.plan([ev(owner_claimed="111")]), [])
        self.assertEqual(router.plan([ev(group_added=-5, group="X"), ev(pairing_request="abc")]), [])

    def test_markers_and_notices(self):
        self.setup_router(); state.set_route("111", "session_A", "Ann"); state.set_route("-1009", "session_A", "Team")
        acts = router.plan(["RELAY_DOWN", "SIZECHECK_DUE", ev(status="Polling stopped: 409"), ev(status="recovered")])
        self.assertEqual([a["tool"] for a in acts], ["telegram-relay start_polling", "get_session", "telegram-relay size_check", "tell_user"])
        self.assertEqual(acts[1]["args"], {"session_id": "session_A"})   # one check per worker, not per key

    def test_group_tasks_go_to_the_chat_level_worker(self):
        self.setup_router(); state.set_route("-1009", "session_G", "Team")
        a = router.plan([ev(command="groupdesc", chat_id=GROUP, thread_id=7, group="Team", context=["Bo: hi"])])[0]
        self.assertEqual(a["args"], {"session_id": "session_G"})
        self.assertIn("GROUPDESC -1009", a["text"][1]); self.assertIn("Bo: hi", a["text"][1])

    def test_dev_events_carry_the_dev_note(self):
        self.setup_router(); state.set_route("111", "session_A", "Ann")
        acts = router.plan([ev(chat_id=OWNER, text="restart", dev=True), ev(chat_id=OWNER, text="now", dev=True)])
        self.assertEqual(len(acts), 1)
        self.assertTrue(router.render(acts).startswith("ACTIONS\n1. dev_event:"))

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

    def test_export_import_cli(self):
        state.set_route("111", "session_A", "Ann"); open(state.path("offset"), "w").write("42")
        env = clean_env(RELAY_STATE_DIR=self.dir)
        blob = subprocess.run([sys.executable, "-I", STATE_CLI, "export"], env=env, capture_output=True, text=True, timeout=20).stdout.strip()
        self.assertTrue(blob.startswith("SWITCHBOARD-STATE "))
        self.assertNotIn("fake", blob)
        other = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, other, True)
        env2 = clean_env(RELAY_STATE_DIR=other)
        r = subprocess.run([sys.executable, "-I", STATE_CLI, "import", "-"], input=blob, env=env2, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((json.load(open(f"{other}/routes.json")), open(f"{other}/offset").read()),
                         ({"111": {"id": "session_A", "name": "Ann"}}, "42"))
        open(f"{other}/offset", "w").write("7")
        r = subprocess.run([sys.executable, "-I", STATE_CLI, "import", blob], env=env2, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(r.returncode, 0); self.assertIn("--force", r.stderr)
        r = subprocess.run([sys.executable, "-I", STATE_CLI, "import", blob, "--force"], env=env2, capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, open(f"{other}/offset").read()), (0, "42"))


# ---------------------------------------------------------------- wait.py and the doctor (subprocesses)

class TestWaitAndDoctor(unittest.TestCase):
    def setUp(self):
        self.tg = FakeTelegram(); self.dir = tempfile.mkdtemp()
        json.dump({"owner": str(OWNER), "allowFrom": [str(OWNER)], "identity_set": True}, open(f"{self.dir}/access.json", "w"))
        self.env = clean_env(TELEGRAM_API_BASE=self.tg.base, TELEGRAM_BOT_USERNAME="testbot", RELAY_STATE_DIR=self.dir,
                             RELAY_BATCH_SECS="0.2", RELAY_UNFINISHED_SECS="0.2", RELAY_WAIT_POLL_SECS="0.1")
        self.holder = None

    def tearDown(self):
        if self.holder: self.holder.kill(); self.holder.wait()
        self.tg.shutdown(); shutil.rmtree(self.dir, ignore_errors=True)

    def hold_lock(self):
        """Stand in for the MCP server's poller, so wait.py doesn't report RELAY_DOWN."""
        self.holder = subprocess.Popen([sys.executable, "-I", "-c", "import fcntl,sys,time; f=open(sys.argv[1],'a+'); "
                                        "fcntl.flock(f, fcntl.LOCK_EX); print('ok', flush=True); time.sleep(60)", f"{self.dir}/poll.lock"],
                                       stdout=subprocess.PIPE, text=True)
        self.holder.stdout.readline()

    def wait(self, *args, **env):
        return subprocess.run([sys.executable, "-I", WAIT, *args], env=dict(self.env, **env), capture_output=True, text=True, timeout=30)

    def inbox(self, *events):
        with open(f"{self.dir}/inbox.jsonl", "a") as f:
            for e in events: f.write(json.dumps(e) + "\n")

    def test_prints_actions_and_advances(self):
        self.hold_lock()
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
        self.hold_lock(); self.inbox({"chat_id": OWNER, "text": "hi"})
        self.assertEqual(self.wait().stdout.strip(), "ROUTER_NOT_SET_UP")
        self.assertFalse(os.path.exists(f"{self.dir}/done") and open(f"{self.dir}/done").read().strip() == "1")

    def test_relay_down_becomes_start_polling(self):
        r = self.wait()
        self.assertIn("telegram-relay start_polling", r.stdout)
        self.assertEqual(self.wait("--raw").stdout.strip(), "RELAY_DOWN")

    def doctor(self, mode="router", **env):
        r = subprocess.run([sys.executable, "-I", DOCTOR, mode], env=dict(self.env, **env), capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout.strip().splitlines()[-1], r.stdout

    def test_doctor(self):
        self.assertEqual(self.doctor()[:2], (0, "OK"))
        self.assertNotIn("warn:", self.doctor()[2])
        self.tg.me = {"can_read_all_group_messages": False}   # privacy mode on: a warning, not a failure
        code, word, out = self.doctor()
        self.assertEqual((code, word), (0, "OK")); self.assertIn("warn: privacy mode is on", out); self.assertIn("/setprivacy → @testbot", out)
        self.tg.me = {}
        self.assertEqual(self.doctor(TELEGRAM_BOT_TOKEN="REPLACE_WITH_BOT_TOKEN")[:2], (1, "NEEDS_TOKEN"))
        self.assertEqual(self.doctor("grokbot")[:2], (1, "NEEDS_WEBHOOK"))
        self.assertEqual(self.doctor("grokbot", RELAY_WEBHOOK_URL="https://h/x", RELAY_WEBHOOK_SECRET="k")[:2], (1, "NEEDS_AVATAR"))
        self.tg.fail["getMe"] = (401, "Unauthorized")
        code, word, out = self.doctor()
        self.assertEqual((code, word), (1, "BAD_TOKEN")); self.assertNotIn(self.env["TELEGRAM_BOT_TOKEN"], out)
        del self.tg.fail["getMe"]; self.hold_lock()
        self.assertEqual(self.doctor()[:2], (1, "POLLER_BUSY"))
        self.assertEqual(self.doctor(TELEGRAM_API_BASE="http://127.0.0.1:1")[:2], (1, "NO_NETWORK"))


if __name__ == "__main__":
    unittest.main()


class TestRouterCompaction(unittest.TestCase):
    """The repo's settings compact a Haiku router early; the compaction hook re-briefs only the router."""

    def run_hook(self, state_dir, **extra):
        hook = os.path.join(ROOT, "platforms", "claude", "run", "after_compact.py")
        env = clean_env(RELAY_STATE_DIR=state_dir); env.pop("CLAUDE_CODE_REMOTE_SESSION_ID", None); env.update(extra)
        return subprocess.run([sys.executable, "-I", hook], env=env, capture_output=True, text=True, timeout=30)

    def test_settings_wire_the_hook_and_the_window(self):
        s = json.loads(read(".claude", "settings.json"))
        self.assertGreaterEqual(s["modelSettings"]["claude-haiku-5-5"]["autoCompactWindow"], 100000)   # Claude Code's minimum
        (entry,) = s["hooks"]["SessionStart"]
        self.assertEqual(entry["matcher"], "compact")
        path = re.search(r"\$CLAUDE_PROJECT_DIR/([\w/.]+\.py)", entry["hooks"][0]["command"]).group(1)
        self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)

    def test_hook_speaks_only_in_the_router(self):
        d = tempfile.mkdtemp()
        try:
            r = self.run_hook(d)
            self.assertEqual((r.returncode, r.stdout), (0, ""))   # a worker: no router.json
            json.dump({"session_id": "session_R"}, open(os.path.join(d, "router.json"), "w"))
            r = self.run_hook(d)
            self.assertEqual(r.returncode, 0)
            self.assertIn("session_R", r.stdout)
            self.assertIn(prompts.render("claude/router", DIR=ROOT), r.stdout)
            self.assertIn("session_R", self.run_hook(d, CLAUDE_CODE_REMOTE_SESSION_ID="cse_R").stdout)   # the router itself
            self.assertEqual(self.run_hook(d, CLAUDE_CODE_REMOTE_SESSION_ID="cse_W").stdout, "")         # another session, same checkout
        finally:
            shutil.rmtree(d, ignore_errors=True)
