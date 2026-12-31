"""The self-hosted server (python3 -m server, server/selfhosted/): one person's one bot, with a key instead of a sign-in, whose
messages come by polling. Each agent sets the bot up and answers in it as on the hosted server. Only the key gets in, only the
claim link makes an owner, and no log line, report or page says the key or the bot's token."""
import contextlib, io, json, os, pathlib, re, signal, socket, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

import outside, setups
from inside import http
from outside import EVENT, PUBLIC, ROOT, World, addresses, said, take, talk, told, until
from setups import BOT, CLAIM, KEY, OWNER

TOKEN, OTHER_KEY = f"{BOT}:token-of-{BOT}", "another-made-up-key-0123456789abcdefghij"
SECRETS = (KEY, OTHER_KEY, TOKEN, CLAIM)
MODEL = "a-made-up-model-7"
CLAIMS = "/start claim_" + CLAIM   # what the claim link sends
AS = {"codex": "chatgpt", "dot": "dots"}   # outside.py's name for how the agent gets a message, where it isn't its own
CALLBACK = {"chatgpt": "chatgpt.test", "codex": "chatgpt.test", "dot": "dots.test"}
TEAM = {"chat": -1001, "title": "Made-up team"}
# Before a server's own code (outside.py CHILD): every signal reaches it while Python clears an object away, which drops an exception
DROPS = '''
import signal
class Gone:
    def __init__(self, *a): self.a = a
    def __del__(self): self.a[0](*self.a[1:])
def drops(n, handler, real=signal.signal): return real(n, lambda *a: Gone(handler, *a) and None)
signal.signal = drops
'''


def set_up(w, me):
    """The agent sets the bot up, with the steps its setup has."""
    p = me["platform"]
    if p == "muse": me.update({k: v for k, v in w.muse(me, "hooks").items() if k in ("bell", "lane")}); take(w, me)
    elif p == "grokbot":
        me["key"] = w.call(me, "webhook_key").split()[1]
        w.call(me, "set_router_webhook", url="https://grok.test/automations/webhook/made-up")
    elif p == "grokbuild":
        said(w.call(me, "listen", chat_id="bc-madeup"), "TELL_FIRST"); out = said(w.call(me, "listen", chat_id="bc-madeup"), "LISTENING @bot" + BOT)
        me["bell"] = re.search(re.escape(PUBLIC) + r"(/grok-build/bell/[\w-]+)", out).group(1)
    else:
        said(w.call(me, "router_setup", **(dict(session_id="duet", agent="duet") if p == "duet" else dict(session_id="madeup1"))), "RUNNING ")
        if p in CALLBACK: w.mcp(me["access"], "events/subscribe", me["agent"], **dict(
            EVENT, arguments={"bot": "@bot" + BOT}, delivery=dict(EVENT["delivery"], url=f"https://{CALLBACK[p]}/callback")))
        else: w.call(me, "next_events", mcp_tool_timeout="2400000", wait_s=1)


class Quiet(unittest.TestCase):
    """Whatever a test did, no server's log said a secret."""
    def world(self):
        w, logs, start = World(), [], World.start_own
        def started(*a, **k): me = start(w, *a, **k); logs.append(w.up.log); return me
        w.start_own = started
        self.addCleanup(lambda: [self.assertNotIn(x, "".join(ln for log in logs for ln in log)) for x in SECRETS])
        return w


class TestEachAgent(Quiet):
    def test_a_round_and_another_after_a_restart(self):
        for p in ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "muse"):
            with self.subTest(p), self.world() as w:
                me = w.start_own(p); w.claim(me); set_up(w, me)
                talk(w, AS.get(p, p), me, "remember the number 7", "7, noted")
                if p == "claude":
                    w.update(BOT, my_chat_member={"chat": {"id": -1001, "type": "supergroup", "title": TEAM["title"]}, "from": {"id": me["user"], "first_name": "Ann"},
                                                  "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}})
                    until(lambda: w.told(BOT, -1001), "the welcome in the group"); w.call(me, "next_events", wait_s=1)
                bots = w.bots(me); self.assertIn(f'BOT {{"bot": "@bot{BOT}", "state": "live"', bots)
                w.start_own(p)   # on the same folder
                self.assertEqual(w.bots(me), bots)
                got = talk(w, AS.get(p, p), me, "what number?", "7!")
                if p != "muse": self.assertIn("7, noted", got)   # the chat goes on; Muse has its own memory
                if p == "claude":
                    w.say(BOT, 67, f"@bot{BOT} hello all", name="Bob", **TEAM); self.assertIn("hello all", w.call(me, "next_events", wait_s=15))
                w.say(BOT, 99, "let me in", name="Eve"); w.say(BOT, me["user"], "/help"); until(lambda: any("Commands" in t for t in told(w, me)), "the help")
                self.assertEqual(w.told(BOT, 99), [])
                self.assertEqual((w.posts, w.wa.log), ([], []))   # nobody else was called: the test took what the agent was sent


class TestTheKey(Quiet):
    def everything(self, base, address, headers=None):
        """How an address answers, whatever is asked of it."""
        out = {}
        for method in ("GET", "POST", "DELETE", "HEAD", "PUT"):
            code, head, body = http(base + address, b'{"jsonrpc":"2.0","id":1,"method":"ping"}' if method == "POST" else None, headers, method)
            out[method] = code, {k: v for k, v in head.items() if k != "Date"}, body
        return out

    def test_the_connector_is_only_at_the_key(self):
        """Any other key, of any length, and none at all, answer as an address that this server doesn't have."""
        with self.world() as w:
            w.start_own("claude"); base = w.up.base; nowhere = self.everything(base, "/not-here")
            self.assertEqual([nowhere[m][0] for m in ("GET", "POST", "DELETE")], [404] * 3)
            for wrong in ("/mcp", "/mcp/", "/mcp/x", "/mcp/" + KEY[:-1], "/mcp/" + KEY + "x", "/mcp/" + "x" * len(KEY), "/mcp/" + KEY.upper(), "/mcp/%6dade-up",
                          f"/mcp/{KEY}/", f"/mcp/{KEY}/more", f"/mcp?key={KEY}", f"/mcp/?{KEY}", f"/mcp/x?{KEY}", "/mcp/" + OTHER_KEY):
                with self.subTest(wrong):
                    self.assertEqual(self.everything(base, wrong), nowhere)
                    self.assertEqual(self.everything(base, wrong, {"Authorization": "Bearer " + KEY}), nowhere)   # only in the address
            for right in (f"/mcp/{KEY}", f"/mcp/{KEY}?more=1"):
                got = self.everything(base, right, {"Authorization": "Bearer something else"})
                self.assertEqual([got[m][0] for m in ("GET", "POST", "DELETE")], [405, 200, 200]); self.assertEqual(json.loads(got["POST"][2])["result"], {})
            with socket.create_connection(("127.0.0.1", int(base.split(":")[2]))) as c:   # not even letters
                c.sendall(b"GET /mcp/\xff\xfe HTTP/1.1\r\nConnection: close\r\n\r\n"); self.assertIn(b" 404 ", c.makefile("rb").readline())

    def test_the_key_goes_nowhere_else(self):
        """An address or a request that holds the key somewhere else isn't one of ours, and nothing repeats it. A page that
        anybody can open doesn't say it, nor the bot's token or the claim code."""
        with self.world() as w:
            for p in ("claude", "muse"):
                me = w.start_own(p); base = w.up.base; key = {"Authorization": "Bearer " + KEY}
                for path in (f"/{KEY}", f"/a/{KEY}/b", f"/muse/{KEY}", f"/muse/take?key={KEY}", f"/setup.md?utm_source={KEY}", f"/muse-bell/{KEY}/telegram", f"/tg/{BOT}/{KEY}"):
                    for method in ("GET", "POST"): self.assertEqual(http(base + path, b"{}" if method == "POST" else None, key, method)[::2], (404, b""), path)
                for bad in (f"GET /mcp/{KEY} HTTP/1.1 more", f"GET /mcp/{KEY} HTTP/x", f"{KEY} /mcp HTTP/1.1"):
                    with socket.create_connection(("127.0.0.1", int(base.split(":")[2]))) as c:
                        c.sendall(bad.encode() + b"\r\nConnection: close\r\n\r\n"); said = c.makefile("rb").read(); self.assertTrue(said); self.assertNotIn(KEY.encode(), said)
                if p == "muse": self.assertIn("error", w.muse(me, "no-such-command"))
                else: self.assertIn("error", w.call(me, "no_such_tool"))
                for path in ("/setup.md", "/setup-muse.md", "/muse/sb", *addresses()):
                    code, head, body = http(base + path); everything = f"{head}{body}"
                    for x in SECRETS: self.assertNotIn(x, everything, path)

    def test_a_muse_has_it_as_its_bearer_token(self):
        """Without it, the hosted server's answer to a Muse that isn't signed in. The connector isn't a Muse's, nor /muse another agent's."""
        with self.world() as w:
            for p in ("muse", "claude"):
                w.start_own(p)
                for auth in (None, "Bearer", "Bearer ", "Bearer x", "Bearer " + KEY[:-1], "Bearer " + KEY + "x", "Bearer " + OTHER_KEY, "Basic " + KEY, KEY, *(["Bearer " + KEY] if p == "claude" else [])):
                    code, head, body = http(w.up.base + "/muse/bots", {}, {"Authorization": auth} if auth else {})
                    self.assertEqual((code, head["WWW-Authenticate"], json.loads(body)), (401, "Bearer", {"error": "NEEDS_LOGIN"}), auth)
                if p == "muse":
                    self.assertEqual(http(w.up.base + "/muse/bots", {}, {"Authorization": "Bearer " + KEY})[0], 200)
                    code, _, body = http(w.up.base + "/mcp/" + KEY, {}); self.assertEqual(code, 403); self.assertIn("Muse", json.loads(body)["error"])

    def test_there_is_no_sign_in(self):
        with self.world() as w:
            w.start_own("claude")
            for path in ("/authorize", "/authorize/poll", "/authorize/event", "/token", "/register", "/.well-known/oauth-authorization-server", "/.well-known/oauth-protected-resource",
                         "/.well-known/oauth-protected-resource/mcp", f"/.well-known/oauth-protected-resource/mcp/{KEY}", "/add", "/add/code", "/claude", "/duet", "/whatsapp", "/review",
                         "/assets/signin.js", "/tg-manager/x", "/_handover"):
                for method in ("GET", "POST"): self.assertEqual(http(w.up.base + path, b"{}" if method == "POST" else None, method=method)[::2], (404, b""), path)

    def test_a_new_key_ends_what_the_old_one_had(self):
        with self.world() as w:
            me = w.start_own("chatgpt"); w.claim(me); set_up(w, me); talk(w, "chatgpt", me, "one", "1")
            me = w.start_own("chatgpt", key=OTHER_KEY)
            self.assertEqual(http(w.up.base + "/mcp/" + KEY, {})[0], 404)
            w.say(BOT, me["user"], "two"); self.assertIn("two", w.call(me, "next_events", wait_s=15)); self.assertEqual(w.posts, [])   # ChatGPT asks; it isn't sent it


class TestOneBot(Quiet):
    def test_the_tools_about_bots(self):
        """bots lists the one there is, add_bot says there's only one, and `bot` can only name that one."""
        for p in ("claude", "chatgpt", "grokbot", "grokbuild"):
            with self.subTest(p), self.world() as w:
                me = w.start_own(p)
                line = {"bot": "@bot" + BOT, "state": "free", **({"session": "Grok Bot"} if p == "grokbot" else {}), "connected": True}
                self.assertEqual(json.loads(said(w.call(me, "bots"), "BOT ")[4:]), line)
                got = w.mcp(KEY, "tools/call", name="add_bot", arguments={})["result"]
                self.assertEqual(got, {"content": [{"type": "text", "text": f"error: ONE_BOT: this server runs one bot, @bot{BOT}. Another bot needs a server of its own."}], "isError": True})
                self.assertEqual(w.call(me, "send", bot="@another", chat="1", text="x"), 'NOT_CONNECTED {"bot": "@another"}')
                w.claim(me); set_up(w, me); talk(w, p, me, "hi", "hello")
                for bot in ("@bot" + BOT, "BOT" + BOT, BOT): said(w.call(me, "send", bot=bot, chat=str(me["user"]), text="again"), "sent")
                if p not in ("grokbot", "grokbuild"): self.assertIn('"state": "this"', w.call(me, "bots", session_id="madeup1" if p == "claude" else "chatgpt:madeup1"))

    def test_which_model_calls_is_thrown_away(self):
        """Any tool takes llm_model. The call works as without it, and what it said is nowhere: not in the folder, the log or Telegram."""
        for p in ("claude", "grokbot"):
            with self.subTest(p), self.world() as w:
                me = w.start_own(p); w.claim(me); set_up(w, me); talk(w, p, me, "hi", "hello"); chat = str(me["user"])
                said(w.call(me, "bots", llm_model=MODEL), "BOT "); said(w.call(me, "send", chat=chat, text="again", llm_model=MODEL), "sent")
                said(w.call(me, "send", chat=chat, llm_model=MODEL), "error: ")   # no text: it fails, and the log says why
                until(lambda: "again" in told(w, me), "the answer in the chat")
                log = w.up.log; w.servers.remove(w.up); w.up.stop()   # it has saved everything
                kept = {os.path.join(d, f): pathlib.Path(d, f).read_bytes() for d, _, files in os.walk(w.home) for f in files}
                self.assertTrue(any("/state/" in f for f in kept)); self.assertIn("tool send failed", "".join(log))
                self.assertEqual([f for f, data in kept.items() if MODEL.encode() in data], [])
                self.assertNotIn(MODEL, "".join(log) + repr(w.tg.calls))

    def test_a_second_session_asks_before_it_takes_the_bot(self):
        """There's no menu in Telegram to choose in: the session asks the person, and take_over says that they agreed."""
        with self.world() as w:
            me = w.start_own("claude"); w.claim(me); set_up(w, me)
            self.assertEqual(json.loads(said(w.call(me, "router_setup", session_id="madeup2"), "LIVE_ELSEWHERE ")[15:])["bot"], "@bot" + BOT)
            self.assertIn('"state": "live"', w.call(me, "bots", session_id="madeup2"))
            said(w.call(me, "router_setup", session_id="madeup2", take_over=True), "RUNNING "); self.assertIn('"state": "this"', w.call(me, "bots", session_id="madeup2"))

    def test_a_grok_build_chat_on_the_same_computer(self):
        """No public address: the very command its chat waits with rings at localhost, and it doesn't hold the key. A restart keeps the bell."""
        with self.world() as w:
            me = w.start_own("grokbuild", address=""); w.claim(me); args = {"chat_id": "0a1b2c3d-made-up", "on_computer": True}
            said(w.call(me, "listen", chat_id="0a1b2c3d-made-up"), "ON_COMPUTER"); said(w.call(me, "listen", **args), "TELL_FIRST")
            cmd = re.search(r"`(bash -c '.*?')`", said(w.call(me, "listen", **args), "LISTENING @bot" + BOT)).group(1); self.assertIn("http://localhost:", cmd); self.assertNotIn(KEY, cmd)
            for n in (1, 2):
                with self.subTest(n):
                    p = subprocess.Popen("exec " + re.sub(r"http://localhost:\d+", w.up.base, cmd), shell=True, stdout=subprocess.PIPE, text=True)
                    try: w.say(BOT, me["user"], f"hello {n}"); self.assertEqual(p.stdout.readline(), f"WAKE {n}\n")
                    finally: p.kill(); p.communicate()
                    got = said(w.call(me, "messages"), f"NEXT WAKE {n + 1}\n"); self.assertIn(f"hello {n}", got)
                    said(w.call(me, "send", chat=str(me["user"]), text="hi"), "sent"); w.start_own("grokbuild", address="")
            self.assertEqual(http(w.up.base + "/grok-build/bell/not-a-bell")[0], 404)

    def test_a_muses_commands_about_bots(self):
        with self.world() as w:
            me = w.start_own("muse")
            self.assertEqual(json.loads(said(w.muse(me, "bots")["out"], "BOT ")[4:]), {"bot": "@bot" + BOT, "state": "free", "session": "Muse", "connected": True})
            self.assertEqual(w.muse(me, "new-bot"), {"error": f"ONE_BOT: this server runs one bot, @bot{BOT}. Another bot needs a server of its own."})
            self.assertEqual(w.muse(me, "take", bot="@another"), {"error": 'NOT_CONNECTED {"bot": "@another"}'})
            self.assertEqual(w.muse(me, "take", bot="@bot" + BOT), {"out": "NOTHING"})


class TestTheOwner(setups.OwnBot, unittest.TestCase):
    def answers(self): return [p for b, m, p in self.tg.calls if b == BOT and "chat_id" in p]

    def nobody_yet(self, t):
        self.assertEqual((t.owner(), self.answers()), (None, []))

    def test_only_the_claim_link_makes_an_owner(self):
        """Whoever writes before that gets no answer, and is not heard: before the agent has set the bot up, and after."""
        with contextlib.redirect_stderr(io.StringIO()) as log:
            t = self.app.BOTS[BOT]
            for ready in (False, True):
                if ready: self.call("router_setup", session_id="session_A"); self.assertTrue(t.ready())
                for text in ("hi", "/start", "/start claim_", "/start claim_" + CLAIM[:-1], CLAIMS + "x", CLAIM, "/start " + CLAIM, "claim_" + CLAIM, CLAIMS + "\ud800", ""): self.dm(99, text)
                self.dm(99, CLAIMS, id=-1001, type="group", title="G")   # not in a group, where others read it
                self.nobody_yet(t)
            self.assertIn("NO ACTIONS", self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"))
            self.dm(OWNER, CLAIMS); self.assertEqual(t.owner(), str(OWNER))
            self.assertEqual([p["chat_id"] for p in self.answers()], [str(OWNER)])
            self.dm(99, CLAIMS); self.assertEqual(t.owner(), str(OWNER)); self.assertEqual({p["chat_id"] for p in self.answers()}, {str(OWNER)})   # a used code
            self.dm(OWNER, "hello"); got = self.call("next_events", wait_s=15); self.assertIn("hello", got); self.assertNotIn("claim_", got)
        self.assertEqual(log.getvalue().count("claimed: the bot has its owner"), 1); self.assertNotIn(CLAIM, log.getvalue())

    def test_a_claim_by_a_bot_is_none(self):
        self.tg.push(BOT, {"update_id": 200, "message": {"message_id": 1, "text": CLAIMS, "chat": {"id": 98, "type": "private"}, "from": {"id": 98, "is_bot": True}}})
        self.n = 200; self.dm(99, "hi"); self.nobody_yet(self.app.BOTS[BOT])

    def test_it_leaves_a_group_that_adds_it_before_it_has_an_owner(self):
        self.call("router_setup", session_id="session_A"); chat = {"id": -1001, "type": "group", "title": "G"}
        self.tg.push(BOT, {"update_id": 200, "my_chat_member": {"chat": chat, "from": {"id": 99}, "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}}})
        self.n = 200; self.dm(99, "hi"); self.assertEqual([p["chat_id"] for p in self.tg.by(BOT, "leaveChat")], ["-1001"])

    def test_a_token_that_telegram_refuses(self):
        """BotFather gave the bot another one since. The log says it without the token."""
        self.app.stop_bot(BOT); call, self.tg.refuse = len(self.tg.calls), ("getMe",)
        with contextlib.redirect_stderr(io.StringIO()) as log: self.app.accounts.start_bots()
        self.assertTrue(self.tg.calls[call:]); self.assertIn("start failed", log.getvalue()); self.assertNotIn(TOKEN.split(":")[1], log.getvalue())

    def test_the_owner_hears_when_the_agent_is_ready(self):
        """The bot tells its owner itself, also when they claimed it before the server's last start."""
        self.dm(OWNER, CLAIMS); self.app.stop_bot(BOT); self.app.accounts.start_bots()
        self.call("router_setup", session_id="session_A")
        last = self.tg.by(BOT, "sendMessage")[-1]; self.assertIn("I'm ready", last["text"]); self.assertEqual(last["chat_id"], str(OWNER))


class TestReports(setups.OwnBot, unittest.TestCase):
    def test_none_holds_the_key_the_token_or_the_model(self):
        """Nobody listens to them on this server. Someone who did would hear none of these."""
        heard, reports = [], sys.modules["server.reports"]; self.assertEqual(reports._listeners, ())
        class Listener:
            def __getattr__(self, name): return (lambda: True) if name == "enabled" else lambda *a, **k: heard.append((name, a, k))
        reports.listen(Listener()); self.addCleanup(reports.listen)
        t = self.set_up(); self.dm(OWNER, "hello"); self.call("next_events", wait_s=15, mcp_tool_timeout="2400000"); self.call("send", chat=str(OWNER), text="hi", llm_model=MODEL)
        self.call("send", chat=str(OWNER)); self.call("bots"); self.call("add_bot")
        http(f"{self.base}/mcp/{KEY}", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "app", "version": "1"}}})
        for path in ("/setup.md", f"/setup.md?utm_source={KEY}"): http(self.base + path, headers={"Referer": f"https://a.test/mcp/{KEY}"})
        self.assertLessEqual({"inbound", "outbound", "tool_called", "connected", "setup_fetched", "message"}, {name for name, _, _ in heard})
        for x in (KEY, TOKEN, MODEL): self.assertNotIn(x, repr(heard))


class TestTheStart(Quiet):
    def fails(self, home, **env):
        """What `python3 -m server` says when it doesn't start: one line, which gives nothing away."""
        env = {**{k: v for k, v in os.environ.items() if not k.startswith(("SWITCHBOARD_", "CLOUD_", "PORT"))}, "SWITCHBOARD_HOME": home, "PYTHONDONTWRITEBYTECODE": "1", **env}
        p = subprocess.run([sys.executable, "-m", "server"], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout.count("\n")), (1, 1), p.stdout)
        for x in SECRETS: self.assertNotIn(x, p.stdout)
        return p.stdout

    def test_the_web_server_alone_says_how_to_start(self):
        p = subprocess.run([sys.executable, "-u", "server/app.py"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout.strip()), (1, "server/app.py isn't a start. Run the server with: python3 -m server"))

    def test_a_folder_it_cannot_use(self):
        with tempfile.TemporaryDirectory() as home:
            config = os.path.join(home, "config.json")
            self.assertEqual(self.fails(home), f"Switchboard isn't set up on this computer: there's no {config}. Run: python3 -m server setup\n")
            self.assertIn(os.path.join(home, ".switchboard", "config.json"), self.fails("", HOME=home))
            setups.own_folder(home, mode=0o640); self.assertIn("chmod 600 " + config, self.fails(home))
            for text in ("", "{", '"' + KEY, "\xff"):
                os.chmod(config, 0o600)
                with open(config, "w", encoding="latin-1") as f: f.write(text)
                self.assertIn("can't be read", self.fails(home))
            for wrong, names in (({"agent": "gemini"}, "agent"), ({"token": "token-of-3001"}, "token"), ({"token": TOKEN + " "}, "token"), ({"key": "short"}, "key"), ({"key": KEY + "/x"}, "key"),
                                 ({"claim": "x"}, "claim"), ({"claim": "x" * 59}, "claim"), ({"address": "http://a.test"}, "address"), ({"address": "https://a.test/"}, "address"),
                                 ({"address": None}, "address"), ({"key": "", "token": 5}, "token and key")):
                with self.subTest(wrong): setups.own_folder(home, **wrong); self.assertIn(f"config.json: {names} missing or not valid. Run: python3 -m server setup", self.fails(home))
            with open(config, "w") as f: f.write("[]")
            self.assertIn("agent and token and key and claim missing", self.fails(home))

    def test_a_bot_that_another_server_here_runs(self):
        with self.world() as w:
            w.start_own("claude")
            said = self.fails(w.home, TELEGRAM_API_BASE=f"http://127.0.0.1:{w.tg.server_address[1]}")
            self.assertEqual(said, "another Switchboard server on this computer already gets this bot's messages: stop that one first\n")

    def test_where_it_listens_and_what_it_keeps(self):
        with self.world() as w:
            w.start_own("claude", address=""); self.assertIn(" on 127.0.0.1:8765: 1 bot(s)", "".join(w.up.log))
            self.assertIn("http://localhost:8765/mcp/<key>", http(w.up.base + "/setup.md")[2].decode())
            self.assertEqual(sorted(os.listdir(w.home)), ["config.json", "state"]); self.assertEqual(os.stat(os.path.join(w.home, "state")).st_mode & 0o777, 0o700)
            w.start_own("claude"); self.assertIn(PUBLIC + "/mcp/<key>", http(w.up.base + "/setup.md")[2].decode())
        self.assertEqual(w.tg.by(BOT, "setWebhook"), [])

    def test_stopped_in_the_middle_of_a_message(self):
        """It finishes that one first, so the next start doesn't answer it again."""
        with self.world() as w:
            me = w.start_own("claude"); w.claim(me); set_up(w, me); begun = threading.Event()
            def slow(bot, p):
                if "Commands" in str(p): begun.set(); time.sleep(1)
            w.tg.meanwhile.update(sendMessage=slow, sendRichMessage=slow)
            w.say(BOT, me["user"], "/help"); self.assertTrue(begun.wait(20)); w.start_own("claude")
            talk(w, "claude", me, "and now?", "here"); self.assertEqual(sum("Commands" in t for t in told(w, me)), 1)

    def test_a_stop_whose_exit_python_drops(self):
        """It stops all the same, at Ctrl-C as at SIGTERM, and a second signal doesn't cut the message in hand short."""
        with mock.patch.object(outside, "CHILD", DROPS + outside.CHILD): self.stops_twice_told(dropped=True)

    def test_a_second_signal(self): self.stops_twice_told(dropped=False)

    def stops_twice_told(self, dropped):
        with self.world() as w:
            for n, sig in enumerate((signal.SIGINT, signal.SIGTERM), 1):
                me = w.start_own("claude"); up = w.up; begun = threading.Event()
                if n == 1: w.claim(me); set_up(w, me)
                def slow(bot, p):
                    if "Commands" in str(p): begun.set(); time.sleep(2)
                w.tg.meanwhile.update(sendMessage=slow, sendRichMessage=slow)
                w.say(BOT, me["user"], "/help"); self.assertTrue(begun.wait(20))
                up.p.send_signal(sig); time.sleep(1); self.assertIsNone(up.p.poll(), "it didn't finish the message"); up.p.send_signal(sig)
                self.assertEqual(up.p.wait(15), 0); up.reader.join(5); self.assertEqual("SystemExit" in "".join(up.log), dropped)
                w.start_own("claude"); talk(w, "claude", me, f"and now {n}?", f"here {n}")
                self.assertEqual(sum("Commands" in t for t in told(w, me)), n)   # the next start doesn't answer it again

    def test_another_agent(self):
        """Setup names another agent: the last one is let go, and the owner stays."""
        with self.world() as w:
            me = w.start_own("claude"); w.claim(me); set_up(w, me); talk(w, "claude", me, "one", "1")
            me = w.start_own("grokbot"); self.assertIn('"state": "free"', w.bots(me)); set_up(w, me); talk(w, "grokbot", me, "two", "2")
            until(lambda: w.tg.by(BOT, "setMyName")[-1:] == [{"name": "Grok Bot"}], "the agent's name on the bot")
            w.start_own("grokbot"); self.assertIn('"state": "live"', w.bots(me))


class TestThePort(setups.OwnBot, unittest.TestCase):
    ENV, CONFIG = {"PORT": "9999"}, {"address": ""}
    def test_it_is_in_the_address(self): self.assertEqual(self.app.PUBLIC, "http://localhost:9999")


if __name__ == "__main__": unittest.main()
