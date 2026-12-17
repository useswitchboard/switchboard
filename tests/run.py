"""Run the test suite fast: each test file in its own process, several at a time.

    python tests/run.py                  # every tests/test_*.py, 8 at a time
    python tests/run.py -j 4             # 4 at a time
    python tests/run.py test_cloud_chatgpt test_cloud_duet

Most of the time is end-to-end tests waiting on the server's real clocks (1 s ticks, settle and quiet periods),
so files in parallel cut the suite from about 4 minutes to under 1. Each file still runs its own tests in order,
as `unittest` would. The tests never get a real token: TELEGRAM_BOT_TOKEN is removed, as in CI."""
import argparse, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def run(name):
    env = {k: v for k, v in os.environ.items() if k != "TELEGRAM_BOT_TOKEN"}
    env["PYTHONPATH"] = os.pathsep.join(p for p in (ROOT, env.get("PYTHONPATH")) if p)   # some files import switchboard/
    t0 = time.time()
    p = subprocess.run([sys.executable, "-m", "unittest", name], cwd=HERE, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    ran = next((l.split()[1] for l in p.stdout.splitlines() if l.startswith("Ran ")), "0")
    return name, p.returncode, int(ran), time.time() - t0, p.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-j", "--jobs", type=int, default=8)
    ap.add_argument("-v", "--verbose", action="store_true", help="print every file's output, not only failures'")
    ap.add_argument("files", nargs="*", help="test modules (default: every tests/test_*.py)")
    a = ap.parse_args()
    names = [f[:-3] if f.endswith(".py") else f for f in a.files] or sorted(
        (f[:-3] for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py")),
        key=lambda n: -os.path.getsize(os.path.join(HERE, n + ".py")))   # big files first: they take longest
    t0, failed, total = time.time(), [], 0
    with ThreadPoolExecutor(max(1, a.jobs)) as ex:
        for name, rc, ran, secs, out in ex.map(run, names):
            total += ran
            print(f"{'ok  ' if rc == 0 else 'FAIL'} {name} ({ran} tests, {secs:.0f}s)", flush=True)
            if rc or a.verbose: print(out)
            if rc: failed.append(name)
    print(f"\nRan {total} tests in {len(names)} files in {time.time() - t0:.0f}s")
    if failed: print("FAILED:", " ".join(failed)); sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
