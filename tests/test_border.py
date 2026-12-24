"""The core (the web server, messaging, the agents, the connector) and the hosted parts (server/hosted/, and whatever
names PostHog, Neon or Render) are to come apart. The hosted parts use the core, never the other way round. tests/data/border.json
lists the places in the core's code that still do, and this compares it with the code: no new place slips in, and the list
only gets shorter. It's kept by hand.

A place is a function and what it uses: "Bot._watch: persist.save_now", and for a second one there "... #2". The code is
read, never run, except that the web server is loaded once by itself."""
import ast, collections, glob, json, os, re, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = "tests/data/border.json"
SERVICE = re.compile(r"(?i:posthog|neon)|RENDER_|\bRender\b|onrender|DATABASE_URL")   # not "render", which the prompts do
DEF = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
Place = collections.namedtuple("Place", "file line text")


def hosted(name):
    """Whether "server.hosted.account.oauth.OAuth" is in a hosted part: anything in server/hosted/."""
    return (name + ".").startswith("server.hosted.")


def module(file): return re.sub(r"(/__init__)?\.py$", "", file).replace("/", ".")


def imports(node, file):
    """{the name an import gives: all of what it stands for}."""
    if isinstance(node, ast.Import): return {a.asname or a.name: a.name for a in node.names}
    base = node.module or ""
    if node.level:   # from . import x
        up = module(file).split(".") + ["x"] * file.endswith("/__init__.py")
        base = ".".join(up[:-node.level] + [base] * bool(base))
    return {a.asname or a.name: f"{base}.{a.name}" for a in node.names}


def dotted(node):
    """"a.b.c" for the expression a.b.c, else ""."""
    if isinstance(node, ast.Name): return node.id
    left = dotted(node.value) if isinstance(node, ast.Attribute) else ""
    return left and f"{left}.{node.attr}"


def own(fn):
    """A function's own names, which hide the file's: its parameters and what it assigns."""
    a = fn.args; names, shared = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x}, set()
    todo = fn.body[:] if isinstance(fn.body, list) else [fn.body]
    while todo:
        n = todo.pop()
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store): names.add(n.id)
        if isinstance(n, ast.Global): shared |= set(n.names)
        if not isinstance(n, (*DEF, ast.Lambda)): todo += ast.iter_child_nodes(n)   # what's in there is its own
    return names - shared


class Code:
    def __init__(self, root):
        self.trees = {}
        for p in sorted(glob.glob(os.path.join(root, "server", "**", "*.py"), recursive=True)):
            with open(p, encoding="utf-8") as f: self.trees[os.path.relpath(p, root).replace(os.sep, "/")] = ast.parse(f.read())
        self.names = {module(file): {} for file in self.trees}   # {module: {a name in it: what it stands for}}
        for file, tree in self.trees.items():
            for n in ast.walk(tree):
                if isinstance(n, (ast.Import, ast.ImportFrom)): self.names[module(file)].update(imports(n, file))
        self.made = set()   # the names the hosted start gives what it makes, AUTH and the like: a use of one, however it's reached
        for file, tree in self.trees.items():
            for n in tree.body + [x for n in tree.body if isinstance(n, (ast.If, ast.Try)) for x in ast.walk(n)]:
                if not isinstance(n, ast.Assign): continue
                got = [t.id for t in n.targets if isinstance(t, ast.Name)]
                if file == "server/hosted/start.py": self.made.update(got); continue
                full = self.full(file, dotted(n.value.func if isinstance(n.value, ast.Call) else n.value))
                if hosted(full): self.names[module(file)].update(dict.fromkeys(got, full))   # what a file makes of a hosted part

    def full(self, file, name):
        """What a name in a file stands for: "app.analytics.capture" -> "server.hosted.analytics.capture"."""
        full = f"{module(file)}.{name}"
        for _ in range(20):   # from file to file, until none of them has it from elsewhere
            step = None if hosted(full) else next((
                (m, k) for m in self.names if full.startswith(m + ".") for k in self.names[m]
                if (full + ".").startswith(f"{m}.{k}.") and self.names[m][k] != f"{m}.{k}"), None)
            if not step: break
            full = self.names[step[0]][step[1]] + full[len(".".join(step)):]
        return full

    def uses(self, file, node, where="", hidden=frozenset()):
        """(line, function, what it uses) of a file's uses of a hosted part."""
        for n in ast.iter_child_nodes(node):
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant): continue   # a docstring only says things
            at = (n.lineno, where or "(top)") if hasattr(n, "lineno") else ()
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                yield from ((*at, f"import {full}") for full in (self.full(file, k) for k in imports(n, file)) if hosted(full))
                continue
            name = dotted(n)
            if name:
                full = "" if name.split(".")[0] in hidden else self.full(file, name)
                if hosted(full): yield (*at, name); continue
            word = n.attr if isinstance(n, ast.Attribute) else n.id if isinstance(n, ast.Name) else n.value if isinstance(n, ast.Constant) else None
            if isinstance(word, str):
                if word in self.made and not isinstance(n, ast.Name): yield (*at, word)   # however it got there
                elif hosted(module(word.strip())): yield (*at, word)   # a module by its name or path, as a text
                elif SERVICE.search(word): yield (*at, SERVICE.search(word)[0] if " " in word else word)
            deeper = hidden | own(n) if isinstance(n, (*DEF[:2], ast.Lambda)) else hidden
            yield from self.uses(file, n, f"{where}.{n.name}".strip(".") if isinstance(n, DEF) else where, deeper)

    def places(self):
        out = []
        for file, tree in self.trees.items():
            seen = collections.Counter()
            for line, where, what in [] if hosted(module(file)) else self.uses(file, tree):
                text = f"{where}: {what}"; seen[text] += 1; out.append(Place(file, line, text + (f" #{seen[text]}" if seen[text] > 1 else "")))
        return out


def check(root, record):
    """What's wrong, a line for each: a place that isn't in the record {file: [place]}, or one there that's gone."""
    found = Code(root).places(); known = {(f, t) for f, texts in record.items() for t in texts}
    return [f"{p.file}:{p.line}: new: {p.text}" for p in found if (p.file, p.text) not in known] + \
           [f"{f}: gone: {t}" for f, t in sorted(known - {(p.file, p.text) for p in found})]


WHAT_TO_DO = f"""

new: the core uses a hosted part in a place where it didn't. Leave that to the hosted side: its start, server/hosted/start.py,
hands the core what it needs, as a function or a value (the way a bot gets creator_fn and on_ready). If you only moved or renamed code that's
in {RECORD}, change its entry there.
gone: good. Take that entry out of {RECORD}, so it can't come back."""


class TestBorder(unittest.TestCase):
    def test_the_core_uses_the_hosted_parts_only_where_it_did(self):
        with open(os.path.join(ROOT, RECORD), encoding="utf-8") as f: wrong = check(ROOT, json.load(f))
        if wrong: self.fail("the border between the core and the hosted parts moved:\n" + "\n".join(wrong) + WHAT_TO_DO)

    def test_the_web_server_loads_without_them(self):
        """Run, not read: importing the web server, with all of the core it needs, imports no hosted part."""
        out = subprocess.run([sys.executable, "-c", "import sys, server.app; print(*sys.modules)"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertIn("server.bot", out.stdout.split(), out.stderr)
        self.assertEqual([m for m in out.stdout.split() if hosted(m)], [])

    def test_run_as_a_program_it_only_starts_the_hosted_server(self):
        """`python3 server/app.py`: nothing of server/ is loaded before the hosted start, which first sets the address the rest
        reads as it's imported, and app.py isn't loaded a second time, as the main program."""
        code = ("import atexit, runpy, sys, types; start = types.ModuleType('server.hosted.start'); sys.modules[start.__name__] = start\n"
                "start.main = lambda: None; atexit.register(lambda: print(*sys.modules)); runpy.run_path('server/app.py', run_name='__main__')")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual([m for m in out.stdout.split() if m.startswith("server")], ["server.hosted.start"], out.stderr)


class TestTheCheckItself(unittest.TestCase):
    """On a made-up server."""
    FILES = {"app.py": "from server.hosted import analytics\n", "hosted/account/oauth.py": "class OAuth: pass\n",
             "hosted/persist.py": "from server.hosted import analytics\ndef save(): analytics.capture()\n", "hosted/analytics.py": "HOST = 'https://posthog.test'\n",
             "hosted/start.py": "from server.hosted import analytics\nfrom server.hosted.account.oauth import OAuth\nfrom server.bot import Bot\n\nAUTH = OAuth()\n\n"
                                "def go():\n    AUTH.a()\n    analytics.capture()\n"}

    def places(self, bot, **more):
        with tempfile.TemporaryDirectory() as root:
            for name, text in {**self.FILES, "bot.py": bot, **{k + ".py": v for k, v in more.items()}}.items():
                p = os.path.join(root, "server", name); os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f: f.write(text)
            return [(p.file[7:], p.line, p.text) for p in Code(root).places()]

    def bot(self, bot, **more): return [(line, text) for file, line, text in self.places(bot, **more) if file == "bot.py"]

    def test_the_hosted_parts_may_use_each_other_and_the_web_server_none(self):
        self.assertEqual(self.places(""), [("app.py", 1, "(top): import server.hosted.analytics")])

    def test_each_way_to_reach_a_hosted_part(self):
        for bot, want in {
            "from server.hosted import analytics as a\nclass Bot:\n  def f(self):\n    a.capture(); a.capture()":
                [(1, "(top): import server.hosted.analytics"), (4, "Bot.f: a.capture"), (4, "Bot.f: a.capture #2")],
            "import server.hosted.persist\nserver.hosted.persist.save()": [(1, "(top): import server.hosted.persist"), (2, "(top): server.hosted.persist.save")],
            "from .hosted.persist import save\nx = [lambda: save()]": [(1, "(top): import server.hosted.persist.save"), (2, "(top): save")],
            "def f():\n  from .hosted import start\n  start.go()": [(2, "f: import server.hosted.start"), (3, "f: start.go")],
            "from server.hosted.start import AUTH\nfrom server.hosted import plugins\nAUTH.a()": [
                (1, "(top): import server.hosted.start.AUTH"), (2, "(top): import server.hosted.plugins"), (3, "(top): AUTH.a")],
            "from server import app\napp.analytics.capture()": [(2, "(top): app.analytics.capture")],   # through another file of the core
            "def f(x): x.y().AUTH.a()": [(1, "f: AUTH")],
            "from server.hosted import analytics\ndef f():\n  g = lambda analytics: analytics.x()\n  analytics.capture()": [
                (1, "(top): import server.hosted.analytics"), (4, "f: analytics.capture")],
            "import importlib\nimportlib.import_module('server.hosted.account.oauth')": [(2, "(top): server.hosted.account.oauth")],
            "import os\nos.environ['DATABASE_URL']; send_to_posthog = f'to PostHog {1}'": [
                (2, "(top): DATABASE_URL"), (2, "(top): send_to_posthog"), (2, "(top): PostHog")],
        }.items():
            with self.subTest(bot): self.assertEqual(self.bot(bot), want)

    def test_what_isnt_a_use(self):
        self.assertEqual(self.bot('"""PostHog, and server/hosted/account/oauth.py."""\nfrom server import other, hosted2   # Neon\nother.analytics(); prompts.render()\n'
                                  'def f(analytics): analytics.capture()\ndef g():\n  persist = 1\n  return persist', other="", hosted2=""), [])

    def test_new_and_gone(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "server"))
            with open(os.path.join(root, "server", "bot.py"), "w", encoding="utf-8") as f: f.write("from server.hosted import analytics\n\ndef f(): analytics.capture()\n")
            self.assertEqual(check(root, {"server/bot.py": ["(top): import server.hosted.analytics", "f: analytics.flush"]}),
                             ["server/bot.py:3: new: f: analytics.capture", "server/bot.py: gone: f: analytics.flush"])


if __name__ == "__main__": unittest.main()
