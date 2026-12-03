"""Reply text clean-up, applied by telegram.send() so agents don't have to get the format exactly right.

* A literal backslash-n (the two characters \\ and n), which agents sometimes send instead of a newline,
  becomes a real newline outside code.
* A line that joins several items with " • " becomes a list, one item per line ("Title: a • b" keeps "Title:"
  as its own line). A line that starts with "• " becomes a "- " list item.

Code (fenced blocks and `inline code`), table rows, and the BUTTONS: line are never changed.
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


def normalize(text, markdown=True):
    """The reply text with literal \\n fixed and, for Markdown, joined items split into a list."""
    if not text:
        return text
    text = _literal_newlines(text)
    return _lists(text) if markdown else text
