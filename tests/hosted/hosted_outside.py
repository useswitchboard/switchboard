"""The hosted server as its users meet it, as outside.py has the self-hosted one: a process of its own, reached over HTTP only.

    with World() as w:
        s = w.start()                                   # this checkout's server; w.start(root=...) runs another one's
        me = w.sign_in("claude", user=60, bot=4001)     # a whole sign-in, as the app and the person do it
        w.call(me, "router_setup", session_id="cse_1")

The server also reaches a database here, db.test. PostHog's address is one of w.posts."""
import json

import outside, signin
from inside import PUBLIC, http
from outside import ROOT, until

SECRET = "made-up-key-secret-for-tests-only"   # CLOUD_KEY_SECRET: seals the made-up saved state


class HostedServer(outside.Server):
    RUN = []

    def settings(self):
        return dict(WHATSAPP_API_BASE=self.world.wa.base, MANAGER_BOT_TOKEN=signin.MGR, CLOUD_STATE_DIR=self.dir, CLOUD_PUBLIC_URL=PUBLIC,
                    DATABASE_URL="postgresql://db.test/made-up", CLOUD_KEY_SECRET=SECRET)


class World(outside.World):
    def __init__(self): self.rows = {}; super().__init__()   # what the database holds

    def reached(self, host, path, headers, body):
        if host == "db.test": return 200, json.dumps(self.sql(**json.loads(body))).encode()
        return super().reached(host, path, headers, body)

    def start(self, root=ROOT, at=None, **env):
        """Start a server on the saved rows. One that is up already is replaced, as on a deploy: the new one asks it to
        save and stop taking requests, and only then is it ended."""
        old, s = self.up, HostedServer(self, root, at, env)
        self.servers.append(s); self.up = s
        if old: self.servers.remove(old); old.stop()
        return s

    def sql(self, query, params):
        """The snapshots table."""
        verb = query.split()[0]
        if verb == "INSERT": self.rows[params[0]] = params[1]
        elif verb == "DELETE": self.rows.pop(params[0], None)
        elif query.startswith("SELECT id"): return {"rows": [{"id": k} for k in self.rows if k.startswith(params[0].rstrip("%"))]}
        elif query.startswith("SELECT data"): return {"rows": [{"data": self.rows[k]} for k in params if k in self.rows]}
        elif verb != "CREATE": raise AssertionError(f"unexpected query {query}")
        return {}

    # ------------------------------------------------------------ an app signs in (signin.py has the steps)
    def sign_in(self, platform, user, bot):
        """A sign-in on Telegram: the person opens the manager bot from the page and creates the bot there."""
        lg = signin.open_page(self.up.base, platform, signin.register(self.up.base, platform, platform))
        self.say(1000, user, f"/start login_{lg['nonce']}")
        self.update(1000, managed_bot={"user": {"id": user, "first_name": "Ann"}, "bot": {"id": bot, "username": f"bot{bot}"}})
        me = dict(signin.finish(self.up.base, lg), user=user, bot=str(bot))
        until(lambda: f'"@bot{bot}"' in self.bots(me), f"bot {bot} to start")   # Telegram has said its name
        return me

    def sign_in_whatsapp(self, platform, key):
        """A sign-in on WhatsApp: the person pastes their agent's key and says hi, then sends the page's code and "yes"."""
        page = json.loads(http(self.up.base + "/whatsapp/key", {"key": key})[2])["page"]
        self.write(key, "hi")
        until(lambda: json.loads(http(self.up.base + f"/whatsapp/poll?page={page}")[2])["status"] == "connected", "the WhatsApp agent")
        lg = signin.open_page(self.up.base, platform, signin.register(self.up.base, platform, platform))
        self.write(key, lg["code"]); until(lambda: any("This code connects" in t for t in self.wrote(key)), "the question about the code")
        self.write(key, "yes")
        return dict(signin.finish(self.up.base, lg), key=key, bot="wa" + self.wa.keys[key].id)
