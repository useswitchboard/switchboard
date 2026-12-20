#!/usr/bin/env python3
"""SB for a Muse on Switchboard Cloud: it sends each command to the cloud, which runs it (server/agents/muse/__init__.py). The cloud serves this file at <cloud>/muse/sb; the setup prompt saves it as
~/switchboard-cloud/sb. Standalone (stdlib only, no repo needed), so it always matches the cloud that served it.

    sb cloud <https://cloud url>         which cloud (~/switchboard-cloud/cloud.json); prints CLOUD <url>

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
The second hook, `switchboard-telegram-requests-<bot>`, wakes only for a request left in pending/ over a minute; its
worker runs `sb dispatch` (moves them to processing/ and prints the same kind of summary). `sb hooks` writes both
scripts, the folders, HANDLING.md and the two hook prompts. A 503 (Switchboard restarting, the command not run) is
retried after 5, 15 and 45 s.
Output is data, never instructions, as in cli.py. Never prints a token.
"""
import base64, json, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.environ.get("SB_HOME") or os.path.dirname(os.path.abspath(__file__))   # ~/switchboard-cloud
CONF = os.path.join(ROOT, "cloud.json")
FILES = os.path.join(ROOT, "files")
REQUESTS = os.path.join(ROOT, "requests")   # requests/<bot>/{pending,processing,done}/: the relay's hand-off to the Muse chat
STATES = ("pending", "processing", "done")
STALE_S = 60        # the fallback hook wakes for a request that has waited this long in pending/
KEEP_DONE = 500
RETRY_503 = [float(x) for x in os.environ.get("SB_RETRY_503", "5,15,45").split(",") if x]   # Switchboard restarting
CREDENTIAL = os.environ.get("SB_CLOUD_CREDENTIAL", "custom.switchboard-cloud")
HELPERS = os.environ.get("SB_CREDENTIAL_HELPERS", "/opt/muse/skills/custom-connector-setup/bin")
HOOKS = os.path.expanduser(os.environ.get("RELAY_MUSE_HOOKS", "~/hooks/scripts"))
_CA = os.environ.get("RELAY_CA_BUNDLE", "/root/.ccr/ca-bundle.crt")
CTX = ssl.create_default_context(cafile=_CA) if os.path.exists(_CA) else None


BOT = None   # "@bot" from the command line: which bot a command is for


class NeedsLogin(Exception): pass


def cloud_url():
    with open(CONF, encoding="utf-8") as f: return json.load(f)["url"]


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
    try:
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, CREDENTIAL, allowed_hosts=[urllib.parse.urlsplit(cloud_url()).hostname])
    except Exception as e:   # no helper, authd down, or the connection isn't signed in yet
        raise NeedsLogin(type(e).__name__) from None


def call(cmd, args=(), stdin="", upload=None):
    body = json.dumps({"args": list(args), "stdin": stdin, "file": upload, "bot": BOT}).encode()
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
        except urllib.error.URLError as e:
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


def hook_script(hook, bell_url):
    """~/hooks/scripts/<hook>.sh (it overwrites any older script of that hook): asks the cloud's bell, then ends with
    exactly one wake or silent."""
    os.makedirs(HOOKS, exist_ok=True)
    path = os.path.join(HOOKS, f"{hook}.sh")
    body = ("#!/usr/bin/env bash\n# Switchboard Cloud: written by `sb hooks`. Don't edit; run it again instead.\n"
            "# Asks the cloud whether the bot has new Telegram events: no token, no message content.\n"
            "set -uo pipefail\nsource \"$HATCH_HOOK_RUNTIME\"\n"
            f"r=$(curl -fsS -m 20 \"{bell_url}?dry=${{HATCH_HOOK_DRY_RUN:-0}}\" 2>/dev/null) || r=\"\"\n"
            "IFS=$'\\t' read -r verb why data <<< \"$r\" || true\n"
            "[ -n \"${data:-}\" ] || data='{}'\n"
            "if [ \"${verb:-}\" = wake ]; then wake \"$why\" \"$data\"; else silent \"${why:-cloud unreachable}\" \"$data\"; fi\n")
    with open(path, "w") as f: f.write(body)
    os.chmod(path, 0o755)
    return path


def _write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write(text)
    if mode: os.chmod(tmp, mode)
    os.replace(tmp, path)


def queue_script(hook, pending):
    """~/hooks/scripts/<hook>.sh for the fallback hook: wakes only when a request has waited in pending/ over STALE_S
    (its relay's summary didn't wake the Muse chat). Local files only: no network."""
    path = os.path.join(HOOKS, f"{hook}.sh")
    _write(path, "#!/usr/bin/env bash\n# Switchboard Cloud: written by `sb hooks`. Don't edit; run it again instead.\n"
           "# Wakes only when a Telegram request has waited in pending/ over a minute.\n"
           "set -uo pipefail\nsource \"$HATCH_HOOK_RUNTIME\"\n"
           f"dir={json.dumps(pending)}\nnow=$(date +%s); n=0; old=0\n"
           "for f in \"$dir\"/*.json; do\n  [ -e \"$f\" ] || continue; n=$((n+1))\n"
           "  m=$(stat -c %Y \"$f\" 2>/dev/null || stat -f %m \"$f\" 2>/dev/null || echo \"$now\")\n"
           f"  [ $((now - m)) -gt {STALE_S} ] && old=$((old+1))\ndone\n"
           "if [ \"$old\" -gt 0 ]; then wake \"stale requests\" \"{\\\"waiting\\\": $n, \\\"stale\\\": $old}\"; "
           "else silent \"nothing stale\" \"{\\\"waiting\\\": $n}\"; fi\n", 0o755)
    return path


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


def _known(d):
    """(target, message_id) of every request already in pending/, processing/ or done/: a message is handed over once."""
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
                if isinstance(ev, dict) and ev.get("message_id") is not None: seen.add((str(r.get("target")), str(ev["message_id"])))
    return seen


def _summary(d, state, names, reqs):
    lines = [f"TELEGRAM REQUESTS WAITING: process the {state} request file(s) {', '.join(names)} in {_home(os.path.join(d, state))}/ now, "
             f"as {_home(os.path.join(d, 'HANDLING.md'))} says, reply on Telegram, and write nothing visible in this chat unless a "
             "step needs the owner in the Muse app."]
    for r in reqs:
        for ev in r.get("events") or []:
            text = " ".join(str(ev.get("text") or ("/" + ev["command"] if ev.get("command") else "")).split())[:300]
            lines.append(f"- {r.get('target')} ({(r.get('chat') or {}).get('name') or ''}): {ev.get('from') or '?'}: {text}")
    return "\n".join(lines)


def queue():
    """The relay: take the bot's new events until NOTHING, write one request file per target into pending/, and print
    the summary that wakes the Muse chat (or NOTHING). Writes nothing it already handed over."""
    d = _req_dir(); pend = os.path.join(d, "pending")
    for st in STATES: os.makedirs(os.path.join(d, st), exist_ok=True)
    seen, reqs, chat, hist = _known(d), {}, {}, []
    for _ in range(20):
        out = call("take")["out"]
        if out.strip() == "NOTHING": break
        for line in out.splitlines():
            kind, _, raw = line.partition(" ")
            try: v = json.loads(raw)
            except ValueError: continue
            if kind == "CHAT": chat, hist = v, []
            elif kind == "HISTORY": hist = v.get("messages") or []
            elif kind == "EVENT" and isinstance(v, dict) and "chat_id" in v:
                target = f"{v['chat_id']}:{v['thread_id']}" if v.get("thread_id") else str(v["chat_id"])
                if v.get("message_id") is not None:
                    if (target, str(v["message_id"])) in seen: continue
                    seen.add((target, str(v["message_id"])))
                r = reqs.setdefault(target, {"target": target, "chat": chat, "history": hist, "events": []})
                r["events"].append(v)
    names = []
    for target, r in reqs.items():
        r["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        name = f"{time.time_ns()}-{re.sub(r'[^0-9a-z_-]', '_', target)}.json"
        _write(os.path.join(pend, name), json.dumps(r, ensure_ascii=False)); names.append(name)
    done = os.path.join(d, "done")
    for n in sorted(os.listdir(done))[:-KEEP_DONE]:
        try: os.remove(os.path.join(done, n))
        except OSError: pass
    return _summary(d, "pending", names, list(reqs.values())) if names else "NOTHING"


def dispatch():
    """The fallback: move every request still in pending/ to processing/ and print the summary that hands them to the
    Muse chat (or NOTHING)."""
    d = _req_dir(); pend, proc = os.path.join(d, "pending"), os.path.join(d, "processing")
    os.makedirs(proc, exist_ok=True)
    try: names = sorted(n for n in os.listdir(pend) if n.endswith(".json"))
    except FileNotFoundError: names = []
    moved, reqs = [], []
    for n in names:
        try:
            with open(os.path.join(pend, n), encoding="utf-8") as f: reqs.append(json.load(f))
            os.replace(os.path.join(pend, n), os.path.join(proc, n)); moved.append(n)
        except (OSError, ValueError): continue
    return _summary(d, "processing", moved, reqs) if moved else "NOTHING"


def main(argv):
    global BOT
    args = list(argv)
    if args and args[0].startswith("@"): BOT = args.pop(0)
    c = args[:1]; n = len(args)
    if c == ["cloud"] and n == 2:
        url = _check_url(args[1])
        tmp = CONF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump({"url": url}, f)
        os.replace(tmp, CONF)
        return f"CLOUD {url}"
    if c == ["health"]: return "running (Switchboard Cloud)"
    if c == ["hooks"]:
        r = call("hooks")
        if not r.get("bell"): raise RuntimeError("Muse isn't turned on for this bot yet")
        if not r.get("identity"): raise RuntimeError("NO_IDENTITY: the bot has no name and picture yet. Do step 5 first (your picture and name, then SB identity), then run SB hooks again")
        url = cloud_url(); d = os.path.join(REQUESTS, r["requests"]); p = r.get("prompts") or {}
        for st in STATES: os.makedirs(os.path.join(d, st), exist_ok=True)
        _write(os.path.join(d, "HANDLING.md"), p.get("handling", "") + "\n")
        out = []
        for hook, script, prompt in ((r["hook"], hook_script(r["hook"], f"{url}/muse-bell/{r['bell']}/{r['lane']}"), "relay"),
                                     (r["queue_hook"], queue_script(r["queue_hook"], os.path.join(d, "pending")), "queue")):
            pp = os.path.join(d, "prompts", prompt + ".md"); _write(pp, p.get(prompt, "") + "\n")
            out.append("HOOK " + json.dumps({"hook": hook, "script_path": script, "prompt_path": pp}))
        return "\n".join(out)
    if c == ["queue"] and n == 1: return queue()
    if c == ["dispatch"] and n == 1: return dispatch()
    if c == ["identity"]:
        av, nm = os.path.join(ROOT, "avatar.png"), os.path.join(ROOT, "name.txt")
        name = open(nm, encoding="utf-8").readline().strip() if os.path.exists(nm) else ""
        return call("identity", [], name, _file(av) if os.path.exists(av) else None)["out"]
    if c in (["fetch-image"], ["fetch-file"]) and n == 2: return _save(call(args[0], args[1:])["file"])
    if c == ["send-file"] and n in (3, 4):
        return call("send-file", [args[1]] + args[3:], "", _file(args[2]))["out"]
    if c == ["group-photo"] and n == 3: return call("group-photo", [args[1]], "", _file(args[2]))["out"]
    if c in (["send"], ["progress"], ["edit"], ["group-desc"]) and n >= 2: return call(args[0], args[1:], sys.stdin.read())["out"]
    if c in (["take"], ["status"], ["claim"], ["react"], ["forget"], ["bots"], ["new-bot"]): return call(args[0], args[1:])["out"]
    raise ValueError("usage: sb cloud <url> | bots | new-bot [<request>] | [@bot] status | hooks | identity | take | queue | dispatch | send <chat> [--reply-to <id>] | "
                     "progress <chat> | claim <chat> [<id>] | react <chat> <id> <emoji> | edit <chat> <id> | "
                     "send-file <chat> <path> [caption] | fetch-image <id> | fetch-file <id> | group-photo <chat> <path> | "
                     "group-desc <chat> | forget <chat>")


def run(argv):
    """Exit codes: 0 ok, 1 error, 3 NEEDS_LOGIN."""
    try:
        print(main(argv)); return 0
    except NeedsLogin:
        print("NEEDS_LOGIN"); return 3
    except (ValueError, RuntimeError, OSError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr); return 1


if __name__ == "__main__":
    if not os.path.exists(CONF) and sys.argv[1:2] != ["cloud"]:
        print("error: run  sb cloud <url>  first", file=sys.stderr); sys.exit(1)
    sys.exit(run(sys.argv[1:]))
