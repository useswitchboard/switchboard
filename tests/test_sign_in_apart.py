"""The sign-in is a part of its own: only its own tests and signin.py reach into it, so a change to how it works or where it
lives touches those alone. And what test files share is in modules that aren't tests, never in another test file."""
import ast, glob, os, re, unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
OWN = {"hosted/test_oauth.py", "hosted/test_cloud_register.py", "hosted/test_cloud_links.py", "hosted/test_cloud_managed_changes.py", "hosted/test_cloud_mybots.py",
       "hosted/test_cloud_onboarding_log.py", "hosted/test_cloud_manager_profile.py", "hosted/test_cloud_bots.py", "hosted/test_review_sandbox.py", "hosted/test_outside_sign_in.py"}
INSIDE = re.compile(r"AUTH|server[./]account\b.*")   # its object in server/hosted/start.py, and its code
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


def reaches_in(node):
    names = imported(node)
    if isinstance(node, ast.Constant) and isinstance(node.value, str): names.append(node.value)   # mock.patch.object(app, "AUTH")
    if isinstance(node, ast.Attribute):
        names.append(node.attr)
        app = getattr(node.value, "attr", getattr(node.value, "id", ""))
        if (app, node.attr) == ("app", "bots"): return True   # server.hosted.account.bots, as server/hosted/start.py imports it
    return any(INSIDE.fullmatch(n) for n in names)


class TestSignInApart(unittest.TestCase):
    def test_only_the_sign_ins_own_tests_reach_into_it(self):
        found = sorted({f"{p}:{n.lineno}" for p, tree in files().items() if p not in OWN | {"signin.py"} for n in ast.walk(tree) if reaches_in(n)})
        self.assertEqual(found, [], "these use app.AUTH, app.bots or server.hosted.account. Sign in, and ask about sign-ins, with tests/signin.py "
                         "instead (sign_in, open_page, grant_of, agent_of, ...), and add there what it can't do yet. "
                         "A test of the sign-in itself goes on the list OWN in test_sign_in_apart.py.")

    def test_no_test_file_imports_another(self):
        found = {(p, m.split(".")[0]) for p, tree in files().items() for n in ast.walk(tree) for m in imported(n) if m.startswith("test_")}
        self.assertEqual(found - LEFT, set(), "what test files share goes in a module that isn't a test: tests/inside.py (the server in this "
                         "process, and its fakes), signin.py (signing people in), setups.py (whole set-ups) or outside.py (the server from outside).")


if __name__ == "__main__":
    unittest.main()
