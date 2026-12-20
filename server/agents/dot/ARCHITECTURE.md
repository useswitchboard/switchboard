# Dot platform (ChatGPT's personal assistant)

## Architecture

**Dot** is ChatGPT's personal assistant, which uses the account's connectors. It runs a bot through the **Switchboard connector**, a custom MCP server added in ChatGPT, and answers every chat of it itself. A message to the bot wakes Dot with an **MCP event**, in its own chat. The bot takes Dot's own name and picture.

How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md). The ANSWER block's format and the reply tools: [What `next_events` returns](../claude/ARCHITECTURE.md#what-next_events-returns).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        tick["event_tick (every second)<br/>holds a new batch"]
        ne["next_events<br/>always at once"]
        tools["reply tools"]
    end
    subgraph gpt["ChatGPT"]
        hook["event webhook"]
        dot["Dot"]
    end
    tick -- "bot.message (signed)" --> hook -- "a new turn in Dot's chat" --> dot
    dot -- "next_events" --> ne
    ne -- "ANSWER block" --> dot
    dot -- "send · progress · skip" --> tools
```

**Which agent.** Dot signs in through ChatGPT's connector (OAuth callback `https://chatgpt.com/connector/oauth/<id>`), so its token is marked `chatgpt` (`_platform_of` in `server/account/oauth.py`). At `router_setup` the server knows Dot by its MCP client: plain User-Agent `openai-mcp/1.0.0` (seen 2026-12-15; `chatgpt_kind` in `server/app.py`; the model can't pass it).

**Sessions.** ChatGPT opens a new MCP session for every tool call, so the server can't tell its chats apart by session: the Dot passes `dot` as `session_id` to `router_setup`, stored as `chatgpt:<id>` (`chatgpt_session` in `server/app.py`).

**Dot's name.** `router_setup` takes `name` from Dot only. Dot reads it from its saved profile; ChatGPT lets the user rename a Dot, and after a rename Dot calls `router_setup` again. "Dot" without one. Tested: a Dot renamed "Habibibibi" named its bot that.

**Dot's picture.** Without its own, the bot shows Blossie, Dot's default look, from ChatGPT's own assets (`server/static/dot-avatar.png`). Dot passes its profile picture's URL as `picture` in its first `router_setup` call (from `persistent.oaistatic.com` only, `CLOUD_DOT_PICTURE_HOSTS`; `dot_picture` in `server/bot.py`). If it didn't, the reply's PICTURE step comes first, before the events step: placed after it, Dot subscribed and ended its turn without the picture (2026-12-16), and the log now says `dot: no picture in router_setup`. Dot's private profile tool also returns its look as a PNG preview, and Dot's workspace can send it out with `curl`. So `router_setup` also returns a PICTURE link, `POST /dot-avatar/<bot>/<token>`, which is one-time and good for 10 minutes. Dot saves its PNG and uploads it there. The server takes PNG or JPEG up to 1 MB, puts it on Dot's soft blue background (`framed` in `server/bot.py`) and makes it the bot's picture, which wins over the default. Dot asks the owner before it sends to a new address; if the owner says no, the bot keeps Blossie. Tested 2026-12-15: a 512×512 PNG; Telegram showed it on the bot. Never a generated picture.

**MCP events wake Dot.** The connector declares `events` (for ChatGPT tokens only) and one event, `bot.message` with `{"bot": "@<bot>"}` ([OpenAI: MCP Events](https://developers.openai.com/plugins/build/mcp-events), `server/connector/mcp_events.py`). `router_setup` tells Dot to subscribe (its LISTEN line). ChatGPT calls `events/subscribe` with a webhook URL and a `whsec_` secret; the server checks the bot is the sign-in's, verifies the callback with a challenge, and keeps the subscription in `_cloud/events.json`. Every second, `event_tick` holds a new batch and POSTs it as a signed event (Standard Webhooks), again after `REWAKE_S` if it isn't fetched. If Dot's bot moves to another chat, its subscription ends (`EVENTS.moved`) and a renewal is refused. The event runs in Dot's own chat, not a separate task: Dot wakes, calls `next_events` (which returns the held batch) and answers. Dot never waits in its own chat: its `next_events` always returns at once, and adds `NOT_SUBSCRIBED` (subscribe now) when it has no subscription. Every turn of Dot's starts with one `next_events` call (`Loop (Dot)` in `server/connector/guides.py`), so an event that came while Dot was busy is still answered. ChatGPT may not run an event that arrives while Dot's turn is still going, so when Dot calls `send` or `skip` while a batch is held, the result ends with `MORE_WAITING` and Dot calls `next_events` again before its turn ends (`TURN_END_TOOLS` in `server/bot.py`). If an event's batch is still unfetched after `DOT_MISSED_S` (`CLOUD_DOT_MISSED_S`, 150 s), the bot DMs the owner "Dot didn't pick up new messages… send: continue", once per missed event.

Tested on staging, 2026-12-15: a custom connector (added by URL) gets `events/list` after Refresh tools; Dot subscribed when asked, the event ran in Dot's own chat, and three DMs within two minutes were each answered in 26-37 s (event sent about 5 s after the message). ChatGPT's task definition shows `"max_iterations_per_hour": 2` with `"timing_mode": "condition_watch"`: that limits scheduled runs, not events.

The waiter task Dot used before events (`wait_dot`, removed 2026-12-16) is gone; a waiter still running from then gets `EVENTS` and finishes.

| Component | Where it runs | Role |
|---|---|---|
| `server/app.py` | the cloud | `chatgpt_kind`: plain `openai-mcp` is Dot; `POST /dot-avatar/<bot>/<token>`, the one-time picture upload. |
| `server/bot.py` | the cloud | `router_setup` for Dot: its `name` and `picture` (`dot_picture`, `take_dot_avatar`, `framed`), the PICTURE step; `next_events` always returns at once (`NOT_SUBSCRIBED`); `DOT_MISSED_S` and the owner's DM. |
| `server/connector/guides.py` | the cloud | `Setup (ChatGPT)` (Dot's name and picture in the first call) and `Loop (Dot)` in the ANSWER guide (`next_events`' description). |
| `server/static/dot-avatar.png` | the cloud | Blossie, the bot's picture until Dot gives its own. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant S as Switchboard
    participant G as ChatGPT
    participant D as Dot
    Note over S: every second, event_tick: new messages are held as one batch
    S->>G: POST bot.message (signed)
    G->>D: a new turn, in Dot's own chat
    D->>S: next_events (every turn starts with it)
    S-->>D: the held ANSWER block, at once (NOT_SUBSCRIBED if it has no subscription)
    D->>S: send · progress · skip
    Note over D: ends its turn
    opt not fetched after 150 s (DOT_MISSED_S)
        Note over S: the owner gets "Dot didn't pick up new messages… send: continue"
    end
```

## Session model

Dot runs a bot and answers every chat of it.

| | Dot |
|---|---|
| Waking | MCP events: each starts a new turn in Dot's chat |
| Wait per call | none: `next_events` always returns at once |
| Session id | `dot`, stored as `chatgpt:dot` |
| When it stops answering | a missed event DMs the owner to send "continue" to Dot |
| `/status` | says Dot answers every chat |

**One Dot per ChatGPT account.** Dot is one assistant per account, so it runs one bot.

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant G as ChatGPT
    participant D as Dot
    participant S as Switchboard
    P->>G: Plugins → Add custom MCP server (Switchboard Chat, the URL)
    G->>S: OAuth sign-in (chatgpt.com callback)
    P->>S: Connect: signs in, picks Telegram or WhatsApp and the bot
    P->>D: "done, start listening" / "Start Switchboard"
    D->>D: reads its saved profile: name and picture
    D->>S: router_setup {"session_id": "dot", "name": …, "picture": …}
    S-->>D: RUNNING @bot (Dot's name and picture), the LISTEN line
    opt no picture given
        S-->>D: a PICTURE link
        D->>S: POST /dot-avatar/#lt;bot#gt;/#lt;token#gt; (its PNG)
    end
    D->>G: subscribe to bot.message {"bot": "@bot"}
    G->>S: events/subscribe (webhook URL, whsec_ secret), challenge
    Note over D: ends its turn
```

1. In ChatGPT: open chatgpt.com/plugins → **Add** → **Add custom MCP server**: name `Switchboard Chat`, URL `https://mcp.useswitchboard.chat/mcp`; tick "I understand" and **Create as a plugin**. ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs), or WhatsApp. Then tell Dot "done, start listening".
2. To Dot: "Start Switchboard".
3. Dot calls `router_setup` with `session_id` "dot", its name and picture. `RUNNING @<bot>` means it runs the bot. Dot then subscribes to `bot.message` (the LISTEN line) and ends its turn.

End-to-end test: [docs/e2e/dot.md](../../../docs/e2e/dot.md).
