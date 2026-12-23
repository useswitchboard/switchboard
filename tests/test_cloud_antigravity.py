"""Switchboard Cloud with Antigravity, offline: its sign-in is told by its callback, on the computer and in the cloud, and a
chat runs the bot as Grok Build's does (test_cloud_grokbuild.py), with its own name, prompts and bell."""
import json, os, re, sys, time, unittest, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud_grokbuild as gb  # noqa: E402
from test_cloud_grokbot import wait_for  # noqa: E402

LOCAL_CB, CLOUD_CB = "https://antigravity.google/oauth-callback", "https://antigravity.google.com/oauth/callback"


class TestCloudAntigravity(unittest.TestCase):
    for _n in ("setUp", "tearDown", "manager", "message", "rpc", "call", "listen", "wait", "done"):
        locals()[_n] = getattr(gb.TestCloudGrokBuild, _n)
    path = "/mcp"

    def sign_in(self, cb=CLOUD_CB):
        saved, gb.GROK_CB = gb.GROK_CB, cb
        try: return gb.TestCloudGrokBuild.sign_in(self, "Antigravity", "antigravity-mark.svg")
        finally: gb.GROK_CB = saved

    def test_both_callbacks(self):
        for cb in (LOCAL_CB, CLOUD_CB):
            self.assertEqual(self.app.AUTH.platform(f"Bearer {self.sign_in(cb)}"), "antigravity")

    def test_end_to_end(self):
        self.tok = self.sign_in()
        wait_for(lambda: self.tg.by("3001", "setMyName") and self.tg.by("3001", "setMyProfilePhoto"), "its name and picture")
        self.assertEqual(self.tg.by("3001", "setMyName")[-1]["name"], "Antigravity")
        said = [self.rpc("initialize", {"protocolVersion": "2025-11-25"})["instructions"], json.dumps(self.rpc("tools/list")["tools"]),
                self.call("prompt", name="setup")[0]]
        self.assertTrue(self.call("listen")[0].startswith("NO_CHAT_ID"))
        out, cmd = self.listen(chat_id="otter7")
        self.assertTrue(out.startswith("LISTENING @bot3001\n"), out[:80]); said.append(out)
        for text in said:
            text = re.sub(r"(?m)^Getting one:.*$", "", text)   # the greeting names every agent
            for other in ("Grok", "cursor", "bc-", "{{", "AwaitShell", "subscribe_timer"): self.assertNotIn(other, text)
        self.assertIn("IsDaemon", out); self.assertNotIn(self.tok, out)
        self.assertEqual(self.t.status(), "Antigravity listening 🟢")

        p = self.wait(cmd); time.sleep(1.5); self.assertIsNone(p.poll())
        self.message("hello"); self.assertEqual(self.done(p), "WAKE")
        self.assertIn("hello", self.call("messages")[0]); self.assertEqual(self.call("messages")[0], "NO ACTIONS")
        self.assertTrue(self.call("send", bot="@bot3001", chat="52", text="Hi Ann!")[0].startswith("sent"))
        p = self.wait(cmd); self.message("/status"); time.sleep(1.2); self.assertIsNone(p.poll())
        self.assertIn("One Antigravity chat answers", json.dumps(self.tg.calls)); p.kill(); p.communicate()

        # one chat at a time, and a stop is told once
        self.assertEqual(json.loads(self.call("listen", chat_id="heron2")[0].split(" ", 1)[1])["session"], "an Antigravity chat")
        _, second = self.listen(chat_id="heron2", take_over=True)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(re.search(r"http://[^\"]+", cmd).group(0))
        self.t.last_poll = time.time() - 3600; self.t.watch = {"since": 0}
        self.t._watchdog_tick(); self.t._watchdog_tick()
        self.assertEqual(sum("Antigravity stopped listening" in m["text"] for m in self.tg.by("3001", "sendMessage")), 1)
        self.t.disconnect(); self.assertFalse(self.t.ready()); self.assertIsNone(self.t.antigravity.bell)

    def test_a_bell_is_its_own_sides(self):
        self.tok = self.sign_in(); _, cmd = self.listen(chat_id="otter7")
        url = re.search(r"http://[^\"]+", cmd).group(0)
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(url.replace("/antigravity/", "/grok-build/"))


if __name__ == "__main__": unittest.main()
