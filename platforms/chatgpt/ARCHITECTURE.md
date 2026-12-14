# ChatGPT platform (Codex chats and Dot)

## Architecture

ChatGPT runs a bot through the same **Switchboard connector** Claude uses: the person adds it in ChatGPT as a custom MCP server, and a chat that runs the bot loops on `next_events` and answers every chat of it itself. Two kinds of ChatGPT chat can do this:

- **Codex**: a Work chat in the ChatGPT app or chatgpt.com (Codex's "Work" mode), with the connector on.
- **Dot**: ChatGPT's personal assistant, which uses the account's connectors.

Hosted Codex cloud tasks (`codex exec --cloud`) are not a ChatGPT platform: they are out of scope here.

How the server itself works is in [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md). The loop, the ANSWER block and the reply tools are Claude's: see [platforms/claude/ARCHITECTURE.md](../claude/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · Thinking…"]
        mcp["Switchboard connector<br/>next_events · send · …"]
    end
    chat["ChatGPT chat<br/>(a Codex Work chat, or Dot)<br/>loops on next_events inside one turn"]
    tg -- "webhook" --> relay --> mcp
    chat -- "next_events (waits up to 90 s)" --> mcp
    mcp -- "ANSWER block" --> chat
    chat -- "send" --> mcp -- replies --> tg
```

**Which agent.** ChatGPT's connector registers `https://chatgpt.com/connector/oauth/<id>` as its OAuth callback (client name "ChatGPT"), so its tokens are marked `chatgpt` (`_platform_of` in `cloud/oauth.py`). The sign-in page and the manager bot say ChatGPT. Codex chats and Dot share that callback, so the sign-in can't tell them apart: both are "ChatGPT".

**Codex or Dot.** Their MCP clients differ: a Work chat's calls come with User-Agent `openai-mcp/1.0.0 (Codex)`, Dot's with plain `openai-mcp/1.0.0` (seen 2026-12-15). `router_setup` from a ChatGPT token gets `agent` "codex" or "dot" from that header (`chatgpt_kind` in `cloud/app.py`; the model can't pass it), and the bot takes that one's name and picture, as a Duet bot takes Claude Duet's:

| Chat | Bot name | Bot picture |
|---|---|---|
| Codex (Work chat) | Codex | the Codex mark on white (`cloud/static/codex-avatar.png`) |
| Dot | Dot's own name: `router_setup` takes `name` from Dot only (its profile name; ChatGPT lets the user rename a Dot); "Dot" without one | Blossie, Dot's default look, from ChatGPT's own assets (`cloud/static/dot-avatar.png`) |

Dot's picture can be changed in ChatGPT (a set of characters, or a custom one), but Dot can't see which one it has, or get the image, so the bot always shows the default. A bot whose loop started before this (agent still "ChatGPT") takes the right one at its chat's next `next_events` call (`chatgpt_seen` in `cloud/bot.py`). Never a generated picture.

**Nothing wakes a ChatGPT chat.** ChatGPT has no hooks, no background commands and no channels, so the chat must hold the loop inside its own turn: call `next_events`, handle the ANSWER block, call it again at once. While its turn runs, the bot answers; when the turn ends, it doesn't. The guide in `next_events`' description (`Loop (ChatGPT)` in `cloud/guides.py`) tells it never to end the turn, and the watchdog DMs the owner when the loop stops, with how to restart it (send "continue" in that chat).

**Waits.** ChatGPT ends a connector call after about 120 s, whether or not the server sends SSE pings (the call fails with "MCP request timed out"). There's no `MCP_TOOL_TIMEOUT` to ask about, so a ChatGPT token never gets `CHECK_TIMEOUT`: each `next_events` call waits up to `CLOUD_CHATGPT_WAIT` (default 90 s).

**Sessions.** ChatGPT opens a new MCP session (`Mcp-Session-Id`) for every tool call, so the server can't tell its chats apart by session. A ChatGPT chat makes up one id for itself and passes it as `session_id` to `router_setup` and `bots`; the server stores it as `chatgpt:<id>` (`chatgpt_session` in `cloud/app.py`). The person sees "a ChatGPT chat (<id>)" where a Claude session shows its claude.ai/code link.

| Component | Where it runs | Role |
|---|---|---|
| `cloud/oauth.py` | the cloud | `_platform_of`: a chatgpt.com callback makes a `chatgpt` token; the sign-in page shows ChatGPT's mark (`cloud/static/chatgpt-mark.svg`). |
| `cloud/app.py` | the cloud | A `chatgpt` token gets the session tools (`router_setup`, `next_events`, the reply tools) and the account tools (`bots`, `add_bot`), with its `session_id` stored as `chatgpt:<id>`. |
| `cloud/bot.py` | the cloud | `next_events(chatgpt=True)`: waits of `CHATGPT_WAIT`, no `CHECK_TIMEOUT`. The watchdog's DM tells the owner how to restart a ChatGPT chat. |
| `cloud/guides.py` | the cloud | `Setup (ChatGPT)` and `Loop (ChatGPT)` in the ANSWER guide (`next_events`' description). |

## Session model

The same as Claude's: one chat runs a bot and answers every chat of it. The differences:

| | Claude Code | ChatGPT |
|---|---|---|
| Waking | `next_events` moved to the background wakes the session | nothing: the loop runs inside one turn |
| Wait per call | up to 270 s, set from `MCP_TOOL_TIMEOUT` | up to 90 s (ChatGPT ends a call at ~120 s) |
| Session id | `get_session`'s id | an id the chat makes up, stored as `chatgpt:<id>` |
| When the loop stops | Claude Code resumes it from the alarm | the owner sends "continue" in that chat |
| `/status` | links the session | names the ChatGPT chat by its id |

**One Dot per ChatGPT account.** Dot is one assistant per account, so it runs one bot. More bots run in Codex Work chats, one per chat.

## Setup

1. In ChatGPT: **Plugins → Add → Add custom MCP server**: name `Switchboard`, URL `https://mcp.useswitchboard.chat/mcp`, authentication OAuth. ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs).
2. In a new Work chat with the connector on, or to Dot: "Start Switchboard". The connector's instructions point the chat at `next_events`' guide, so no setup link is needed (ChatGPT's chats often can't fetch `/setup.md` anyway).
3. The chat calls `router_setup` with its id. `RUNNING @<bot>` means it runs the bot; then it loops.

## Limits

- **The bot answers only while the chat's turn runs.** A long turn is fine, but ChatGPT ends it eventually: in a test, a Work chat looped about 2 hours (165 calls) before ChatGPT ended the turn on its own. The owner then gets the watchdog's DM, and "continue" in that chat restarts it.
- **Models.** Use a model that keeps tool-calling in a long turn. Tests used GPT-6.2 Sol.
- **WhatsApp.** The sign-in offers WhatsApp too, as for Claude; tests so far used Telegram.
