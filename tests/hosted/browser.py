"""The sign-in page in a real browser: each way to sign in, as a person does it, on a desktop and on a phone.

    python -m pip install -r tests/hosted/requirements-browser.txt
    python -m playwright install --only-shell chromium           # once: the browser

    python tests/hosted/browser.py                                      # everything, about two minutes
    python tests/hosted/browser.py Phone                                # only the phone
    python tests/hosted/browser.py Desktop.test_whatsapp_with_a_key     # one test

The server runs in this process, between the fake Telegram and the fake WhatsApp (setups.py). The browser opens its real
page, and the test does what the person does elsewhere: in Telegram, in WhatsApp and in the app that asked (signin.py).

Whatever the page does, a test fails on a JavaScript error, on an answer from the server that isn't expected, and on a request
to anywhere but this computer. Two kinds of address are elsewhere and still expected: Telegram, in a tab of its own, and
the app's return address. The test answers those itself, so they never leave the computer.

When a test fails, what the page showed is in tests/hosted/browser-shots/. tests/run.py doesn't start this: it needs a browser."""
import json, os, re, shutil, socketserver, sys, threading, unittest, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tests/
import signin  # noqa: E402
from inside import wait_for  # noqa: E402
from signin import MGR  # noqa: E402
from hosted_setups import WhatsApp  # noqa: E402

try: from playwright.sync_api import Error, expect, sync_playwright
except ImportError: sys.exit("This test needs Playwright and its browser:\n  python -m pip install -r tests/hosted/requirements-browser.txt\n"
                             "  python -m playwright install --only-shell chromium")

SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser-shots")
PATIENCE = 45   # seconds: how long to wait for something to show. The longest, the guide played through, takes about 17
USER, BOT = 60, "4001"
KEY = "WA-made-up"
outside = []    # what tried to reach another computer, from this process or from the browser


# ---------------------------------------------------------------- nothing leaves this computer
def local_only():
    """From here on this process connects to this computer only, and says so in `outside` when it tries another."""
    for k in [k for k in os.environ if k.lower().endswith("_proxy")]: del os.environ[k]
    # what a finished test's server still wants to say goes nowhere, instead of to the real addresses
    os.environ.update(TELEGRAM_API_BASE="http://127.0.0.1:9", WHATSAPP_API_BASE="http://127.0.0.1:9")

    def hook(event, args):
        if event not in ("socket.connect", "socket.getaddrinfo"): return
        host = args[0] if event == "socket.getaddrinfo" else args[1][0] if isinstance(args[1], tuple) else "localhost"
        if host in ("127.0.0.1", "::1", "localhost", "", None): return
        outside.append(f"the server tried to reach {host}"); raise PermissionError(f"this test doesn't connect to {host}")
    sys.addaudithook(hook)


class Exit(socketserver.ThreadingTCPServer):
    """The browser's only way out, as its proxy: it lets nothing through, and notes who the browser wanted to reach. It also
    sees what never comes by _elsewhere, such as a WebSocket."""
    daemon_threads = allow_reuse_address = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Exit)
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()


class _Exit(socketserver.StreamRequestHandler):
    def handle(self):
        asked = self.rfile.readline(4096).decode("latin-1").split()
        if len(asked) < 2: return
        outside.append(f"the browser tried to reach {asked[1]}")
        self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")


# ---------------------------------------------------------------- the browser
# in the page: tells the test what it shows, each time that changes: some of it is gone again a moment later
TELL = """(() => { let last; const text = q => { const e = document.querySelector(q); return e && e.checkVisibility() ? e.textContent.trim() : ''; };
    const drawn = q => (document.querySelector('#phone ' + q) || { dataset: {} }).dataset.s || '';
    new MutationObserver(() => { const now = JSON.stringify({ title: text('main h1'), line: text('#s'), lit: !!document.querySelector('#scene.on'),
            step: text('#wa-steps li.on button'), screen: drawn('.scr.cur'), sheet: drawn('.sheet.up') });
        if (now !== last) window.tellTest(last = now); }
    ).observe(document, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class', 'hidden'] }); })()"""


class Person:
    """Someone with the sign-in page open. As a context manager it checks, at the end, that nothing went wrong unseen, and
    keeps a picture when the test failed."""
    def __init__(self, test, still=False):
        """still: their system asks for less motion."""
        self.test, self.base = test, test.base
        self.wrong, self.expected = [], set()   # what went wrong; answers of the server that are meant: (status, path)
        self.telegram = False                   # whether a tab with Telegram may open now
        self.app, self.back = None, []          # the app's return address, and the page's way there, held until it's looked at
        look = dict(viewport={"width": 1280, "height": 800}) if test.size == "desktop" else dict(test.playwright.devices["Pixel 7"])
        self.context = test.browser.new_context(**look, reduced_motion="reduce" if still else "no-preference")
        self.context.set_default_timeout(PATIENCE * 1000)
        self.context.route(re.compile(rf"^(?!{re.escape(self.base)}/)"), self._elsewhere)
        self.context.on("response", self._answer)
        self.context.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text   # _answer has those
                        and self.wrong.append(f"the browser's console says: {m.text}"))
        self.context.on("weberror", lambda e: self.wrong.append(f"JavaScript error: {e.error.stack or e.error}"))
        self.shown = []   # all the page showed: its title and line, whether the board is lit, the guide's step and drawn phone
        self.context.expose_function("tellTest", lambda now: self.shown.append(json.loads(now)))
        self.context.add_init_script(TELL)
        self.page = self.context.new_page()

    def _elsewhere(self, route):
        """The page wants something from another computer."""
        url, visit = route.request.url, route.request.is_navigation_request()
        if visit and self.telegram and url.startswith(("https://t.me/", "https://web.telegram.org/")): return self._show(route, "Telegram")
        if visit and self.app and url.split("?")[0] == self.app: return self.back.append(route)
        self.wrong.append(f"the page {'went to' if visit else 'asked for'} {url}, which isn't on this computer")
        route.abort()

    @staticmethod
    def _show(route, title):
        route.fulfill(content_type="text/html", body=f'<!DOCTYPE html><title>{title}</title><link rel="icon" href="data:,"><h1>{title}</h1>')

    def _answer(self, r):
        path = urllib.parse.urlsplit(r.url).path
        if r.status >= 400 and (r.status, path) not in self.expected: self.wrong.append(f"the server answered {r.status} for {path}")

    def __enter__(self): return self

    def __exit__(self, kind, failure, trace):
        try:
            for route in self.back: route.abort()   # a way back nobody looked at: until it's answered, the browser can't close
            if not failure or isinstance(failure, (AssertionError, Error)):
                if self.context.pages: self.page.evaluate("0")   # whatever the browser still had to tell is here now
        except Error: pass
        # signin.js keeps an error in its own loop to itself, and tells only the server's log
        wrong = self.wrong + outside + [f"an error in signin.js, in the loop that asks how the sign-in goes: {l}" for l in self.test.log if "page poll failed" in l]
        try:
            if (failure and not isinstance(failure, KeyboardInterrupt)) or wrong: self._picture()
        finally: self.context.close()
        if wrong: raise AssertionError("\n".join(dict.fromkeys(wrong))) from failure

    def _picture(self):
        os.makedirs(SHOTS, exist_ok=True)
        for i, page in enumerate(self.context.pages):
            path = os.path.join(SHOTS, self.test.id().split(".", 1)[1] + (f"-{i + 1}" if i else "") + ".png")
            try: page.screenshot(path=path, timeout=5000); print(f"what the page showed: {path}", flush=True)
            except Error as e: print(f"no picture of the page: {e}", flush=True)

    # ------------------------------------------------------------ what they do
    def open(self, platform="claude", **query):
        """The app sends them to the sign-in page. Returns what the app keeps for itself."""
        lg = signin.link(self.base, platform, **query); self.app = signin.CALLBACKS[platform]
        self.page.goto(lg["url"]); return lg

    def press(self, what):
        """A click, or a tap on a phone."""
        if self.test.size == "phone": return what.tap()
        at = what.bounding_box()   # the mouse goes there first: a card rises under it, and flickers with the mouse on its edge
        if at: self.page.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
        what.click()

    def to_telegram(self, act):
        """What they do (act) opens Telegram in a tab of its own. Returns its address."""
        self.telegram = True
        with self.context.expect_page() as tab: act()
        tab.value.wait_for_url(re.compile("^https:")); url = tab.value.url
        tab.value.close(); self.telegram = False; self.page.bring_to_front()
        return url

    # ------------------------------------------------------------ what they see
    def button(self, name): return self.page.get_by_role("button", name=name)
    def link(self, name): return self.page.get_by_role("link", name=name)
    def text(self, text): return self.page.get_by_text(text)

    def sees(self, *what, heading=None):
        """All of this is on the page: texts, or parts of the page."""
        if heading: expect(self.page.get_by_role("heading", level=1)).to_have_text(heading)
        for w in what: expect(self.text(w) if isinstance(w, str) else w).to_be_visible()

    def until(self, right, what):
        """Waits until right() is true. Unlike wait_for it lets the browser's news in: they come only while we ask it something."""
        for _ in range(PATIENCE * 20):
            got = right()
            if got: return got
            self.page.wait_for_timeout(50)
        raise AssertionError(f"timed out waiting for {what}")

    def next_to(self, a, b, below=False):
        """b is to the right of a (or below it), once the page has stopped moving."""
        def right():
            p, q = a.bounding_box(), b.bounding_box()
            return p and q and (p["y"] + p["height"] <= q["y"] if below else p["x"] + p["width"] <= q["x"])
        self.until(right, f"{b} to be {'below' if below else 'to the right of'} {a}")

    def fits(self):
        """What there is to read or press fits in the page's width, once it has stopped moving: nothing is cut off at the side."""
        cut = """() => { const m = document.querySelector('main').getBoundingClientRect(), right = Math.min(m.right, screen.width) + 1;
            return [...document.querySelectorAll('main :is(h1, p, a, button, input)')].filter(e => {
                const inside = document.createRange(); inside.selectNodeContents(e);   // its text can be wider than its box
                return [e, inside].map(x => x.getBoundingClientRect()).some(r => r.width && (r.left < Math.max(m.left, 0) - 1 || r.right > right)); }).map(e => e.innerText || e.id || e.tagName); }"""
        self.until(lambda: not self.page.evaluate(cut), "everything to fit in the page's width")

    def expired(self, agent):
        """The page says so and where to start again, and nothing is left on it to press."""
        self.sees(f"Start again from {agent}.", heading="This sign-in expired"); self.fits()
        expect(self.page.locator("main :is(a[href], button, input):visible")).to_have_count(0)

    def connected(self, line, heading=None):
        """The page says so, and its board lights up: both cords are plugged in and the current runs. The page leaves soon after,
        and once it's leaving it can't be looked at, so this goes by what it told while it showed it."""
        said = lambda lit: any(line == s["line"] and heading in (None, s["title"]) and s["lit"] >= lit for s in self.shown)
        for lit, what in ((False, f"the page to say: {line}"), (True, "the board to light up")):
            self.until(lambda: said(lit) or self.wrong, what)
            assert said(lit), f"something went wrong while waiting for {what}"

    def returns(self, lg):
        """The page goes back to the app (after connected), at the app's own address and with what the app needs. Returns the app's tokens."""
        self.until(lambda: self.back or self.wrong, "the page to go back to the app")
        assert self.back, "the page didn't go back to the app"
        went = urllib.parse.urlsplit(self.back[0].request.url); q = urllib.parse.parse_qs(went.query)
        assert set(q) == {"code", "state"} and q["state"] == ["made-up"], f"the page went back to the app with {went.query}"
        self._show(self.back.pop(), "The app"); self.sees(heading="The app")
        st, t = signin.trade(self.base, lg, q["code"][0])
        assert st == 200, f"the app couldn't trade the page's code: {t}"
        return t


# ---------------------------------------------------------------- the ways to sign in
class Ways(WhatsApp):
    """Every way to sign in, for one size of screen."""
    size = None

    @classmethod
    def setUpClass(cls):
        cls.exit = Exit(); cls.addClassCleanup(cls.exit.shutdown)
        cls.playwright = sync_playwright().start(); cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch(args=[f"--proxy-server=http://127.0.0.1:{cls.exit.server_address[1]}"])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        super().setUp(); outside.clear()
        self.log = []; signin.log_to(self.app, lambda *a: self.log.append(" ".join(map(str, a))))

    # ------------------------------------------------------------ the person elsewhere
    def start(self, url):
        """They press Start in the manager bot, which the page opened at this address."""
        to = urllib.parse.urlsplit(url); said = urllib.parse.parse_qs(to.query)["start"][0]
        self.assertEqual((to.netloc, to.path), ("t.me", f"/bot{MGR.split(':')[0]}")); self.assertRegex(said, "^login_.")
        signin.say(self.base, self.tg, USER, f"/start {said}")

    def tap(self, label):
        """They tap this button of the manager bot's last message."""
        def find():
            last = list(self.tg.chat(MGR.split(":")[0], USER).values())[-1]
            return [b["callback_data"] for row in json.loads(last.get("reply_markup") or "{}").get("inline_keyboard", []) for b in row if b["text"] == label]
        signin.tap(self.base, self.tg, USER, wait_for(find, f"the manager bot's button {label}")[0])

    def has_a_bot(self):
        """They made a bot with Switchboard before, and it's all set: the manager bot told them."""
        signin.create_bot(self.base, self.tg, USER, BOT)
        wait_for(lambda: any(f"@bot{BOT} is created" in t for t in signin.manager_chat(self.tg, USER)), "the bot to be created", PATIENCE)

    def signed_in(self, tokens, platform, bot):
        """The app's sign-in is for this agent, and has this bot."""
        got = signin.grant_of(self.app, tokens["access_token"])
        self.assertEqual((got["platform"], got["bots"]), (platform, [bot]))

    # ------------------------------------------------------------ the tests
    def test_telegram_with_a_new_bot(self):
        with Person(self) as p:
            lg = p.open()
            p.sees(p.link("Telegram"), p.button("WhatsApp"), heading="Where do you want to chat?"); p.fits()
            url = p.to_telegram(lambda: p.press(p.link("Telegram")))
            p.sees(p.link("Open Telegram again"), heading="Finish in Telegram"); p.fits()
            expect(p.button("WhatsApp")).to_be_hidden()
            self.start(url)
            p.sees("Create your bot in Telegram (or pick yours) to connect it.")
            signin.create_bot(self.base, self.tg, USER, BOT)
            p.connected("Connected. Taking you back to Claude…")
            self.signed_in(p.returns(lg), "claude", BOT)

    def test_telegram_with_an_existing_bot(self):
        self.has_a_bot()
        with Person(self) as p:
            lg = p.open("chatgpt")
            p.press(p.button("WhatsApp")); p.sees(heading="Connect WhatsApp")   # the wrong card first: they choose again
            p.press(p.button("← Choose again")); p.sees(p.link("Telegram"), p.button("WhatsApp"), heading="Where do you want to chat?")
            self.start(p.to_telegram(lambda: p.press(p.link("Telegram"))))
            p.sees("Create your bot in Telegram (or pick yours) to connect it.", heading="Finish in Telegram")
            self.tap(f"✅ Use @bot{BOT}"); self.tap(f"✅ Connect @bot{BOT}")
            p.connected("Connected. Taking you back to ChatGPT…")
            self.signed_in(p.returns(lg), "chatgpt", BOT)

    def test_telegram_alone(self):
        """Muse connects on Telegram only: no cards, the cord itself is the way in. A phone's finger pulls the plug into
        Telegram's jack (without the motion that shows how, so the plug stays under the finger); a mouse only comes near."""
        with Person(self, still=self.size == "phone") as p:
            lg = p.open("muse")
            p.sees("Plug the cord into Telegram to connect Muse.", heading="Log in with Telegram"); p.fits()
            expect(p.button("WhatsApp")).to_have_count(0)
            scene = p.page.locator("#scene"); box = scene.bounding_box(); k = box["width"] / 380
            jack, below = [{"x": box["x"] + 336 * k, "y": box["y"] + y * k} for y in (118, 146)]

            def pull():
                plug = p.page.locator("#scene .grab").bounding_box(); cdp = p.context.new_cdp_session(p.page)
                at = {"x": plug["x"] + plug["width"] / 2, "y": plug["y"] + plug["height"] / 2}
                for kind, points in (("touchStart", [at]), ("touchMove", [jack]), ("touchEnd", [])):
                    cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

            def near():
                p.page.mouse.move(**below); expect(scene).to_have_class(re.compile("snap"))
                p.page.mouse.click(**below)
            self.start(p.to_telegram(pull if self.size == "phone" else near))
            p.sees("Create your bot in Telegram (or pick yours) to connect it.")
            signin.create_bot(self.base, self.tg, USER, BOT)
            p.connected("Connected. Taking you back to Muse…")
            self.signed_in(p.returns(lg), "muse", BOT)

    def test_whatsapp_with_the_code(self):
        self.wa.agent(agent_id=777, user="user:12025550123", name="Ann", key=KEY)   # they connected this agent before
        self.assertEqual(self.paste(KEY)[0], 200); self.wa.say(KEY, "hi")
        self.hears("This agent is connected to Switchboard")
        with Person(self) as p:
            lg = p.open(); p.press(p.button("WhatsApp"))
            p.sees(p.text("Settings → Agents → Add agent"), heading="Connect WhatsApp"); p.fits()
            code = p.page.locator("#wa .alt b"); expect(code).to_have_text(re.compile(r"^\d{4} \d{4}$")); p.sees(code)
            self.wa.say(KEY, code.inner_text()); self.hears("This code connects Claude at claude.ai to this agent")
            self.wa.say(KEY, "yes"); self.hears("✅ Claude is connected to this agent")
            p.connected("Taking you back to Claude…", heading="You’re connected")
            self.signed_in(p.returns(lg), "claude", "wa777")

    def test_whatsapp_with_a_key(self):
        self.wa.agent(agent_id=777, user="user:12025550123", name="Ann", key=KEY)
        with Person(self) as p:
            lg = p.open("grokbot"); p.press(p.button("WhatsApp")); p.sees(heading="Connect WhatsApp")
            field, phone, steps = p.page.get_by_label("Agent API key"), p.page.locator("#phone"), p.page.locator("#wa-steps")
            p.sees(field, phone, steps); p.next_to(phone, steps)
            p.next_to(field, p.button("Connect"), below=self.size == "phone")   # a phone is too narrow for both
            p.expected.add((400, "/whatsapp/key"))
            field.fill("not-a-key"); p.press(p.button("Connect")); p.sees("That key didn’t work. Copy it again.")
            p.expected.clear()
            field.fill(KEY); p.press(p.button("Connect"))
            p.sees("Key accepted."); expect(field).to_be_hidden()
            expect(p.page.locator("#wa-steps li.on")).to_contain_text("Say hi to it"); p.fits()
            self.wa.say(KEY, "hi")
            p.connected("Taking you back to Grok Bot…", heading="You’re connected")
            self.signed_in(p.returns(lg), "grokbot", "wa777")

    def test_an_expired_page(self):
        with Person(self) as p:
            p.open(); url = p.to_telegram(lambda: p.press(p.link("Telegram"))); p.sees(heading="Finish in Telegram")
            self.expires()
            p.expired("Claude"); self.start(url)   # Telegram says it, too
            self.assertIn("This sign-in link has expired", signin.manager_chat(self.tg, USER)[-1])
            self.assertEqual(p.back, [], "an expired page stays where it is")

    def test_expired_before_they_chose(self):
        with Person(self) as p: p.open(); p.sees(heading="Where do you want to chat?"); self.expires(); p.expired("Claude")

    def test_expired_in_the_whatsapp_guide(self):
        with Person(self) as p:
            p.open(); p.press(p.button("WhatsApp")); p.sees(p.page.get_by_label("Agent API key"), heading="Connect WhatsApp")
            self.expires(); p.expired("Claude")

    def test_expired_with_telegram_alone(self):
        """The board's Telegram is the button there: it doesn't open Telegram any more, and there's no plug to pull."""
        with Person(self) as p:
            p.open("muse"); p.sees(heading="Log in with Telegram"); self.expires(); p.expired("Muse")
            scene = p.page.locator("#scene"); expect(scene.locator(".grab")).to_have_count(0)
            box = scene.bounding_box(); p.page.mouse.click(box["x"] + box["width"] * 336 / 380, box["y"] + box["height"] * 56 / 180)
            p.page.wait_for_timeout(300); self.assertEqual(len(p.context.pages), 1, "Telegram opened from an expired page")

    def expires(self): signin.clock(self.app).ahead = signin.module(self.app).LOGIN_TTL + 1

    def test_an_app_we_cant_tell(self):
        """The app's address doesn't say which AI it is: the person does, then signs in as always."""
        with Person(self) as p:
            lg = p.open("muse", resource="")   # Muse's address, without what marks it as Muse's
            p.sees(*[p.page.get_by_role("link", name=n, exact=True) for n in ("Claude", "Claude Duet", "ChatGPT", "Codex", "Dots", "Grok Bot", "Grok Build", "Muse")],
                   heading="Which AI are you connecting?"); p.fits()
            p.press(p.link("Codex")); p.sees(heading="Where do you want to chat?")
            self.start(p.to_telegram(lambda: p.press(p.link("Telegram")))); signin.create_bot(self.base, self.tg, USER, BOT)
            p.connected("Connected. Taking you back to ChatGPT…")
            self.signed_in(p.returns(lg), "chatgpt", BOT)

    def hears(self, part):
        """Their WhatsApp agent answers this."""
        wait_for(lambda: any(part in t for t in self.texts(KEY)), f"the WhatsApp agent to say: {part}", PATIENCE)


class Phone(Ways, unittest.TestCase):
    size = "phone"


class Desktop(Ways, unittest.TestCase):
    size = "desktop"

    # the page does these the same at every size
    def test_telegram_didnt_open(self):
        """A few seconds without the person in Telegram, the page offers it again, also in the browser; once they're there,
        it offers the browser's for a bot that can't be created."""
        with Person(self) as p:
            p.open(); url = p.to_telegram(lambda: p.press(p.link("Telegram")))
            p.sees("Didn't work?")
            self.assertEqual(p.to_telegram(lambda: p.press(p.link("Open Telegram again"))), url)
            web = p.to_telegram(lambda: p.press(p.link("Try Telegram Web")))
            self.assertTrue(web.startswith("https://web.telegram.org/a/"), web)
            self.assertIn(urllib.parse.urlsplit(url).query.split("=")[1], web, "the same sign-in")
            self.start(url); p.sees("Creating the bot didn't work?", p.page.get_by_role("link", name="Open again", exact=True))

    def test_the_cord_follows_the_mouse(self):
        """While they choose, the loose cord comes along with the mouse, and leans into a card's jack when it's over the card."""
        with Person(self) as p:
            p.open(); p.sees(p.link("Telegram")); p.page.wait_for_timeout(1500)   # the first cord has gone in
            scene = p.page.locator("#scene").bounding_box()
            plug = lambda: p.page.evaluate("() => { const r = [...document.querySelectorAll('#scene rect')].pop().getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }")
            near = lambda x, y, by: (lambda at: abs(at[0] - x) < by and abs(at[1] - y) < by)(plug())
            for part in (0.3, 0.8):
                x = scene["x"] + scene["width"] * part; p.page.mouse.move(x, scene["y"] + scene["height"] * 0.95)
                p.until(lambda: abs(plug()[0] - x) < 12, "the cord to come to the mouse")
            for card in (p.link("Telegram"), p.button("WhatsApp")):
                card.hover(); jack = card.locator(".jack").bounding_box()
                p.until(lambda: near(jack["x"] + jack["width"] / 2, jack["y"] + jack["height"] / 2, 25), "the cord to lean into the card's jack")

    def test_the_guide_plays_by_itself(self):
        """Nothing touched, the drawn phone acts out how to add an agent and copy its key, and the steps go along."""
        with Person(self) as p:
            p.open(); p.press(p.button("WhatsApp"))
            phone = p.page.locator("#phone"); order = lambda what: list(dict.fromkeys(s[what] for s in p.shown if s[what]))
            expect(p.page.locator("#wa-steps li.on")).to_contain_text("Paste it here")   # where it waits for the person
            self.assertEqual(order("step"), ["Add an agent", "Copy its API key", "Paste it here"])
            self.assertEqual(order("screen"), ["settings", "agents", "name", "chat"]); self.assertEqual(order("sheet"), ["intro", "key"])
            expect(phone.locator("[data-s=name] .typed")).to_have_text("Claude")
            expect(p.page.get_by_label("Agent API key")).to_have_class(re.compile("want"))
            p.press(p.button("Say hi to it")); expect(phone.locator(".chat.answered .reply")).to_contain_text("Claude is connected to this agent")

    def test_a_link_that_isnt_valid(self):
        with Person(self) as p:
            p.expected.add((400, "/authorize")); p.page.goto(self.base + "/authorize?client_id=made-up")
            p.sees("Start again from the app you came from.", heading="This sign-in isn't plugged in")
            art = p.page.locator(".nf-art"); box = art.bounding_box(); k = box["width"] / 340
            p.page.mouse.move(box["x"] + 170 * k, box["y"] + 168 * k)   # the pointer brings the loose plug to its jack
            expect(art).to_have_class(re.compile("nf-on"))


if __name__ == "__main__":
    shutil.rmtree(SHOTS, ignore_errors=True)   # only this run's pictures
    local_only(); expect.set_options(timeout=PATIENCE * 1000)
    unittest.main(verbosity=2, buffer=True, warnings="ignore")   # what the server prints: only when a test fails
