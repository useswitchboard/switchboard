"""What test files share is in modules that aren't tests, never in another test file."""
import ast, glob, os, unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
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


class TestSignInApart(unittest.TestCase):
    def test_no_test_file_imports_another(self):
        found = {(p, m.split(".")[0]) for p, tree in files().items() for n in ast.walk(tree) for m in imported(n) if m.startswith("test_")}
        self.assertEqual(found - LEFT, set(), "what test files share goes in a module that isn't a test: tests/inside.py (the server in this "
                         "process, and its fakes), setups.py (whole set-ups) or outside.py (the server from outside).")


if __name__ == "__main__":
    unittest.main()
