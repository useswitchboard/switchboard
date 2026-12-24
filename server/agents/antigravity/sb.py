#!/usr/bin/env python3
"""sb: Switchboard for an Antigravity chat, which can't add a connector by itself. It signs in and calls the
connector's tools (POST <cloud>/mcp). The cloud serves this file at <cloud>/antigravity/sb with its own address in
CLOUD; the setup saves it as ~/.switchboard-cloud/<host>/sb. Standalone (Python's own library only).

    sb login               LINK <url> for the person to open, or SIGNED_IN
    sb login wait          waits for them: SIGNED_IN, WAITING (run it again) or EXPIRED (start over)
    sb tools               the tools, with their arguments
    sb <tool> ['<json>']   calls a tool. "-" reads the arguments from the input; pictures and files are saved, and
                           their paths printed

The sign-in returns to <cloud>/antigravity/signed-in, which keeps its code for this script (a code is worth nothing
without the verifier in pending.json). The tokens stay in login.json, which only this user can read: never printed."""
import base64, fcntl, hashlib, json, os, re, secrets, sys, time, urllib.error, urllib.parse, urllib.request

CLOUD = os.environ.get("SB_CLOUD") or "{{PUBLIC}}"
ROOT = os.path.dirname(os.path.abspath(__file__))
LOGIN, PENDING = os.path.join(ROOT, "login.json"), os.path.join(ROOT, "pending.json")
WAIT, GIVE_UP = 500, 1500   # one `login wait` (Antigravity stops a command at 10 minutes), and when a link nobody used is given up
RETRY_503 = (5, 15, 45)   # Switchboard is restarting, and didn't run the call

CLOUD_HOME = "/home/antigravity"   # the home folder of a cloud chat's computer (2026-12-23)
ON_COMPUTER = ("ON_COMPUTER: nothing was changed. This chat runs on the person's computer. Unless they already chose that, ask them: "
               "\"This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Antigravity open. Should I set it up here anyway? "
               "If so, when Antigravity asks to allow a Switchboard command, choose the \"Yes, and always allow\" that ends with \"in this conversation\": otherwise it asks again before "
               "every answer. To have your bot answer all the time, start a new chat with Remote instead of This Computer, and paste the setup link there.\" On any kind of yes (yes, go, sure), call listen again with \"on_computer\": true.")


class NeedsLogin(Exception): pass


def read(path):
    try:
        with open(path, encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return {}


def save(path, obj):
    tmp = f"{path}.{os.getpid()}"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f: json.dump(obj, f)
    os.replace(tmp, path)


def http(path, body=None, headers=None, timeout=100):
    """-> (status, body bytes)"""
    req = urllib.request.Request(CLOUD + path, data=body, headers={"User-Agent": "switchboard-sb", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()


def token_call(**form):
    code, out = http("/token", urllib.parse.urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    if code in (400, 401): return None
    if code != 200: raise OSError(f"Switchboard answered {code}")
    got = json.loads(out)
    save(LOGIN, {"client_id": form["client_id"], "access": got["access_token"], "refresh": got["refresh_token"],
                 "exp": time.time() + got.get("expires_in", 3600) - 300})
    return got["access_token"]


def token(stale=None):
    """The access token, refreshed when it's old or was refused (stale). One process refreshes at a time."""
    with open(os.path.join(ROOT, "lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = read(LOGIN)
        if not d: raise NeedsLogin
        if d["exp"] > time.time() and d["access"] != stale: return d["access"]
        got = token_call(grant_type="refresh_token", refresh_token=d["refresh"], client_id=d["client_id"])
        if not got: raise NeedsLogin
        return got


def rpc(method, params=None):
    body, tok, waits = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(), token(), list(RETRY_503)
    fresh = False
    while True:
        code, out = http("/mcp", body, {"Authorization": "Bearer " + tok, "Content-Type": "application/json",
                                        "Accept": "application/json, text/event-stream"})
        if code == 401 and not fresh: tok, fresh = token(stale=tok), True; continue
        if code == 401: raise NeedsLogin
        if code == 503 and waits: time.sleep(waits.pop(0)); continue
        if code != 200: raise OSError(f"Switchboard answered {code}")
        lines = [ln[6:] for ln in out.decode().splitlines() if ln.startswith("data: ")]   # a tool's answer is a stream
        if not lines and not out.startswith(b"{"): raise OSError("the connection ended before the answer: check whether it was done before you try again")
        got = json.loads(lines[-1] if lines else out)
        if "error" in got: raise OSError(got["error"].get("message", "error"))
        return got["result"]


def login():
    try: token(); return "SIGNED_IN"
    except NeedsLogin: pass
    back = CLOUD + "/antigravity/signed-in"
    code, out = http("/register", json.dumps({"client_name": "Antigravity", "redirect_uris": [back]}).encode(), {"Content-Type": "application/json"})
    if code != 201: raise OSError(f"Switchboard answered {code}")
    p = {"client_id": json.loads(out)["client_id"], "verifier": secrets.token_urlsafe(48), "state": secrets.token_urlsafe(32), "back": back, "at": time.time()}
    save(PENDING, p)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(p["verifier"].encode()).digest()).rstrip(b"=").decode()
    return "LINK " + CLOUD + "/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": p["client_id"], "redirect_uri": back, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": p["state"], "resource": CLOUD + "/mcp"})


def login_wait():
    p = read(PENDING)
    if not p: return login()
    if time.time() > p["at"] + GIVE_UP: os.remove(PENDING); return "EXPIRED"
    end = time.time() + WAIT
    while time.time() < end:
        code, out = http("/antigravity/code", json.dumps({"state": p["state"]}).encode(), {"Content-Type": "application/json"})
        got = json.loads(out) if code == 200 else {}
        if got.get("code"):
            ok = token_call(grant_type="authorization_code", code=got["code"], client_id=p["client_id"], redirect_uri=p["back"], code_verifier=p["verifier"])
            os.remove(PENDING)
            return "SIGNED_IN" if ok else "EXPIRED"
        if got.get("error"): os.remove(PENDING); return "EXPIRED"
        time.sleep(2)
    return "WAITING"


def kept(name, data):
    """A picture or file from a chat, saved: its path."""
    folder = os.path.join(ROOT, "files"); os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, secrets.token_hex(4) + "-" + (re.sub(r"[^\w.-]+", "_", os.path.basename(name)).lstrip(".")[-80:] or "file"))
    with open(path, "wb") as f: f.write(base64.b64decode(data))
    return "SAVED " + path


def call(name, args):
    res = rpc("tools/call", {"name": name, "arguments": args})
    out = []
    for c in res.get("content", []):
        r = c.get("resource") or {}
        if c.get("type") == "text": out.append(c["text"])
        elif c.get("type") == "image": out.append(kept("picture." + c.get("mimeType", "image/jpeg").split("/")[-1], c["data"]))
        elif r.get("blob"): out.append(kept(urllib.parse.unquote(r.get("uri", "file")), r["blob"]))
        elif r.get("text"): out.append(r["text"])
    return "\n".join(out), 1 if res.get("isError") else 0


def main(argv):
    if not argv: print(__doc__); return 2
    try:
        if argv[0] == "login": print(login_wait() if argv[1:] == ["wait"] else login()); return 0
        if argv[0] == "tools":
            for t in rpc("tools/list")["tools"]:
                print(f"{t['name']}: {t.get('description', '')}\n  {json.dumps(t['inputSchema'].get('properties', {}))}\n")
            return 0
        raw = sys.stdin.read() if argv[1:] == ["-"] else argv[1] if argv[1:] else "{}"
        try: args = json.loads(raw)
        except ValueError as e: print(f"error: the arguments aren't JSON ({e})"); return 2
        if argv[0] == "listen" and os.path.expanduser("~") != CLOUD_HOME and not args.get("on_computer"): print(ON_COMPUTER); return 0
        out, code = call(argv[0], args); print(out); return code
    except NeedsLogin: print("NEEDS_LOGIN: run sb login"); return 3
    except (OSError, ValueError) as e: print(f"error: {str(e)[:300]}"); return 1


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
