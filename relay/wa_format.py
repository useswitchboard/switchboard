"""Markdown -> WhatsApp text, and splitting a reply into WhatsApp-sized messages.

WhatsApp formats *bold*, _italic_, ~strike~, `inline code`, ```blocks```, "> " quotes and "- " / "1. " lists.
It has no headings, links with text, or tables, so those become a *bold line*, "text (url)" and a code block.
"""
import re

LIMIT = 4096   # text.body max (developer manual: Send a message)


def _table(block):
    """A Markdown table as aligned monospace rows (the separator row dropped)."""
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in block
            if not re.fullmatch(r"\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*", ln)]
    if not rows: return ""
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    w = [max(len(r[i]) for r in rows) for i in range(n)]
    return "```\n" + "\n".join("  ".join(r[i].ljust(w[i]) for i in range(n)).rstrip() for r in rows) + "\n```"


def _inline(seg):
    """Inline Markdown in one non-code segment."""
    codes = []
    def keep(m): codes.append(m.group(0)); return f"\x00{len(codes) - 1}\x00"
    seg = re.sub(r"`[^`\n]+`", keep, seg)
    seg = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", lambda m: m.group(2) if m.group(1).strip() == m.group(2) else f"{m.group(1)} ({m.group(2)})", seg)
    # placeholders (\x03 bold, \x02 italic) so a converted *bold* is never read again as Markdown italic
    seg = re.sub(r"^#{1,6}\s+(.+?)\s*#*\s*$", lambda m: "\x03" + m.group(1).replace("*", "") + "\x03", seg, flags=re.M)
    seg = re.sub(r"^(\s*)[*+]\s+", r"\1- ", seg, flags=re.M)                      # "* item" / "+ item" -> "- item"
    seg = re.sub(r"^(\s*)-\s+\[ \]\s+", r"\1☐ ", seg, flags=re.M)
    seg = re.sub(r"^(\s*)-\s+\[[xX]\]\s+", r"\1☑ ", seg, flags=re.M)
    seg = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", "\x03\\1\x03", seg)
    seg = re.sub(r"__(?=\S)(.+?)(?<=\S)__", "\x03\\1\x03", seg)
    seg = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])", "\x02\\1\x02", seg)
    seg = re.sub(r"(?<!\w)_(?=\S)([^_\n]+?)(?<=\S)_(?!\w)", "\x02\\1\x02", seg)
    seg = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"~\1~", seg)
    seg = seg.replace("\x03", "*").replace("\x02", "_")
    return re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], seg)


def to_whatsapp(text):
    """Markdown as WhatsApp formats it. Code blocks pass through unchanged (minus the language tag)."""
    out = []
    for k, seg in enumerate(re.split(r"```[^\n`]*\n?(.*?)```", text, flags=re.S)):
        if k % 2: out.append("```\n" + seg.rstrip("\n") + "\n```"); continue
        lines, buf, table = seg.split("\n"), [], []
        for ln in lines + [None]:
            if ln is not None and re.match(r"\s*\|.*\|\s*$", ln): table.append(ln); continue
            if table:
                if len(table) >= 2: buf.append(_table(table))
                else: buf.extend(table)
                table = []
            if ln is not None: buf.append(ln)
        out.append(_inline("\n".join(buf)))
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def split(text, n=LIMIT):
    """Parts of at most n chars, cut at paragraph, then line, then word boundaries. A code block cut in two is
    closed at the end of one part and reopened at the start of the next."""
    parts = []
    while len(text) > n:
        cut = -1
        for sep in ("\n\n", "\n", " "):
            cut = text.rfind(sep, 0, n - 4)
            if cut >= n // 2: break
        if cut < n // 2: cut = n - 4
        head, text = text[:cut], text[cut:].lstrip("\n ")
        if head.count("```") % 2:   # inside a code block: close it here, reopen it in the next part
            head += "\n```"; text = "```\n" + text
        parts.append(head.rstrip())
    return parts + [text] if text.strip() or not parts else parts


def numbered(options, approval=False):
    """BUTTONS / APPROVAL as text: WhatsApp agents have no buttons, so the person answers with a number or a word."""
    if approval:
        return "Reply *yes* to approve or *no* to deny." if len(options) == 2 else \
            "Reply with a number:\n" + "\n".join(f"{i}. {o}" for i, o in enumerate(options, 1))
    return "Reply with a number:\n" + "\n".join(f"{i}. {o}" for i, o in enumerate(options, 1))
