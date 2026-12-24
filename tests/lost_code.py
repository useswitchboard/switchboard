"""Would a test notice if a statement got lost, say while code moves between files? That a test runs a line doesn't mean it
checks it. So this deletes the server's statements one at a time, in a temporary copy, and runs the test files that run
each one: a call, or an assignment to an attribute or an item (logging is left out). It only runs by hand:

    python3 tests/lost_code.py                                # every file in the record
    python3 tests/lost_code.py server/app.py                  # one file (or several)
    python3 tests/lost_code.py server/app.py:430-480 -j 2     # some of its lines, two at a time
    python3 tests/lost_code.py --public                       # with the public tests only, as if the hosted folders were gone

What no test notices is either in the record, tests/data/lost-code.json, with the reason why that's fine, or a gap: write a
test, or add it to the record. Stopped, it goes on where it was the next time, as long as the server and that test file
are the same."""
import argparse, ast, collections, concurrent.futures, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join("tests", "data", "lost-code.json")
HOSTED = ("server/hosted/", "tests/hosted/", "review/")   # what only the hosted service needs: CI's public job deletes it, too
SKIP = {"test_relay_mcp", "test_ai_runner"}   # unreliable when the computer is busy; about the AI tests' runner
LOGGING = re.compile(r"(\w+\.)*_?(log|say|print)\(")
Statement = collections.namedtuple("Statement", "file line text start end")   # start, end: where it is in the file's bytes
RAN = '''def ran(n, seen=set()):
    if n not in seen:
        seen.add(n)
        with open(%r, "a") as f: f.write(f"{n}\\n")
'''


# ---------------------------------------------------------------- the code
def statements(file, src):
    """The statements of a file (its bytes) to delete. text names one by the function it's in, so what's around it can change
    ("Kept.put: self.known[h, s] = got"); a function's second one with the same text ends in "#2"."""
    at, found, seen = [0], [], collections.Counter()
    def walk(node, where=""):
        for n in ast.iter_child_nodes(node):
            yield n, where
            yield from walk(n, f"{where}.{n.name}".strip(".") if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else where)
    for ln in src.splitlines(True): at.append(at[-1] + len(ln))
    for n, where in walk(ast.parse(src)):
        to = n.targets[0] if isinstance(n, ast.Assign) else n.target if isinstance(n, ast.AugAssign) else None
        call = isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
        if call or isinstance(n, ast.Delete) or all(isinstance(t, (ast.Attribute, ast.Subscript)) for t in (to.elts if isinstance(to, ast.Tuple) else [to])):
            start, end = at[n.lineno - 1] + n.col_offset, at[n.end_lineno - 1] + n.end_col_offset
            text = " ".join(src[start:end].decode().split())[:160]
            if not LOGGING.match(text): found.append((start, end, n.lineno, f"{where}: {text}" if where else text))
    out = []
    for start, end, line, text in sorted(found):
        seen[text] += 1
        out.append(Statement(file, line, text + (f" #{seen[text]}" if seen[text] > 1 else ""), start, end))
    return out


def without(src, s): return src[:s.start] + b"pass" + src[s.end:]


def marked(src, numbered, path):
    """The source, where each statement [(number, statement)] first says that it runs, in the file at path."""
    body = ast.parse(src).body; first = next((n for n in body[bool(ast.get_docstring(ast.parse(src))):] if getattr(n, "module", "") != "__future__"), None)
    for i, s in reversed(numbered): src = src[:s.start] + b"_ran(%d); " % i + src[s.start:]
    if not first: return src
    lines = src.splitlines(True); n = min([first.lineno] + [d.lineno for d in getattr(first, "decorator_list", [])]) - 1
    return b"".join(lines[:n]) + f"_ran = {{}}; exec({RAN % path!r}, _ran); _ran = _ran['ran']\n".encode() + b"".join(lines[n:])


def tree(root):
    """The files the tests need: {path: bytes}."""
    paths = [f for f in os.listdir(root) if os.path.isfile(os.path.join(root, f))]
    for top in ("server", "tests", "review", "docs"):
        for d, dirs, files in os.walk(os.path.join(root, top)):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            paths += [os.path.relpath(os.path.join(d, f), root) for f in files]
    out = {}
    for p in sorted(paths):
        with open(os.path.join(root, p), "rb") as f: out[p.replace(os.sep, "/")] = f.read()
    return out


def write(folder, files):
    for p, data in files.items():
        p = os.path.join(folder, p); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(data)


# ---------------------------------------------------------------- running tests
class Tests:
    """Runs test files, each in a process group of its own, so stop() ends the servers they start, too."""
    def __init__(self): self.live, self.lock, self.stopped = set(), threading.Lock(), False

    def passes(self, folder, name, limit=600):
        """name: "test_x" in tests/, or "hosted/test_x"."""
        env = {k: v for k, v in os.environ.items() if k != "TELEGRAM_BOT_TOKEN"}
        env.update(PYTHONPATH=os.pathsep.join((folder, os.path.join(folder, "tests"))), PYTHONDONTWRITEBYTECODE="1", TMPDIR=os.path.join(folder, "tmp")); os.makedirs(env["TMPDIR"], exist_ok=True)
        with self.lock:
            if self.stopped: raise KeyboardInterrupt
            p = subprocess.Popen([sys.executable, "-m", "unittest", "-f", os.path.basename(name)], cwd=os.path.join(folder, "tests", os.path.dirname(name)), env=env, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.live.add(p)
        try: good = p.wait(limit) == 0
        except subprocess.TimeoutExpired: good = False
        with self.lock: self.live.discard(p); self.end(p)
        if self.stopped: raise KeyboardInterrupt   # it was ended, so it says nothing
        shutil.rmtree(env["TMPDIR"], ignore_errors=True)
        return good

    @staticmethod
    def end(p):
        try: os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass   # nothing of it is left
        p.wait()

    def stop(self):
        with self.lock:
            self.stopped = True
            for p in self.live: self.end(p)


class Kept:
    """What's known from before: {(test file's hash, statement or ""): result}, a line each in a file."""
    def __init__(self, path, current):
        self.path, self.lock, self.known = path, threading.Lock(), {}
        try:
            with open(path, encoding="utf-8") as f: old = [json.loads(ln) for ln in f if ln.endswith("\n")]
        except OSError: old = []
        self.known = {(h, s): got for h, s, got in old if h in current}
        with open(path, "w", encoding="utf-8") as f: f.writelines(json.dumps([*k, v]) + "\n" for k, v in self.known.items())

    def get(self, h, s=""): return self.known.get((h, s))

    def put(self, h, s, got):
        with self.lock, open(self.path, "a", encoding="utf-8") as f: self.known[h, s] = got; f.write(json.dumps([h, s, got]) + "\n")


def check(root, wanted, jobs, kept_in, say=print, public=False):
    """Delete each wanted statement ([(file, first line, last line)]) that isn't in the record, and run its tests (public: without
    the hosted folders).
    Returns ([(statement, how many test files run it)] nobody noticed, the record's entries that aren't in the code)."""
    files, tests = tree(root), Tests()
    if public: files = {p: d for p, d in files.items() if not p.startswith(HOSTED)}
    record = json.loads(files.get(RECORD.replace(os.sep, "/"), b"{}"))
    todo, gone = [], []; wanted = [(file, *lines) for file, *lines in wanted if file in files or file in record]
    for file, first, last in wanted:
        found, known = statements(file, files[file]) if file in files else [], record.get(file, {})
        todo += [s for s in found if s.text not in known and first <= s.line <= last]
        gone += [(file, text) for text in known if text not in {s.text for s in found}]
    moved = {text for _, text in gone}   # in the record under the file it was in before
    names = sorted(p[6:-3] for p in files if re.fullmatch(r"tests/(hosted/)?test_\w+\.py", p) and os.path.basename(p)[:-3] not in SKIP)
    shared = hashlib.sha256(repr([sys.version, [(p, d) for p, d in files.items() if p.startswith(("server/", "review/", "tests/")) and p[6:-3] not in names and p != RECORD]]).encode()).hexdigest()
    hashes = {n: hashlib.sha256(shared.encode() + files[f"tests/{n}.py"]).hexdigest()[:24] for n in names}
    kept = Kept(kept_in, set(hashes.values())); work = tempfile.mkdtemp(prefix="lost-code-"); folders = threading.local()

    def runs(name):
        """Which statements the test file runs, of these files and the record's (so the next time knows), and how long it takes."""
        got = kept.get(hashes[name])
        if got and set(got["files"]) >= {w[0] for w in wanted}: return got
        folder, new, ids, of = os.path.join(work, name), dict(files), [], sorted({w[0] for w in wanted} | set(record) | set(got["files"] if got else ()))
        for file in of:
            if file not in files: continue   # only in the record
            numbered = list(enumerate(statements(file, files[file]), len(ids))); ids += [f"{file} {s.text}" for _, s in numbered]
            new[file] = marked(files[file], numbered, os.path.join(folder, "ran"))
        for _ in range(2):
            write(folder, new); t0 = time.time()
            if tests.passes(folder, name): break
        else: raise SystemExit(f"{name} fails as it is: no answer from it. Fix it first.")
        got = {"s": round(time.time() - t0, 1), "files": of, "ran": []}
        if os.path.exists(os.path.join(folder, "ran")):
            with open(os.path.join(folder, "ran")) as f: got["ran"] = sorted({ids[int(n)] for n in f})
        shutil.rmtree(folder); kept.put(hashes[name], "", got)
        return got

    def noticed(s):
        """The test file that fails twice without the statement, or None. The quick ones go first."""
        key = f"{s.file} {s.text}"; mine = sorted((n for n in names if key in ran[n]), key=lambda n: took[n])
        if any(kept.get(hashes[n], key) for n in mine): return True
        if not hasattr(folders, "own"): folders.own = tempfile.mkdtemp(dir=work); write(folders.own, files)
        write(folders.own, {s.file: without(files[s.file], s)})
        try:
            for n in mine:
                if kept.get(hashes[n], key) is not None: continue
                fails = not any(tests.passes(folders.own, n, 60 + 4 * took[n]) for _ in range(2))
                kept.put(hashes[n], key, fails)
                if fails: return True
        finally: write(folders.own, {s.file: files[s.file]})

    ex = concurrent.futures.ThreadPoolExecutor(jobs)
    try:
        say(f"{len(todo)} statements to try. First, which of them each of the {len(names)} test files runs…")
        got = dict(zip(names, ex.map(runs, names))); ran, took = {n: set(g["ran"]) for n, g in got.items()}, {n: g["s"] for n, g in got.items()}
        before = sum(any(kept.get(hashes[n], f"{s.file} {s.text}") for n in names) for s in todo)   # known from the last time
        lost, last = [], time.time(); began = last; asked = {ex.submit(noticed, s): s for s in todo}
        for i, f in enumerate(concurrent.futures.as_completed(asked), 1):
            s = asked[f]
            if not f.result():
                lost.append((s, sum(f"{s.file} {s.text}" in ran[n] for n in names)))
                say(f"  not noticed: {s.file}:{s.line}  {s.text}")
            if time.time() - last > 60:
                last = time.time(); say(f"{i} of {len(todo)} tried, {len(lost)} not noticed, about {(last - began) / max(1, i - before) * (len(todo) - i) / 60:.0f} min left")
        return sorted(lost), gone, moved
    finally:
        tests.stop(); ex.shutdown(cancel_futures=True); shutil.rmtree(work, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", "--jobs", type=int, default=3, help="test files running at once (3)")
    ap.add_argument("--public", action="store_true", help="the public tests only, without " + ", ".join(HOSTED))
    ap.add_argument("files", nargs="*", help="server files, or some lines of one: server/app.py:430-480 (default: every file in the record)")
    a = ap.parse_args(); wanted = []
    if not a.files:
        with open(os.path.join(ROOT, RECORD), encoding="utf-8") as f: a.files = [x for x in json.load(f) if not (a.public and x.startswith(HOSTED))]
    for f in a.files:
        file, _, lines = f.partition(":"); first, _, last = lines.partition("-")
        wanted.append((os.path.relpath(os.path.abspath(file), ROOT).replace(os.sep, "/") if os.path.exists(file) else file, int(first or 1), int(last or first or 10 ** 9)))
    for sig in (signal.SIGTERM, signal.SIGHUP): signal.signal(sig, lambda *_: sys.exit("stopped"))
    os.nice(10)   # whatever else the computer does goes first
    kept_in = os.path.join(tempfile.gettempdir(), f"switchboard-lost-code-{hashlib.sha256(ROOT.encode()).hexdigest()[:8]}{'-public' * a.public}.jsonl")
    print(f"What's known is kept in {kept_in}", flush=True)
    try: lost, gone, moved = check(ROOT, wanted, max(1, a.jobs), kept_in, lambda x: print(x, flush=True), a.public)
    except KeyboardInterrupt: sys.exit("stopped: the same command goes on from here")
    print(f"\n{len(lost)} that no test notices" + (":" if lost else ", other than those in the record"))
    for s, n in lost:
        print(f"  {s.file}:{s.line}  {s.text}\n      " + ("in the record under another file: change its file there" if s.text in moved else f"{n} test files run it" if n else "no test runs it"))
    if gone: print(f"\n{len(gone)} in the record ({RECORD}) that aren't in the code any more:")
    for file, text in gone: print(f"  {file}  {text}")
    sys.exit(1 if lost or gone else 0)


if __name__ == "__main__": main()
