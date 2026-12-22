"""Claude Duet waits for messages itself, on MCP tasks (protocol 2026-07-28, server/connector/tasks.py): next_events
comes back as a task that completes with the ANSWER block when messages arrive, or NO ACTIONS after CLOUD_TASK_RENEW_S.
No waker session. Only Duet's client (claude-code …-ccs, offering tasks) is answered on the new protocol."""
import json, os, sys, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_cloud as T   # noqa: E402
import test_cloud_duet as D   # noqa: E402

DUET = {"name": "claude-code", "version": "2.1.355-ccs.sha8cc60d526e53"}
CODE = {"name": "claude-code", "version": "2.1.354"}


class TestDuetTasks(unittest.TestCase):
    # the Duet tests' server, sign-in and helpers (not their tests)
    tearDown, mgr, login, call, dm, move_here = (D.TestDuet.tearDown, D.TestDuet.mgr, D.TestDuet.login, D.TestDuet.call,
                                                  D.TestDuet.dm, D.TestDuet.move_here)

    def setUp(self):
        D.TestDuet.setUp(self)
        os.environ["CLOUD_TASK_RENEW_S"] = "2"

    def rpc(self, tok, method, params=None, client=DUET, tasks=True):
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": client,
                "io.modelcontextprotocol/clientCapabilities": {"extensions": {"io.modelcontextprotocol/tasks": {}} if tasks else {}}}
        body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": {**(params or {}), "_meta": meta}}
        code, _, raw = T._post(f"{self.base}/mcp", json.dumps(body).encode(),
                               {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
        self.assertEqual(code, 200, raw)
        text = raw.decode()
        return json.loads(text if text.startswith("{") else [l for l in text.splitlines() if l.startswith("data: ")][-1][6:])

    def tool(self, tok, name, args):
        return self.rpc(tok, "tools/call", {"name": name, "arguments": args})["result"]

    def until_done(self, tok, tid, within=8):
        end = time.time() + within
        while time.time() < end:
            v = self.rpc(tok, "tasks/get", {"taskId": tid})["result"]
            if v["status"] != "working": return v
            time.sleep(0.2)
        self.fail(f"task {tid} still working after {within} s")

    def text(self, v):
        return v["result"]["content"][0]["text"]

    def test_only_duets_client_is_answered_on_the_new_protocol(self):
        tok = self.login()
        for client, tasks in ((CODE, True), (DUET, False)):   # a Claude Code session; Duet without tasks
            r = self.rpc(tok, "server/discover", client=client, tasks=tasks)
            self.assertEqual(r["error"]["code"], -32601, r)   # so it keeps initialize (2025-11-25), as today
        r = self.rpc(tok, "server/discover")["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertEqual(r["supportedVersions"][0], "2026-07-28")
        self.assertIn("io.modelcontextprotocol/tasks", r["capabilities"]["extensions"])
        tools = self.rpc(tok, "tools/list")["result"]
        self.assertEqual(tools["resultType"], "complete")
        self.assertIn("next_events", {t["name"] for t in tools["tools"]})
        os.environ["CLOUD_TASKS"] = "off"
        self.assertEqual(self.rpc(tok, "server/discover")["error"]["code"], -32601)

    def test_duet_waits_on_its_own_task_with_no_waker(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        out = self.tool(tok, "router_setup", {"session_id": "duet", "agent": "duet", "tasks": False})
        self.assertEqual(out["resultType"], "complete")
        text = out["content"][0]["text"]
        self.assertTrue(text.startswith("RUNNING @bot4001\nDuet mode is on, and you wait for messages yourself"), text)
        self.assertNotIn("SWITCHBOARD WAKER", text)   # no waker card
        self.assertTrue(t.duet_tasks()); self.assertFalse(t.waiting_for_waker())
        texts = lambda: [m["text"] for m in self.tg.by("4001", "sendMessage")]
        T._until(lambda: any(x.startswith("🟢 I'm ready. Claude Duet is listening") for x in texts()))   # ready at once
        self.assertFalse(any("waker card" in x for x in texts()))   # never asked to start a waker

        # a wait: a task at once, completed with the ANSWER block when a message arrives
        task = self.tool(tok, "next_events", {"bot": "@bot4001"})
        self.assertEqual((task["resultType"], task["status"], task["pollIntervalMs"]), ("task", "working", 1000))
        self.assertIn("End your turn now", task["_meta"]["io.modelcontextprotocol/model-immediate-response"])
        self.assertEqual(self.rpc(tok, "tasks/get", {"taskId": task["taskId"]})["result"]["status"], "working")
        T._until(lambda: time.time() - t.last_poll < 2)   # the wait counts as listening (the watchdog)
        self.dm(t, 1, "what's 2+2?")
        v = self.until_done(tok, task["taskId"])
        self.assertEqual(v["status"], "completed"); self.assertEqual(v["result"]["resultType"], "complete")
        self.assertIn("\nANSWER\n", self.text(v)); self.assertIn("what's 2+2?", self.text(v))
        sent = self.tool(tok, "send", {"bot": "@bot4001", "chat": "60", "text": "4"})
        self.assertEqual(sent["resultType"], "complete"); self.assertTrue(sent["content"][0]["text"].startswith("sent"))

        # nothing new: the task completes with NO ACTIONS after CLOUD_TASK_RENEW_S, and Duet waits again
        task = self.tool(tok, "next_events", {"bot": "@bot4001"})
        self.assertEqual(self.text(self.until_done(tok, task["taskId"])), "NO ACTIONS")

        # a newer wait supersedes the older one, which takes no messages
        a = self.tool(tok, "next_events", {"bot": "@bot4001"}); time.sleep(0.3)
        b = self.tool(tok, "next_events", {"bot": "@bot4001"})
        self.assertTrue(self.text(self.until_done(tok, a["taskId"])).startswith("SUPERSEDED"))
        # tasks/cancel ends a wait without taking messages: the next wait gets them
        self.assertEqual(self.rpc(tok, "tasks/cancel", {"taskId": b["taskId"]})["result"]["status"], "cancelled")
        self.dm(t, 2, "double it")
        time.sleep(0.5)
        c = self.tool(tok, "next_events", {"bot": "@bot4001"})
        self.assertIn("double it", self.text(self.until_done(tok, c["taskId"])))
        self.assertEqual(self.rpc(tok, "tasks/get", {"taskId": b["taskId"]})["result"]["status"], "cancelled")

        # after a restart a task id is unknown: it completes at once, and Duet waits again
        v = self.rpc(tok, "tasks/get", {"taskId": "gone"})["result"]
        self.assertEqual(v["status"], "completed"); self.assertTrue(self.text(v).startswith("RESTARTED"))
        self.assertEqual(self.rpc(tok, "tasks/cancel", {"taskId": "gone"})["error"]["code"], -32602)

        # a waker still running from before retires
        self.assertTrue(self.call(tok, "wake_duet", {}).startswith("NOT_DUET "))

    def test_messages_nobody_collected_go_to_the_next_wait_once(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        self.tool(tok, "router_setup", {"session_id": "duet", "agent": "duet"})
        a = self.tool(tok, "next_events", {"bot": "@bot4001"})
        self.dm(t, 1, "are you there?")
        T._until(lambda: t._held_answer())   # taken, and the poller has gone quiet
        from server.connector import tasks
        old = dict(tasks._tasks); tasks._tasks.clear()   # a restart: the task is gone, the bot's state is not
        self.assertTrue(self.text(self.rpc(tok, "tasks/get", {"taskId": a["taskId"]})["result"]).startswith("RESTARTED"))
        b = self.tool(tok, "next_events", {"bot": "@bot4001"})
        T._until(lambda: tasks._tasks[b["taskId"]]["status"] == "completed")
        tasks._tasks.update(old)
        got = [self.text(self.until_done(tok, x["taskId"])) for x in (b, a, b)]
        self.assertIn("are you there?", got[0])
        self.assertTrue(got[1].startswith("SUPERSEDED"), got[1])   # the first wait, collected late: never twice
        self.assertEqual(got[2], got[0])   # the same task polled again keeps its answer
        c = self.tool(tok, "next_events", {"bot": "@bot4001"})
        self.assertEqual(self.text(self.until_done(tok, c["taskId"])), "NO ACTIONS")

    def test_a_quiet_poller_is_logged(self):
        from server.connector import tasks
        old, tasks.QUIET_S = tasks.QUIET_S, 0.3
        self.addCleanup(setattr, tasks, "QUIET_S", old)
        lines = []
        tid = tasks.start("g", lambda: "NO ACTIONS", log=lines.append)["taskId"]
        time.sleep(0.8)
        self.assertEqual(len(lines), 1, lines); self.assertIn("result not collected", lines[0])
        self.assertEqual(self.text(tasks.get("g", tid)), "NO ACTIONS")   # late, but still there
        self.assertEqual(len(lines), 2, lines); self.assertIn("polled again after", lines[1])
        tid = tasks.start("g", lambda: "NO ACTIONS", log=lines.append)["taskId"]
        time.sleep(0.1); tasks.get("g", tid); time.sleep(0.5)
        self.assertEqual(len(lines), 2, lines)   # collected in time: nothing to say

    def test_a_duet_without_tasks_keeps_its_waker(self):
        tok = self.login(); t = self.app.BOTS["4001"]
        out = self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet", "tasks": True})   # not the model's say
        self.assertIn("SWITCHBOARD WAKER", out); self.assertFalse(t.duet_tasks()); self.assertTrue(t.waiting_for_waker())
        # set up with tasks once, then again without (an older client): back to the waker
        self.tool(tok, "router_setup", {"session_id": "duet", "agent": "duet"}); self.assertTrue(t.duet_tasks())
        self.call(tok, "router_setup", {"session_id": "duet", "agent": "duet"}); self.assertFalse(t.duet_tasks())
        # a Claude Code session takes the bot over: its next_events is the usual long-poll, never a task
        self.move_here(tok, "session_B")
        out = self.tool(tok, "next_events", {"bot": "@bot4001", "wait_s": 1})
        self.assertEqual(out["resultType"], "complete"); self.assertNotIn("taskId", out)


if __name__ == "__main__":
    unittest.main()
