#!/usr/bin/env python3
"""GrokBot's command line: replies (when the MCP tools aren't available) and every routing-state change, so no
agent edits a JSON file by hand. Never prints a secret or a webhook URL.

Replies (text on stdin):
    cli.py send <chat_id>[:<thread_id>]          Markdown, BUTTONS:, APPROVAL, EFFECT:, FILE:
    cli.py progress <chat_id>[:<thread_id>]      one "⏳ …" status message, edited in place
    A group that became a supergroup (new chat id) is still reached at its old id.

Routes (routes.json: chat -> its chat Bot):
    cli.py route get <chat_id>                   prints the Bot's id and name, or "none"
    cli.py route set <chat_id> <bot_id|none> <bot name>
    cli.py route drop <chat_id>
    cli.py status                                every chat and its Bot

Direct routes (a chat Bot's own webhook):
    cli.py direct write-secret <chat_id> [<ENV_VAR>]
        The chat Bot runs this. Reads the routine's secret from the environment variable (default: the only
        ROUTINE_WEBHOOK_SECRET_* variable; with several, it lists their names and asks for one) and writes
        direct/<chat_id>.secret, mode 600.
    cli.py direct set <chat_id> <webhook URL> <bot name> [--notify <chat_id>[:<thread_id>]] [--old-name <name>]
        The parent Bot runs this. Needs the secret file first. Saves the route and the Bot name, clears the setup
        notices, and with --notify posts "✅ Direct connection ready" in the group.
    cli.py direct drop <chat_id>                 back to the router path (rollback)
    cli.py forget <chat_id>                      everything about a chat (what group_removed does)

Notices:
    cli.py notice approval <chat_id>[:<thread_id>] <bot name> <group> <parent Bot name>
        Posts the "needs your approval" message (platforms/grokbot/prompts/approval_notice.md) in the group.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
from relay import prompts, state, telegram  # noqa: E402

PREFIX = "ROUTINE_WEBHOOK_SECRET_"


def _opt(args, name):
    """Pop '--name value' from args."""
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args): sys.exit(f"error: {name} needs a value")
        v = args[i + 1]; del args[i:i + 2]; return v
    return None


def _status():
    routes = state.routes()
    try: direct = state.read_json(state.DIRECT_ROUTES, {})
    except state.StateError: direct = {}
    if not routes: return "no routes"
    return "\n".join(f"{k}\t{e['name'] or '-'}\t{e['id']}\t{'direct' if k in direct else 'router'}" for k, e in sorted(routes.items()))


def _write_secret(chat, var):
    names = sorted(k for k in os.environ if k.startswith(PREFIX))
    if not var:
        if len(names) != 1:
            sys.exit("error: " + ("no ROUTINE_WEBHOOK_SECRET_* variable is set" if not names else
                     "several secrets; pass the one for the routine you just created: " + ", ".join(names)))
        var = names[0]
    if not os.environ.get(var, "").strip(): sys.exit(f"error: {var} is not set or empty")
    state.write_secret(chat, os.environ[var])
    return f"wrote direct/{chat}.secret from {var}"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[:2]
    if args[:1] == ["send"] and len(args) > 1:
        os.environ["TELEGRAM_BOT_TOKEN"]   # required: fail fast when it's missing
        print("sent" if telegram.send(state.resolve(args[1]), sys.stdin.read()) else telegram.STOPPED)
    elif args[:1] == ["progress"] and len(args) > 1:
        os.environ["TELEGRAM_BOT_TOKEN"]
        print("ok" if telegram.progress(state.resolve(args[1]), sys.stdin.read().strip()) else telegram.STOPPED)
    elif args[:1] == ["status"]:
        print(_status())
    elif cmd == ["route", "get"] and len(args) == 3:
        e = state.route(args[2]); print(f"{e['id']}\t{e['name']}" if e else "none")
    elif cmd == ["route", "set"] and len(args) >= 5:
        state.set_route(args[2], args[3], " ".join(args[4:])); print("ok")
    elif cmd == ["route", "drop"] and len(args) == 3:
        state.drop_route(args[2]); print("ok")
    elif cmd == ["direct", "write-secret"] and len(args) in (3, 4):
        print(_write_secret(args[2], args[3] if len(args) == 4 else None))
    elif cmd == ["direct", "set"]:
        notify, old = _opt(args, "--notify"), _opt(args, "--old-name")
        if len(args) < 5: sys.exit(__doc__)
        state.direct_set(args[2], args[3], " ".join(args[4:]))
        if notify:
            text = "✅ Direct connection ready: replies will be faster now."
            if old: text += f"\nThe previous bot \"{old}\" no longer receives this group. You can delete it in the Grok Bot app if no other group uses it."
            telegram.send(notify, text, claim_pending=False)
        print("ok")
    elif cmd == ["direct", "drop"] and len(args) == 3:
        state.direct_drop(args[2]); print("ok")
    elif cmd == ["notice", "approval"] and len(args) == 6:
        text = prompts.render("grokbot/approval_notice", BOT=args[3], GROUP=args[4], PARENT=args[5])
        telegram.send(args[2], text, claim_pending=False); print("sent")
    elif args[:1] == ["forget"] and len(args) == 2:
        gone = state.forget_chat(args[1]); print(f"forgot {args[1]} ({len(gone)} route(s))")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try: main()
    except (ValueError, state.StateError) as e: sys.exit(f"error: {e}")
