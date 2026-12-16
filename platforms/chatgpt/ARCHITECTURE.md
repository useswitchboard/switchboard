# ChatGPT platform (Work chats, Codex threads and Dot)

## Architecture

ChatGPT runs a bot through the same **Switchboard connector** Claude uses: the person adds it in ChatGPT as a custom MCP server, and one chat runs the bot and answers every chat of it itself. A message to the bot wakes that chat with an **MCP event** where ChatGPT supports them; elsewhere the chat loops on `next_events` inside its turn. Three kinds of ChatGPT chat can run a bot:

| Chat | What it is | Woken by | The bot is named |
|---|---|---|---|
| **Work chat** | a chat in Work mode, in the ChatGPT app or chatgpt.com, with the connector on | MCP events (it subscribes) | ChatGPT |
| **Codex thread** | a thread in ChatGPT's Codex section; it runs on a Codex Cloud Linux machine (`/workspace`) | nothing: no subscribe tool, so it loops in its turn | Codex |
| **Dot** | ChatGPT's personal assistant, which uses the account's connectors | MCP events; without them, its waiter task | Dot (its own name and picture) |

ChatGPT's plain chat mode can't subscribe to events (its Automations have no event sources) and isn't a target. `codex exec --cloud` tasks started from the CLI are out of scope.

How the server itself works is in [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md). The loop, the ANSWER block and the reply tools are Claude's: see [platforms/claude/ARCHITECTURE.md](../claude/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · Thinking…"]
        mcp["Switchboard connector<br/>next_events · send · …"]
    end
    chat["ChatGPT chat<br/>(a Work chat, a Codex thread, or Dot)"]
    openai["ChatGPT's event webhook"]
    tg -- "webhook" --> relay --> mcp
    mcp -- "bot.message event (signed)" --> openai -- "a new turn" --> chat
    chat -- "next_events (at once with events; else waits up to 90 s, in a loop)" --> mcp
    mcp -- "ANSWER block" --> chat
    chat -- "send" --> mcp -- replies --> tg
```

**Which agent.** ChatGPT's connector registers `https://chatgpt.com/connector/oauth/<id>` as its OAuth callback (client name "ChatGPT"), so its tokens are marked `chatgpt` (`_platform_of` in `cloud/oauth.py`). The sign-in page and the manager bot say ChatGPT. Work chats, Codex threads and Dot share that callback, so the sign-in can't tell them apart: both are "ChatGPT".

**Work chat, Codex thread or Dot.** A Work chat and a Codex thread (ChatGPT's Codex section, which runs on a Codex Cloud Linux machine) are the same MCP client: same User-Agent and the same `_meta` (an `exec-` call id, `sessionId`, `windowId`; seen 2026-12-16). So the server can't tell them apart: a Codex thread passes `app: "codex"` to `router_setup` (the guide says so), and the bot is named Codex; otherwise ChatGPT. Codex threads have no subscribe tool, so they run the in-turn loop. Dot's MCP client differs: a Work chat's calls come with User-Agent `openai-mcp/1.0.0 (Codex)`, Dot's with plain `openai-mcp/1.0.0` (seen 2026-12-15). `router_setup` from a ChatGPT token gets `agent` "codex" or "dot" from that header (`chatgpt_kind` in `cloud/app.py`; the model can't pass it), and the bot takes that one's name and picture, as a Duet bot takes Claude Duet's:

| Chat | Bot name | Bot picture |
|---|---|---|
| ChatGPT Work chat | ChatGPT | the OpenAI mark on white (`cloud/static/chatgpt-avatar.png`) |
| Codex thread (ChatGPT → Codex; it says so with `router_setup`'s `app: "codex"`) | Codex | the Codex mark on white (`cloud/static/codex-avatar.png`) |
| Dot | Dot's own name: `router_setup` takes `name` from Dot only. Dot reads it from its saved profile; ChatGPT lets the user rename a Dot, and after a rename Dot calls `router_setup` again. "Dot" without one. Tested: a Dot renamed "Habibibibi" named its bot that. | Blossie, Dot's default look, from ChatGPT's own assets (`cloud/static/dot-avatar.png`) |

**Dot's own picture.** Dot passes its profile picture's URL as `picture` in its first `router_setup` call (from `persistent.oaistatic.com` only). If it didn't, the reply's PICTURE step comes first, before the events step: placed after it, Dot subscribed and ended its turn without the picture (2026-12-16), and the log now says `dot: no picture in router_setup`. Dot's private profile tool also returns its look as a PNG preview, and Dot's workspace can send it out with `curl`. So `router_setup` (Dot only) also returns a PICTURE link, `POST /dot-avatar/<bot>/<token>`, which is one-time and good for 10 minutes. Dot saves its PNG and uploads it there. The server takes PNG or JPEG up to 1 MB, puts it on Dot's soft blue background (`framed` in `cloud/bot.py`) and makes it the bot's picture, which wins over the default. Dot asks the owner before it sends to a new address; if the owner says no, the bot keeps Blossie. Tested 2026-12-15: a 512×512 PNG; Telegram showed it on the bot. A bot whose loop started before this (agent still "ChatGPT") takes the right one at its chat's next `next_events` call (`chatgpt_seen` in `cloud/bot.py`). Never a generated picture.

**Dot: MCP events wake it** ([OpenAI: MCP Events](https://developers.openai.com/plugins/build/mcp-events)). The connector declares `events` (for ChatGPT only) and one event, `bot.message` with `{"bot": "@<bot>"}` (`cloud/events.py`). `router_setup` tells Dot to subscribe (its LISTEN line). ChatGPT calls `events/subscribe` with a webhook URL and a `whsec_` secret; the server checks the bot is the sign-in's, verifies the callback with a challenge, and keeps the subscription in `_cloud/events.json` (persisted). Every second, a bot with a subscription does the waiter's work itself (`event_tick`): a new batch is held for Dot and POSTed as a signed event (Standard Webhooks); Dot wakes in its own chat, calls `next_events` (which returns the held batch) and answers. A batch Dot hasn't fetched is sent again after `REWAKE_S`, and the missed-wake alert still applies. While a subscription lives, `wait_dot` answers `EVENTS` (the waiter retires) and `next_events` adds no `NO_WAITER`.

Tested on staging, 2026-12-15: a custom connector (added by URL) gets `events/list` after Refresh tools; Dot subscribed when asked, the event ran in Dot's own chat (not a separate task), and three DMs within two minutes were each answered in 26-37 s (event sent about 5 s after the message). ChatGPT's task definition shows `"max_iterations_per_hour": 2` with `"timing_mode": "condition_watch"`: that limits scheduled runs, not events.

**Without events: a waiter task wakes it.** Dot can start background tasks: Codex-style chats that show in Activity. When one finishes, Dot is woken with its result. So Dot never polls in its own chat, which would keep it busy and stuck while the loop runs. `router_setup` gives it a WAITER block (`DOT_WAITER` in `cloud/bot.py`). Dot starts that as a new background task, and the task calls `wait_dot` again and again:

- `wait_dot` waits up to 90 s, like `next_events`.
- When Telegram messages come, the server holds the batch, exactly as for Claude Duet's waker (`_held_answer`), and returns `WAKE` plus that batch. The task finishes with it word for word.
- Dot wakes, calls `next_events`, which returns the held batch at once, and answers. As the last step of its turn, it sends the same waiter task a follow-up, "wait again". So the sidebar holds one "Switchboard waiter", not one per wake. Dot starts a new task only if that one is gone, archived or turned down.
- A newer waiter makes the older one get `SUPERSEDED` (`waker_gen`). If Dot isn't woken, the same batch is offered again after `REWAKE_S`.

What we learned on staging, 2026-12-15:

- **A WAKE that holds the messages wakes Dot; a bare WAKE line didn't always.** Dot calls completion wakes best effort. With a one-line WAKE result, 2 of 4 finishes didn't wake it. Since the result carries the batch, every finish woke it: 3 of 3, 37 s to 2 min 20 s from the Telegram message to the reply. Dot still answers from `next_events`, so nothing is answered twice.
- **A waiter can't wake Dot while Dot's own turn still runs.** So `wait_dot` never returns WAKE in a new waiter's first 20 s (`DOT_SETTLE_S`), and the guide tells Dot to start the waiter as the last step of its turn.
- **Background tasks run with Auto-review.** A task gets its calls turned down when they go against its own earlier instructions: we once reused a task that Dot had been told to stop. The WAITER text never tells it to stop, so the same task can wait again. A follow-up run woke Dot as a new task does (the KIWI test).
- **A wake can still be missed** when the waiter finishes while Dot is busy, for example talking to the owner in ChatGPT (seen 03:04 on 2026-12-15). Two things catch it:
  - Every turn of Dot's starts with one `next_events` call, which returns at once, so any chat with Dot picks up held messages. The guide and `router_setup`'s answer both say so.
  - If a WAKE's batch is still unfetched after `DOT_MISSED_S` (150 s), the bot DMs the owner "Dot didn't pick up new messages… send: continue". It sends this for every missed wake, not once per session.
- **When no waiter runs, Dot is told.** `next_events` adds `NO_WAITER` when no `wait_dot` call is open or was made in the last 15 s, so Dot starts one. If Dot stops altogether, the watchdog DMs the owner, as for Codex: send "continue" to Dot.
- **ChatGPT caches a connector's tools.** After a server change, open Settings → Plugins → the connector → Settings → **Refresh tools**.

The cost: Dot's answer comes 30 s to 2 min after the message, not at once. Its chat stays free the whole time.

**Work chats: MCP events wake them too.** A Work chat has a subscribe tool for the connector's events (`mcp__codex_apps__<connector>_subscribe_to_events`: a title, a prompt, and triggers `{event: "bot.message", params: {bot}}`); each event runs that prompt as a new turn in the same chat. `router_setup` gives a Work chat a LISTEN line with the prompt ("call next_events … and handle what it returns"), and the chat may end its turn. While it's subscribed, the server does the event tick for it as for Dot: `next_events` returns at once, the tick counts as listening, and a missed event DMs the owner ("Codex didn't pick up new messages…"). Tested on staging, 2026-12-15 (GPT-6.2 Sol Light): "Start Switchboard" in a new Work chat set up the bot, subscribed 5 s later and ended its turn; DMs were answered in 31-41 s, each in a new turn of that chat.

**A Codex thread can't subscribe.** It has `next_events` but no subscribe tool (checked 2026-12-16), so it runs the loop below. A Work chat that didn't subscribe does the same.

**Moving a bot ends the old chat's events.** When `router_setup` moves a bot to another chat, the old chat's subscriptions end (`EVENTS.moved`), and their URLs are kept in `_revoked` in `events.json`: ChatGPT renews a subscription by subscribing again, and that renewal is refused ("now runs in another chat"), so two chats never answer one bot. A new subscription from the new chat is accepted. A Dot waiter call still open stops too when the bot leaves Dot or events take over, so it can't take a batch meant for an event.

**Without events, nothing wakes the chat.** ChatGPT has no hooks, no background commands and no channels for Codex, so the chat must hold the loop inside its own turn: call `next_events`, handle the ANSWER block, call it again at once. While its turn runs, the bot answers; when the turn ends, it doesn't. The guide in `next_events`' description (`Loop (Codex)` in `cloud/guides.py`) tells it never to end the turn, and the watchdog DMs the owner when the loop stops, with how to restart it (send "continue" in that chat).

**Waits.** ChatGPT ends a connector call after about 120 s, whether or not the server sends SSE pings (the call fails with "MCP request timed out"). There's no `MCP_TOOL_TIMEOUT` to ask about, so a ChatGPT token never gets `CHECK_TIMEOUT`: each `next_events` call waits up to `CLOUD_CHATGPT_WAIT` (default 90 s).

**Sessions.** ChatGPT opens a new MCP session (`Mcp-Session-Id`) for every tool call, so the server can't tell its chats apart by session. A ChatGPT chat makes up one id for itself and passes it as `session_id` to `router_setup` and `bots`; the server stores it as `chatgpt:<id>` (`chatgpt_session` in `cloud/app.py`). The person sees "a ChatGPT chat (<id>)" where a Claude session shows its claude.ai/code link.

| Component | Where it runs | Role |
|---|---|---|
| `cloud/oauth.py` | the cloud | `_platform_of`: a chatgpt.com callback makes a `chatgpt` token; the sign-in page shows ChatGPT's mark (`cloud/static/chatgpt-mark.svg`, the OpenAI mark). |
| `cloud/app.py` | the cloud | A `chatgpt` token gets the session tools (`router_setup`, `next_events`, the reply tools) and the account tools (`bots`, `add_bot`), with its `session_id` stored as `chatgpt:<id>`. |
| `cloud/bot.py` | the cloud | `next_events(chatgpt=True)`: waits of `CHATGPT_WAIT`, no `CHECK_TIMEOUT`. The watchdog's DM tells the owner how to restart a ChatGPT chat. |
| `cloud/events.py` | the cloud | MCP events: `events/list`, `events/subscribe` (challenge-verified webhook, `whsec_` secret), `events/unsubscribe`; signed delivery with retries; subscriptions and `_revoked` in `_cloud/events.json`; `moved` when a bot changes chat. |
| `cloud/app.py` `_events_loop` | the cloud | Every second, each subscribed bot's `event_tick` (in `cloud/bot.py`) holds a new batch and delivers it as `bot.message`, again after `REWAKE_S` if it isn't fetched. |
| `cloud/guides.py` | the cloud | `Setup (ChatGPT)`, `Loop (Codex)` and `Loop (Dot)` in the ANSWER guide (`next_events`' description). |
| `cloud/bot.py` `wait_dot`, `take_dot_avatar` | the cloud | Dot's waiter (WAKE with the held batch) and its picture: `router_setup` takes `picture`, its profile picture's URL, fetched from `persistent.oaistatic.com` only (`dot_picture`); with only a file, a one-time upload (`POST /dot-avatar/<bot>/<token>` in `cloud/app.py`). |

## Session model

The same as Claude's: one chat runs a bot and answers every chat of it. The differences:

| | Claude Code | ChatGPT |
|---|---|---|
| Waking | `next_events` moved to the background wakes the session | MCP events (Work chats and Dot): each starts a new turn. Codex threads (and a Work chat that didn't subscribe): nothing, the loop runs inside one turn. Dot without events: its waiter task finishing |
| Wait per call | up to 270 s, set from `MCP_TOOL_TIMEOUT` | up to 90 s (ChatGPT ends a call at ~120 s) |
| Session id | `get_session`'s id | an id the chat makes up, stored as `chatgpt:<id>` |
| When the loop stops | Claude Code resumes it from the alarm | with events, there's no loop to stop; otherwise the owner sends "continue" in that chat |
| `/status` | links the session | names the ChatGPT chat by its id |

**One Dot per ChatGPT account.** Dot is one assistant per account, so it runs one bot. More bots run in Work chats or Codex threads, one per chat.

## Setup

1. In ChatGPT: **Plugins → Add → Add custom MCP server**: name `Switchboard`, URL `https://mcp.useswitchboard.chat/mcp`, authentication OAuth. ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs).
2. In a new Work chat or Codex thread with the connector on, or to Dot: "Start Switchboard". The connector's instructions point the chat at `next_events`' guide, so no setup link is needed (ChatGPT's chats often can't fetch `/setup.md` anyway).
3. The chat calls `router_setup` with its id (a Codex thread adds `app: "codex"`). `RUNNING @<bot>` means it runs the bot. A Work chat or Dot then subscribes to `bot.message` (the LISTEN line) and ends its turn; a Codex thread loops.

## Limits

- **Without events, the bot answers only while the chat's turn runs** (Codex threads). A long turn is fine, but ChatGPT ends it eventually: in a test, a Work chat looped about 2 hours (165 calls) before ChatGPT ended the turn on its own. The owner then gets the watchdog's DM, and "continue" in that chat restarts it.
- **Models.** Use a model that keeps tool-calling in a long turn. Tests used GPT-6.2 Sol.
- **WhatsApp.** The sign-in offers WhatsApp too, as for Claude; tests so far used Telegram.
