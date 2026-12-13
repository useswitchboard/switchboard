# Claude platform (Claude Code on the web)

## Architecture

Switchboard Cloud runs the relay. The router and the workers are Claude Code cloud sessions on the user's own subscription, and they reach the relay through the **Switchboard connector** (a remote MCP server). Nothing is installed in the session: no repo, no `.mcp.json`, no bot token. How the server itself works is in [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+VGVsZWdyYW08L3RpdGxlPjxwYXRoIGZpbGw9IiMyNkE1RTQiIGQ9Ik0xMS45NDQgMEExMiAxMiAwIDAgMCAwIDEyYTEyIDEyIDAgMCAwIDEyIDEyIDEyIDEyIDAgMCAwIDEyLTEyQTEyIDEyIDAgMCAwIDEyIDBhMTIgMTIgMCAwIDAtLjA1NiAwem00Ljk2MiA3LjIyNGMuMS0uMDAyLjMyMS4wMjMuNDY1LjE0YS41MDYuNTA2IDAgMCAxIC4xNzEuMzI1Yy4wMTYuMDkzLjAzNi4zMDYuMDIuNDcyLS4xOCAxLjg5OC0uOTYyIDYuNTAyLTEuMzYgOC42MjctLjE2OC45LS40OTkgMS4yMDEtLjgyIDEuMjMtLjY5Ni4wNjUtMS4yMjUtLjQ2LTEuOS0uOTAyLTEuMDU2LS42OTMtMS42NTMtMS4xMjQtMi42NzgtMS44LTEuMTg1LS43OC0uNDE3LTEuMjEuMjU4LTEuOTEuMTc3LS4xODQgMy4yNDctMi45NzcgMy4zMDctMy4yMy4wMDctLjAzMi4wMTQtLjE1LS4wNTYtLjIxMnMtLjE3NC0uMDQxLS4yNDktLjAyNGMtLjEwNi4wMjQtMS43OTMgMS4xNC01LjA2MSAzLjM0NS0uNDguMzMtLjkxMy40OS0xLjMwMi40OC0uNDI4LS4wMDgtMS4yNTItLjI0MS0xLjg2NS0uNDQtLjc1Mi0uMjQ1LTEuMzQ5LS4zNzQtMS4yOTctLjc4OS4wMjctLjIxNi4zMjUtLjQzNy44OTMtLjY2MyAzLjQ5OC0xLjUyNCA1LjgzLTIuNTI5IDYuOTk4LTMuMDE0IDMuMzMyLTEuMzg2IDQuMDI1LTEuNjI3IDQuNDc2LTEuNjM1eiIvPjwvc3ZnPg==' width='40' height='40'/><br/>Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · Thinking… · format"]
        inbox[("inbox.jsonl")]
        ne["next_events<br/>wait.py plans the tool calls"]
    end
    subgraph cc["The user's Claude Code (their subscription)"]
        router["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+Q2xhdWRlPC90aXRsZT48cGF0aCBkPSJNNC43MDkgMTUuOTU1bDQuNzItMi42NDcuMDgtLjIzLS4wOC0uMTI4SDkuMmwtLjc5LS4wNDgtMi42OTgtLjA3My0yLjMzOS0uMDk3LTIuMjY2LS4xMjItLjU3MS0uMTIxTDAgMTEuNzg0bC4wNTUtLjM1Mi40OC0uMzIxLjY4Ni4wNiAxLjUyLjEwMyAyLjI3OC4xNTggMS42NTIuMDk3IDIuNDQ5LjI1NWguMzg5bC4wNTUtLjE1Ny0uMTM0LS4wOTgtLjEwMy0uMDk3LTIuMzU4LTEuNTk2LTIuNTUyLTEuNjg4LTEuMzM2LS45NzItLjcyNC0uNDkxLS4zNjQtLjQ2Mi0uMTU4LTEuMDA4LjY1Ni0uNzIyLjg4MS4wNi4yMjUuMDYxLjg5My42ODYgMS45MDggMS40NzYgMi40OTEgMS44MzMuMzY1LjMwNC4xNDUtLjEwMy4wMTktLjA3My0uMTY0LS4yNzQtMS4zNTUtMi40NDYtMS40NDYtMi40OS0uNjQ0LTEuMDMyLS4xNy0uNjE5YTIuOTcgMi45NyAwIDAxLS4xMDQtLjcyOUw2LjI4My4xMzQgNi42OTYgMGwuOTk2LjEzNC40Mi4zNjQuNjIgMS40MTQgMS4wMDIgMi4yMjkgMS41NTUgMy4wMy40NTYuODk4LjI0My44MzIuMDkxLjI1NWguMTU4VjkuMDFsLjEyOC0xLjcwNi4yMzctMi4wOTUuMjMtMi42OTUuMDgtLjc2LjM3Ni0uOTEuNzQ3LS40OTIuNTg0LjI4LjQ4LjY4NS0uMDY3LjQ0NC0uMjg2IDEuODUxLS41NTkgMi45MDMtLjM2NCAxLjk0MmguMjEybC4yNDMtLjI0Mi45ODUtMS4zMDYgMS42NTItMi4wNjQuNzMtLjgyLjg1LS45MDQuNTQ3LS40MzFoMS4wMzNsLjc2IDEuMTI5LS4zNCAxLjE2Ni0xLjA2NCAxLjM0Ny0uODgxIDEuMTQyLTEuMjY0IDEuNy0uNzkgMS4zNi4wNzMuMTEuMTg4LS4wMiAyLjg1Ni0uNjA2IDEuNTQzLS4yOCAxLjg0MS0uMzE1LjgzMy4zODguMDkxLjM5NS0uMzI4LjgwNy0xLjk2OS40ODYtMi4zMDkuNDYyLTMuNDM5LjgxMy0uMDQyLjAzLjA0OS4wNjEgMS41NDkuMTQ2LjY2Mi4wMzZoMS42MjJsMy4wMi4yMjUuNzkuNTIyLjQ3NC42MzgtLjA3OS40ODUtMS4yMTUuNjItMS42NC0uMzg5LTMuODI5LS45MS0xLjMxMi0uMzI5aC0uMTgydi4xMWwxLjA5MyAxLjA2OCAyLjAwNiAxLjgxIDIuNTA5IDIuMzMuMTI3LjU3OC0uMzIyLjQ1NS0uMzQtLjA0OS0yLjIwNS0xLjY1Ny0uODUxLS43NDctMS45MjYtMS42MmgtLjEyOHYuMTdsLjQ0NC42NDkgMi4zNDUgMy41MjEuMTIyIDEuMDgtLjE3LjM1My0uNjA4LjIxMy0uNjY4LS4xMjItMS4zNzQtMS45MjUtMS40MTUtMi4xNjctMS4xNDMtMS45NDMtLjE0LjA4LS42NzQgNy4yNTQtLjMxNi4zNy0uNzI5LjI4LS42MDctLjQ2MS0uMzIyLS43NDcuMzIyLTEuNDc2LjM4OS0xLjkyNC4zMTUtMS41My4yODYtMS45LjE3LS42MzItLjAxMi0uMDQyLS4xNC4wMTgtMS40MzQgMS45NjctMi4xOCAyLjk0NS0xLjcyNiAxLjg0NS0uNDE0LjE2NC0uNzE3LS4zNy4wNjctLjY2Mi40MDEtLjU4OSAyLjM4OC0zLjAzNiAxLjQ0LTEuODgyLjkzLTEuMDg2LS4wMDYtLjE1OGgtLjA1NUw0LjEzMiAxOC41NmwtMS4xMy4xNDYtLjQ4Ny0uNDU2LjA2MS0uNzQ2LjIzMS0uMjQzIDEuOTA4LTEuMzEyLS4wMDYuMDA2eiIgZmlsbD0iI0Q5Nzc1NyIgZmlsbC1ydWxlPSJub256ZXJvIj48L3BhdGg+PC9zdmc+' width='40' height='40'/><br/>ROUTER session"]
        workers["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+Q2xhdWRlPC90aXRsZT48cGF0aCBkPSJNNC43MDkgMTUuOTU1bDQuNzItMi42NDcuMDgtLjIzLS4wOC0uMTI4SDkuMmwtLjc5LS4wNDgtMi42OTgtLjA3My0yLjMzOS0uMDk3LTIuMjY2LS4xMjItLjU3MS0uMTIxTDAgMTEuNzg0bC4wNTUtLjM1Mi40OC0uMzIxLjY4Ni4wNiAxLjUyLjEwMyAyLjI3OC4xNTggMS42NTIuMDk3IDIuNDQ5LjI1NWguMzg5bC4wNTUtLjE1Ny0uMTM0LS4wOTgtLjEwMy0uMDk3LTIuMzU4LTEuNTk2LTIuNTUyLTEuNjg4LTEuMzM2LS45NzItLjcyNC0uNDkxLS4zNjQtLjQ2Mi0uMTU4LTEuMDA4LjY1Ni0uNzIyLjg4MS4wNi4yMjUuMDYxLjg5My42ODYgMS45MDggMS40NzYgMi40OTEgMS44MzMuMzY1LjMwNC4xNDUtLjEwMy4wMTktLjA3My0uMTY0LS4yNzQtMS4zNTUtMi40NDYtMS40NDYtMi40OS0uNjQ0LTEuMDMyLS4xNy0uNjE5YTIuOTcgMi45NyAwIDAxLS4xMDQtLjcyOUw2LjI4My4xMzQgNi42OTYgMGwuOTk2LjEzNC40Mi4zNjQuNjIgMS40MTQgMS4wMDIgMi4yMjkgMS41NTUgMy4wMy40NTYuODk4LjI0My44MzIuMDkxLjI1NWguMTU4VjkuMDFsLjEyOC0xLjcwNi4yMzctMi4wOTUuMjMtMi42OTUuMDgtLjc2LjM3Ni0uOTEuNzQ3LS40OTIuNTg0LjI4LjQ4LjY4NS0uMDY3LjQ0NC0uMjg2IDEuODUxLS41NTkgMi45MDMtLjM2NCAxLjk0MmguMjEybC4yNDMtLjI0Mi45ODUtMS4zMDYgMS42NTItMi4wNjQuNzMtLjgyLjg1LS45MDQuNTQ3LS40MzFoMS4wMzNsLjc2IDEuMTI5LS4zNCAxLjE2Ni0xLjA2NCAxLjM0Ny0uODgxIDEuMTQyLTEuMjY0IDEuNy0uNzkgMS4zNi4wNzMuMTEuMTg4LS4wMiAyLjg1Ni0uNjA2IDEuNTQzLS4yOCAxLjg0MS0uMzE1LjgzMy4zODguMDkxLjM5NS0uMzI4LjgwNy0xLjk2OS40ODYtMi4zMDkuNDYyLTMuNDM5LjgxMy0uMDQyLjAzLjA0OS4wNjEgMS41NDkuMTQ2LjY2Mi4wMzZoMS42MjJsMy4wMi4yMjUuNzkuNTIyLjQ3NC42MzgtLjA3OS40ODUtMS4yMTUuNjItMS42NC0uMzg5LTMuODI5LS45MS0xLjMxMi0uMzI5aC0uMTgydi4xMWwxLjA5MyAxLjA2OCAyLjAwNiAxLjgxIDIuNTA5IDIuMzMuMTI3LjU3OC0uMzIyLjQ1NS0uMzQtLjA0OS0yLjIwNS0xLjY1Ny0uODUxLS43NDctMS45MjYtMS42MmgtLjEyOHYuMTdsLjQ0NC42NDkgMi4zNDUgMy41MjEuMTIyIDEuMDgtLjE3LjM1My0uNjA4LjIxMy0uNjY4LS4xMjItMS4zNzQtMS45MjUtMS40MTUtMi4xNjctMS4xNDMtMS45NDMtLjE0LjA4LS42NzQgNy4yNTQtLjMxNi4zNy0uNzI5LjI4LS42MDctLjQ2MS0uMzIyLS43NDcuMzIyLTEuNDc2LjM4OS0xLjkyNC4zMTUtMS41My4yODYtMS45LjE3LS42MzItLjAxMi0uMDQyLS4xNC4wMTgtMS40MzQgMS45NjctMi4xOCAyLjk0NS0xLjcyNiAxLjg0NS0uNDE0LjE2NC0uNzE3LS4zNy4wNjctLjY2Mi40MDEtLjU4OSAyLjM4OC0zLjAzNiAxLjQ0LTEuODgyLjkzLTEuMDg2LS4wMDYtLjE1OGgtLjA1NUw0LjEzMiAxOC41NmwtMS4xMy4xNDYtLjQ4Ny0uNDU2LjA2MS0uNzQ2LjIzMS0uMjQzIDEuOTA4LTEuMzEyLS4wMDYuMDA2eiIgZmlsbD0iI0Q5Nzc1NyIgZmlsbC1ydWxlPSJub256ZXJvIj48L3BhdGg+PC9zdmc+' width='40' height='40'/><br/>WORKER sessions<br/>one per chat or topic"]
    end
    tg -- "webhook" --> relay --> inbox --> ne
    router -- "next_events (long poll)" --> ne
    ne -- "ACTIONS" --> router
    router -- "EVENT · send_message / create_session" --> workers
    workers -- "REPLY / PROGRESS / CLAIM: forward_worker_message" --> relay
    relay -- replies --> tg
```

Every routing decision is code. `next_events` runs `run/wait.py`'s planning on the server: it reads the new events, asks `relay/router.py` what to do with them, and returns the exact tool calls (`ACTIONS`). The router session only makes them. Workers send their replies through one tool, `forward_worker_message`, which parses them in code. So the router never reads Telegram text and never edits a JSON file.

| Component | Where it runs | Role |
|---|---|---|
| `cloud/tenant.py` | the cloud | One bot: its Telegram webhook, its own copy of `relay/`, the `next_events` long poll, the connector's tools and the watchdog. |
| `relay/server.py` (the bot's copy) | the cloud | The relay's tools. Each webhook update goes through the relay's access rules, typing indicator and Thinking…, and lands in the bot's `inbox.jsonl`. Its router tools (`forward_worker_message`, `route_set`, `route_replace`, `worker_lost`, `router_setup`, `size_check`) keep the decisions and the route file in code. The connector doesn't offer `send_file` or `set_group_photo`: they need files in the router's own container. Reference: [relay/README.md](../../relay/README.md). |
| `run/wait.py` | the cloud, one copy per bot | `next_events` uses it to batch the new events and print the `ACTIONS` from `relay/router.py`. It answers `/status` itself. |
| `relay/router.py` | the cloud, imported by `wait.py` and the server | The planner: which worker gets an event, when to create, archive or interrupt one, which routes to drop, and the worker and task prompts (rendered from [prompts/](prompts/)). |
| The connector's server instructions | `INSTRUCTIONS` in `cloud/app.py` | The router's rules (the loop, ACTIONS, errors) and the workers' reply path. Claude Code keeps them through compaction. |
| **Router session** | the Claude Code cloud session the setup link was pasted into | Calls `router_setup`, then loops on `next_events` and makes the calls it returns. Passes a worker message it receives, unchanged, to `forward_worker_message`. Holds no conversation itself. |
| **Worker sessions** | Claude Code, one per chat or topic, created by the router | The actual assistant. It has its own context and tools, and answers with `REPLY` / `PROGRESS` / `CLAIM` messages, which it passes to `forward_worker_message` itself. Workers never see a bot token. |

## What `next_events` returns

```
ACTIONS
1. send_message {"session_id": "session_…"}
   message:
<<<
EVENT {"chat_id": …, "text": "…"}
>>>
   if it fails: Switchboard worker_lost {"session_id": "session_…"} with message: the same text
2. create_session {"title": "Telegram: My group", "model": "opus", "tags": ["telegram"], …}
   prompt:
<<<
<the worker prompt, then the first EVENT lines>
>>>
   then: Switchboard route_set {"key": "-100…", "session_id": "<new session id>", "title": "My group"}
```

The text between `<<<` and `>>>` is passed exactly. A `then:` call follows a successful call, with the new session's id filled in. Events for the same chat that arrive together go in one message. The other answers:

| Answer | Meaning |
|---|---|
| `NO ACTIONS` | The wait ended with nothing to do. |
| `ROUTER_NOT_SET_UP` | `router_setup` hasn't been called for this bot yet. The events stay unread. |
| `CHECK_TIMEOUT` | The router runs `echo ${MCP_TOOL_TIMEOUT:-0}` and calls again with the number, so the server knows how long a call may wait. |
| `SUPERSEDED` | A newer `next_events` call is open; this one ends. Events are never handed out twice. |

## The long poll

The router has no background process to wake it, so `next_events` is the waiter. The call is held open (with a ping every 15 s) until events need the router. Claude Code moves a call still running at 120 s to the background and ends the turn; the call's result wakes the idle session.

How long a call waits depends on the session's `MCP_TOOL_TIMEOUT`: Claude Code cuts a connector call at 60 s unless it's higher. Until the router reports it (`CHECK_TIMEOUT`), and while it's short, a call waits 50 s. Setup shows the user an environment card that sets `MCP_TOOL_TIMEOUT=2400000`; then a call waits up to 270 s (the connector proxy ends any call at about 300 s). A call that gets cut drops the bot back to 50 s waits until the router reports again. The details are in [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md#the-long-poll).

The router never ends a turn without a `next_events` call open. If errors keep it from opening one, it calls `send_later` first, so it resumes by itself in 5 minutes.

**Watchdog.** When a bot has had no `next_events` call for 6 minutes, the bot DMs its owner once, with a link to the router session (`claude.ai/code/<session id>`) and "send: resume", and again when the router is back. Events wait on the server meanwhile.

## Session model

- **Worker model:** Opus, set explicitly on every create (`RELAY_WORKER_MODEL`, a server setting). Leaving the model out would copy the router's model.
- **One worker session per conversation.** The route key is `<chat_id>` for DMs and groups, or `<chat_id>:<thread_id>` for a forum topic. `routes.json` maps each key to `{"id", "name"}`; only the relay's tools write it.
- **No repo:** workers start without a repo (`router_setup` drops the source URL).
- **The owner's DM is ready first:** `router_setup` also creates the worker for the owner's DM, with a note to wait for the first message. The bot says "🟢 I'm ready" once that worker's route is set (or after 3 minutes), so the owner's first message goes straight to it.
- **A group's worker opens when the bot joins:** `group_added` creates the group's worker with the same note, so its first message goes straight to it too.
- **New worker:** when a message starts a new worker (a new chat or topic, or the first message after `/new`), the planner posts "⚙️ Starting a new session for this chat… ⏳ It'll take a few moments." there before the router creates it. The worker's first reply replaces it. Smart-mode messages don't get it, since the worker may stay silent.
- **`/new`:** the planner drops the route and archives that worker (unless another route uses it). The chat's next message starts a fresh one.
- **`/stop`, or the Stop button on Thinking…:** `interrupt_session` on that worker. An interrupted worker may still finish the reply it was writing; the relay drops it (and its `PROGRESS`), and `forward_worker_message` returns `dropped: …`, until the next message in that chat or topic.
- **`/status`:** the planner answers it directly: the owner's DM lists every routed chat, other chats see only their own.
- **Replies:** the worker passes its whole message to the connector's `forward_worker_message` itself, so a reply never waits for the router's long poll. `REPLY <target>` is sent with the `send` tool, `PROGRESS <target>` with `progress` (in a DM, the Thinking… text; in groups, one ⏳ message, edited in place), `CLAIM <target> <message_id>` with `claim` (smart mode: 👀, typing and a quoted reply, like a mention), and `SKIP` sends nothing. `REPLY <target> claim=<message_id>` claims and answers in one message. A worker that passes over a smart-mode message sends nothing at all (`SKIP` is still accepted). Only chats with a route can be answered. `SUMMARY`, `GROUPPHOTO` and `GROUPDESC` answers go to the router session with `send_message`, and the router forwards them.
- **Photos and files:** the connector's `fetch_image` returns the photo itself, and `fetch_file` returns a file's text, or the file as a resource (up to 8 MB).
- **Formatting:** `send` repairs the two common slips, a literal `\n` and items joined with ` • `, before Markdown is rendered (`relay/format.py`).
- **Approvals:** the worker adds an `APPROVAL` line; only the owner's tap comes back as `[approval] …`.
- **Cleanup:** on `group_removed`, the planner drops that group's routes (topics included) and archives their workers.
- **Group → supergroup migration:** the group gets a new chat id. The relay moves its routes (topics included) to the new id before any of the new chat's events, so the same worker carries on, and `forward_worker_message` sends a `REPLY <old id>` to the new chat. `group_migrated` doesn't wake the router, except to archive a worker the new id got before the move (`replaced`). See [docs/REFERENCE.md](../../docs/REFERENCE.md#group--supergroup-migration).
- **Failure:** if a `send_message` to a worker fails (archived or gone), the router calls `worker_lost`, which drops its routes and creates a fresh worker with the same message.
- **WhatsApp:** a WhatsApp tenant runs the same router and workers. Workers get the same [prompts/worker.md](prompts/worker.md): its format rules say what WhatsApp can't show.

## Router context

The router keeps nothing in its memory that it needs: routes and state are files on the server. Its rules are the connector's server instructions, so compaction doesn't lose them, and no prompt is pasted or restored by a hook. The router runs on the model of the session it was set up in; workers always run on Opus.

## Size check

Long worker sessions get slow and expensive, so the router resets them before they grow too big. Every 25 routed events (`RELAY_SIZECHECK_EVERY`), `next_events` returns a `get_session` call for each distinct worker, then a `size_check` call with their results. `size_check` (code) picks the idle workers whose `context_usage.used_tokens` is above 150000 (`RELAY_SIZECHECK_TOKENS`) and returns a summary request for each ([prompts/summary_request.md](prompts/summary_request.md)). Busy workers are checked next time. Both numbers are server settings.

The worker answers `SUMMARY <its session id>` plus the summary. `forward_worker_message` turns that into ACTIONS: create a fresh worker with the same settings and the summary, `route_replace` every key from the old worker to the new one, and archive the old worker. A summary is never sent to Telegram.

## Group photo and description

`groupphoto`, `groupdesc` and `groupupdate` command events go to that group's chat-level worker as a task ([prompts/group_photo_task.md](prompts/group_photo_task.md), [prompts/group_desc_task.md](prompts/group_desc_task.md)). The worker sends the router `GROUPPHOTO <chat>` with a `FILE: photo.png base64` block, or `GROUPDESC <chat>` with the text. The router passes it to `forward_worker_message`, which sets the photo, or sets the description, and tells the group. See [docs/REFERENCE.md](../../docs/REFERENCE.md#group-photo-and-description).

## A new router session

All router state lives on the server, so a new router session picks up where the old one stopped:

- **The same session, after its container stopped:** open it and send "resume" (the watchdog's DM links it). Its next `next_events` call carries on.
- **Another session:** paste the setup link there. The connector is already there, so `router_setup` finds the bot: if its old router is still listening, it answers `LIVE_ELSEWHERE` and the session asks the person whether to move the bot or create a new one (`add_bot`); a stopped router's bot moves at once. Picking the same bot in a new sign-in ("Use @x") moves it too. Until the new session calls `router_setup`, the bot still takes messages and tells each DM once that the agent is reconnecting. `router_setup` sees the router's session id changed and sends every worker a `ROUTER <new id>` message, and the new router's first `next_events` call supersedes any call the old one still has open.

Changes to the server's code reach every bot when the cloud is redeployed; the state is handed over to the new server (see [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md#state)). Routers and workers need no change.

## Setup

Paste `https://mcp.useswitchboard.chat/setup.md` into a Claude Code cloud session (claude.ai/code). That page is [cloud/SETUP.md](../../cloud/SETUP.md). In the same session, Claude:

1. Gives a link that adds the Switchboard connector. Signing in, the user picks Telegram (the manager bot creates their new bot) or WhatsApp (they paste their agent's key on the sign-in page).
2. Shows the environment card that sets `MCP_TOOL_TIMEOUT=2400000`. Switchboard works with shorter waits until the variable reaches the session.
3. Calls `get_session`, passes its id to `router_setup`, and starts the `next_events` loop. That session is now the router.

## Prompts

The prompts are files, rendered by code on the server, so no session retypes or paraphrases them. `python3 -I relay/prompts.py <name> [VAR=value …]` prints one, and `--vars` lists its variables. Tests check that every template renders.

| File | Used for |
|---|---|
| `INSTRUCTIONS` in `cloud/app.py` | the router's loop and the workers' reply path, as the connector's server instructions |
| [cloud/SETUP.md](../../cloud/SETUP.md) | the setup page, served at `/setup.md` |
| [prompts/worker.md](prompts/worker.md) | each worker's first message, from `relay/router.py` |
| [prompts/summary_request.md](prompts/summary_request.md), [prompts/group_photo_task.md](prompts/group_photo_task.md), [prompts/group_desc_task.md](prompts/group_desc_task.md) | the size check and the group tasks |
| [../../relay/templates/](../../relay/templates/) | shared pieces: the reply format rules and the group photo and description briefs |
