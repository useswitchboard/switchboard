"""MCP tasks (protocol 2026-07-28, the io.modelcontextprotocol/tasks extension) for Claude Duet's next_events.

Claude Duet can't hold a tool call open, but its connector client (Claude Code inside, "claude-code …-ccs") speaks
the 2026-07-28 protocol and offers tasks. A tool call answered with a task returns at once; Duet ends its turn, and
Anthropic's poller (mcp-poller-worker) polls tasks/get until the task completes, then resumes Duet with the result.
So next_events comes back as a task that completes with the ANSWER block the moment a message arrives, or with NO
ACTIONS after RENEW_S, and Duet waits again: no waker session.

The poller polls at pollIntervalMs (1000 here: ~1.3 s) while a task is young, then slows to ~10 s after about a
minute and ~30 s after ten, whatever createdAt says. So a task ends by RENEW_S (55 s) and Duet starts another.
Measured live 2026-12-21: wakes picked up 1.0-1.9 s after the message, silent renewals, one task at a time.

Tasks live in memory: after a restart, tasks/get on an old id completes it with RESTARTED, and Duet calls next_events
again. Stdlib only."""
import os, threading, time, uuid, datetime

PROTOCOL = "2026-07-28"
EXT = "io.modelcontextprotocol/tasks"
POLL_MS = 1000
KEEP_S = 3600   # a finished task's result stays this long for tasks/get
QUIET_S = 60   # the poller's own gaps reach ~30 s: longer than this without a poll is logged

_tasks = {}   # taskId -> dict(grant, status, created, updated, result, polled, collected, log)
_lock = threading.Lock()


def renew_s():
    """How long a next_events task waits before it completes with NO ACTIONS (the poller slows after ~60 s)."""
    return max(1, int(os.environ.get("CLOUD_TASK_RENEW_S", "55")))


def _iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def meta(params):
    return (params or {}).get("_meta") or {}


def modern(params):
    """This request speaks 2026-07-28 (its _meta says so)."""
    return meta(params).get("io.modelcontextprotocol/protocolVersion") == PROTOCOL


def offers_tasks(params):
    caps = meta(params).get("io.modelcontextprotocol/clientCapabilities") or {}
    return EXT in (caps.get("extensions") or {})


def client(params):
    return meta(params).get("io.modelcontextprotocol/clientInfo") or {}


def is_duet_client(params):
    """Claude Duet's connector client: Claude Code inside, with a "-ccs" build (claude-code 2.1.355-ccs.sha…, seen
    2026-12-21). Claude Code sessions and claude.ai chats keep the 2025-11-25 protocol they use today, unless
    CLOUD_TASKS is "all"; "off" turns tasks off."""
    mode = os.environ.get("CLOUD_TASKS", "duet").lower()
    if mode == "off": return False
    c = client(params)
    if mode == "all": return True
    return c.get("name") == "claude-code" and "-ccs" in str(c.get("version") or "")


def _view(tid, t):
    v = {"taskId": tid, "status": t["status"], "createdAt": _iso(t["created"]), "lastUpdatedAt": _iso(t["updated"]),
         "ttlMs": KEEP_S * 1000, "pollIntervalMs": POLL_MS}
    return v


def start(grant_id, run, stop=None, log=None, collect=None):
    """A new task whose result is run()'s text (in a thread); stop() ends run() early (tasks/cancel). Returns its view.
    collect: called with run()'s text when the client first collects it; returns the text it gets (so messages count as
    delivered only then, and never twice).
    log: gets a line when the client goes quiet: a result nobody collected in QUIET_S, or a poll after a longer gap."""
    now = time.time()
    tid = str(uuid.uuid4())
    with _lock:
        for k in [k for k, t in _tasks.items() if t["status"] != "working" and now - t["updated"] > KEEP_S]:
            del _tasks[k]
        _tasks[tid] = t = {"grant": grant_id, "status": "working", "created": now, "updated": now, "result": None, "stop": stop,
                             "polled": now, "collected": threading.Event(), "log": log or (lambda s: None),
                             "collect": collect}

    def go():
        try:
            text, err = run(), False
        except Exception as e:   # the task fails, and Duet calls next_events again (its guide's error rule)
            text, err = f"error: {e}", True
        with _lock:
            if t["status"] != "working": return
            t["result"] = {"content": [{"type": "text", "text": str(text)}], **({"isError": True} if err else {})}
            t["status"], t["updated"] = "completed", time.time()
        if not t["collected"].wait(QUIET_S):
            t["log"](f"task {tid[:8]}: result not collected after {QUIET_S} s (last poll {time.time() - t['polled']:.0f} s ago)")
    threading.Thread(target=go, daemon=True).start()
    return _view(tid, t)


def get(grant_id, tid):
    """tasks/get: the task's view, with its result once completed. An id this server doesn't know (it restarted
    since) completes at once with RESTARTED, so the waiting agent calls next_events again."""
    with _lock:
        t = _tasks.get(tid)
        if not t or t["grant"] != grant_id:
            now = time.time()
            return {"taskId": tid, "status": "completed", "createdAt": _iso(now), "lastUpdatedAt": _iso(now),
                    "ttlMs": KEEP_S * 1000, "pollIntervalMs": POLL_MS,
                    "result": {"resultType": "complete", "content": [{"type": "text", "text":
                               "RESTARTED: Switchboard restarted while you waited. Call next_events again."}]}}
        now = time.time()
        gap, t["polled"] = now - t["polled"], now
        v = _view(tid, t)
        if t["status"] == "completed":
            if t["collect"] and not t["collected"].is_set() and not t["result"].get("isError"):
                t["result"] = {"content": [{"type": "text", "text": t["collect"](t["result"]["content"][0]["text"])}]}
            v["result"] = {"resultType": "complete", **t["result"]}
            t["collected"].set()
    if gap > QUIET_S: t["log"](f"task {tid[:8]}: polled again after {gap:.0f} s ({v['status']})")
    return v


def cancel(grant_id, tid):
    """tasks/cancel: the task is cancelled, and its wait ends (it takes no messages). Returns its view, or None if unknown."""
    with _lock:
        t = _tasks.get(tid)
        if not t or t["grant"] != grant_id: return None
        if t["status"] == "working":
            t["status"], t["updated"] = "cancelled", time.time()
            if t["stop"]: t["stop"]()
        return _view(tid, t)


def working():
    with _lock: return sum(1 for t in _tasks.values() if t["status"] == "working")
