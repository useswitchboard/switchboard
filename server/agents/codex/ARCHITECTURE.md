# Codex platform (Codex threads in ChatGPT)

## Architecture

A **Codex thread** is a thread in ChatGPT's Codex section; it runs on a Codex Cloud Linux machine (`/workspace`). It runs a bot through the same **Switchboard connector** as a ChatGPT Work chat, and answers every chat of it itself. Unlike a Work chat, nothing can wake it: it has no subscribe tool for MCP events (checked 2026-12-16), so it **loops on `next_events` inside its own turn**. The bot is named Codex.

What it shares with ChatGPT Work chats (the sign-in as ChatGPT, sessions, waits) is in [server/agents/chatgpt/ARCHITECTURE.md](../chatgpt/ARCHITECTURE.md). The ANSWER block and the reply tools are Claude's: see [server/agents/claude/ARCHITECTURE.md](../claude/ARCHITECTURE.md). `codex exec --cloud` tasks started from the CLI are out of scope.

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's relay<br/>access · Thinking…"]
        mcp["Switchboard connector<br/>next_events · send · …"]
    end
    thread["Codex thread<br/>(one turn, looping)"]
    tg -- "webhook" --> relay --> mcp
    thread -- "next_events (waits up to 90 s, again and again)" --> mcp
    mcp -- "ANSWER block" --> thread
    thread -- "send" --> mcp -- replies --> tg
```

**Which agent.** A Codex thread signs in as ChatGPT (the same OAuth callback), and its MCP client is the same as a Work chat's: same User-Agent (`openai-mcp/1.0.0 (Codex)`) and the same `_meta` (an `exec-` call id, `sessionId`, `windowId`; seen 2026-12-16). So the server can't tell it from a Work chat: the thread says so itself, passing `app: "codex"` to `router_setup` (the setup guide tells it to, when it's in ChatGPT's Codex section with a `/workspace` shell). The server stores that as `chatgpt_app` "codex", and the bot is named Codex, with the Codex mark on white (`server/static/codex-avatar.png`).

**Nothing wakes the thread.** ChatGPT has no hooks, no background commands and no channels for Codex, so the thread must hold the loop inside its own turn: call `next_events`, handle the ANSWER block, call it again at once. While its turn runs, the bot answers; when the turn ends, it doesn't. The guide in `next_events`' description (`Loop (Codex)` in `server/connector/guides.py`) tells it never to end the turn.

**Waits.** ChatGPT ends a connector call after about 120 s, so each `next_events` call waits up to `CLOUD_CHATGPT_WAIT` (default 90 s), with no `CHECK_TIMEOUT`. Each call counts as listening for the watchdog.

**When the loop stops.** The watchdog DMs the owner when no `next_events` call has come for `CLOUD_WATCHDOG_S`: "Codex stopped listening, so messages to this bot aren't answered right now", with how to restart it (open the bot's Codex thread in ChatGPT and send "continue").

| Component | Where it runs | Role |
|---|---|---|
| `server/bot.py` | the cloud | `router_setup` with `app: "codex"` names the bot Codex (`chatgpt_name`); `next_events(chatgpt=True)` waits up to `CHATGPT_WAIT`; the watchdog's DM says how to restart the thread. |
| `server/connector/guides.py` | the cloud | `Setup (ChatGPT)` (add `app: "codex"`) and `Loop (Codex)` in the ANSWER guide (`next_events`' description). |
| `server/static/codex-avatar.png` | the cloud | The bot's picture: the Codex mark (LobeHub Icons, MIT) on white. |

## Session model

The same as Claude's: one thread runs a bot and answers every chat of it. The differences:

| | Claude Code | Codex thread |
|---|---|---|
| Waking | `next_events` moved to the background wakes the session | nothing: the loop runs inside one turn |
| Wait per call | up to 270 s, set from `MCP_TOOL_TIMEOUT` | up to 90 s (ChatGPT ends a call at ~120 s) |
| Session id | `get_session`'s id | an id the thread makes up, stored as `chatgpt:<id>` |
| When the loop stops | Claude Code resumes it from the alarm | the owner sends "continue" in that thread |
| `/status` | links the session | names the Codex thread by its id |

## Setup

1. Add the connector in ChatGPT, as for a Work chat ([server/agents/chatgpt/ARCHITECTURE.md](../chatgpt/ARCHITECTURE.md#setup)).
2. In a new Codex thread with the connector on: "Start Switchboard".
3. The thread calls `router_setup` with its id and `app: "codex"`. `RUNNING @<bot>` means it runs the bot, and it loops on `next_events` from then on.

End-to-end test: [docs/e2e/codex.md](../../../docs/e2e/codex.md).

## Limits

- **The bot answers only while the thread's turn runs.** A long turn is fine, but ChatGPT ends it eventually: in a test, a ChatGPT chat looped about 2 hours (165 calls) before ChatGPT ended the turn on its own. The owner then gets the watchdog's DM, and "continue" in that thread restarts it.
- **Models.** Use a model that keeps tool-calling in a long turn. Tests used GPT-6.2 Sol.
