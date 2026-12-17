# Dot platform (ChatGPT's personal assistant)

## Architecture

**Dot** is ChatGPT's personal assistant, which uses the account's connectors. It runs a bot through the same **Switchboard connector** as a ChatGPT Work chat, and answers every chat of it itself. A message to the bot wakes Dot with an **MCP event**, in its own chat. The bot takes Dot's own name and picture.

What it shares with ChatGPT Work chats (the sign-in as ChatGPT, MCP events, sessions) is in [server/agents/chatgpt/ARCHITECTURE.md](../chatgpt/ARCHITECTURE.md). The ANSWER block and the reply tools are Claude's: see [server/agents/claude/ARCHITECTURE.md](../claude/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's relay<br/>access · Thinking…"]
        mcp["Switchboard connector<br/>next_events · send · …"]
    end
    dot["Dot"]
    openai["ChatGPT's event webhook"]
    tg -- "webhook" --> relay --> mcp
    mcp -- "bot.message event (signed)" --> openai -- "a new turn" --> dot
    dot -- "next_events (always returns at once)" --> mcp
    mcp -- "ANSWER block" --> dot
    dot -- "send" --> mcp -- replies --> tg
```

**Which agent.** Dot signs in as ChatGPT (the same OAuth callback). Its MCP client differs from a Work chat's: Dot's calls come with plain User-Agent `openai-mcp/1.0.0`, a Work chat's with `openai-mcp/1.0.0 (Codex)` (seen 2026-12-15). `router_setup` from a ChatGPT token gets `agent` "dot" from that header (`chatgpt_kind` in `server/app.py`; the model can't pass it).

**Dot's name.** `router_setup` takes `name` from Dot only. Dot reads it from its saved profile; ChatGPT lets the user rename a Dot, and after a rename Dot calls `router_setup` again. "Dot" without one. Tested: a Dot renamed "Habibibibi" named its bot that.

**Dot's picture.** Without its own, the bot shows Blossie, Dot's default look, from ChatGPT's own assets (`server/static/dot-avatar.png`). Dot passes its profile picture's URL as `picture` in its first `router_setup` call (from `persistent.oaistatic.com` only, `CLOUD_DOT_PICTURE_HOSTS`; `dot_picture` in `server/bot.py`). If it didn't, the reply's PICTURE step comes first, before the events step: placed after it, Dot subscribed and ended its turn without the picture (2026-12-16), and the log now says `dot: no picture in router_setup`. Dot's private profile tool also returns its look as a PNG preview, and Dot's workspace can send it out with `curl`. So `router_setup` also returns a PICTURE link, `POST /dot-avatar/<bot>/<token>`, which is one-time and good for 10 minutes. Dot saves its PNG and uploads it there. The server takes PNG or JPEG up to 1 MB, puts it on Dot's soft blue background (`framed` in `server/bot.py`) and makes it the bot's picture, which wins over the default. Dot asks the owner before it sends to a new address; if the owner says no, the bot keeps Blossie. Tested 2026-12-15: a 512×512 PNG; Telegram showed it on the bot. Never a generated picture.

**MCP events wake Dot.** `router_setup` tells Dot to subscribe to `bot.message` (its LISTEN line; how the server delivers events is on [ChatGPT's page](../chatgpt/ARCHITECTURE.md)). The event runs in Dot's own chat, not a separate task: Dot wakes, calls `next_events` (which returns the held batch) and answers. Dot never waits in its own chat: its `next_events` always returns at once, and adds `NOT_SUBSCRIBED` (subscribe now) when it has no subscription. Every turn of Dot's starts with one `next_events` call (`Loop (Dot)` in `server/connector/guides.py`), so an event that came while Dot was busy is still answered. If an event's batch is still unfetched after `DOT_MISSED_S` (`CLOUD_DOT_MISSED_S`, 150 s), the bot DMs the owner "Dot didn't pick up new messages… send: continue", once per missed event.

Tested on staging, 2026-12-15: a custom connector (added by URL) gets `events/list` after Refresh tools; Dot subscribed when asked, the event ran in Dot's own chat, and three DMs within two minutes were each answered in 26-37 s (event sent about 5 s after the message). ChatGPT's task definition shows `"max_iterations_per_hour": 2` with `"timing_mode": "condition_watch"`: that limits scheduled runs, not events.

The waiter task Dot used before events (`wait_dot`, removed 2026-12-16) is gone; a waiter still running from then gets `EVENTS` and finishes.

| Component | Where it runs | Role |
|---|---|---|
| `server/app.py` | the cloud | `chatgpt_kind`: plain `openai-mcp` is Dot; `POST /dot-avatar/<bot>/<token>`, the one-time picture upload. |
| `server/bot.py` | the cloud | `router_setup` for Dot: its `name` and `picture` (`dot_picture`, `take_dot_avatar`, `framed`), the PICTURE step; `next_events` always returns at once (`NOT_SUBSCRIBED`); `DOT_MISSED_S` and the owner's DM. |
| `server/connector/guides.py` | the cloud | `Setup (ChatGPT)` (Dot's name and picture in the first call) and `Loop (Dot)` in the ANSWER guide (`next_events`' description). |
| `server/static/dot-avatar.png` | the cloud | Blossie, the bot's picture until Dot gives its own. |

## Session model

The same as Claude's: Dot runs a bot and answers every chat of it. The differences:

| | Claude Code | Dot |
|---|---|---|
| Waking | `next_events` moved to the background wakes the session | MCP events: each starts a new turn in Dot's chat |
| Wait per call | up to 270 s, set from `MCP_TOOL_TIMEOUT` | none: `next_events` always returns at once |
| Session id | `get_session`'s id | `dot`, stored as `chatgpt:dot` |
| When it stops answering | Claude Code resumes it from the alarm | a missed event DMs the owner to send "continue" to Dot |
| `/status` | links the session | says Dot answers every chat |

**One Dot per ChatGPT account.** Dot is one assistant per account, so it runs one bot. More bots run in Work chats or Codex threads, one per chat.

## Setup

1. Add the connector in ChatGPT, as for a Work chat ([server/agents/chatgpt/ARCHITECTURE.md](../chatgpt/ARCHITECTURE.md#setup)), then tell Dot "done, start listening".
2. To Dot: "Start Switchboard".
3. Dot calls `router_setup` with `session_id` "dot", its name and picture. `RUNNING @<bot>` means it runs the bot. Dot then subscribes to `bot.message` (the LISTEN line) and ends its turn.

End-to-end test: [docs/e2e/dot.md](../../../docs/e2e/dot.md).
