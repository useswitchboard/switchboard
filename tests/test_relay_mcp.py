"""Tests for the relay's MCP server (server/connector/tools.py) against a fake Telegram API. Never touches the real bot.

Run (always without a real token): env -u TELEGRAM_BOT_TOKEN python3 -m unittest discover -s tests -v
"""
import asyncio, base64, importlib, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

from fake_telegram import FAKE_TOKEN, ROOT, TIME_SCALE, FakeTelegram, clean_env, reply_text

SERVER = os.path.join(ROOT, "tests", "harness", "mcp_server.py")
OWNER, STRANGER, GROUP, MEMBER = 111, 222, -1009, 333
G = {"id": GROUP, "type": "supergroup", "title": "Team"}
ANN = {"id": OWNER, "first_name": "Ann", "username": "ann"}
EVE = {"id": MEMBER, "first_name": "Eve", "last_name": "Smith", "username": "eve"}
OBOT = {"id": 5, "first_name": "Other", "username": "OtherBot", "is_bot": True}


class Proc:
    """Raw newline-delimited JSON-RPC client over the server's stdio."""

    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, "-I", SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env, text=True)
        self.msgs = []; self.cv = threading.Condition(); self.err = []; self.raw = []
        self.state_dir = env.get("RELAY_STATE_DIR", "")
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.err.extend(self.p.stderr), daemon=True).start()
        self.n = 0

    def _read(self):
        for line in self.p.stdout:
            self.raw.append(line)
            with self.cv: self.msgs.append(json.loads(line)); self.cv.notify_all()

    def send(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n"); self.p.stdin.flush()

    def wait(self, pred, timeout=10):
        end = time.time() + timeout
        with self.cv:
            while True:
                for m in self.msgs:
                    if pred(m): self.msgs.remove(m); return m
                if time.time() > end: raise AssertionError(f"timeout; have {self.msgs}; stderr: {''.join(self.err)[-2000:]}")
                self.cv.wait(end - time.time())

    def request(self, method, params=None):
        self.n += 1; i = self.n
        self.send({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}})
        return self.wait(lambda m: m.get("id") == i, 20)

    def tool(self, name, **args):
        return self.request("tools/call", {"name": name, "arguments": args})["result"]

    def ok(self, name, **args):
        r = self.tool(name, **args)
        assert not r.get("isError"), r
        return r["content"][0]["text"]

    def handshake(self):
        r = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return r

    def channel(self, timeout=10):
        return self.wait(lambda m: m.get("method") == "notifications/claude/channel", timeout)["params"]

    def no_channel(self, timeout=1.5):
        """No channel event comes from the updates pushed so far. The relay saves its offset only after it has handled
        an update (and written its event), so once the offset passes the last pushed update, a short grace for the
        output pipe is enough; without that signal, wait the whole timeout."""
        tg, off_f, end = getattr(self, "tg", None), os.path.join(self.state_dir, "offset"), time.time() + timeout
        if tg and tg.last_pushed:
            while time.time() < end:
                try:
                    if int(open(off_f).read() or 0) > tg.last_pushed: timeout = 0.2; break
                except (OSError, ValueError): pass
                time.sleep(0.02)
            else: timeout = 0.05
        try: ev = self.channel(timeout)
        except AssertionError: return
        raise AssertionError(f"unexpected channel event {ev}")

    def close(self):
        try: self.p.stdin.close()
        except Exception: pass
        try: self.p.wait(5)
        except Exception: self.p.kill()


def dm(uid, text, mid=1, frm=None, **kw):
    frm = frm or {"id": uid, "first_name": "Ann", "username": "ann"}
    return {"message": dict({"message_id": mid, "chat": {"id": uid, "type": "private"}, "from": frm, "text": text}, **kw)}


def field(body, name):
    """A multipart form field's value (sendDocument's caption, parse_mode …), or None."""
    mo = re.search(rb'name="' + name.encode() + rb'"\r\n\r\n(.*?)\r\n--', body, re.S)
    return mo.group(1).decode() if mo else None


def gm(uid, frm, text, chat=G, **kw):
    return {"update_id": uid, "message": dict({"message_id": uid, "chat": chat, "from": frm, "text": text}, **kw)}


def tap(uid, frm, data, chat, mid=50, text="Pick one", **kw):
    return {"update_id": uid, "callback_query": {"id": f"cb{uid}", "from": frm, "data": data,
            "message": dict({"message_id": mid, "chat": chat, "text": text}, **kw)}}


class Base(unittest.TestCase):
    access = {"dmPolicy": "allowlist", "allowFrom": [str(OWNER)], "owner": str(OWNER), "pending": {}, "identity_set": True}

    def setUp(self):
        self.tg = FakeTelegram(); self.dir = tempfile.mkdtemp()
        if self.access is not None:
            json.dump(self.access, open(f"{self.dir}/access.json", "w"))
        self.env = clean_env(TELEGRAM_API_BASE=self.tg.base, TELEGRAM_BOT_USERNAME="testbot", RELAY_STATE_DIR=self.dir,
                             RELAY_BOT_MAX="2", RELAY_BOT_MIN_INTERVAL="0", RELAY_EVENTS="channel")
        self.procs = []

    def tearDown(self):
        for p in self.procs: p.close()
        self.tg.shutdown(); shutil.rmtree(self.dir, ignore_errors=True)

    def start(self, poll=True, expect="polling", **env):
        """A server after the MCP handshake; with poll, also after start_polling, as the router does at setup.
        expect: start_polling's answer (None: don't check it; the test does). It's kept as p.polling."""
        p = Proc(dict(self.env, **env)); self.procs.append(p); p.handshake(); p.tg = self.tg
        if poll:
            r = p.tool("start_polling"); p.polling = r["content"][0]["text"]
            if expect: assert not r.get("isError") and p.polling == expect, r
        return p

    def acc(self): return json.load(open(f"{self.dir}/access.json"))

    def sent(self):
        """Texts of everything sent as a message (rich or classic), in order."""
        out = []
        for m, p in self.tg.calls:
            if m == "sendRichMessage": out.append(json.loads(p["rich_message"])["markdown"])
            elif m == "sendMessage": out.append(p["text"])
        return out


# ---------------------------------------------------------------- protocol & outbound

class TestProtocolAndTools(Base):
    def test_handshake_and_tools(self):
        p = Proc(self.env); self.procs.append(p); r = p.handshake()["result"]
        self.assertEqual(r["capabilities"]["experimental"], {"claude/channel": {}})
        self.assertIn("tools", r["capabilities"]); self.assertEqual(r["protocolVersion"], "2025-06-18")
        tools = p.request("tools/list")["result"]["tools"]; names = {t["name"] for t in tools}
        self.assertEqual(names, {"send", "edit", "react", "send_file", "progress", "skip", "claim", "start_polling", "set_group_photo", "set_group_description", "fetch_image", "fetch_file",
                                 "router_setup"})
        for t in tools:   # every tool has a title and says whether it only reads or can overwrite (Claude's directory requires it)
            a = t["annotations"]; self.assertEqual(t["title"], a["title"]); self.assertIn("readOnlyHint", a)
            self.assertTrue(all(h in a for h in ("readOnlyHint", "destructiveHint", "openWorldHint")), t["name"])
        world = {t["name"]: t["annotations"]["openWorldHint"] for t in tools}   # posts into a chat others are in, or stays in the bot
        self.assertTrue(world["send"] and world["edit"] and world["react"] and world["set_group_description"])
        self.assertFalse(world["fetch_file"] or world["fetch_image"] or world["skip"] or world["router_setup"])
        self.assertTrue(next(t for t in tools if t["name"] == "fetch_file")["annotations"]["readOnlyHint"])
        self.assertTrue(next(t for t in tools if t["name"] == "edit")["annotations"]["destructiveHint"])
        self.assertEqual(p.request("ping")["result"], {})

    def test_outbound_only_never_polls(self):
        p = self.start(poll=False); time.sleep(1)
        self.assertEqual(self.tg.find("getUpdates"), [])
        self.assertIn("sent 1", p.ok("send", chat=OWNER, text="hi"))

    def test_send_rich_markdown_buttons_thread_reply(self):
        p = self.start(poll=False)
        res = p.ok("send", chat=f"{GROUP}:77", text="**hi** | a table", buttons=["Yes", "No"], reply_to_message_id=5)
        rm = self.tg.find("sendRichMessage"); self.assertEqual(len(rm), 1); c = rm[0]
        self.assertEqual(json.loads(c["rich_message"]), {"markdown": "**hi** | a table"})
        self.assertEqual((c["chat_id"], c["message_thread_id"]), (str(GROUP), "77"))
        self.assertEqual(json.loads(c["reply_parameters"])["message_id"], 5)
        self.assertEqual([r[0]["callback_data"] for r in json.loads(c["reply_markup"])["inline_keyboard"]], ["Yes", "No"])
        self.assertEqual(self.tg.find("sendMessage"), [])
        self.assertIn("message_id=1001", res)

    def test_a_reply_with_no_markdown_goes_plain(self):
        # a rich message is drawn as a block with its time under the text; with nothing to render, send it plain
        p = self.start(poll=False)
        p.ok("send", chat=f"{GROUP}:77", text="I don't have that code.\nCan you send it again?", reply_to_message_id=5)
        self.assertEqual(self.tg.find("sendRichMessage"), [])
        c = self.tg.find("sendMessage")[0]
        self.assertNotIn("parse_mode", c); self.assertEqual(c["text"], "I don't have that code.\nCan you send it again?")
        self.assertEqual((c["message_thread_id"], json.loads(c["reply_parameters"])["message_id"]), ("77", 5))
        for md in ("**bold**", "a_b", "- one\n- two", "1. one", "> quoted", "see [x](https://x.io)", "a & b", "# Title", "`code`"):
            p.ok("send", chat=OWNER, text=md)
        self.assertEqual(len(self.tg.find("sendRichMessage")), 9)

    def test_rich_markdown_keeps_single_newlines(self):
        p = self.start(poll=False)
        p.ok("send", chat=GROUP, text="**Poem**\nline one\nline two\n\n```\na\nb\n```\nBUTTONS: Yes | No")
        self.assertEqual(json.loads(self.tg.find("sendRichMessage")[0]["rich_message"])["markdown"],
                         "**Poem**  \nline one  \nline two\n\n```\na\nb\n```")
        self.tg.rich = False   # the classic fallback keeps newlines as they are, so it gets the text unchanged
        p.ok("send", chat=GROUP, text="line one\nline two")
        self.assertEqual(self.tg.find("sendMessage")[-1]["text"], "line one\nline two")

    def test_rich_fallback_converts_markdown(self):
        self.tg.rich = False; p = self.start(poll=False)
        p.ok("send", chat=GROUP, text="**Title**\n\n- one\n- see [PR](https://x.io/1) & `a<b`")
        self.assertEqual(self.tg.find("sendMessage")[-1]["text"],
                         '<b>Title</b>\n\n• one\n• see <a href="https://x.io/1">PR</a> &amp; <code>a&lt;b</code>')

    def test_rich_fallback_html_chunked_then_plain(self):
        self.tg.rich = False; p = self.start(poll=False)
        text = "**Long**\n\n" + ("word " * 1900).strip()  # ~9.5k chars, with Markdown so it goes rich first
        p.ok("send", chat=f"{GROUP}:77", text=text, buttons=["Yes", "No"], reply_to_message_id=5)
        self.assertEqual(len(self.tg.find("sendRichMessage")), 1)
        sm = self.tg.find("sendMessage"); self.assertGreater(len(sm), 2)
        self.assertTrue(all(len(c["text"]) <= 4096 and c["parse_mode"] == "HTML" and c["message_thread_id"] == "77" for c in sm))
        self.assertIn("reply_parameters", sm[0]); self.assertNotIn("reply_parameters", sm[1])
        self.assertNotIn("reply_markup", sm[0]); self.assertIn("reply_markup", sm[-1])
        self.assertEqual(" ".join(c["text"] for c in sm).split(), text.replace("**Long**", "<b>Long</b>").split())
        # bad HTML -> plain text, BUTTONS: line still parsed
        self.tg.calls.clear()
        p.ok("send", chat=OWNER, text="pick <b>one\nBUTTONS: A | B")   # unclosed tag
        sm = self.tg.find("sendMessage"); self.assertEqual(len(sm), 2)
        self.assertNotIn("parse_mode", sm[1]); self.assertEqual(sm[1]["text"], "pick <b>one")
        self.assertEqual(len(json.loads(sm[1]["reply_markup"])["inline_keyboard"]), 2)

    def test_parse_mode_none_and_html(self):
        p = self.start(poll=False)
        p.ok("send", chat=OWNER, text="<b>x</b>", parse_mode="none")
        p.ok("send", chat=OWNER, text="<b>y</b>", parse_mode="HTML")
        self.assertEqual(self.tg.find("sendRichMessage"), [])
        sm = self.tg.find("sendMessage")
        self.assertNotIn("parse_mode", sm[0]); self.assertEqual(sm[1]["parse_mode"], "HTML")

    def test_edit_react_send_file(self):
        p = self.start(poll=False)
        self.assertEqual(p.ok("edit", chat=OWNER, message_id=5, text="new", buttons=["X"]), "edited")
        e = self.tg.find("editMessageText")[0]
        self.assertEqual((e["message_id"], e["text"], e["parse_mode"]), ("5", "new", "HTML"))
        self.assertEqual(json.loads(e["reply_markup"])["inline_keyboard"][0][0]["callback_data"], "X")
        p.ok("react", chat=OWNER, message_id=5, emoji="👍")
        self.assertEqual(json.loads(self.tg.find("setMessageReaction")[0]["reaction"])[0]["emoji"], "👍")
        img = os.path.join(tempfile.gettempdir(), f"relay_mcp_test_pic_{os.getpid()}.png"); open(img, "wb").write(b"\x89PNGfake")
        try:
            p.ok("send_file", chat=f"{GROUP}:9", path=img, caption="cap")
            body = self.tg.find("sendPhoto")[0]["_multipart"]
            self.assertIn(f'name="photo"; filename="{os.path.basename(img)}"'.encode(), body); self.assertIn(b"cap", body)
            self.assertIn(b'name="message_thread_id"\r\n\r\n9', body)
        finally: os.remove(img)
        r = p.tool("send_file", chat=OWNER, path=f"{self.dir}/access.json")
        self.assertTrue(r["isError"]); self.assertIn("refusing", r["content"][0]["text"])

    def test_progress_edits_in_place_and_send_clears(self):
        p = self.start(poll=False)
        p.ok("progress", chat=OWNER, text="🔍 searching")
        p.ok("progress", chat=OWNER, text="✍️ writing")
        s = self.tg.find("sendMessage"); self.assertEqual(len(s), 1)
        self.assertEqual((s[0]["text"], s[0]["disable_notification"]), ("⏳ 🔍 searching", "true"))
        self.assertEqual(self.tg.find("editMessageText")[0]["text"], "⏳ ✍️ writing")
        p.ok("send", chat=OWNER, text="done")
        self.assertEqual(self.tg.find("deleteMessage")[0]["message_id"], "1001")
        self.assertFalse(os.path.exists(f"{self.dir}/progress/{OWNER}"))

    def test_a_chat_that_isnt_a_chat_id_is_refused(self):
        # the chat names files in the state dir: "../access.json" used to delete it, so the next DM claimed the bot
        p = self.start(poll=False)
        os.makedirs(f"{self.dir}/progress", exist_ok=True); os.makedirs(f"{self.dir}/stopped", exist_ok=True)
        for tool, args in (("send", {"text": "hi"}), ("progress", {"text": "x"}), ("claim", {}), ("react", {"message_id": 1, "emoji": "👍"}),
                           ("edit", {"message_id": 1, "text": "x"}), ("set_group_description", {"text": "x"})):
            for chat in ("../access.json", "../../other-bot/access.json", f"{OWNER}/../../x", "", "abc"):
                r = p.tool(tool, chat=chat, **args)
                self.assertTrue(r.get("isError"), (tool, chat, r)); self.assertIn("not a valid chat", r["content"][0]["text"])
        r = p.tool("send", chat=OWNER, text="hi", thread_id="../x"); self.assertTrue(r.get("isError"))
        self.assertTrue(os.path.exists(f"{self.dir}/access.json"))
        self.assertEqual(self.tg.find("sendMessage"), [])
        p.ok("send", chat=OWNER, text="hi"); p.ok("send", chat=f"{GROUP}:9", text="hi")   # real chats still work

    def test_file_blocks_and_effect(self):
        p = self.start(poll=False)
        p.ok("send", chat=OWNER, text="here you go\nEFFECT: 🎉\nFILE: report.csv\n<<<\na,b\n1,2\n>>>")
        self.assertEqual(self.tg.find("reply"), [])   # one file and a short text: one message, the file with a caption
        body = self.tg.find("sendDocument")[0]["_multipart"]
        self.assertIn(b'filename="report.csv"', body); self.assertIn(b"a,b\n1,2", body)
        self.assertEqual((field(body, "caption"), field(body, "message_effect_id")), ("here you go", "5046509860389126442"))
        p.ok("send", chat=GROUP, text="no effects in groups\nEFFECT: 🎉")
        self.assertNotIn("message_effect_id", self.tg.find("reply")[0])

    def test_file_with_a_short_text_is_one_message(self):
        # the caption carries the @mention (and the quote), so another bot in the group gets the file itself
        self.tg.push(gm(1, OBOT, "@testbot send me the guide"))
        p = self.start(); p.channel()
        p.ok("send", chat=GROUP, text="**Guide** for @OtherBot\nFILE: GUIDE.md\n<<<\n# Steps\n>>>")
        self.assertEqual(self.tg.find("reply"), [])
        body = self.tg.find("sendDocument")[0]["_multipart"]
        self.assertEqual(field(body, "caption"), "<b>Guide</b> for @OtherBot")
        self.assertEqual((field(body, "parse_mode"), json.loads(field(body, "reply_parameters"))["message_id"]), ("HTML", 1))

    def test_long_text_or_several_files_send_the_files_first(self):
        p = self.start(poll=False)
        long = "@OtherBot " + "word " * 300   # over the 1024-character caption limit
        p.ok("send", chat=GROUP, text=long + "\nFILE: a.md\n<<<\na\n>>>")
        p.ok("send", chat=GROUP, text="two files for @OtherBot\nFILE: a.md\n<<<\na\n>>>\nFILE: b.md\n<<<\nb\n>>>")
        self.assertEqual([m for m in self.tg.methods() if m in ("sendDocument", "sendMessage", "sendRichMessage")],
                         ["sendDocument", "sendMessage", "sendDocument", "sendDocument", "sendMessage"])
        self.assertNotIn(b'name="caption"', self.tg.find("sendDocument")[1]["_multipart"])

    def test_approval_buttons_are_owner_only(self):
        p = self.start(poll=False)
        p.ok("send", chat=GROUP, text="Deploy?", approval=True)
        p.ok("send", chat=GROUP, text="Ship?\nAPPROVAL\nBUTTONS: Go | Wait")
        a, b = [json.loads(c["reply_markup"])["inline_keyboard"] for c in self.tg.find("reply")]
        self.assertEqual([(r[0]["text"], r[0]["callback_data"]) for r in a], [("✅ Approve", "!✅ Approve"), ("❌ Deny", "!❌ Deny")])
        self.assertEqual([r[0]["callback_data"] for r in b], ["!Go", "!Wait"])

    def test_no_token_reports_error_without_calls(self):
        self.env["TELEGRAM_BOT_TOKEN"] = ""
        p = self.start(expect=None); self.assertIn("TELEGRAM_BOT_TOKEN is not set", p.polling)
        r = p.tool("send", chat=OWNER, text="x"); self.assertTrue(r["isError"]); self.assertIn("not set", r["content"][0]["text"])
        time.sleep(0.5); self.assertEqual(self.tg.calls, [])

    def test_token_never_on_stdout_or_stderr(self):
        self.env["TELEGRAM_API_BASE"] = "http://127.0.0.1:1"  # connection refused
        p = self.start(poll=False)
        r = p.tool("send", chat=OWNER, text="x")   # Telegram unreachable: the reply waits in the outbox
        self.assertFalse(r.get("isError")); self.assertIn("queued", r["content"][0]["text"])
        time.sleep(0.5)   # the outbox tries again, and the outage is logged
        p.close(); blob = "".join(p.raw) + "".join(p.err)
        self.assertIn("Telegram unreachable", blob)
        self.assertNotIn(FAKE_TOKEN, blob); self.assertNotIn("FAKE-test-token", blob)

    def test_stdout_is_protocol_only(self):
        p = self.start(poll=True)
        self.tg.push(gm(1, EVE, "no mention here"))  # relay logs a "skip group msg" line: must go to stderr
        self.tg.wait_for("getUpdates", 2); time.sleep(0.5)
        p.ok("send", chat=OWNER, text="x")
        for line in p.raw: self.assertEqual(json.loads(line)["jsonrpc"], "2.0")
        self.assertIn("skip group msg", "".join(p.err))


# ---------------------------------------------------------------- inbound (relay.handle via the MCP sink)

class TestInbound(Base):
    def test_dm_with_image_reply_and_offset(self):
        self.tg.push({"update_id": 10, **dm(OWNER, None, mid=7, caption="look", photo=[
            {"file_id": "big", "file_size": 90000}, {"file_id": "small", "file_size": 30000}],
            reply_to_message={"message_id": 6, "text": "earlier", "from": {"id": 999, "is_bot": True}})})
        p = self.start(); ev = p.channel()
        self.assertEqual(ev["content"], "look")
        m = ev["meta"]
        self.assertEqual((m["kind"], m["chat_id"], m["message_id"], m["from"], m["reply_to"], m["user_id"]),
                         ("message", str(OWNER), "7", "Ann @ann", "earlier", str(OWNER)))
        self.assertTrue(all(isinstance(v, str) for v in m.values()))
        self.assertTrue(os.path.exists(m["image"]))
        self.assertEqual(self.tg.find("getFile")[0]["file_id"], "small")
        self.assertEqual(m["image_file_id"], "big")   # the full-size photo, for workers in other containers
        deadline = time.time() + 3
        offset = lambda: open(f"{self.dir}/offset").read() if os.path.exists(f"{self.dir}/offset") else None
        while offset() != "11" and time.time() < deadline: time.sleep(0.05)   # the poller writes it after the event
        self.assertEqual(open(f"{self.dir}/offset").read(), "11")
        self.assertEqual(self.tg.find("setMessageReaction"), [])  # no 👀 in DMs
        self.assertTrue(self.tg.wait_for("sendChatAction", timeout=6))  # typing until we reply
        p.ok("send", chat=OWNER, text="ok"); n = len(self.tg.find("sendChatAction")); time.sleep(5 * TIME_SCALE)   # longer than the typing refresh
        self.assertEqual(len(self.tg.find("sendChatAction")), n)
        self.assertNotIn("reply_parameters", self.tg.find("reply")[0])  # no quote in DMs

    def test_get_updates_resets_allowed_updates_and_sets_commands(self):
        p = self.start(); self.tg.wait_for("getUpdates")
        self.assertEqual(self.tg.find("getUpdates")[0]["allowed_updates"], "[]")
        cmds = json.loads(self.tg.wait_for("setMyCommands")[0]["commands"])
        self.assertEqual([c["command"] for c in cmds], ["help", "settings", "new", "stop", "status", "mode", "newavatar"])

    def test_pairing_and_allowlist(self):
        a = dict(self.access, dmPolicy="pairing"); json.dump(a, open(f"{self.dir}/access.json", "w"))
        self.tg.push({"update_id": 1, **dm(STRANGER, "hello", frm={"id": STRANGER, "first_name": "Bo"})})
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["meta"]["kind"], ev["meta"]["from"], ev["meta"]["user_id"]), ("pairing", "Bo", str(STRANGER)))
        code = ev["meta"]["pairing_request"]
        self.assertIn(code, self.acc()["pending"]); self.assertIn(code, self.sent()[0])
        a["dmPolicy"] = "allowlist"; json.dump(a, open(f"{self.dir}/access.json", "w"))
        self.tg.push({"update_id": 2, **dm(STRANGER, "again", mid=2)}, {"update_id": 3, **dm(OWNER, "me", mid=3)})
        self.assertEqual(p.channel()["content"], "me")  # stranger dropped silently


class TestShare(Base):
    """Get your own: the pointers to Switchboard where people meet a bot that isn't theirs (server/apps/share.py)."""

    def test_stranger_dm_gets_one_pointer_a_week(self):
        self.tg.push({"update_id": 1, **dm(STRANGER, "hi", frm={"id": STRANGER, "first_name": "Bo"})})
        p = self.start(); self.tg.wait_for("reply")
        text = self.sent()[0]
        self.assertIn("only chat with my owner", text)
        self.assertIn("utm_medium=dm", text)
        self.tg.push({"update_id": 2, **dm(STRANGER, "hello?", mid=2, frm={"id": STRANGER, "first_name": "Bo"})},
                     {"update_id": 3, **dm(OWNER, "me", mid=3)})
        self.assertEqual(p.channel()["content"], "me")            # the stranger never reaches the agent
        self.assertEqual(sum("only chat with my owner" in t for t in self.sent()), 1)   # and is told once
        self.assertIn(str(STRANGER), json.load(open(f"{self.dir}/share.json"))["dm"])

    def test_profile_text_filled_once_and_never_over_the_owners(self):
        p = self.start(); self.tg.wait_for("setMyShortDescription")
        self.assertIn("Switchboard", self.tg.find("setMyDescription")[0]["description"])
        self.assertLessEqual(len(self.tg.find("setMyShortDescription")[0]["short_description"]), 120)
        self.assertLessEqual(len(self.tg.find("setMyDescription")[0]["description"]), 512)
        p.close(); self.procs.remove(p); self.tg.calls.clear()
        p = self.start(); self.tg.wait_for("getUpdates"); time.sleep(0.3)
        self.assertEqual(self.tg.find("getMyDescription"), [])     # done once per install

    def test_profile_keeps_the_owners_own_text(self):
        self.tg.profile = {"description": "Ann's family helper", "short_description": ""}
        self.start(); self.tg.wait_for("setMyShortDescription")
        self.assertEqual(self.tg.find("setMyDescription"), [])

    def test_profile_replaces_our_older_text(self):
        """Bumping PROFILE swaps our own older text (e.g. the old site address) for the new one."""
        self.tg.profile = {"description": "🎛️ Runs on Switchboard. Get your own, free: https://useswitchboard.github.io/",
                           "short_description": "🤖 AI Agents on Telegram · 🎛️ Get your own: useswitchboard.github.io"}
        self.start(); self.tg.wait_for("setMyShortDescription")
        self.assertIn("useswitchboard.chat", self.tg.find("setMyDescription")[0]["description"])
        self.assertIn("useswitchboard.chat", self.tg.find("setMyShortDescription")[0]["short_description"])

    def test_group_welcome_and_help_point_to_switchboard(self):
        self.tg.push({"update_id": 1, "my_chat_member": {"chat": {"id": -2003, "type": "group", "title": "Fam"}, "from": ANN,
                                                         "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}}},
                     gm(2, EVE, "/help@testbot"))
        self.start(); self.tg.wait_for("reply", 2)   # the notice to the owner, then the /help answer
        welcome = next(p for m, p in self.tg.calls if m == "sendMessage" and p["text"].startswith("👋 Hi!"))
        self.assertEqual(welcome["parse_mode"], "HTML"); self.assertIn("utm_medium=welcome", welcome["text"])
        self.assertIn("utm_medium=group", self.sent()[-1])

    def test_a_channel_tells_only_the_owner_that_channels_arent_supported(self):
        self.tg.push({"update_id": 1, "my_chat_member": {"chat": {"id": -1002003, "type": "channel", "title": "News"}, "from": ANN,
                                                         "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "administrator"}}})
        p = self.start(); self.assertEqual(p.channel()["meta"]["kind"], "group_added"); time.sleep(0.5)
        sent = [(str(c["chat_id"]), c["text"]) for m, c in self.tg.calls if m == "sendMessage"]
        self.assertEqual(sent, [(str(OWNER), "⚠️ You added me to “News”, but channels aren't supported yet, so I won't answer posts there. "
                                             "To talk with me together with others, add me to a group.")])
        self.assertEqual(self.tg.find("leaveChat"), [])

    def joined(self, status="member"):
        self.tg.push({"update_id": 1, "my_chat_member": {"chat": {"id": -2003, "type": "group", "title": "Fam"}, "from": ANN,
                                                         "old_chat_member": {"status": "left"}, "new_chat_member": {"status": status}}})
        self.start(); self.tg.wait_for("sendMessage"); time.sleep(0.5)
        return [p["text"] for m, p in self.tg.calls if m == "sendMessage"]

    def test_privacy_mode_on_warns_the_group_and_the_owner(self):
        self.tg.me = {"can_read_all_group_messages": False}
        texts = self.joined()
        hi = next(t for t in texts if t.startswith("👋 Hi!"))
        self.assertTrue(hi.startswith("👋 Hi! To talk to me, reply to me or use /send.\n\nTry it: /send@testbot hi"), hi)
        (owner,) = [t for t in texts if "My privacy mode is on" in t]; self.assertTrue(owner.startswith("✅ You added me to “Fam”.\n\n⚠️ "), owner); self.assertEqual(len(texts), 2)
        self.assertIn("/setprivacy → @testbot → Disable", owner)

    def test_privacy_mode_off_or_admin_gets_the_plain_welcome(self):
        for me, status in (({"can_read_all_group_messages": True}, "member"), ({"can_read_all_group_messages": False}, "administrator")):
            with self.subTest(status=status, me=me):
                self.tearDown(); self.setUp(); self.tg.me = me
                texts = self.joined(status)
                self.assertTrue(any(t.startswith("👋 Hi! I answer when you tag me or reply to me.\n\nTry it: @testbot hi") for t in texts))
                self.assertFalse(any("privacy mode" in t for t in texts))

    def test_relay_share_off(self):
        self.tg.push({"update_id": 1, **dm(STRANGER, "hi", frm={"id": STRANGER, "first_name": "Bo"})},
                     gm(2, EVE, "/help@testbot"), {"update_id": 3, **dm(OWNER, "me", mid=3)})
        p = self.start(RELAY_SHARE="0"); p.channel(); self.tg.wait_for("reply")
        self.assertFalse(any("Switchboard" in t for t in self.sent()))
        self.assertEqual((self.tg.find("getMyDescription"), self.tg.find("setMyDescription")), ([], []))


class TestOwnerAndIdentity(Base):
    access = None  # fresh bot: no access.json

    def test_owner_claim_identity_and_welcome(self):
        self.tg.push({"update_id": 1, **dm(555, "/start", frm={"id": 555, "first_name": "Bob", "username": "bob"})})
        p = self.start(); ev = p.channel()
        self.assertEqual(ev["meta"]["kind"], "owner_claimed")
        self.assertEqual((ev["meta"]["owner_claimed"], ev["meta"]["from"]), ("555", "Bob @bob"))
        a = self.acc()
        self.assertEqual((a["owner"], a["allowFrom"], a["dmPolicy"], a["identity_set"]), ("555", ["555"], "allowlist", True))
        self.assertEqual(self.tg.find("setMyName")[0]["name"], "Claude")
        self.assertIn(b"\x89PNG", self.tg.find("setMyProfilePhoto")[0]["_multipart"])
        self.assertIn("You're now this bot's owner", self.sent()[0])
        # unclaimed at startup: the DM menu offered only /start; once claimed, /start is gone and the full menu is in place
        dm_menus = [[c["command"] for c in json.loads(x["commands"])] for x in self.tg.find("setMyCommands") if "all_private_chats" in x["scope"]]
        self.assertEqual((dm_menus[0], dm_menus[-1]), (["start"], ["help", "settings", "new", "stop", "status", "mode", "newavatar"]))
        # a second person is not the owner
        self.tg.push({"update_id": 2, **dm(666, "me too", frm={"id": 666, "first_name": "Mal"})})
        time.sleep(1.5); self.assertEqual(self.acc()["owner"], "555")


class TestGroups(Base):
    def test_membership_leave_non_owner_groups_and_register_owner_groups(self):
        def mcm(uid, by, chat, old, new):
            return {"update_id": uid, "my_chat_member": {"chat": chat, "from": by, "old_chat_member": {"status": old},
                                                         "new_chat_member": {"status": new}}}
        spam = {"id": -2002, "type": "group", "title": "Spam"}
        self.tg.push(mcm(1, {"id": STRANGER, "first_name": "Mal"}, spam, "left", "member"),
                     mcm(2, ANN, G, "left", "administrator"))
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["meta"]["kind"], ev["meta"]["group_added"], ev["meta"]["added_by"]), ("group_added", str(GROUP), "Ann"))
        self.assertEqual(self.tg.find("leaveChat")[0]["chat_id"], "-2002")
        texts = self.sent()
        self.assertTrue(any("tried to add me" in t and "Spam" in t for t in texts))
        self.assertTrue(any(t.startswith("👋 Hi! I answer when you tag me") for t in texts))
        self.assertEqual(self.acc()["groups"][str(GROUP)]["title"], "Team")
        self.tg.push(mcm(3, ANN, G, "administrator", "left"))
        ev = p.channel(); self.assertEqual((ev["meta"]["kind"], ev["meta"]["group_removed"]), ("group_removed", str(GROUP)))
        self.assertNotIn(str(GROUP), self.acc()["groups"])

    def moved(self, uid, by, chat, old, new):
        """The bot's own place in a chat changed, as Telegram reports it: who did it, and the bot itself as the member."""
        me = {"id": 1, "is_bot": True, "first_name": "Bot", "username": "testbot"}
        return {"update_id": uid, "my_chat_member": {"chat": chat, "from": me if by == "itself" else by, "old_chat_member": {"user": me, "status": old},
                                                     "new_chat_member": {"user": me, "status": new}}}

    def test_leaving_by_itself_tells_the_owner_once(self):
        """Somebody else adds the bot, so it leaves, and Telegram reports that too: "I was removed by <the bot>" came on top."""
        mal = {"id": STRANGER, "first_name": "Mal"}; chats = [{"id": -2002 - i, "type": k, "title": f"Spam {k}"} for i, k in enumerate(("group", "supergroup", "channel"))]
        for i, chat in enumerate(chats): self.tg.push(self.moved(2 * i + 1, mal, chat, "left", "administrator"), self.moved(2 * i + 2, "itself", chat, "administrator", "left"))
        p = self.start()
        for chat in chats: self.assertEqual(p.channel()["meta"]["group_removed"], str(chat["id"]))
        self.assertEqual([t for t in self.sent() if "Spam" in t],
                         [f"🚫 Mal (id {STRANGER}) tried to add me to “{c['title']}”. I left, since only you can add me to groups." for c in chats])

    def test_the_owner_hears_who_removed_the_bot(self):
        """Somebody else, a person or another bot. Not when the owner did it."""
        for i, (by, new) in enumerate(((EVE, "left"), ({"id": 77, "is_bot": True, "first_name": "Guard"}, "kicked"), (ANN, "left"))):
            self.tg.push(self.moved(i + 1, by, G, "member", new))
        p = self.start()
        for _ in range(3): self.assertEqual(p.channel()["meta"]["group_removed"], str(GROUP))
        self.assertEqual([t for t in self.sent() if "removed" in t], [f"ℹ️ I was removed from “{G['title']}” by {n}." for n in ("Eve", "Guard")])

    def added(self, uid, gid, old="left", new="member", kind="group"):
        return {"update_id": uid, "my_chat_member": {"chat": {"id": gid, "type": kind, "title": f"T{gid}"}, "from": ANN,
                                                     "old_chat_member": {"status": old}, "new_chat_member": {"status": new}}}

    def notices(self):
        return [c for m, c in self.tg.calls if m == "sendMessage" and c["text"].startswith("✅ You added me")]

    def test_first_group_asks_for_the_mode_and_a_tap_makes_it_the_default(self):
        self.tg.push(self.added(1, -1009, kind="channel", new="administrator"), self.added(2, -31))   # a channel isn't a group
        p = self.start(); p.channel(); p.channel()
        n, = self.notices(); self.assertEqual(str(n["chat_id"]), str(OWNER)); self.assertEqual(n["text"],
            "✅ You added me to “T-31”. When should I reply in groups?\n\n💬 Mention: only when mentioned or replied to (current)\n"
            "🧠 Smart: I read everything and reply when it's for me")
        mention, smart = json.loads(n["reply_markup"])["inline_keyboard"][0]
        self.assertEqual((mention["text"], smart["text"]), ("Mention 💬", "Smart 🧠")); data = smart["callback_data"]
        self.assertNotIn("mode", self.acc())   # only a tap changes it
        mine = {"id": OWNER, "type": "private"}
        self.tg.push(tap(3, EVE, data, G), tap(4, ANN, data, mine, text=n["text"]))   # EVE isn't the owner
        self.tg.wait_for("editMessageText")
        self.assertEqual(self.acc()["mode"], "smart")
        self.assertEqual([c["text"] for c in self.tg.find("answerCallbackQuery")], ["Only the owner can choose this.", "🧠 Smart is on for all your groups."])
        self.assertEqual(self.tg.find("editMessageText")[0]["text"], n["text"] + "\n\n🧠 Smart is on for all your groups. Change it with /mode.")
        self.assertNotIn("reply_markup", self.tg.find("editMessageText")[0])
        self.tg.push(gm(5, EVE, "what time do we meet", chat={"id": -31, "type": "group", "title": "T"}), self.added(6, -32),
                     gm(7, EVE, "and where do we meet", chat={"id": -32, "type": "group", "title": "T"}))
        ev = p.channel(); self.assertEqual((ev["content"], ev["meta"]["maybe_for_you"]), ("what time do we meet", "true"))   # the tap itself isn't an event
        self.assertEqual(p.channel()["meta"]["kind"], "group_added")
        self.assertEqual(p.channel()["meta"]["maybe_for_you"], "true")   # a group added later has it too
        self.assertEqual(self.notices()[1]["text"], "✅ You added me to “T-32”. I'm ready there.")
        hi = [t for t in self.sent() if t.startswith("👋 Hi!")]   # the first group came before the tap, the second after it
        self.assertTrue(hi[0].startswith("👋 Hi! I answer when you tag me or reply to me."), hi)
        self.assertTrue(hi[1].startswith("👋 Hi! Just write here, and I'll answer when it's for me."), hi); self.assertNotIn("tag me", hi[1])

    def test_a_tap_on_mention_keeps_groups_at_mentions(self):
        self.tg.push(self.added(1, -31)); p = self.start(); p.channel(); n, = self.notices()
        data = json.loads(n["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
        self.tg.push(tap(2, ANN, data, {"id": OWNER, "type": "private"}, text=n["text"]),
                     gm(3, EVE, "what time do we meet", chat={"id": -31, "type": "group", "title": "T"}))
        self.tg.wait_for("editMessageText"); p.no_channel()   # neither the tap nor the unaddressed message
        self.assertEqual(self.acc()["mode"], "mention")
        self.assertTrue(self.tg.find("editMessageText")[0]["text"].endswith("💬 Mention is on for all your groups. Change it with /mode."))

    def test_the_mode_is_asked_once_and_not_to_who_has_a_group_or_chose_a_mode(self):
        self.tg.push(self.added(1, -31), self.added(2, -32), self.added(3, -31, "member", "left"), self.added(4, -32, "member", "left"),
                     self.added(5, -31))
        p = self.start(); [p.channel() for _ in range(5)]
        self.assertEqual(["reply_markup" in n for n in self.notices()], [True, False, False])
        for more in ({"groups": {str(GROUP): {"title": "Team"}}}, {"mode": "mention"}):
            with self.subTest(more):
                p.close(); self.tg.calls.clear(); json.dump(dict(self.access, **more), open(f"{self.dir}/access.json", "w"))
                self.tg.push(self.added(10 + len(more["mode"]) if "mode" in more else 9, -33)); p = self.start(); p.channel()
                self.assertEqual(["reply_markup" in n for n in self.notices()], [False])

    def test_topic_routing_titles_names_receipts_and_quote(self):
        self.tg.push(gm(1, ANN, "no mention"),
                     gm(2, EVE, "hey @testbot", is_topic_message=True, message_thread_id=77,
                        reply_to_message={"message_id": 77, "forum_topic_created": {"name": "Ops"}, "from": {"id": OWNER}}))
        p = self.start(); ev = p.channel(); m = ev["meta"]
        self.assertEqual(ev["content"], "hey @testbot")
        self.assertEqual((m["group"], m["thread_id"], m["topic"], m["from"], m["user_id"], m["message_id"]),
                         ("Team", "77", "Ops", "Eve Smith @eve", str(MEMBER), "2"))
        r = self.tg.find("setMessageReaction")
        self.assertEqual((r[0]["message_id"], json.loads(r[0]["reaction"])[0]["emoji"]), ("2", "👀"))
        p.ok("send", chat=GROUP, text="reply")  # remembered topic + quote of the triggering message
        p.ok("send", chat=GROUP, text="second")
        a, b = self.tg.find("reply")
        self.assertEqual((a["message_thread_id"], json.loads(a["reply_parameters"])["message_id"]), ("77", 2))
        self.assertNotIn("reply_parameters", b)
        self.tg.push(gm(3, ANN, "@testbot plain"))  # not a topic message: thread forgotten
        p.channel(); p.ok("send", chat=GROUP, text="x")
        self.assertNotIn("message_thread_id", self.tg.find("reply")[-1])

    def test_smart_mode_eyes_only_when_answered(self):
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))
        self.tg.push(gm(1, EVE, "this message is not for the bot at all"))
        p = self.start(); ev = p.channel(); self.assertEqual(ev["meta"]["maybe_for_you"], "true")
        self.assertEqual(self.tg.find("setMessageReaction"), [])  # no 👀 while the agent decides
        self.tg.push(gm(2, EVE, "this message is for the bot, please answer"))
        p.channel(); p.ok("send", chat=GROUP, text="answer")
        r = self.tg.find("setMessageReaction")
        self.assertEqual([(x["message_id"], json.loads(x["reaction"])[0]["emoji"]) for x in r], [("2", "👀")])
        self.assertEqual(json.loads(self.tg.find("reply")[-1]["reply_parameters"])["message_id"], 2)
        p.ok("send", chat=GROUP, text="follow-up"); self.assertEqual(len(self.tg.find("setMessageReaction")), 1)

    def test_mode_default_from_owner_dm(self):
        p = self.start()
        self.tg.push({"update_id": 1, **dm(OWNER, "/mode smart")})
        deadline = time.time() + 5
        while self.acc().get("mode") != "smart" and time.time() < deadline: time.sleep(0.1)
        self.assertEqual(self.acc()["mode"], "smart")
        self.tg.push(gm(2, EVE, "anyone know how to restart the relay"))
        self.assertEqual(p.channel()["meta"]["maybe_for_you"], "true")   # group follows the DM default
        self.tg.push(gm(3, ANN, "/mode@testbot mention"), gm(4, EVE, "this one should be ignored now"))
        p.no_channel()
        self.assertEqual(self.acc()["groups"][str(GROUP)]["mode"], "mention")
        self.tg.push(gm(5, ANN, "/mode@testbot default"), gm(6, EVE, "and now it follows the default again"))
        self.assertEqual(p.channel()["content"], "and now it follows the default again")
        self.assertNotIn("mode", self.acc()["groups"][str(GROUP)])

    def test_smart_mode_claim_acts_like_a_mention(self):
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))
        p = self.start()
        self.assertEqual(p.ok("claim", chat=GROUP), "nothing pending")
        self.tg.push(gm(1, EVE, "can someone check the build for me"))
        p.channel()
        self.assertEqual(p.ok("claim", chat=GROUP), "claimed")
        r = self.tg.find("setMessageReaction"); self.assertEqual(r[0]["message_id"], "1")
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{GROUP}"))
        p.ok("send", chat=GROUP, text="on it")
        self.assertEqual(json.loads(self.tg.find("reply")[-1]["reply_parameters"])["message_id"], 1)
        self.assertEqual(len(self.tg.find("setMessageReaction")), 1)   # no second 👀
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{GROUP}"))

    def test_smart_mode_forwards_images(self):
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": EVE, "photo": [{"file_id": "shot", "file_size": 30000}]}},
                     {"update_id": 2, "message": {"message_id": 2, "chat": G, "from": EVE, "caption": "see this", "photo": [{"file_id": "shot2", "file_size": 30000}]}})
        p = self.start()
        a, b = p.channel(), p.channel()
        self.assertEqual((a["content"], a["meta"]["maybe_for_you"]), ("[image]", "true"))
        self.assertEqual(b["content"], "see this")
        self.assertTrue(os.path.exists(a["meta"]["image"]) and os.path.exists(b["meta"]["image"]))
        self.assertEqual((a["meta"]["image_file_id"], b["meta"]["image_file_id"]), ("shot", "shot2"))

    def test_image_in_replied_message(self):
        self.tg.push({"update_id": 1, **dm(OWNER, "can you read that?", mid=8, reply_to_message={
            "message_id": 7, "chat": {"id": OWNER, "type": "private"}, "caption": "x",
            "photo": [{"file_id": "thumb", "file_size": 2000}, {"file_id": "full", "file_size": 400000}]})})
        p = self.start(); m = p.channel()["meta"]
        self.assertEqual(m["image_file_id"], "full")
        self.assertTrue(os.path.exists(m["image"]))

    def test_file_in_dm(self):
        self.tg.push({"update_id": 1, **dm(OWNER, None, mid=9, document={
            "file_id": "pdfdoc", "file_name": "report.pdf", "mime_type": "application/pdf", "file_size": 12345})})
        p = self.start(); ev = p.channel(); m = ev["meta"]
        self.assertEqual(ev["content"], "[file: report.pdf]")
        self.assertEqual((m["file_id"], m["file_name"], m["file_type"], m["file_size"]), ("pdfdoc", "report.pdf", "application/pdf", "12345"))
        self.assertNotIn("image_file_id", m)
        self.assertEqual(self.tg.find("getFile"), [])   # workers fetch it themselves

    def test_big_file_and_captioned_voice(self):
        self.tg.push({"update_id": 1, **dm(OWNER, None, mid=9, document={"file_id": "huge", "file_name": "a.zip", "file_size": 30 * 1024 * 1024})},
                     {"update_id": 2, **dm(OWNER, None, mid=10, caption="what does it say?", voice={"file_id": "vox", "mime_type": "audio/ogg", "file_size": 800})})
        p = self.start(); a, b = p.channel(), p.channel()
        self.assertNotIn("file_id", a["meta"]); self.assertIn("20 MB", a["meta"]["file_note"])
        self.assertEqual((b["content"], b["meta"]["file_id"], b["meta"]["file_name"]), ("what does it say?", "vox", "voice"))

    def test_fetch_file_tool(self):
        p = self.start(poll=False)
        path = p.ok("fetch_file", file_id="BQACAgQAAxkBAAIC")
        self.assertTrue(path.startswith(self.dir + "/media/file-"))
        self.assertEqual(self.tg.find("getFile")[-1]["file_id"], "BQACAgQAAxkBAAIC")
        self.assertTrue(p.tool("fetch_file", file_id="../x").get("isError"))

    def test_fetch_image_tool(self):
        p = self.start(poll=False)   # a worker's server: never polls
        path = p.ok("fetch_image", file_id="AgACAgQAAxkBAAIB")
        self.assertEqual(open(path, "rb").read(), b"\xff\xd8fakejpeg")
        self.assertTrue(path.startswith(self.dir + "/media/") and path.endswith(".jpg"))
        self.assertEqual(self.tg.find("getFile")[-1]["file_id"], "AgACAgQAAxkBAAIB")
        self.assertNotIn("getUpdates", self.tg.methods())
        for bad in ("../../etc/passwd", "a b", "short"):
            self.assertTrue(p.tool("fetch_image", file_id=bad).get("isError"), bad)

    def smart(self):
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))

    def reactions(self): return [int(x["message_id"]) for x in self.tg.find("setMessageReaction")]

    def quoted(self): return json.loads(self.tg.find("reply")[-1].get("reply_parameters", "{}")).get("message_id")

    def test_smart_mode_mention_in_flight_keeps_its_quote(self):
        """A smart-mode message arriving while the agent works on a mention doesn't take the mention's quote."""
        self.smart(); p = self.start()
        self.tg.push(gm(1, EVE, "@testbot summarize the logs")); p.channel()
        self.tg.push(gm(2, EVE, "anyone for lunch?")); p.channel()
        p.ok("send", chat=GROUP, text="summary")
        self.assertEqual((self.quoted(), self.reactions()), (1, [1]))
        p.ok("send", chat=GROUP, text="more")   # a second send for the same answer doesn't pick up message 2 either
        self.assertEqual(self.reactions(), [1])

    def test_smart_mode_claim_by_message_id(self):
        """Two pending messages: claiming by message_id quotes that one, not the latest."""
        self.smart(); p = self.start()
        self.tg.push(gm(1, EVE, "bot, what's the build status?"), gm(2, ANN, "nice weather today"))
        self.assertEqual(str(p.channel()["meta"]["message_id"]), "1"); p.channel()
        self.assertEqual(p.ok("claim", chat=GROUP, message_id=1), "claimed")
        p.ok("send", chat=GROUP, text="green")
        self.assertEqual((self.quoted(), self.reactions()), (1, [1]))
        # send(reply_to_message_id=...) claims that message too
        self.tg.push(gm(3, EVE, "and the deploy?"), gm(4, ANN, "lunch?")); p.channel(); p.channel()
        p.ok("send", chat=GROUP, text="done", reply_to_message_id=3)
        self.assertEqual((self.quoted(), self.reactions()), (3, [1, 3]))

    def test_smart_mode_skipped_message_not_claimed_later(self):
        """A message the agent passed over isn't quoted by the relay's own replies or by a later reply."""
        self.smart(); p = self.start()
        self.tg.push(gm(1, EVE, "anyone up for coffee later?")); p.channel()   # the agent SKIPs it
        self.tg.push(gm(2, ANN, "/mode@testbot smart"))
        deadline = time.time() + 5
        while not self.tg.find("reply") and time.time() < deadline: time.sleep(0.1)
        self.assertEqual((self.quoted(), self.reactions()), (None, []))
        self.tg.push(gm(3, EVE, "@testbot hi")); p.channel(); p.ok("send", chat=GROUP, text="hello")
        p.ok("send", chat=GROUP, text="anything else?")
        self.assertEqual(self.reactions(), [3])

    def test_smart_mode_image_caption_filters(self):
        """A photo whose caption is a command isn't forwarded in smart mode."""
        self.smart()
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": EVE, "caption": "/start@otherbot", "photo": [{"file_id": "s", "file_size": 3}]}})
        p = self.start(); p.no_channel()

    def test_smart_mode_forwards_a_photo_whatever_its_caption_says(self):
        """"/" or "👍" under a photo is no command and no small talk: the photo was left out, and the agent answered about an older one."""
        self.smart(); shot = lambda i, caption: {"update_id": i, "message": {"message_id": i, "chat": G, "from": EVE, "caption": caption,
                                                                             "photo": [{"file_id": f"shot{i}", "file_size": 3}]}}
        self.tg.push(shot(1, "/"), shot(2, "👍"), shot(3, "ok"), gm(4, EVE, "ok"), gm(5, EVE, "/"), gm(6, EVE, "/новости покажи"))
        p = self.start()
        for i, caption in (1, "/"), (2, "👍"), (3, "ok"):
            ev = p.channel(); self.assertEqual((ev["content"], ev["meta"]["image_file_id"]), (caption, f"shot{i}"))
        self.assertEqual(p.channel()["content"], "/новости покажи")   # Telegram's commands have Latin letters only
        p.no_channel()

    def test_smart_mode_leaves_out_commands_and_not_a_stray_slash(self):
        """"/team" is for another bot. "/ " and text is no command: someone typed a slash too many."""
        self.smart(); self.tg.push(gm(1, EVE, "/team"), gm(2, EVE, "/team when do we meet"), gm(3, EVE, "/ping@otherbot"), gm(4, EVE, "/ when do we meet"))
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"]["maybe_for_you"]), ("/ when do we meet", "true")); p.no_channel()

    def test_smart_mode_reply_brings_what_it_replies_to(self):
        self.smart(); photo = {"message_id": 1, "chat": G, "from": EVE, "photo": [{"file_id": "shot", "file_size": 3}]}
        pdf = {"file_id": "pdf", "file_name": "a.pdf", "mime_type": "application/pdf", "file_size": 3}
        self.tg.push({"update_id": 2, "message": {"message_id": 2, "chat": G, "from": EVE, "text": "what does it cost?", "reply_to_message": photo}},
                     {"update_id": 3, "message": {"message_id": 3, "chat": G, "from": EVE, "text": "and this?",
                                                  "reply_to_message": {"message_id": 1, "chat": G, "from": EVE, "document": pdf}}},
                     {"update_id": 4, "message": {"message_id": 4, "chat": G, "from": EVE, "caption": "here", "document": pdf, "reply_to_message": photo}})
        p = self.start(); a, b, c = (p.channel()["meta"] for _ in range(3))
        self.assertEqual(a["image_file_id"], "shot"); self.assertEqual(b["file_id"], "pdf")
        self.assertEqual(c["file_id"], "pdf"); self.assertNotIn("image_file_id", c)   # its own attachment goes first

    def test_a_picture_sent_as_a_file_keeps_its_id_in_context(self):
        logo = {"file_id": "logo", "file_name": "logo.svg", "mime_type": "image/svg+xml", "file_size": 3}
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": EVE, "document": logo}},
                     {"update_id": 2, "message": {"message_id": 2, "chat": G, "from": EVE, "caption": "our logo", "document": logo}},
                     gm(3, EVE, "@testbot what does it say?"))
        p = self.start(); ctx = p.channel()["meta"]["context"]
        self.assertEqual(ctx.count("image_file_id logo"), 2); self.assertNotIn("[non-text]", ctx); self.assertIn("our logo [photo: ", ctx)

    def test_rich_fallback_long_code_block_parts_fit(self):
        """The HTML fallback splits after converting: every part fits 4096 chars and keeps its code block closed."""
        self.tg.rich = False; p = self.start(poll=False)
        code = "\n".join(f"if a[{i}] < b && c > d: x = '<&>'" for i in range(300))
        p.ok("send", chat=GROUP, text="**Intro**\n\n```py\n" + code + "\n```\nafter")
        sm = self.tg.find("sendMessage"); self.assertGreater(len(sm), 1)
        for x in sm:
            self.assertLessEqual(len(x["text"]), 4096); self.assertEqual(x.get("parse_mode"), "HTML")
            self.assertEqual(x["text"].count("<pre>"), x["text"].count("</pre>"))
        self.assertEqual(sum(x["text"].count("&lt;&amp;&gt;") for x in sm), 300)

    def test_rich_message_reading(self):
        rich = {"blocks": [{"type": "paragraph", "text": ["hi ", {"type": "mention", "text": "@testbot"}, " see table"]}]}
        self.tg.push({"update_id": 1, "message": {"message_id": 1, "chat": G, "from": EVE, "rich_message": rich,
                                                  "reply_to_message": {"message_id": 0, "rich_message": {"blocks": [{"type": "paragraph", "text": ["older"]}]}}}})
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"]["reply_to"]), ("hi @testbot see table", "older"))

    def test_send_command_reaches_the_bot_without_a_mention(self):
        self.tg.push(gm(1, EVE, "/send@otherbot not for me"), gm(2, EVE, "/send@testbot hello there"),
                     gm(3, EVE, "/send@testbot"), gm(4, EVE, "@testbot last"))
        p = self.start()
        self.assertEqual(p.channel()["content"], "hello there")
        self.assertEqual(p.channel()["content"], "@testbot last")
        self.assertIn("Usage: `/send@testbot your message`", "\n".join(self.sent()))

    def test_allow_group_members_off(self):
        json.dump(dict(self.access, allowGroupMembers=False), open(f"{self.dir}/access.json", "w"))
        self.tg.push(gm(1, EVE, "@testbot hi"), gm(2, ANN, "@testbot owner"))
        p = self.start(); self.assertEqual(p.channel()["content"], "@testbot owner")

    def test_member_rate_limit(self):
        self.tg.push(*[gm(i, EVE, f"@testbot {i}") for i in (1, 2, 3, 4)])
        p = self.start(RELAY_MEMBER_RATE="2")
        self.assertEqual([p.channel()["content"] for _ in range(2)], ["@testbot 1", "@testbot 2"])
        p.no_channel()
        notes = [c for c in self.tg.find("sendMessage") if "hit the limit" in c["text"]]
        self.assertEqual(len(notes), 1)  # one notice, later messages dropped quietly
        self.assertEqual(json.loads(notes[0]["ephemeral_message_parameters"])["receiver_user_id"], MEMBER)
        self.tg.push(gm(5, ANN, "@testbot owner is not limited")); self.assertEqual(p.channel()["content"], "@testbot owner is not limited")

    def test_all_bots_capped_and_reset_by_human(self):
        self.tg.push(gm(1, OBOT, "@testbot 1"), gm(2, OBOT, "@testbot 2"), gm(3, OBOT, "@testbot 3 (capped)"))
        p = self.start()
        e1 = p.channel(); self.assertEqual(e1["meta"]["from"], "Other @OtherBot [bot]")
        self.assertEqual(p.channel()["content"], "@testbot 2"); p.no_channel()
        self.tg.push(gm(4, ANN, "@testbot reset"), gm(5, OBOT, "@testbot after reset"))
        self.assertEqual([p.channel()["content"] for _ in range(3)], ["@testbot 3 (capped)", "@testbot reset", "@testbot after reset"])   # what waited goes first

    def test_bot_allowlist_when_all_bots_off(self):
        json.dump(dict(self.access, allowAllBots=False, botAllow={str(GROUP): ["otherbot"]}), open(f"{self.dir}/access.json", "w"))
        rogue = {"id": 6, "first_name": "Rogue", "username": "roguebot", "is_bot": True}
        self.tg.push(gm(1, rogue, "@testbot hi"), gm(2, OBOT, "@testbot allowed"))
        p = self.start(); self.assertEqual(p.channel()["content"], "@testbot allowed"); p.no_channel()

    def test_bot_loop_guard_dedupe(self):
        self.tg.push(gm(1, OBOT, "@testbot same"), gm(2, ANN, "@testbot human"), gm(3, OBOT, "@testbot same"))
        p = self.start(RELAY_BOT_MIN_INTERVAL="60")
        self.assertEqual([p.channel()["content"] for _ in range(2)], ["@testbot same", "@testbot human"]); p.no_channel()

    def test_bot_loop_guard_min_interval(self):
        self.tg.push(gm(1, OBOT, "@testbot a"), gm(2, OBOT, "@testbot b"))
        p = self.start(RELAY_BOT_MIN_INTERVAL="60")
        self.assertEqual(p.channel()["content"], "@testbot a"); p.no_channel()

    def test_plain_group_commands_are_ours(self):
        # one bot in the group: Telegram clients send "/mode smart", not "/mode@testbot smart"
        self.tg.push(gm(1, ANN, "/mode smart"), gm(2, ANN, "/new"))
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["meta"]["kind"], ev["meta"]["command"]), ("command", "new"))
        self.assertEqual(self.acc()["groups"][str(GROUP)]["mode"], "smart")
        self.assertTrue(any("Smart mode" in x for x in self.sent()))
        self.tg.push(gm(3, EVE, "/help")); self.tg.wait_for("reply", 3)
        self.assertIn("**Commands**", self.sent()[-1])
        # a command for another bot is never ours, and once another bot is known, a plain /help may be for it
        n = len(self.sent())
        self.tg.push(gm(4, EVE, "/help@otherbot"), gm(5, EVE, "/help"),
                     gm(6, ANN, "/stop", reply_to_message={"message_id": 9, "from": OBOT}),   # a reply to the other bot
                     gm(7, ANN, "/status@otherbot"), gm(8, ANN, "/status"))
        self.assertEqual(p.channel()["meta"]["command"], "status"); p.no_channel(1)
        self.assertEqual(self.acc()["groups"][str(GROUP)]["bots"], ["otherbot"])
        self.assertEqual(len(self.sent()), n + 1)   # only "Checking sessions…"
        self.tg.push(gm(9, EVE, "/help@testbot")); self.tg.wait_for("reply", n + 2)
        self.assertIn("**Commands**", self.sent()[-1])
        # a message for us names the other bots, so the agent can mention one by its username
        self.tg.push(gm(12, EVE, "@testbot ask the other bot"))
        self.assertEqual(p.channel()["meta"]["bots"], str(["@otherbot"]))
        # the other bot leaves: a plain /help is ours again
        self.tg.push(gm(10, ANN, "", left_chat_member=OBOT), gm(11, EVE, "/help")); self.tg.wait_for("reply", n + 3)
        self.assertIn("**Commands**", self.sent()[-1]); self.assertEqual(self.acc()["groups"][str(GROUP)]["bots"], [])

    def test_member_owner_command_gets_a_short_no(self):
        """Also a plain one, where no other bot could be meant: it was met with silence, and people tried again and again."""
        cmds = ("/new", "/stop", "/status", "/settings", "/mode smart", "/groupphoto", "/groupdesc", "/refreshgroup", "/newavatar", "/new@testbot")
        self.tg.push(*(gm(n, EVE, c) for n, c in enumerate(cmds, 1)), gm(20, EVE, "@testbot hi"))
        p = self.start(); self.assertEqual(p.channel()["content"], "@testbot hi")   # and the agent never hears of them
        self.assertEqual(self.sent(), [f"🔒 Only my owner can use {c.split()[0].split('@')[0]}." for c in cmds])
        self.assertNotIn("mode", self.acc().get("groups", {}).get(str(GROUP), {}))

    def test_member_owner_command_in_a_topic(self):
        self.tg.push(gm(1, EVE, "/new", is_topic_message=True, message_thread_id=77)); self.start(); self.tg.wait_for("reply")
        self.assertEqual((self.sent(), str(self.tg.find("reply")[0].get("message_thread_id"))), (["🔒 Only my owner can use /new."], "77"))

    def test_member_owner_command_that_may_be_for_another_bot(self):
        self.tg.push(gm(1, OBOT, "hello"), gm(2, EVE, "/mode smart"), gm(3, EVE, "/new", reply_to_message={"message_id": 1, "from": OBOT}), gm(4, EVE, "/new@otherbot"),
                     gm(5, EVE, "/mode@testbot smart"), gm(6, EVE, "@testbot hi"))
        p = self.start(); ev = p.channel(); self.assertEqual(ev["content"], "@testbot hi")
        self.assertIn("/mode smart", ev["meta"]["context"])   # context only
        self.assertEqual(self.sent(), ["🔒 Only my owner can use /mode."])   # the one addressed to us
        # the other bot leaves: a plain one is for us
        self.tg.push(gm(7, ANN, "", left_chat_member=OBOT), gm(8, EVE, "/new")); self.tg.wait_for("reply", 2); self.assertEqual(self.sent()[-1], "🔒 Only my owner can use /new.")

    def test_member_owner_commands_count_toward_their_limit(self):
        """So nobody can fill the group with the answer."""
        self.tg.push(*(gm(n, EVE, "/new") for n in range(1, 7)), gm(9, ANN, "@testbot done")); p = self.start(RELAY_MEMBER_RATE="3"); p.channel()
        said = self.sent(); self.assertEqual(said[:3], ["🔒 Only my owner can use /new."] * 3); self.assertEqual([x[:24] for x in said[3:]], ["⏳ You've hit the limit ("])

    def test_unaddressed_bot_messages_dont_count_toward_the_cap(self):
        # RELAY_BOT_MAX=2: chatter between bots doesn't use up the exchange, it goes to the context buffer
        self.tg.push(gm(1, OBOT, "just chatting"), gm(2, OBOT, "still chatting"),
                     gm(3, OBOT, "@testbot a"), gm(4, OBOT, "/send@testbot b"), gm(5, OBOT, "@testbot c (capped)"))
        p = self.start(); ev = p.channel()
        self.assertEqual(ev["content"], "@testbot a")
        self.assertIn("Other [bot]: just chatting", ev["meta"]["context"]); self.assertIn("still chatting", ev["meta"]["context"])
        self.assertEqual(p.channel()["content"], "b"); p.no_channel()
        self.tg.push(gm(6, ANN, "@testbot reset"))
        self.assertEqual([p.channel()["content"] for _ in range(2)], ["@testbot c (capped)", "@testbot reset"])   # it only waited

    def test_fifty_bot_messages_in_a_row_by_default(self):
        del self.env["RELAY_BOT_MAX"]
        self.tg.push(*[gm(i, OBOT, f"@testbot message {i}") for i in range(1, 52)])
        p = self.start()
        self.assertEqual([p.channel()["content"] for _ in range(50)], [f"@testbot message {i}" for i in range(1, 51)])
        p.no_channel()   # the 51st waits for a person

    def test_unaddressed_files_keep_their_file_id_in_context(self):
        # a file nobody addressed (another bot's FILE: block, a member's PDF) reaches the agent with the next mention
        self.tg.push(gm(1, OBOT, "", document={"file_id": "doc1", "file_name": "GUIDE.md", "mime_type": "text/markdown", "file_size": 5700}),
                     gm(2, EVE, "see notes", document={"file_id": "doc2", "file_name": "notes.pdf", "file_size": 900}),
                     gm(3, EVE, "", document={"file_id": "huge", "file_name": "a.zip", "file_size": 30 * 1024 * 1024}),
                     gm(4, OBOT, "@testbot the guide is above"))
        p = self.start(); ctx = p.channel()["meta"]["context"]
        self.assertIn("Other [bot]: [file: GUIDE.md, file_id doc1]", ctx)
        self.assertIn("Eve: see notes [file: notes.pdf, file_id doc2]", ctx)
        self.assertIn("Eve: [file: a.zip, over 20 MB", ctx)

    def test_unaddressed_bot_message_doesnt_trip_the_min_interval(self):
        self.tg.push(gm(1, OBOT, "just chatting"), gm(2, OBOT, "@testbot photo please", photo=[{"file_id": "f1", "width": 9, "height": 9}]))
        p = self.start(RELAY_BOT_MIN_INTERVAL="60")
        self.assertEqual(p.channel()["content"], "@testbot photo please")
        self.assertEqual(json.loads(self.tg.find("setMessageReaction")[0]["reaction"])[0]["emoji"], "👀")

    def test_a_quiet_exchange_ends_so_a_late_answer_gets_through(self):
        # the other bot answers a request long after its last message: a new exchange, not one that ran too long
        self.tg.push(gm(1, OBOT, "@testbot a"))
        p = self.start(RELAY_BOT_TIMEOUT="2", RELAY_BOT_IDLE="1", RELAY_BOT_MIN_INTERVAL="0")
        self.assertEqual(p.channel()["content"], "@testbot a")
        time.sleep(2.5)
        self.tg.push(gm(2, OBOT, "@testbot b, much later"))
        self.assertEqual(p.channel()["content"], "@testbot b, much later")

    def test_an_exchange_that_keeps_going_still_times_out(self):
        self.tg.push(gm(1, OBOT, "@testbot a"))
        p = self.start(RELAY_BOT_TIMEOUT="1", RELAY_BOT_IDLE="30", RELAY_BOT_MIN_INTERVAL="0")
        self.assertEqual(p.channel()["content"], "@testbot a")
        time.sleep(1.5)
        self.tg.push(gm(2, OBOT, "@testbot b"))
        p.no_channel(2)


class TestReplyQuotesAndTopics(Base):
    """Each reply quotes the message it answers and lands in its own chat or topic, with several requests waiting."""

    def replies(self):
        """(thread, quoted message id) of every reply, in order."""
        return [(c.get("message_thread_id"), json.loads(c.get("reply_parameters", "{}")).get("message_id"))
                for c in self.tg.find("reply")]

    def test_two_pending_messages_each_reply_quotes_its_own(self):
        self.tg.push(gm(1, EVE, "@testbot what's 2+2?"), gm(2, EVE, "@testbot what's 5+5?"))
        p = self.start(); p.channel(); p.channel()
        self.assertEqual(open(f"{self.dir}/quote/{GROUP}").read().split(), ["1", "2"])
        p.ok("send", chat=GROUP, text="Four")
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{GROUP}"))   # one request is still waiting
        p.ok("send", chat=GROUP, text="Ten")
        self.assertEqual(self.replies(), [(None, 1), (None, 2)])
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{GROUP}"))
        p.ok("send", chat=GROUP, text="anything else?")   # nothing left waiting: no quote
        self.assertEqual(self.replies()[-1], (None, None))

    def test_reply_to_takes_that_message_off_the_queue(self):
        self.tg.push(gm(1, EVE, "@testbot first"), gm(2, EVE, "@testbot second"))
        p = self.start(); p.channel(); p.channel()
        p.ok("send", chat=GROUP, text="to the second", reply_to_message_id=2)
        p.ok("send", chat=GROUP, text="to the first")
        self.assertEqual(self.replies(), [(None, 2), (None, 1)])

    def test_two_topics_each_reply_quotes_and_lands_in_its_own_topic(self):
        self.tg.push(gm(1, EVE, "@testbot a poem please", is_topic_message=True, message_thread_id=77),
                     gm(2, ANN, "@testbot a haiku please", is_topic_message=True, message_thread_id=88))
        p = self.start(); p.channel(); p.channel()
        p.ok("send", chat=f"{GROUP}:77", text="poem")    # as the Claude router and GrokBot target them
        p.ok("send", chat=f"{GROUP}:88", text="haiku")
        self.assertEqual(self.replies(), [("77", 1), ("88", 2)])
        # without a thread, replies take the oldest waiting request in the chat, and go to its topic
        self.tg.calls.clear()
        self.tg.push(gm(3, EVE, "@testbot again", is_topic_message=True, message_thread_id=77),
                     gm(4, ANN, "@testbot again too", is_topic_message=True, message_thread_id=88))
        p.channel(); p.channel()
        p.ok("send", chat=GROUP, text="a"); p.ok("send", chat=GROUP, text="b")
        self.assertEqual(self.replies(), [("77", 3), ("88", 4)])
        self.assertFalse(any(f.startswith(str(GROUP)) for f in os.listdir(f"{self.dir}/typing")))

    def test_general_topic_reply_stays_out_of_other_topics(self):
        """A plain chat target means the General topic when a request there is waiting, even after a later topic message."""
        self.tg.push(gm(1, EVE, "@testbot in general"),
                     gm(2, ANN, "@testbot in a topic", is_topic_message=True, message_thread_id=77))
        p = self.start(); p.channel(); p.channel()
        p.ok("send", chat=GROUP, text="general answer")
        p.ok("send", chat=f"{GROUP}:77", text="topic answer")
        self.assertEqual(self.replies(), [(None, 1), ("77", 2)])

    def test_relay_notices_never_take_a_quote(self):
        self.tg.push(gm(1, EVE, "@testbot summarize the logs"), gm(2, ANN, "/help@testbot"))
        p = self.start(); p.channel()
        self.tg.wait_for("reply")
        self.assertEqual(self.replies(), [(None, None)])   # /help: no quote
        p.ok("send", chat=GROUP, text="summary")
        self.assertEqual(self.replies()[-1], (None, 1))

    def test_send_file_answers_its_own_request(self):
        self.tg.push(gm(1, EVE, "@testbot send me the chart", is_topic_message=True, message_thread_id=77))
        p = self.start(); p.channel()
        img = os.path.join(tempfile.mkdtemp(), "chart.png"); open(img, "wb").write(b"\x89PNGfake")
        p.ok("send_file", chat=GROUP, path=img)
        body = self.tg.find("sendPhoto")[0]["_multipart"]
        self.assertIn(b'name="message_thread_id"\r\n\r\n77', body)
        self.assertIn(b'"message_id": 1', body)
        self.assertFalse(os.path.exists(f"{self.dir}/quote/{GROUP}:77"))
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{GROUP}:77"))

    def test_a_picture_telegram_refuses_as_a_photo_goes_as_a_file(self):
        """A very long or wide picture (a 20:1 strip, a tall screenshot) can't be a photo there."""
        self.tg.push(gm(1, EVE, "@testbot send me the chart"))
        self.tg.fail["sendPhoto"] = (400, "Bad Request: PHOTO_INVALID_DIMENSIONS")
        p = self.start(); p.channel()
        img = os.path.join(tempfile.mkdtemp(), "chart.png"); open(img, "wb").write(b"\x89PNGfake")
        self.assertIn("sent file", p.ok("send_file", chat=GROUP, path=img, caption="the chart"))
        body = self.tg.find("sendDocument")[0]["_multipart"]
        for has in (b'name="document"; filename="chart.png"', b"the chart", b'"message_id": 1'): self.assertIn(has, body)

    def test_a_picture_refused_for_another_reason_is_an_error(self):
        self.tg.fail["sendPhoto"] = (400, "Bad Request: chat not found")
        p = self.start(poll=False)
        img = os.path.join(tempfile.mkdtemp(), "chart.png"); open(img, "wb").write(b"\x89PNGfake")
        r = p.tool("send_file", chat=OWNER, path=img)
        self.assertTrue(r["isError"]); self.assertEqual(self.tg.find("sendDocument"), [])

    def test_smart_mode_claims_per_topic(self):
        """A smart-mode message in one topic is claimed by a reply in that topic only."""
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))
        self.tg.push(gm(1, EVE, "does anyone know the deploy status", is_topic_message=True, message_thread_id=77),
                     gm(2, EVE, "what is the build status right now", is_topic_message=True, message_thread_id=88))
        p = self.start(); p.channel(); p.channel()
        p.ok("send", chat=f"{GROUP}:88", text="build is green")
        p.ok("send", chat=f"{GROUP}:77", text="deploy is done")   # topic 88's reply didn't block topic 77's claim
        self.assertEqual(self.replies(), [("88", 2), ("77", 1)])
        self.assertEqual(sorted(int(x["message_id"]) for x in self.tg.find("setMessageReaction")), [1, 2])


OLD, NEW = -4001, -1004001   # a basic group and the supergroup Telegram migrates it to (fake ids)
OLDG = {"id": OLD, "type": "group", "title": "Team"}
NEWG = {"id": NEW, "type": "supergroup", "title": "Team"}


def migrate_to(uid):
    """The service message Telegram sends in the old basic group."""
    return {"update_id": uid, "message": {"message_id": 30, "date": 0, "chat": OLDG, "from": ANN, "migrate_to_chat_id": NEW}}


def migrate_from(uid):
    """The service message Telegram sends in the new supergroup."""
    return {"update_id": uid, "message": {"message_id": 1, "date": 0, "chat": NEWG, "from": ANN, "migrate_from_chat_id": OLD}}


def joined(uid, chat, by=ANN, old="left", new="administrator"):
    return {"update_id": uid, "my_chat_member": {"chat": chat, "from": by, "old_chat_member": {"status": old},
                                                 "new_chat_member": {"status": new}}}


def handler_join_wait():
    """server/apps/telegram/handler.py's JOIN_WAIT under test: how long a supergroup join's welcome waits for a migration."""
    return int(re.search(r"^JOIN_WAIT = (\d+)", open(os.path.join(ROOT, "server", "apps", "telegram", "handler.py")).read(), re.M).group(1)) * TIME_SCALE


class TestSupergroupMigration(Base):
    """A basic group that becomes a supergroup (bot made admin, or Topics on) gets a new chat id: it stays the same group."""
    access = dict(Base.access, allowAllBots=False, groups={str(OLD): {"title": "Team", "added_by": str(OWNER), "mode": "smart"}},
                  botAllow={str(OLD): ["helperbot"]})

    def setUp(self):
        super().setUp()
        json.dump({str(OLD): {"id": "session_G", "name": "Team"}, str(OWNER): {"id": "session_A", "name": "Ann"}},
                  open(f"{self.dir}/routes.json", "w"))
        json.dump({str(OLD): [["Eve: lunch at noon?", None]]}, open(f"{self.dir}/context.json", "w"))
        os.makedirs(f"{self.dir}/history"); open(f"{self.dir}/history/{str(OLD).replace('-', 'n')}.jsonl", "w").write('{"t": 1, "from": "Eve", "text": "hi"}\n')
        for d in ("quote", "maybemsg", "progress", "typing"):
            os.makedirs(f"{self.dir}/{d}"); open(f"{self.dir}/{d}/{OLD}", "w").write("7" if d != "maybemsg" else "{}")

    def welcomes(self):
        return [t for t in self.sent() if t.startswith("👋 Hi!") or t.startswith("✅ You added me")]

    def test_settings_routes_and_state_survive_with_no_second_welcome(self):
        # the worst order: the new chat's join first, then both service messages, in one batch
        self.tg.push(joined(1, NEWG, by=EVE), migrate_to(2), migrate_from(3))   # a member made the change: the bot stays
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["meta"]["kind"], ev["meta"]["group_migrated"], ev["meta"]["old_chat_id"], ev["meta"]["group"]),
                         ("group_migrated", str(NEW), str(OLD), "Team"))
        p.no_channel()   # once, though both service messages arrived; and no group_added
        self.assertEqual(self.welcomes(), [])
        self.assertEqual(self.tg.find("leaveChat"), [])
        a = self.acc()
        self.assertEqual(a["groups"], {str(NEW): {"title": "Team", "added_by": str(OWNER), "mode": "smart"}})
        self.assertEqual(a["botAllow"], {str(NEW): ["helperbot"]})
        self.assertEqual(json.load(open(f"{self.dir}/routes.json")),
                         {str(NEW): {"id": "session_G", "name": "Team"}, str(OWNER): {"id": "session_A", "name": "Ann"}})
        self.assertEqual(json.load(open(f"{self.dir}/migrated.json")), {str(OLD): {"to": str(NEW), "announced": True, "replaced": []}})
        self.assertTrue(os.path.exists(f"{self.dir}/history/{str(NEW).replace('-', 'n')}.jsonl"))   # the chat's history came along
        self.assertEqual(sorted(os.listdir(f"{self.dir}/typing")), [str(NEW)])                    # moved
        for d in ("quote", "maybemsg", "progress"): self.assertEqual(os.listdir(f"{self.dir}/{d}"), [])   # old chat's message ids
        # smart mode survived, and the buffered context comes along with the next mention
        self.tg.push(gm(4, EVE, "could someone check the build", chat=NEWG), gm(5, EVE, "@testbot hi", chat=NEWG))
        self.assertEqual(p.channel()["meta"]["maybe_for_you"], "true")
        m = p.channel()["meta"]; self.assertEqual((m["chat_id"], m["context"]), (str(NEW), str(["Eve: lunch at noon?"])))
        # the agent still knows the old id: its reply reaches the new chat, and a message id from the old chat is ignored
        p.ok("send", chat=str(OLD), text="On it", reply_to_message_id=4)
        sent = self.tg.find("reply")[-1]
        self.assertEqual((sent["chat_id"], reply_text(sent)), (str(NEW), "On it"))
        self.assertEqual(json.loads(sent["reply_parameters"])["message_id"], 5)   # the mention's quote, not message 4
        self.assertIn("sent", p.ok("send", chat=f"{OLD}", text="tool send"))
        self.assertEqual(self.tg.find("reply")[-1]["chat_id"], str(NEW))
        # the old chat's member update, if Telegram sends one, removes nothing
        self.tg.push(joined(6, OLDG, old="member", new="left"), gm(7, ANN, "@testbot still here", chat=NEWG))
        self.assertEqual(p.channel()["content"], "@testbot still here")
        self.assertIn(str(NEW), self.acc()["groups"]); self.assertIn(str(NEW), json.load(open(f"{self.dir}/routes.json")))

    def test_join_delivered_before_the_migration_is_taken_back(self):
        p = self.start()
        self.tg.push(joined(1, NEWG))
        self.assertEqual(p.channel()["meta"]["kind"], "group_added")   # nothing says it's a migration yet
        self.assertEqual(len(self.welcomes()), 2)
        welcome_ids = sorted(str(m) for m in range(1001, 1003))
        self.tg.push(migrate_from(2))
        ev = p.channel(); self.assertEqual(ev["meta"]["kind"], "group_migrated")
        self.assertEqual(sorted(x["message_id"] for x in self.tg.wait_for("deleteMessage", 2)), welcome_ids)
        self.assertEqual(self.acc()["groups"][str(NEW)]["mode"], "smart")
        self.assertNotIn(str(OLD), self.acc()["groups"])
        self.tg.push(migrate_to(3)); p.no_channel()   # the other service message changes nothing
        self.assertEqual(json.load(open(f"{self.dir}/routes.json"))[str(NEW)]["id"], "session_G")

    def test_migration_soon_after_the_join_sends_no_welcome(self):
        """The order seen live: the new supergroup's join in one batch, the migration ~2s later in the next."""
        p = self.start()
        self.tg.push(joined(1, NEWG))
        time.sleep(handler_join_wait() * 0.4)   # live: ~2s of a 5s wait
        self.tg.push(migrate_to(2), migrate_from(3))
        ev = p.channel(); self.assertEqual(ev["meta"]["kind"], "group_migrated")
        time.sleep(handler_join_wait() * 2)
        p.no_channel()   # no group_added, ever
        self.assertEqual(self.welcomes(), []); self.assertEqual(self.tg.find("deleteMessage"), [])
        self.assertEqual(self.acc()["groups"][str(NEW)]["mode"], "smart")

    def test_a_new_supergroup_is_welcomed_after_the_wait(self):
        json.dump(dict(self.access, groups={}, botAllow={}), open(f"{self.dir}/access.json", "w"))
        p = self.start()
        t = time.time(); self.tg.push(joined(1, NEWG))
        self.assertEqual(p.channel()["meta"]["kind"], "group_added")
        self.assertGreaterEqual(time.time() - t, handler_join_wait() * 0.9)
        self.assertEqual(len(self.welcomes()), 2)

    def test_unknown_group_migration_is_ignored(self):
        json.dump(dict(self.access, groups={}, botAllow={}), open(f"{self.dir}/access.json", "w"))
        os.remove(f"{self.dir}/routes.json")
        self.tg.push(migrate_to(1)); p = self.start(); p.no_channel()
        self.assertFalse(os.path.exists(f"{self.dir}/migrated.json"))

    def test_removed_then_added_again_is_a_new_group(self):
        self.tg.push(migrate_to(1), joined(2, NEWG))
        p = self.start(); self.assertEqual(p.channel()["meta"]["kind"], "group_migrated")
        self.tg.push(joined(3, NEWG, old="administrator", new="left"))
        self.assertEqual(p.channel()["meta"]["kind"], "group_removed")
        self.assertEqual(json.load(open(f"{self.dir}/migrated.json")), {})
        self.tg.push(joined(4, NEWG))
        self.assertEqual(p.channel()["meta"]["kind"], "group_added")
        self.assertEqual(len(self.welcomes()), 2)


class TestButtons(Base):
    def test_tap_clears_buttons_and_forwards(self):
        dmchat = {"id": OWNER, "type": "private"}
        self.tg.push(tap(1, ANN, "Yes", dmchat), tap(2, {"id": STRANGER, "first_name": "X"}, "No", dmchat))
        p = self.start(); ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"]["kind"], ev["meta"]["message_id"], ev["meta"]["user_id"]),
                         ("[button] Yes", "button", "50", str(OWNER)))
        self.tg.wait_for("answerCallbackQuery", 2)
        ans = {c["callback_query_id"]: c for c in self.tg.find("answerCallbackQuery")}
        self.assertEqual((ans["cb1"]["text"], ans["cb2"]["text"]), ("✅ Yes", "Not allowed."))
        self.assertEqual(self.tg.find("editMessageText")[0]["text"], "Pick one\n\n✅ Selected: Yes")
        p.no_channel(1)

    def test_approval_taps_owner_only_in_groups(self):
        self.tg.push(tap(1, EVE, "!✅ Approve", G), tap(2, EVE, "Plain", G, mid=51, is_topic_message=True, message_thread_id=77),
                     tap(3, ANN, "!✅ Approve", G, mid=52))
        p = self.start()
        ev = p.channel()  # Eve's plain (non-approval) tap is fine for group members
        self.assertEqual((ev["content"], ev["meta"]["group"], ev["meta"]["thread_id"]), ("[button] Plain", "Team", "77"))
        ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"]["kind"], ev["meta"]["by_owner"]), ("[approval] ✅ Approve", "button", "true"))
        ans = {c["callback_query_id"]: c for c in self.tg.find("answerCallbackQuery")}
        self.assertEqual((ans["cb1"]["text"], ans["cb1"]["show_alert"]), ("Only the owner can choose this.", "True"))
        edits = [c["text"] for c in self.tg.find("editMessageText")]
        self.assertIn("Pick one\n\n🔐 Approved: ✅ Approve (by Ann)", edits)

    def test_tap_keeps_the_message_formatting(self):
        dmchat = {"id": OWNER, "type": "private"}
        ents = [{"type": "bold", "offset": 0, "length": 5}, {"type": "pre", "offset": 6, "length": 9, "language": "csv"}]
        blocks = [{"type": "paragraph", "text": [{"type": "bold", "text": "Pick"}, " one"]}]
        self.tg.push(tap(1, ANN, "Yes", dmchat, mid=50, text="Title\na,b\n1,2,3", entities=ents),
                     tap(2, ANN, "!✅ Approve", dmchat, mid=51, text=None, rich_message={"blocks": blocks}))
        p = self.start(); p.channel(); p.channel()
        e = {c["message_id"]: c for c in self.tg.wait_for("editMessageText", 2)}
        self.assertEqual((e["50"]["text"], json.loads(e["50"]["entities"])), ("Title\na,b\n1,2,3\n\n✅ Selected: Yes", ents))
        self.assertNotIn("text", e["51"])   # a rich message is rebuilt from its own blocks, plus the label
        self.assertEqual(json.loads(e["51"]["rich_message"]),
                         {"blocks": blocks + [{"type": "paragraph", "text": "🔐 Approved: ✅ Approve"}]})
        self.assertEqual(self.tg.find("editMessageReplyMarkup"), [])

    def test_tap_falls_back_to_removing_the_buttons(self):
        self.tg.fail["editMessageText"] = (400, "Bad Request: can't edit")
        self.tg.push(tap(1, ANN, "Yes", {"id": OWNER, "type": "private"}, text=None,
                         rich_message={"blocks": [{"type": "photo", "photo": [{"file_id": "x"}]}]}))
        p = self.start(); p.channel()
        self.assertEqual(self.tg.wait_for("editMessageReplyMarkup")[0]["message_id"], "50")


class TestThinkingStreamingCommands(Base):
    def test_thinking_draft_stop_button_and_streaming(self):
        self.tg.push({"update_id": 1, **dm(OWNER, "write me a poem")})
        p = self.start(); p.channel()
        d = self.tg.wait_for("sendMessageDraft")[0]
        self.assertEqual((d["text"], d["can_stop"]), ("", "true"))
        did = d["draft_id"]
        self.assertEqual(open(f"{self.dir}/thinking/{OWNER}").read(), did)
        p.ok("send", chat=OWNER, text="Roses are red, violets are blue, this reply is streamed to you.")
        drafts = [c for c in self.tg.find("sendMessageDraft") if c["text"]]
        self.assertGreaterEqual(len(drafts), 3)
        self.assertTrue(all(c["draft_id"] == did for c in drafts))
        self.assertEqual(sorted(len(c["text"]) for c in drafts), [len(c["text"]) for c in drafts])  # growing
        self.assertLess(self.tg.first("sendMessageDraft"), self.tg.first("reply"))
        self.assertFalse(os.path.exists(f"{self.dir}/thinking/{OWNER}"))
        # Stop button on the Thinking… placeholder
        self.tg.push({"update_id": 2, **dm(OWNER, "again", mid=2)}); p.channel()
        self.tg.push({"update_id": 3, "stopped_message_generation": {"chat": {"id": OWNER, "type": "private"}}})
        ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"]["kind"], ev["meta"]["command"], ev["meta"]["from"], ev["meta"]["chat_id"]),
                         ("/stop", "command", "stop", "Stop button", str(OWNER)))
        self.assertFalse(os.path.exists(f"{self.dir}/thinking/{OWNER}"))

    def test_thinking_stays_up_until_every_request_is_answered(self):
        self.tg.push({"update_id": 1, **dm(OWNER, "slow task")}, {"update_id": 2, **dm(OWNER, "quick one", mid=2)})
        p = self.start(); p.channel(); p.channel()
        first = self.tg.wait_for("sendMessageDraft")[0]["draft_id"]
        self.assertEqual(len({d["draft_id"] for d in self.tg.find("sendMessageDraft")}), 1)   # one placeholder, no flicker
        self.assertEqual(open(f"{self.dir}/typing/{OWNER}").read(), "2")
        p.ok("send", chat=OWNER, text="Here's the **quick** answer, typed out as _plain_ text first.")
        streamed = [d["text"] for d in self.tg.find("sendMessageDraft") if d["text"]]
        self.assertTrue(streamed and not any("*" in t or "_plain" in t for t in streamed), streamed)
        # still one request pending: typing stays, and a fresh Thinking… appears under the reply
        self.assertEqual(open(f"{self.dir}/typing/{OWNER}").read(), "1")
        did = open(f"{self.dir}/thinking/{OWNER}").read()
        self.assertNotEqual(did, first)
        self.assertEqual(self.tg.find("sendMessageDraft")[-1], {"chat_id": str(OWNER), "draft_id": did, "text": "", "can_stop": "true"})
        # progress in a DM is the placeholder's text, not a separate message
        p.ok("progress", chat=OWNER, text="🔍 searching")
        self.assertEqual(self.tg.find("sendMessage"), [])
        self.assertEqual(self.tg.find("sendMessageDraft")[-1]["text"], "⏳ 🔍 searching")
        p.ok("send", chat=OWNER, text="slow answer")
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{OWNER}"))
        self.assertFalse(os.path.exists(f"{self.dir}/thinking/{OWNER}"))

    def test_relay_notices_leave_thinking_alone_and_stop_clears_it(self):
        self.tg.push({"update_id": 1, **dm(OWNER, "work on this")}, {"update_id": 2, **dm(OWNER, "/settings", mid=2)})
        p = self.start(); p.channel()
        self.tg.wait_for("reply")   # the /settings answer
        self.assertTrue(os.path.exists(f"{self.dir}/thinking/{OWNER}"))
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{OWNER}"))
        self.tg.push({"update_id": 3, **dm(OWNER, "/stop", mid=3)}); p.channel()
        self.assertFalse(os.path.exists(f"{self.dir}/thinking/{OWNER}"))
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{OWNER}"))

    def test_idle_placeholder_says_still_working_then_expires(self):
        code = """
import json, os, sys, time
sys.path.insert(0, %r)
from server.relay import Relay
t = Relay.from_env().messenger
calls = []
t.call = lambda method, **p: calls.append((method, p))
t.mark_typing(111); t.progress("111", "searching")
fp = os.path.join(os.environ["RELAY_STATE_DIR"], "typing", "111"); start = os.path.getmtime(fp)
def tick(at): t._REFRESHED.clear(); calls.clear(); t.activity_tick("111", now=start + at); return [p.get("text") for m, p in calls if m == "sendMessageDraft"]
out = {"early": tick(60), "idle": tick(200)}
t.progress("111", "writing"); start = os.path.getmtime(fp)
out["after_progress"] = tick(30)
tick(start - os.path.getmtime(fp) + 2000)
out["expired"] = [os.path.exists(fp), t.thinking_id(111)]
print(json.dumps(out))
""" % ROOT
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env=dict(clean_env(), RELAY_STATE_DIR=self.dir, TELEGRAM_BOT_TOKEN=FAKE_TOKEN))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["early"], ["⏳ searching"])          # progress text while it's fresh
        self.assertEqual(out["idle"], ["⏳ Still working…"])      # 3 min without activity
        self.assertEqual(out["after_progress"], ["⏳ writing"])   # a new update replaces the note
        self.assertEqual(out["expired"], [False, None])           # past RELAY_TYPING_TTL: cleared

    def test_typing_is_per_forum_topic(self):
        self.tg.push(gm(1, ANN, "hey @testbot", is_topic_message=True, message_thread_id=77),
                     gm(2, ANN, "hey @testbot too", is_topic_message=True, message_thread_id=88))
        p = self.start(); p.channel(); p.channel()
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{GROUP}:77"))
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{GROUP}:88"))
        acts = self.tg.wait_for("sendChatAction", n=2)
        self.assertEqual({a.get("message_thread_id") for a in acts}, {"77", "88"})
        p.ok("send", chat=f"{GROUP}:88", text="topic 88 answer")
        self.assertTrue(os.path.exists(f"{self.dir}/typing/{GROUP}:77"))   # the other topic is still working
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{GROUP}:88"))

    def test_owner_commands(self):
        self.tg.push({"update_id": 1, **dm(OWNER, "/help")}, {"update_id": 2, **dm(OWNER, "/settings", mid=2)},
                     {"update_id": 3, **dm(OWNER, "/new", mid=3)})
        p = self.start(RELAY_MEMBER_RATE="7")
        ev = p.channel()
        self.assertEqual((ev["content"], ev["meta"]["kind"], ev["meta"]["command"], ev["meta"]["from"]), ("/new", "command", "new", "Ann"))
        self.tg.wait_for("reply", 3); texts = self.sent()
        self.assertIn("**Commands**", texts[0]); self.assertIn("limit 7/hour", texts[1]); self.assertIn("Starting this chat over", texts[2])
        self.tg.push({"update_id": 4, **dm(OWNER, "/status", mid=4)}, {"update_id": 5, **dm(OWNER, "/stop", mid=5)})
        self.assertEqual([p.channel()["meta"]["command"] for _ in range(2)], ["status", "stop"])
        # owner commands in a forum topic carry thread_id
        self.tg.push(gm(6, ANN, "/new@testbot", is_topic_message=True, message_thread_id=77))
        ev = p.channel(); self.assertEqual((ev["meta"]["command"], ev["meta"]["thread_id"], ev["meta"]["chat_id"]), ("new", "77", str(GROUP)))
        # /newavatar regenerates and shows the picture
        self.tg.push({"update_id": 7, **dm(OWNER, "/newavatar", mid=7)})
        self.assertTrue(self.tg.wait_for("sendPhoto"))
        self.assertIn(b"New profile picture", self.tg.find("sendPhoto")[0]["_multipart"])
        self.assertTrue(self.tg.find("setMyProfilePhoto"))
        # non-owners can't run them
        n = len(self.sent()); self.tg.push(gm(8, EVE, "/new @testbot")); self.tg.wait_for("reply", n + 1)
        self.assertEqual(self.sent()[-1], "🔒 Only my owner can use /new."); p.no_channel(1)


class TestStop(Base):
    """/stop and the Stop button: the agent's late output for the stopped work is dropped, until the next request."""
    DROPPED = "dropped: the user stopped this task"

    def replies(self):
        return [reply_text(c) for c in self.tg.find("reply")]

    def test_stop_drops_late_worker_output_until_the_next_message(self):
        p = self.start()
        self.tg.push({"update_id": 1, **dm(OWNER, "research the history of tea, in depth")}); p.channel()
        self.tg.push({"update_id": 2, **dm(OWNER, "/stop", mid=2)})
        self.assertEqual(p.channel()["meta"]["command"], "stop")
        edit = self.tg.wait_for("editMessageText")[0]
        notice = [c for c in self.tg.find("sendMessage") if c["text"] == "⏹ Stopping the current task…"]
        self.assertEqual(len(notice), 1)
        self.assertEqual(edit["text"], "⏹ Stopped.")   # the notice is resolved, in place
        self.assertTrue(os.path.exists(f"{self.dir}/stopped/{OWNER}"))
        before = len(self.tg.calls)
        # the busy session's late answer, progress and file: dropped, and the calls still succeed
        self.assertTrue(p.ok("progress", chat=OWNER, text="📚 reading sources").startswith(self.DROPPED))
        self.assertTrue(p.ok("send", chat=OWNER, text="**Tea**: a 10-item history").startswith(self.DROPPED))
        f = os.path.join(tempfile.mkdtemp(), "notes.txt"); open(f, "w").write("x")
        self.assertTrue(p.ok("send_file", chat=OWNER, path=f).startswith(self.DROPPED))
        self.assertEqual(self.tg.calls[before:], [])   # nothing reached Telegram
        # the relay's own notices still go out
        n = len(self.tg.find("reply"))
        self.tg.push({"update_id": 3, **dm(OWNER, "/settings", mid=3)})
        self.tg.wait_for("reply", n + 1)
        self.assertTrue(self.replies()[-1].startswith("**Settings**"))
        # a new message is answered normally
        self.tg.push({"update_id": 4, **dm(OWNER, "just the short version?", mid=4)}); p.channel()
        self.assertFalse(os.path.exists(f"{self.dir}/stopped/{OWNER}"))
        self.assertIn("sent 1", p.ok("send", chat=OWNER, text="Tea came from China."))
        self.assertEqual(self.replies()[-1], "Tea came from China.")
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{OWNER}"))   # it answered the new request

    def test_stop_button_drops_late_reply_and_a_tap_lifts_it(self):
        p = self.start()
        self.tg.push({"update_id": 1, **dm(OWNER, "write a long essay")}); p.channel()
        self.tg.push({"update_id": 2, "stopped_message_generation": {"chat": {"id": OWNER, "type": "private"}}})
        self.assertEqual(p.channel()["meta"]["from"], "Stop button")
        self.assertTrue(p.ok("send", chat=OWNER, text="the essay, too late").startswith(self.DROPPED))
        self.assertTrue(p.ok("progress", chat=OWNER, text="still writing").startswith(self.DROPPED))
        self.assertEqual(self.replies(), [])   # no notice for the button, and nothing from the agent
        self.tg.push(tap(3, ANN, "Shorter", {"id": OWNER, "type": "private"})); p.channel()   # a tap is a new request
        self.assertIn("sent 1", p.ok("send", chat=OWNER, text="A short essay."))
        self.assertEqual(self.replies(), ["A short essay."])

    def test_stop_is_per_forum_topic(self):
        p = self.start()
        self.tg.push(gm(1, ANN, "@testbot long task", is_topic_message=True, message_thread_id=77),
                     gm(2, ANN, "@testbot other task", is_topic_message=True, message_thread_id=88))
        p.channel(); p.channel()
        self.tg.push(gm(3, ANN, "/stop@testbot", is_topic_message=True, message_thread_id=77))
        ev = p.channel(); self.assertEqual((ev["meta"]["command"], ev["meta"]["thread_id"]), ("stop", "77"))
        self.assertTrue(os.path.exists(f"{self.dir}/stopped/{GROUP}:77"))
        self.assertFalse(os.path.exists(f"{self.dir}/stopped/{GROUP}"))
        self.assertTrue(p.ok("send", chat=f"{GROUP}:77", text="late").startswith(self.DROPPED))
        self.assertIn("sent 1", p.ok("send", chat=f"{GROUP}:88", text="topic 88 answer"))
        self.assertEqual(self.replies()[-1], "topic 88 answer")
        self.assertFalse(os.path.exists(f"{self.dir}/typing/{GROUP}:88"))
        self.tg.push(gm(4, ANN, "@testbot try again", is_topic_message=True, message_thread_id=77)); p.channel()
        self.assertIn("sent 1", p.ok("send", chat=f"{GROUP}:77", text="here it is"))
        rm = self.tg.find("reply")[-1]
        self.assertEqual((reply_text(rm), rm["message_thread_id"]), ("here it is", "77"))

    def test_smart_mode_message_after_stop_is_answered(self):
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))
        p = self.start()
        self.tg.push(gm(1, EVE, "bot, summarize the whole thread please")); p.channel()
        self.tg.push(gm(2, ANN, "/stop@testbot")); p.channel()
        self.assertEqual(p.ok("claim", chat=GROUP, message_id=1), "nothing pending")   # the stopped request
        self.assertTrue(p.ok("send", chat=GROUP, text="the summary", reply_to_message_id=1).startswith(self.DROPPED))
        self.assertEqual(self.tg.find("setMessageReaction"), [])
        self.tg.push(gm(3, EVE, "bot, what time is the standup?")); p.channel()
        self.assertEqual(p.ok("claim", chat=GROUP, message_id=3), "claimed")
        self.assertIn("sent 1", p.ok("send", chat=GROUP, text="10:00", reply_to_message_id=3))
        sent = self.tg.find("reply")[-1]
        self.assertEqual((reply_text(sent), json.loads(sent["reply_parameters"])["message_id"]), ("10:00", 3))
        self.assertFalse(os.path.exists(f"{self.dir}/stopped/{GROUP}"))

    def test_stale_stop_expires(self):
        p = self.start(RELAY_STOP_TTL="0")
        self.tg.push({"update_id": 1, **dm(OWNER, "/stop")}); p.channel()
        self.assertIn("sent 1", p.ok("send", chat=OWNER, text="a later message"))
        self.assertFalse(os.path.exists(f"{self.dir}/stopped/{OWNER}"))


# ---------------------------------------------------------------- poller safety

class TestGroupPhotoAndDescription(Base):
    def test_groupphoto_always_asks_the_agent_with_context(self):
        p = self.start()
        self.tg.push(gm(1, EVE, "the coffee machine exploded again"), gm(2, ANN, "/groupphoto@testbot grid"))
        ev = p.channel()
        self.assertEqual((ev["meta"]["kind"], ev["meta"]["command"]), ("command", "groupphoto"))
        self.assertIn("coffee machine exploded", ev["meta"]["context"])
        self.tg.wait_for("reply"); self.assertIn("funny", self.sent()[-1])
        self.assertEqual(self.tg.find("setChatPhoto"), [])   # no generated grid any more

    def test_group_photo_is_a_png_or_jpeg_never_an_svg(self):
        # an SVG used to be rendered by a headless browser on the server: it's refused now, with a clear message
        d = tempfile.mkdtemp(); svg, png = os.path.join(d, "photo.svg"), os.path.join(d, "photo.png")
        open(svg, "w").write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512"/></svg>')
        open(png, "wb").write(b"\x89PNGfake")
        p = self.start(poll=False)
        r = p.tool("set_group_photo", chat=GROUP, path=svg)
        self.assertTrue(r["isError"]); self.assertIn("must be a PNG or JPEG", r["content"][0]["text"])
        self.assertEqual(self.tg.find("setChatPhoto"), [])
        self.assertEqual(p.ok("set_group_photo", chat=GROUP, path=png), "group photo set")
        self.assertIn(b"\x89PNGfake", self.tg.find("setChatPhoto")[0]["_multipart"])

    def test_set_group_photo_refuses_state_files_and_sets_description(self):
        p = self.start(poll=False)
        r = p.tool("set_group_photo", chat=GROUP, path=f"{self.dir}/access.json")
        self.assertTrue(r["isError"]); self.assertIn("refusing", r["content"][0]["text"])
        self.assertEqual(p.ok("set_group_description", chat=GROUP, text="x" * 300), "group description set")
        d = self.tg.find("setChatDescription")[0]
        self.assertEqual((d["chat_id"], len(d["description"])), (str(GROUP), 255))


class TestPollerSafety(Base):
    def test_lock_second_instance_never_polls(self):
        p1 = self.start(); self.assertTrue(self.tg.wait_for("getUpdates"))
        p2 = self.start(expect=None); self.assertIn("poll lock", p2.polling)
        ev = p2.channel(); self.assertEqual(ev["meta"]["kind"], "status"); self.assertIn("poll lock", ev["content"])
        self.assertIn("sent", p2.ok("send", chat=OWNER, text="x"))  # p2 still serves outbound tools
        self.assertEqual(open(f"{self.dir}/poll.lock").read().strip(), str(p1.p.pid))

    def test_relay_py_for_another_bot_does_not_block_polling(self):
        """A relay.py polling a different token (e.g. a real bot on the same machine) must not make this server outbound-only."""
        other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)", "relay.py"],
                                 env=dict(self.env, TELEGRAM_BOT_TOKEN="999:other-bot-token"))
        try:
            time.sleep(0.3); p = self.start()
            self.assertTrue(self.tg.wait_for("getUpdates"))
            self.assertFalse(any(m.get("method") == "notifications/claude/channel" and "already polling" in json.dumps(m) for m in p.msgs))
        finally:
            other.kill(); other.wait()

    def test_relay_py_for_same_bot_blocks_polling(self):
        twin = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)", "relay.py"], env=self.env)
        try:
            time.sleep(0.3); p = self.start(expect=None); self.assertIn("already polling", p.polling)
            ev = p.channel(); self.assertEqual(ev["meta"]["kind"], "status"); self.assertIn("already polling", ev["content"])
            time.sleep(0.5); self.assertEqual(self.tg.find("getUpdates"), [])
        finally:
            twin.kill(); twin.wait()

    def test_409_backoff_stops_polling(self):
        """In-process: the shared poller with sleep patched out; three 409s -> one status event, polling stops, lock released."""
        self.tg.fail["getUpdates"] = (409, "Conflict: terminated by other getUpdates request")
        env = self.env
        drop = lambda: [sys.modules.pop(m) for m in list(sys.modules) if m == "server" or m.startswith("server.")]
        sys.path.insert(0, ROOT)
        try:
            with mock.patch.dict(os.environ, env, clear=True):
                drop(); spec = importlib.util.spec_from_file_location("harness_server", SERVER)
                rm = importlib.util.module_from_spec(spec); spec.loader.exec_module(rm)
                out = []
                with mock.patch.object(rm, "write", out.append), mock.patch.object(rm.poller.time, "sleep", lambda s: None), \
                        mock.patch.object(rm.poller.telegram, "typing_loop", lambda: None):
                    self.assertTrue(rm.poller.acquire_lock())
                    t = threading.Thread(target=rm.poller.run, kwargs={"status": rm.status}, daemon=True); t.start(); t.join(10)
                self.assertFalse(t.is_alive())
                self.assertEqual(len(self.tg.find("getUpdates")), 3)
                self.assertEqual(len(out), 1); self.assertIn("409 Conflict", out[0]["params"]["content"])
                self.assertEqual(out[0]["params"]["meta"]["kind"], "status")
                self.assertIsNone(rm.poller._LOCK)   # released, so wait.sh reports RELAY_DOWN and start_polling can retry
                # the token is redacted from anything the server writes
                self.assertEqual(rm.red(f"x {FAKE_TOKEN} y"), "x *** y")
        finally:
            sys.path.remove(ROOT); drop(); sys.modules.pop("poller", None)


class TestSessionTools(Base):
    """The tools the bot's one session answers with: send, skip, progress and claim, straight to Telegram."""

    def setUp(self):
        super().setUp()
        self.p = self.start(poll=False)
        self.assertEqual(self.p.ok("router_setup", session_id="session_R"), "router set up")

    def test_reply_goes_to_telegram_fixed(self):
        out = self.p.ok("send", chat=GROUP, text="**News**\nShipped login • fixed search\nBUTTONS: A | B")
        self.assertIn("sent 1", out)
        rm = reply_text(self.tg.find("reply")[0])
        self.assertEqual(rm, "**News**\n\n- Shipped login\n- fixed search")
        self.assertEqual(self.tg.find("reply")[0]["chat_id"], str(GROUP))

    def test_skip_progress_and_claim(self):
        self.assertEqual(self.p.ok("skip", chat=OWNER), "skipped")
        self.assertTrue(self.p.tool("skip", chat="../x").get("isError"))
        self.p.ok("progress", chat=OWNER, text="🔍 searching")
        self.assertEqual(self.tg.find("sendMessage")[0]["text"], "⏳ 🔍 searching")
        self.assertFalse(self.p.tool("claim", chat=GROUP, message_id=5).get("isError"))

    def test_a_claimed_smart_mode_message_is_quoted(self):
        json.dump(dict(self.access, groups={str(GROUP): {"mode": "smart"}}), open(f"{self.dir}/access.json", "w"))
        self.p.ok("start_polling")
        self.tg.push(gm(1, EVE, "bot, is the build green?"), gm(2, ANN, "nice weather"))
        self.p.channel(); self.p.channel()
        self.assertEqual(self.p.ok("claim", chat=GROUP, message_id=1), "claimed")
        self.assertIn("sent 1", self.p.ok("send", chat=GROUP, text="It is ✅"))
        sent = self.tg.find("reply")[-1]
        self.assertEqual(reply_text(sent), "It is ✅")
        self.assertEqual(json.loads(sent["reply_parameters"])["message_id"], 1)
        self.assertEqual([int(x["message_id"]) for x in self.tg.find("setMessageReaction")], [1])


class TestInboxAndStartPolling(Base):
    """The default setup (Claude Code on the web): start_polling from the router, events into inbox.jsonl, wait.sh wakes it."""

    def setUp(self):
        super().setUp(); self.env.pop("RELAY_EVENTS")   # the default: inbox

    def inbox(self):
        try: return [json.loads(l) for l in open(f"{self.dir}/inbox.jsonl")]
        except FileNotFoundError: return []

    def until(self, pred, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            v = pred()
            if v: return v
            time.sleep(0.1)
        raise AssertionError("timeout")

    def test_no_polling_until_start_polling(self):
        p = self.start(poll=False); time.sleep(1)
        self.assertEqual(self.tg.find("getUpdates"), [])
        self.assertEqual(p.ok("start_polling"), "polling")
        self.assertTrue(self.tg.wait_for("getUpdates"))
        self.assertEqual(p.ok("start_polling"), "already polling")

    def test_events_go_to_inbox_unchanged(self):
        p = self.start(poll=False); p.ok("start_polling")
        self.tg.push({"update_id": 1, **dm(OWNER, "hello")})
        evs = self.until(self.inbox)
        self.assertEqual(evs, [{"chat_id": OWNER, "from": "Ann @ann", "message_id": 1, "text": "hello"}])
        p.no_channel(1)   # nothing pushed as a channel event in inbox mode

    def test_system_events_in_the_inbox_unchanged(self):
        """The exact JSON of the system events: the contract with every platform's router."""
        a = dict(self.access, dmPolicy="pairing"); json.dump(a, open(f"{self.dir}/access.json", "w"))
        p = self.start(poll=False); p.ok("start_polling")
        ann = {"id": OWNER, "first_name": "Ann", "username": "ann"}
        self.tg.push(
            {"update_id": 1, "my_chat_member": {"chat": {"id": -5, "type": "group", "title": "New"}, "from": ann,
                                                "old_chat_member": {"status": "left"}, "new_chat_member": {"status": "member"}}},
            {"update_id": 2, "my_chat_member": {"chat": {"id": -5, "type": "group", "title": "New"}, "from": ann,
                                                "old_chat_member": {"status": "member"}, "new_chat_member": {"status": "left"}}},
            {"update_id": 3, **dm(444, "hi", frm={"id": 444, "first_name": "Zed"})})
        evs = self.until(lambda: (lambda e: e if len(e) >= 3 else None)(self.inbox()))
        code = next(iter(json.load(open(f"{self.dir}/access.json"))["pending"]))
        self.assertEqual([json.dumps(e) for e in evs], [
            '{"group_added": -5, "group": "New", "added_by": "Ann"}',
            '{"group_removed": -5, "group": "New"}',
            '{"pairing_request": "%s", "from": "Zed"}' % code])

    def test_group_migrated_in_the_inbox_unchanged(self):
        json.dump(dict(self.access, groups={str(OLD): {"title": "Team"}}), open(f"{self.dir}/access.json", "w"))
        p = self.start(poll=False); p.ok("start_polling")
        self.tg.push(migrate_from(1), migrate_to(2), gm(3, ANN, "@testbot hi", chat=NEWG))
        evs = self.until(lambda: (lambda e: e if len(e) >= 2 else None)(self.inbox()))
        self.assertEqual(json.dumps(evs[0]), '{"group_migrated": -1004001, "old_chat_id": -4001, "group": "Team"}')
        self.assertEqual([e.get("text") for e in evs[1:]], ["@testbot hi"])   # one group_migrated for both service messages

    def test_status_notices_go_to_inbox(self):
        twin = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)", "relay.py"], env=self.env)
        try:
            time.sleep(0.3); p = self.start(poll=False)
            self.assertIn("already polling", p.ok("start_polling"))
            self.assertIn("already polling", self.until(self.inbox)[0]["status"])
        finally:
            twin.kill(); twin.wait()

    def test_reply_only_when_another_poller_serves_the_bot(self):
        """GrokBot: its poller holds the bot, so the MCP server offers only the reply tools, with no flags."""
        holder = subprocess.Popen([sys.executable, "-I", "-c",
                                   "import fcntl,sys,time; f=open(sys.argv[1],'a+'); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(60)",
                                   f"{self.dir}/poll.lock"])
        try:
            time.sleep(0.3); p = self.start(poll=False)
            names = {t["name"] for t in p.request("tools/list")["result"]["tools"]}
            self.assertNotIn("start_polling", names); self.assertIn("send", names)
            r = p.tool("start_polling"); self.assertNotEqual(r["content"][0]["text"], "polling")
            self.assertIn("sent 1", p.ok("send", chat=OWNER, text="hi"))
            self.assertEqual(self.tg.find("getUpdates"), [])
        finally:
            holder.kill(); holder.wait()


class TestOfficialClient(Base):
    """Handshake with the official MCP Python SDK client (skipped if `mcp` isn't installed)."""

    def test_sdk_client(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("mcp SDK not installed")
        self.tg.push({"update_id": 1, **dm(OWNER, "from sdk test", mid=9)})
        import anyio
        env = self.env; seen = []

        async def run():
            # The SDK drops notifications it has no type for (1.x logs "Failed to validate notification"; 2.x needs a
            # binding), so record the channel events from the raw stream, before the session sees them.
            params = StdioServerParameters(command=sys.executable, args=["-I", SERVER], env=env)
            async with stdio_client(params) as (r, w):
                tap_send, tap_recv = anyio.create_memory_object_stream(100)

                async def tap():
                    async with tap_send:
                        async for m in r:
                            if "notifications/claude/channel" in repr(m): seen.append(m)
                            await tap_send.send(m)
                async with anyio.create_task_group() as tg:
                    tg.start_soon(tap)
                    async with ClientSession(tap_recv, w) as s:
                        init = await s.initialize()
                        await s.call_tool("start_polling", {})
                        tools = await s.list_tools()
                        res = await s.call_tool("send", {"chat": OWNER, "text": "via sdk"})
                        for _ in range(50):
                            if any("from sdk test" in repr(m) for m in seen): break
                            await asyncio.sleep(0.1)
                    tg.cancel_scope.cancel()
                    return init, tools, res

        init, tools, res = asyncio.run(run())
        self.assertIn("claude/channel", init.capabilities.experimental)
        self.assertEqual({t.name for t in tools.tools}, {"send", "edit", "react", "send_file", "progress", "skip", "claim", "start_polling", "set_group_photo", "set_group_description", "fetch_image", "fetch_file",
                                 "router_setup"})
        self.assertFalse(getattr(res, "isError", None) or getattr(res, "is_error", None)); self.assertEqual(reply_text(self.tg.find("reply")[0]), "via sdk")
        self.assertTrue(any("from sdk test" in repr(m) for m in seen), seen)


if __name__ == "__main__":
    unittest.main()
