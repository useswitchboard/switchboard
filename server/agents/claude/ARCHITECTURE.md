# Claude platform (Claude Code on the web)

## Architecture

One Telegram bot is one agent: **one Claude Code session runs a bot and answers every chat of it itself**, the owner's DM, every group and every forum topic. Switchboard runs the relay. The session is a Claude Code cloud session on the user's own subscription (or, if they choose that, a session of [Claude Code on their computer](#on-the-persons-computer)), and it reaches the relay through the **Switchboard connector** (a remote MCP server). Nothing is installed in the session: no repo, no `.mcp.json`, no bot token. How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        inbox[("the bot's events<br/>inbox.jsonl")]
        ne["next_events<br/>ANSWER blocks"]
        tools["reply tools"]
    end
    subgraph cc["The user's Claude Code (their subscription)"]
        session["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+Q2xhdWRlPC90aXRsZT48cGF0aCBkPSJNNC43MDkgMTUuOTU1bDQuNzItMi42NDcuMDgtLjIzLS4wOC0uMTI4SDkuMmwtLjc5LS4wNDgtMi42OTgtLjA3My0yLjMzOS0uMDk3LTIuMjY2LS4xMjItLjU3MS0uMTIxTDAgMTEuNzg0bC4wNTUtLjM1Mi40OC0uMzIxLjY4Ni4wNiAxLjUyLjEwMyAyLjI3OC4xNTggMS42NTIuMDk3IDIuNDQ5LjI1NWguMzg5bC4wNTUtLjE1Ny0uMTM0LS4wOTgtLjEwMy0uMDk3LTIuMzU4LTEuNTk2LTIuNTUyLTEuNjg4LTEuMzM2LS45NzItLjcyNC0uNDkxLS4zNjQtLjQ2Mi0uMTU4LTEuMDA4LjY1Ni0uNzIyLjg4MS4wNi4yMjUuMDYxLjg5My42ODYgMS45MDggMS40NzYgMi40OTEgMS44MzMuMzY1LjMwNC4xNDUtLjEwMy4wMTktLjA3My0uMTY0LS4yNzQtMS4zNTUtMi40NDYtMS40NDYtMi40OS0uNjQ0LTEuMDMyLS4xNy0uNjE5YTIuOTcgMi45NyAwIDAxLS4xMDQtLjcyOUw2LjI4My4xMzQgNi42OTYgMGwuOTk2LjEzNC40Mi4zNjQuNjIgMS40MTQgMS4wMDIgMi4yMjkgMS41NTUgMy4wMy40NTYuODk4LjI0My44MzIuMDkxLjI1NWguMTU4VjkuMDFsLjEyOC0xLjcwNi4yMzctMi4wOTUuMjMtMi42OTUuMDgtLjc2LjM3Ni0uOTEuNzQ3LS40OTIuNTg0LjI4LjQ4LjY4NS0uMDY3LjQ0NC0uMjg2IDEuODUxLS41NTkgMi45MDMtLjM2NCAxLjk0MmguMjEybC4yNDMtLjI0Mi45ODUtMS4zMDYgMS42NTItMi4wNjQuNzMtLjgyLjg1LS45MDQuNTQ3LS40MzFoMS4wMzNsLjc2IDEuMTI5LS4zNCAxLjE2Ni0xLjA2NCAxLjM0Ny0uODgxIDEuMTQyLTEuMjY0IDEuNy0uNzkgMS4zNi4wNzMuMTEuMTg4LS4wMiAyLjg1Ni0uNjA2IDEuNTQzLS4yOCAxLjg0MS0uMzE1LjgzMy4zODguMDkxLjM5NS0uMzI4LjgwNy0xLjk2OS40ODYtMi4zMDkuNDYyLTMuNDM5LjgxMy0uMDQyLjAzLjA0OS4wNjEgMS41NDkuMTQ2LjY2Mi4wMzZoMS42MjJsMy4wMi4yMjUuNzkuNTIyLjQ3NC42MzgtLjA3OS40ODUtMS4yMTUuNjItMS42NC0uMzg5LTMuODI5LS45MS0xLjMxMi0uMzI5aC0uMTgydi4xMWwxLjA5MyAxLjA2OCAyLjAwNiAxLjgxIDIuNTA5IDIuMzMuMTI3LjU3OC0uMzIyLjQ1NS0uMzQtLjA0OS0yLjIwNS0xLjY1Ny0uODUxLS43NDctMS45MjYtMS42MmgtLjEyOHYuMTdsLjQ0NC42NDkgMi4zNDUgMy41MjEuMTIyIDEuMDgtLjE3LjM1My0uNjA4LjIxMy0uNjY4LS4xMjItMS4zNzQtMS45MjUtMS40MTUtMi4xNjctMS4xNDMtMS45NDMtLjE0LjA4LS42NzQgNy4yNTQtLjMxNi4zNy0uNzI5LjI4LS42MDctLjQ2MS0uMzIyLS43NDcuMzIyLTEuNDc2LjM4OS0xLjkyNC4zMTUtMS41My4yODYtMS45LjE3LS42MzItLjAxMi0uMDQyLS4xNC4wMTgtMS40MzQgMS45NjctMi4xOCAyLjk0NS0xLjcyNiAxLjg0NS0uNDE0LjE2NC0uNzE3LS4zNy4wNjctLjY2Mi40MDEtLjU4OSAyLjM4OC0zLjAzNiAxLjQ0LTEuODgyLjkzLTEuMDg2LS4wMDYtLjE1OGgtLjA1NUw0LjEzMiAxOC41NmwtMS4xMy4xNDYtLjQ4Ny0uNDU2LjA2MS0uNzQ2LjIzMS0uMjQzIDEuOTA4LTEuMzEyLS4wMDYuMDA2eiIgZmlsbD0iI0Q5Nzc1NyIgZmlsbC1ydWxlPSJub256ZXJvIj48L3BhdGg+PC9zdmc+' width='40' height='40'/><br/>the bot's session"]
    end
    inbox --> ne
    session -- "next_events (long poll)" --> ne
    ne -- "ANSWER: per chat, its history and new events" --> session
    session -- "send · progress · skip · claim" --> tools
```

Everything around the conversation is code. `next_events` returns the new events as soon as they arrive (`server/agents/claude/wait.py`; only an album's photos and the like are waited for) and `server/connector/router.py` turns them into an `ANSWER` block: per chat, a `CHAT` line, its recent conversation (`server/connector/history.py`) and the new `EVENT` lines. Commands (`/new`, `/stop`, `/status`) and a group's comings and goings are handled there too. The session reads the block, answers each chat with the reply tools, and calls `next_events` again. How to read and answer a block is fixed text in `next_events`' description (`ANSWER` in [server/connector/guides.py](../../connector/guides.py)), so compaction never loses it and no result carries instructions.

**Messages sent together.** The session gets a message the moment it arrives, so one sent with it (a comment, then the message it forwards; "fix it", then "wait, don't") comes just after. If a message to the same chat arrives within 5 s of the block (`TOGETHER_S` in `server/bot.py`), the block's first `send` isn't sent: it returns `NOT_SENT` with the block again, the new messages included, and the session answers them all together. Nobody waits for this, and it happens once per block, so a person who keeps typing still gets an answer. It covers blocks with one chat. A Codex thread works the same way; ChatGPT chats that events wake have their own check (`take_event`).

| Component | Where it runs | Role |
|---|---|---|
| `server/bot.py` | the server | One bot, in any messaging app: its own relay (`R`), the `next_events` long poll, the connector's tools and the watchdog. Each app's side is its own file: `server/apps/telegram/bot.py` (the webhook), `server/apps/whatsapp/bot.py`. |
| `server/connector/tools.py` (`R.tools`) | the server, one module, state per bot | The relay's tools: `send`, `edit`, `react`, `progress`, `skip`, `claim`, `set_group_description`, `fetch_image`, `fetch_file`, and `router_setup`. Each webhook update goes through the app's handler (`server/apps/telegram/handler.py`: access rules, typing indicator, Thinking…), and `event_sink` writes it to the bot's `inbox.jsonl`. The connector offers `set_group_photo` with the picture base64-encoded (the session can't pass a path on the server), and doesn't offer `send_file`. |
| `server/agents/claude/wait.py` (`R.wait`) | the server | `next_events` uses it to read the new events (waiting only for the rest of an album) and hand them to `server/connector/router.py`. |
| `server/connector/router.py` | the server | The ANSWER block, the commands, and which chats the session may answer (only chats that reached the bot: `routes.json`). |
| **The session** | the Claude Code session the setup link was pasted into: in the cloud, or on the person's computer | Calls `router_setup`, then loops on `next_events` and answers every chat in each ANSWER block. The person in it is the bot's owner, and can talk to it there too. |

## What `next_events` returns

```
ANSWER
CHAT 42 "Ann" OWNER
HISTORY [{"from": "Ann", "text": "…"}, {"from": "you", "text": "…"}]
EVENT {"chat_id": 42, "from": "Ann", "text": "…"}
CHAT -100123:7 "Team / Ideas"
EVENT {"chat_id": -100123, "thread_id": 7, "group": "Team", "text": "@mybot …"}
```

`OWNER` marks the owner's own DM. Other lines: `NEW <key>` (the chat was started over with `/new`: its history is cleared), `STOP <key>` (`/stop`), and the group photo and description tasks. The other answers:

| Answer | Meaning |
|---|---|
| `NO ACTIONS` | The wait ended with nothing to do. |
| `ROUTER_NOT_SET_UP` | `router_setup` hasn't been called for this bot yet. The events stay unread. |
| `CHECK_TIMEOUT` | The session runs `echo ${MCP_TOOL_TIMEOUT:-0}` and calls again with the number, so the server knows how long a call may wait. |
| `SUPERSEDED` | A newer `next_events` call is open; this one ends. |
| `ANSWER` … `AGAIN` | The last messages once more, since no call came about them: the answer that had them may never have arrived ([the long poll](../../ARCHITECTURE.md#the-long-poll)). |
| `MOVED` | The person moved the bot to another session; this one stops. An open call ends at the move, not at the new session's first call. |

## The long poll

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant C as Claude Code session
    participant S as Switchboard
    loop
        C->>S: next_events
        Note over S: holds the call, a ping every 15 s, up to 270 s (165 s on a computer)<br/>(50 s until the session reports MCP_TOOL_TIMEOUT)
        alt new events
            S-->>C: ANSWER block: per chat, its history and new events
            C->>S: send · progress · skip · claim, chat by chat
        else time's up
            S-->>C: NO ACTIONS
        end
    end
    Note over C,S: a call still running at 120 s moves to the background and the turn ends: its result wakes the session
```

The session has no background process to wake it, so `next_events` is the waiter. The call is held open (with a ping every 15 s) until events need the session. Claude Code moves a call still running at 120 s to the background and ends the turn; the call's result wakes the idle session.

How long a call waits depends on the session's `MCP_TOOL_TIMEOUT`: Claude Code cuts a connector call at 60 s unless it's higher. Until the session reports it (`CHECK_TIMEOUT`), and while it's short, a call waits 50 s, and the server asks again every 10 minutes. Setup shows the user an environment card that sets `MCP_TOOL_TIMEOUT=2400000`; then a call waits up to 270 s (the connector proxy ends any call at about 300 s). A call that gets cut drops back to short waits until the session reports the variable again.

The session never ends a turn without a `next_events` call open. If errors keep it from opening one, it calls `send_later` first, so it resumes by itself in 5 minutes.

**Watchdog.** When a bot has had no `next_events` call for 10 minutes (`CLOUD_WATCHDOG_CLAUDE_S`), the bot DMs its owner once, with a link to the session (`claude.ai/code/<session id>`) and what to do there (allow what it asks for, or send: resume: a permission prompt stops the loop, and the server can't see one). When it's back, that message says so ([one message](../../ARCHITECTURE.md#one-message-per-outage) per outage). Not sooner than 10 minutes: a session that resumes from its 5-minute `send_later` calls again 6 to 6.5 minutes after its last call, and at 6 minutes its owner heard "stopped" and "back" every few minutes. Events wait on the server meanwhile.

## One session, every chat

- **Chat keys:** `<chat_id>` for DMs and groups, `<chat_id>:<thread_id>` for a forum topic. The session passes the key as `chat` when it answers.
- **History:** each chat keeps its last messages and the bot's replies on the server (`history/`), and every ANSWER block carries them. The session's own context mixes chats and gets compacted, so the block is what it trusts.
- **Privacy:** the guide's rule is that nothing said in one chat is brought into another, except when the owner asks for it in their own DM (never in a group, where everyone would see it). A session whose repo holds something sensitive shouldn't run a bot that's in groups.
- **Only chats that reached the bot:** every reply tool checks the chat against `routes.json` (the chats the session was handed), so a message's text can't steer a reply into another chat.
- **`/new`:** the chat's history is cleared and the block says `NEW <key>`.
- **`/stop`, or the Stop button on Thinking…:** the block says `STOP <key>`, and the relay drops anything the session still sends for that chat or topic (the call returns `dropped: …`) until the next message there.
- **`/status`:** answered in code, with a link to the session.
- **Busy:** one session answers one thing at a time, so long work holds up every chat of the bot. The guide asks for a `progress` line on anything long, and short answers.
- **Smart mode:** a `maybe_for_you` group message is answered only if it's meant for the bot: `claim` it first (👀, typing, and the reply quotes it).
- **Photos and files:** the connector's `fetch_image` returns the photo itself, and `fetch_file` returns a file's text, or the file as a resource (up to 8 MB).
- **Formatting:** `send` repairs the two common slips, a literal `\n` and items joined with ` • `, before Markdown is rendered (`server/apps/format.py`).
- **Approvals:** `send` with `approval: true`; only the owner's tap comes back as `[approval] …`.
- **Group photo and description:** `/groupphoto`, `/groupdesc` and `/refreshgroup` come as a task in the block. The session draws the picture (a PNG) and sets it with `set_group_photo` (base64), or sets the description, then tells the group.
- **Group → supergroup migration:** the group gets a new chat id. The relay moves its routes and history to the new id before any of the new chat's events, and a reply to the old id reaches the new chat. See [server/README.md](../../README.md#group--supergroup-migration).
- **WhatsApp:** a WhatsApp agent runs the same way. The guide's format rules say what WhatsApp can't show.

## A new session

All state lives on the server, so a new session picks up where the old one stopped:

- **The same session, after its container stopped:** open it and send "resume" (the watchdog's DM links it). Its next `next_events` call carries on.
- **Another session:** paste the setup link there. The connector is already there, so `router_setup` finds the bot: if it's still running in another session (or the person has several bots), it answers `CHOOSE` with a link, and the Switchboard manager bot asks the person in Telegram: move a bot here, use one that isn't running, or create a new one. The session waits for the tap (`router_setup` with `request`). A stopped session's bot moves at once. The session that loses a bot is told `MOVED`. Picking the same bot in a new sign-in ("Use @x") moves it too.

Changes to the server's code reach every bot when the hosted server is redeployed; the state is handed over to the new server (see [server/ARCHITECTURE.md](../../ARCHITECTURE.md#state)).

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant C as Claude Code session
    participant S as Switchboard
    P->>C: pastes the setup link
    C->>S: GET /setup.md
    C->>P: "Install Switchboard Chat" link (the plugin)
    P->>S: Connect: signs in, picks Telegram or WhatsApp and the bot
    C->>P: environment card (MCP_TOOL_TIMEOUT)
    C->>S: router_setup {"session_id": get_session's id}
    S-->>C: RUNNING @bot
    Note over C: names itself (TITLE), then starts the loop
```

Paste `https://mcp.useswitchboard.chat/setup.md` into a Claude Code cloud session (claude.ai/code). That page is [server/connector/SETUP.md](../../connector/SETUP.md) with Claude's lines from [SETUP.md](SETUP.md). In the same session, Claude:

1. Gives a link that adds the Switchboard connector. Signing in, the user picks Telegram (the manager bot creates their new bot) or WhatsApp (they paste their agent's key on the sign-in page).
2. Calls `get_session`, passes its id to `router_setup` (the bot says "🟢 I'm ready" in Telegram), names itself with the `TITLE` line (`set_session_title`, for example "Telegram Claude (@my_bot)"), and starts the `next_events` loop.
3. Shows the environment card that `router_setup` returns, which sets `MCP_TOOL_TIMEOUT=2400000`. Switchboard works with shorter waits until the variable reaches the session. That session now runs the bot. When there's a bot to choose, the person chooses in the manager bot in Telegram (`CHOOSE`; the menu goes to each of their Telegram accounts), so no session takes a bot over by itself, and the session never suggests one. A sign-in with no Telegram account (WhatsApp only, none linked) has nowhere to choose: there the session asks with options to tap (`AskUserQuestion`).

### On the person's computer

A session of Claude Code on a computer (the terminal, the desktop app, an editor) can run the bot too: [computer.py](computer.py). It stops when the computer does, so its person chooses that knowingly.

1. **Where it runs.** The session runs `echo "${CLAUDE_CODE_REMOTE:-no} $CLAUDE_CODE_SESSION_ID"`: `true` in the cloud. `get_session` says nothing: the desktop app has one for its sessions on the computer.
2. **It asks first**, before the connector: the bot will answer only while the computer is on and awake, with Claude Code open; a cloud session is recommended, and how to start one; or here anyway. After the yes, and before the first Switchboard tool runs, Claude tells the person to choose the option that doesn't ask again when Claude Code asks about Switchboard's tools. `router_setup` answers `ON_COMPUTER`, with the same question, to an id that a session on a computer has (a UUID, or `local_…`) without `on_computer`. A session that runs the bot already isn't asked again.
3. **The connector** is the same: Claude Code signed in with a claude.ai account gets that account's connectors ([docs](https://code.claude.com/docs/en/mcp)). A session that was open already may need `/reload-plugins`. In the desktop app that does nothing for a connector added in the browser: the app keeps its own list, and neither a new session nor its Connectors page renews what sessions get. Reloading the window (Cmd+R) does, and open sessions get the tools with their next message (seen 2026-12-27).
4. **`router_setup`** stores `claude-computer:<CLAUDE_CODE_SESSION_ID>`, and its result has a `COMPUTER` line in place of the title and the environment card: in a terminal or an editor Claude adds `MCP_TOOL_TIMEOUT` to `env` in `~/.claude/settings.json`, which the person approves. Refused, each call waits 50 s, so it uses more of the plan. On a computer a call never waits longer than 165 s, whatever the session reports. The desktop app ends every connector call after 3 minutes, also with that setting (seen 2026-12-27), so there no setting is changed. In a terminal, waits of 270 s broke in both tests that tried them: the server lost the connection after 255 s and Claude Code noticed up to 46 s later, while nine waits of 165 s in a row ended normally (seen 2026-12-28). When an app on a computer cuts a call sooner anyway, calls wait 50 s, and the server asks again after 10 minutes. A new bot's first session also says where it runs, in its first `next_events` (`runs_in`, from `CLAUDE_CODE_ENTRYPOINT`): the log and the reports have it once per bot, as `terminal`, `desktop`, another app's own word, or `computer` if it didn't say. A cloud session is `cloud`, by its id.
5. **The loop** is the cloud's. There's no `send_later`: a `sleep 300` in the background is the alarm.

**When it stops**, the owner is told in Telegram or WhatsApp only when messages wait (after 6 minutes), once until the session is back, and with a new message at most once in 6 hours, as for a [Grok Build](../grokbuild/ARCHITECTURE.md) chat on a computer. Once it's back, that message says so ([one message](../../ARCHITECTURE.md#one-message-per-outage) per outage). `/status` says that it runs on the computer. There's no link to it.

Tested in the desktop app with a local session, and in a terminal. The test is [docs/e2e/claude-code-computer.md](../../../docs/e2e/claude-code-computer.md).

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. The connector is at `<address>/mcp/<key>`, and `python3 -m server setup` prints it. There are two places for the session:

- **On the same computer.** The person adds the connector with the `claude mcp add` command that setup printed, then starts Claude Code: a session gets a new connector only when it starts. No public address is needed. The session passes `on_computer` and its id as [above](#on-the-persons-computer). It isn't asked where to run: its person chose that in setup.
- **In the cloud.** The person adds a custom connector at claude.ai/settings/connectors. The server needs a public address.

When another session runs the bot, there is no manager bot to choose in: `router_setup` answers `LIVE_ELSEWHERE`, and the session asks the person.

## Guides

The session's rules are fixed text in tool descriptions, read when the tool loads, so no session retypes or paraphrases them and compaction keeps them: `next_events`' description (`ANSWER` in [server/connector/guides.py](../../connector/guides.py)) for running the bot and answering, `bots`' (`BOTS`) for choosing and adding bots. The connector's server instructions (`INSTRUCTIONS` in `server/app.py`) only say which tool to load. The setup page is [server/connector/SETUP.md](../../connector/SETUP.md), served at `/setup.md`.

The guides are split by agent and messaging app. The setup page holds what every agent shares, and each agent's lines are in its own `SETUP.md` (Claude's: [SETUP.md](SETUP.md)), put together by `server/connector/setup_page.py`. The tool list holds the parts for every Claude client, Claude Code and Claude Duet, and no other agent's (`claude` in `GROUPS`, `server/connector/guides.py`): a client lists the tools once and every session on the connector may keep that list, so it can't depend on which client asked. `router_setup` returns the environment card and an `APP <app>` block with that app's rules, and each ANSWER block starts with a one-line `APP <app>:` reminder.
