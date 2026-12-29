"""Reports (server/reports.py): the core says what happened, and whoever started the server decides who listens. A listener
that fails is logged and skipped: the message still reaches the agent, and the next listener still hears of it."""
import contextlib, io, json, sys, types, unittest

import setups
from inside import ROOT, Clock, http, wait_for
from setups import BOT, KEY, OWNER

sys.path.insert(0, ROOT)
from server import reports  # noqa: E402

SAID = "a made-up question"


class Hears:
    """A listener that keeps what it hears: [(report, what it holds)]."""
    def __init__(self): self.got = []

    def __getattr__(self, name):
        if name.startswith("_") or name == "enabled": raise AttributeError(name)
        return lambda *a, **kw: self.got.append((name, a, kw))

    def names(self): return {name for name, _, _ in self.got}


class Fails(Hears):
    """A listener where every report fails, with an error that quotes what it was told."""
    def __getattr__(self, name):
        heard = super().__getattr__(name)
        def fail(*a, **kw): heard(*a, **kw); raise RuntimeError(f"it can't take {a} {kw}")
        return fail


class TestReports(unittest.TestCase):
    def tearDown(self): reports.listen()

    def test_with_no_listener_a_report_does_nothing(self):
        self.assertFalse(reports.heard("message")); reports.event("1", "log", {}); reports.telegram_reachable(5, 2)

    def test_a_listener_hears_what_it_has_a_function_for_while_its_on(self):
        got = []; on = types.SimpleNamespace(event=lambda *a: got.append(a), enabled=lambda: True)
        reports.listen(on); reports.event("1", "log", {}); reports.telegram_unreachable("made-up reason")
        self.assertEqual(got, [("1", "log", {})]); self.assertEqual((reports.heard("event"), reports.heard("message")), (True, False))
        on.enabled = lambda: False; reports.event("2", "log", {}); self.assertEqual(len(got), 1); self.assertFalse(reports.heard("event"))

    def test_one_that_cant_say_whether_its_on_is_skipped(self):
        hears = Hears(); broken = types.SimpleNamespace(event=lambda *a: None, enabled=lambda: 1 / 0); reports.listen(broken, hears)
        with contextlib.redirect_stderr(io.StringIO()) as err: reports.event("1", "log", {})
        self.assertEqual(hears.got, [("event", ("1", "log", {}), {})]); self.assertIn("SimpleNamespace.enabled failed: ZeroDivisionError (test_reports.py:", err.getvalue())


class TestAFailingListener(setups.OwnBot, unittest.TestCase):
    def test_it_never_stops_a_message(self):
        t = self.set_up(); fails, hears = Fails(), Hears(); self.app.reports.listen(fails, hears)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.dm(OWNER, SAID)
            wait_for(lambda: SAID in self.call("next_events", mcp_tool_timeout="2400000", wait_s=5), "their message, at the agent")
            self.assertTrue(self.call("send", chat=str(OWNER), text="a made-up answer").startswith("sent"))
        self.assertTrue(any("a made-up answer" in str(p) for p in self.tg.by(BOT, "reply")), "the answer didn't reach Telegram")
        for who in (fails, hears): self.assertLessEqual({"inbound", "outbound", "event", "bot_event", "message"}, who.names())
        said = [ln for ln in err.getvalue().splitlines() if ln.startswith("[reports] ")]
        self.assertTrue(any(ln.startswith("[reports] Fails.message failed: RuntimeError (test_reports.py:") for ln in said), said[:5])
        self.assertNotIn(SAID, "".join(said)); self.assertNotIn("a made-up answer", "".join(said))

    def test_whose_and_which_they_are(self):
        """Each names its bot, a tool's run says how it went, and a group message that the agent may leave is marked."""
        t = self.set_up(); hears = Hears(); self.app.reports.listen(hears); heard = lambda name: [(a, kw) for what, a, kw in hears.got if what == name]
        self.assertTrue(self.call("send", chat=str(OWNER), text="hi").startswith("sent")); self.assertEqual({a[0].bot_id for a, _ in heard("outbound")}, {BOT})
        (bot, kind, run), = [a for a, _ in heard("event") if a[1] == "tool"]
        self.assertEqual((bot, kind, {k: v for k, v in run.items() if k != "seconds"}), (BOT, "tool", {"name": "send", "platform": "claude", "chat": str(OWNER), "ok": True}))
        t.R.events.OBSERVER("emitted", {"chat_id": -5, "user_id": OWNER, "maybe_for_you": True}); self.assertIs(heard("message")[-1][1].get("smart_mode"), True)
        t.R.events.OBSERVER("emitted", {"chat_id": -5, "user_id": OWNER}); self.assertNotIn("smart_mode", heard("message")[-1][1])
        t.log("a made-up line"); self.assertIn((BOT, "log", {"line": "a made-up line"}), [a for a, _ in heard("event")])

    def test_a_call_that_its_app_gave_up_on(self):
        self.set_up(); hears = Hears(); self.app.reports.listen(hears); clock = Clock(sys.modules[self.app.Bot.__module__])
        self.call("next_events", wait_s=1, mcp_tool_timeout="2400000"); hears.got.clear()
        call = self.open("next_events", wait_s=2000); wait_for(lambda: call.pings, "the call to wait"); call.cut()
        def told(): clock.ahead += 16; return [(a[2], a[5]) for what, a, _ in hears.got if what == "tool_called"]   # it says that it's still there every 15 s
        self.assertEqual(wait_for(told, "its report"), [("next_events", "cancelled")])

    def test_a_malformed_chat_is_the_agents_mistake_and_a_refused_one_is_not(self):
        self.set_up(); hears = Hears(); self.app.reports.listen(hears)
        def send(chat):
            hears.got.clear()
            _, _, body = http(f"{self.base}/mcp/{KEY}", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "send", "arguments": {"chat": chat, "text": "hi"}}})
            self.assertIn(b"isError", body); self.assertIn(b"Nothing was sent.", body)
            return [a[5] for what, a, _ in hears.got if what == "tool_called"]
        for chat in ('"-100123:9"', "-100123:", "general", ""):   # the first: a chat with quotes around it, as an agent sent on 2026-12-26
            with self.subTest(chat=chat): self.assertEqual(send(chat), ["validation"])
        for chat in ("-100123:9", "999"):   # well formed, but it never wrote to this bot
            with self.subTest(chat=chat): self.assertEqual(send(chat), ["internal"])

    def test_a_file_id_copied_wrong_is_the_agents_mistake_and_any_other_failure_is_not(self):
        t = self.set_up(); hears = Hears(); self.app.reports.listen(hears); self.tg.refuse, self.tg.refuse_why = {"getFile"}, "Bad Request: invalid file_id"
        photo, doc, seen = ("AgACAgEAAyEFAAMB" + c * 16 + "AQADAgADeAADPQQ" for c in ("aB3_", "dE5-", "gH7x"))
        def arrives(**what): self.arrives(message={"message_id": self.n + 1, "date": 1, "chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER, "first_name": "U"}, **what})
        arrives(photo=[{"file_id": photo, "file_size": 300000}]); arrives(document={"file_id": doc, "file_name": "a.pdf", "file_size": 900})
        group = {"chat": {"id": -5, "type": "group"}}   # said in a group before the bot was addressed: its id comes in the context lines
        t.R.access.remember_context({**group, "from": {"first_name": "U"}, "photo": [{"file_id": seen, "file_size": 300000}]}, ""); self.assertIn(seen, t.R.access.take_context(group)[0])
        def fetch(tool, fid):
            hears.got.clear(); said, failed = self.ucall(None, tool, file_id=fid); self.assertTrue(failed)
            return [a[5] for what, a, _ in hears.got if what == "tool_called"], said
        for tool, own in (("fetch_image", photo), ("fetch_file", doc), ("fetch_image", seen)):
            for wrong in (own[:50] + "Z" + own[51:], own[:50] + own[55:], own[:40], own[:50] + "\u2026", own[:50] + " " + own[50:]):
                with self.subTest(tool=tool, wrong=wrong): self.assertEqual(fetch(tool, wrong)[0], ["validation"])
            with self.subTest("the id it was given", tool=tool): self.assertEqual(fetch(tool, own), (["internal"], "error: Telegram 400: Bad Request: invalid file_id"))
        self.assertEqual(fetch("fetch_image", photo[:50] + "Z" + photo[51:])[1], "error: Telegram 400: Bad Request: invalid file_id")   # the agent is told the same
        another = "AgACAgEAAyEFAAMB" + "kL9w" * 16 + "AQADAgADeAADPQQ"   # not near one it was given: it can be from before a restart, or ours
        self.assertEqual(fetch("fetch_image", another)[0], ["internal"])
        self.tg.retry_after = 1   # Telegram fails for a reason of its own: never the agent's mistake
        self.assertEqual(fetch("fetch_image", photo[:50] + "Z" + photo[51:])[0], ["internal"])

    def test_an_emoji_telegram_does_not_take_is_the_agents_mistake_and_any_other_failure_is_not(self):
        self.set_up(); hears = Hears(); self.app.reports.listen(hears); self.tg.refuse = {"setMessageReaction"}
        self.arrives(message={"message_id": 7, "date": 1, "chat": {"id": OWNER, "type": "private"}, "from": {"id": OWNER, "first_name": "U"}, "text": "hi"})
        def react(emoji):
            hears.got.clear(); said, failed = self.ucall(None, "react", chat=str(OWNER), message_id=7, emoji=emoji)
            return [a[5] for what, a, _ in hears.got if what == "tool_called"], said, failed
        self.tg.refuse_why = "Bad Request: REACTION_INVALID"; kind, said, failed = react("\U0001f680")
        self.assertEqual((kind, failed), (["validation"], True)); self.assertTrue(said.startswith("error: Telegram 400: Bad Request: REACTION_INVALID. Nothing was set."), said)
        for one in ("\U0001f44d", "\u2764", "\U0001f937\u200d\u2640"): self.assertIn(one, said.split(": ")[-1].split())   # what it can choose from
        self.tg.refuse_why = "Bad Request: message to react not found"
        self.assertEqual(react("\U0001f44d"), (["internal"], "error: Telegram 400: Bad Request: message to react not found", True))
        self.tg.refuse_why, self.tg.retry_after = "Bad Request: REACTION_INVALID", 1; self.assertEqual(react("\U0001f680")[0], ["internal"])   # a 429
        self.tg.refuse = (); self.assertEqual(react("\U0001f44d"), ([None], "reacted", False))

    def test_the_same_on_whatsapp(self):
        from server.apps.events import WrongFileId
        from server.apps.whatsapp.api import WAError
        from server.relay import Relay
        R = Relay(self.home, "whatsapp", whatsapp_keys=["a-made-up-key"]); own = "0b9f7c1e-55aa-4d0e-9c37-1f2e3d4c5b6a"
        def refuse(status):
            def request(*a, **kw): raise WAError(status, 0, "made-up reason")
            R.messenger.request = request
        def failure(fid):
            with self.assertRaises(Exception) as got: R.messenger.fetch_by_id(fid)
            return type(got.exception)
        R.events.EMIT_SINK = lambda d, u: None; R.events.emit({"image_file_id": own}, None); refuse(404)
        self.assertEqual([failure(x) for x in (own[:-1] + "b", own[:20], own[:5])], [WrongFileId] * 3)
        self.assertEqual([failure(x) for x in (own, "7d1c2b3a-9e8f-4a6b-8c5d-e4f3a2b1c0d9")], [RuntimeError] * 2)
        refuse(500); self.assertIs(failure(own[:-1] + "b"), WAError)

    def test_nor_a_setup_page_an_app_that_connects_or_a_tool_call(self):
        """And these reports hold fields of their own: nothing else of the request, which can hold a key or what someone wrote."""
        t = self.set_up(); fails, hears = Fails(), Hears(); self.app.reports.listen(fails, hears)
        app = {"User-Agent": "made-up-app/1", "X-Anthropic-Client": "MadeUp", "Mcp-Session-Id": "s1", "MCP-Protocol-Version": "2025-06-18",
               "Authorization": "Bearer not-for-reports", "Cookie": "a=not-for-reports", "Referer": "https://Site.test/not-for-reports?q=not-for-reports"}
        def ask(method, **params):
            code, sent, body = http(f"{self.base}/mcp/{KEY}", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, app); self.assertEqual(code, 200); return sent, body
        with contextlib.redirect_stderr(io.StringIO()):
            for page, referer in (("setup.md?utm_source=somewhere&key=not-for-reports", app["Referer"]), ("setup-muse.md", ""), ("setup.md?utm_source=x", "http://[not-an-address")):
                self.assertEqual(http(f"{self.base}/{page}", headers={"User-Agent": "made-up-app/1", "Referer": referer})[0], 200)
            sid = ask("initialize", protocolVersion="2025-06-18", clientInfo={"name": "MadeUp", "version": "1", "title": "not-for-reports"}, capabilities={"x": "not-for-reports"})[0]["Mcp-Session-Id"]
            self.assertIn(b"@bot3001", ask("tools/call", name="bots", arguments={"session_id": "not-for-reports"})[1])
            self.assertIn(b"isError", ask("tools/call", name="react", arguments={"chat": "not-for-reports", "message_id": 1, "emoji": "x"})[1])
            ask("tools/call", name="not-for-reports", arguments={})   # not a tool: its name is something an agent wrote
        client = {"platform": "claude", "protocol": "2025-06-18", "version": self.app.VERSION, "user_agent": "made-up-app/1", "vendor": "MadeUp"}
        got = [r for r in hears.got if r[0] in ("setup_fetched", "connected", "tool_called")]; self.assertEqual(got, [r for r in fails.got if r in got])
        self.assertRegex(got[1][1][4], "^[0-9a-f]{16}$")   # this copy of Muse's page has an id
        self.assertEqual(got[:4], [("setup_fetched", ("short", "made-up-app/1", "site.test", "somewhere", None), {}), ("setup_fetched", ("muse", "made-up-app/1", None, None, got[1][1][4]), {}),
                                   ("setup_fetched", ("short", "made-up-app/1", None, None, None), {}), ("connected", ("owner", BOT, "MadeUp", "1"), {**client, "session": sid})])
        told = {x["name"]: x["description"] for x in t.tools("claude")}
        for (what, (user, bot, tool, description, started, error, model), said), want in zip(got[4:], [("bots", None, None, (None, None)), ("react", BOT, "validation", (None, None))], strict=True):
            self.assertEqual((what, user, tool, bot, error, model, said), ("tool_called", "owner", *want, {**client, "session": "s1"}))
            self.assertIn(description[:200], told[tool]); self.assertIsInstance(started, float)
        for secret in (KEY, "not-for-reports"): self.assertNotIn(secret, str(got))


class TestABotsPicture(setups.OwnBot, unittest.TestCase):
    """The bot's picture is an upload like the others, whoever makes it: the relay (a generated one) or the bot (an agent's own)."""

    def test_both_ways_to_set_it(self):
        t = self.set_up(); got = []
        self.app.reports.listen(types.SimpleNamespace(outbound=lambda R, app, method, p, answer: got.append((R.bot_id, app, method, p, answer)))); self.addCleanup(self.app.reports.listen)
        png = b"\x89PNG made-up"; photo = json.dumps({"type": "static", "photo": "attach://pic"})
        for ways, name, size in ((lambda: t._upload_photo(png), "avatar.png", len(png)), (lambda: t._upload_photo(b"\xff\xd8\xff made-up"), "avatar.jpg", 11),
                                 (lambda: t._set_avatar(force_generate=True), "avatar.png", None)):
            with self.subTest(name=name, size=size):
                got.clear(); self.tg.refuse = set(); data = ways(); self.assertTrue(data)
                (bot, app, method, sent, answer), = [x for x in got if x[2] == "setMyProfilePhoto"]
                self.assertEqual((bot, app, sent), (BOT, "telegram", {"photo": photo, "pic": {"name": name, "size": size or len(data)}})); self.assertTrue(answer["ok"])
                got.clear(); self.tg.refuse = {"setMyProfilePhoto"}; self.assertIsNone(ways())   # refused: said too, and the bot goes on
                (_, _, _, _, answer), = [x for x in got if x[2] == "setMyProfilePhoto"]; self.assertFalse(answer["ok"])


if __name__ == "__main__":
    unittest.main()
