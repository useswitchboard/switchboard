"""The texts an agent reads from us, and how long each may be. An agent reads all of a text every time, and the longer it
is, the more of it gets missed. So none grows unnoticed: a text over its limit fails here, and whoever makes it longer
decides that it's worth it, by raising its number in tests/data/agent_texts.json in the same pull request.

The texts are the prompts and setup pages, counted as their files are, and the guides in the tools' descriptions
(server/connector/guides.py), as each agent gets them. Lengths are in words."""
import glob, json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.connector import guides as g  # noqa: E402

LIMITS = "tests/data/agent_texts.json"
FILES = ("server/**/prompts/*.md", "server/**/SETUP.md", "server/connector/templates/*.md")
SLACK = 0.9   # a text cut below this share of its limit: the limit comes down with it


def words(text): return len(text.split())


def texts():
    """{name: text} of everything an agent reads."""
    out = {}
    for pattern in FILES:
        for path in glob.glob(os.path.join(ROOT, pattern), recursive=True):
            with open(path, encoding="utf-8") as f: out[os.path.relpath(path, ROOT).replace(os.sep, "/")] = f.read()
    for a in g.AGENTS:
        out[f"guide: next_events, for {a}"] = g.build(g.ANSWER_PARTS, a, layered=True)
        out[f"guide: bots, for {a}"] = max((g.build(g.BOTS_PARTS, a, app, layered=True) for app in g.APPS), key=words)   # its longer app
    out.update({f"guide: {app}'s rules": g.app_rules(app) for app in g.APPS})
    out.update({"guide: Claude Duet's": g.DUET, "guide: the waker's": g.WAKER})
    return out


def problems(sizes, limits):
    """What's wrong with these sizes ({name: words}) under these limits, one line each."""
    out = []
    for name, n in sorted(sizes.items()):
        limit = limits.get(name)
        if limit is None: out.append(f"{name} is new, with {n} words: add it to {LIMITS} with that number.")
        elif n > limit: out.append(f"{name} grew to {n} words, over its limit of {limit}. Can the new part be said in fewer words, or can something "
                                   f"older go? If it's worth its length, raise its number in {LIMITS} and say why in the pull request.")
        elif n < limit * SLACK: out.append(f"{name} is down to {n} words, from a limit of {limit}: lower its number in {LIMITS} to {n}, so it stays short.")
    return out + [f"{name} is in {LIMITS}, but no agent gets it any more: take it out." for name in sorted(set(limits) - set(sizes))]


class TestAgentTexts(unittest.TestCase):
    def test_no_text_an_agent_reads_grows_unnoticed(self):
        with open(os.path.join(ROOT, LIMITS), encoding="utf-8") as f: limits = json.load(f)
        self.assertEqual(problems({name: words(text) for name, text in texts().items()}, limits), [])

    def test_what_it_says(self):
        got = problems({"a.md": 101, "b.md": 100, "c.md": 89, "d.md": 90, "new.md": 5}, {"a.md": 100, "b.md": 100, "c.md": 100, "d.md": 100, "gone.md": 7})
        self.assertEqual([p.split(":")[0].split(",")[0] for p in got], ["a.md grew to 101 words", "c.md is down to 89 words", "new.md is new", "gone.md is in " + LIMITS])

    def test_it_finds_every_kind(self):
        got = texts()
        for name in ("server/connector/SETUP.md", "server/connector/templates/format_rules.md", "guide: next_events, for " + g.AGENTS[0]): self.assertIn(name, got)
        self.assertTrue(any("/prompts/" in name for name in got)); self.assertTrue(all(got.values()))


if __name__ == "__main__":
    unittest.main()
