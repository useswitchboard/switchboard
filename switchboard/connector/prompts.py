#!/usr/bin/env python3
"""Prompt templates, kept as files and filled in by code, so no agent retypes or hand-edits a template.

    python3 -I switchboard/connector/prompts.py <name> [VAR=value ...]     prints the filled-in prompt
    python3 -I switchboard/connector/prompts.py <name> --vars              lists the variables it needs

Names: "grokbot/cloud_routine" is switchboard/agents/grokbot/prompts/cloud_routine.md, and a bare name such as "format_rules" is
switchboard/connector/templates/format_rules.md (shared by every platform).
In a template, {{VAR}} is a variable (capitals, digits and _), and {{> name}} includes another template.
Rendering fails if a variable is missing, so a half-filled prompt never goes out.
One template serves Telegram and WhatsApp: {{MESSENGER}} needs no value when the bot's messenger is given
(messenger="telegram" or "whatsapp"; on the command line, RELAY_MESSENGER): it's that app's name, and the shared
format rules say what WhatsApp can't show.
"""
import os, re, sys

if __package__ in (None, ""):   # run as a script: make `relay` importable
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from switchboard import config  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VAR = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")
INCLUDE = re.compile(r"\{\{>\s*([a-z0-9_/]+)\s*\}\}")


def template_path(name):
    if not re.fullmatch(r"[a-z0-9_]+(/[a-z0-9_]+)?", name): raise ValueError(f"bad template name {name!r}")
    if "/" in name:
        platform, base = name.split("/")
        path = os.path.join(ROOT, "switchboard", "agents", platform, "prompts", base + ".md")
    else:
        path = os.path.join(ROOT, "switchboard", "connector", "templates", name + ".md")
    return path


def source(name, _seen=()):
    """The template text with every include expanded (variables left in place)."""
    if name in _seen: raise ValueError(f"template include loop: {' -> '.join(_seen + (name,))}")
    with open(template_path(name), encoding="utf-8") as f: text = f.read()
    text = text[:-1] if text.endswith("\n") else text
    return INCLUDE.sub(lambda m: source(m.group(1), _seen + (name,)), text)


def variables(name, messenger=None):
    """The variables a template needs, in order of first use (MESSENGER is filled in by itself when the messenger is
    given; otherwise it's needed like any other: no app is the default)."""
    return [v for v in dict.fromkeys(VAR.findall(source(name))) if v != "MESSENGER" or not messenger]


def render(name, messenger=None, **values):
    """The template filled in. messenger: the bot's app ("telegram" or "whatsapp"), which fills in {{MESSENGER}}."""
    if messenger: values.setdefault("MESSENGER", config.MESSENGERS[messenger])
    text = source(name)
    missing = [v for v in variables(name, messenger) if v not in values]
    if missing: raise KeyError(f"{name} needs {', '.join(missing)}")
    return VAR.sub(lambda m: str(values[m.group(1)]), text)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv: sys.exit(__doc__)
    name, rest = argv[0], argv[1:]
    messenger = os.environ.get("RELAY_MESSENGER", "").strip().lower() or None
    if rest == ["--vars"]:
        print("\n".join(variables(name, messenger))); return 0
    values = {}
    for a in rest:
        if "=" not in a: sys.exit(f"expected VAR=value, got {a!r}")
        k, v = a.split("=", 1); values[k] = v
    print(render(name, messenger, **values)); return 0


if __name__ == "__main__":
    try: sys.exit(main())
    except (KeyError, ValueError, OSError) as e: sys.exit(f"error: {e}")
