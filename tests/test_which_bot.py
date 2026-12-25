"""Which bot a call is for, by itself (server/connector/bot_tools.py resolve): no server, no sign-in. What a person sees of it
needs several bots, so a sign-in."""
import json, types, unittest

import inside


def bot(username=None, session=None):
    return types.SimpleNamespace(username=username, router_state=lambda sid: ("this" if sid == session else "free", None))


class TestWhichBot(unittest.TestCase):
    def setUp(self): self.tools = inside.load_app("cloud_app_which_bot").bot_tools

    def pick(self, bots, args=None, bound=None, running=None, name="send"):
        args = {} if args is None else args
        got = self.tools.resolve({"bots": bots}, args, bound, running or {}, name)
        self.assertNotIn("bot", args)   # taken out: no tool has it
        return got

    def test_the_one_it_names(self):
        running = {"1": bot("Ann_bot"), "2": bot("bob_bot"), "3": bot("eve_bot")}
        for want, bid in {"@Ann_bot": "1", "ann_bot": "1", "2": "2", " @BOB_BOT ": "2"}.items():
            with self.subTest(want): self.assertEqual(self.pick(["1", "2"], {"bot": want}, "1", running), (bid, None))
        for want in ("@eve_bot", "3", "nobody"):   # not theirs, whatever else they have
            with self.subTest(want):
                self.assertEqual(self.pick(["1"], {"bot": want}, "1", running), (None, "NOT_CONNECTED " + json.dumps({"bot": want})))
        self.assertEqual(self.pick(["4"], {"bot": "4"}), ("4", None))   # it doesn't run now

    def test_the_one_a_session_runs(self):
        running = {"1": bot("ann_bot"), "2": bot("bob_bot", session="s")}
        self.assertEqual(self.pick(["1", "2"], {"session_id": "s"}, "1", running, "router_setup"), ("2", None))
        self.assertEqual(self.pick(["1", "2"], {"session_id": "s"}, "1", running, "next_events"), ("1", None))   # setup only
        running["2"] = bot("bob_bot", session="grokbuild:bc-1")   # a Grok Build chat sets up with listen
        self.assertEqual(self.pick(["1", "2"], {"chat_id": "bc-1"}, "1", running, "listen"), ("2", None))
        self.assertEqual(self.pick(["1", "2"], {}, None, running, "listen"), (None, None))

    def test_the_last_one_used(self):
        self.assertEqual(self.pick(["1", "2"], bound="2"), ("2", None))
        self.assertEqual(self.pick(["1", "2"], bound="3"), (None, None))   # not theirs (any more)

    def test_the_only_one(self):
        self.assertEqual(self.pick(["1"]), ("1", None))
        self.assertEqual(self.pick([]), (None, "NO_BOT"))
        self.assertEqual(self.pick(["1", "2"]), (None, None))   # which one, whoever asked has to say


if __name__ == "__main__": unittest.main()
