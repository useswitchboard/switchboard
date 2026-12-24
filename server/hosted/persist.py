"""Keep the relay's state dir across restarts on a host with a throwaway disk (Render free).

The whole state dir (minus scratch: typing/, thinking/, media/, locks, temp files) is one compressed snapshot row in
Postgres, written through Neon's HTTPS SQL endpoint (stdlib only, no driver). It is restored before the relay starts,
saved when it changed and at most every SAVE_EVERY seconds (so the database can sleep between saves), and saved once
more on SIGTERM, which Render sends before every restart or deploy.

Snapshots are sealed with CLOUD_KEY_SECRET (server/storage/keybox.py: encrypted and authenticated), so the database alone, or a
copy of it, reveals nothing and can't be altered unnoticed. Without the secret they're stored unsealed, as before.
Unsealed snapshots from before are still read, and saved sealed from then on. A sealed snapshot that doesn't open (a
changed secret) is left alone: that dir isn't restored or saved, so it's never overwritten with an empty one. A restored
file's path must stay inside its dir.

Changes that must survive a restart (a chat's route, a webhook routine's URL) call save_now() instead of waiting.
A deploy starts the new server, moves traffic to it, and only then sends SIGTERM to the old one, so the old server's
SIGTERM save comes after the new one restored. The new server therefore asks the old one to hand over first
(server/hosted/start.py, /_handover): hand_over() saves everything now and stops saving, so a late SIGTERM save can't
overwrite what the new server has written since.

    DATABASE_URL=postgresql://user:pass@host/db?sslmode=require
"""
import base64, hashlib, json, os, signal, ssl, sys, threading, time, urllib.parse, urllib.request, zlib

from server.storage import keybox

DB = os.environ.get("DATABASE_URL", "").strip()
SAVE_EVERY = int(os.environ.get("CLOUD_SAVE_EVERY", "600"))
SKIP_DIRS = {"typing", "thinking", "media"}
PURPOSE = b"snapshot:"   # keybox keys of their own
CTX = ssl.create_default_context()
_stores = {}   # key -> {"dir", "hash", "at"}
_lock = threading.Lock()
_table = [False]
_handed_over = [False]


def log(*a):
    print(time.strftime("%H:%M:%S"), "persist:", *a, file=sys.stderr, flush=True)


def _sql(query, params=()):
    host = urllib.parse.urlsplit(DB).hostname
    req = urllib.request.Request(f"https://{host}/sql", data=json.dumps({"query": query, "params": list(params)}).encode(),
                                 headers={"Neon-Connection-String": DB, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        return json.load(r)


def _files(state):
    out = {}
    for root, dirs, files in os.walk(state):
        dirs[:] = [d for d in dirs if os.path.relpath(os.path.join(root, d), state) not in SKIP_DIRS]
        for f in files:
            if f.endswith((".lock", ".tmp")): continue
            p = os.path.join(root, f)
            try: out[os.path.relpath(p, state)] = base64.b64encode(open(p, "rb").read()).decode()
            except OSError: pass
    return out


def _read(state):
    """The state dir as it goes into a snapshot, and its hash: enough to tell whether it changed."""
    raw = json.dumps(_files(state), sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest(), raw


def _pack(raw):
    """raw compressed and sealed, for the database. Most of a save's CPU time, so only for a dir that changed."""
    packed = zlib.compress(raw, 9)
    return keybox.seal_bytes(packed, PURPOSE) if keybox.enabled() else base64.b64encode(packed).decode()


def _inside(state, rel):
    """A snapshot's file path, if it stays inside state: relative, no "..", and not through a link out of it."""
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or "\0" in rel: return None
    if any(part in ("", ".", "..") for part in rel.replace("\\", "/").split("/")): return None
    root = os.path.realpath(state); p = os.path.realpath(os.path.join(root, rel))
    return p if p.startswith(root + os.sep) else None


def _ensure_table():
    if not _table[0]:
        _sql("CREATE TABLE IF NOT EXISTS snapshots (id text PRIMARY KEY, data text NOT NULL, updated_at timestamptz NOT NULL DEFAULT now())")
        _table[0] = True


def keys(prefix):
    """Snapshot ids starting with prefix (to find every tenant after a restart)."""
    if not DB: return []
    _ensure_table()
    return [r["id"] for r in _sql("SELECT id FROM snapshots WHERE id LIKE $1", [prefix + "%"]).get("rows") or []]


def restore(state, key):
    """Restore key's snapshot into state (if any) and keep saving that dir under key from now on. False when its
    snapshot is sealed and doesn't open with this CLOUD_KEY_SECRET: then nothing is restored or saved for key."""
    os.makedirs(state, exist_ok=True)
    with _lock: _stores[key] = {"dir": state, "hash": None, "at": 0.0}
    if not DB: log(f"no DATABASE_URL: {key} lives on local disk only"); return True
    _ensure_table()
    rows = _sql("SELECT data FROM snapshots WHERE id = $1", [key]).get("rows") or []
    if not rows: log(f"no snapshot for {key}: starting fresh"); return True
    data, sealed = rows[0]["data"], rows[0]["data"].startswith("v1.")
    packed = keybox.open_bytes(data, PURPOSE) if sealed else base64.b64decode(data)
    if packed is None:   # never start it fresh: its next save would replace the snapshot that holds its state
        with _lock: _stores.pop(key, None)
        log(f"{key}: its snapshot is sealed and doesn't open with this CLOUD_KEY_SECRET: not restored, and not saved")
        return False
    files = json.loads(zlib.decompress(packed))
    skipped = 0
    for rel, b64 in files.items():
        p = _inside(state, rel)
        if not p: skipped += 1; continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(base64.b64decode(b64))
        if rel.endswith(".json"): os.chmod(p, 0o600)
    resave = not sealed and keybox.enabled()   # an unsealed one from before: saved sealed at the next save
    with _lock: _stores[key].update(hash=None if resave else _read(state)[0], at=0.0 if resave else time.time())
    log(f"restored {len(files) - skipped} file(s) for {key}" + (f", skipped {skipped} with a path outside it" if skipped else ""))
    return True


def save(key, force=False):
    """Save key if it changed (and, without force, wasn't saved in the last SAVE_EVERY seconds). True when it was saved."""
    if not DB or _handed_over[0]: return False
    with _lock:
        st = _stores.get(key)
        if not st or (not force and time.time() - st["at"] < SAVE_EVERY): return False
        h, raw = _read(st["dir"])
        if h == st["hash"]: return False
        data = _pack(raw)
        _sql("INSERT INTO snapshots (id, data) VALUES ($1, $2) ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()", [key, data])
        st.update(hash=h, at=time.time())
    log(f"saved {len(data)} bytes for {key}")
    return True


def save_now(key):
    """Save key at once, past the throttle (a change a restart must not lose). Logs a failure, never raises."""
    try: save(key, force=True)
    except Exception as e: log(f"save {key} failed:", type(e).__name__, str(e)[:200])


def hand_over():
    """A newer server is taking over: save everything now, then never save again."""
    t0 = time.time()
    saved = save_all(force=True)
    _handed_over[0] = True
    log(f"handed over to the new server in {time.time() - t0:.1f}s (saved {saved} changed snapshot(s) of {len(_stores)}): saving stopped")


def forget(key):
    """Stop saving key and delete its snapshot (a deleted bot)."""
    with _lock: _stores.pop(key, None)
    if DB: _ensure_table(); _sql("DELETE FROM snapshots WHERE id = $1", [key])
    log(f"forgot {key}")


def save_all(force=False):
    """Save every key that needs it. How many were saved."""
    saved = 0
    for key in list(_stores):
        try: saved += save(key, force)
        except Exception as e: log(f"save {key} failed:", type(e).__name__, str(e)[:200])
    return saved


def start():
    """Save every restored dir on change (throttled) and on SIGTERM."""
    def loop():
        while True:
            time.sleep(30); save_all()

    def on_term(*_):
        save_all(force=True)
        try:
            from server.hosted import analytics
            analytics.flush()
        except Exception: pass
        os._exit(0)   # after a handover save() is a no-op: the new server's state wins

    threading.Thread(target=loop, daemon=True).start()
    signal.signal(signal.SIGTERM, on_term)
