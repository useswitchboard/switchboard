#!/usr/bin/env python3
"""Preflight checks, so setup prompts act on one word instead of running shell snippets.

    python3 -I relay/doctor.py router     the Claude router, before start_polling
    python3 -I relay/doctor.py grokbot    GrokBot's box, before the poller starts
    python3 -I relay/doctor.py muse       a Muse's computer, before the poller starts

Prints one "ok: ..." or "fail: ..." line per check, and "warn: ..." for a problem that doesn't stop setup, then one last word:
    OK            ready
    NEEDS_TOKEN   TELEGRAM_BOT_TOKEN is missing, or still the REPLACE_WITH_BOT_TOKEN placeholder
                  (Muse: the custom.telegram-bot connection isn't saved yet)
    BAD_TOKEN     Telegram refused the token (revoked or mistyped)
    NO_NETWORK    api.telegram.org can't be reached (allow it in the environment's network settings)
    POLLER_BUSY   another poller already polls in this state dir (only one per token)
    NEEDS_WEBHOOK GrokBot only: RELAY_WEBHOOK_URL or RELAY_WEBHOOK_SECRET is not set
    NEEDS_AVATAR  GrokBot and Muse: no avatar.png in the repo (and no RELAY_AVATAR)
The token is never printed. Exit status: 0 for OK, 1 otherwise.
"""
import os, subprocess, sys, urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from relay import config, identity, poller, telegram  # noqa: E402

PLACEHOLDER = "REPLACE_WITH_BOT_TOKEN"


def check(mode):
    """[(ok, line)] and the final word."""
    lines = []
    def say(ok, text): lines.append(("ok: " if ok else "fail: ") + text)
    if not config.TOKEN or config.TOKEN == PLACEHOLDER:
        if config.CREDENTIAL and not config.TOKEN:
            say(False, f"no surrogate for the Muse connection {config.CREDENTIAL} ({config.CREDENTIAL_ERROR})")
        else:
            say(False, "TELEGRAM_BOT_TOKEN is " + ("still the placeholder" if config.TOKEN else "not set"))
        return lines, "NEEDS_TOKEN"
    say(True, f"the token comes from the Muse connection {config.CREDENTIAL}" if config.CREDENTIAL and not os.environ.get("TELEGRAM_BOT_TOKEN") else "TELEGRAM_BOT_TOKEN is set")
    try:
        me = telegram.call("getMe").get("result") or {}
        say(True, f"Telegram knows the bot: @{me.get('username', '?')}")
        if me.get("can_read_all_group_messages") is False:   # privacy mode on: @mentions in groups never arrive
            u = me.get("username", "?")
            lines.append(f"warn: privacy mode is on, so Telegram won't deliver @mentions in groups to @{u} until it's "
                         f"disabled in @BotFather (/setprivacy → @{u} → Disable). Groups it's already in need it removed and added again.")
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):
            say(False, f"Telegram refused the token ({e.code})"); return lines, "BAD_TOKEN"
        say(False, f"api.telegram.org answered {e.code}: {poller.describe(e)}"); return lines, "NO_NETWORK"
    except Exception as e:
        say(False, f"api.telegram.org can't be reached: {poller.describe(e)}"); return lines, "NO_NETWORK"
    if poller.another_poller():
        say(False, "another poller already polls this bot here (poll.lock, or a poller process)"); return lines, "POLLER_BUSY"
    say(True, "no other poller here")
    if mode == "router":
        try: url = subprocess.run(["git", "-C", config.ROOT, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception: url = ""
        say(bool(url), f"workers start from {url.split('@')[-1]}" if url else "no git remote: workers start without the repo")
    if mode == "grokbot":
        missing = [v for v in ("RELAY_WEBHOOK_URL", "RELAY_WEBHOOK_SECRET") if not os.environ.get(v)]
        if missing:
            say(False, " and ".join(missing) + " not set"); return lines, "NEEDS_WEBHOOK"
        say(True, "router webhook configured")
    if mode in ("grokbot", "muse"):
        if not identity.own_avatar():
            say(False, f"no avatar picture: save your own picture as {os.path.join(config.STATE, 'avatar.png')}"); return lines, "NEEDS_AVATAR"
        say(True, "avatar picture found")
    return lines, "OK"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["router"], ["grokbot"], ["muse"]): sys.exit(__doc__)
    lines, word = check(argv[0])
    print("\n".join(config.redact(l) for l in lines)); print(word)
    return 0 if word == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
