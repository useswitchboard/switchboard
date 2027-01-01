"""What the web server (server/app.py) asks `accounts` and `saving`, with answers of this file's own instead of the hosted ones:
the web server needs nothing else to know who calls, which bot a call is for, and what to keep."""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from http.client import HTTPConnection
from unittest import mock

import inside, setups
from setups import _until, BOT, OWNER

KEY = {"Authorization": "Bearer the-key", "Content-Type": "application/json"}
ASKING = {"Accept": "text/html"}   # a person in a browser


class Answers:
    """What answers a call instead of a bot: it says what it was asked."""
    def call_tool(self, name, args, ping, platform): return json.dumps([name, args, platform], sort_keys=True)
    def tools(self, platform): return []
    def log(self, *a): pass
    def describe(self, e): return str(e)
    def redact(self, s): return s


class Accounts:
    """One caller, whoever has the key, and one bot."""
    def __init__(self, bot_tools, running): self.resolve, self.running, self.asked, self.starts = bot_tools.resolve, running, [], 0

    def caller(self, door, headers):
        if headers.get("Authorization") != KEY["Authorization"]: return None
        return {"id": "one", "user": "one", "bots": [BOT], "platform": "muse" if door == "/muse" else "claude"}
    def refuse(self, h, path, body): h._send(401, f"refused {path}".encode())
    def which_bot(self, caller, name, args, session=None):
        if name in ("bots", "new-bot"): return None, "one bot runs here"
        if name == "add_bot": return None, Answers()
        self.asked.append((caller["platform"], name, session))
        return self.resolve(caller, args, None, self.running, name)
    def look_first(self, h, path, query, body=b""):
        if path != "/first": return False
        h._send(200, f"{h.command} {query} {body.decode()}".encode()); return True
    def other_address(self, h, path, query, body=b""):
        if path != "/other": return False
        h._send(200, f"{h.command} {query} {body.decode()}".encode()); return True
    def setup_words(self):
        return {"CONNECTOR": "<the address>", "CLAUDE_ADD_LINK": "<how to add it>", "MANAGER": "<nobody>", "PROVIDER": "the-connection"}
    def start_bots(self): self.starts += 1
    def fit_out(self, t): t.agent_fn, t.creator_fn, t.on_ready = lambda: "Claude", lambda: OWNER, lambda t, told: None


class TestTheWebServer(setups.WebServer, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.accounts = Accounts(self.app.bot_tools, self.app.BOTS); self.app.hand_in(self.accounts, self.saving)
        self.app.start_telegram_bot(BOT, f"{BOT}:made-up")

    def ask(self, path, body=None, headers=KEY):
        code, _, got = inside.http(self.base + path, body, headers=headers)
        return code, got.decode()

    def tool(self, name, **args):
        code, got = self.ask("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        self.assertEqual(code, 200, got)
        return json.loads(got if got.startswith("{") else got.split("data: ")[1])["result"]["content"][0]["text"]

    def test_starting_and_stopping(self):
        t = self.app.BOTS[BOT]; self.assertEqual(self.app.TELEGRAM, "webhook")   # for a start that says nothing
        self.assertEqual((t.username, t.agent, t.owner()), (f"bot{BOT}", "Claude", str(OWNER)))   # what fit_out gave it, from the start
        self.assertIs(self.app.start_telegram_bot(BOT, lambda: self.fail("it runs: nobody needs its token")), t)
        self.assertEqual(t.R.identity.platform(), "claude"); self.assertEqual(len(self.tg.by(BOT, "setWebhook")), 1)
        self.app.stop_bot(BOT); self.assertEqual((t.stopped, self.app.BOTS), (True, {})); self.assertTrue(self.tg.by(BOT, "deleteWebhook"))   # Telegram keeps what comes
        self.app.start_telegram_bot(BOT, lambda: f"{BOT}:made-up"); self.assertEqual(self.app.BOTS[BOT].owner(), str(OWNER))   # its state is still there
        self.app.bring_back(); self.assertEqual(self.accounts.starts, 1)   # which bots a server starts, it asks too

    def test_a_forgotten_bot_leaves_nothing(self):
        """Also when one of its threads goes on saving: nothing comes back, and the next bot with this id starts with a dir of its own."""
        old = self.app.BOTS[BOT]; _until(lambda: not old.setup_done.is_alive()); where, saves = old.dir, 0
        on, late = [True], [lambda: old.R.access.save({"owner": "made-up"}), lambda: old.R.state.write_json("x.json", {}), lambda: os.makedirs(old.R.config.TYP, exist_ok=True),
                            lambda: open(old.R.tools.INBOX, "a").close(), lambda: old.R.messenger.mark_typing("1")]
        def busy(save):
            nonlocal saves
            while on[0]:
                try: save(); saves += 1
                except OSError: pass
        threads = [threading.Thread(target=busy, args=(s,), daemon=True) for s in late]; [x.start() for x in threads]; _until(lambda: saves > 200)
        self.app.stop_bot(BOT, forget=True); self.assertTrue(old.stopped); self.assertFalse(os.path.isdir(where))
        new = self.app.start_telegram_bot(BOT, f"{BOT}:made-up"); time.sleep(.3); on[0] = False; [x.join() for x in threads]
        self.assertFalse(os.path.isdir(where)); self.assertNotEqual(new.dir, where); self.assertEqual(new.owner(), str(OWNER)); self.assertFalse(os.path.exists(new.R.state.path("x.json")))
        self.assertEqual([d for d in os.listdir(os.path.dirname(where)) if ".gone-" in d], [])
        self.app.stop_bot(BOT); self.assertEqual(self.app.start_telegram_bot(BOT, f"{BOT}:made-up").dir, new.dir)   # it stays this one's
        self.app.stop_bot("../x", forget=True); self.assertTrue(os.path.isdir(new.dir))   # no id of a bot

    def test_a_bot_that_is_given_nothing(self):
        self.app.stop_bot(BOT)
        with mock.patch.object(self.accounts, "fit_out", lambda t: None): t = self.app.start_telegram_bot(BOT, f"{BOT}:made-up")
        self.assertEqual((t.username, t.agent), (f"bot{BOT}", None))   # it runs, for no agent yet

    def test_what_is_saved(self):
        t, bot = self.app.BOTS[BOT], f"bot:{BOT}"
        self.assertEqual(self.saving.asked[0], ("restore", bot))   # before it starts
        for keep, name in ((t.keep_state, bot), (self.app.EVENTS.save, "cloud")):
            self.saving.asked.clear(); keep(); self.assertEqual(self.saving.asked, [("save_now", name)])
        self.app.stop_bot(BOT); self.saving.usable = False   # what's saved can't be used: the bot stays off, and so does the server
        self.assertIsNone(self.app.start_telegram_bot(BOT, f"{BOT}:made-up")); self.assertEqual(self.app.BOTS, {})
        self.assertIsNone(self.app.start_whatsapp_bot("wa1", keys=["made-up"])); self.assertEqual(self.app.BOTS, {})
        self.assertRaises(SystemExit, self.app.bring_back); self.assertEqual(self.accounts.starts, 0)

    def test_what_is_brought_back_is_used(self):
        """ChatGPT's subscriptions are read once the saved state is back, not only when the server's code is loaded."""
        sub = {"grant": "one", "bot": BOT, "url": "https://8.8.8.8/hook", "exp": None}
        def restore(folder, name):
            if name == "cloud":
                with open(self.app.EVENTS.path, "w") as f: json.dump({"sub_kept": sub}, f)
            return True
        self.saving.restore = restore; self.app.bring_back(); self.assertEqual(self.app.EVENTS.subs, {"sub_kept": sub})

    def test_it_loads_from_any_folder(self):
        """As a program (python3 server/app.py) only the file's own folder is on Python's path: it adds the one above."""
        code = f"import runpy, sys; sys.path[:] = [p for p in sys.path if p not in ('', {inside.ROOT!r})]; runpy.run_path({os.path.join(inside.ROOT, 'server', 'app.py')!r})"
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        p = subprocess.run([sys.executable, "-c", code], cwd=tempfile.gettempdir(), env=env, capture_output=True, text=True, timeout=60); self.assertEqual(p.returncode, 0, p.stderr)

    def test_who_calls(self):
        for path in ("/mcp", "/muse/status"):
            with self.subTest(path):
                self.assertEqual(self.ask(path, {}, {}), (401, f"refused {path}"))
                self.assertNotEqual(self.ask(path, {})[0], 401)
        # only a Muse that may call sends a large file: anyone else is refused by its length, before it's sent
        big = b"x" * (self.app.SMALL_BODY + 1)
        c = HTTPConnection(self.base.split("//")[1], timeout=10); self.addCleanup(c.close)
        c.putrequest("POST", "/muse/status"); c.putheader("Content-Length", str(len(big))); c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        self.assertEqual(self.ask("/muse/status", {"file": {"name": "a.bin", "data": "A" * len(big)}})[0], 200)   # read
        self.assertEqual(self.ask("/muse/status", b"x" * 1000)[0], 400)   # read, and it isn't JSON
        self.assertEqual(self.ask("/muse/status", big)[0], 413)   # large, and not a file

    def test_which_bot(self):
        self.assertEqual(self.tool("bots"), "one bot runs here")
        self.assertEqual(self.tool("react", chat="1", bot="@nope"), 'NOT_CONNECTED {"bot": "@nope"}')
        self.assertTrue(self.tool("router_setup", session_id="session_A", bot=f"@bot{BOT}").startswith(f"RUNNING @bot{BOT}"))
        self.assertEqual(self.accounts.asked, [("claude", "react", None), ("claude", "router_setup", None)])
        self.assertEqual(self.ask("/muse/new-bot", {})[1], '{"out": "one bot runs here"}')
        self.assertEqual(self.ask("/muse/status", {"bot": "@nope"})[1], json.dumps({"error": 'NOT_CONNECTED {"bot": "@nope"}'}))
        self.assertIn(f"bot{BOT}", self.ask("/muse/status", {"bot": f"@bot{BOT}"})[1])

    def test_a_start_that_sets_no_steps(self):
        """Every tool also takes llm_model, never required, and it's taken out of a call before a tool sees it."""
        tools = json.loads(self.ask("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1])["result"]["tools"]
        self.assertIn("bots", [t["name"] for t in tools])
        self.assertEqual([t["name"] for t in tools if list(t["inputSchema"]["properties"])[-1] != "llm_model" or "llm_model" in t["inputSchema"].get("required", [])], [])
        self.assertEqual(self.tool("add_bot", llm_model="made-up", request="r"), '["add_bot", {"request": "r"}, "claude"]')

    def test_other_addresses(self):
        for path, answer in {"/first": "a=1", "/other": "a=1"}.items():
            with self.subTest(path):
                self.assertEqual(self.ask(path + "?a=1"), (200, f"GET {answer} "))
                self.assertEqual(self.ask(path + "?a=1", b"hi"), (200, f"POST {answer} hi"))
        for path in ("/authorize", "/claude", "/register", "/.well-known/oauth-authorization-server"):   # the hosted server's
            with self.subTest(path):
                self.assertEqual((self.ask(path, headers=ASKING), self.ask(path, b"{}")), ((404, ""), (404, "")))

    def test_what_the_setup_pages_say(self):
        page = self.ask("/setup.md")[1]
        for words in ("<the address>", "<how to add it>", "<nobody>"): self.assertIn(words, page)
        self.assertIn("the-connection", self.ask("/setup-muse.md")[1])
        self.assertNotIn("{{", page)


if __name__ == "__main__": unittest.main()
