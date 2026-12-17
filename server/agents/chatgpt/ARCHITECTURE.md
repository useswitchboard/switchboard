# ChatGPT platform (Work chats)

## Architecture

ChatGPT runs a bot through the same **Switchboard connector** Claude uses: the person adds it in ChatGPT as a custom MCP server, and one chat runs the bot and answers every chat of it itself. This page is the **Work chat**: a chat in Work mode, in the ChatGPT app or chatgpt.com, with the connector on. A message to the bot wakes it with an **MCP event**. The bot is named ChatGPT.

Two other ChatGPT chats run bots through the same connector, each with its own page: a **Codex thread** ([server/agents/codex/ARCHITECTURE.md](../codex/ARCHITECTURE.md)), which can't subscribe to events and loops in its turn, and **Dot**, ChatGPT's personal assistant ([server/agents/dot/ARCHITECTURE.md](../dot/ARCHITECTURE.md)). What they share is on this page: the sign-in, how the server tells them apart, MCP events, sessions and waits.

ChatGPT's plain chat mode can't subscribe to events (its Automations have no event sources) and isn't a target. `codex exec --cloud` tasks started from the CLI are out of scope.

How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md). The ANSWER block and the reply tools are Claude's: see [server/agents/claude/ARCHITECTURE.md](../claude/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's relay<br/>access · Thinking…"]
        mcp["Switchboard connector<br/>next_events · send · …"]
    end
    chat["ChatGPT Work chat"]
    openai["ChatGPT's event webhook"]
    tg -- "webhook" --> relay --> mcp
    mcp -- "bot.message event (signed)" --> openai -- "a new turn" --> chat
    chat -- "next_events (returns at once)" --> mcp
    mcp -- "ANSWER block" --> chat
    chat -- "send" --> mcp -- replies --> tg
```

**Which agent.** ChatGPT's connector registers `https://chatgpt.com/connector/oauth/<id>` as its OAuth callback (client name "ChatGPT"), so its tokens are marked `chatgpt` (`_platform_of` in `server/account/oauth.py`). The sign-in page and the manager bot say ChatGPT. Work chats, Codex threads and Dot share that callback, so the sign-in can't tell them apart: all are "ChatGPT".

**Work chat, Codex thread or Dot.** The server tells them apart at `router_setup`, and the bot takes that one's name and picture, as a Duet bot takes Claude Duet's:

- A Work chat's calls come with User-Agent `openai-mcp/1.0.0 (Codex)`, Dot's with plain `openai-mcp/1.0.0` (seen 2026-12-15). `router_setup` from a ChatGPT token gets `agent` "codex" or "dot" from that header (`chatgpt_kind` in `server/app.py`; the model can't pass it).
- A Codex thread is the same MCP client as a Work chat (same User-Agent and `_meta`: an `exec-` call id, `sessionId`, `windowId`; seen 2026-12-16), so it says so itself: it passes `app: "codex"` to `router_setup` (the guide says so).

| Chat | Bot name | Bot picture |
|---|---|---|
| Work chat | ChatGPT | the OpenAI mark on white (`server/static/chatgpt-avatar.png`) |
| Codex thread | Codex | the Codex mark on white (`server/static/codex-avatar.png`) |
| Dot | Dot's own name | Dot's own picture, else Blossie ([Dot's page](../dot/ARCHITECTURE.md)) |

A bot whose loop started before this (agent still "ChatGPT") takes the right one at its chat's next `next_events` call (`chatgpt_seen` in `server/bot.py`). Never a generated picture.

**MCP events** ([OpenAI: MCP Events](https://developers.openai.com/plugins/build/mcp-events)). The connector declares `events` (for ChatGPT only) and one event, `bot.message` with `{"bot": "@<bot>"}` (`server/connector/mcp_events.py`). `router_setup` tells the chat to subscribe (its LISTEN line). ChatGPT calls `events/subscribe` with a webhook URL and a `whsec_` secret; the server checks the bot is the sign-in's, verifies the callback with a challenge, and keeps the subscription in `_cloud/events.json` (persisted). Every second, a bot with a subscription checks for new messages (`event_tick`): a new batch is held for the chat and POSTed as a signed event (Standard Webhooks); the chat wakes in a new turn, calls `next_events` (which returns the held batch at once) and answers. A batch not fetched is sent again after `REWAKE_S`. While a chat is subscribed, the tick counts as listening for the watchdog.

**The Work chat's subscription.** A Work chat has a subscribe tool for the connector's events (`mcp__codex_apps__<connector>_subscribe_to_events`: a title, a prompt, and triggers `{event: "bot.message", params: {bot}}`); each event runs that prompt as a new turn in the same chat. `router_setup` gives it a LISTEN line with the prompt ("call next_events … and handle what it returns"), and the chat may end its turn. A missed event DMs the owner ("ChatGPT didn't pick up new messages… open the bot's ChatGPT Work chat and send: continue"). A Work chat that didn't subscribe loops in its turn, as a Codex thread does. Tested on staging, 2026-12-15 (GPT-6.2 Sol Light): "Start Switchboard" in a new Work chat set up the bot, subscribed 5 s later and ended its turn; DMs were answered in 31-41 s, each in a new turn of that chat.

**Moving a bot ends the old chat's events.** When `router_setup` moves a bot to another chat, the old chat's subscriptions end (`EVENTS.moved`), and their URLs are kept in `_revoked` in `events.json`: ChatGPT renews a subscription by subscribing again, and that renewal is refused ("now runs in another chat"), so two chats never answer one bot. A new subscription from the new chat is accepted.

**ChatGPT caches a connector's tools.** After a server change, open Settings → Plugins → the connector → Settings → **Refresh tools**.

**Waits.** ChatGPT ends a connector call after about 120 s, whether or not the server sends SSE pings (the call fails with "MCP request timed out"). There's no `MCP_TOOL_TIMEOUT` to ask about, so a ChatGPT token never gets `CHECK_TIMEOUT`: a `next_events` call that waits (a chat that isn't subscribed) waits up to `CLOUD_CHATGPT_WAIT` (default 90 s).

**Sessions.** ChatGPT opens a new MCP session (`Mcp-Session-Id`) for every tool call, so the server can't tell its chats apart by session. A ChatGPT chat makes up one id for itself and passes it as `session_id` to `router_setup` and `bots`; the server stores it as `chatgpt:<id>` (`chatgpt_session` in `server/app.py`). The person sees "a ChatGPT chat (<id>)" where a Claude session shows its claude.ai/code link.

| Component | Where it runs | Role |
|---|---|---|
| `server/account/oauth.py` | the cloud | `_platform_of`: a chatgpt.com callback makes a `chatgpt` token; the sign-in page shows ChatGPT's mark (`server/static/chatgpt-mark.svg`, the OpenAI mark). |
| `server/app.py` | the cloud | A `chatgpt` token gets the session tools (`router_setup`, `next_events`, the reply tools) and the account tools (`bots`, `add_bot`), with its `session_id` stored as `chatgpt:<id>`; `chatgpt_kind` tells a Work chat or Codex thread from Dot. |
| `server/bot.py` | the cloud | `next_events(chatgpt=True)`: returns at once for a subscribed chat or Dot (Dot gets `NOT_SUBSCRIBED` if it isn't), otherwise waits up to `CHATGPT_WAIT`; no `CHECK_TIMEOUT`. The watchdog's DM tells the owner how to restart the chat. |
| `server/connector/mcp_events.py` | the cloud | MCP events: `events/list`, `events/subscribe` (challenge-verified webhook, `whsec_` secret), `events/unsubscribe`; signed delivery with retries; subscriptions and `_revoked` in `_cloud/events.json`; `moved` when a bot changes chat. |
| `server/app.py` `_events_loop` | the cloud | Every second, each subscribed bot's `event_tick` (in `server/bot.py`) holds a new batch and delivers it as `bot.message`, again after `REWAKE_S` if it isn't fetched. |
| `server/connector/guides.py` | the cloud | `Setup (ChatGPT)` and `Loop (Codex)` in the ANSWER guide (`next_events`' description): the Work chat's loop part is named for its MCP client, which it shares with Codex threads. |

## Session model

The same as Claude's: one chat runs a bot and answers every chat of it. The differences:

| | Claude Code | ChatGPT Work chat |
|---|---|---|
| Waking | `next_events` moved to the background wakes the session | MCP events: each starts a new turn |
| Wait per call | up to 270 s, set from `MCP_TOOL_TIMEOUT` | none while subscribed (`next_events` returns at once); up to 90 s otherwise |
| Session id | `get_session`'s id | an id the chat makes up, stored as `chatgpt:<id>` |
| When the loop stops | Claude Code resumes it from the alarm | there's no loop to stop; a missed event DMs the owner to send "continue" |
| `/status` | links the session | names the Work chat by its id |

## Setup

1. In ChatGPT: open chatgpt.com/plugins → **Add** → **Add custom MCP server**: name `Switchboard Chat`, URL `https://mcp.useswitchboard.chat/mcp`; tick "I understand" and **Create as a plugin**, then say "@Switchboard Chat installed". ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs).
2. In a new Work chat with the connector on: "Start Switchboard". The connector's instructions point the chat at `next_events`' guide, so no setup link is needed (ChatGPT's chats often can't fetch `/setup.md` anyway).
3. The chat calls `router_setup` with its id. `RUNNING @<bot>` means it runs the bot. It then subscribes to `bot.message` (the LISTEN line) and ends its turn.

## Limits

- **Models.** Use a model that keeps tool-calling. Tests used GPT-6.2 Sol.
- **WhatsApp.** The sign-in offers WhatsApp too, as for Claude; tests so far used Telegram.
