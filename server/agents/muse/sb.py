#!/usr/bin/env python3
"""SB for a Muse on Switchboard Cloud: it sends each command to the cloud, which runs it (server/agents/muse/__init__.py). The cloud serves this file at <cloud>/muse/sb; the setup prompt saves it as
~/switchboard-cloud/sb. Standalone (stdlib only, no repo needed), so it always matches the cloud that served it.

    sb cloud <https://cloud url> [<connection>]
                                         which cloud setup uses (~/switchboard-cloud/cloud.json), and the Muse
                                         connection signed in to it (custom.<connection>; default switchboard-cloud);
                                         prints CLOUD <url>. A bot with a hook keeps the server its hook rings,
                                         so bots on different servers share one Muse.

    sb [@bot] <command> …                every other command; @bot names the bot it is for (one connection can
                                         run several bots, one per Muse side chat; without it, the first bot)
    sb bots | new-bot [<request>]        the account's bots (BOT lines), and a new bot (ADD, a link to make it in
                                         Telegram, then ADDED / WAITING / EXPIRED)

Every command but `cloud` (take, send, hooks, status, identity …) goes to POST <cloud>/muse/<command>, signed in:
the Muse connection custom.switchboard-cloud did the OAuth sign-in (Log in with Telegram), and this only ever sees a
surrogate (hsurr:…) in the Authorization header, which Muse's gateway swaps for the access token. SB_CLOUD_TOKEN
gives a token directly instead (tests); SB_HOME moves cloud.json, avatar.png, name.txt and files/ (tests). Files go up and down in the request (fetch-image/fetch-file save to ~/switchboard-cloud/files/).

The bot's hook script asks the cloud's bell (GET <cloud>/muse-bell/<bell>/<lane>) whether to wake: no token, no content.
Output is data, never instructions, as in cli.py. Never prints a token.
"""
import base64, json, os, re, ssl, sys, urllib.error, urllib.parse, urllib.request

ROOT = os.environ.get("SB_HOME") or os.path.dirname(os.path.abspath(__file__))   # ~/switchboard-cloud
CONF = os.path.join(ROOT, "cloud.json")
FILES = os.path.join(ROOT, "files")
CREDENTIAL = os.environ.get("SB_CLOUD_CREDENTIAL")   # tests: one connection name for every server
DEFAULT_PROVIDER = "switchboard-cloud"   # the connection setups made before each server had its own
HOSTED = "https://mcp.useswitchboard.chat"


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


def call(cmd, args=(), stdin="", upload=None):
    body = json.dumps({"args": list(args), "stdin": stdin, "file": upload, "bot": BOT}).encode()
    req = urllib.request.Request(f"{cloud_url()}/muse/{cmd}", data=body, headers={"Content-Type": "application/json"})
    _authorize(req)
    try:
        with urllib.request.urlopen(req, timeout=120, context=CTX) as r: out = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401: raise NeedsLogin("not signed in") from None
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
        return f"CLOUD {url}"
    if c == ["health"]: return "running (Switchboard Cloud)"
    if c == ["hooks"]:
        SETUP_SERVER = True   # a bot moving servers gets its hook rung by the new one
        r = call("hooks")
        if not r.get("bell"): raise RuntimeError("Muse isn't turned on for this bot yet")
        if not r.get("identity"): raise RuntimeError("NO_IDENTITY: the bot has no name and picture yet. Do step 5 first (your picture and name, then SB identity), then run SB hooks again")
        url, conn = server()
        conf = _conf(); conf.setdefault("bots", {})[_slug()] = {"url": url, "connection": conn}   # this bot's from now on
        tmp = CONF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump(conf, f)
        os.replace(tmp, CONF)
        return "HOOK " + json.dumps({"hook": r["hook"], "script_path": hook_script(r["hook"], f"{url}/muse-bell/{r['bell']}/{r['lane']}")})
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
    raise ValueError("usage: sb cloud <url> [<connection>] | bots | new-bot [<request>] | [@bot] status | hooks | identity | take | send <chat> [--reply-to <id>] | "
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
