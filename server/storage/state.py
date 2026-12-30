#!/usr/bin/env python3
"""Switchboard's state files, owned by code: atomic JSON writes under a lock, and the route map.

Every file lives in the state dir (RELAY_STATE_DIR: each bot's own folder on Switchboard Cloud) and is written mode 600.

routes.json   {"<key>": {"id": "<session id, or "webhook" for Grok Bot's routine>", "name": "<chat title>"}}
              The chats that reached the bot's agent. The key is "<chat_id>", or "<chat_id>:<thread_id>" for a forum topic. Older installs stored
              a bare session_id string (Claude) or other field names (GrokBot); reads accept those.
migrated.json {"<old chat_id>": {"to": "<new chat_id>", "announced": bool, "replaced": [ids]}}
              Basic groups that Telegram turned into supergroups (a new chat id). Their routes moved to the new
              id, and a reply to the old id goes to the new one (resolve()).
handled.json  [[<update id>, <when>], …]
              The last updates Telegram's webhook brought that are done with (server/apps/telegram/bot.py _take_once).
answered.json {"<chat>:<message id>": {"data": <the option>, "label": <what the message says then>, "shown": <whether it does>}}
              The last questions with buttons that have their answer (server/apps/telegram/handler.py tapped).
"""
import contextlib, fcntl, json, os, re


ROUTES, ROUTER, MIGRATED, HANDLED, ANSWERED = "routes.json", "router.json", "migrated.json", "handled.json", "answered.json"
KEY = re.compile(r"-?\d+(:\d+)?")
CHAT = re.compile(r"-?\d+")


class StateError(Exception):
    """A state file exists but can't be used (not JSON, or the wrong shape). Never silently overwritten."""


def path(R, name):
    return os.path.join(R.config.STATE, name)


@contextlib.contextmanager
def locked(R):
    """Serialise read-modify-write of state files across processes (router tools, wait.py, the webhook handler)."""
    os.makedirs(R.config.STATE, exist_ok=True)
    with open(R.state.path("state.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(f, fcntl.LOCK_UN)


def read_json(R, name, default=None):
    """The parsed file, or default when it doesn't exist. A broken file raises StateError."""
    try:
        with open(R.state.path(name)) as f:
            data = json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        raise StateError(f"{name} can't be read: {e}") from None
    if default is not None and not isinstance(data, type(default)):
        raise StateError(f"{name} is not a JSON {type(default).__name__}")
    return data


def write_json(R, name, data):
    """Write atomically (temp file + rename), mode 600."""
    os.makedirs(R.config.STATE, exist_ok=True)
    tmp = R.state.path(name) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False); f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, R.state.path(name))


@contextlib.contextmanager
def editing(R, name):
    """with editing("x.json") as d: ...   reads the dict, lets you change it, writes it back (locked)."""
    with R.state.locked():
        data = R.state.read_json(name, {})
        yield data
        R.state.write_json(name, data)


def saved_lines(p):
    """The lines of a file that has one JSON value in each. Not splitlines(): a message can hold a U+2028, U+2029 or U+0085, which it
    takes for a line's end too."""
    try:
        with open(p, encoding="utf-8") as f: return [line for line in f.read().split("\n") if line.strip()]
    except FileNotFoundError: return []


def saved_rows(p):
    """Their values, without the lines that can't be read: older versions broke a message with such a character in two."""
    rows = []
    for line in saved_lines(p):
        try: rows.append(json.loads(line))
        except ValueError: pass
    return rows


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


def routes(R):
    """{key: {"id", "name"}} for every usable route."""
    out = {}
    for k, v in R.state.read_json(ROUTES, {}).items():
        e = _entry(v)
        if valid_key(k) and e["id"]: out[str(k)] = e
    return out


def route(R, key):
    return R.state.routes().get(str(key))


def set_route(R, key, rid, name=""):
    _need(valid_key(key), "route key (<chat_id> or <chat_id>:<thread_id>)", key)
    rid = str(rid or "").strip()
    _need(rid and not re.search(r"\s", rid), "id", rid)
    with R.state.editing(ROUTES) as r:
        r[str(key)] = {"id": rid, "name": str(name or "").strip()}


def drop_chat_routes(R, chat):
    """Remove every key of this chat (the chat and its topics). Returns {key: entry} that were removed."""
    chat = str(chat); gone = {}
    with R.state.editing(ROUTES) as r:
        for k in [k for k in r if k == chat or k.startswith(chat + ":")]:
            gone[k] = _entry(r.pop(k))
    return gone


def drop_route(R, key):
    with R.state.editing(ROUTES) as r:
        v = r.pop(str(key), None)
    return _entry(v) if v is not None else None


def replace_id(R, old, new):
    """Point every key that uses id `old` at `new` (keeping names). Returns the keys changed."""
    new = str(new or "").strip()
    _need(new and not re.search(r"\s", new), "id", new)
    changed = []
    with R.state.editing(ROUTES) as r:
        for k, v in list(r.items()):
            e = _entry(v)
            if e["id"] == str(old):
                r[k] = {"id": new, "name": e["name"]}; changed.append(k)
    return changed


def keys_for(R, rid):
    return [k for k, e in R.state.routes().items() if e["id"] == str(rid)]


def forget_chat(R, chat):
    """Everything about a chat the bot left: its routes and migration records. Returns removed routes."""
    _need(valid_chat(chat), "chat id", chat)
    gone = R.state.drop_chat_routes(chat)
    R.state.drop_migrations(chat)
    return gone


# ---------------------------------------------------------------- group -> supergroup migration

def _migrations(R):
    try: return R.state.read_json(MIGRATED, {})
    except StateError: return {}


def migrated_to(R, chat):
    """The supergroup id a migrated basic group became, or None."""
    rec = R.state._migrations().get(str(chat))
    return str(rec["to"]) if isinstance(rec, dict) and valid_chat(rec.get("to")) else None


def migrated_from(R, chat):
    """The basic group id this supergroup was migrated from, or None."""
    return next((old for old, rec in R.state._migrations().items() if isinstance(rec, dict) and str(rec.get("to")) == str(chat)), None)


def owner_chat(R, acc=None):
    """The owner's own chat with the bot, as a chat id string ("" if not claimed yet). On Telegram that's their
    DM, whose id is their user id; on WhatsApp, the agent chat they wrote to first (each agent is a chat)."""
    acc = R.state.read_json("access.json", {}) if acc is None else acc
    return str(acc.get("owner_chat") or "") if R.config.MESSENGER == "whatsapp" else str(acc.get("owner") or "")


def resolve(R, target):
    """A reply target ("<chat_id>" or "<chat_id>:<thread_id>") with a migrated group's old id replaced by its new one."""
    chat, sep, th = str(target).partition(":")
    new = R.state.migrated_to(chat)
    return new + sep + th if new else str(target)


def migrate_chat(R, old, new):
    """Telegram turned basic group `old` into supergroup `new`: move its routes (topics included) to the new id, and
    remember the move. Idempotent: a second call (Telegram
    sends a service message in each chat) changes nothing and returns the same record.
    When the new id already had a route of its own, the old group's route wins (it has the conversation's memory)
    and the displaced ids are listed in the record's "replaced"."""
    o, n = str(old), str(new)
    _need(valid_chat(o) and valid_chat(n) and o != n, "chat id pair", (old, new))
    with R.state.locked():
        mig = R.state.read_json(MIGRATED, {})
        rec = mig.get(o)
        if isinstance(rec, dict) and str(rec.get("to")) == n: return rec
        r = R.state.read_json(ROUTES, {}); replaced = []
        keys = [k for k in r if k == o or k.startswith(o + ":")]
        for k in keys:
            nk = n + k[len(o):]
            if nk in r:
                gone, kept = _entry(r[nk])["id"], _entry(r[k])["id"]
                if gone and gone != kept: replaced.append(gone)
            r[nk] = r.pop(k)
        if keys: R.state.write_json(ROUTES, r)
        rec = {"to": n, "announced": False, "replaced": list(dict.fromkeys(replaced))}
        for v in mig.values():   # a chain (a -> o -> n): a now leads to n
            if isinstance(v, dict) and str(v.get("to")) == o: v["to"] = n
        mig[o] = rec
        R.state.write_json(MIGRATED, mig)
    return rec


def mark_migration_announced(R, old):
    with R.state.editing(MIGRATED) as mig:
        if isinstance(mig.get(str(old)), dict): mig[str(old)]["announced"] = True


def drop_migrations(R, chat):
    """Forget every migration into or out of this chat (the bot left it, so a later re-add is a new group)."""
    def hit(k, v): return k == str(chat) or (isinstance(v, dict) and str(v.get("to")) == str(chat))
    if not any(hit(k, v) for k, v in R.state._migrations().items()): return
    try:
        with R.state.editing(MIGRATED) as mig:
            for k in [k for k, v in mig.items() if hit(k, v)]: mig.pop(k)
    except StateError: pass

