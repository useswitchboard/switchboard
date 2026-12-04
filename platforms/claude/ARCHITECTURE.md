# Claude platform (Claude Code on the web)

## Architecture

The relay runs as an **MCP server** inside the router session. This is the only supported Claude setup.

```mermaid
flowchart TB
    tg["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+VGVsZWdyYW08L3RpdGxlPjxwYXRoIGZpbGw9IiMyNkE1RTQiIGQ9Ik0xMS45NDQgMEExMiAxMiAwIDAgMCAwIDEyYTEyIDEyIDAgMCAwIDEyIDEyIDEyIDEyIDAgMCAwIDEyLTEyQTEyIDEyIDAgMCAwIDEyIDBhMTIgMTIgMCAwIDAtLjA1NiAwem00Ljk2MiA3LjIyNGMuMS0uMDAyLjMyMS4wMjMuNDY1LjE0YS41MDYuNTA2IDAgMCAxIC4xNzEuMzI1Yy4wMTYuMDkzLjAzNi4zMDYuMDIuNDcyLS4xOCAxLjg5OC0uOTYyIDYuNTAyLTEuMzYgOC42MjctLjE2OC45LS40OTkgMS4yMDEtLjgyIDEuMjMtLjY5Ni4wNjUtMS4yMjUtLjQ2LTEuOS0uOTAyLTEuMDU2LS42OTMtMS42NTMtMS4xMjQtMi42NzgtMS44LTEuMTg1LS43OC0uNDE3LTEuMjEuMjU4LTEuOTEuMTc3LS4xODQgMy4yNDctMi45NzcgMy4zMDctMy4yMy4wMDctLjAzMi4wMTQtLjE1LS4wNTYtLjIxMnMtLjE3NC0uMDQxLS4yNDktLjAyNGMtLjEwNi4wMjQtMS43OTMgMS4xNC01LjA2MSAzLjM0NS0uNDguMzMtLjkxMy40OS0xLjMwMi40OC0uNDI4LS4wMDgtMS4yNTItLjI0MS0xLjg2NS0uNDQtLjc1Mi0uMjQ1LTEuMzQ5LS4zNzQtMS4yOTctLjc4OS4wMjctLjIxNi4zMjUtLjQzNy44OTMtLjY2MyAzLjQ5OC0xLjUyNCA1LjgzLTIuNTI5IDYuOTk4LTMuMDE0IDMuMzMyLTEuMzg2IDQuMDI1LTEuNjI3IDQuNDc2LTEuNjM1eiIvPjwvc3ZnPg==' width='40' height='40'/><br/>Telegram"]
    subgraph box["Router's container"]
        mcp["relay/server.py (MCP)<br/>single poller · access · Thinking…"]
        inbox[("inbox.jsonl")]
        wait["run/wait.py<br/>plans the tool calls"]
        router["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+Q2xhdWRlPC90aXRsZT48cGF0aCBkPSJNNC43MDkgMTUuOTU1bDQuNzItMi42NDcuMDgtLjIzLS4wOC0uMTI4SDkuMmwtLjc5LS4wNDgtMi42OTgtLjA3My0yLjMzOS0uMDk3LTIuMjY2LS4xMjItLjU3MS0uMTIxTDAgMTEuNzg0bC4wNTUtLjM1Mi40OC0uMzIxLjY4Ni4wNiAxLjUyLjEwMyAyLjI3OC4xNTggMS42NTIuMDk3IDIuNDQ5LjI1NWguMzg5bC4wNTUtLjE1Ny0uMTM0LS4wOTgtLjEwMy0uMDk3LTIuMzU4LTEuNTk2LTIuNTUyLTEuNjg4LTEuMzM2LS45NzItLjcyNC0uNDkxLS4zNjQtLjQ2Mi0uMTU4LTEuMDA4LjY1Ni0uNzIyLjg4MS4wNi4yMjUuMDYxLjg5My42ODYgMS45MDggMS40NzYgMi40OTEgMS44MzMuMzY1LjMwNC4xNDUtLjEwMy4wMTktLjA3My0uMTY0LS4yNzQtMS4zNTUtMi40NDYtMS40NDYtMi40OS0uNjQ0LTEuMDMyLS4xNy0uNjE5YTIuOTcgMi45NyAwIDAxLS4xMDQtLjcyOUw2LjI4My4xMzQgNi42OTYgMGwuOTk2LjEzNC40Mi4zNjQuNjIgMS40MTQgMS4wMDIgMi4yMjkgMS41NTUgMy4wMy40NTYuODk4LjI0My44MzIuMDkxLjI1NWguMTU4VjkuMDFsLjEyOC0xLjcwNi4yMzctMi4wOTUuMjMtMi42OTUuMDgtLjc2LjM3Ni0uOTEuNzQ3LS40OTIuNTg0LjI4LjQ4LjY4NS0uMDY3LjQ0NC0uMjg2IDEuODUxLS41NTkgMi45MDMtLjM2NCAxLjk0MmguMjEybC4yNDMtLjI0Mi45ODUtMS4zMDYgMS42NTItMi4wNjQuNzMtLjgyLjg1LS45MDQuNTQ3LS40MzFoMS4wMzNsLjc2IDEuMTI5LS4zNCAxLjE2Ni0xLjA2NCAxLjM0Ny0uODgxIDEuMTQyLTEuMjY0IDEuNy0uNzkgMS4zNi4wNzMuMTEuMTg4LS4wMiAyLjg1Ni0uNjA2IDEuNTQzLS4yOCAxLjg0MS0uMzE1LjgzMy4zODguMDkxLjM5NS0uMzI4LjgwNy0xLjk2OS40ODYtMi4zMDkuNDYyLTMuNDM5LjgxMy0uMDQyLjAzLjA0OS4wNjEgMS41NDkuMTQ2LjY2Mi4wMzZoMS42MjJsMy4wMi4yMjUuNzkuNTIyLjQ3NC42MzgtLjA3OS40ODUtMS4yMTUuNjItMS42NC0uMzg5LTMuODI5LS45MS0xLjMxMi0uMzI5aC0uMTgydi4xMWwxLjA5MyAxLjA2OCAyLjAwNiAxLjgxIDIuNTA5IDIuMzMuMTI3LjU3OC0uMzIyLjQ1NS0uMzQtLjA0OS0yLjIwNS0xLjY1Ny0uODUxLS43NDctMS45MjYtMS42MmgtLjEyOHYuMTdsLjQ0NC42NDkgMi4zNDUgMy41MjEuMTIyIDEuMDgtLjE3LjM1My0uNjA4LjIxMy0uNjY4LS4xMjItMS4zNzQtMS45MjUtMS40MTUtMi4xNjctMS4xNDMtMS45NDMtLjE0LjA4LS42NzQgNy4yNTQtLjMxNi4zNy0uNzI5LjI4LS42MDctLjQ2MS0uMzIyLS43NDcuMzIyLTEuNDc2LjM4OS0xLjkyNC4zMTUtMS41My4yODYtMS45LjE3LS42MzItLjAxMi0uMDQyLS4xNC4wMTgtMS40MzQgMS45NjctMi4xOCAyLjk0NS0xLjcyNiAxLjg0NS0uNDE0LjE2NC0uNzE3LS4zNy4wNjctLjY2Mi40MDEtLjU4OSAyLjM4OC0zLjAzNiAxLjQ0LTEuODgyLjkzLTEuMDg2LS4wMDYtLjE1OGgtLjA1NUw0LjEzMiAxOC41NmwtMS4xMy4xNDYtLjQ4Ny0uNDU2LjA2MS0uNzQ2LjIzMS0uMjQzIDEuOTA4LTEuMzEyLS4wMDYuMDA2eiIgZmlsbD0iI0Q5Nzc1NyIgZmlsbC1ydWxlPSJub256ZXJvIj48L3BhdGg+PC9zdmc+' width='40' height='40'/><br/>ROUTER session"]
    end
    workers["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+Q2xhdWRlPC90aXRsZT48cGF0aCBkPSJNNC43MDkgMTUuOTU1bDQuNzItMi42NDcuMDgtLjIzLS4wOC0uMTI4SDkuMmwtLjc5LS4wNDgtMi42OTgtLjA3My0yLjMzOS0uMDk3LTIuMjY2LS4xMjItLjU3MS0uMTIxTDAgMTEuNzg0bC4wNTUtLjM1Mi40OC0uMzIxLjY4Ni4wNiAxLjUyLjEwMyAyLjI3OC4xNTggMS42NTIuMDk3IDIuNDQ5LjI1NWguMzg5bC4wNTUtLjE1Ny0uMTM0LS4wOTgtLjEwMy0uMDk3LTIuMzU4LTEuNTk2LTIuNTUyLTEuNjg4LTEuMzM2LS45NzItLjcyNC0uNDkxLS4zNjQtLjQ2Mi0uMTU4LTEuMDA4LjY1Ni0uNzIyLjg4MS4wNi4yMjUuMDYxLjg5My42ODYgMS45MDggMS40NzYgMi40OTEgMS44MzMuMzY1LjMwNC4xNDUtLjEwMy4wMTktLjA3My0uMTY0LS4yNzQtMS4zNTUtMi40NDYtMS40NDYtMi40OS0uNjQ0LTEuMDMyLS4xNy0uNjE5YTIuOTcgMi45NyAwIDAxLS4xMDQtLjcyOUw2LjI4My4xMzQgNi42OTYgMGwuOTk2LjEzNC40Mi4zNjQuNjIgMS40MTQgMS4wMDIgMi4yMjkgMS41NTUgMy4wMy40NTYuODk4LjI0My44MzIuMDkxLjI1NWguMTU4VjkuMDFsLjEyOC0xLjcwNi4yMzctMi4wOTUuMjMtMi42OTUuMDgtLjc2LjM3Ni0uOTEuNzQ3LS40OTIuNTg0LjI4LjQ4LjY4NS0uMDY3LjQ0NC0uMjg2IDEuODUxLS41NTkgMi45MDMtLjM2NCAxLjk0MmguMjEybC4yNDMtLjI0Mi45ODUtMS4zMDYgMS42NTItMi4wNjQuNzMtLjgyLjg1LS45MDQuNTQ3LS40MzFoMS4wMzNsLjc2IDEuMTI5LS4zNCAxLjE2Ni0xLjA2NCAxLjM0Ny0uODgxIDEuMTQyLTEuMjY0IDEuNy0uNzkgMS4zNi4wNzMuMTEuMTg4LS4wMiAyLjg1Ni0uNjA2IDEuNTQzLS4yOCAxLjg0MS0uMzE1LjgzMy4zODguMDkxLjM5NS0uMzI4LjgwNy0xLjk2OS40ODYtMi4zMDkuNDYyLTMuNDM5LjgxMy0uMDQyLjAzLjA0OS4wNjEgMS41NDkuMTQ2LjY2Mi4wMzZoMS42MjJsMy4wMi4yMjUuNzkuNTIyLjQ3NC42MzgtLjA3OS40ODUtMS4yMTUuNjItMS42NC0uMzg5LTMuODI5LS45MS0xLjMxMi0uMzI5aC0uMTgydi4xMWwxLjA5MyAxLjA2OCAyLjAwNiAxLjgxIDIuNTA5IDIuMzMuMTI3LjU3OC0uMzIyLjQ1NS0uMzQtLjA0OS0yLjIwNS0xLjY1Ny0uODUxLS43NDctMS45MjYtMS42MmgtLjEyOHYuMTdsLjQ0NC42NDkgMi4zNDUgMy41MjEuMTIyIDEuMDgtLjE3LjM1My0uNjA4LjIxMy0uNjY4LS4xMjItMS4zNzQtMS45MjUtMS40MTUtMi4xNjctMS4xNDMtMS45NDMtLjE0LjA4LS42NzQgNy4yNTQtLjMxNi4zNy0uNzI5LjI4LS42MDctLjQ2MS0uMzIyLS43NDcuMzIyLTEuNDc2LjM4OS0xLjkyNC4zMTUtMS41My4yODYtMS45LjE3LS42MzItLjAxMi0uMDQyLS4xNC4wMTgtMS40MzQgMS45NjctMi4xOCAyLjk0NS0xLjcyNiAxLjg0NS0uNDE0LjE2NC0uNzE3LS4zNy4wNjctLjY2Mi40MDEtLjU4OSAyLjM4OC0zLjAzNiAxLjQ0LTEuODgyLjkzLTEuMDg2LS4wMDYtLjE1OGgtLjA1NUw0LjEzMiAxOC41NmwtMS4xMy4xNDYtLjQ4Ny0uNDU2LjA2MS0uNzQ2LjIzMS0uMjQzIDEuOTA4LTEuMzEyLS4wMDYuMDA2eiIgZmlsbD0iI0Q5Nzc1NyIgZmlsbC1ydWxlPSJub256ZXJvIj48L3BhdGg+PC9zdmc+' width='40' height='40'/><br/>WORKER sessions<br/>one per chat or topic"]
    tg -- "long poll (getUpdates)" --> mcp
    mcp --> inbox --> wait -- "ACTIONS" --> router
    router -- "EVENT · send_message / create_session" --> workers
    workers -- "REPLY / PROGRESS / CLAIM" --> router -- "forward_worker_message" --> mcp
    mcp -- replies --> tg
```

Every routing decision is code. `run/wait.py` reads the new events and asks `relay/router.py` what to do with them; it prints the exact tool calls (`ACTIONS`), and the router session only makes them. Worker replies go back through one tool, `forward_worker_message`, which parses them in code. So the router never reads Telegram text and never edits a JSON file, which is why a Haiku router is enough.

| Component | Where it runs | Role |
|---|---|---|
| `relay/server.py` | the router's container, started by Claude Code from the repo's `.mcp.json` | The relay's MCP server, shared with GrokBot. Once the router calls its `start_polling` tool, it is the single Telegram poller: it applies the relay's access rules, typing indicator and Thinking…, writes events to `inbox.jsonl`, and sends replies through its tools. Its router tools (`forward_worker_message`, `route_set`, `route_replace`, `worker_lost`, `router_setup`, `size_check`) keep the decisions and the route file in code. Reference: [relay/README.md](../../relay/README.md). |
| `run/after_compact.py` | the router, as a `SessionStart` hook after compaction | Prints the router prompt again (see [Router context](#router-context)). Silent in any other session. |
| `run/wait.py` | the router, as a background task | Blocks until events arrive, batches them, and prints the `ACTIONS` from `relay/router.py`. It answers `/status` itself, and handles a stopped poller (`start_polling`), the size check, and owner claim. `run/wait.sh` is a wrapper kept for older prompts. `wait.py --raw` prints the plain lines and markers (`RELAY_DOWN`, `SIZECHECK_DUE`, `IDLE_2H`), for debugging. |
| `relay/router.py` | imported by `wait.py` and the server | The planner: which worker gets an event, when to create, archive or interrupt one, which routes to drop, and the worker and task prompts (rendered from [prompts/](prompts/)). |
| **Router session** | Claude Code | Runs `wait.py` in a loop and makes the calls it prints. Passes every worker message, unchanged, to `forward_worker_message`. Holds no conversation itself. |
| **Worker sessions** | Claude Code, one per chat or topic | The actual assistant. It has its own context and tools, and answers with `REPLY` / `PROGRESS` / `CLAIM` / `SKIP` messages. Workers never see the bot token. |

## What `wait.py` prints

```
ACTIONS
1. send_message {"session_id": "session_…"}
   message:
<<<
EVENT {"chat_id": …, "text": "…"}
>>>
   if it fails: telegram-relay worker_lost {"session_id": "session_…"} with message: the same text
2. create_session {"title": "Telegram: My group", "model": "opus", "tags": ["telegram"], …}
   prompt:
<<<
<the worker prompt, then the first EVENT lines>
>>>
   then: telegram-relay route_set {"key": "-100…", "session_id": "<new session id>", "title": "My group"}
```

The text between `<<<` and `>>>` is passed exactly. A `then:` call follows a successful call, with the new session's id filled in. `NO ACTIONS` means nothing to do. `ROUTER_NOT_SET_UP` means `router_setup` hasn't been called in this state dir yet. Events for the same chat that arrive together go in one message.

## Session model

- **Worker model:** `RELAY_WORKER_MODEL` (default `opus`), set explicitly on every create. Leaving the model out would copy the router's model, so a Haiku router would make Haiku workers.
- **One worker session per conversation.** The route key is `<chat_id>` for DMs and groups, or `<chat_id>:<thread_id>` for a forum topic. `routes.json` maps each key to `{"id", "name"}`; only the relay's tools write it.
- **New worker:** when a message starts a new worker (a new chat or topic, or the first message after `/new`), `wait.py` posts "⚙️ Starting a new session for this chat… ⏳ It'll take a few moments." there before the router creates it. The worker's first reply replaces it. Smart-mode messages don't get it, since the worker may stay silent.
- **`/new`:** the planner drops the route and archives that worker (unless another route uses it). The chat's next message starts a fresh one.
- **`/stop`, or the Stop button on Thinking…:** `interrupt_session` on that worker. An interrupted worker may still finish the reply it was writing; the relay drops it (and its `PROGRESS`), and `forward_worker_message` returns `dropped: …`, until the next message in that chat or topic.
- **`/status`:** `wait.py` answers it directly: the owner's DM lists every routed chat, other chats see only their own.
- **Replies:** the worker's whole message goes to `forward_worker_message`. `REPLY <target>` is sent with the `send` tool, `PROGRESS <target>` with `progress` (in a DM, the Thinking… text; in groups, one ⏳ message, edited in place), `CLAIM <target> <message_id>` with `claim` (smart mode: 👀, typing and a quoted reply, like a mention), and `SKIP` sends nothing. `REPLY <target> claim=<message_id>` claims and answers in one message, so a quick smart-mode answer costs the router one turn, not two. A worker that passes over a smart-mode message sends nothing at all (`SKIP` is still accepted). Only chats with a route can be answered.
- **Formatting:** `send` repairs the two common slips, a literal `\n` and items joined with ` • `, before Markdown is rendered (`relay/format.py`).
- **Approvals:** the worker adds an `APPROVAL` line; only the owner's tap comes back as `[approval] …`.
- **Cleanup:** on `group_removed`, the planner drops that group's routes (topics included) and archives their workers.
- **Group → supergroup migration:** the group gets a new chat id. The relay moves its routes (topics included) to the new id before any of the new chat's events, so the same worker carries on, and `forward_worker_message` sends a `REPLY <old id>` to the new chat. `group_migrated` doesn't wake the router, except to archive a worker the new id got before the move (`replaced`). See [docs/REFERENCE.md](../../docs/REFERENCE.md#group--supergroup-migration).
- **Failure:** if a `send_message` to a worker fails (archived or gone), the router calls `worker_lost`, which drops its routes and creates a fresh worker with the same message.

## Router context

The router keeps nothing in its memory that it needs (routes and state are files), but it re-reads its whole context on every wake, so a long-running router gets more expensive with every message. The repo's [.claude/settings.json](../../.claude/settings.json) sets a small auto-compact window for Haiku (`modelSettings`, 150K tokens), and a `SessionStart` hook for compaction ([run/after_compact.py](run/after_compact.py)) puts the router prompt back in full afterwards. The hook prints nothing in other sessions: only the router's container has `router.json`. Workers run on Opus, so the Haiku window doesn't touch them. A router on another model keeps its default window.

## Size check

Long worker sessions get slow and expensive, so the router resets them before they grow too big. Every `RELAY_SIZECHECK_EVERY` routed events (default 25), `wait.py` prints a `get_session` call for each distinct worker, then a `size_check` call with their results. `size_check` (code) picks the idle workers whose `context_usage.used_tokens` is above `RELAY_SIZECHECK_TOKENS` (default 150000) and returns a summary request for each ([prompts/summary_request.md](prompts/summary_request.md)). Busy workers are checked next time.

The worker answers `SUMMARY <its session id>` plus the summary. `forward_worker_message` turns that into ACTIONS: create a fresh worker with the same settings and the summary, `route_replace` every key from the old worker to the new one, and archive the old worker. A summary is never sent to Telegram.

## Group photo and description

`groupphoto`, `groupdesc` and `groupupdate` command events go to that group's chat-level worker as a task ([prompts/group_photo_task.md](prompts/group_photo_task.md), [prompts/group_desc_task.md](prompts/group_desc_task.md)). The worker answers `GROUPPHOTO <chat>` with a `FILE: photo.svg` block, or `GROUPDESC <chat>` with the text, and `forward_worker_message` applies it and tells the group. See [docs/REFERENCE.md](../../docs/REFERENCE.md#group-photo-and-description).

## Router handoff (fresh router, e.g. on Haiku)

All router state lives in files: `access.json`, `routes.json`, `router.json`, `migrated.json`, `offset`, `context.json` and `inbox.jsonl`/`done`. To move it to a new environment:

1. In the old router's repo: `python3 -I relay/state.py export` prints one `SWITCHBOARD-STATE …` line (access, routes, router, migrations, offset and context; no token, no secrets).
2. Stop the old router: disconnect the `telegram-relay` MCP server or end the session, so its poller stops. Never let both poll: two pollers on one token knock each other out with `409 Conflict`.
3. Start the new router session **yourself** (not with `create_session`), with this repo, on **Haiku**, in **⚡ Auto** mode. Before pasting the setup prompt, run `python3 -I relay/state.py import '<that line>'` there. It refuses while a poller holds the lock, or when it would overwrite different state (`--force` overwrites).
4. Paste the setup prompt. Its `router_setup` call sees the router's session id changed and prints a `ROUTER <new id>` message for every worker, so they reply to the new router.

In the same environment, steps 1 and 3 aren't needed: the files are already there.

## Updating

The relay runs inside the router session as its MCP server, and loads its code when the session starts. A `git pull` in the router doesn't change the running relay. To pick up a new version, hand off to a fresh router (above): start it yourself on the latest `main`. Workers don't need changes. (`/mcp` → reconnect would also do it, but it isn't available in cloud sessions.)

## Development mode (`RELAY_DEV_MODE`)

Production routers never read message text. Development mode is for building the bot from Telegram. Switch it on with the environment variable `RELAY_DEV_MODE=1` in the environment's settings, never with a Telegram command, so no chat message can turn it on. It takes effect in new router sessions.

With it on, the relay adds `"dev": true` to DM events from the **owner** (the `owner` in `access.json`) and to nothing else: not groups, topics, co-owners, approvers or other allowed DM users. That covers the owner's button and approval taps in their DM too (`[button] …`, `[approval] …`); a dev-tagged tap also carries `reply_to`, the text of the tapped message. `wait.py` prints those events as a `dev_event` action: the router reads the text, handles what is about the bot itself (replies start with `🛠️ Router:`, and destructive steps need an `APPROVAL` first), and otherwise makes the forwarding call printed under it. The rules are in the "Development mode" paragraph of [prompts/router.md](prompts/router.md).

Leave it unset for production.

## Setup

Paste `Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md` into a new Claude Code session: it guides you ([SETUP.md](../../SETUP.md)), creates a dedicated environment, and has you start the router as a new **Haiku** session in **⚡ Auto** mode. To do it by hand, see [SETUP_PROMPT.md](SETUP_PROMPT.md).

## Prompts

The prompts are files, rendered by code, so no session retypes or paraphrases them. `python3 -I relay/prompts.py <name> [VAR=value …]` prints one, and `--vars` lists its variables. Tests check that every template renders and that the setup page shows the same text.

| File | Used for |
|---|---|
| [prompts/router_setup.md](prompts/router_setup.md) | the setup paste (the code block in [SETUP_PROMPT.md](SETUP_PROMPT.md)) |
| [prompts/router_setup_notify.md](prompts/router_setup_notify.md) | the same, from a guided setup that wants ROUTER RUNNING / OWNER CLAIMED back |
| [prompts/router.md](prompts/router.md) | the router loop, which `router_setup.md` prints |
| [prompts/worker.md](prompts/worker.md) | each worker's first message, from `relay/router.py` |
| [prompts/summary_request.md](prompts/summary_request.md), [prompts/group_photo_task.md](prompts/group_photo_task.md), [prompts/group_desc_task.md](prompts/group_desc_task.md) | the size check and the group tasks |
| [../../relay/templates/](../../relay/templates/) | shared pieces: the reply format rules and the group photo and description briefs |
