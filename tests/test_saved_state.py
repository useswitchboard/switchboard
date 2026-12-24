"""An update, and a rollback, lose nothing: people who set their bots up with one version of the server go on with
another as if nothing happened. Their sign-ins work, each bot has its owner, group, session and what was said, a message
that came before is answered after, and nobody is told or asked anything.

The people and bots are made up: Claude, Claude Duet, ChatGPT, Grok Bot and Muse on Telegram, and Claude and ChatGPT on
WhatsApp (make_people); Dots, someone with two linked accounts, and one sign-in with bots on both apps (make_more_people).
tests/data/made-up-saved-state.json is what the server of the commit it names saved for them.
Every run starts this checkout's server on it (the update). For a rollback, CI doesn't have the old server's code, so
the test reads what this server saved as the old one would: opens it the same way, and wants everything it had written.

Before a deploy, the real thing with the live server's code from git, old -> new -> old -> new, and new people -> old:

    python3 tests/test_saved_state.py --with <the live commit>

After one, the file can be made again, so the next update is tested from there:

    python3 tests/test_saved_state.py --make <the live commit>

--add puts someone new in the file, saved by the commit it names, and leaves everyone who's there as they are."""
import base64, collections, hashlib, hmac, json, os, re, subprocess, sys, tempfile, time, unittest, zlib

import signin
from outside import DOTS, ROOT, SECRET, World, as_json, http, lines, until

FILE = os.path.join(ROOT, "tests", "data", "made-up-saved-state.json")
GROUP, TEAM = -1001, "Made-up team"
EVENT = {"name": "bot.inbox", "arguments": {"bot": "@bot4003"}, "delivery": {"mode": "webhook", "url": "https://chatgpt.test/callback",
         "secret": "whsec_" + "made/up/" * 4}}
SENT = {"chatgpt": "chatgpt.test", "grokbot": "grok.test", "dots": "dots.test"}   # who is sent each message at once, and where; the others ask
WAITING = "are you there?"   # written before a server is replaced, answered after


# ---------------------------------------------------------------- the people
def make_people(w, root, made_up=0):
    """On the server in root, everyone signs in, sets their bot up and talks to it. Returns {who: what their app keeps}.
    made_up: the number their tokens and ids start from, for state to commit."""
    w.start(root, **({"MADE_UP": str(made_up)} if made_up else {}))
    keys = [w.wa.agent(777 + i, user=f"user:{65 + i}", name="Ann", key=f"made-up-whatsapp-key-{i}") for i in (0, 1)]
    w.wa.keys[keys[1]].seq = 5000   # its messages' numbers aren't the other's
    who = {"claude": w.sign_in("claude", 60, 4001), "duet": w.sign_in("claude", 61, 4002), "chatgpt": w.sign_in("chatgpt", 62, 4003),
           "grokbot": w.sign_in("grokbot", 63, 4004), "muse": w.sign_in("muse", 64, 4005),
           "claude on WhatsApp": w.sign_in_whatsapp("claude", keys[0]),
           "chatgpt on WhatsApp": w.sign_in_whatsapp("chatgpt", keys[1])}
    # like every real bot, they have been through a restart (a WhatsApp bot goes by its agent's name only after one)
    w.start(root, **({"MADE_UP": str(made_up + 100)} if made_up else {}))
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


def make_more_people(w, root, made_up=0, at=None):
    """More people, on the server in root: Dots; "linked", who added a bot from a second Telegram account; and "both apps", with
    two Telegram bots and two WhatsApp agents on one sign-in. Each more bot of a sign-in is an entry of its own ("on")."""
    w.start(root, at, **({"MADE_UP": str(made_up)} if made_up else {}))
    keys = [w.wa.agent(779 + i, user="user:71", name="Ann", key=f"made-up-whatsapp-key-{2 + i}") for i in (0, 1)]   # one number's
    for i, key in enumerate(keys): w.wa.keys[key].seq = 7000 + 2000 * i
    who = {"dots": dict(w.sign_in("chatgpt", 68, 4006), agent=DOTS),
           "linked": dict(w.sign_in("claude", 69, 4007), several=True), "linked, from the second account": {"on": "linked", "user": 70, "bot": "4008"},
           "both apps": dict(w.sign_in("claude", 72, 4009), several=True), "both apps, another bot": {"on": "both apps", "user": 72, "bot": "4010"},
           "both apps, on WhatsApp": {"on": "both apps", "key": keys[0], "bot": "wa779"},
           "both apps, another on WhatsApp": {"on": "both apps", "key": keys[1], "bot": "wa780"}}
    who = with_sign_ins(who)
    for me in who.values():
        if "on" in me: add_bot(w, me)
    w.start(root, w.up.now() if at else None, **({"MADE_UP": str(made_up + 100)} if made_up else {}))
    for i, (name, me) in enumerate(who.items()):
        if name == "dots":
            said(w.call(me, "router_setup", session_id="madeup3", name="Pip"), "RUNNING ")
            w.mcp(me["access"], "events/subscribe", DOTS, **dict(EVENT, arguments={"bot": "@bot4006"}, delivery=dict(EVENT["delivery"], url="https://dots.test/callback")))
        else:
            said(w.call(me, "router_setup", session_id=f"cse_made_up_{2 + i}"), "RUNNING ")
            w.call(me, "next_events", mcp_tool_timeout="2400000", wait_s=1)
    for name, me in who.items(): talk(w, name, me, "remember the number 7", "7, noted")
    for name, me in who.items():
        if "on" not in me: me["bots"] = w.bots(me)
    return who


def with_sign_ins(who):
    """An entry that's "on" another one has that one's sign-in, as it is by then."""
    return {name: collections.ChainMap(me, who[me["on"]]) if "on" in me else me for name, me in who.items()}


def plain(who): return {name: me.maps[0] if "on" in me else me for name, me in who.items()}


def add_bot(w, me):
    """The agent asks for another bot, and the person adds it from the account that me names: a Telegram account of theirs, or
    a WhatsApp agent. An account that's new to the sign-in gets its owner's Approve first, and is linked by that."""
    sign_in, bot = me.maps[1], me["bot"]
    rid = json.loads(said(w.call(sign_in, "add_bot"), "ADD ")[4:])["request"]
    if "key" in me.maps[0]:
        http(w.up.base + "/whatsapp/key", {"key": me["key"], "login": {"add": rid}}); w.write(me["key"], "hi"); asker = "The WhatsApp number ending"
    else:
        w.say(1000, me["user"], f"/start add_{rid}"); asker = "A Telegram account"
        w.update(1000, managed_bot={"user": {"id": me["user"], "first_name": "Ann"}, "bot": {"id": int(bot), "username": f"bot{bot}"}})
    question = lambda: next((m for m in w.tg.chat(1000, sign_in["user"]).values() if asker in m["text"] and '"lk:' in m.get("reply_markup", "")), None)
    joined = lambda: json.loads(http(w.up.base + f"/add/poll?r={rid}")[2])["status"] == "done"
    until(lambda: joined() or question(), "the bot to join, or the owner to be asked")   # a linked account's joins by itself
    if not joined():
        signin.tap(w.up.base, w.tg, sign_in["user"], json.loads(question()["reply_markup"])["inline_keyboard"][0][0]["callback_data"])
    said(w.call(sign_in, "add_bot", request=rid), "ADDED ")
    if "key" not in me.maps[0]: until(lambda: f'"@bot{bot}"' in w.bots(me), f"bot {bot} to start")


def everyone(w, root): return {**make_people(w, root), **make_more_people(w, root)}


def leave_waiting(w, who):
    """A message each agent hasn't taken yet. ChatGPT, Dots and Grok Bot have none: they're sent theirs at once."""
    for name, me in who.items():
        if name not in SENT: write(w, me, WAITING)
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
    if name not in SENT: return w.call(me, "next_events", wait_s=15), None
    # sent to it, signed with the key it was given: to Grok Bot's routine, or to ChatGPT or Dots as an event
    post = until(lambda: next((p for p in w.posts if p[0] == SENT[name] and text in p[2].decode()), None), f"{name} to be sent {text!r}")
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


def asked(w, me):
    """What the manager bot told them, or asked."""
    return w.told(1000, me["user"]) if "user" in me else []


def linked(w, user):
    """The accounts /mybots shows as linked with this one."""
    w.say(1000, user, "/mybots"); signin.tap(w.up.base, w.tg, user, "m:links:")
    return [b[0]["callback_data"].split(":", 2)[2] for b in json.loads(w.tg.by(1000, "editMessageText")[-1]["reply_markup"])["inline_keyboard"] if "Unlink " in b[0]["text"]]


def count(w, who):
    """Before the server is replaced: how much each of them was told so far."""
    for me in who.values(): me["told"], me["asked"] = len(told(w, me)), len(asked(w, me))


def check(w, who, answer="7!"):
    """The server was replaced: everyone goes on as before."""
    before = {name: me.pop("asked", 0) for name, me in who.items()}
    for name, me in who.items():
        n, last = me.pop("told", 0), me["last"]
        if w.bots(me) != me["bots"]: raise AssertionError(f"{name}: the bot is no longer the same: {w.bots(me)} was {me['bots']}")
        replies = [answer]
        if name not in SENT: talk(w, name, me, WAITING, "here", wrote=True); replies.insert(0, "here")
        got = talk(w, name, me, "what number?", answer)
        if name != "muse" and last not in got: raise AssertionError(f"{name}: what was said before is gone: {got}")   # Muse has its own memory
        if told(w, me)[n:] != replies: raise AssertionError(f"{name}'s owner was told something else too: {told(w, me)[n:]}")
        if "on" in me: continue   # its sign-in was refreshed with the first bot's
        st, t = signin.refresh(w.up.base, me)
        if st != 200 or w.bots(me) != me["bots"]: raise AssertionError(f"{name}: the sign-in's refresh answered {st} {t}")
    for name, me in who.items():
        if asked(w, me)[before[name]:]: raise AssertionError(f"the manager bot wrote to {name}'s owner: {asked(w, me)[before[name]:]}")
    for user, want in ((69, {"tg:69", "tg:70"}), (70, {"tg:69", "tg:70"}), (72, {"tg:72", "wa:user:71"})):
        if set(linked(w, user)) != want: raise AssertionError(f"{user}'s linked accounts aren't {want} any more: {linked(w, user)}")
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
    d["people"] = with_sign_ins(d["people"])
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
            leave_waiting(w, everyone(w, ROOT)); w.up.stop(); now = saved(w)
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


def saved_by(w, who):
    """The server is stopped: what the file holds of these people."""
    leave_waiting(w, who); saved_at = w.up.now()
    w.tg.names = {b: p["name"] for b, m, p in w.tg.calls if m == "setMyName"}; w.up.stop()
    def shown(text):
        if text.startswith("{") and "\n" not in text and json.dumps(json.loads(text)) == text: return json.loads(text)
        return lines(text)
    return {"saved_at": round(saved_at), "people": plain(who), "names": w.tg.names,
            "whatsapp": {k: {"id": a.id, "user": a.user, "next": a.seq} for k, a in w.wa.keys.items()},
            "state": {k: {n: shown(t) for n, t in files.items()} for k, files in saved(w).items()}}


def write_file(d):
    with open(FILE, "w", encoding="utf-8") as f: f.write(as_json(d))
    print("wrote", os.path.relpath(FILE, ROOT))


def make(root, commit):
    with World() as w: got = saved_by(w, {**make_people(w, root, 1), **make_more_people(w, root, 201)})
    write_file({"about": "Made up. Nobody's bots, chats or sign-ins: a test server saved this for the people in tests/test_saved_state.py, "
                         "who talk to fake Telegram and WhatsApp servers. Written by: python3 tests/test_saved_state.py --make " + commit[:7],
                "commit": commit, **got})


def add(root, commit):
    """make_more_people into the file, next to who's there, on a server of their own at the time the others were saved."""
    with open(FILE, encoding="utf-8") as f: d = json.load(f)
    if commit != d["commit"]: sys.exit(f"the file is {d['commit'][:7]}'s: --add that one, or --make it all again")
    with World() as w: got = saved_by(w, make_more_people(w, root, 201, d["saved_at"] - 120))
    if got.pop("saved_at") > d["saved_at"]: sys.exit("that took too long: try again")
    def join(old, new, where=""):
        for k, v in new.items():
            if k not in old: old[k] = v
            elif isinstance(v, dict): join(old[k], v, f"{where} {k}")
            elif isinstance(v, list): old[k] += [x for x in v if x not in old[k]]
            elif v != old[k]: sys.exit(f"already in the file:{where} {k}")
    join(d, got); write_file(d)


def both_ways(root, commit):
    with World() as w:
        who = everyone(w, root); print(f"{commit[:7]}: {sum('on' not in me for me in who.values())} people set their {len(who)} bots up")
        for n, (to, what) in enumerate(((ROOT, "updated to this checkout"), (root, f"rolled back to {commit[:7]}"), (ROOT, "updated again"))):
            leave_waiting(w, who)
            count(w, who)
            s = w.start(to); check(w, who, f"7, answer {n}")
            if not any("handover: the previous server saved its state" in ln for ln in s.log): raise AssertionError("no handover: " + "".join(s.log[:20]))
            print(f"{what}: everyone goes on as before")
    with World() as w:
        who = everyone(w, ROOT); leave_waiting(w, who); del who["muse"]["as_owner"]
        count(w, who)
        w.start(root); check(w, who); print(f"people who set up on this checkout, rolled back to {commit[:7]}: everyone goes on as before")


DO = {"--with": both_ways, "--make": make, "--add": add}

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in DO: sys.exit("usage: python3 tests/test_saved_state.py --with|--make|--add <commit>")
    commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "--verify", sys.argv[2] + "^{commit}"], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()
    with tempfile.TemporaryDirectory() as folder: DO[sys.argv[1]](code_of(commit, folder), commit)
