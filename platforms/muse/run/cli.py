#!/usr/bin/env python3
"""Muse's command line. Muse agents run it with muse.exec (there is no stdio MCP on Muse), so every Telegram reply
and every routing change is code, and no agent edits a JSON file or a hook script by hand.

Events (what a hook wake means):
    cli.py take <queue>                     prints the waiting events of a queue, with what to do, and marks them taken.
                                            <queue> is "switchboard" (the main chat) or sb-<chat> (a side chat).
Replies (text on stdin):
    cli.py send <chat>[:<thread>] [--reply-to <message_id>]     Markdown, BUTTONS:, APPROVAL, EFFECT:, FILE:
    cli.py progress <chat>[:<thread>]       one "⏳ …" status, edited in place, removed by the reply
    cli.py claim <chat> [<message_id>]      take a smart-mode message (👀 + typing) before slow work
    cli.py react <chat> <message_id> <emoji>
    cli.py edit <chat> <message_id>         new text on stdin
    cli.py send-file <chat>[:<thread>] <path> [caption]
    cli.py fetch-image <image_file_id>      prints the local path of the full-size photo
    cli.py group-photo <chat> <svg|png path>
    cli.py group-desc <chat>                description on stdin
Routes (routes.json: chat -> its side chat):
    cli.py route set <chat> <side chat id> <name>   saves the route, writes the chat's hook script, moves its waiting
                                            events to its queue, and prints the Muse calls that finish the setup
    cli.py route drop <chat>
    cli.py forget <chat>                    everything about a chat
    cli.py status
Service:
    cli.py hook-main                        writes the main hook's script and prints the calls that register it
    cli.py health                           "running" or "down: <how to start it>"
Never prints the bot token.
"""
import json, os, shlex, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
os.environ.setdefault("RELAY_PLATFORM", "muse")
if not os.environ.get("TELEGRAM_BOT_TOKEN"): os.environ.setdefault("RELAY_TOKEN_CREDENTIAL", "custom.telegram-bot")
sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
import spool  # noqa: E402
from relay import config, poller, prompts, state, telegram  # noqa: E402

CLI = os.path.join(HERE, "cli.py")
RUN = f"python3 -I {CLI}"
HOOKS = os.path.expanduser(os.environ.get("RELAY_MUSE_HOOKS", "~/hooks/scripts"))
POLL_SECS = int(os.environ.get("RELAY_MUSE_POLL", "5"))
REPEAT = 180   # a HANDOFF still waiting is shown again after this many seconds


def _server():
    from relay import server   # the MCP server's tool functions, reused as plain calls (importing it has no side effects)
    return server


def _opt(args, name):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args): sys.exit(f"error: {name} needs a value")
        v = args[i + 1]; del args[i:i + 2]; return v
    return None


def _j(v): return json.dumps(v, ensure_ascii=False)


# ---------------------------------------------------------------- hooks

def hook_script(queue):
    """Write ~/hooks/scripts/<queue>.sh: Muse requires hook scripts there, so it's a stub that runs run/hook.sh."""
    os.makedirs(HOOKS, exist_ok=True)
    path = os.path.join(HOOKS, f"{queue}.sh")
    body = ("#!/usr/bin/env bash\n# Switchboard: written by platforms/muse/run/cli.py. Don't edit; run cli.py again instead.\n"
            "set -euo pipefail\nsource \"$HATCH_HOOK_RUNTIME\"\n"
            f"SB_QUEUE={queue}\nSB_STATE={json.dumps(spool.state_dir())}\n"
            f"source {json.dumps(os.path.join(HERE, 'hook.sh'))}\n")
    with open(path, "w") as f: f.write(body)
    os.chmod(path, 0o755)
    return path


def _mark_woken(queue):
    """Tell run/hook.sh the queue's current events were already handed to the chat (its .woke file). If that chat
    never takes them, the hook still wakes it once they've waited 5 minutes."""
    names = [n for n, _ in spool.pending(queue)]
    if not names: return
    st = os.path.join(os.path.dirname(HOOKS), "state", "switchboard"); os.makedirs(st, exist_ok=True)
    with open(os.path.join(st, f"{queue}.woke"), "w") as f: f.write(names[-1] + "\n")


def hook_args(queue, delivery):
    return {"id": queue, "script_path": hook_script(queue), "poll_interval_secs": POLL_SECS, "script_timeout_secs": 30,
            "prompt": prompts.render("muse/hook_worker", TAKE=f"{RUN} take {queue}"), "delivery": delivery}


# ---------------------------------------------------------------- take

def _footer(main):
    if main:
        return prompts.render("muse/main_footer", CLI=RUN)
    return prompts.render("muse/chat_footer", CLI=RUN)


def _shown_recently(chat):
    p = spool.base("handoff", str(chat))
    try: return time.time() - os.path.getmtime(p) < REPEAT
    except OSError: return False


def _mark_shown(chat):
    p = spool.base("handoff", str(chat)); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()


def take(queue):
    main = queue == spool.MAIN
    items, taken, out = spool.pending(queue), [], []
    if main and not poller.lock_held_elsewhere():
        out.append(f"POLLER DOWN: the Telegram poller isn't running. Start it now with muse.exec: bash {os.path.join(HERE, 'start.sh')}")
    handoffs = {}
    for name, rec in items:
        ev, route = rec.get("event") or {}, rec.get("route") or {}
        kind = route.get("kind")
        if kind == "handoff" and main:   # (in a side chat's queue, a handed-over event is just an event)
            chat = route["key"]
            if state.route(chat):   # its side chat exists now: hand the event over instead
                spool.move(queue, spool.hook_id(chat), chat); continue
            handoffs.setdefault(chat, route); continue   # left in the queue: route set moves it to the side chat
        taken.append(name)
        if kind == "new":
            out.append(prompts.render("muse/new_block", KEY=route["key"], NAME_JSON=_j(route["name"]), NAME_SH=shlex.quote(route["name"]),
                                      OLD=route["old_chat"], HOOK=route["hook"], CLI=RUN))
        elif kind == "forget":
            out.append(f"FORGET {route['key']}: the bot left that chat. hooks.remove {_j({'id': route['hook']})}, then "
                       f"chat.archive {_j({'chat_id': route['old_chat']})}. Nothing to send.")
        elif ev.get("command") == "stop":
            out.append(f"STOP {reply_target(ev)}: stop what you're doing for that chat and send nothing more for it.")
        elif ev.get("command") == "new":
            out.append(f"NEW {reply_target(ev)}: start over in that chat, as if you'd never talked there. Send nothing.")
        else:
            out.append("EVENT " + _j(ev))
    for chat, route in handoffs.items():
        if _shown_recently(chat):
            out.append(f"WAITING {chat}: its side chat is being set up (HANDOFF shown less than {REPEAT // 60} min ago). Nothing to do.")
            continue
        _mark_shown(chat)
        out.append(prompts.render("muse/handoff_block", KEY=chat, NAME=route["name"], NAME_JSON=_j(route["name"]),
                                  NAME_SH=shlex.quote(route["name"]), CLI=RUN))
    spool.done(queue, taken)
    if not out: return "NOTHING: no events are waiting. Do nothing."
    return "\n\n".join(out + [_footer(main)])


def reply_target(ev):
    th = ev.get("thread_id")
    return f"{ev['chat_id']}:{th}" if th else str(ev.get("chat_id"))


# ---------------------------------------------------------------- routes

def route_set(chat, side_chat, name):
    if not state.valid_chat(chat): raise ValueError(f"not a chat id: {chat}")
    old = state.route(chat)
    state.set_route(chat, side_chat, name)
    queue = spool.hook_id(chat)
    moved = spool.move(spool.MAIN, queue, chat)
    _mark_woken(queue)   # the briefing below runs take itself: the hook needn't wake the chat for these too
    args = hook_args(queue, [{"surface": "side_chat", "to": side_chat}])
    brief = prompts.render("muse/chat", NAME=name, KEY=chat, CLI=RUN, TAKE=f"{RUN} take {queue}")
    lines = [f"ok: {chat} -> side chat {side_chat} ({name}); {moved} waiting event(s) moved to queue {queue}. Now, in order:",
             f"1. chat.send_message {_j({'chat_id': side_chat, 'message': brief})}"]
    if old and old["id"] not in ("", "none"):
        lines += [f"2. hooks.update {_j({'id': queue, 'delivery': args['delivery'], 'prompt': args['prompt'], 'script_path': args['script_path']})}",
                  f"3. hooks.enable {_j({'id': queue})} (if it isn't enabled)",
                  f"4. chat.archive {_j({'chat_id': old['id']})} (the chat's previous side chat)" if old["id"] != side_chat else "4. nothing to archive"]
    else:
        lines += [f"2. hooks.add {_j(args)}", f"3. hooks.dry_run {_j({'id': queue})}, then hooks.enable {_j({'id': queue})}"]
    lines.append("Then stop: the hook wakes the side chat with the waiting messages. If a step fails, tell the chat with "
                 f"{RUN} send {chat} (stdin: what broke, in one line) and stop.")
    return "\n".join(lines)


def hook_main():
    args = hook_args(spool.MAIN, [{"surface": "main"}])
    return (f"1. hooks.add {_j(args)} (if a hook with id {spool.MAIN} already exists, use hooks.update with the same fields)\n"
            f"2. hooks.dry_run {_j({'id': spool.MAIN})}, then hooks.enable {_j({'id': spool.MAIN})}")


def status():
    routes = state.routes()
    lines = [f"poller: {'running' if poller.lock_held_elsewhere() else 'down'}"]
    for k, e in sorted(routes.items()):
        lines.append(f"{k}\t{e['name'] or '-'}\tside chat {e['id']}\tqueue {spool.hook_id(k)} ({len(spool.pending(spool.hook_id(k)))} waiting)")
    lines.append(f"main queue: {len(spool.pending(spool.MAIN))} waiting")
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    c = args[:1]; n = len(args)
    if c == ["take"] and n == 2: print(take(args[1])); return
    if c == ["status"]: print(status()); return
    if c == ["health"]:
        print("running" if poller.lock_held_elsewhere() else f"down: start it with  bash {os.path.join(HERE, 'start.sh')}"); return
    if c == ["hook-main"]: print(hook_main()); return
    if args[:2] == ["route", "set"] and n >= 5: print(route_set(args[2], args[3], " ".join(args[4:]))); return
    if args[:2] == ["route", "drop"] and n == 3: state.drop_route(args[2]); print("ok"); return
    if c == ["forget"] and n == 2:
        gone = state.forget_chat(args[1]); spool.drop(spool.hook_id(args[1])); print(f"forgot {args[1]} ({len(gone)} route(s))"); return
    if not config.TOKEN:
        sys.exit("error: no bot token: " + (config.CREDENTIAL_ERROR or "the Muse connection custom.telegram-bot isn't saved yet"))
    s = _server()
    if c == ["send"] and n >= 2:
        reply = _opt(args, "--reply-to")
        print(s.t_send(args[1], sys.stdin.read(), reply_to_message_id=reply)); return
    if c == ["progress"] and n == 2: print(s.t_progress(args[1], sys.stdin.read())); return
    if c == ["claim"] and n in (2, 3): print(s.t_claim(args[1], args[2] if n == 3 else None)); return
    if c == ["react"] and n == 4: print(s.t_react(args[1], args[2], args[3])); return
    if c == ["edit"] and n == 3: print(s.t_edit(args[1], args[2], sys.stdin.read())); return
    if c == ["send-file"] and n in (3, 4): print(s.t_send_file(args[1], args[2], args[3] if n == 4 else None)); return
    if c == ["fetch-image"] and n == 2: print(s.t_fetch_image(args[1])); return
    if c == ["group-photo"] and n == 3: print(s.t_set_group_photo(args[1], args[2])); return
    if c == ["group-desc"] and n == 2: print(s.t_set_group_description(args[1], sys.stdin.read().strip())); return
    sys.exit(__doc__)


if __name__ == "__main__":
    try: main()
    except (ValueError, KeyError, state.StateError, RuntimeError) as e: sys.exit(config.redact(f"error: {e}"))
