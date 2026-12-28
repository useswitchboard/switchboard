"""The /setup.md page: connector/SETUP.md holds what every agent shares, and each agent's own
lines are in server/agents/<agent>/SETUP.md, under up to three headings:
  ## Which agent   its bullet in "1. Which agent are you?"
  ## Connector     its bullet in "2. The connector" (only where the agent hosts the connector: Claude, Claude Duet, ChatGPT, Grok Bot, Grok Build, Gemini)
  ## Page          a section of its own at the end of the page (Muse)
A server that someone runs for themselves (server/selfhosted/) has a page for its one agent: selfhosted/SETUP.md, with that agent's
lines. There, a heading that ends in ", self-hosted" takes the place of the one without it, which is what every other server shows.
HTML comments (<!-- -->) are notes for whoever edits the files, never served."""
import os, re

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "gemini", "muse")   # their order on the page
PARTS = {"Which agent": "AGENTS", "Connector": "CONNECTORS", "Page": "PAGES"}
OWN = ", self-hosted"
CONNECTOR_OF = {"codex": "chatgpt", "dot": "chatgpt"}   # on a page of their own: whose connector line is theirs too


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
