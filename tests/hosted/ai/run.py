"""AI decision tests: a real Claude gets today's tools and guides from a local server with the tests' fake Telegram, and
each scenario checks what it did.

    python3 tests/hosted/ai/run.py                              # every scenario, 3 runs each, on Sonnet
    python3 tests/hosted/ai/run.py group stop --runs 10         # only these, ten runs each
    python3 tests/hosted/ai/run.py --model haiku --runs 1
    python3 tests/hosted/ai/run.py --list

It runs the `claude` command line with your own login (or ANTHROPIC_API_KEY), so it uses your plan or your money: about
$0.02 to $0.07 a run on Sonnet, and under $0.01 on Haiku. tests/run.py and CI never start it. No real bot, Telegram account or Switchboard server is involved.

Every run ends as passed, failed, or couldn't run (no login, a usage limit, the server didn't start…), which counts as
neither. Exit code: 0 when every scenario met its pass mark, 1 when one didn't, 2 when some runs couldn't run."""
import argparse, json, os, shutil, signal, statistics, subprocess, sys, tempfile, time, traceback
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
from agent import GUIDE_LIMIT, Agent   # noqa: E402
from scenarios import SCENARIOS   # noqa: E402
from world import CouldNotRun, NotStarted, World, local_only   # noqa: E402

PASSED, FAILED, COULDNT = "passed", "failed", "couldn't run"
LIVE, STOP = set(), []   # the runs that are going on, and why no more are started


# ---------------------------------------------------------------- one run, in a process of its own

def play(name, a):
    """One run of one scenario. The server lives in this process and takes its environment over."""
    mine, t0, world, agent, problem = dict(os.environ), time.time(), None, None, None
    local_only()
    try:
        world = World(a.patience)
        if SCENARIOS[name].before: SCENARIOS[name].before(world)
        t0 = time.time()
        agent = world.agent = Agent(world, a.model, a.budget, mine, a.claude, a.guide_limit)
        SCENARIOS[name].play(world)
    except NotStarted: pass
    except CouldNotRun as e: problem = str(e)
    except FileNotFoundError as e: problem = f"no such command: {e.filename}" if not agent else traceback.format_exc(limit=3)
    except Exception: problem = "the test itself broke: " + traceback.format_exc(limit=3)
    seconds = round(time.time() - t0, 1)
    failed = [c for c in (world.checks if world else []) if not c["ok"]]
    if agent:
        agent.finish(); problem = agent.problem(passed=not failed and not problem) or problem
        if agent.over_budget(): failed.append({"what": f"it stays within ${a.budget} (it was stopped there)", "never": False})
        shutil.rmtree(agent.folder, ignore_errors=True)
    if world: shutil.rmtree(world.app.CLOUD_DIR, ignore_errors=True)
    broken = [c for c in failed if c["never"]]
    # a rule that was broken counts, even in a run that couldn't be finished
    outcome = FAILED if broken else COULDNT if problem else FAILED if failed else PASSED
    return {"scenario": name, "model": a.model, "outcome": outcome, "problem": problem, "seconds": seconds,
            "failed": [("MUST NEVER HAPPEN, broken: " if c["never"] else "") + c["what"] for c in failed], "broke_a_rule": bool(broken),
            "cost": agent.cost() if agent else None, "turns": len(agent.turns) if agent else 0, "session": agent.about() if agent else None,
            "claude": agent.said if agent else [],
            "telegram": [{"chat": p.get("chat_id"), "method": m, "text": p.get("text") or p.get("rich_message") or p.get("description")}
                         for b, m, p in (world.tg.calls if world else []) if b == "4001" and p.get("chat_id") and m != "sendChatAction"]}


# ---------------------------------------------------------------- all runs

def end(p):
    """Nothing a run started stays: not its Claude, nor the stand-in tools."""
    try: os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError): pass


def run_one(name, n, a):
    """One run, in a process of its own, and its result."""
    out = os.path.join(a.out, f"{name}-{n}.json")
    lost = {"scenario": name, "model": a.model, "outcome": COULDNT, "seconds": None, "failed": [], "broke_a_rule": False,
            "cost": None, "turns": 0, "claude": [], "telegram": [], "file": out}
    if STOP: return dict(lost, problem="not started: " + STOP[0])
    command = [sys.executable, os.path.join(HERE, "run.py"), "--one", name, "--write", out, "--model", a.model,
               "--budget", str(a.budget), "--patience", str(a.patience), "--claude", a.claude, "--guide-limit", str(a.guide_limit)]
    with open(out[:-5] + ".log", "w") as log:   # the server's log
        p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        LIVE.add(p)
        try: p.wait(a.timeout); why = f"it ended with exit code {p.returncode}"
        except subprocess.TimeoutExpired: why = f"it took over {a.timeout} s"
        finally: end(p); p.wait(); LIVE.discard(p)
    try:
        with open(out) as f: r = dict(json.load(f), file=out)
    except (OSError, ValueError): r = dict(lost, problem=f"{why}: see {out[:-5]}.log")
    if str(r["problem"]).startswith("STOPPED FOR SAFETY"): STOP.append(r["problem"])   # the next run would be no safer
    print(f"  {name} {n}: {r['outcome']}" + (f" ({r['seconds']:.0f} s)" if r["seconds"] else ""), flush=True)
    return r


def verdict(never, runs):
    """Whether a scenario's runs meet its pass mark: a rule may never be broken, and anything else may go wrong in one
    run in ten."""
    judged = [r for r in runs if r["outcome"] != COULDNT]
    failed = [r for r in judged if r["outcome"] == FAILED]
    if any(r["broke_a_rule"] for r in failed): return "BROKE A RULE"
    if len(failed) * 10 > len(judged): return "below 9 in 10" + (" (run it 10 times to be sure)" if len(judged) < 10 and len(failed) == 1 else "")
    if not judged: return "couldn't run"
    return "ok"


def money(dollars): return f"${dollars:.2f}" if dollars >= 0.1 else f"${dollars:.3f}"


def table(results, names):
    """The results, one line per scenario; whether every one is ok."""
    rows, ok = [], True
    for name in names:
        runs = [r for r in results if r["scenario"] == name]
        judged = [r for r in runs if r["outcome"] != COULDNT]
        v = verdict(SCENARIOS[name].never, runs); ok &= v in ("ok", "couldn't run")
        costs = [r["cost"] for r in runs if r["cost"] is not None]
        rows.append((name, f"{sum(r['outcome'] == PASSED for r in judged)}/{len(judged)}", str(len(runs) - len(judged) or ""),
                     f"{statistics.median(r['seconds'] for r in judged):.0f} s" if judged else "", money(sum(costs)) if costs else "?", v))
    rows.insert(0, ("scenario", "passed", "couldn't run", "time", "cost", "pass mark"))
    width = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, width)).rstrip() for r in rows), ok


def story(r, longest=400):
    """What happened in a run that didn't pass: why, then Claude's calls and words, then what reached Telegram."""
    cut = lambda t: (t if len(t) <= longest else t[:longest] + " …").replace("\n", "\n         ")
    lines = [f"{r['scenario']}: {r['outcome']}"] + ["  - " + ("not true: " if not w.startswith("MUST") else "") + w for w in r["failed"]]
    if r["problem"]: lines.append("  - " + r["problem"].strip())
    if r["outcome"] == FAILED:
        lines += [f"  {e['t']:>5} {e['what']} {cut(e['text'])}" for e in r["claude"] if e["what"] != "got" or not e["text"].startswith("APP ")]
        lines += [f"  Telegram, chat {m['chat']}: {cut(str(m['text']))}" for m in r["telegram"] if m["text"]]
    return "\n".join(lines + ["  Everything: " + r["file"]])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", metavar="scenario", help="names from --list (default: all of them)")
    ap.add_argument("--list", action="store_true", help="show the scenarios")
    ap.add_argument("--model", default="sonnet", help="the model for claude (default: sonnet)")
    ap.add_argument("--runs", type=int, default=3, help="runs per scenario: 3 for a pull request (the default), 10 before a deploy")
    ap.add_argument("-j", "--jobs", type=int, default=4, help="runs at once (default: 4)")
    ap.add_argument("--budget", type=float, default=0.6, help="the most one run may cost, in dollars (default: 0.6)")
    ap.add_argument("--timeout", type=int, default=420, help="the most one run may take, in seconds (default: 420)")
    ap.add_argument("--out", help="folder for each run's calls, messages and log (default: a new temporary one)")
    ap.add_argument("--claude", default="claude", help="the claude command (default: the one on your PATH)")
    ap.add_argument("--guide-limit", type=int, default=GUIDE_LIMIT, metavar="N", help="give Claude only the first N characters of each "
                    f"tool's guide (default: {GUIDE_LIMIT}, the limit with tool search, which is on by default; without it, it's 4096)")
    ap.add_argument("--patience", type=float, default=1.0, help=argparse.SUPPRESS)   # the runner's own test: a scripted agent is fast
    ap.add_argument("--one", help=argparse.SUPPRESS); ap.add_argument("--write", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if os.path.isfile(a.claude): a.claude = os.path.abspath(a.claude)
    if a.one:
        r = play(a.one, a)
        with open(a.write, "w") as f: json.dump(r, f, indent=1, ensure_ascii=False)
        sys.stdout.flush(); os._exit(0)   # the server's threads don't hold it up
    if a.list:
        for name, s in SCENARIOS.items(): print(f"{name:<10} {s.about}" + ("  [must never fail]" if s.never else ""))
        return 0
    unknown = [n for n in a.scenarios if n not in SCENARIOS]
    if unknown: ap.error(f"no such scenario: {', '.join(unknown)} (see --list)")
    names = a.scenarios or list(SCENARIOS)
    a.out = os.path.abspath(a.out or tempfile.mkdtemp(prefix="switchboard-ai-")); os.makedirs(a.out, exist_ok=True)
    print(f"{len(names)} scenario(s) x {a.runs} on {a.model}, {a.jobs} at a time. Details: {a.out}", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(max(1, a.jobs)) as ex:
        try: results = list(ex.map(lambda job: run_one(*job, a), [(n, i) for i in range(1, a.runs + 1) for n in names]))
        except KeyboardInterrupt:
            STOP.append("interrupted")
            for p in list(LIVE): end(p)
            raise
    for r in results:
        if r["outcome"] != PASSED: print("\n" + story(r))
    text, ok = table(results, names)
    stopped = sum(r["outcome"] == COULDNT for r in results); costs = [r["cost"] for r in results if r["cost"] is not None]
    print(f"\n{text}\n\n{len(results)} runs in {time.time() - t0:.0f} s, {money(sum(costs))}"
          + (f" (the cost of {len(results) - len(costs)} is unknown)" if len(costs) < len(results) else ""))
    return 1 if not ok else 2 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
