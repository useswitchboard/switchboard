#!/usr/bin/env python3
"""Switchboard's state files, owned by code: atomic JSON writes under a lock, the route map, GrokBot's direct
routes, and a portable export/import for handing a router over.

    python3 -I relay/state.py export            prints one line: SWITCHBOARD-STATE <blob>
    python3 -I relay/state.py import <blob|->   writes the state files here (refuses while a poller polls here)

Every file lives in the state dir (RELAY_STATE_DIR, default: the repo) and is written mode 600.

routes.json   {"<key>": {"id": "<session_id or Grok Bot id>", "name": "<title or Bot name>"}}
              The key is "<chat_id>", or "<chat_id>:<thread_id>" for a Claude forum topic. Older installs stored
              a bare session_id string (Claude) or other field names (GrokBot); reads accept those.
"""
import base64, contextlib, fcntl, gzip, json, os, re, sys

if __package__ in (None, ""):   # run as a script: make `relay` importable
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from relay import config  # noqa: E402

ROUTES, ROUTER = "routes.json", "router.json"
DIRECT_ROUTES, DIRECT_NAMES, DIRECT_SETUP, DIRECT_DIR = "direct_routes.json", "direct_names.json", "direct_setup.json", "direct"
KEY = re.compile(r"-?\d+(:\d+)?")
CHAT = re.compile(r"-?\d+")


class StateError(Exception):
    """A state file exists but can't be used (not JSON, or the wrong shape). Never silently overwritten."""


def path(name):
    return os.path.join(config.STATE, name)


@contextlib.contextmanager
def locked():
    """Serialise read-modify-write of state files across processes (router tools, wait.py, poller, cli)."""
    os.makedirs(config.STATE, exist_ok=True)
    with open(path("state.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(f, fcntl.LOCK_UN)


def read_json(name, default=None):
    """The parsed file, or default when it doesn't exist. A broken file raises StateError."""
    try:
        with open(path(name)) as f:
            data = json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        raise StateError(f"{name} can't be read: {e}") from None
    if default is not None and not isinstance(data, type(default)):
        raise StateError(f"{name} is not a JSON {type(default).__name__}")
    return data


def write_json(name, data):
    """Write atomically (temp file + rename), mode 600."""
    os.makedirs(config.STATE, exist_ok=True)
    tmp = path(name) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False); f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path(name))


@contextlib.contextmanager
def editing(name):
    """with editing("x.json") as d: ...   reads the dict, lets you change it, writes it back (locked)."""
    with locked():
        data = read_json(name, {})
        yield data
        write_json(name, data)


def valid_key(key):
    return bool(KEY.fullmatch(str(key)))


def valid_chat(chat):
    return bool(CHAT.fullmatch(str(chat)))


def chat_of(key):
    return str(key).split(":", 1)[0]


def _need(ok, what, value):
    if not ok: raise ValueError(f"not a valid {what}: {value!r}")


# ---------------------------------------------------------------- routes.json

def _entry(v):
    """A routes.json value in any historical shape -> {"id", "name"}."""
    if isinstance(v, str): return {"id": v, "name": ""}
    if isinstance(v, dict):
        rid = v.get("id") or v.get("session_id") or v.get("bot_id") or v.get("botId") or ""
        name = v.get("name") or v.get("bot_name") or v.get("botName") or v.get("title") or ""
        return {"id": str(rid), "name": str(name)}
    return {"id": "", "name": ""}


def routes():
    """{key: {"id", "name"}} for every usable route."""
    out = {}
    for k, v in read_json(ROUTES, {}).items():
        e = _entry(v)
        if valid_key(k) and e["id"]: out[str(k)] = e
    return out


def route(key):
    return routes().get(str(key))


def set_route(key, rid, name=""):
    _need(valid_key(key), "route key (<chat_id> or <chat_id>:<thread_id>)", key)
    rid = str(rid or "").strip()
    _need(rid and not re.search(r"\s", rid), "id", rid)
    with editing(ROUTES) as r:
        r[str(key)] = {"id": rid, "name": str(name or "").strip()}


def drop_chat_routes(chat):
    """Remove every key of this chat (the chat and its topics). Returns {key: entry} that were removed."""
    chat = str(chat); gone = {}
    with editing(ROUTES) as r:
        for k in [k for k in r if k == chat or k.startswith(chat + ":")]:
            gone[k] = _entry(r.pop(k))
    return gone


def drop_route(key):
    with editing(ROUTES) as r:
        v = r.pop(str(key), None)
    return _entry(v) if v is not None else None


def replace_id(old, new):
    """Point every key that uses id `old` at `new` (keeping names). Returns the keys changed."""
    new = str(new or "").strip()
    _need(new and not re.search(r"\s", new), "id", new)
    changed = []
    with editing(ROUTES) as r:
        for k, v in list(r.items()):
            e = _entry(v)
            if e["id"] == str(old):
                r[k] = {"id": new, "name": e["name"]}; changed.append(k)
    return changed


def keys_for(rid):
    return [k for k, e in routes().items() if e["id"] == str(rid)]


# ---------------------------------------------------------------- GrokBot direct routes

def allowed_url(url):
    """Direct webhooks are https. Tests set RELAY_DIRECT_ALLOW_HTTP=1 for a local http fake."""
    if not isinstance(url, str): return False
    url = url.strip()
    if url.startswith("https://"): return True
    allow = os.environ.get("RELAY_DIRECT_ALLOW_HTTP", "").strip().lower() in ("1", "true", "yes", "on")
    return allow and url.startswith("http://")


def secret_path(chat):
    _need(valid_chat(chat), "chat id", chat)
    return path(os.path.join(DIRECT_DIR, f"{chat}.secret"))


def read_secret(chat):
    try:
        with open(secret_path(chat)) as f: return f.read().strip()
    except (FileNotFoundError, ValueError): return ""


def write_secret(chat, value):
    """direct/<chat>.secret, mode 600 in a mode-700 folder. The value is never printed."""
    value = (value or "").strip()
    if not value: raise ValueError("the secret is empty")
    folder = path(DIRECT_DIR); os.makedirs(folder, mode=0o700, exist_ok=True); os.chmod(folder, 0o700)
    p = secret_path(chat); tmp = p + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: f.write(value + "\n")
    os.chmod(tmp, 0o600); os.replace(tmp, p)


def direct_route(chat):
    """(url, secret) for a usable direct route, or (None, None). A broken routes file counts as no route."""
    try: url = read_json(DIRECT_ROUTES, {}).get(str(chat))
    except StateError: return None, None
    if not allowed_url(url): return None, None
    secret = read_secret(chat)
    return (url.strip(), secret) if secret else (None, None)


def direct_name(chat):
    """The Bot name a direct route was set up for, or None."""
    try: name = read_json(DIRECT_NAMES, {}).get(str(chat))
    except StateError: return None
    return name.strip() if isinstance(name, str) and name.strip() else None


def latch_direct_name(chat, name):
    """Record a name for a direct route that has none yet. Never changes a stored name."""
    try:
        with editing(DIRECT_NAMES) as n:
            if not (isinstance(n.get(str(chat)), str) and n[str(chat)].strip()): n[str(chat)] = name
    except StateError: pass


def direct_set(chat, url, name):
    """Register a chat Bot's webhook: the secret file must already exist (the chat Bot writes it first)."""
    _need(valid_chat(chat), "chat id", chat)
    if not allowed_url(url): raise ValueError("the webhook URL must start with https://")
    if not read_secret(chat): raise ValueError(f"direct/{chat}.secret is missing or empty: the chat Bot writes it first (cli.py direct write-secret)")
    with locked():
        r = read_json(DIRECT_ROUTES, {}); r[str(chat)] = url.strip(); write_json(DIRECT_ROUTES, r)
        n = read_json(DIRECT_NAMES, {}); n[str(chat)] = str(name or "").strip(); write_json(DIRECT_NAMES, n)
        s = read_json(DIRECT_SETUP, {}); s.pop(str(chat), None); write_json(DIRECT_SETUP, s)


def direct_drop(chat):
    """Send this chat back through the router (the secret file stays; forget_chat removes it)."""
    with locked():
        for name in (DIRECT_ROUTES, DIRECT_NAMES, DIRECT_SETUP):
            try: d = read_json(name, {})
            except StateError: d = {}   # a broken file is replaced: dropping a route must always work
            else:
                if str(chat) not in d: continue
            d.pop(str(chat), None); write_json(name, d)


def setup_notice(chat):
    """How far the setup notices for this chat got: None, "announced" or "queued"."""
    try: return read_json(DIRECT_SETUP, {}).get(str(chat))
    except StateError: return None


def set_setup_notice(chat, value):
    with editing(DIRECT_SETUP) as s:
        if value: s[str(chat)] = value
        else: s.pop(str(chat), None)


def forget_chat(chat):
    """Everything about a chat the bot left: its routes, direct route, setup notices and secret. Returns removed routes."""
    _need(valid_chat(chat), "chat id", chat)
    gone = drop_chat_routes(chat)
    direct_drop(chat)
    try: os.remove(secret_path(chat))
    except FileNotFoundError: pass
    return gone


# ---------------------------------------------------------------- router handoff

EXPORT = ("access.json", ROUTES, ROUTER, "offset", "context.json")
PREFIX = "SWITCHBOARD-STATE "


def export_blob():
    """One line that carries the router's state files (never the token, never GrokBot secrets)."""
    files = {}
    for name in EXPORT:
        try:
            with open(path(name)) as f: files[name] = f.read()
        except FileNotFoundError: pass
    raw = gzip.compress(json.dumps({"v": 1, "files": files}).encode())
    return PREFIX + base64.b64encode(raw).decode()


def import_blob(blob, force=False):
    """Write the exported files here. Refuses while a poller holds the lock, and won't overwrite different
    existing state unless force. Returns the names written."""
    from relay import poller
    if poller.lock_held_elsewhere():
        raise RuntimeError("a poller is polling in this state dir: import before start_polling")
    blob = blob.strip()
    if blob.startswith(PREFIX.strip()): blob = blob[len(PREFIX.strip()):].strip()
    try: data = json.loads(gzip.decompress(base64.b64decode(blob)))
    except Exception: raise ValueError("not a Switchboard state export (expected the SWITCHBOARD-STATE line)") from None
    files = data.get("files") if isinstance(data, dict) and data.get("v") == 1 else None
    if not isinstance(files, dict) or any(n not in EXPORT for n in files): raise ValueError("unexpected export contents")
    if not force:
        for name, text in files.items():
            if os.path.exists(path(name)) and open(path(name)).read() != text and name != "context.json":
                raise RuntimeError(f"{name} already exists here with different contents (pass --force to overwrite)")
    os.makedirs(config.STATE, exist_ok=True)
    with locked():
        for name, text in files.items():
            tmp = path(name) + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f: f.write(text)
            os.replace(tmp, path(name))
    return sorted(files)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["export"]:
        print(export_blob()); return 0
    if argv[:1] == ["import"] and len(argv) >= 2:
        blob = sys.stdin.read() if argv[1] == "-" else argv[1]
        names = import_blob(blob, force="--force" in argv)
        print("imported: " + ", ".join(names)); return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    try: sys.exit(main())
    except (ValueError, RuntimeError, StateError) as e: sys.exit(f"error: {e}")
