"""Nothing outside tests/hosted/ imports the sign-in helper (hosted/signin.py), or anything else of tests/hosted/ or
server/hosted/: the other tests pass without those two folders. In there the sign-in is a part of its own: only its own tests
and signin.py reach into it. And what test files share is in modules that aren't tests, never in another test file."""
import ast, glob, os, re, unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
OWN = {"hosted/test_oauth.py", "hosted/test_cloud_register.py", "hosted/test_cloud_links.py", "hosted/test_cloud_managed_changes.py", "hosted/test_cloud_mybots.py",
       "hosted/test_cloud_onboarding_log.py", "hosted/test_cloud_manager_profile.py", "hosted/test_cloud_bots.py", "hosted/test_review_sandbox.py", "hosted/test_outside_sign_in.py"}
INSIDE = re.compile(r"AUTH|server[./]hosted[./]account\b.*")   # its object in server/hosted/start.py, and its code
# the one import of a test file from another that's left: Proc, the relay in a process of its own
LEFT = {("test_whatsapp.py", "test_relay_mcp")}


def files():
    """{path under tests/: its syntax tree}."""
    got = {}
    for p in glob.glob(os.path.join(TESTS, "**", "*.py"), recursive=True):
        with open(p, encoding="utf-8") as f: got[os.path.relpath(p, TESTS).replace(os.sep, "/")] = ast.parse(f.read())
    return got


def imported(node):
    """The modules an import names: for "from a import b" also a.b."""
    if isinstance(node, ast.Import): return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom): return [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
    return []


HOSTED = {os.path.basename(p)[:-3] for p in glob.glob(os.path.join(TESTS, "hosted", "**", "*.py"), recursive=True)} - {"run"}   # tests/run.py is another


def hosted_imports(tree):
    """[(line, name)]: what a file imports of tests/hosted/ and server/hosted/, also by a call that takes the name as text."""
    got = []
    for n in ast.walk(tree):
        names = imported(n)
        if isinstance(n, ast.Call) and re.search("import|load|run_|patch", ast.unparse(n.func)):
            names += [a.value for a in [*n.args, *(k.value for k in n.keywords)] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        got += [(n.lineno, x) for x in names if x.split(".")[0] in HOSTED or (x + ".").startswith("server.hosted.")]
    return got


def reaches_in(node):
    names = imported(node)
    if isinstance(node, ast.Constant) and isinstance(node.value, str): names.append(node.value)   # mock.patch.object(app, "AUTH")
    if isinstance(node, ast.Attribute):
        names.append(node.attr)
        app = getattr(node.value, "attr", getattr(node.value, "id", ""))
        if (app, node.attr) == ("app", "bots"): return True   # server.hosted.account.bots, as server/hosted/start.py imports it
    return any(INSIDE.fullmatch(n) for n in names)


class TestSignInApart(unittest.TestCase):
    def test_nothing_outside_the_hosted_folder_imports_from_it(self):
        found = [f"{p}:{line}: {x}" for p, tree in files().items() if not p.startswith("hosted/") for line, x in hosted_imports(tree)]
        self.assertEqual(found, [], "a test that needs these goes in tests/hosted/. One that only needs a bot with its agent uses setups.OwnBot, "
                         "or outside.World's start_own: a server with a key, and no sign-in.")

    @unittest.skipUnless(HOSTED, "tests/hosted/ isn't here")
    def test_each_way_to_import_from_it_is_found(self):
        for code, name in {"import signin": "signin", "from hosted_setups import OneBot": "hosted_setups", "from server.hosted import persist": "server.hosted",
                           "def f():\n  import server.hosted.start as s": "server.hosted.start", "from server import hosted": "server.hosted",
                           "importlib.import_module('server.hosted.start')": "server.hosted.start", "load_app('x', start='server.hosted.start')": "server.hosted.start",
                           "mock.patch('server.hosted.analytics.capture')": "server.hosted.analytics.capture"}.items():
            with self.subTest(code): self.assertIn(name, [x for _, x in hosted_imports(ast.parse(code))])
        self.assertEqual(hosted_imports(ast.parse("import inside, setups\nfrom server.selfhosted import start\nx = 'server.hosted.start'")), [])

    def test_only_the_sign_ins_own_tests_reach_into_it(self):
        found = sorted({f"{p}:{n.lineno}" for p, tree in files().items() if p not in OWN | {"hosted/signin.py"} for n in ast.walk(tree) if reaches_in(n)})
        self.assertEqual(found, [], "these use app.AUTH, app.bots or server.hosted.account. Sign in, and ask about sign-ins, with tests/hosted/signin.py "
                         "instead (sign_in, open_page, grant_of, agent_of, ...), and add there what it can't do yet. "
                         "A test of the sign-in itself goes on the list OWN in test_sign_in_apart.py.")

    def test_no_test_file_imports_another(self):
        found = {(p, m.split(".")[0]) for p, tree in files().items() for n in ast.walk(tree) for m in imported(n) if m.startswith("test_")}
        self.assertEqual(found - LEFT, set(), "what test files share goes in a module that isn't a test: tests/inside.py (the server in this "
                         "process, and its fakes), setups.py (whole set-ups) or outside.py (the server from outside); in tests/hosted/ signin.py (signing "
                         "people in), hosted_setups.py or hosted_outside.py.")


if __name__ == "__main__":
    unittest.main()
