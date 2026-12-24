"""A bot that polls (test_telegram_polling.py), on the hosted server: it isn't how the bots here get their messages, and the manager
bot can hand it a new token."""
import json, os, sys, time, unittest

import hosted_setups, inside
from inside import _post
from setups import BOT, OWNER

TOKEN = f"{BOT}:token-of-{BOT}"


def wait_for(cond, what): return inside.wait_for(cond, what, timeout=40)   # a busy computer is slow


class TestCloudTelegramPolling(hosted_setups.OneBot, unittest.TestCase):
    def test_the_hosted_servers_bots_have_a_webhook(self):
        self.assertEqual(self.app.TELEGRAM, "webhook"); self.set_up()
        self.assertEqual(self.tg.by(BOT, "getUpdates"), []); self.assertTrue(self.tg.by(BOT, "setWebhook"))

    def test_a_new_token(self):
        self.app.TELEGRAM, lines, sent = "poll", [], []; self.app.log = lambda *a: lines.append(" ".join(map(str, a)))
        poll = sys.modules["server.apps.telegram.poll"]; poll.RETRY_S = poll.AGAIN_S = 0.2
        def dm(uid, text):
            self.n += 1; sent.append({"update_id": self.n, "message": {"message_id": self.n, "date": int(time.time()), "text": text,
                                      "chat": {"id": uid, "type": "private"}, "from": {"id": uid, "first_name": "U"}}}); self.tg.push(BOT, sent[-1])
        def got(*texts):
            def read():
                if not os.path.exists(t.R.tools.INBOX): return []
                with open(t.R.tools.INBOX) as f: return [json.loads(line).get("text") for line in f]
            wait_for(lambda: read() == list(texts), f"the agent to get {texts}")
        self.dm = dm; self.managed_bot(OWNER); wait_for(lambda: BOT in self.app.BOTS and self.app.BOTS[BOT].username, "the bot"); t = self.app.BOTS[BOT]
        self.addCleanup(t.stop); self.call(self.login(OWNER), "router_setup", session_id="session_A"); dm(OWNER, "one"); got("one")
        new = f"{BOT}:rotated"; self.tg.current[BOT] = new
        def refused():
            _post(f"http://127.0.0.1:{self.tg.server_address[1]}/bot{new}/getUpdates"); return [x for x in lines if "doesn't accept this bot's token" in x]
        wait_for(refused, "the old token to be refused"); poll.RETRY_S = 3600; n = t.poller._fails; wait_for(lambda: t.poller._fails > n, "the long wait")
        self.managed_bot(OWNER)   # Telegram tells the manager bot: the server fetches the new one, and doesn't wait any longer
        dm(OWNER, "two"); got("one", "two")
        first = next(p for p in self.tg.with_token(new, "getUpdates") if p.get("timeout") == str(poll.HOLD_S))
        self.assertEqual(int(first["offset"]), sent[-2]["update_id"] + 1)   # from where the old one was
        self.assertEqual(self.tg.by(BOT, "setWebhook"), [])


if __name__ == "__main__":
    unittest.main()
