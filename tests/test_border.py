"""What only the hosted service needs (its start, the sign-in, analytics, the plugins, the database copy) isn't in this repo.
This keeps it so: there is no server/hosted/, nothing here imports it, and the server's code doesn't name the services behind it
(PostHog, Neon, Render). tests/data/border.json lists the places in server/ that still do: none, and the list only gets shorter.

A place is a function and what it names: "Bot._watch: DATABASE_URL". The code is read, never run, except that the web server
is loaded once by itself."""
import ast, glob, json, os, re, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = "tests/data/border.json"
SERVICE = re.compile(r"(?i:posthog|neon)|RENDER_|\bRender\b|onrender|DATABASE_URL")   # not "render", which the prompts do
WHAT_TO_DO = """
The start hands the core what it needs, as a function or a value (server/ARCHITECTURE.md, "The web server and the hosted side"),
and what only the hosted service needs stays out of this repo."""


def hosted(name):
    """Whether "server.hosted.start", or the same as a path, is in server/hosted/."""
    return (re.sub(r"\.py$", "", name.strip()).replace("/", ".") + ".").startswith("server.hosted.")


def files(*tops):
    """{path: its syntax tree} of the repo's Python files, or of those in some folders."""
    got = {}
    for p in sorted(p for top in tops or ("",) for p in glob.glob(os.path.join(ROOT, top, "**", "*.py"), recursive=True)):
        with open(p, encoding="utf-8") as f: got[os.path.relpath(p, ROOT).replace(os.sep, "/")] = ast.parse(f.read())
    return got


def imported(node, file):
    """The modules an import names: for "from a import b" also a.b."""
    if isinstance(node, ast.Import): return [a.name for a in node.names]
    if not isinstance(node, ast.ImportFrom): return []
    base = [node.module] if node.module else []
    if node.level: base = file.split("/")[:-node.level] + base   # from . import x
    return [".".join(base)] + [".".join(base + [a.name]) for a in node.names]


def walk(node, where=""):
    """(function, node) for all that's in a file. A docstring only says things, so it's left out."""
    for n in ast.iter_child_nodes(node):
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant): continue
        yield where or "(top)", n
        yield from walk(n, f"{where}.{n.name}".strip(".") if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else where)


def hosted_imports(tree, file="server/app.py"):
    """[(line, name)]: what a file imports of server/hosted/, also when a text names it, as for importlib or mock.patch."""
    got = []
    for _, n in walk(tree):
        names = [n.value] if isinstance(n, ast.Constant) and isinstance(n.value, str) else imported(n, file)
        got += [(n.lineno, x) for x in names if hosted(x)]
    return got


def services(tree):
    """[(line, place)]: where a file's code names PostHog, Neon or Render."""
    got = []
    for where, n in walk(tree):
        word = n.attr if isinstance(n, ast.Attribute) else n.id if isinstance(n, ast.Name) else n.value if isinstance(n, ast.Constant) else None
        if isinstance(word, str) and SERVICE.search(word): got.append((n.lineno, f"{where}: {SERVICE.search(word)[0] if ' ' in word else word}"))
    return got


class TestBorder(unittest.TestCase):
    def test_the_hosted_code_isnt_here(self):
        self.assertEqual(glob.glob(os.path.join(ROOT, "server", "hosted", "**", "*.py"), recursive=True), [], WHAT_TO_DO)

    def test_nothing_imports_it(self):
        found = [f"{f}:{line}: {x}" for f, tree in files().items() if f != "tests/test_border.py" for line, x in hosted_imports(tree, f)]
        self.assertEqual(found, [], WHAT_TO_DO)

    def test_the_server_names_no_hosted_service(self):
        with open(os.path.join(ROOT, RECORD), encoding="utf-8") as f: known = {(file, place) for file, places in json.load(f).items() for place in places}
        found = {(file, place): line for file, tree in files("server").items() for line, place in services(tree)}
        self.assertEqual([f"{file}:{line}: {place}" for (file, place), line in found.items() if (file, place) not in known], [], WHAT_TO_DO)
        self.assertEqual(sorted(known - set(found)), [], f"gone, which is good: take them out of {RECORD}")

    def test_the_web_server_loads_without_it(self):
        """Run, not read: importing the web server, with all of the core it needs, imports nothing of server/hosted/."""
        out = subprocess.run([sys.executable, "-c", "import sys, server.app; print(*sys.modules)"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertIn("server.bot", out.stdout.split(), out.stderr)
        self.assertEqual([m for m in out.stdout.split() if hosted(m)], [])


class TestTheCheckItself(unittest.TestCase):
    def test_each_way_to_import_it_is_found(self):
        for code, name in {"from server.hosted import persist": "server.hosted.persist", "def f():\n  import server.hosted.start as s": "server.hosted.start",
                           "from server import hosted": "server.hosted", "from .hosted import start": "server.hosted.start", "from . import hosted": "server.hosted",
                           "importlib.import_module('server.hosted.start')": "server.hosted.start", "run('server/hosted/start.py')": "server/hosted/start.py",
                           "mock.patch('server.hosted.analytics.capture')": "server.hosted.analytics.capture"}.items():
            with self.subTest(code): self.assertIn(name, [x for _, x in hosted_imports(ast.parse(code))])

    def test_what_isnt_an_import_of_it(self):
        self.assertEqual(hosted_imports(ast.parse('"""server/hosted/start.py"""\nfrom server.selfhosted import start\nfrom server import hosted2   # server.hosted')), [])

    def test_a_named_service_is_found(self):
        for code, place in {"import os\ndef f(): os.environ['DATABASE_URL']": "f: DATABASE_URL", "class A:\n  def f(self): self.send_to_posthog()": "A.f: send_to_posthog",
                            "x = f'to PostHog {1}'": "(top): PostHog"}.items():
            with self.subTest(code): self.assertEqual([p for _, p in services(ast.parse(code))], [place])
        self.assertEqual(services(ast.parse('"""PostHog"""\nprompts.render()   # Neon')), [])


if __name__ == "__main__": unittest.main()
