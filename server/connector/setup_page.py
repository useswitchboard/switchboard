"""The /setup.md page: connector/SETUP.md holds what every agent shares, and each agent's own
lines are in server/agents/<agent>/SETUP.md, under up to three headings:
  ## Which agent   its bullet in "1. Which agent are you?"
  ## Connector     its bullet in "2. The connector" (only where the agent hosts the connector: Claude, Claude Duet, ChatGPT, Grok Bot, Grok Build)
  ## Page          a section of its own at the end of the page (Muse)
A server that someone runs for themselves (server/selfhosted/) has a page for its one agent: selfhosted/SETUP.md, with that agent's
lines. There, a heading that ends in ", self-hosted" takes the place of the one without it, which is what every other server shows.
HTML comments (<!-- -->) are notes for whoever edits the files, never served."""
import os, re, time

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "antigravity", "muse")   # their order on the page
PARTS = {"Which agent": "AGENTS", "Connector": "CONNECTORS", "Page": "PAGES"}
OWN = ", self-hosted"
CONNECTOR_OF = {"codex": "chatgpt", "dot": "chatgpt"}   # on a page of their own: whose connector line is theirs too


def setup_id():
    """A setup's id: when it began (seconds, 8 hex digits) and 8 random ones. It says nothing else, and opens nothing."""
    return f"{int(time.time()):08x}{os.urandom(4).hex()}"


SETUP_ID = re.compile(r"[0-9a-f]{16}")


def names(own=None):
    """What the page calls the connector, for its {{BLANKS}}. own: the name of a test server's connector. Someone who tests has the
    hosted server's connector too, so there the page has that one name and says to leave every other Switchboard connector alone."""
    if not own:
        return {"CHAT_NAME": "Switchboard Chat", "SHORT_NAME": "Switchboard", "BUILD_HAS": "a Switchboard connector",
                "SKIP_IF": "Skip this if you have tools from a connector called **Switchboard Chat** or **Switchboard**",
                "DUET_ADD": "you can't add connectors yourself. Switchboard Chat is listed in Claude's connector directory. Tell the person, in your own words: "
                            'search for "Switchboard Chat" in Settings > Plugins (or Connections), connect it and sign in. Wait for "done".'}
    return {"CHAT_NAME": own, "SHORT_NAME": own, "BUILD_HAS": f"the connector **{own}**",
            "SKIP_IF": f"This is a test server, and its connector is called **{own}**. Any other Switchboard connector belongs to another server: never use it, "
                       f"turn it on or add it, even when {own} is missing. Skip this step if you have tools from {own}",
            "DUET_ADD": 'tell the person, as your whole message: "Open https://claude.ai/settings/connectors and tap **Add custom connector**. '
                        f'Name: `{own}`. URL: `{{{{CONNECTOR}}}}`. Then come back here and say: done."'}


def _read(path):
    with open(path, encoding="utf-8") as f: return re.sub(r"<!--.*?-->\n?", "", f.read(), flags=re.S)


def parts(agent, own=False):
    """{"AGENTS": text, "CONNECTORS": text, "PAGES": text} for one agent (missing parts are absent). own: as the page of a
    self-hosted server has them."""
    text = _read(os.path.join(HERE, "..", "agents", agent, "SETUP.md"))
    out, cur = {}, None
    for line in text.splitlines():
        m = re.fullmatch(f"## (Which agent|Connector|Page)({OWN})?", line)
        name = m and PARTS[m.group(1)] + (m.group(2) or "")
        if m and (cur is None or name not in out):
            cur = name; out[cur] = []; continue
        if cur: out[cur].append(line)
    if own: out.update({k.removesuffix(OWN): v for k, v in out.items() if k.endswith(OWN)})
    return {k: "\n".join(v).strip() for k, v in out.items() if not k.endswith(OWN) and "\n".join(v).strip()}


def page(own=None):
    """The page, with its {{CONNECTOR}}-style placeholders still in (app.py fills them per request). own: the one agent of a
    self-hosted server, whose page this is then."""
    if own:
        frame, got = os.path.join(HERE, "..", "selfhosted", "SETUP.md"), [{**parts(CONNECTOR_OF.get(own, own), True), "AGENTS": parts(own, True)["AGENTS"]}]
    else: frame, got = os.path.join(HERE, "SETUP.md"), [parts(a) for a in AGENTS]
    page = _read(frame)
    for key, sep in (("AGENTS", "\n"), ("CONNECTORS", "\n"), ("PAGES", "\n\n")):
        page = page.replace("{{%s}}" % key, sep.join(p[key] for p in got if key in p))
    return page
