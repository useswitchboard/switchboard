"""WhatsApp: a message that can't be handed to the agent right now is handed over later, once and in its order (SWI-106).
Only an agent that messages are pushed to (Grok Bot's routine) can be out of reach: the others fetch theirs."""
import json, re, time, unittest

import setups
from fake_whatsapp import FakeWhatsApp
from inside import Routine, _until


class TestDelivery(setups.WebServer, unittest.TestCase):
    def setUp(self):
        self.wa = FakeWhatsApp(hold=0.1, rate_limits=False); self.addCleanup(self.wa.shutdown)
        self.ENV = {"WHATSAPP_API_BASE": self.wa.base, "CLOUD_KEY_SECRET": "a-test-secret-of-32-characters!!", "RELAY_TIME_SCALE": "0.01"}
        super().setUp(); self.key = self.wa.agent(777, name="Ann"); self.router = Routine(); self.addCleanup(self.router.shutdown)
        self.t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); self.t.R.router.setup("session_A")
        self.wa.say(self.key, "first"); _until(self.first_is_in)   # not only its owner, whom the bot has a moment earlier: it would reach the routine of grok()

    def first_is_in(self):
        """Whether the agent has "first"."""
        try:
            with open(self.t.R.tools.INBOX, encoding="utf-8") as f: return '"first"' in f.read()
        except FileNotFoundError: return False

    def grok(self, t=None):
        """The bot is a Grok Bot's: each message is posted to its routine."""
        t = t or self.t; t.agent = "Grok Bot"; P = t.grok.P; P.OWN, P.WEBHOOK, P.SECRET = True, self.router.url, "k"; t.R.events.set_emit(P.deliver)

    def says(self, *texts):
        """In one batch."""
        with self.wa.cv: [self.wa.say(self.key, x) for x in texts]

    def tried(self, since=0):
        """What the routine was posted, each message once per post."""
        return [x for _, b in list(self.router.posts)[since:] for x in dict.fromkeys(re.findall(r'"text": "([^"]*)"', json.loads(b)["answer"]))]

    def fault(self): self.router.status = 503

    def works_again(self, *texts):
        """The routine answers again. What it then gets is exactly this."""
        _until(lambda: len(self.router.posts) >= 3); n = len(self.router.posts); self.router.status = 200
        _until(lambda: texts[-1] in self.tried(n)); time.sleep(.5); self.assertEqual(self.tried(n), list(texts))

    def test_a_message_arrives_once_the_agent_can_be_reached(self):
        self.grok(); self.fault(); self.says("one"); _until(lambda: len(self.tried()) > 3); self.works_again("one")

    def test_later_messages_wait_behind_it(self):
        self.grok(); self.fault(); self.says("one", "two"); _until(lambda: self.tried()); self.says("three"); self.works_again("one", "two", "three")

    def test_each_is_reported_delivered_once_and_only_then(self):
        said = []; self.t.R.events.OBSERVER = lambda kind, d: said.append((kind, d["text"]))
        self.grok(); self.fault(); self.says("one", "two"); _until(lambda: len(said) >= 2); self.assertEqual(set(said), {("undelivered", "one")})
        self.works_again("one", "two"); self.assertEqual([x for x in said if x[0] == "emitted"], [("emitted", "one"), ("emitted", "two")])

    def test_an_approval_given_meanwhile_arrives_as_one(self):
        """Its question is used up by the first try."""
        self.grok(); self.t.Wa.set_choices("777", ["✅ Approve", "❌ Deny"], True); self.fault(); self.says("yes"); self.works_again("[approval] ✅ Approve")

    def test_a_retry_doesnt_count_as_one_more_open_message(self):
        n = self.t.R.replies._pending("777"); self.grok(); self.fault(); self.says("one"); _until(lambda: len(self.tried()) > 6)
        self.assertEqual(self.t.R.replies._pending("777"), n + 1); self.works_again("one")

    def test_commands_are_answered_meanwhile(self):
        self.grok(); self.fault(); self.says("one"); _until(lambda: self.tried()); self.says("/help")
        _until(lambda: any("_Commands_" in m["text"]["body"] for m in self.wa.sent(self.key) if m.get("type") == "text")); self.works_again("one")

    def test_help_has_the_way_to_support(self):
        self.t.support_fn = lambda: "manager_bot"; self.grok(); self.says("/help")
        _until(lambda: any(m["text"]["body"].endswith("💬 I need help: https://t.me/manager_bot?start=help_wa777") for m in self.wa.sent(self.key) if m.get("type") == "text"))

    def test_new_and_stop_also_drop_what_waits(self):
        for cmd in ("/new", "/stop"):
            with self.subTest(cmd):
                self.grok(); self.fault(); self.says("one"); _until(lambda: self.t.Wa._read("unsent", "777", [])); self.says(cmd)
                _until(lambda: not self.t.Wa._read("unsent", "777", [])); self.router.status = 200; time.sleep(.3); n = len(self.router.posts); time.sleep(.5)
                self.assertNotIn("one", self.tried(n))

    def test_it_survives_a_restart(self):
        self.grok(); self.fault(); self.says("one"); _until(lambda: self.t.Wa._read("unsent", "777", [])); self.t.stop(); time.sleep(.3)
        self.app.BOTS.pop("wa777"); self.router.status = 200; self.router.posts.clear()
        t = self.app.start_whatsapp_bot("wa777", keys=[self.key]); self.grok(t); _until(lambda: "one" in self.tried() + self.inbox(t))

    def inbox(self, t): return re.findall(r'"text": "([^"]*)"', open(t.W.INBOX).read())

    def test_after_a_day_it_is_given_up(self):
        """As Telegram does. The next message goes out."""
        self.grok(); self.fault(); self.says("one"); _until(lambda: self.t.Wa._read("unsent", "777", []))
        q = self.t.Wa._read("unsent", "777", []); self.t.stop(); time.sleep(.5)
        self.t.Wa._write("unsent", "777", [dict(q[0], at=time.time() - 25 * 3600)]); self.router.posts.clear(); self.router.status = 200
        self.assertFalse(self.t.H.send_unsent("777")); self.assertEqual((self.tried(), self.t.Wa._read("unsent", "777", [])), ([], []))

    def test_one_message_that_fails_doesnt_cost_the_next_ones(self):
        """Any agent: WhatsApp refuses the answer to /help, and the rest of that batch still arrives."""
        self.wa.fail_next("POST", "/messages", 400, 100); self.says("/help", "two", "three")
        _until(lambda: {"two", "three"} <= set(self.inbox(self.t)))


if __name__ == "__main__": unittest.main()
