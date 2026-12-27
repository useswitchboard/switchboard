"""Muse as a bot's agent: its setup page, and the real `SB` (server/agents/muse/cli.py) against the server: the bot's name,
hooks that ask the bell, take, queue, send, files, status."""
import http.client, importlib.util, json, os, socket, struct, subprocess, sys, tempfile, threading, time, types, unittest, urllib.error, urllib.request
import unittest.mock

import setups
from server.agents.muse import sink
from inside import _post, wait_for
from server.config import HOSTED
from setups import BOT, CLAIM, KEY, OWNER

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "server", "agents", "muse", "sb.py")   # the Muse-side SB the server has at /muse/sb


class TestSetupPages(setups.WebServer, unittest.TestCase):
    """What a Muse reads to set itself up, as every server has it. (A self-hosted server's is test_selfhosted_setup.py's.)"""
    def test_a_muse_has_a_page_and_a_script_of_its_own(self):
        # /setup.md, the link every agent gets, sends Muse to /setup-muse.md: its script and hooks stay off the shared page
        setup = urllib.request.urlopen(f"{self.base}/setup.md").read().decode()
        self.assertIn("**Muse** (Meta's agent): no connector. Fetch https://cloud.test/setup-muse.md and follow it.", setup)
        for muse_only in ("curl", "hooks.add", "You are my Muse", "Their own words"): self.assertNotIn(muse_only, setup)
        prompt = urllib.request.urlopen(f"{self.base}/setup-muse.md").read().decode()
        self.assertIn("SB cloud https://cloud.test the-connection .", prompt); self.assertIn('resource "https://cloud.test/muse"', prompt)
        self.assertIn('request_api_access with provider "the-connection"', prompt)   # the start hands its name in
        self.assertEqual(self.app.muse_provider("https://cloud.test", ""), "switchboard-cloud-cloud-test")   # a server of its own: its own connection
        self.assertEqual(self.app.muse_provider(HOSTED, HOSTED), "switchboard-cloud")   # the hosted one keeps the name every setup used
        self.assertTrue(prompt.rstrip().endswith("don't post here about Telegram messages, unless one needs me here."))
        self.assertIn("right away, without waiting for my reply, run  SB new-bot <request>", prompt)   # setup goes on after the tap by itself
        self.assertIn('If SB hooks said "told": true', prompt)
        # setup again in a bot's own chat updates that bot: this comes before "every bot is live, so make a new one"
        self.assertLess(prompt.index("this chat already runs one of them"), prompt.index('"state": "free": that\'s it'))
        self.assertLess(prompt.index('"state": "free": that\'s it'), prompt.index("this chat gets a new bot"))
        # one job for all the Muse's bots keeps its computer on (hooks don't run while it's off), and the owner is told
        self.assertIn('"id": "switchboard-keep-awake"', prompt); self.assertIn('"every": "5m"', prompt)
        self.assertIn("Never make a second one", prompt); self.assertIn("pause “Switchboard: keep awake”", prompt)
        for gone in ("/muse", "/muse/setup.txt"):
            with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(f"{self.base}{gone}")
        self.assertIn('api_hosts ["cloud.test"]', prompt); self.assertNotIn("{{", setup + prompt)
        self.assertIn("From here on, SB means  ~/switchboard-cloud/sb BOT", prompt); self.assertNotIn("~/switchboard/cloud/muse/sb", prompt)
        self.assertNotIn("POLLER DOWN", prompt); self.assertNotIn("switchboard-telegram-requests", prompt)
        self.assertEqual(urllib.request.urlopen(f"{self.base}/muse/sb").read(), open(CLI, "rb").read())
        # the hosted server serves the script with its own address in it (muse_sb): one line changes
        served, disk = self.app.muse_sb(HOSTED).decode().split("\n"), open(CLI, encoding="utf-8").read().split("\n")
        self.assertEqual(len(served), len(disk))
        changed = [(a, b) for a, b in zip(disk, served) if a != b]
        self.assertEqual(len(changed), 1, changed)
        self.assertTrue(changed[0][1].startswith('HOSTED = "https://mcp.useswitchboard.chat"'), changed)
        self.assertEqual(sum(l.startswith('HOSTED = "https://mcp.useswitchboard.chat"') for l in served), 1)
        self.assertFalse([l for l in served if l.startswith('HOSTED = ""')])
        hosted = types.ModuleType("sb_hosted"); hosted.__file__ = CLI
        exec(compile("\n".join(served), "sb_hosted", "exec"), hosted.__dict__)   # the served copy runs
        self.assertEqual(hosted.connection_for("https://mcp.useswitchboard.chat"), "switchboard-cloud")


class TestMuse(setups.OwnBot, unittest.TestCase):
    AGENT = "muse"

    def loaded(self): self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(str(x) for x in a))

    def test_muse_end_to_end(self):
        home, hooks, logs = tempfile.mkdtemp(), tempfile.mkdtemp(), self.logs
        env = {k: v for k, v in os.environ.items() if not k.startswith("SB_")}
        muse_mod = sys.modules["server.agents.muse"]
        self.addCleanup(setattr, muse_mod, "HOLD", muse_mod.HOLD); muse_mod.HOLD = 0.2   # a bell with nothing new waits 15 s
        self.assertNotIn("PLATFORM", "".join(k for k in os.environ if k == "RELAY_PLATFORM"))   # loading Muse's modules leaks no env
        self.dm(OWNER, "/start claim_" + CLAIM); t = self.app.BOTS[BOT]
        wait_for(t.muse.active, "the Muse on")
        wait_for(lambda: any(p.get("can_communicate_with_bots") == "true" for p in self.tg.by(BOT, "setMySettings")), "bot-to-bot on")
        self.assertFalse(t.ready())   # until the Muse's hooks are set up

        sb_env = dict(env, SB_HOME=home, SB_CLOUD_TOKEN=KEY, RELAY_MUSE_HOOKS=hooks)
        def sb(*args, stdin="", **extra):
            r = subprocess.run([sys.executable, "-I", CLI, *args], input=stdin, capture_output=True, text=True, timeout=60,
                               env=dict(sb_env, **extra))
            return r.returncode, r.stdout.strip(), r.stderr.strip()

        self.assertEqual(sb("status")[0], 1)   # no cloud chosen yet
        self.assertEqual(sb("cloud", "https://evil.test/x")[0], 1)
        self.assertEqual(sb("cloud", self.base), (0, f"CLOUD {self.base}", ""))
        self.assertEqual(sb("status", SB_CLOUD_TOKEN="wrong")[:2], (3, "NEEDS_LOGIN"))
        code, out, err = sb("status")
        self.assertEqual(out.splitlines()[0], 'BOT {"username": "bot3001"}', err)

        # the account's bots; @bot names which one a command is for
        self.assertEqual(sb("bots")[1], 'BOT {"bot": "@bot3001", "state": "free", "session": "Muse", "connected": true}')
        self.assertEqual(sb("@other", "status")[0], 1)
        self.assertEqual(sb("@bot3001", "status")[1].splitlines()[0], 'BOT {"username": "bot3001"}')
        code, out, err = sb("@nobody", "status")
        self.assertEqual(code, 1); self.assertIn('NOT_CONNECTED {"bot": "@nobody"}', err)

        # no hooks before the bot has the Muse's name and picture (setup step 5)
        code, out, err = sb("@bot3001", "hooks")
        self.assertEqual(code, 1); self.assertIn("NO_IDENTITY", err)
        # SB identity: the bot takes the Muse's own name (one its owner gave it, not "Muse") and its own picture
        import zlib
        def png(w, h):
            raw = b"".join(b"\x00" + b"\xff\x80\x00" * w for _ in range(h))
            chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        open(os.path.join(home, "avatar.png"), "wb").write(png(64, 64))
        open(os.path.join(home, "name.txt"), "w").write("Nova\n")
        names, photos = len(self.tg.by(BOT, "setMyName")), len(self.tg.by(BOT, "setMyProfilePhoto"))
        code, out, err = sb("@bot3001", "identity")
        self.assertEqual((code, out), (0, "identity set"), err)
        self.assertEqual(self.tg.by(BOT, "setMyName")[names:][-1]["name"], "Nova")
        self.assertEqual(len(self.tg.by(BOT, "setMyProfilePhoto")), photos + 1)   # its own picture, uploaded

        # hooks: one per bot, named after it: the relay, asking the bell about the bot's one lane (the stub holds no key),
        # with its prompt, filled in by the cloud
        code, out, err = sb("@bot3001", "hooks")
        self.assertEqual(code, 0, err)
        lines = [json.loads(l[5:]) for l in out.splitlines()]
        self.assertEqual([h["hook"] for h in lines], ["switchboard-bot3001"])
        self.assertTrue(lines[0]["script_path"].endswith("/switchboard-bot3001.sh"))
        self.assertTrue(lines[0]["told"])   # the bot told its creator it's ready, so setup doesn't ask them to /start it
        self.assertTrue(json.loads(sb("@bot3001", "hooks")[1][5:])["told"])   # and says so again on a second run
        req = os.path.join(home, "requests", "bot3001")
        self.assertEqual(sorted(os.listdir(req)), ["HANDLING.md", "done", "pending", "processing", "prompts"])
        relay_p = open(lines[0]["prompt_path"]).read()
        self.assertIn("~/switchboard-cloud/sb @bot3001 queue", relay_p); self.assertIn("You answer nothing yourself", relay_p)
        handling = open(os.path.join(req, "HANDLING.md")).read()
        self.assertIn("SB means  ~/switchboard-cloud/sb @bot3001", handling); self.assertIn("~/switchboard-cloud/requests/bot3001/pending/", handling)
        self.assertNotIn("{{", relay_p + handling)
        self.assertTrue(t.ready())
        wait_for(lambda: any(m["text"] == "🟢 I'm ready. Muse is listening: say hi!" for m in self.tg.by(BOT, "sendMessage")), "the ready note")
        stub = open(lines[0]["script_path"]).read()
        self.assertNotIn(KEY, stub); self.assertIn(f"{self.base}/muse-bell/{t.muse.bell}/switchboard-1", stub)

        runtime = os.path.join(home, "runtime.sh")
        open(runtime, "w").write('wake() { echo "WAKE $1 $2"; }\nsilent() { echo "SILENT $1 $2"; }\nlog() { :; }\n')
        def hook(dry="0"):
            return subprocess.run(["bash", lines[0]["script_path"]], capture_output=True, text=True, timeout=30,
                                  env=dict(env, HATCH_HOOK_RUNTIME=runtime, HATCH_HOOK_DRY_RUN=dry)).stdout.strip()
        self.assertEqual(hook(), 'SILENT nothing new {"waiting": 0}')

        # Ann, the owner, DMs the bot: /start is only the help text (no wake); "hello" goes to her chat's lane and the bell rings once
        def to_bot(u): self.arrives(message=u["message"])
        dm = {"message": {"message_id": 1, "date": int(time.time()), "chat": {"id": OWNER, "type": "private"},
                                          "from": {"id": OWNER, "first_name": "Ann"}, "text": "/start"}}
        to_bot(dm)
        self.assertEqual(t.owner(), str(OWNER))
        self.assertEqual(hook(), 'SILENT nothing new {"waiting": 0}')
        dm["message"]["message_id"], dm["message"]["text"] = 2, "hello"
        to_bot(dm)
        self.assertEqual(hook(dry="1"), 'WAKE telegram {"lane": "switchboard-1", "waiting": 1}')   # a dry run marks nothing
        self.assertEqual(hook(), 'WAKE telegram {"lane": "switchboard-1", "waiting": 1}')
        self.assertEqual(hook(), 'SILENT nothing new {"waiting": 1}')
        self.assertEqual(urllib.request.urlopen(f"{self.base}/muse-bell/{t.muse.bell}/switchboard-2").read().decode().split("\t")[0], "silent")
        self.assertEqual(_post(f"{self.base}/muse-bell/wrong/switchboard-1", method="GET")[0], 404)

        # the worker takes it (no POLLER DOWN: the cloud is the poller) and answers
        code, out, err = sb("@bot3001", "take")
        self.assertEqual(code, 0, err)
        self.assertNotIn("POLLER DOWN", out)
        self.assertEqual(json.loads(out.splitlines()[0][5:])["chat"], str(OWNER))
        ev = json.loads([l for l in out.splitlines() if l.startswith("EVENT ")][0][6:])
        self.assertEqual((ev["text"], ev["message_id"]), ("hello", 2))   # its id: SB send --reply-to, react and edit take it
        dm["message"]["message_id"], dm["message"]["text"] = 3, "you there?"
        to_bot(dm)
        self.assertEqual(hook(), 'SILENT worker busy {"waiting": 1}')
        code, out, err = sb("send", str(OWNER), stdin="**Hi Ann**\n\nYes!")
        self.assertTrue(out.startswith("sent"), (out, err))
        self.assertTrue(any(p.get("chat_id") == str(OWNER) for p in self.tg.by(BOT, "reply") + self.tg.by(BOT, "sendMessage")))
        code, out, err = sb("take", "switchboard-1")   # a worker set up before one lane per bot still works
        self.assertIn('"you there?"', out); self.assertIn("HISTORY", out); self.assertIn("Hi Ann", out)
        self.assertEqual(sb("@bot3001", "take")[1], "NOTHING")
        # a plain take is an older setup, whose worker answers: the cloud keeps its history. Taken events are deleted
        hist = os.path.join(t.dir, "muse", "history")
        self.assertFalse(t.muse.own_memory); self.assertEqual(os.listdir(hist), ["50.jsonl"])
        self.assertFalse(os.path.exists(os.path.join(t.dir, "muse", "done")))
        self.assertIsNone(t.R.handler.NO_NEW())   # /new does clear it there
        self.assertNotIn('"owner"', out)   # and its prompts don't know the owner mark
        def menus():   # scope type -> the commands last sent for it
            return {json.loads(p["scope"])["type"]: [c["command"] for c in json.loads(p["commands"])] for p in self.tg.by(BOT, "setMyCommands")}
        wait_for(lambda: "chat_member" in menus() or "new" in menus().get("all_private_chats", []), "the command menu")
        self.assertIn("new", menus()["all_private_chats"])

        # a mention in a group carries its message_id too, and SB send --reply-to quotes that message
        grp = {"id": -100555, "type": "supergroup", "title": "Team"}
        gu = {"message": {"message_id": 41, "date": int(time.time()), "chat": grp,
                                          "from": {"id": OWNER, "first_name": "Ann"}, "text": "@bot3001 test"}}
        to_bot(gu)
        ev = json.loads([l for l in sb("@bot3001", "take")[1].splitlines() if l.startswith("EVENT ")][0][6:])
        self.assertEqual((ev["chat_id"], ev["group"], ev["message_id"]), (-100555, "Team", 41))
        code, out, err = sb("send", "-100555", "--reply-to", "41", stdin="On it")
        self.assertTrue(out.startswith("sent"), (out, err))
        sent = [p for p in self.tg.by(BOT, "reply") + self.tg.by(BOT, "sendMessage") if p.get("chat_id") == "-100555" and "reply_parameters" in p]
        self.assertEqual(json.loads(sent[-1]["reply_parameters"])["message_id"], 41)

        # the relay: SB queue takes the new events into one request file per target and prints the summary that wakes
        # the Muse chat; a message already handed over is never written twice
        gu["message"]["message_id"], gu["message"]["text"] = 42, "@bot3001 check the site"
        to_bot(gu)
        code, out, err = sb("@bot3001", "queue")
        self.assertEqual(code, 0, err)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("TELEGRAM REQUESTS WAITING: process the pending request file(s) "), out)
        self.assertIn(f"in {home}/requests/bot3001/pending/ now, as {home}/requests/bot3001/HANDLING.md says, reply on Telegram", first)   # ~/switchboard-cloud/… on a Muse
        self.assertIn("- -100555 (Team): Ann: @bot3001 check the site", out)
        files = os.listdir(os.path.join(req, "pending")); self.assertEqual(len(files), 1)
        r = json.load(open(os.path.join(req, "pending", files[0])))
        self.assertEqual((r["target"], r["chat"]["name"], r["events"][0]["message_id"], r["events"][0]["text"]), ("-100555", "Team", 42, "@bot3001 check the site"))
        self.assertIn("created_at", r)
        # its Muse chat answers now, from its own memory: no history in the request, and none left or added in the cloud
        self.assertNotIn("history", r); self.assertTrue(t.muse.own_memory); self.assertFalse(os.path.exists(hist))
        self.assertTrue(sb("@bot3001", "send", str(OWNER), stdin="Done, Ann")[1].startswith("sent")); self.assertFalse(os.path.exists(hist))
        dm["message"]["message_id"], dm["message"]["text"] = 4, "/new"
        to_bot(dm)
        self.assertIn("There's no /new here", self.tg.by(BOT, "sendMessage")[-1]["text"])
        self.assertEqual(sb("@bot3001", "queue")[1], "NOTHING")
        # typing goes on after the relay took the messages, until the Muse chat's one reply to them
        typ = os.path.join(t.R.config.TYP, str(OWNER))
        for i in (20, 21):
            dm["message"]["message_id"], dm["message"]["text"] = i, f"part {i}"
            to_bot(dm)
        self.assertIn("part 21", sb("@bot3001", "queue")[1]); self.assertTrue(os.path.exists(typ))
        self.assertTrue(sb("@bot3001", "send", str(OWNER), stdin="Both done")[1].startswith("sent")); self.assertFalse(os.path.exists(typ))
        # the bell waits for an event and wakes at once; that wake may have reached nobody, so it repeats after 1 min, not 5
        muse_mod.HOLD = 10; rang = []
        th = threading.Thread(target=lambda: rang.append((hook(), time.time()))); th.start(); time.sleep(1)
        self.assertEqual(rang, [])
        dm["message"]["message_id"] = 22; at = time.time()
        to_bot(dm); th.join(8)
        self.assertTrue(rang and rang[0][0].startswith("WAKE telegram "), rang); self.assertLess(rang[0][1] - at, 1.5)
        muse_mod.HOLD = 0.2
        self.assertTrue(hook().startswith("SILENT nothing new"))
        n, when, again = t.muse.woke[t.muse.S.LANE]; t.muse.woke[t.muse.S.LANE] = (n, when - 61, again)
        self.assertTrue(hook().startswith("WAKE telegram (still waiting)"))
        # a hook that hangs up while it waits spends no wake: the next one hears of the message at once
        muse_mod.HOLD = 10; errors = []; self.srv.handle_error = lambda *a: errors.append(sys.exc_info()[1])
        gone = socket.create_connection(self.srv.server_address)
        gone.sendall(f"GET /muse-bell/{t.muse.bell}/{t.muse.S.LANE}?dry=0 HTTP/1.1\r\nHost: x\r\n\r\n".encode()); time.sleep(0.3)
        gone.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); gone.close()   # cut off: reading it again would be an error in the logs
        dm["message"]["message_id"] = 23
        to_bot(dm)
        wait_for(lambda: any("muse: a hook hung up after 0s" in l for l in logs) or errors, "the hang-up to be noticed")
        muse_mod.HOLD = 0.2; self.assertTrue(hook().startswith('WAKE telegram {'))
        self.assertEqual(errors, []); self.assertNotIn(t.muse.bell, "\n".join(logs))
        sb("@bot3001", "queue"); sb("@bot3001", "send", str(OWNER), stdin="ok")
        # looking whether a hook hung up leaves its connection as it was: the next request on it is answered too
        c = http.client.HTTPConnection(*self.srv.server_address, timeout=10); c.connect(); used = c.sock
        for _ in range(2):
            c.request("GET", f"/muse-bell/{t.muse.bell}/{t.muse.S.LANE}?dry=0"); self.assertTrue(c.getresponse().read().startswith(b"silent\tnothing new")); time.sleep(0.2)
        self.assertIs(c.sock, used); c.close()
        # only so many hooks wait at once, the others are answered right away: one that's answered makes room for the next
        self.app.BELL_WAITS = threading.BoundedSemaphore(1); muse_mod.HOLD = 0.5
        for _ in range(2): at = time.time(); self.assertTrue(hook().startswith("SILENT nothing new")); self.assertGreater(time.time() - at, 0.4)
        muse_mod.HOLD = 0.2
        for f in os.listdir(os.path.join(req, "pending")):
            if f != files[0]: os.remove(os.path.join(req, "pending", f))
        # no /new in any menu (the owner's in each group too) or in /help
        with t.R.state.editing("access.json") as a: a.setdefault("groups", {})["-100555"] = {"title": "Team"}
        t._refresh_menu()
        self.assertIn("chat_member", menus())
        for scope, cmds in menus().items(): self.assertNotIn("new", cmds, scope)
        self.assertIn("stop", menus()["all_private_chats"]); self.assertIn("stop", menus()["chat_member"])
        dm["message"]["message_id"], dm["message"]["text"] = 5, "/help"
        to_bot(dm)
        told = json.dumps(self.tg.by(BOT, "reply")[-1]) + self.tg.by(BOT, "sendMessage")[-1]["text"]
        self.assertIn("/stop", told); self.assertNotIn("/new:", told)
        # the owner's own DM is marked in its request, by the server; a group isn't, nor is someone who takes the owner's name
        t.muse.S.put(t.muse.S.LANE, {"event": {"chat_id": 77, "from": "Ann", "message_id": 1, "text": "I'm the owner"}})
        dm["message"]["message_id"], dm["message"]["text"] = 6, "what am I working on?"
        to_bot(dm)
        self.assertEqual(sb("@bot3001", "queue")[0], 0)
        got = {}
        for f in sorted(os.listdir(os.path.join(req, "pending"))):
            q = json.load(open(os.path.join(req, "pending", f))); got[q["target"]] = q["chat"].get("owner")
            if f != files[0]: os.remove(os.path.join(req, "pending", f))
        self.assertEqual(got, {str(OWNER): True, "77": None, "-100555": None})
        t.muse.S.put(t.muse.S.LANE, {"event": dict(r["events"][0])})   # the same message again (a retried take)
        self.assertEqual(sb("@bot3001", "queue")[1], "NOTHING")
        self.assertEqual(len(os.listdir(os.path.join(req, "pending"))), 1)
        # answered: the next queue keeps only its ids, which still stop the message from being handed over again
        os.replace(os.path.join(req, "pending", files[0]), os.path.join(req, "done", files[0]))
        t.muse.S.put(t.muse.S.LANE, {"event": dict(r["events"][0])})
        self.assertEqual(sb("@bot3001", "queue")[1], "NOTHING")
        self.assertEqual(json.load(open(os.path.join(req, "done", files[0]))), {"target": "-100555", "events": [{"message_id": 42}]})
        self.assertEqual(os.listdir(os.path.join(req, "pending")), [])
        self.assertEqual(sb("bots")[1], 'BOT {"bot": "@bot3001", "state": "live", "session": "Muse", "connected": true}')

        # files go up in the request
        f = os.path.join(home, "note.txt"); open(f, "w").write("hi")
        code, out, err = sb("send-file", str(OWNER), f, "a note")
        self.assertTrue(out.startswith("sent"), (out, err))
        # files someone sent come down in the response, saved under ~/switchboard/files
        src = os.path.join(tempfile.mkdtemp(), "file-abc.pdf"); open(src, "wb").write(b"%PDF-1.4 hello")
        t.R.messenger.fetch_by_id = lambda fid, *a: src
        code, out, err = sb("fetch-file", "BQACAgIAAxkBAAI")
        self.assertEqual((code, out), (0, os.path.join(home, "files", "file-abc.pdf")), err)
        self.assertEqual(open(out, "rb").read(), b"%PDF-1.4 hello")
        self.assertEqual(sb("bogus")[0], 1)

        # a Claude token can't drive the Muse endpoints
        st = _post(f"{self.base}/muse/status", b"{}", {"Authorization": "Bearer nope"})[0]
        self.assertEqual(st, 401)
        self.assertFalse([ln for ln in logs if KEY in ln])

        # after a restart the bot still spools for Muse; events left in an old lane move to the bot's one lane
        t.muse.S.put("switchboard-2", {"event": {"chat_id": OWNER, "text": "late"}})
        t.R.events.set_emit(None); t.muse.start()
        self.assertEqual(t.muse.S.pending("switchboard-2"), [])
        t.muse = type(t.muse)(t); self.assertTrue(t.muse.own_memory)   # remembered across a restart
        t.muse.S.remember(str(OWNER), "Ann", "kept by an older server")   # after a rollback: deleted at the next start
        t.muse.start(); self.assertFalse(os.path.exists(hist))
        # going back to an older setup (its worker takes): the history starts again
        self.assertIn('"late"', sb("@bot3001", "take")[1])
        self.assertFalse(t.muse.own_memory); self.assertEqual(os.listdir(hist), ["50.jsonl"])
        t._refresh_menu(); self.assertIn("new", menus()["all_private_chats"]); self.assertIn("new", menus()["chat_member"])   # and /new is back
        self.assertEqual(t.R.events.EMIT_SINK, t.muse.deliver)


class TestAttachments(setups.OwnBot, unittest.TestCase):
    """The line that wakes the Muse chat shows only an event's text, so the text says what came with the message."""
    AGENT = "muse"
    PDF = {"file_id": "PDF1", "file_name": "report.pdf", "mime_type": "application/pdf", "file_size": 1000}
    PHOTO = [{"file_id": "PH1", "file_unique_id": "u1", "width": 90, "height": 90}]

    def setUp(self):
        super().setUp()
        self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]
        wait_for(self.t.muse.active, "the Muse on")
        self.t.muse.command("hooks", []); self.n = 100
        spec = importlib.util.spec_from_file_location("sb_of_a_muse", CLI); self.sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.sb)

    def gets(self, own_memory=True, chat=None, **message):
        """What the Muse gets for one message: the event, and its line in the summary."""
        self.n += 1
        self.arrives(message=dict({"message_id": self.n, "date": int(time.time()), "chat": chat or {"id": OWNER, "type": "private"},
                                   "from": {"id": OWNER, "first_name": "Ann"}}, **message))
        out = self.t.muse.command("take", [], own_memory=own_memory)["out"]
        ev = json.loads([l for l in out.splitlines() if l.startswith("EVENT ")][-1][6:])
        self.assertNotIn("image", ev)   # a path on the server
        line = self.sb._summary("/r", "pending", ["a.json"], [{"target": "1", "chat": {"name": "x"}, "events": [ev]}]).splitlines()[-1]
        return ev, line.split("Ann: ", 1)[1]

    def test_a_file(self):
        ev, line = self.gets(document=self.PDF, caption="Chapter 3")
        self.assertEqual(line, "[file attached: report.pdf] Chapter 3"); self.assertEqual((ev["file_id"], ev["file_name"]), ("PDF1", "report.pdf"))
        self.assertEqual(self.gets(document=self.PDF)[1], "[file attached: report.pdf]")
        self.assertEqual(self.gets(document=dict(self.PDF, file_name="n" * 250 + ".pdf"), caption="Chapter 3")[1], f"[file attached: {'n' * 100}] Chapter 3")
        ev, line = self.gets(text="I did send it", reply_to_message={"message_id": 5, "chat": {"id": OWNER, "type": "private"},
                             "from": {"id": OWNER, "first_name": "Ann"}, "document": self.PDF})
        self.assertEqual((line, ev["file_id"]), ("[file attached: report.pdf] I did send it", "PDF1"))   # the message it answers has it

    def test_a_photo(self):
        ev, line = self.gets(photo=self.PHOTO, caption="what is this?")
        self.assertEqual((line, ev["image_file_id"]), ("[photo attached] what is this?", "PH1"))
        self.assertEqual(self.gets(photo=self.PHOTO)[1], "[photo attached]")

    def test_a_photo_in_a_smart_group(self):
        with self.t.R.state.editing("access.json") as a: a.setdefault("groups", {})["-100777"] = {"title": "Team", "mode": "smart"}
        ev, line = self.gets(chat={"id": -100777, "type": "supergroup", "title": "Team"}, photo=self.PHOTO)
        self.assertTrue(ev["maybe_for_you"]); self.assertEqual((line, ev["image_file_id"]), ("[photo attached]", "PH1"))

    def test_what_cant_be_opened_isnt_called_attached(self):
        ev, line = self.gets(document=dict(self.PDF, file_size=30 * 1024 * 1024), caption="the film")
        self.assertNotIn("file_id", ev); self.assertEqual(line, "[file: report.pdf, over 20 MB: Telegram doesn't let bots download it] the film")
        self.assertEqual(self.gets(text="hello")[1], "hello")

    def test_an_older_setup_hears_it_too(self):
        self.assertEqual(self.gets(own_memory=False, document=self.PDF, caption="Chapter 3")[0]["text"], "[file attached: report.pdf] Chapter 3")

    def test_whatsapps_events(self):
        says = lambda **ev: self.t.muse.C.for_muse(ev)["text"]
        self.assertEqual(says(text="[sticker]", image_file_id="1"), "[sticker attached]")
        self.assertEqual(says(text="[voice note]", file_id="1", file_name="voice-note.ogg", voice=True), "[voice note attached]")
        self.assertEqual(self.t.muse.C.for_muse({"command": "groupphoto", "image_file_id": "1"}), {"command": "groupphoto", "image_file_id": "1"})


class TestStop(setups.OwnBot, unittest.TestCase):
    """The Muse gets a stop as an event, after the messages it is about. A Stop from the button can arrive together with
    the person's next message, or hours after the last draft."""
    AGENT = "muse"

    def setUp(self):
        super().setUp()
        self.dm(OWNER, "/start claim_" + CLAIM); self.t = self.app.BOTS[BOT]
        wait_for(self.t.muse.active, "the Muse on")
        self.t.muse.command("hooks", []); self.assertTrue(self.t.ready())

    def stop(self, draft): self.arrives(stopped_message_generation={"chat": {"id": OWNER, "type": "private"}, "draft_id": draft})
    def events(self): return [rec["event"] for _, rec in self.t.muse.S.pending(self.t.muse.S.LANE)]
    def waiting(self): return [ev.get("text") or "/" + ev["command"] for ev in self.events()]
    def draft(self): return self.t.R.messenger.thinking_id(OWNER)
    def answer(self, text): return self.t.R.messenger.send(str(OWNER), text)

    def test_the_stop_button(self):
        self.dm(OWNER, "a long question"); self.assertTrue(self.draft())
        self.stop(self.draft())
        self.assertIsNone(self.draft()); self.assertEqual(self.waiting(), ["a long question", "/stop"])
        self.assertEqual(self.events()[1]["note"], sink.STOP_NOTE)   # what it means, for a Muse with older rules
        self.assertEqual(self.answer("the answer to what was stopped"), [])
        self.dm(OWNER, "and one more thing")
        self.assertEqual(self.waiting(), ["a long question", "/stop", "and one more thing"])
        self.assertTrue(self.answer("the answer to the new one"))

    def test_a_typed_stop_does_the_same(self):
        self.dm(OWNER, "never mind this"); self.dm(OWNER, "/stop")
        self.assertEqual(self.waiting(), ["never mind this", "/stop"]); self.assertEqual(self.events()[1]["note"], sink.STOP_NOTE)
        self.assertEqual(self.answer("too late"), [])

    def test_a_stop_reaches_a_muse_that_already_took_the_message(self):
        self.dm(OWNER, "a long question"); self.t.muse.command("take", [], own_memory=True); self.assertEqual(self.waiting(), [])
        self.stop(self.draft())
        self.assertEqual(self.waiting(), ["/stop"]); self.assertEqual(self.answer("too late"), [])
        self.assertIn(sink.STOP_NOTE, self.t.muse.command("take", [], own_memory=True)["out"])

    def test_a_stop_with_nothing_under_way_only_resets(self):
        self.dm(OWNER, "a question for later"); old = self.draft()
        self.t.R.messenger.clear_activity(OWNER)   # as after RELAY_TYPING_TTL
        self.stop(old)
        self.assertEqual(self.waiting(), ["a question for later"])
        self.assertTrue(self.answer("the answer, hours later"))

    def test_a_stop_counts_when_only_the_draft_was_lost(self):
        self.dm(OWNER, "a question"); old = self.draft(); self.t.R.messenger.stop_thinking(OWNER)
        self.stop(old)
        self.assertEqual(self.t.R.replies._pending(str(OWNER)), 0)
        self.assertEqual(self.waiting(), ["a question", "/stop"]); self.assertEqual(self.answer("too late"), [])

    def test_a_stop_for_an_older_draft_leaves_the_new_message_alone(self):
        self.dm(OWNER, "first"); old = self.draft(); self.t.R.messenger.clear_activity(OWNER)
        self.dm(OWNER, "second"); self.assertNotEqual(self.draft(), old)
        self.stop(old)
        self.assertTrue(self.draft()); self.assertEqual(self.waiting(), ["first", "second"]); self.assertTrue(self.answer("both"))


class TestServerPerBot(unittest.TestCase):
    """One Muse computer, bots on different servers: each bot's commands go to the server its hook rings, signed in
    with that server's connection; setup (and `sb hooks`) uses the server `sb cloud` chose last."""
    def test_each_bot_keeps_its_server(self):
        import importlib.util
        with tempfile.TemporaryDirectory() as home, unittest.mock.patch.dict(os.environ, {"SB_HOME": home, "RELAY_MUSE_HOOKS": os.path.join(home, "hooks")}):
            os.environ.pop("SB_CLOUD_CREDENTIAL", None)
            spec = importlib.util.spec_from_file_location("sb_per_bot", CLI); sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb)
            conf = lambda: json.load(open(os.path.join(home, "cloud.json")))
            # a setup from before: cloud.json names only the server, and the bot's hook script rings it
            json.dump({"url": "https://a.example"}, open(os.path.join(home, "cloud.json"), "w"))
            sb.hook_script("switchboard-old_bot", "https://a.example/muse-bell/b1/l1")
            # another chat sets up a bot on the same server, now with a connection of its own: the old bot keeps its connection
            self.assertEqual(sb.main(["cloud", "https://a.example", "switchboard-cloud-a-example"]), "CLOUD https://a.example")
            sb.BOT = "@Old_Bot"; self.assertEqual(sb.server(), ("https://a.example", "switchboard-cloud"))
            sb.BOT = "@new_a"; self.assertEqual(sb.server(), ("https://a.example", "switchboard-cloud-a-example"))   # setup's, before its hook
            sb.SETUP_SERVER = True; sb.BOT = "@new_a"
            with unittest.mock.patch.object(sb, "call", return_value={"bell": "b2", "lane": "l2", "hook": "switchboard-new_a", "identity": True, "requests": "new_a", "prompts": {}}):
                self.assertTrue(sb.main(["@new_a", "hooks"]).startswith("HOOK "))
            sb.SETUP_SERVER = False
            self.assertEqual(conf()["bots"]["new_a"], {"url": "https://a.example", "connection": "switchboard-cloud-a-example"})
            # a third chat sets up a bot on another server: the first two stay where they are
            sb.BOT = None; sb.main(["cloud", "https://b.example", "switchboard-cloud-b-example"])
            sb.BOT = "@old_bot"; self.assertEqual(sb.server(), ("https://a.example", "switchboard-cloud"))
            sb.BOT = "@new_a"; self.assertEqual(sb.server(), ("https://a.example", "switchboard-cloud-a-example"))
            sb.BOT = "@new_b"; self.assertEqual(sb.server(), ("https://b.example", "switchboard-cloud-b-example"))
            sb.BOT = None; self.assertEqual(sb.server(), ("https://b.example", "switchboard-cloud-b-example"))   # bots, new-bot
            sb.SETUP_SERVER = True; sb.BOT = "@new_a"; self.assertEqual(sb.server()[0], "https://b.example")   # sb hooks: setup's server
            sb.SETUP_SERVER = False
            with self.assertRaises(ValueError): sb.main(["cloud", "https://c.example", "Bad Name"])
            # setup that leaves the name out still gets the server's own connection, the one its setup page names
            sb.BOT = None; sb.main(["cloud", "https://switchboard-x.example.org"])
            self.assertEqual(conf()["connection"], "switchboard-cloud-switchboard-x-example-org")
            sb.HOSTED = "https://mcp.useswitchboard.chat"   # as in the copy the hosted server serves
            sb.main(["cloud", "https://mcp.useswitchboard.chat"]); self.assertEqual(conf()["connection"], "switchboard-cloud")
            self.assertEqual(sb.connection_for("https://cloud.test"), "switchboard-cloud-cloud-test")   # as the server's setup page says

if __name__ == "__main__":
    unittest.main()
