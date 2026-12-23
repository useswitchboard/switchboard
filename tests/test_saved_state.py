"""An update, and a rollback, lose nothing: people who set their bots up with one version of the server go on with
another as if nothing happened. Their sign-ins work, each bot has its owner, group, session and what was said, a message
that came before is answered after, and nobody is told or asked anything.

The people and bots are made up (make_people): Claude, Claude Duet, ChatGPT, Grok Bot and Muse on Telegram, and Claude
and ChatGPT on WhatsApp. tests/data/made-up-saved-state.json is what the server of the commit it names saved for them.
Every run starts this checkout's server on it (the update). For a rollback, CI doesn't have the old server's code, so
the test reads what this server saved as the old one would: opens it the same way, and wants everything it had written.

Before a deploy, the real thing with the live server's code from git, old -> new -> old -> new, and new people -> old:

    python3 tests/test_saved_state.py --with <the live commit>

After one, the file can be made again, so the next update is tested from there:

    python3 tests/test_saved_state.py --make <the live commit>"""
import base64, hashlib, hmac, json, os, re, subprocess, sys, tempfile, time, unittest, zlib

import signin
from outside import ROOT, SECRET, World, as_json, http, lines, until

FILE = os.path.join(ROOT, "tests", "data", "made-up-saved-state.json")
GROUP, TEAM = -1001, "Made-up team"
EVENT = {"name": "bot.inbox", "arguments": {"bot": "@bot4003"}, "delivery": {"mode": "webhook", "url": "https://chatgpt.test/callback",
         "secret": "whsec_" + "made/up/" * 4}}
WAITING = "are you there?"   # written before a server is replaced, answered after


# ---------------------------------------------------------------- the people
def make_people(w, root, made_up=False):
    """On the server in root, everyone signs in, sets their bot up and talks to it. Returns {who: what their app keeps}."""
    w.start(root, **({"MADE_UP": "1"} if made_up else {}))
    keys = [w.wa.agent(777 + i, user=f"user:{65 + i}", name="Ann", key=f"made-up-whatsapp-key-{i}") for i in (0, 1)]
    w.wa.keys[keys[1]].seq = 5000   # its messages' numbers aren't the other's
    who = {"claude": w.sign_in("claude", 60, 4001), "duet": w.sign_in("claude", 61, 4002), "chatgpt": w.sign_in("chatgpt", 62, 4003),
           "grokbot": w.sign_in("grokbot", 63, 4004), "muse": w.sign_in("muse", 64, 4005),
           "claude on WhatsApp": w.sign_in_whatsapp("claude", keys[0]),
           "chatgpt on WhatsApp": w.sign_in_whatsapp("chatgpt", keys[1])}
    # like every real bot, they have been through a restart (a WhatsApp bot goes by its agent's name only after one)
    w.start(root, **({"MADE_UP": "101"} if made_up else {}))
    setup = {"claude": dict(session_id="cse_made_up_1"), "duet": dict(session_id="duet", agent="duet"), "chatgpt": dict(session_id="madeup"),
             "claude on WhatsApp": dict(session_id="cse_made_up_2"), "chatgpt on WhatsApp": dict(session_id="madeup2")}
    for name, args in setup.items(): said(w.call(who[name], "router_setup", **args), "RUNNING ")
    for name in ("claude", "duet", "claude on WhatsApp"): w.call(who[name], "next_events", mcp_tool_timeout="2400000", wait_s=1)
    write(w, who["duet"], "hello")   # its waker waits until there is something to wake Duet for
    said(w.call(who["duet"], "wake_duet", mcp_tool_timeout="2400000", project="chan_made_up"), "WAKE")
    w.mcp(who["chatgpt"]["access"], "events/subscribe", **EVENT)
    who["grokbot"]["key"] = w.call(who["grokbot"], "webhook_key").split()[1]
    w.call(who["grokbot"], "set_router_webhook", url="https://grok.test/automations/webhook/made-up")
    who["muse"].update({k: v for k, v in w.muse(who["muse"], "hooks").items() if k in ("bell", "lane")}); take(w, who["muse"])
    # each says something and is answered; Claude's bot is in a group too, where it reads everything (/mode smart)
    for name in who: talk(w, name, who[name], "remember the number 7", "7, noted")
    w.update(4001, my_chat_member={"chat": {"id": GROUP, "type": "supergroup", "title": TEAM}, "from": {"id": 60, "first_name": "Ann"},
                                   "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}})
    until(lambda: w.told(4001, GROUP), "the welcome in the group")
    w.say(4001, 60, "/mode smart", chat=GROUP, title=TEAM)
    w.call(who["claude"], "next_events", wait_s=1)   # that it was added to the group
    for me in who.values(): me["bots"] = w.bots(me)
    return who


def leave_waiting(w, who):
    """A message each agent hasn't taken yet. ChatGPT and Grok Bot have none: they're sent theirs at once."""
    for name, me in who.items():
        if name not in ("chatgpt", "grokbot"): write(w, me, WAITING)
    for a in w.wa.keys.values():   # the server asks for what comes after it
        until(lambda: any(f"offset={a.seq}&" in path + "&" for _, path, _ in list(w.wa.log)), "WhatsApp's message to be taken")


def said(text, start):
    if not text.startswith(start): raise AssertionError(f"expected {start!r}, got: {text[:600]}")
    return text


def take(w, me):
    """Muse's worker takes what waits, until nothing does."""
    out = [""]
    while out[-1] != "NOTHING": out.append(w.muse(me, "take", own_memory=True)["out"])
    return "\n".join(out[1:-1])


def write(w, me, text):
    """The owner writes to their bot."""
    w.write(me["key"], text) if me["bot"].startswith("wa") else w.say(me["bot"], me["user"], text)


def hear(w, name, me, text):
    """The agent gets a message the way that agent does. Returns what it was given, and the batch it then answers."""
    if name == "muse":
        until(lambda: http(f"{w.up.base}/muse-bell/{me['bell']}/{me['lane']}?dry=1")[2].startswith(b"wake"), "Muse's bell")
        return take(w, me), None
    if name not in ("grokbot", "chatgpt"): return w.call(me, "next_events", wait_s=15), None
    # sent to it, signed with the key it was given: to Grok Bot's routine, or to ChatGPT as an event
    post = until(lambda: next((p for p in w.posts if text in p[2].decode()), None), f"{name} to be sent {text!r}")
    w.posts.remove(post); _, head, body = post; d = json.loads(body); mac = lambda key, over: hmac.new(key, over.encode() + body, "sha256")
    if name == "grokbot":
        t, sig = re.fullmatch(r"t=(\d+),v1=(\w+)", head["Authorization"]).groups()
        if sig != mac(me["key"].encode(), f"{t}.").hexdigest(): raise AssertionError("not signed with the routine's key")
        return d["answer"], None
    sig = mac(base64.b64decode(EVENT["delivery"]["secret"][6:]), f"{head['webhook-id']}.{head['webhook-timestamp']}.").digest()
    if head["webhook-signature"] != "v1," + base64.b64encode(sig).decode(): raise AssertionError("not signed with the event's secret")
    return d["data"]["answer"], d["data"]["batch"]


def chat_of(me): return me["bot"][2:] if me["bot"].startswith("wa") else str(me["user"])


def told(w, me): return w.wrote(me["key"]) if me["bot"].startswith("wa") else w.told(me["bot"], chat_of(me))


def talk(w, name, me, text, reply, wrote=False):
    """The owner writes (or wrote, before the update), the agent gets it as the owner's, and its answer reaches the chat."""
    if not wrote: write(w, me, text)
    got, batch = hear(w, name, me, text)
    owner = "owner" in got.lower()   # Muse's says so since 78fc610
    if text not in got or me.setdefault("as_owner", owner) and not owner: raise AssertionError(f"{name}: the owner's {text!r} isn't in what the agent got: {got[:900]}")
    if name == "muse": said(w.muse(me, "send", chat_of(me), stdin=reply)["out"], "sent")
    else: said(w.call(me, "send", chat=chat_of(me), text=reply, **({"batch": batch} if batch else {})), "sent")
    until(lambda: any(reply in t for t in told(w, me)), f"{name}'s answer in the chat")
    me["last"] = reply
    return got


def check(w, who, answer="7!"):
    """The server was replaced: everyone goes on as before."""
    for name, me in who.items():
        n, last = me.pop("told", 0), me["last"]
        if w.bots(me) != me["bots"]: raise AssertionError(f"{name}: the bot is no longer the same: {w.bots(me)} was {me['bots']}")
        replies = [answer]
        if name not in ("chatgpt", "grokbot"): talk(w, name, me, WAITING, "here", wrote=True); replies.insert(0, "here")
        got = talk(w, name, me, "what number?", answer)
        if name != "muse" and last not in got: raise AssertionError(f"{name}: what was said before is gone: {got}")   # Muse has its own memory
        if told(w, me)[n:] != replies: raise AssertionError(f"{name}'s owner was told something else too: {told(w, me)[n:]}")
        st, t = signin.refresh(w.up.base, me)
        if st != 200 or w.bots(me) != me["bots"]: raise AssertionError(f"{name}: the sign-in's refresh answered {st} {t}")
    w.say(4001, 99, "let me in", name="Eve")   # not the owner: no answer, and the agent never hears of it
    w.say(4001, 67, "hello all", name="Bob", chat=GROUP, title=TEAM)
    got = w.call(who["claude"], "next_events", wait_s=15)
    if "hello all" not in got or '"maybe_for_you": true' not in got or TEAM not in got: raise AssertionError(f"the group in smart mode isn't as it was: {got}")
    if "let me in" in got or w.told(4001, 99): raise AssertionError("someone who isn't the owner got through")


# ---------------------------------------------------------------- saved state, as 78fc610 writes and reads it. A copy, to
# hold later servers to: it changes only when no server that could be rolled back to writes this format any more
def _keys(purpose):
    root = hashlib.sha256(b"switchboard-keybox:" + SECRET.encode()).digest()
    return [hmac.new(root, purpose + k, hashlib.sha256).digest() for k in (b"enc", b"mac")]


def _xor(key, nonce, data):
    pad = b"".join(hmac.new(key, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest() for i in range(len(data) // 32 + 1))
    return bytes(a ^ b for a, b in zip(data, pad))


def seal(files):
    """{file: text} -> a row's data."""
    enc, mac = _keys(b"snapshot:"); nonce = os.urandom(16)
    box = nonce + _xor(enc, nonce, zlib.compress(json.dumps({f: base64.b64encode(t.encode()).decode() for f, t in files.items()}).encode()))
    return "v1." + base64.urlsafe_b64encode(box + hmac.new(mac, b"v1" + box, hashlib.sha256).digest()).decode()


def unseal(box, what, purpose=b"snapshot:"):
    enc, mac = _keys(purpose); raw = base64.urlsafe_b64decode(box[3:]) if box.startswith("v1.") else b""
    if len(raw) < 48 or raw[-32:] != hmac.new(mac, b"v1" + raw[:-32], hashlib.sha256).digest():
        raise AssertionError(f"the old server can't open {what} as it's saved now, and would lose it after a rollback")
    return _xor(enc, raw[:16], raw[16:-32])


def saved(w):
    """What the server saved: {row: {file: text}}."""
    return {k: {f: base64.b64decode(b).decode() for f, b in json.loads(zlib.decompress(unseal(v, k))).items()} for k, v in sorted(w.rows.items())}


def parsed(files):
    """{file: what it holds}: JSON, JSON lines or text, and WhatsApp's keys opened (each start seals them again)."""
    out = {}
    for f, text in files.items():
        try: out[f] = [json.loads(ln) for ln in text.splitlines()] if f.endswith(".jsonl") else json.loads(text)
        except ValueError: out[f] = text
        if f == "wa_keys.sealed.json": out[f]["keys"] = [unseal(k, f, b"").decode() for k in out[f]["keys"]]
    return out


def lost(old, new, where):
    """What the old server wrote that isn't there any more, or isn't the same. More than it wrote is fine."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [x for k in old for x in (lost(old[k], new[k], f"{where} {k}") if k in new else [f"{where} {k}: gone"])]
    return [] if old == new else [f"{where}: {str(old)[:80]} is now {str(new)[:80]}"]


def unlike(olds, new, where):
    """Where new isn't shaped like what the old server wrote there (olds): a field all of them have is missing, or holds
    another kind of value. Keys that are ids or secrets, not names, stand for each other."""
    kind = lambda v: "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else type(v).__name__
    if kind(new) not in {kind(o) for o in olds}: return [f"{where}: a {kind(new)}, was a {kind(olds[0])}"]
    olds = [o for o in olds if kind(o) == kind(new)]; out = []
    if isinstance(new, list) and any(olds): out = [x for v in new for x in unlike([v for o in olds for v in o], v, where + " item")]
    if isinstance(new, dict):
        name = lambda k: re.fullmatch("[A-Za-z_]{1,20}", k)
        out = [f"{where} {k}: gone" for k in set.intersection(*map(set, olds)) if name(k) and k not in new]
        for k, v in new.items():
            was = [o[k] for o in olds if k in o] if name(k) else [x for o in olds for j, x in o.items() if not name(j)]
            if was: out += unlike(was, v, f"{where} {k if name(k) else '<id>'}")
    return out


def load():
    """The committed state: ({row: {file: text}}, the rest of the file)."""
    with open(FILE, encoding="utf-8") as f: d = json.load(f)
    text = lambda v: json.dumps(v) if isinstance(v, dict) else "\n".join(v) if isinstance(v, list) else v
    return {row: {f: text(v) for f, v in files.items()} for row, files in d.pop("state").items()}, d


def restored(w, d, rows):
    """The world as it was when the state was saved: the rows in the database, the bots' names, WhatsApp's agents."""
    w.rows.update({k: seal(v) for k, v in rows.items()}); w.tg.names = d["names"]
    for key, a in d["whatsapp"].items(): w.wa.agent(a["id"], a["user"], "Ann", key=key); w.wa.keys[key].seq = a["next"]


class TestSavedState(unittest.TestCase):
    def test_an_update_and_what_a_rollback_would_find(self):
        rows, d = load(); old = f"the server of {d['commit'][:7]}"
        with World() as w:
            restored(w, d, rows)
            w.start(at=d["saved_at"] + 60).stop()   # it only started: everything saved is still there
            now = saved(w)
            wrong = [x for k in rows for x in lost(parsed(rows[k]), parsed(now.get(k, {})), k)]
            if wrong: self.fail("\n".join([f"{old} saved this, and wouldn't find it if it came back after this server's start:"] + wrong[:20]))
            s = w.start(at=d["saved_at"] + 120)
            try: check(w, d["people"])
            except AssertionError as e: self.fail(f"on the state {old} saved: {e}")
            s.stop()
            now = saved(w)
            now = {k: parsed(files) for k, files in now.items()}
            wrong = [x for k in rows for f, was in parsed(rows[k]).items() if f in now[k] for x in unlike([was], now[k][f], f"{k} {f}")]
            if wrong: self.fail("\n".join([f"{old} couldn't read what this server saved for the same people:"] + wrong[:20]))
            for name, me in d["people"].items():   # what's new since then is where that server looks for it
                oauth = now["cloud"]["oauth.json"]; t = oauth["tokens"].get(hashlib.sha256(me["access"].encode()).hexdigest()) or {}
                self.assertIn(me["bot"], oauth["grants"].get(t.get("grant"), {}).get("bots", []), f"{name}: {old} wouldn't know the refreshed sign-in")
                if name != "muse":
                    self.assertEqual(now["bot:" + me["bot"]][f"history/{chat_of(me)}.jsonl"][-1]["text"], me["last"], f"{name}: {old} wouldn't know the last answer")

    def test_people_who_start_on_this_server_could_go_back(self):
        """The same people set up on this server: it saves the files the old one did, with the same fields."""
        rows, d = load(); at_any_time = lambda files: {re.sub(r"\d{10,}", "<time>", f): v for f, v in parsed(files).items()}
        with World() as w:
            leave_waiting(w, make_people(w, ROOT)); w.up.stop(); now = saved(w)
        wrong = []
        for k in rows:
            was, new = at_any_time(rows[k]), at_any_time(now.get(k, {}))
            wrong += [x for f in was for x in (unlike([was[f]], new[f], f"{k} {f}") if f in new else [f"{k} {f}: gone"])]
        if wrong: self.fail("\n".join([f"the server of {d['commit'][:7]} couldn't read what this server saves for new people:"] + wrong[:20]))


# ---------------------------------------------------------------- with the old server's own code
def code_of(commit, folder):
    """The server of a commit, in folder."""
    tar = subprocess.run(["git", "-C", ROOT, "archive", commit, "server"], check=True, stdout=subprocess.PIPE).stdout
    subprocess.run(["tar", "-x", "-C", folder], input=tar, check=True)
    return folder


def make(root, commit):
    with World() as w:
        who = make_people(w, root, made_up=True); leave_waiting(w, who); s = w.up; saved_at = s.now()
        w.tg.names = {b: p["name"] for b, m, p in w.tg.calls if m == "setMyName"}; s.stop()
        rows = saved(w)
        wa = {k: {"id": a.id, "user": a.user, "next": a.seq} for k, a in w.wa.keys.items()}
    def shown(text):
        if text.startswith("{") and "\n" not in text and json.dumps(json.loads(text)) == text: return json.loads(text)
        return lines(text)
    with open(FILE, "w", encoding="utf-8") as f:
        f.write(as_json({"about": "Made up. Nobody's bots, chats or sign-ins: a test server saved this for the people in tests/test_saved_state.py, "
                                  "who talk to fake Telegram and WhatsApp servers. Written by: python3 tests/test_saved_state.py --make " + commit[:7],
                         "commit": commit, "saved_at": round(saved_at), "people": who, "names": w.tg.names, "whatsapp": wa,
                         "state": {k: {n: shown(t) for n, t in files.items()} for k, files in rows.items()}}))
    print("wrote", os.path.relpath(FILE, ROOT))


def both_ways(root, commit):
    with World() as w:
        who = make_people(w, root); print(f"{commit[:7]}: {len(who)} people set their bots up")
        for n, (to, what) in enumerate(((ROOT, "updated to this checkout"), (root, f"rolled back to {commit[:7]}"), (ROOT, "updated again"))):
            leave_waiting(w, who)
            for me in who.values(): me["told"] = len(told(w, me))
            s = w.start(to); check(w, who, f"7, answer {n}")
            if not any("handover: the previous server saved its state" in ln for ln in s.log): raise AssertionError("no handover: " + "".join(s.log[:20]))
            print(f"{what}: everyone goes on as before")
    with World() as w:
        who = make_people(w, ROOT); leave_waiting(w, who); del who["muse"]["as_owner"]
        for me in who.values(): me["told"] = len(told(w, me))
        w.start(root); check(w, who); print(f"people who set up on this checkout, rolled back to {commit[:7]}: everyone goes on as before")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("--with", "--make"): sys.exit("usage: python3 tests/test_saved_state.py --with|--make <commit>")
    commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "--verify", sys.argv[2] + "^{commit}"], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()
    with tempfile.TemporaryDirectory() as folder: (both_ways if sys.argv[1] == "--with" else make)(code_of(commit, folder), commit)
