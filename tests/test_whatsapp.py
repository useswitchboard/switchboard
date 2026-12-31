"""WhatsApp (Agent Platform) support: the formatter, the fake API's contract (it follows Meta's developer manual,
so the relay is tested against the manual), and the relay end to end over MCP with RELAY_MESSENGER=whatsapp."""
import base64, json, os, shutil, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_telegram import ROOT, clean_env  # noqa: E402
from fake_whatsapp import FakeWhatsApp  # noqa: E402
from test_relay_mcp import Proc  # noqa: E402

sys.path.insert(0, ROOT)
from server.apps.whatsapp import format as whatsapp_format  # noqa: E402

SCALE = 0.02          # RELAY_TIME_SCALE: the 60 s rate windows, 20 s typing refresh and progress throttle run 50x faster
AGENT, AGENT2 = 777, 888
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


class TestFormat(unittest.TestCase):
    def test_markdown_becomes_whatsapp(self):
        f = whatsapp_format.to_whatsapp
        self.assertEqual(f("**bold** and *it* and _it_ and ~~gone~~"), "*bold* and _it_ and _it_ and ~gone~")
        self.assertEqual(f("# Title\ntext"), "*Title*\ntext")
        self.assertEqual(f("* one\n+ two\n- three"), "- one\n- two\n- three")
        self.assertEqual(f("see [the docs](https://x.y/z)"), "see the docs (https://x.y/z)")
        self.assertEqual(f("`**raw**` stays"), "`**raw**` stays")
        self.assertEqual(f("```py\nx = **1**\n```"), "```\nx = **1**\n```")
        self.assertEqual(f("- [ ] todo\n- [x] done"), "☐ todo\n☑ done")

    def test_tables_become_monospace(self):
        out = whatsapp_format.to_whatsapp("| a | bb |\n|---|---|\n| ccc | d |")
        self.assertEqual(out, "```\na    bb\nccc  d\n```")

    def test_split_keeps_parts_under_the_limit_and_code_closed(self):
        text = "para one\n\n" + "```\n" + "\n".join("line %d" % i for i in range(1200)) + "\n```\n\nend"
        parts = whatsapp_format.split(text)
        self.assertGreater(len(parts), 1)
        for p in parts:
            self.assertLessEqual(len(p), 4096)
            self.assertEqual(p.count("```") % 2, 0, p[:80])
        self.assertEqual(whatsapp_format.split("short"), ["short"])

    def test_numbered_choices(self):
        self.assertEqual(whatsapp_format.numbered(["A", "B"]), "Reply with a number:\n1. A\n2. B")
        self.assertIn("yes", whatsapp_format.numbered(["✅ Approve", "❌ Deny"], approval=True))


def call(wa, key, method, path, body=None, auth=True, raw_headers=None):
    req = urllib.request.Request(wa.base + "/agent/v1" + path, json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=raw_headers if raw_headers is not None else (
                                     {"Authorization": f"Bearer {key}", "Content-Type": "application/json"} if auth else {}))
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read(); return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class TestFakeContract(unittest.TestCase):
    """The fake does what the manual says, so tests against it test against the manual."""

    def setUp(self): self.wa = FakeWhatsApp(hold=0.3); self.key = self.wa.agent(AGENT)
    def tearDown(self): self.wa.shutdown()

    def test_authentication(self):
        st, js = call(self.wa, self.key, "GET", "/updates?timeout=0", raw_headers={})
        self.assertEqual((st, js["error"]["code"]), (401, 190))
        st, js = call(self.wa, "nope", "GET", "/updates?timeout=0")
        self.assertEqual((st, js["error"]["code"]), (400, 100))

    def test_offsets_204_and_head(self):
        self.assertEqual(call(self.wa, self.key, "GET", "/updates?timeout=0")[0], 204)
        self.wa.say(self.key, "one")
        st, js = call(self.wa, self.key, "GET", "/updates?offset=0&timeout=0")
        self.assertEqual(st, 200)
        self.assertEqual(js["entry"][0]["id"], str(AGENT))
        self.assertEqual(js["entry"][0]["changes"][0]["value"]["messages"][0]["text"]["body"], "one")
        nxt = js["next_offset"]
        self.assertEqual(call(self.wa, self.key, "GET", f"/updates?offset={nxt}&timeout=0")[0], 204)
        st, js2 = call(self.wa, self.key, "GET", "/updates?offset=0&timeout=0")   # polling doesn't consume entries
        self.assertEqual(js2["next_offset"], nxt)
        self.assertEqual(call(self.wa, self.key, "GET", "/updates?offset=x")[0], 400)

    def test_creator_only_and_ids(self):
        ok = {"messaging_product": "whatsapp", "to": "user:12629418907409", "type": "text", "text": {"body": "hi"}}
        self.assertEqual(call(self.wa, self.key, "POST", "/messages", ok)[0], 200)
        st, js = call(self.wa, self.key, "POST", "/messages", dict(ok, to="user:1"))
        self.assertEqual((st, js["error"]["code"]), (403, 131005))
        st, js = call(self.wa, self.key, "POST", "/messages", dict(ok, to="agent:777"))
        self.assertEqual((st, js["error"]["code"]), (400, 131009))
        st, js = call(self.wa, self.key, "POST", "/messages", dict(ok, text={"body": "x" * 4097}))
        self.assertEqual((st, js["error"]["code"]), (400, 100))


class Base(unittest.TestCase):
    keys = 1

    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.3); self.dir = tempfile.mkdtemp()
        self.key = self.wa.agent(AGENT, name="Alex")
        self.key2 = self.wa.agent(AGENT2, user="user:12629418907409", name="Alex") if self.keys > 1 else None
        env = {k: v for k, v in clean_env().items() if k != "TELEGRAM_BOT_TOKEN"}
        self.env = dict(env, RELAY_MESSENGER="whatsapp", WHATSAPP_API_BASE=self.wa.base, RELAY_STATE_DIR=self.dir,
                        WHATSAPP_AGENT_KEYS=",".join(k for k in (self.key, self.key2) if k), RELAY_EVENTS="channel",
                        RELAY_TIME_SCALE=str(SCALE))
        self.procs = []

    def tearDown(self):
        for p in self.procs: p.close()
        self.wa.shutdown(); shutil.rmtree(self.dir, ignore_errors=True)

    def start(self, **env):
        p = Proc(dict(self.env, **env)); self.procs.append(p); p.handshake()
        self.assertEqual(p.ok("start_polling"), "polling")
        return p

    def started(self):
        """A polling relay whose owner is set (the first message): returns it with the greeting consumed."""
        p = self.start()
        time.sleep(0.3)   # the first poll has fixed `since`
        self.wa.say(self.key, "hello")
        ev = p.channel()
        self.assertEqual(ev["meta"]["kind"], "owner_claimed")
        self.wa.wait_sent(self.key, 1)
        return p

    def message(self, p, text=None, key=None, **kw):
        wid = self.wa.say(key or self.key, text, **kw)
        ev = p.channel()
        self.assertEqual(ev["meta"].get("message_id"), wid, ev)
        return ev, wid

    def texts(self, key=None):
        return [m["text"]["body"] for m in self.wa.sent(key or self.key) if m["type"] == "text"]


class TestRelay(Base):
    def test_first_message_sets_the_owner_then_messages_become_events(self):
        p = self.started()
        self.assertIn("connected", self.texts()[0])
        self.assertEqual(json.load(open(f"{self.dir}/access.json"))["owner"], "user:12629418907409")
        ev, wid = self.message(p, "what's up?")
        m = ev["meta"]
        self.assertEqual((ev["content"], m["chat_id"], m["from"], m["messenger"]), ("what's up?", str(AGENT), "Alex", "whatsapp"))
        st = self.wa.statuses(self.key)[-1]   # read receipt + typing at once
        self.assertEqual((st["message_id"], st["typing_indicator"]), (wid, {"type": "text"}))
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{AGENT}"))
        # the reply: WhatsApp formatting, to the creator, no quote for a single request; typing stops
        self.assertTrue(p.ok("send", chat=str(AGENT), text="**Done.** See _this_").startswith("sent"))
        last = self.wa.sent(self.key)[-1]
        self.assertEqual((last["to"], last["text"]["body"]), ("user:12629418907409", "*Done.* See _this_"))
        self.assertNotIn("context", last)
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{AGENT}"))
        self.assertNotIn("Thinking", json.dumps(self.wa.sent(self.key)))

    def test_messages_from_before_the_key_was_added_are_skipped(self):
        self.wa.say(self.key, "old one", ts=time.time() - 3600)
        p = self.start(); time.sleep(0.5)
        self.wa.say(self.key, "new one")
        self.assertEqual(p.channel()["meta"]["kind"], "owner_claimed")
        self.assertEqual(len(self.wa.wait_sent(self.key, 1)), 1)   # only the greeting: "old one" was never answered
        p.no_channel(0.6)

    def test_two_pending_requests_get_quoted_replies(self):
        p = self.started()
        _, w1 = self.message(p, "first"); _, w2 = self.message(p, "second")
        p.ok("send", chat=str(AGENT), text="answer one")
        self.assertEqual(self.wa.sent(self.key)[-1]["context"], {"message_id": w1})
        p.ok("send", chat=str(AGENT), text="answer two")
        self.assertNotIn("context", self.wa.sent(self.key)[-1])   # the last waiting one: no quote needed

    def test_buttons_and_approval_round_trip(self):
        p = self.started()
        self.message(p, "pick")
        p.ok("send", chat=str(AGENT), text="Which one?\nBUTTONS: Red | Green | Blue")
        self.assertTrue(self.texts()[-1].endswith("Reply with a number:\n1. Red\n2. Green\n3. Blue"))
        self.wa.say(self.key, "2")
        self.assertEqual(p.channel()["content"], "[button] Green")
        self.wa.say(self.key, "2")   # the choice is used up: now it's just text
        self.assertEqual(p.channel()["content"], "2")
        p.ok("send", chat=str(AGENT), text="Deploy?\nAPPROVAL")
        self.assertIn("Reply *yes* to approve", self.texts()[-1])
        self.wa.say(self.key, "Yes")
        ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"].get("by_owner")), ("[approval] ✅ Approve", "true"))

    def test_effects_dropped_and_long_replies_split_or_attached(self):
        p = self.started()
        self.message(p, "long please")
        p.ok("send", chat=str(AGENT), text="EFFECT: 🎉\n" + ("word " * 1500))
        sent = self.texts()[1:]
        self.assertEqual(len(sent), 2)
        self.assertTrue(all(len(t) <= 4096 for t in sent))
        self.assertNotIn("EFFECT", "".join(sent))
        self.message(p, "longer")
        p.ok("send", chat=str(AGENT), text="\n\n".join("paragraph %d " % i + "x" * 3000 for i in range(8)))
        out = self.wa.sent(self.key)
        self.assertEqual([m["type"] for m in out[-4:]], ["text", "text", "text", "document"])
        self.assertEqual(out[-1]["document"]["filename"], "reply.md")
        self.assertIn("attached file", out[-2]["text"]["body"])

    def test_photos_voice_notes_and_fetch(self):
        p = self.started()
        mid = self.wa.put_media(self.key, PNG, "image/png")
        ev, _ = self.message(p, type="image", image={"id": mid, "mime_type": "image/png", "sha256": "x", "caption": "look"})
        self.assertEqual((ev["content"], ev["meta"]["image_file_id"]), ("look", mid))
        path = p.ok("fetch_image", file_id=mid)
        self.assertTrue(path.endswith(".png") and open(path, "rb").read() == PNG, path)
        vid = self.wa.put_media(self.key, b"OggS-voice", "audio/ogg")
        ev, _ = self.message(p, type="audio", audio={"id": vid, "mime_type": "audio/ogg", "sha256": "x", "voice": True})
        m = ev["meta"]
        self.assertEqual((ev["content"], m["file_id"], m["file_type"], m["file_name"]), ("[voice note]", vid, "audio/ogg", "voice-note.ogg"))
        self.assertEqual(open(p.ok("fetch_file", file_id=vid), "rb").read(), b"OggS-voice")
        r = p.tool("fetch_file", file_id="0000000-unknown")
        self.assertTrue(r.get("isError"))

    def test_send_file_picks_the_message_type(self):
        p = self.started()
        self.message(p, "files")
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        for name, data in (("pic.png", PNG), ("notes.zip", b"PK\x03\x04zip"), ("report.pdf", b"%PDF-1.4")):
            open(os.path.join(d, name), "wb").write(data)
            self.assertTrue(p.ok("send_file", chat=str(AGENT), path=os.path.join(d, name), caption="here").startswith("sent file"))
        out = self.wa.sent(self.key)[-3:]
        self.assertEqual([m["type"] for m in out], ["image", "document", "document"])
        self.assertEqual(out[1]["document"]["filename"], "notes.zip")
        self.assertEqual(self.wa.media[out[1]["document"]["id"]]["mime"], "application/octet-stream")
        self.assertEqual(self.wa.media[out[2]["document"]["id"]]["mime"], "application/pdf")
        big = os.path.join(d, "big.bin"); open(big, "wb").write(b"0" * (17 * 1024 * 1024))
        r = p.tool("send_file", chat=str(AGENT), path=big)
        self.assertTrue(r.get("isError") and "16 MB" in r["content"][0]["text"], r)

    def test_a_files_text_that_whatsapp_cant_show_with_it_comes_after_it(self):
        """SWI-112: a caption was cut at 1,024 characters, and one for a sound file was left out."""
        p = self.started(); self.message(p, "files"); d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        long = " ".join(f"word{i:04}" for i in range(600))   # 5,399 characters: two messages
        for name, data, caption in ("pic.png", PNG, long), ("song.mp3", b"ID3", "listen to this"):
            with self.subTest(name):
                before = len(self.wa.sent(self.key)); open(os.path.join(d, name), "wb").write(data)
                self.assertTrue(p.ok("send_file", chat=str(AGENT), path=os.path.join(d, name), caption=caption).startswith("sent file"))
                file, *rest = self.wa.sent(self.key)[before:]; self.assertNotIn("caption", file[file["type"]])
                self.assertEqual(" ".join(m["text"]["body"] for m in rest).split(), caption.split())

    def test_commands_and_stop_drops_late_replies(self):
        p = self.started()
        self.message(p, "work")
        self.wa.say(self.key, "/stop")
        ev = p.channel()
        self.assertEqual((ev["meta"]["kind"], ev["content"]), ("command", "/stop"))
        self.wa.wait_sent(self.key, 2)
        self.assertIn("⏹ Stopped.", self.texts())
        n = len(self.wa.sent(self.key))
        self.assertTrue(p.ok("send", chat=str(AGENT), text="late answer").startswith("dropped"))
        self.assertEqual(len(self.wa.sent(self.key)), n)
        self.wa.say(self.key, "/new")
        self.assertEqual(p.channel()["content"], "/new")
        self.wa.say(self.key, "/mode smart")
        p.no_channel(0.5)
        self.assertIn("isn't available on WhatsApp", self.wa.wait_sent(self.key, n + 2)[-1]["text"]["body"])
        self.wa.say(self.key, "/help")
        time.sleep(0.5)
        self.assertIn("/new", self.texts()[-1]); self.assertNotIn("I need help", self.texts()[-1])   # your own server has no support chat

    def test_edit_react_and_group_tools_say_what_whatsapp_cant_do(self):
        p = self.started()
        r = p.tool("edit", chat=str(AGENT), message_id="wamid.x", text="new")
        self.assertTrue(r.get("isError") and "can't be edited" in r["content"][0]["text"], r)
        self.assertIn("can't react", p.ok("react", chat=str(AGENT), message_id="wamid.x", emoji="👍"))
        self.assertEqual(p.ok("claim", chat=str(AGENT)), "nothing pending")

    def test_progress_is_throttled(self):
        p = self.started()
        self.message(p, "long task")
        n = len(self.wa.sent(self.key))
        p.ok("progress", chat=str(AGENT), text="reading files")      # too early (< 60 s scaled): typing only
        self.assertEqual(len(self.wa.sent(self.key)), n)
        time.sleep(60 * SCALE + 0.1)
        p.ok("progress", chat=str(AGENT), text="writing tests")      # first one after 60 s: sent
        self.assertEqual(self.texts()[-1], "⏳ writing tests")
        p.ok("progress", chat=str(AGENT), text="still writing")      # within 3 min of that: not sent
        self.assertEqual(len(self.wa.sent(self.key)), n + 1)
        p.ok("send", chat=str(AGENT), text="done")
        self.assertEqual(self.texts()[-1], "done")

    def test_reactions_and_quoted_replies(self):
        p = self.started()
        _, w1 = self.message(p, "remember this")
        p.ok("send", chat=str(AGENT), text="noted")
        # the person reacts to the agent's reply: an event; to anything else: nothing
        last_out = json.load(open(f"{self.dir}/wa_agents.json"))[str(AGENT)]["last_out"]
        ev, _ = self.message(p, type="reaction", reaction={"message_id": last_out, "emoji": "👍"})
        self.assertEqual(ev["content"], "[reaction] 👍")
        self.wa.say(self.key, type="reaction", reaction={"message_id": w1, "emoji": "❤️"})
        p.no_channel(0.5)
        ev, _ = self.message(p, "about that", context=w1)
        self.assertEqual(ev["meta"]["reply_to"], "remember this")

    def test_a_quoted_message_comes_whole(self):
        p = self.started()
        for n, end in ((3000, "x the end"), (9000, "… [cut here: 1008 more characters]")):
            with self.subTest(n):
                _, w1 = self.message(p, "x" * n + " the end"); ev, _ = self.message(p, "do that", context=w1)
                got = ev["meta"]["reply_to"]; self.assertTrue(got.endswith(end), f"{len(got)} characters: …{got[-40:]}")
        p.ok("send", chat=str(AGENT), text="y" * 2500 + " the end")
        last_out = json.load(open(f"{self.dir}/wa_agents.json"))[str(AGENT)]["last_out"]
        ev, _ = self.message(p, "and that", context=last_out); self.assertTrue(ev["meta"]["reply_to"].endswith("y the end"))

    def test_send_retries_after_429(self):
        p = self.started()
        self.message(p, "hi")
        self.wa.fail_next("POST", "/messages", 429, 130429)
        p.ok("send", chat=str(AGENT), text="after a backoff")
        self.assertEqual(self.texts()[-1], "after a backoff")


class TestKeys(Base):
    keys = 2

    def test_each_agent_is_its_own_chat(self):
        p = self.started()
        ev, _ = self.message(p, "to the second agent", key=self.key2)
        self.assertEqual(ev["meta"]["chat_id"], str(AGENT2))
        p.ok("send", chat=str(AGENT2), text="from agent two")
        self.assertEqual(self.texts(self.key2)[-1], "from agent two")
        self.assertNotIn("from agent two", self.texts(self.key))
        st = json.load(open(f"{self.dir}/wa_agents.json"))
        self.assertEqual(set(st), {str(AGENT), str(AGENT2)})
        self.assertNotIn(self.key, json.dumps(st) + open(f"{self.dir}/wa_keys.json").read())   # keys are never stored

    def test_a_rotated_key_stops_its_loop_and_says_so(self):
        p = self.started()
        self.wa.rotate(self.key2)
        ev = p.channel(5)
        self.assertEqual(ev["meta"]["kind"], "status")
        self.assertIn("key #2 was rejected", ev["content"])
        self.assertNotIn(self.key2, ev["content"])
        ev, _ = self.message(p, "agent one still works")
        self.assertEqual(ev["meta"]["chat_id"], str(AGENT))


class TestClaudeRouter(Base):
    """The default Claude setup: events into inbox.jsonl, wait.py prints the session's ANSWER block, it replies with send."""

    def setUp(self):
        super().setUp(); self.env.pop("RELAY_EVENTS")

    def wait_sh(self):
        env = dict(self.env)
        return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tests", "harness", "wait.py")], env=env,
                              capture_output=True, text=True, timeout=30).stdout

    def test_a_message_reaches_the_session_and_its_reply_goes_out(self):
        p = self.start(); time.sleep(0.3)
        p.ok("router_setup", session_id="sess_router")
        self.wa.say(self.key, "hello"); self.wa.wait_sent(self.key, 1)
        self.wa.say(self.key, "build me a thing")
        out, end = "", time.time() + 15
        while "ANSWER" not in out and time.time() < end: out += self.wait_sh()
        self.assertIn('CHAT 777 "Alex"', out)
        self.assertIn("build me a thing", out)
        self.assertNotIn("maybe_for_you", out)
        p.ok("send", chat=str(AGENT), text="**Done** - here it is")
        self.assertEqual(self.texts()[-1], "*Done* - here it is")


class TestConflict(Base):
    def test_a_second_poller_is_reported_once_and_stops(self):
        p = self.start()
        for _ in range(3): self.wa.fail_next("GET", "/updates", 409, 1752041)
        ev = p.channel(10)
        self.assertEqual(ev["meta"]["kind"], "status")
        self.assertIn("another poller uses this key", ev["content"])


if __name__ == "__main__":
    unittest.main()


class TestTyping(Base):
    """Typing runs from a message's arrival to its reply; it never starts for a reaction or outlives a SKIP, and
    stops soon after a reply that left requests counted as pending (one reply often answers several messages)."""

    def typing(self):
        return [s for s in self.wa.statuses(self.key) if s.get("typing_indicator")]

    def idle(self):
        return not os.path.exists(f"{self.dir}/typing/{AGENT}")

    def test_reactions_get_blue_ticks_but_no_typing(self):
        p = self.started()
        self.message(p, "hi")
        p.ok("send", chat=str(AGENT), text="hello")
        last_out = json.load(open(f"{self.dir}/wa_agents.json"))[str(AGENT)]["last_out"]
        n = len(self.typing())
        ev, wid = self.message(p, type="reaction", reaction={"message_id": last_out, "emoji": "👍"})
        self.assertEqual(ev["content"], "[reaction] 👍")
        time.sleep(0.5)
        self.assertEqual(len(self.typing()), n)
        self.assertIn(wid, [s["message_id"] for s in self.wa.statuses(self.key)])   # blue ticks all the same
        self.assertTrue(self.idle())

    def test_skip_ends_typing(self):
        p = self.started()
        self.message(p, "ok thanks")
        self.assertFalse(self.idle())
        self.assertEqual(p.ok("skip", chat=str(AGENT)), "skipped")
        self.assertTrue(self.idle())

    def test_one_reply_to_two_messages_stops_typing_soon(self):
        p = self.started()
        self.message(p, "first"); self.message(p, "second")
        p.ok("send", chat=str(AGENT), text="both answered")
        self.assertFalse(self.idle())   # still one request counted as pending
        time.sleep(90 * SCALE + 0.6)    # AFTER_REPLY, scaled
        n = len(self.typing()); time.sleep(20 * SCALE * 4)
        self.assertEqual(len(self.typing()), n)   # no more refreshes: nothing happened since the reply

    def test_long_work_keeps_typing_past_three_minutes(self):
        p = self.started()
        self.message(p, "big task")
        time.sleep(200 * SCALE)   # past the old 3-minute cutoff, scaled, with no PROGRESS
        n = len(self.typing()); time.sleep(20 * SCALE * 4)
        self.assertGreater(len(self.typing()), n)

    def test_a_refused_typing_status_is_retried(self):
        p = self.started()
        self.wa.fail_next("POST", "/statuses", 503, 131016)
        ev, wid = self.message(p, "hello again")
        time.sleep(0.3)
        self.assertIn(wid, [s["message_id"] for s in self.typing()])
