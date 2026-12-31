"""ChatGPT as a bot's agent, a Work chat, a Codex thread or Dots: a chat sets the bot up with an id it made up, next_events
never asks it for MCP_TOOL_TIMEOUT, and events wake it."""
import base64, hashlib, json, os, re, sys, threading, time, unittest
from unittest import mock

import inside as T
import setups
from inside import _post, wait_for
from server.connector import guides
from setups import BOT, CLAIM, CODEX_UA, DOT_UA, OWNER


class TestChatGPTPieces(unittest.TestCase):
    def test_the_guide_tells_chatgpt_to_keep_its_loop_in_the_turn(self):
        answer = guides.build(guides.ANSWER_PARTS, layered=True)   # next_events' guide when the agent isn't known
        self.assertIn("Setup (ChatGPT", answer)
        self.assertIn("Loop (Codex)", answer); self.assertIn("Loop (Dots)", answer)
        self.assertIn("keep the loop going after an answer or NO ACTIONS", answer)
        self.assertIn("Just tell your agent: `Set up ", guides.build(guides.BOTS_PARTS, layered=True))


class TestAChatThatLoopsIsToldToGoOn(setups.OwnBot, unittest.TestCase):
    """Seen in December 2026: most loops ended right after "sent" or NO ACTIONS. The chat ended its turn, and nothing else
    wakes it. So each of these answers says what's next."""
    AGENT = "chatgpt"
    GO_ON = '\nKEEP_LISTENING: when nothing is left to answer, call next_events with {"bot": "@bot3001"} again now.'

    def use(self, tool, **a):
        out, err = self.ucall(CODEX_UA, tool, **a); self.assertFalse(err, out); return out
    def sets_up(self, **more):
        self.dm(OWNER, "/start claim_" + CLAIM); return next(l for l in self.use("router_setup", session_id="k7f3qz", **more).split("\n") if l.startswith("LISTEN: "))
    def asks(self): return self.use("next_events", bot="@bot3001", wait_s=1)

    def test_after_nothing_new_a_reply_and_a_skip(self):
        self.sets_up(app="codex"); self.assertTrue(self.asks().startswith("NO ACTIONS" + self.GO_ON))
        self.dm(OWNER, "PLUM-1"); got = self.asks(); self.assertIn("PLUM-1", got); self.assertNotIn("KEEP_LISTENING", got)   # first it answers
        self.assertNotIn("KEEP_LISTENING", self.use("progress", bot="@bot3001", chat=str(OWNER), text="On it"))   # still at work
        self.assertIn(self.GO_ON, self.use("send", bot="@bot3001", chat=str(OWNER), text="Here"))
        self.dm(OWNER, "PLUM-2"); self.assertIn("PLUM-2", self.asks()); self.assertIn(self.GO_ON, self.use("skip", bot="@bot3001", chat=str(OWNER)))

    def test_a_chat_that_events_wake_is_told_to_end_its_turn(self):
        self.sets_up()
        with mock.patch.object(self.app.EVENTS, "has", lambda bot: True):
            for out in (self.asks(), self.use("skip", bot="@bot3001", chat=str(OWNER))): self.assertNotIn("KEEP_LISTENING", out)

    def test_dots_never_loops(self):
        self.dm(OWNER, "/start claim_" + CLAIM); self.ucall(DOT_UA, "router_setup", session_id="dot", name="Pip")
        out = self.ucall(DOT_UA, "next_events", bot="@bot3001")[0]; self.assertIn("NOT_SUBSCRIBED", out); self.assertNotIn("KEEP_LISTENING", out)

    def test_a_codex_thread_is_told_to_loop_first(self):
        """It has no tool to subscribe with, and "you may end your turn" was in its way."""
        listen = self.sets_up(app="codex"); self.assertTrue(listen.startswith("LISTEN: start the loop now"), listen)
        self.assertLess(listen.index("don't end your turn"), listen.index("Only if you have a tool that subscribes"))
        self.assertIn('prompt: "New messages to @bot3001 arrived.', listen)   # one that can subscribe still learns how

    def test_a_work_chat_subscribes_first(self):
        listen = self.sets_up(); self.assertTrue(listen.startswith("LISTEN: this connector has an event, bot.inbox. Subscribe to it now"), listen)
        self.assertLess(listen.index("you may end your turn"), listen.index("run the loop instead: call next_events"))


class TestChatGPT(setups.OwnBot, unittest.TestCase):
    AGENT = "chatgpt"

    def test_a_picture_nobody_asked_for(self): self.assertEqual(_post(self.base + f"/dot-avatar/{BOT}/made-up", b"x", {})[0], 404)

    def test_chatgpt_end_to_end(self):
        self.dm(OWNER, "/start claim_" + CLAIM)

        # ChatGPT gets the session tools, and the instructions point it at the connector itself (no setup link)
        init = self.mcp("initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
        self.assertIn("If you are ChatGPT", init)
        listed = self.mcp("tools/list")["result"]["tools"]
        names = {x["name"] for x in listed}
        # Compare the same bot after OpenAI discovery to catch changes to shared annotations.
        original = {x["name"]: x["annotations"] for x in self.app.BOTS[BOT].tools("claude", "claude")}
        changed = {"send", "progress", "router_setup"}
        self.assertTrue(changed <= names)
        self.assertNotIn("batch", str([x["inputSchema"] for x in self.app.BOTS[BOT].tools("claude", "claude")]))   # ChatGPT's only
        for name in changed:
            self.assertIs(original[name]["destructiveHint"], False)
        for tool in listed:
            name = tool["name"]
            self.assertEqual("batch" in tool["inputSchema"]["properties"],
                             name in ("send", "progress", "claim", "skip", "next_events"), name)
            expected = dict(original[name])
            if name in changed:
                expected["destructiveHint"] = True
            self.assertEqual(tool["annotations"], expected, name)
        self.assertTrue({"router_setup", "next_events", "send", "bots", "add_bot"} <= names, names)
        # ChatGPT lists the tools once, at sign-in (a plain User-Agent from the Plugins page, "(Codex)" from a Codex
        # thread), and every chat on the connector keeps that list: it holds every ChatGPT chat's loop either way
        def guide(ua): return next(x for x in self.mcp("tools/list", ua=ua)["result"]["tools"] if x["name"] == "next_events")["description"]
        plain, codex = guide(DOT_UA), guide(CODEX_UA)
        for loop in ("Loop (Codex)", "Loop (Dots)", "Setup (ChatGPT"): self.assertIn(loop, plain)
        self.assertEqual(codex, plain)
        for other in ("Loop (Claude Code)", "CHECK_TIMEOUT:", "get_session and router_setup again"):
            self.assertNotIn(other, plain)   # no Claude ways, and ChatGPT's own wording

        # a chat sets the bot up with the id it made up: no session title, and its session is a ChatGPT chat's
        out, err = self.ucall(CODEX_UA, "router_setup", session_id="k7f3qz", name="Not Codex", agent="dot")   # which chat it is, its app says, never the model
        self.assertFalse(err, out)
        head, listen = out.split("\n")[:2]
        self.assertIn("\nAPP telegram: ", out)   # then the bot's app
        self.assertEqual(head, "RUNNING @bot3001")
        # a Codex chat subscribes to the bot's messages, with the prompt that fetches them: no loop holds its turn
        self.assertTrue(listen.startswith("LISTEN: this connector has an event, bot.inbox."), listen)
        self.assertIn('prompt: "New messages to @bot3001 arrived. If the event has an answer field', listen)
        self.assertIn("older bot.message event", listen)   # a connector whose event list is older than bot.inbox
        t = self.app.BOTS[BOT]
        self.assertEqual(t.R.router.config_().get("session_id"), "chatgpt:k7f3qz")
        self.assertEqual(t.router_state("chatgpt:k7f3qz"), ("this", "a ChatGPT chat (k7f3qz)"))
        out, _ = self.ucall(CODEX_UA, "router_setup", session_id="k7f3qz")
        self.assertEqual(out.split("\n")[0], "ALREADY_RUNNING @bot3001")
        lines = self.ucall(None, "bots", session_id="k7f3qz")[0]
        self.assertEqual(json.loads(lines.split("\n")[0][4:])["state"], "this")

        # next_events never asks ChatGPT for MCP_TOOL_TIMEOUT, and caps its wait under ChatGPT's ~120 s cut
        t0 = time.time()
        out, err = self.ucall(None, "next_events", bot="@bot3001", wait_s=1)
        self.assertFalse(err, out)
        self.assertTrue(out.startswith("NO ACTIONS"), out)
        self.assertLess(time.time() - t0, 10)
        self.assertLess(self.app.Bot.__init__.__globals__["CHATGPT_WAIT"], 120)
        # a Work chat makes the bot ChatGPT's: its name (a name passed in is Dots' only) and the ChatGPT mark
        self.assertEqual(t.chatgpt_kind(), "codex"); self.assertEqual(t.agent, "ChatGPT")
        wait_for(lambda: self.tg.by(BOT, "setMyName")[-1]["name"] == "ChatGPT", "the ChatGPT name")
        self.assertIn("ChatGPT", t.status())
        st = t.R.router.status_text()
        self.assertIn("ChatGPT Work chat (k7f3qz)", st)
        # a Codex thread says so (the server can't tell it from a Work chat): the bot becomes Codex, with the Codex mark
        self.ucall(CODEX_UA, "router_setup", session_id="k7f3qz", app="codex")
        self.assertEqual(t.agent, "Codex"); self.assertIn("Codex thread (k7f3qz)", t.R.router.status_text())
        wait_for(lambda: self.tg.by(BOT, "setMyName")[-1]["name"] == "Codex", "the Codex name")
        # nothing waits for it: that its turn ended is no news, nor that it's back (test_watchdog.py: TestChatThatLoopsInItsTurn)
        def says(): return [m["text"] for m in self.tg.by(BOT, "sendMessage") if m["text"].startswith(("⚠️", "✅"))]
        saved = t.last_poll; t.last_poll = time.time() - 3600; t._watchdog_tick()
        t.last_poll = time.time(); t._watchdog_tick()
        self.assertEqual(says(), [])
        t.last_poll = saved
        self.ucall(CODEX_UA, "router_setup", session_id="k7f3qz")   # a Work chat again: ChatGPT
        self.assertEqual(t.agent, "ChatGPT")
        wait_for(lambda: self.tg.by(BOT, "setMyName")[-1]["name"] == "ChatGPT", "the ChatGPT name again"); self.assertNotIn("claude.ai", st)

        # Dots takes the bot over: Dots' own name and picture, and /status says Dots
        photos = len(self.tg.by(BOT, "setMyProfilePhoto"))
        self.assertEqual(self.app.chatgpt_kind(DOT_UA), "dot"); self.assertEqual(self.app.chatgpt_kind(CODEX_UA), "codex")
        out = t.t_router_setup("chatgpt:dot", agent="dot", take_over=True, name="Pip")   # as their Move tap does
        self.assertTrue(out.startswith("RUNNING @bot3001"), out)
        self.assertEqual(t.chatgpt_kind(), "dot"); self.assertEqual(t.agent, "Dots")
        self.assertEqual(t.R.handler.AGENT(), "Pip")   # /start and the ready note name Dots by its own name
        wait_for(lambda: self.tg.by(BOT, "setMyName")[-1]["name"] == "Pip", "Dots' own name")   # before it has a picture
        # Dots doesn't loop in its own chat: router_setup tells it to subscribe to the bot.message event
        self.assertIn("\nLISTEN: ", out); self.assertNotIn("WAITER", out); self.assertNotIn("wait_dot", out)
        self.assertNotIn("wait_dot", {x["name"] for x in self.mcp("tools/list")["result"]["tools"]})
        # and a one-time link for its own look: uploaded, framed for the round crop, and the bot's picture
        line = [l for l in out.splitlines() if l.startswith("PICTURE ")][0]
        self.assertIn('"picture"', line)   # its profile picture's URL, first; the upload link only with a file
        self.assertIn("Do this first", line)   # Dots skipped it when it came after the events step
        self.assertLess(out.index("\nPICTURE "), out.index("\nLISTEN: "))
        url = re.search(r"'(https://cloud\.test/dot-avatar/3001/[^']+)'", line).group(1)
        path = url[len("https://cloud.test"):]
        from server.agents import avatar as A
        png = A._png(4, 4, [[200, 200, 0] * 4] * 4)
        photos = len(self.tg.by(BOT, "setMyProfilePhoto"))
        code, _, body = _post(self.base + path, png, {"Content-Type": "application/octet-stream"})
        self.assertEqual((code, body.strip()), (200, b"picture set"))
        wait_for(lambda: len(self.tg.by(BOT, "setMyProfilePhoto")) > photos, "Dots' own picture")
        def look():
            """The bot's picture: its width, a corner's color and the middle's."""
            with open(os.path.join(t.dir, "avatar.png"), "rb") as f: w, h, rows = A._decode_png(f.read())
            return w, rows[0][0][:3], rows[h // 2][w // 2][:3]
        self.assertEqual(look(), (6, (221, 228, 242), (200, 200, 0)))   # 4 px, with room around it
        self.assertEqual(_post(self.base + path, png, {})[0], 404)   # the link works once

        # or its profile picture's URL in router_setup: fetched from OpenAI's image hosts only, once per URL
        out = t.t_router_setup("chatgpt:dot", agent="dot", picture="https://evil.example/p.png")
        self.assertIn("PICTURE (not set: the URL must be https on persistent.oaistatic.com or *.oaiusercontent.com, not https://evil.example)", out)
        got = []
        class R:
            def __init__(s, d): s.d = d
            def read(s, n=-1): return s.d
            def __enter__(s): return s
            def __exit__(s, *a): return False
        class O:
            def open(s, req, timeout=None): got.append(req.full_url); return R(A._png(4, 4, [[10, 20, 30] * 4] * 4))
        photos = len(self.tg.by(BOT, "setMyProfilePhoto"))
        pic = "https://persistent.oaistatic.com/dot/p1.png"
        with mock.patch("urllib.request.build_opener", lambda *a: O()):
            out = t.t_router_setup("chatgpt:dot", agent="dot", picture=pic)
            self.assertIn("\nPICTURE_SET ", out); self.assertNotIn("dot-avatar", out)
            self.assertEqual(look(), (6, (221, 228, 242), (10, 20, 30)))
            self.assertIn("PICTURE_SET", t.t_router_setup("chatgpt:dot", agent="dot", picture=pic))
        self.assertEqual(got, [pic])   # the same URL again isn't fetched again
        wait_for(lambda: len(self.tg.by(BOT, "setMyProfilePhoto")) > photos, "Dots' picture from its URL")
        # ChatGPT also gives an address that names a region and is signed, so it's a new one each time: taken too, and the
        # same picture at a new address isn't given to Telegram again. A host that only looks like it is refused.
        got.clear(); O.color = [40, 50, 60]
        O.open = lambda s, req, timeout=None: (got.append(req.full_url), R(A._png(4, 4, [O.color * 4] * 4)))[1]
        signed = ["https://sdmntprcentralus.oaiusercontent.com/files/p/raw?sig=1", "https://sdmntpreastus2.oaiusercontent.com/files/p/raw?sig=2"]
        sent = len(self.tg.by(BOT, "setMyProfilePhoto"))
        with mock.patch("urllib.request.build_opener", lambda *a: O()):
            self.assertIn("\nPICTURE_SET ", t.t_router_setup("chatgpt:dot", agent="dot", picture=signed[0]))
            self.assertEqual(look(), (6, (221, 228, 242), (40, 50, 60)))
            wait_for(lambda: len(self.tg.by(BOT, "setMyProfilePhoto")) > sent, "Dots' picture from a signed URL")
            sent = len(self.tg.by(BOT, "setMyProfilePhoto"))
            with mock.patch.object(t, "apply_identity") as again:
                self.assertIn("\nPICTURE_SET ", t.t_router_setup("chatgpt:dot", agent="dot", picture=signed[1]))
                again.assert_not_called()
            for bad in ("https://oaiusercontent.com.example.com/p", "https://eviloaiusercontent.com/p", "https://oaiusercontent.com/p",
                        "https://x.oaiusercontent.com@example.com/p", "http://x.oaiusercontent.com/p"):
                self.assertIn("PICTURE (not set: the URL must be https on ", t.t_router_setup("chatgpt:dot", agent="dot", picture=bad), bad)
        self.assertEqual(got, signed)   # nothing else was fetched

        def dm(text): self.dm(OWNER, text)
        # not subscribed yet: next_events never holds Dots up, and tells it to subscribe
        t0 = time.time()
        out, err = self.ucall(DOT_UA, "next_events", bot="@bot3001")
        self.assertFalse(err, out); self.assertTrue(out.startswith("NO ACTIONS"), out); self.assertLess(time.time() - t0, 5)
        self.assertIn("NOT_SUBSCRIBED", out)
        # a waiter task from before events retires at once
        self.assertTrue(self.ucall(CODEX_UA, "wait_dot", bot="@bot3001")[0].startswith("EVENTS"))

        # MCP events: ChatGPT subscribes to the bot's messages, and each new batch is a signed webhook (no waiter)
        import hmac as _h
        posts, echo = [], {"ok": True}
        def poster(url, secret, sid, msg_id, body, timeout=10):
            b = json.loads(body); posts.append((url, secret, sid, msg_id, body, b))
            if b.get("type") == "verification":
                return 200, json.dumps({"challenge": b["challenge"] if echo["ok"] else "nope"}).encode()
            return 200, b"{}"
        self.app.EVENTS.post = poster
        init = self.mcp("initialize", {"protocolVersion": "2025-03-26"})["result"]
        self.assertIn("events", init["capabilities"])
        self.assertEqual([e["name"] for e in self.mcp("events/list")["result"]["events"]], ["bot.inbox", "bot.message"])
        sec = "whsec_" + base64.b64encode(os.urandom(32)).decode()
        sub = {"name": "bot.message", "arguments": {"bot": "@bot3001"},
               "delivery": {"mode": "webhook", "url": "https://8.8.8.8/hook", "secret": sec}, "cursor": None}
        r = self.mcp("events/subscribe", sub)["result"]
        self.assertTrue(r["id"].startswith("sub_"), r); self.assertIsNone(r["cursor"]); self.assertTrue(r["refreshBefore"].endswith("Z"))
        self.assertEqual(len([x for x in posts if x[5].get("type") == "verification"]), 1)
        self.assertEqual(self.mcp("events/subscribe", sub)["result"]["id"], r["id"])   # a refresh: same subscription
        self.assertEqual(len([x for x in posts if x[5].get("type") == "verification"]), 1)   # its callback was verified already
        bad = self.mcp("events/subscribe", dict(sub, arguments={"bot": "@someone_else"}))
        self.assertEqual(bad["error"]["code"], -32602)   # only the account's own bots
        echo["ok"] = False
        bad = self.mcp("events/subscribe", dict(sub, delivery=dict(sub["delivery"], url="https://8.8.4.4/hook")))
        self.assertEqual((bad["error"]["code"], bad["error"]["data"]["reason"]), (-32015, "challenge_failed"))
        echo["ok"] = True
        t0 = time.time()
        dm("event me FIG-9")
        wait_for(lambda: any(x[5].get("name") == "bot.message" for x in posts), "the event")
        self.assertLess(time.time() - t0, 0.9)   # sent as the message arrives: no batching wait, not even the 1 s tick
        dm("and the FIG-10 one")   # before Dots wakes: it joins the held batch, with no event of its own
        url, secret, sid, msg_id, body, ev = [x for x in posts if x[5].get("name") == "bot.message"][0]
        self.assertEqual((url, sid, msg_id, ev["data"]["bot"]), ("https://8.8.8.8/hook", r["id"], ev["eventId"], "@bot3001"))
        self.assertIn("FIG-9", ev["data"]["preview"]); self.assertIsNone(ev["cursor"])
        from server.connector import mcp_events as E   # Standard Webhooks: HMAC-SHA256 of "<id>.<ts>.<body>" with the key after whsec_
        mac = _h.new(base64.b64decode(sec[6:]), f"{msg_id}.123.".encode() + body, hashlib.sha256).digest()
        self.assertEqual(E.sign(sec, msg_id, "123", body), "v1," + base64.b64encode(mac).decode())
        # Dots wasn't woken (best effort): the owner hears so, once for this wake
        def missed(): return [m for m in self.tg.by(BOT, "sendMessage") if "didn't pick up new messages" in m["text"]]
        t._watchdog_tick(); self.assertEqual(missed(), [])   # not yet
        age = sys.modules["server.bot"].DOT_MISSED_S + 1; t.woken = (t.woken[0], t.woken[1] - age); t.duet_call -= age
        t._watchdog_tick(); t._watchdog_tick()
        self.assertEqual(len(missed()), 1); self.assertIn("send: continue", missed()[0]["text"])
        out, _ = self.ucall(DOT_UA, "next_events", bot="@bot3001")
        self.assertIn("FIG-9", out); self.assertNotIn("NOT_SUBSCRIBED", out)
        self.assertIn("FIG-10", out); self.assertEqual(out.count("\nCHAT 50 "), 1)
        self.assertEqual(len([x for x in posts if x[5].get("name") == "bot.message"]), 1)
        t._watchdog_tick(); self.assertEqual(len(missed()), 1)   # fetched: nothing more to say
        # a batch held while Dots was still answering: its send says so, so Dots fetches it before its turn ends
        out, err = self.ucall(DOT_UA, "send", bot="@bot3001", chat=str(OWNER), text="on it")
        self.assertFalse(err, out); self.assertNotIn("MORE_WAITING", out)   # nothing held
        with t.inbox_lock, open(t._held_path(), "w") as f: f.write("held while busy")
        out, err = self.ucall(DOT_UA, "send", bot="@bot3001", chat=str(OWNER), text="done")
        self.assertFalse(err, out); self.assertTrue(out.startswith("sent"), out)
        self.assertIn('MORE_WAITING: new messages to @bot3001 arrived while you worked. Call next_events with {"bot": "@bot3001"}', out)
        self.assertIn("MORE_WAITING", self.ucall(DOT_UA, "skip", bot="@bot3001", chat=str(OWNER))[0])
        self.assertEqual(self.ucall(DOT_UA, "next_events", bot="@bot3001")[0], "held while busy")
        self.assertNotIn("MORE_WAITING", self.ucall(DOT_UA, "send", bot="@bot3001", chat=str(OWNER), text="all done")[0])
        # a new batch is held with its own wake's time already set, so a watchdog looking in between never pairs it
        # with the last wake's (stale) time: that once alerted a second before the event even went out
        t.woken = (t.woken[0], t.woken[1] - age)
        ages, real, batch = [], t.inbox_lock, ["held text"]
        class Spy:   # inbox_lock: how old the wake is each time the held batch is read or written
            def __enter__(s): ages.append(time.time() - t.woken[1]); return real.__enter__()
            def __exit__(s, *a): return real.__exit__(*a)
        with mock.patch.object(t, "_take_batch", lambda **k: batch.pop() if batch else None), \
                mock.patch.object(self.app.EVENTS, "fire", lambda *a: None):
            t.linger_due = 0.0   # the reply above asked for one more call: don't leave the batch to it
            t.inbox_lock = Spy()
            try: t.event_tick()
            finally: t.inbox_lock = real
        self.assertLess(ages[-1], 1)   # written: woken was already this wake's
        t._watchdog_tick(); self.assertEqual(len(missed()), 1)
        t._take_held()
        self.assertGreater(t.seen(), time.time() - 30)   # the event tick counts as listening (the watchdog stays quiet)
        n = len(posts); time.sleep(2); self.assertEqual(len(posts), n)   # fetched: not sent again
        self.assertEqual(self.mcp("events/unsubscribe", {k: sub[k] for k in ("name", "arguments")} |
                              {"delivery": {"mode": "webhook", "url": "https://8.8.8.8/hook"}})["result"], {})
        self.assertFalse(self.app.EVENTS.has(BOT))
        wait_for(lambda: self.tg.by(BOT, "setMyName")[-1]["name"] == "Pip", "Dots' own name")
        wait_for(lambda: len(self.tg.by(BOT, "setMyProfilePhoto")) > photos, "Dots' picture")
        self.assertIn("Dots answers every chat", t.R.router.status_text())
        self.assertIn("Dots", t.status())

        # a loop set up before Codex and Dots were told apart: its next poll names the bot after the chat that runs it
        with t.R.state.editing(t.R.state.ROUTER) as r: r.pop("chatgpt", None)
        self.ucall(CODEX_UA, "next_events", bot="@bot3001", wait_s=1)
        self.assertEqual(t.chatgpt_kind(), "codex"); self.assertEqual(t.agent, "ChatGPT")
        self.ucall(DOT_UA, "next_events", bot="@bot3001", wait_s=1)
        self.assertEqual(t.chatgpt_kind(), "codex")   # only once: set up, it stays until the next router_setup

        # Codex with events: a DM is an event, and the Codex chat's next_events returns it at once (no 90 s wait)
        self.assertTrue(self.mcp("events/subscribe", sub)["result"]["id"].startswith("sub_"))
        self.assertTrue(t.events_on())
        n = len(posts); dm("codex event PLUM-5")
        end = time.time() + 30   # a batch goes out after the inbox's quiet window (~5 s), slower when the suite runs
        while not any(x[5].get("name") == "bot.message" and "PLUM-5" in x[5]["data"]["preview"] for x in posts[n:]):
            self.assertLess(time.time(), end, "Codex's event"); time.sleep(0.2)
        t0 = time.time(); out, _ = self.ucall(CODEX_UA, "next_events", bot="@bot3001")
        self.assertIn("PLUM-5", out); self.assertLess(time.time() - t0, 5)
        t0 = time.time(); out, _ = self.ucall(CODEX_UA, "next_events", bot="@bot3001")
        self.assertTrue(out.startswith("NO ACTIONS"), out); self.assertLess(time.time() - t0, 5)   # nothing waits: the turn can end

        # the bot moves to another chat: the old chat's subscription ends, and its refresh is refused; the new chat's works
        t.t_router_setup("chatgpt:q7m4xk", agent="codex", take_over=True)
        self.assertFalse(t.events_on())
        self.assertEqual(self.mcp("events/subscribe", sub)["error"]["message"], "@bot3001 now runs in another chat: only that chat subscribes to it")
        other = dict(sub, delivery=dict(sub["delivery"], url="https://8.8.8.8/hook2"))
        self.assertTrue(self.mcp("events/subscribe", other)["result"]["id"].startswith("sub_"))
        self.assertTrue(t.events_on())
        self.assertTrue(json.load(open(self.app.EVENTS.path))["_revoked"][BOT])   # kept across restarts

        # ------------------------------------------------ bot.inbox: the event carries the messages
        B = sys.modules["server.bot"]
        def use(tool, **a): return self.ucall(CODEX_UA, tool, bot="@bot3001", **a)[0]
        def inbox(word):
            """The bot.inbox events that carry word."""
            return [x[5]["data"] for x in posts if x[5].get("name") == "bot.inbox" and word in x[5]["data"].get("answer", "")]
        def olds(): return len([1 for x in posts if x[5].get("name") == "bot.message"])
        def texts(): return [m.get("text") or str(m) for m in self.tg.by(BOT, "sendMessage") + self.tg.by(BOT, "sendRichMessage")]
        new = dict(other, name="bot.inbox")
        self.assertTrue(self.mcp("events/subscribe", new)["result"]["id"].startswith("sub_"))
        use("next_events"); n_old = olds()
        dm("full text LIME-1 " + "x" * 3000)   # longer than bot.message's preview
        wait_for(lambda: inbox("LIME-1"), "the event with its message")
        ev = inbox("LIME-1")[0]
        self.assertIn("x" * 3000, ev["answer"]); self.assertIn("CHAT 50 ", ev["answer"]); self.assertIn(ev["batch"], ev["summary"])
        self.assertEqual(olds(), n_old)   # subscribed to both: only bot.inbox, or it would answer twice
        # a call without the batch (an earlier answer, still being written) doesn't count as having seen it
        self.assertIn("MORE_WAITING", use("send", chat=str(OWNER), text="late answer"))
        self.assertIn("LIME-1", t._held_answer())
        # the first call that names the batch picks it up: no next_events, and the owner hears no "didn't pick up"
        self.assertEqual(use("progress", chat=str(OWNER), text="🔍 looking", batch=ev["batch"]), "ok")
        self.assertEqual(t._held_answer(), "")
        out = use("send", chat=str(OWNER), text="the LIME answer", batch=ev["batch"])   # the same event's next call goes through
        self.assertTrue(out.startswith("sent"), out)
        self.assertIn('NEXT: once every chat is answered, call next_events with {"bot": "@bot3001", "wait_s": 30}', out)
        # that call: a quick follow-up comes back in it, with no event
        n = len(posts); got = []
        th = threading.Thread(target=lambda: got.append(use("next_events", wait_s=30))); th.start()
        wait_for(lambda: t.lingering, "the open call"); time.sleep(1.2)
        t0 = time.time(); dm("follow-up LIME-2"); th.join(10)
        self.assertIn("LIME-2", got[0]); self.assertLess(time.time() - t0, 2)
        time.sleep(1.5); self.assertEqual(len(posts), n); self.assertEqual(t.lingering, 0)
        with mock.patch.object(B, "LINGER_S", 3):   # nothing came: it says to end the turn, and events wake the chat again
            t0 = time.time(); out = use("next_events", wait_s=30)
        self.assertTrue(out.startswith("NO ACTIONS\nEnd your turn now"), out); self.assertLess(time.time() - t0, 6)
        # a follow-up that beats the open call by a moment waits for it, instead of starting a second run
        use("send", chat=str(OWNER), text="ok"); n = len(posts); dm("early LIME-7"); time.sleep(1.5)
        self.assertEqual(len(posts), n); self.assertIn("LIME-7", use("next_events", wait_s=30)); self.assertEqual(len(posts), n)
        use("send", chat=str(OWNER), text="ok"); dm("no call LIME-8")   # that call never comes: the event goes out after all
        wait_for(lambda: inbox("LIME-8"), "the event"); use("skip", chat=str(OWNER), batch=inbox("LIME-8")[0]["batch"])
        # "fix it", then "wait, don't" while the chat is waking: the first answer isn't sent, both are answered together
        dm("fix it LIME-9"); wait_for(lambda: inbox("LIME-9"), "the event"); ev = inbox("LIME-9")[0]; n = len(posts)
        dm("wait, do not LIME-10"); out = use("send", chat=str(OWNER), text="STALE", batch=ev["batch"])
        self.assertTrue(out.startswith("NOT_SENT"), out); self.assertIn("LIME-9", out); self.assertIn("LIME-10", out)
        self.assertNotIn("NEXT:", out)
        self.assertTrue(use("send", chat=str(OWNER), text="both", batch=ev["batch"]).startswith("sent"))
        time.sleep(1.2); self.assertEqual(len(posts), n)   # the newer message starts no run of its own
        self.assertFalse([x for x in texts() if "STALE" in x])
        # next_events took the batch first (MORE_WAITING): the event's own run comes later and must not answer again
        dm("raced LIME-3"); wait_for(lambda: inbox("LIME-3"), "the event"); ev = inbox("LIME-3")[0]
        self.assertIn("LIME-3", use("next_events"))
        self.assertTrue(use("send", chat=str(OWNER), text="once").startswith("sent"))
        self.assertTrue(use("send", chat=str(OWNER), text="TWICE", batch=ev["batch"]).startswith("ALREADY_HANDLED"))
        # sent again because nobody picked it up: two runs for the same messages, and only the first one answers
        dm("again LIME-4"); wait_for(lambda: inbox("LIME-4"), "the event")
        t.wake_at -= B.REWAKE_S + 1; wait_for(lambda: len(inbox("LIME-4")) == 2, "the event again")
        a, b = (x["batch"] for x in inbox("LIME-4")); self.assertNotEqual(a, b)
        self.assertTrue(use("send", chat=str(OWNER), text="first run", batch=b).startswith("sent"))
        self.assertTrue(use("send", chat=str(OWNER), text="TWICE", batch=a).startswith("ALREADY_HANDLED"))
        self.assertFalse([x for x in texts() if "TWICE" in x])
        # nothing in it needs an answer: skip picks it up. After a restart the id still matches the held text
        dm("thanks LIME-5"); wait_for(lambda: inbox("LIME-5"), "the event"); ev = inbox("LIME-5")[0]
        t.batches.clear(); t.held = (None, None)
        self.assertTrue(use("skip", chat=str(OWNER), batch=ev["batch"]).startswith("skipped")); self.assertEqual(t._held_answer(), "")
        # too long for an event: it says to fetch instead
        n = len(posts)
        with mock.patch.object(E, "ANSWER_MAX", 10):
            dm("long LIME-6"); wait_for(lambda: len(posts) > n, "the event")
        self.assertEqual(set(posts[n][5]["data"]), {"bot", "summary"}); self.assertIn("call next_events", posts[n][5]["data"]["summary"])
        self.assertIn("LIME-6", use("next_events"))


class TestAChatThatIsGone(setups.OwnBot, unittest.TestCase):
    """Seen 2026-12-30: the app of a ChatGPT chat that looped was closed, and a message went out on its dead call. "continue"
    brought the chat back, and it was told NO ACTIONS: nobody ever answered."""
    AGENT = "chatgpt"

    def loaded(self):
        self.logs = []; self.app.log = lambda *a: self.logs.append(" ".join(str(x) for x in a))
        self.clock = T.Clock(sys.modules[self.app.Bot.__module__], by_hand=30)

    def asks(self): return self.ucall(CODEX_UA, "next_events", bot="@bot3001", wait_s=1)[0]
    def sets_up(self, sid="k7f3qz", **more): self.assertIn("RUNNING ", self.ucall(CODEX_UA, "router_setup", session_id=sid, **more)[0])

    def loses(self, text):
        """A chat that loops, whose app closes while it waits: the message goes out on that call."""
        self.dm(OWNER, "/start claim_" + CLAIM); self.sets_up(); self.assertTrue(self.asks().startswith("NO ACTIONS"))
        dead = self.open("next_events"); T._until(lambda: dead.pings); dead.cut(); n = len(self.logs); self.dm(OWNER, text)
        T._until(lambda: any("tool next_events: " in l for l in self.logs[n:]), "the message to go out")

    def test_its_message_comes_again_when_it_is_back(self):
        self.loses("PLUM-77"); got = self.asks(); self.assertIn("PLUM-77", got); self.assertIn("\nAGAIN: ", got)
        self.assertFalse(self.ucall(CODEX_UA, "send", bot="@bot3001", chat=str(OWNER), text="Here")[1])
        self.assertTrue(self.asks().startswith("NO ACTIONS"))   # answered: never again

    def test_also_when_it_sets_up_again_or_another_chat_does(self):
        self.loses("PLUM-77"); self.sets_up(); self.assertIn("PLUM-77", self.asks())
        self.sets_up("q7m4xk", take_over=True); self.assertIn("PLUM-77", self.asks())

    def test_a_chat_that_subscribes_gets_it_as_an_event(self):
        """Once, and not while the chat that has it may still be answering."""
        self.loses("PLUM-77"); fired = []; t, E = self.app.BOTS[BOT], self.app.EVENTS
        with mock.patch.object(E, "has", lambda bot: True), mock.patch.object(E, "fire", lambda bot, name, text, batch: fired.append((text, batch))):
            t.event_tick(); self.assertEqual(fired, [])
            self.clock.ahead += 301; t.event_tick(); t.event_tick()
            self.assertEqual(len(fired), 1); self.assertIn("PLUM-77", fired[0][0])
            self.assertFalse(self.ucall(CODEX_UA, "send", bot="@bot3001", chat=str(OWNER), text="Here", batch=fired[0][1])[1])
            self.clock.ahead += 301; t.event_tick(); self.assertEqual(len(fired), 1)

    def test_what_came_since_goes_out_in_the_same_event(self):
        self.loses("PLUM-77"); fired = []; t, E = self.app.BOTS[BOT], self.app.EVENTS
        self.dm(OWNER, "FIG-9"); self.assertTrue(t.batch_waits())   # the watchdog holds it
        with mock.patch.object(E, "has", lambda bot: True), mock.patch.object(E, "fire", lambda bot, name, text, batch: fired.append(text)):
            self.clock.ahead += 301; t.event_tick(); t.event_tick()
        self.assertEqual(len(fired), 1); self.assertEqual([json.loads(l[6:])["text"] for l in fired[0].splitlines() if l.startswith("EVENT ")], ["PLUM-77", "FIG-9"])


if __name__ == "__main__":
    unittest.main()
