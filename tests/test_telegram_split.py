"""No text gets lost for being too long. Where a long answer on Telegram is cut in two (server/apps/format.py split): at a paragraph, line or word end, never inside
a word, a tag or a link, and what is open at the cut (an HTML tag, a code block) goes on in the next part."""
import html, io, json, os, re, sys, tempfile, unittest, urllib.error
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server.relay import Relay  # noqa: E402

GROUP = "-100"
WORDS = " ".join(f"word{i:04}" for i in range(1100))   # 9 characters each with the space: 4,000 and 30,000 are inside a word


def balanced(text):
    """Whether every tag is whole and closed in this part, as Telegram asks."""
    stack, ok = [], [True]
    class P(HTMLParser):
        def handle_starttag(self, tag, attrs): stack.append(tag)
        def handle_endtag(self, tag): ok[0] = ok[0] and bool(stack) and stack.pop() == tag
    p = P(); p.feed(text); p.close()
    return ok[0] and not stack and text.count("<") == text.count(">")


class TestSplit(unittest.TestCase):
    def sent(self, text, parse_mode=None):
        """What Telegram gets for the agent's text: its parts."""
        R = Relay(tempfile.mkdtemp(), "telegram", "8123:fake"); out = []
        def call(method, **p):
            if method in ("sendMessage", "sendRichMessage"):
                part = p["text"] if "text" in p else json.loads(p["rich_message"])["markdown"]
                assert len(part) <= (4096 if "text" in p else 32768), len(part); out.append(part)
            return {"ok": True, "result": {"message_id": len(out)}}
        R.messenger.call = call; R.tools.t_send(GROUP, text, parse_mode=parse_mode)
        return out

    def whole_words(self, parts, text=WORDS):
        self.assertGreater(len(parts), 1); self.assertEqual(" ".join(parts).split(), text.split())

    def test_a_plain_answer_is_cut_between_words(self):
        """SWI-81: a Grok Bot's answers stopped at exactly 4,000 characters, in the middle of a word."""
        self.whole_words(self.sent(WORDS[:4021], "none"), WORDS[:4021]); self.whole_words(self.sent(WORDS, "none")); self.whole_words(self.sent(WORDS))

    def test_a_paragraph_end_comes_first_then_a_line_end(self):
        for sep in "\n\n", "\n":
            a, b = WORDS[:3000], WORDS[3000:4499]
            for mode in "none", "HTML", None:
                with self.subTest(sep, mode=mode): self.assertEqual(self.sent(a + sep + b, mode), [a, b])
        first = WORDS[:2500] + "\n\n" + WORDS[:800]   # the paragraph ends before the last line does
        self.assertEqual(self.sent(first + "\n" + WORDS[:1500], "none")[0], WORDS[:2500])

    def test_an_html_tag_is_never_cut_and_goes_on_in_the_next_part(self):
        links = " ".join(f'<a href="https://example.com/a/page/{i}?x=1&amp;y=2">link number {i}</a>' for i in range(120))
        for name, text in ("links", links), ("bold", f"<b>{WORDS}</b>"), ("nested", f'<b>a <i>{WORDS}</i></b> end'), ("code", f'<pre><code class="language-python">{WORDS}</code></pre>'):
            with self.subTest(name):
                parts = self.sent(text, "HTML"); self.assertGreater(len(parts), 1)
                for p in parts: self.assertTrue(balanced(p), p[:80] + " … " + p[-80:])
                plain = lambda t: re.sub(r"<[^>]*>", "", t).split(); self.assertEqual([w for p in parts for w in plain(p)], plain(text))
        self.assertTrue(all(p.startswith('<pre><code class="language-python">') for p in self.sent(f'<pre><code class="language-python">{WORDS}</code></pre>', "HTML")))

    def test_a_character_code_is_never_cut(self):
        parts = self.sent("&amp;" * 1500, "HTML"); self.assertEqual("".join(parts), "&amp;" * 1500); self.assertTrue(all(len(p) % 5 == 0 for p in parts))

    def test_a_long_rich_answer_is_cut_between_words_too(self):
        text = "**Report**\n\n" + " ".join(f"word{i:05}" for i in range(6500)); self.whole_words(self.sent(text), text)

    def test_a_code_block_cut_in_two_stays_a_code_block(self):
        code = "\n".join(f"    line_{i:05} = {i}" for i in range(2000))
        for mode in None, "MarkdownV2":
            with self.subTest(mode):
                parts = self.sent(f"Here:\n```python\n{code}\n```\nDone", mode); self.assertGreater(len(parts), 1)
                for p in parts: self.assertEqual(p.count("```") % 2, 0)
                self.assertTrue(all(p.startswith("```python\n") for p in parts[1:])); lines = [l.rstrip() for p in parts for l in p.split("\n") if "line_" in l]
                self.assertEqual(lines, code.split("\n"))   # with their indentation

    def test_one_endless_word_still_goes_out_whole(self):
        for mode in "none", "HTML", None: self.assertEqual("".join(self.sent("x" * 9000, mode)), "x" * 9000)

    def test_a_short_answer_is_left_as_it_is(self):
        for mode in "none", "HTML", None: self.assertEqual(self.sent("a  b\n\n c", mode), ["a  b\n\n c"])


class TestCaptionAndEdit(unittest.TestCase):
    """SWI-112, SWI-113: a file's caption and an edited message were cut at Telegram's limit, and the agent heard that all was fine."""
    def bot(self, broken=()):
        """broken: the methods Telegram fails. It refuses what is too long, by what the person would see, and a tag that isn't closed."""
        R = Relay(tempfile.mkdtemp(), "telegram", "8123:fake"); self.calls = []; self.path = f"{R.config.STATE}/media/chart.png"; os.makedirs(os.path.dirname(self.path))
        with open(self.path, "wb") as f: f.write(b"png")
        def refuse(said):
            e = urllib.error.HTTPError("http://t", 400, "Bad Request", {}, io.BytesIO(b"{}")); e.description = f"Bad Request: {said}"; raise e
        def call(method, *file, **p):
            text = p.get("text") or p.get("caption") or ""; seen = html.unescape(re.sub(r"<[^>]*>", "", text)) if p.get("parse_mode") == "HTML" else text
            if method in broken: refuse("chat not found")
            if p.get("parse_mode") == "HTML" and not balanced(text): refuse("can't parse entities")
            if len(seen) > (4096 if "text" in p else 1024): refuse("MESSAGE_TOO_LONG" if method == "editMessageText" else "message caption is too long")
            self.calls.append((method, p)); return {"ok": True, "result": {"message_id": len(self.calls)}}
        R.messenger.call = R.messenger.upload = call
        return R

    def test_a_long_caption_goes_out_whole_after_the_file(self):
        for text in WORDS[:1500], WORDS[:6000]:
            with self.subTest(len(text)):
                R = self.bot(); self.assertTrue(R.tools.t_send_file(f"{GROUP}:9", self.path, text).startswith("sent file, message_id=1"))
                (method, file), *rest = self.calls; self.assertEqual((method, "caption" in file), ("sendPhoto", False)); self.assertEqual({m for m, p in rest}, {"sendMessage"})
                self.assertEqual(" ".join(p["text"] for m, p in rest).split(), text.split()); self.assertEqual({p["message_thread_id"] for m, p in self.calls}, {"9"})

    def test_a_caption_that_fits_stays_with_the_file(self):
        R = self.bot(); R.tools.t_send_file(GROUP, self.path, "x" * 1024); self.assertEqual([p["caption"] for m, p in self.calls], ["x" * 1024])

    def test_the_agent_hears_when_only_the_file_arrived(self):
        R = self.bot(broken=["sendMessage"])
        with self.assertRaisesRegex(Exception, "The file was sent, but not all of its text"): R.tools.t_send_file(GROUP, self.path, WORDS[:1500])
        self.assertEqual([m for m, p in self.calls], ["sendPhoto"])

    def test_an_edit_that_is_too_long_changes_nothing_and_says_so(self):
        for mode in "none", "HTML", "MarkdownV2":
            with self.subTest(mode):
                R = self.bot()
                with self.assertRaisesRegex(ValueError, "too long.*message stays as it was"): R.tools.t_edit(GROUP, 7, WORDS, parse_mode=mode)
                self.assertEqual(self.calls, [])

    def test_an_edit_is_measured_by_what_the_person_sees(self):
        text = " ".join(f'<a href="https://example.com/a/long/address/of/a/page/{i}">link {i}</a>' for i in range(80)); self.assertGreater(len(text), 4096)
        R = self.bot(); self.assertEqual(R.tools.t_edit(GROUP, 7, text), "edited"); self.assertEqual([(p["text"], p["parse_mode"]) for m, p in self.calls], [(text, "HTML")])

    def test_an_edit_with_a_broken_tag_still_goes_out_as_plain_text(self):
        R = self.bot(); self.assertEqual(R.tools.t_edit(GROUP, 7, "<b>hi"), "edited"); self.assertEqual([p["text"] for m, p in self.calls], ["<b>hi"])


if __name__ == "__main__": unittest.main()
