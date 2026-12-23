"""The /setup.md page: connector/SETUP.md holds what every agent shares, and each agent's own
lines are in server/agents/<agent>/SETUP.md, under up to three headings:
  ## Which agent   its bullet in "1. Which agent are you?"
  ## Connector     its bullet in "2. The connector" (only where the agent hosts the connector: Claude, Claude Duet, ChatGPT, Grok Bot, Grok Build)
  ## Page          a section of its own at the end of the page (Muse)
HTML comments (<!-- -->) are notes for whoever edits the files, never served."""
import os, re

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTS = ("claude", "duet", "chatgpt", "codex", "dot", "grokbot", "grokbuild", "antigravity", "muse")   # their order on the page
PARTS = {"Which agent": "AGENTS", "Connector": "CONNECTORS", "Page": "PAGES"}


def _read(path):
    with open(path, encoding="utf-8") as f: return re.sub(r"<!--.*?-->\n?", "", f.read(), flags=re.S)


def parts(agent):
    """{"AGENTS": text, "CONNECTORS": text, "PAGES": text} for one agent (missing parts are absent)."""
    text = _read(os.path.join(HERE, "..", "agents", agent, "SETUP.md"))
    out, cur = {}, None
    for line in text.splitlines():
        m = re.fullmatch(r"## (Which agent|Connector|Page)", line)
        if m and (cur is None or PARTS[m.group(1)] not in out):
            cur = PARTS[m.group(1)]; out[cur] = []; continue
        if cur: out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items() if "\n".join(v).strip()}


def page():
    """The page, with its {{CONNECTOR}}-style placeholders still in (app.py fills them per request)."""
    page = _read(os.path.join(HERE, "SETUP.md"))
    got = [parts(a) for a in AGENTS]
    for key, sep in (("AGENTS", "\n"), ("CONNECTORS", "\n"), ("PAGES", "\n\n")):
        page = page.replace("{{%s}}" % key, sep.join(p[key] for p in got if key in p))
    return page
