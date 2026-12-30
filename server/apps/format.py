"""Reply text clean-up, shared by every messaging app (telegram.send(), whatsapp.send()), so agents don't have to get
the format exactly right.

* A literal backslash-n (the two characters \\ and n), which agents sometimes send instead of a newline,
  becomes a real newline outside code.
* A line that joins several items with " • " becomes a list, one item per line ("Title: a • b" keeps "Title:"
  as its own line). A line that starts with "• " becomes a "- " list item.

Code (fenced blocks and `inline code`), table rows, and the BUTTONS: line are never changed.

code_blocks() is for notices of our own that hold something to copy. md_to_plain() is the text without its Markdown.
split() cuts a text that is too long for one message.

hard_breaks() and prices() are separate, for the Rich Markdown send only: the first keeps single newlines as line breaks
there, the second keeps prices from becoming a formula.
"""
import re

_FENCE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE = re.compile(r"(`+)(.+?)\1")
_SEP = " • "


def _outside_code(line, fn):
    """Apply fn to the parts of one line that are not `inline code`."""
    out, pos = [], 0
    for m in _INLINE_CODE.finditer(line):
        out.append(fn(line[pos:m.start()])); out.append(m.group(0)); pos = m.end()
    out.append(fn(line[pos:]))
    return "".join(out)


def _literal_newlines(text):
    lines, fenced = [], False
    for line in text.split("\n"):
        if _FENCE.match(line):
            fenced = not fenced; lines.append(line); continue
        lines.append(line if fenced else _outside_code(line, lambda s: s.replace("\\n", "\n")))
    return "\n".join(lines)


def _split_items(line):
    """'a • b • c' -> ['- a', '- b', '- c']; 'Title: a • b' -> ['Title:', '', '- a', '- b']. None when nothing to do."""
    stripped = line.strip()
    if stripped.startswith(("|", "BUTTONS:")) or "`" in stripped:
        return None
    if stripped.startswith("• ") and _SEP not in stripped:
        indent = line[: len(line) - len(line.lstrip())]
        return [indent + "- " + stripped[2:].strip()]
    if _SEP not in stripped:
        return None
    parts = [p.strip() for p in stripped.split(_SEP)]
    parts[0] = re.sub(r"^([-*•]|\d+[.)])\s+", "", parts[0])   # an existing list marker on the first item
    head = []
    # "Today: a • b": the part before ": " is a title, unless every item is "Label: value" (then it's part of the item).
    if ": " in parts[0] and not any(": " in p for p in parts[1:]):
        title, rest = parts[0].split(": ", 1)
        if rest.strip():
            head, parts[0] = [title + ":", ""], rest.strip()
    items = [p for p in parts if p]
    if len(items) < 2:
        return None
    return head + ["- " + p for p in items]


def _lists(text):
    out, fenced = [], False
    for line in text.split("\n"):
        if _FENCE.match(line):
            fenced = not fenced; out.append(line); continue
        new = None if fenced else _split_items(line)
        if new and len(new) > 1 and out and out[-1].strip() and not re.match(r"\s*([-*]|\d+[.)])\s", out[-1]) and not new[0].endswith(":"):
            out.append("")   # a list needs a blank line after a paragraph or title line
        out.extend(new if new else [line])
    return "\n".join(out)


_BLOCK = re.compile(r"\s*([-*+]\s|\d+[.)]\s|#{1,6}(\s|$)|>|\||<|(\*{3,}|_{3,}|=+|-+)\s*$|```|~~~|\$\$|\[\^)")
_TABLE_DELIM = re.compile(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")   # a table's |---|:--:| row, with or without outer pipes


_MARKUP = re.compile(r"[*_`~\\\[\]<>&|#$]|^\s*([-+]\s|\d+[.)]\s|-{3,}\s*$|={3,}\s*$)", re.M)


def code_blocks(text):
    """A notice of ours without its ``` lines, and where each block's code is in it: (plain text, [(start, end)])."""
    out, blocks = "", []
    for k, seg in enumerate(re.split(r"```\n(.*?)\n```", text, flags=re.S)):
        if k % 2: blocks.append((len(out), len(out) + len(seg)))
        out += seg
    return out, blocks


def md_to_plain(text):
    """Markdown markers removed, for the last-resort plain-text send."""
    t = re.sub(r"```[^\n`]*\n?(.*?)```", r"\1", text, flags=re.S)
    t = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"^#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t); t = re.sub(r"~~(.+?)~~", r"\1", t)
    return re.sub(r"`([^`\n]+)`", r"\1", t)


def has_markdown(text):
    """Whether text has anything Rich Markdown would render: emphasis, code, links, headings, lists, quotes,
    tables, rules, math, escapes, HTML or entities. A reply with none of it is sent as a plain message instead,
    which reads the same but which Telegram lays out like any chat message: a rich message is drawn as a block,
    with its time on a line of its own under the text. Only the characters are checked, so a stray "*" or "_"
    (snake_case) just keeps the reply rich, as every reply was before."""
    return bool(text) and bool(_MARKUP.search(text))


def hard_breaks(text):
    """Rich Markdown (sendRichMessage) follows CommonMark, where a single newline inside a paragraph is a soft
    break and renders as a space: "line one\\nline two" shows as "line one line two". This ends such lines with
    two spaces, CommonMark's hard line break, so each line shows on its own.

    Two trailing spaces, rather than a trailing backslash: Telegram's docs only say Rich Markdown follows GitHub
    Flavored Markdown "where possible" (both forms are GFM), and if a client ever ignored the spaces the text
    would look as it did before, where an ignored backslash would show up as a stray "\\".

    Only a newline between two lines of the same paragraph changes. Blank lines (paragraph breaks), fenced code,
    and lines that are, or are followed by, a list item, heading, block quote, table row, HTML block, rule or
    setext underline are left alone (Telegram's own quote syntax uses a single newline to continue a line).
    Lines that already end in a hard break are left alone too."""
    if not text or "\n" not in text:
        return text
    lines, out, fenced = text.split("\n"), [], False
    for k, line in enumerate(lines):
        if _FENCE.match(line):
            fenced = not fenced; out.append(line); continue
        nxt = lines[k + 1] if k + 1 < len(lines) else ""
        if not fenced and _plain(line) and _plain(nxt) and not line.endswith(("  ", "\\")):
            line = line.rstrip() + "  "
        out.append(line)
    return "\n".join(out)


_LINK = re.compile(r"\]\([^)\s]*\)|https?://\S+")
_MATH_SIGN = re.compile(r"[\\^_={}]")   # what a formula that starts with a number has, and a price doesn't


def prices(text):
    """Rich Markdown shows $…$ as a formula, and Telegram takes any two $ on a line for one when the first is followed by
    a character and the second comes right after one: "$300-$500" shows as "300-500" in formula type, "US$20 and C$18"
    as "US20andC18". This escapes the $ of a price (one with a digit after it), so that it shows as it is.

    A formula stays one: "$x^2$", and "$2x + 3 = 7$", which starts with a digit but has a sign no price has. Code, links,
    $$ blocks and a $ that is escaped already are left alone too."""
    if not text or "$" not in text:
        return text
    out, fenced, block = [], False, False
    for line in text.split("\n"):
        if not block and _FENCE.match(line):
            fenced = not fenced
        elif not fenced and "$$" in line:
            if line.count("$$") % 2: block = not block
        elif not fenced and not block and "$" in line:
            line = _outside_code(line, _outside_links)
        out.append(line)
    return "\n".join(out)


def _outside_links(s):
    out, pos = [], 0
    for m in _LINK.finditer(s):
        out += [_escape_prices(s[pos:m.start()]), m.group(0)]; pos = m.end()
    return "".join(out) + _escape_prices(s[pos:])


def _escape_prices(s):
    signs = [m.start() for m in re.finditer(r"(?<!\\)\$", s)]
    out, pos, skip = [], 0, -1
    for k, at in enumerate(signs):
        if at <= skip or not re.match(r"\.?\d", s[at + 1:]): continue
        end = signs[k + 1] if k + 1 < len(signs) else None
        if end and _MATH_SIGN.search(s[at + 1:end]) and not s[end - 1].isspace() and not s[end + 1:end + 2].isdigit():
            skip = end; continue   # a formula
        out += [s[pos:at], "\\"]; pos = at
    return "".join(out) + s[pos:]


def _plain(line):
    """A line of paragraph text: not blank, and not the start of another kind of block."""
    return bool(line.strip()) and not _BLOCK.match(line) and not _TABLE_DELIM.match(line)


def normalize(text, markdown=True):
    """The reply text with literal \\n fixed and, for Markdown, joined items split into a list."""
    if not text:
        return text
    text = _literal_newlines(text)
    return _lists(text) if markdown else text


_TAG = re.compile(r"<(/?)([A-Za-z][\w-]*)[^<>]*>")
_WHOLE = {"html": re.compile(_TAG.pattern + r"|&#?\w{1,31};"),       # what a cut must not fall in: a tag, a character code
          "markdown": re.compile(r"\[[^\]\n]*\]\([^)\s]*\)")}         # or a link


def _open_at(head, markup):
    """What is still open at the end of head, as (what closes it, what opens it again in the next part)."""
    if markup == "html":
        tags = []
        for m in _TAG.finditer(head):
            if not m.group(1): tags.append(m)
            elif tags and tags[-1].group(2).lower() == m.group(2).lower(): tags.pop()
        return "".join(f"</{t.group(2)}>" for t in reversed(tags)), "".join(t.group(0) for t in tags)
    fence = None   # (its mark, its first line)
    for line in head.split("\n") if markup else ():
        m = _FENCE.match(line)
        if m and not fence: fence = m.group(1), line.strip()
        elif m and m.group(1) == fence[0]: fence = None
    return ("\n" + fence[0], fence[1] + "\n") if fence else ("", "")


def split(text, n, markup=None):
    """Parts of at most n characters, cut at the end of a paragraph, else of a line, else of a word, as long as that
    leaves a part at least half full. markup: "html" or "markdown" (None: plain text). Then a tag or a link is never cut
    in two, and an HTML tag or a code block that is open at the cut is closed there and opened again in the next part."""
    parts, again = [], ""   # again: what this part starts with to go on where the last one ended
    while len(text) > n:
        seen = _WHOLE[markup].sub(lambda m: "\0" * len(m.group(0)), text) if markup else text   # no space or line end inside those
        room = n
        while True:
            for sep in "\n\n", "\n", " ":
                cut = seen.rfind(sep, 0, room + len(sep))
                if cut >= n // 2: break
            else:
                cut, sep = room, ""
                m = next((m for m in _WHOLE[markup].finditer(text) if m.end() > cut), None) if markup else None
                if m and m.start() < cut: cut = m.start()
            close, reopen = _open_at(text[:cut], markup)
            if cut + len(close) <= n: break
            room = min(room - 1, n - len(close))
        if cut <= len(again) or len(reopen) >= n // 2: cut, sep, close, reopen = n, "", "", ""   # one tag as long as a part: it can't stay whole
        head, rest = text[:cut], text[cut:].lstrip(sep[:1])
        if markup == "markdown" and reopen and rest.split("\n", 1)[0].strip() == close.strip():   # the block ends right here
            rest, reopen = rest.partition("\n")[2].lstrip("\n"), ""
        parts.append(head + close); again = reopen; text = again + rest
    return parts + [text] if text.strip() or not parts else parts
