"""Tests only: a Telegram poller (getUpdates -> handler.handle()) that drives the relay in the stdio test server
(tests/harness/mcp_server.py). Switchboard Cloud gets updates by webhook (server/apps/telegram/bot.py) and never polls Telegram.

One poller per bot token. It holds an exclusive flock on $RELAY_STATE_DIR/poll.lock for as long as it
polls; Claude's wait.py reads that lock to tell whether the relay is up. After 3 consecutive
409 Conflicts (another getUpdates consumer), it stops and releases the lock.
"""
import fcntl, os, sys, threading, time, traceback, urllib.error

from server.relay import Relay
from server.config import TIME_SCALE
from server.apps.events import DeliveryError

R = Relay.from_env()   # the one bot this process runs, from RELAY_STATE_DIR, RELAY_MESSENGER and its token
share, telegram, handler = R.share, R.messenger, R.handler   # (telegram: R.messenger, Telegram's or WhatsApp's)
MESSENGER, STATE, TOKEN, TYP = R.config.MESSENGER, R.config.STATE, R.config.TOKEN, R.config.TYP
describe, redact = R.config.describe, R.config.redact

_LOCK = None


def acquire_lock():
    """Take the poll lock for the life of the process. False if another poller holds it."""
    global _LOCK
    if _LOCK: return True
    os.makedirs(STATE, exist_ok=True)
    f = open(f"{STATE}/poll.lock", "a+")
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: f.close(); return False
    f.seek(0); f.truncate(); f.write(str(os.getpid())); f.flush(); _LOCK = f
    return True


def release_lock():
    global _LOCK
    if _LOCK:
        try: _LOCK.close()
        except Exception: pass
        _LOCK = None


def lock_held_elsewhere():
    """Another process holds the poll lock."""
    if _LOCK: return False
    try:
        with open(f"{STATE}/poll.lock", "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); fcntl.flock(f, fcntl.LOCK_UN)
        return False
    except OSError: return True


POLLER_SCRIPTS = (b"relay.py", b"poller.py")   # relay.py: installs from before the server/ package


def _read_nul(path):
    """A NUL-separated /proc file as a list, or None if it can't be read."""
    try: return open(path, "rb").read().split(b"\0")
    except Exception: return None


def _darwin_procargs(pid):
    """(argv, environ) of a process on macOS, via sysctl KERN_PROCARGS2; None if it can't be read (another user's
    process, or one that has exited). The buffer is: int argc, the exec path, NUL padding, argv, then environ."""
    import ctypes, ctypes.util
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    argmax, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
    if libc.sysctl((ctypes.c_int * 2)(1, 8), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0) != 0: return None   # CTL_KERN, KERN_ARGMAX
    buf, size = ctypes.create_string_buffer(argmax.value), ctypes.c_size_t(argmax.value)
    if libc.sysctl((ctypes.c_int * 3)(1, 49, pid), 3, buf, ctypes.byref(size), None, 0) != 0: return None        # CTL_KERN, KERN_PROCARGS2
    raw = buf.raw[:size.value]
    if len(raw) < 4: return None
    argc, rest = int.from_bytes(raw[:4], sys.byteorder), raw[4:]
    i = rest.find(b"\0")
    if i < 0: return None
    while i < len(rest) and rest[i] == 0: i += 1   # skip the exec path's padding
    parts = rest[i:].split(b"\0")
    env = []
    for e in parts[argc:]:
        if not e: break
        env.append(e)
    return parts[:argc], env or None   # the kernel hides the environ of some (system) binaries: unreadable, not empty


def _processes():
    """(argv, read_env) for every other process we can see; read_env() gives its environ, or None if unreadable."""
    me = os.getpid()
    if os.path.isdir("/proc"):
        for p in os.listdir("/proc"):
            if not p.isdigit() or int(p) == me: continue
            cmd = _read_nul(f"/proc/{p}/cmdline")
            if cmd is not None: yield cmd, (lambda p=p: _read_nul(f"/proc/{p}/environ"))
    elif sys.platform == "darwin":
        import subprocess
        try: pids = subprocess.run(["ps", "-axo", "pid="], capture_output=True, text=True, timeout=10).stdout.split()
        except Exception: return
        for p in pids:
            if not p.isdigit() or int(p) == me: continue
            got = _darwin_procargs(int(p))
            if got: yield got[0], (lambda env=got[1]: env)


def poller_process_running():
    """A poller process for THIS bot token runs (one-shot `send` / `progress` CLI runs don't count). A poller for
    another bot doesn't count; one whose environment can't be read is assumed to be ours (one poller per token).
    Linux reads /proc; macOS asks the kernel (sysctl), which sees the processes of the same user."""
    mine = b"TELEGRAM_BOT_TOKEN=" + TOKEN.encode()
    def ours(env):
        if MESSENGER == "whatsapp":   # WHATSAPP_AGENT_KEYS / WHATSAPP_AGENT_KEY holding this relay's first key
            return any(e.startswith(b"WHATSAPP_AGENT_KEY") and TOKEN.encode() in e for e in env)
        return mine in env
    for cmd, read_env in _processes():
        if not (any(a.endswith(POLLER_SCRIPTS) for a in cmd) and b"send" not in cmd and b"progress" not in cmd): continue
        env = read_env()
        if env is None or ours(env): return True
    return False


def another_poller():
    """Someone else already polls this bot."""
    return lock_held_elsewhere() or poller_process_running()


def _log(*a):
    print("[poller]", *(redact(x) for x in a), file=sys.stderr, flush=True)


def run(status=_log):
    """Poll until polling stops for good (blocking). The caller holds the lock (acquire_lock).
    status(msg): poller notices (errors for 2+ minutes, recovery, the 409 stop)."""
    if MESSENGER == "whatsapp":   # one long-poll loop per agent key (server/apps/whatsapp/handler.py)
        return run_whatsapp(status)
    os.makedirs(TYP, exist_ok=True)
    threading.Thread(target=telegram.typing_loop, daemon=True).start()
    handler.init_bot()
    handler.set_commands()
    share.ensure_profile()   # the bot's empty profile text says how to get one (RELAY_SHARE=0: off)
    off_f = f"{STATE}/offset"
    try: off = int(open(off_f).read())
    except Exception: off = 0
    err_since, reported, conflicts = None, False, 0
    while True:
        try:
            # allowed_updates=[] = Telegram's default set (incl. my_chat_member); it also resets any narrower stored list.
            wait = handler.flush_joins()   # a held supergroup welcome is due within `wait` seconds
            handler.release_held(); due = [x["due"] for q in R.access.HELD.values() for x in q if x["due"]]
            if due: wait = min(wait if wait is not None else 50, max(0, min(due) - time.time()))
            res = telegram.call("getUpdates", offset=off, timeout=50 if wait is None else max(1, int(wait) + 1),
                                allowed_updates="[]").get("result", [])
        except Exception as e:
            if isinstance(e, urllib.error.HTTPError) and e.code == 409:
                conflicts += 1
                if conflicts >= 3:
                    status("409 Conflict: another getUpdates consumer uses this token. Polling stopped; stop the other poller, then start this one again.")
                    release_lock(); return
                time.sleep(30 * TIME_SCALE); continue
            err_since = err_since or time.time()
            if not reported and time.time() - err_since > 120:
                status(f"poll error for 2+ min: {describe(e)} (still retrying)"); reported = True
            time.sleep(10 * TIME_SCALE); continue
        if reported: status("relay recovered: receiving messages now")
        err_since, reported, conflicts = None, False, 0
        handler.migrations_first(res)   # a group -> supergroup migration applies before the batch's other updates
        for u in res:
            try: handler.handle(u)
            except DeliveryError as e:   # keep the offset: the same update is retried
                _log("event delivery failed, will retry:", e); time.sleep(5 * TIME_SCALE); break
            except Exception: _log("update failed:", traceback.format_exc(limit=3))
            off = u["update_id"] + 1; open(off_f, "w").write(str(off))


def run_whatsapp(status=_log):
    """Poll every key in WHATSAPP_AGENT_KEYS (blocking) until all of them stop."""
    whatsapp, whatsapp_handler, WA_KEYS = R.messenger, R.handler, R.config.WA_KEYS
    os.makedirs(TYP, exist_ok=True)
    threading.Thread(target=whatsapp.typing_loop, daemon=True).start()
    if not WA_KEYS:
        status("WHATSAPP_AGENT_KEYS is not set: no WhatsApp agent to poll."); return
    threads = [threading.Thread(target=whatsapp_handler.loop, args=(k, i, status), daemon=True) for i, k in enumerate(WA_KEYS, 1)]
    for t in threads: t.start()
    for t in threads: t.join()
