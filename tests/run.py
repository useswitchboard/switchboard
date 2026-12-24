"""Run the test suite fast: each test file in its own process, several at a time.

    python tests/run.py                  # every test_*.py in tests/ and tests/hosted/, 8 at a time
    python tests/run.py -j 4             # 4 at a time
    python tests/run.py test_cloud_chatgpt test_cloud_duet

Most of the time is end-to-end tests waiting on the server's real clocks (1 s ticks, settle and quiet periods),
so files in parallel cut the suite from about 4 minutes to under 1. Each file still runs its own tests in order,
as `unittest` would. The tests never get a real token: TELEGRAM_BOT_TOKEN is removed, as in CI."""
import argparse, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FOLDERS = (HERE, os.path.join(HERE, "hosted"))   # hosted: what only the hosted service needs, server/hosted/


def found():
    """{test module: the folder it's in}."""
    out = {}
    for folder in filter(os.path.isdir, FOLDERS):
        for f in os.listdir(folder):
            if not (f.startswith("test_") and f.endswith(".py")): continue
            if f[:-3] in out: sys.exit(f"two test files are called {f}: only one of them would run")
            out[f[:-3]] = folder
    return out


def run(name, folder):
    env = {k: v for k, v in os.environ.items() if k != "TELEGRAM_BOT_TOKEN"}
    env["PYTHONPATH"] = os.pathsep.join(p for p in (ROOT, HERE, env.get("PYTHONPATH")) if p)   # server/, and what tests share
    t0 = time.time()
    p = subprocess.run([sys.executable, "-m", "unittest", name], cwd=folder, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    ran = next((l.split()[1] for l in p.stdout.splitlines() if l.startswith("Ran ")), "0")
    return name, p.returncode, int(ran), time.time() - t0, p.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-j", "--jobs", type=int, default=8)
    ap.add_argument("-v", "--verbose", action="store_true", help="print every file's output, not only failures'")
    ap.add_argument("files", nargs="*", help="test modules (default: all of them)")
    a = ap.parse_args()
    where = found()
    names = [f[:-3] if f.endswith(".py") else f for f in map(os.path.basename, a.files)] or sorted(
        where, key=lambda n: -os.path.getsize(os.path.join(where[n], n + ".py")))   # big files first: they take longest
    t0, failed, total = time.time(), [], 0
    with ThreadPoolExecutor(max(1, a.jobs)) as ex:
        for name, rc, ran, secs, out in ex.map(run, names, [where.get(n, HERE) for n in names]):
            total += ran
            print(f"{'ok  ' if rc == 0 else 'FAIL'} {name} ({ran} tests, {secs:.0f}s)", flush=True)
            if rc or a.verbose: print(out)
            if rc: failed.append(name)
    print(f"\nRan {total} tests in {len(names)} files in {time.time() - t0:.0f}s")
    if failed: print("FAILED:", " ".join(failed)); sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
