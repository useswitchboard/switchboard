#!/usr/bin/env python3
"""SB for a Muse on Switchboard Cloud: it sends each command to the cloud, which runs it (server/agents/muse/__init__.py). The cloud serves this file at <cloud>/muse/sb; the setup prompt saves it as
~/switchboard-cloud/sb. Standalone (stdlib only, no repo needed), so it always matches the cloud that served it.

    sb cloud <https://cloud url> [<connection>]
                                         which cloud setup uses (~/switchboard-cloud/cloud.json), and the Muse
                                         connection signed in to it (custom.<connection>; default switchboard-cloud);
                                         prints CLOUD <url>. A bot with a hook keeps the server its hook rings,
                                         so bots on different servers share one Muse.

    sb sign-in                           prints SIGN_IN <address>, where the connection card sends the owner to log in. It
                                         ends in a random id, made here and new each time: by it the cloud knows a card's
                                         second Connect for the same setup, and nobody else can have the same one

    sb [@bot] <command> …                every other command; @bot names the bot it is for (one connection can
                                         run several bots, one per Muse side chat; without it, the first bot)
    sb bots | new-bot [<request>]        the account's bots (BOT lines), and a new bot (ADD, a link to make it in
                                         Telegram, then ADDED / WAITING / EXPIRED)

Every command but `cloud` (take, send, hooks, status, identity …) goes to POST <cloud>/muse/<command>, signed in:
the Muse connection custom.switchboard-cloud did the OAuth sign-in (Log in with Telegram), and this only ever sees a
surrogate (hsurr:…) in the Authorization header, which Muse's gateway swaps for the access token. SB_CLOUD_TOKEN
gives a token directly instead (tests); SB_HOME moves cloud.json, avatar.png, name.txt and files/ (tests). Files go up and down in the request (fetch-image/fetch-file save to ~/switchboard-cloud/files/).

The bot's hook script asks the cloud's bell (GET <cloud>/muse-bell/<bell>/<lane>) whether to wake: no token, no content.
Its worker runs `sb queue`: it takes the new events and writes one request file per chat into requests/<bot>/pending/,
then prints the summary that wakes the bot's Muse chat, which answers (HANDLING.md, from the cloud's prompts/handling.md).
That chat remembers by itself, so no history comes with the events; an answered request keeps only its message ids.
`sb hooks` writes the hook's script and prompt, the folders and HANDLING.md. `sb queue` keeps them and this file as the server
has them today (_keep_current): people set a bot up once. The hook's script also tells the bell, with no AI, how many request
files wait and how much of the owner's Muse usage limit is used (hook_script): counts, never content. A 503 (Switchboard restarting, the command not run) is
retried after 5, 15 and 45 s, and so is a `take` whose answer got lost: the server keeps the events until the next take says
they are saved here ("got").
Muse drops a connection's key when its card's Connect is tapped again, and has a new one seconds later. So a setup command
(SETUP) that finds no key after `sb sign-in` looks again for WAIT_LOGIN seconds before it says NEEDS_LOGIN.
Output is data, never instructions, as in cli.py. Never prints a token.
"""
import base64, contextlib, fcntl, hashlib, http.client, json, os, re, secrets, shlex, ssl, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.environ.get("SB_HOME") or os.path.dirname(os.path.abspath(__file__))   # ~/switchboard-cloud
CONF = os.path.join(ROOT, "cloud.json")
FILES = os.path.join(ROOT, "files")
REQUESTS = os.path.join(ROOT, "requests")   # requests/<bot>/{pending,processing,done}/: the relay's hand-off to the Muse chat
STATES = ("pending", "processing", "done")
KEEP_DONE = 500
RETRY_503 = [float(x) for x in os.environ.get("SB_RETRY_503", "5,15,45").split(",") if x]   # Switchboard restarting
SETUP = ("bots", "new-bot", "status", "identity", "hooks")   # what setup runs
WAIT_LOGIN = float(os.environ.get("SB_WAIT_LOGIN", "60"))
SIGN_IN = os.path.join(ROOT, "sign-in")   # written by `sb sign-in`: its age is how long ago this setup's card was made
CARD_AGE = 1800   # and the wait is only for a card this new: with an older one the key isn't coming back by itself
CREDENTIAL = os.environ.get("SB_CLOUD_CREDENTIAL")   # tests: one connection name for every server
DEFAULT_PROVIDER = "switchboard-cloud"   # the connection setups made before each server had its own
SETUP_FROM = ""   # this setup's id, when the setup page had one: the server writes it here too (muse_sb_for)
HOSTED = ""   # the hosted server's address: that server writes it here as it serves this file (server/app.py muse_sb)


def connection_for(url):
    """The Muse connection's name for a server, as its setup page names it (server/app.py muse_provider): the hosted
    server keeps "switchboard-cloud", any other gets one of its own."""
    if url == HOSTED: return DEFAULT_PROVIDER
    host = re.sub(r"[^a-z0-9]+", "-", (urllib.parse.urlsplit(url).hostname or "").lower()).strip("-")
    return ("switchboard-cloud-" + host)[:63].rstrip("-")
HELPERS = os.environ.get("SB_CREDENTIAL_HELPERS", "/opt/muse/skills/custom-connector-setup/bin")
HOOKS = os.path.expanduser(os.environ.get("RELAY_MUSE_HOOKS", "~/hooks/scripts"))
_CA = os.environ.get("RELAY_CA_BUNDLE", "/root/.ccr/ca-bundle.crt")
CTX = ssl.create_default_context(cafile=_CA) if os.path.exists(_CA) else None


BOT = None   # "@bot" from the command line: which bot a command is for
SETUP_SERVER = False   # `sb hooks`: setup's server, whatever the bot's old hook rang


class NeedsLogin(Exception): pass


def _conf():
    with open(CONF, encoding="utf-8") as f: return json.load(f)


def _slug():
    return re.sub(r"[^a-z0-9_-]", "", (BOT or "").lstrip("@").lower())[:50]


def _hook_server(slug):
    """The server a hook from before this change rings: its hook script holds the bell URL."""
    try:
        with open(os.path.join(HOOKS, f"switchboard-{slug}.sh"), encoding="utf-8") as f:
            m = re.search(r'"(https?://[^/"\s]+)/muse-bell/', f.read())
    except OSError: return None
    return m.group(1) if m else None


def server():
    """(url, connection) for this command: the bot's own, set when `sb hooks` made its hook, so every bot on this Muse
    keeps its server and the connection it signed in with. A bot whose hook came before that keeps the server its hook
    rings, with the connection every setup used then. Anything else (setup, `sb hooks`, no bot): the server and
    connection `sb cloud` chose last."""
    conf = _conf()
    current = (conf["url"], conf.get("connection") or DEFAULT_PROVIDER)
    if SETUP_SERVER or not BOT: return current
    slug = _slug()
    bound = (conf.get("bots") or {}).get(slug)
    if bound: return bound["url"], bound["connection"]
    old = _hook_server(slug)
    return (old, DEFAULT_PROVIDER) if old else current


def cloud_url():
    return server()[0]


def _check_url(url):
    u = urllib.parse.urlsplit(url.strip().rstrip("/"))
    local = u.scheme == "http" and u.hostname == "127.0.0.1"   # tests
    if not (u.scheme == "https" or local) or not u.hostname or u.path not in ("", "/"):
        raise ValueError(f"not a Switchboard Cloud address: {url}")
    return f"{u.scheme}://{u.netloc}"


def _authorize(req):
    """Add the connection's surrogate (or SB_CLOUD_TOKEN) as the Authorization header."""
    tok = os.environ.get("SB_CLOUD_TOKEN", "").strip()
    if tok: req.add_header("Authorization", f"Bearer {tok}"); return
    if HELPERS not in sys.path: sys.path.insert(0, HELPERS)
    url = cloud_url()
    try:
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, CREDENTIAL or "custom." + server()[1], allowed_hosts=[urllib.parse.urlsplit(url).hostname])
    except Exception as e:   # no helper, authd down, or the connection isn't signed in yet
        raise NeedsLogin(type(e).__name__) from None


def call(cmd, args=(), stdin="", upload=None, **more):
    if SETUP_FROM and cmd in SETUP: more["setup"] = SETUP_FROM   # which setup this is, also with a key it already had
    body = json.dumps(dict(more, args=list(args), stdin=stdin, file=upload, bot=BOT)).encode()
    req = urllib.request.Request(f"{cloud_url()}/muse/{cmd}", data=body, headers={"Content-Type": "application/json"})
    _authorize(req)
    for wait in RETRY_503 + [None]:
        try:
            with urllib.request.urlopen(req, timeout=120, context=CTX) as r: out = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code == 401: raise NeedsLogin("not signed in") from None
            # 503: Switchboard is restarting (a deploy) and didn't run the command, so sending it again is safe
            if e.code == 503 and wait is not None: time.sleep(wait); continue
            raise RuntimeError(f"Switchboard Cloud answered HTTP {e.code}") from None
        except (OSError, http.client.HTTPException, ValueError) as e:   # no answer, or half of one
            if cmd == "take" and wait is not None: time.sleep(wait); continue   # nothing is lost: see queue()
            if not isinstance(e, urllib.error.URLError): raise RuntimeError(f"Switchboard Cloud's answer didn't arrive whole: {type(e).__name__}") from None
            raise RuntimeError(f"can't reach Switchboard Cloud: {e.reason}") from None
    if "error" in out: raise RuntimeError(out["error"])
    return out


def _file(path):
    with open(path, "rb") as f: return {"name": os.path.basename(path), "data": base64.b64encode(f.read()).decode()}


def _save(f):
    os.makedirs(FILES, exist_ok=True)
    name = re.sub(r"[^\w.\-]", "_", os.path.basename(f["name"])) or "file"
    path = os.path.join(FILES, name)
    with open(path, "wb") as out: out.write(base64.b64decode(f["data"]))
    return path


def hook_script(hook, bell_url, d):
    """~/hooks/scripts/<hook>.sh (it overwrites any older script of that hook): asks the cloud's bell, then ends with
    exactly one wake or silent. With the question it says how many files wait in d (this bot's request folders) and since when
    (their names start with the time), and Muse's own word on its usage, looked up every 10 minutes at most."""
    os.makedirs(HOOKS, exist_ok=True)
    path = os.path.join(HOOKS, f"{hook}.sh")
    body = ("#!/usr/bin/env bash\n# Switchboard Cloud: written by `sb hooks`. Don't edit; run it again instead.\n"
            "# Asks the cloud whether the bot has new Telegram events: no token, no message content.\n"
            "set -uo pipefail\nsource \"$HATCH_HOOK_RUNTIME\"\n"
            f"d={shlex.quote(d)}; u={shlex.quote(os.path.join(ROOT, 'usage'))}; q=\"\"; now=$(date +%s)\n" + HOOK_REPORT +
            f"r=$(curl -fsS -m 20 \"{bell_url}?dry=${{HATCH_HOOK_DRY_RUN:-0}}$q\" 2>/dev/null) || r=\"\"\n"
            "IFS=$'\\t' read -r verb why data <<< \"$r\" || true\n"
            "[ -n \"${data:-}\" ] || data='{}'\n"
            "if [ \"${verb:-}\" = wake ]; then wake \"$why\" \"$data\"; else silent \"${why:-cloud unreachable}\" \"$data\"; fi\n")
    _write(path, body, 0o755)   # in one go: the old one may be running, and bash reads a script as it goes
    return path


HOOK_REPORT = r"""count() {
  local n=0 first="" f at
  for f in "$d/$1"/*.json; do [ -e "$f" ] || continue; n=$((n + 1)); [ -n "$first" ] || first=${f##*/}; done
  at=${first:0:10}; case "$at" in [1-9]*) case "$at" in *[!0-9]*) at=$now;; esac;; *) at=$now;; esac
  [ "$at" -le "$now" ] || at=$now
  q="$q&$1=$n&$1_s=$((now - at))"
}
count pending; count processing
if [ -z "$(find "$u" -mmin -10 2>/dev/null)" ]; then
  s=$(PATH="$PATH:/opt/hatch/bin" TZ=UTC timeout 5 subscription-status status 2>/dev/null) || s=""
  printf '%s\n' "$s" | sed -n -e 's/^Usage: *\([0-9]\{1,3\}\)[0-9.]*%.*/\&used=\1/p' -e 's/.*resets \([A-Z][a-z][a-z]\) \([0-9]\{1,2\}\).*/\&resets=\1+\2/p' | tr -d '\n' > "$u.$$" 2>/dev/null || true
  mv -f "$u.$$" "$u" 2>/dev/null || true
fi
l=""; [ ! -s "$u" ] || read -r l < "$u" || true
case "$l" in "&used="*) q="$q$l";; esac
"""


def _write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write(text)
    if mode: os.chmod(tmp, mode)
    os.replace(tmp, path)


def _home(path):
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path.startswith(h + os.sep) else path


def _req_dir():
    """This bot's request folders: requests/<bot>/ (one Muse computer can run several bots, each from its own chat)."""
    first = call("status")["out"].splitlines()[0]
    user = json.loads(first[4:])["username"] if first.startswith("BOT ") else ""
    slug = re.sub(r"[^a-z0-9_-]", "", str(user).lower())[:50]
    if not slug: raise RuntimeError("Switchboard Cloud didn't say which bot this is")
    return os.path.join(REQUESTS, slug)


def _ids(target, ev):
    """What tells an event from every other: the server's key, and its message id (each edit of it is another)."""
    out = [ev["key"]] if ev.get("key") else []
    return out + [(str(target), str(ev["message_id"]), ev.get("edited_at"))] if ev.get("message_id") is not None else out


def _known(d):
    """The _ids of every request already in pending/, processing/ or done/: a message is handed over once."""
    seen = set()
    for st in STATES:
        try: names = os.listdir(os.path.join(d, st))
        except FileNotFoundError: continue
        for n in names:
            if not n.endswith(".json"): continue
            try:
                with open(os.path.join(d, st, n), encoding="utf-8") as f: r = json.load(f)
            except (OSError, ValueError): continue
            for ev in r.get("events") or []:
                if isinstance(ev, dict): seen.update(_ids(r.get("target"), ev))
    return seen


def _strip_done(d):
    """Answered requests keep only what _known needs, their target and ids: no text stays behind. The oldest go."""
    done = os.path.join(d, "done"); names = sorted(os.listdir(done))
    for n in names[:-KEEP_DONE]:
        try: os.remove(os.path.join(done, n))
        except OSError: pass
    for n in names[-KEEP_DONE:]:
        p = os.path.join(done, n)
        try:
            with open(p, encoding="utf-8") as f: r = json.load(f)
            ids = {"target": r["target"], "events": [{k: e[k] for k in ("message_id", "edited_at", "key") if e.get(k) is not None} for e in r["events"] if e.get("message_id") is not None or e.get("key")]}
            if r != ids: _write(p, json.dumps(ids))
        except (OSError, ValueError, KeyError, TypeError, AttributeError): continue


def _summary(d, state, names, reqs, reread=False):
    lines = [f"TELEGRAM REQUESTS WAITING: process the {state} request file(s) {', '.join(names)} in {_home(os.path.join(d, state))}/ now, "
             f"as {_home(os.path.join(d, 'HANDLING.md'))} says, reply on Telegram, and write nothing visible in this chat unless a "
             "step needs the owner in the Muse app."]
    if reread: lines[0] += f" {_home(os.path.join(d, 'HANDLING.md'))} has a new step since you last read it: read the file again first."
    for r in reqs:
        for ev in r.get("events") or []:
            text = " ".join(str(ev.get("text") or ("/" + ev["command"] if ev.get("command") else "")).split())[:300]
            lines.append(f"- {r.get('target')} ({(r.get('chat') or {}).get('name') or ''}): {ev.get('from') or '?'}: {text}")
    return "\n".join(lines)


def queue():
    """The relay: take the bot's new events until NOTHING, write one request file per target into pending/, and print
    the summary that wakes the Muse chat (or NOTHING). Writes nothing it already handed over. Each take after the first says which
    events are saved (got), and only then does the server let go of them."""
    d = _req_dir()
    for st in STATES: os.makedirs(os.path.join(d, st), exist_ok=True)
    with open(os.path.join(d, ".queue.lock"), "w") as lock:   # one at a time: what a take brought can come again until it's saved
        with contextlib.suppress(OSError): fcntl.flock(lock, fcntl.LOCK_EX)
        return _queue(d)


def _queue(d):
    pend = os.path.join(d, "pending")
    _strip_done(d)
    seen, chat, saved, names, done, reread = _known(d), {}, [], [], [], False
    try:
        with open(os.path.join(d, "rules"), encoding="utf-8") as f: has = f.read().strip()
    except OSError: has = ""
    for _ in range(20):
        try: got = call("take", own_memory=True, rules=has.partition(".")[0], got=saved)
        except RuntimeError:
            if not names: raise
            return _summary(d, "pending", names, done, reread)   # these are saved; the rest comes with the next wake
        out, reqs, saved, reread = got["out"], {}, [], reread or bool(got.get("reread"))   # the Muse chat answers: no history (a server from before still sends it)
        if out.strip() == "NOTHING": break
        for line in out.splitlines():
            kind, _, raw = line.partition(" ")
            try: v = json.loads(raw)
            except ValueError: continue
            if kind == "CHAT": chat = v
            elif kind == "EVENT" and isinstance(v, dict) and "chat_id" in v:
                target = f"{v['chat_id']}:{v['thread_id']}" if v.get("thread_id") else str(v["chat_id"])
                ids = _ids(target, v); old = seen.intersection(ids); seen.update(ids)
                if v.get("key"): saved.append(v["key"])
                if old: continue
                r = reqs.setdefault(target, {"target": target, "chat": chat, "events": []})
                r["events"].append(v)
        for target, r in reqs.items():
            r["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            name = f"{time.time_ns()}-{re.sub(r'[^0-9a-z_-]', '_', target)}.json"
            _write(os.path.join(pend, name), json.dumps(r, ensure_ascii=False)); names.append(name); done.append(r)
    _keep_current(has, got)
    return _summary(d, "pending", names, done, reread) if names else "NOTHING"


def _sha(data): return hashlib.sha256(data).hexdigest()


def _me():
    """This program as the server has it: without the setup's id written into this copy."""
    with open(os.path.abspath(__file__), "rb") as f: return re.sub(rb'\nSETUP_FROM = "[0-9a-f]*"', b'\nSETUP_FROM = ""', f.read(), count=1)


def _keep_current(has, got):
    """After the messages are handed over: when the server's program or this bot's texts changed since they were saved here, save
    today's. has: the ids of what this bot's files were written from, "<texts>.<this program>". Whatever goes wrong, the messages
    are handed over all the same, and the next `sb queue` tries again. A server from before this names neither."""
    try:
        new = got.get("sb")
        if new and new != _sha(_me()) and os.path.abspath(__file__) == os.path.join(ROOT, "sb") and _servers() == {cloud_url()}:
            with urllib.request.urlopen(f"{cloud_url()}/muse/sb", timeout=30, context=CTX) as r: code = r.read()
            if _sha(code) != new: return
            compile(code, "sb", "exec")
            _write(os.path.join(ROOT, "sb"), code.decode(), 0o755)
            subprocess.run([sys.executable, os.path.join(ROOT, "sb"), BOT, "refresh"], capture_output=True, timeout=60)
        elif got.get("rules") and has != f"{got['rules']}.{_sha(_me())}": _save_files(call("refresh"), cloud_url())
    except Exception: pass


def _servers():
    """Every server the bots on this computer use: they share this file, and only one server can keep it as its own."""
    conf = _conf(); found = {conf["url"]} | {b["url"] for b in (conf.get("bots") or {}).values()}
    names = os.listdir(HOOKS) if os.path.isdir(HOOKS) else []
    return found | {u for u in (_hook_server(n[len("switchboard-"):-3]) for n in names if n.startswith("switchboard-") and n.endswith(".sh")) if u}


def _save_files(r, url):
    """This bot's folders, rules, hook prompt and hook script, as the server answered. -> (script path, prompt path)"""
    d = os.path.join(REQUESTS, r["requests"]); p = r.get("prompts") or {}
    for st in STATES: os.makedirs(os.path.join(d, st), exist_ok=True)
    _write(os.path.join(d, "HANDLING.md"), p.get("handling", "") + "\n")
    pp = os.path.join(d, "prompts", "relay.md"); _write(pp, p.get("relay", "") + "\n")
    script = hook_script(r["hook"], f"{url}/muse-bell/{r['bell']}/{r['lane']}", d)
    if r.get("rules"): _write(os.path.join(d, "rules"), f"{r['rules']}.{_sha(_me())}\n")   # last: written only when all of it is there
    return script, pp


def main(argv):
    global BOT, SETUP_SERVER
    args = list(argv)
    if args and args[0].startswith("@"): BOT = args.pop(0)
    c = args[:1]; n = len(args)
    if c == ["cloud"] and n in (2, 3):
        url = _check_url(args[1])
        conn = args[2] if n == 3 else connection_for(url)   # the name is the server's, whether or not setup passed it
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", conn): raise ValueError(f"not a connection name: {conn}")
        try: conf = _conf()
        except (OSError, ValueError): conf = {}
        conf.update(url=url, connection=conn)
        tmp = CONF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump(conf, f)
        os.replace(tmp, CONF)
        if os.path.exists(SIGN_IN): os.remove(SIGN_IN)   # setup starts: its card isn't made yet
        return f"CLOUD {url}"
    if c == ["sign-in"] and n == 1:
        os.makedirs(ROOT, exist_ok=True); open(SIGN_IN, "w").close()
        return f"SIGN_IN {_conf()['url']}/authorize?setup={secrets.token_urlsafe(18)}" + (f"&from={SETUP_FROM}" if SETUP_FROM else "")
    if c == ["health"]: return "running (Switchboard Cloud)"
    if c == ["hooks"]:
        SETUP_SERVER = True   # a bot moving servers gets its hook rung by the new one
        r = call("hooks")
        if not r.get("bell"): raise RuntimeError("Muse isn't turned on for this bot yet")
        if not r.get("identity"): raise RuntimeError("NO_IDENTITY: the bot has no name and picture yet. Do step 5 first (your picture and name, then SB identity), then run SB hooks again")
        url, conn = server()
        conf = _conf(); conf.setdefault("bots", {})[_slug()] = {"url": url, "connection": conn}   # this bot's from now on
        _write(CONF, json.dumps(conf))
        script, pp = _save_files(r, url)
        return "HOOK " + json.dumps({"hook": r["hook"], "script_path": script, "prompt_path": pp, "told": bool(r.get("told"))})
    if c == ["refresh"] and n == 1: _save_files(call("refresh"), cloud_url()); return "REFRESHED"   # `sb queue` runs it by itself
    if c == ["queue"] and n == 1: return queue()
    if c == ["identity"]:
        av, nm = os.path.join(ROOT, "avatar.png"), os.path.join(ROOT, "name.txt")
        name = open(nm, encoding="utf-8").readline().strip() if os.path.exists(nm) else ""
        return call("identity", [], name, _file(av) if os.path.exists(av) else None)["out"]
    if c in (["fetch-image"], ["fetch-file"]) and n == 2: return _save(call(args[0], args[1:])["file"])
    if c == ["send-file"] and n in (3, 4):
        return call("send-file", [args[1]] + args[3:], "", _file(args[2]))["out"]
    if c == ["group-photo"] and n == 3: return call("group-photo", [args[1]], "", _file(args[2]))["out"]
    if c in (["send"], ["progress"], ["edit"], ["group-desc"]) and n >= 2: return call(args[0], args[1:], sys.stdin.read())["out"]
    if c in (["take"], ["status"], ["skip"], ["claim"], ["react"], ["forget"], ["bots"], ["new-bot"]): return call(args[0], args[1:])["out"]
    raise ValueError("usage: sb cloud <url> [<connection>] | sign-in | bots | new-bot [<request>] | [@bot] status | hooks | identity | take | queue | send <chat> [--reply-to <id>] | "
                     "progress <chat> | skip <chat> | claim <chat> [<id>] | react <chat> <id> <emoji> | edit <chat> <id> | "
                     "send-file <chat> <path> [caption] | fetch-image <id> | fetch-file <id> | group-photo <chat> <path> | "
                     "group-desc <chat> | forget <chat>")


def _card_is_new():
    try: return time.time() - os.path.getmtime(SIGN_IN) < CARD_AGE
    except OSError: return False


def _main(argv):
    """main(), and for a setup command another look while there is no key (WAIT_LOGIN). Without one nothing was run."""
    cmd = next((a for a in argv if not a.startswith("@")), None)
    end = time.monotonic() + (WAIT_LOGIN if cmd in SETUP and _card_is_new() else 0)
    while True:
        try: return main(argv)
        except NeedsLogin:
            left = end - time.monotonic()
            if left <= 0: raise
            time.sleep(min(5, left))


def run(argv):
    """Exit codes: 0 ok, 1 error, 3 NEEDS_LOGIN."""
    try:
        print(_main(argv)); return 0
    except NeedsLogin:
        print("NEEDS_LOGIN"); return 3
    except (ValueError, RuntimeError, OSError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr); return 1


if __name__ == "__main__":
    if not os.path.exists(CONF) and sys.argv[1:2] != ["cloud"]:
        print("error: run  sb cloud <url>  first", file=sys.stderr); sys.exit(1)
    sys.exit(run(sys.argv[1:]))
