# ChatGPT platform (ChatGPT chats)

## Architecture

ChatGPT runs a bot through the **Switchboard connector**: the person adds it in ChatGPT as a custom MCP server, and one chat runs the bot and answers every chat of it itself. This page is an ordinary **ChatGPT chat** on the level Medium or higher, in the ChatGPT app or chatgpt.com, with the connector on. (Until December 2026 that was a mode of its own, Work, and some accounts still have it.) A message to the bot wakes it with an **MCP event**. The bot is named ChatGPT.

On the level Instant a chat can't subscribe to events, so it can't run a bot: [below](#a-chat-on-instant).

Chats, Codex and Dots share the ChatGPT tool list. It sets `destructiveHint` to true for `send` (delivery can be irreversible), `progress` (a status can be overwritten or sent to a chat) and `router_setup` (moving a bot ends the old session's subscriptions). Other platforms keep their existing annotations.

How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md). The ANSWER block's format and the reply tools: [What `next_events` returns](../claude/ARCHITECTURE.md#what-next_events-returns).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        tick["event_tick (on a new message)<br/>holds a new batch"]
        ne["next_events"]
        tools["reply tools"]
    end
    subgraph gpt["ChatGPT"]
        hook["event webhook"]
        chat["the chat"]
    end
    tick -- "bot.inbox: the ANSWER block (signed)" --> hook -- "a new turn" --> chat
    chat -- "next_events (after a reply, up to 30 s)" --> ne
    ne -- "a quick follow-up" --> chat
    chat -- "send · progress · skip" --> tools
```

**Which agent.** ChatGPT's connector registers `https://chatgpt.com/connector/oauth/<id>` as its OAuth callback (client name "ChatGPT"), so its tokens are marked `chatgpt` at sign-in, and the sign-in page and the manager bot say ChatGPT. At `router_setup`, the server knows such a chat by its MCP client, User-Agent `openai-mcp/1.0.0 (Codex)` (`chatgpt_kind` in `server/app.py`; the model can't pass it). The tool descriptions can't rely on it: ChatGPT lists the tools once, at sign-in, and every chat on the connector keeps that list. That sign-in sends a plain `openai-mcp/1.0.0` from the Plugins page and `(Codex)` from a Codex thread, and either way the list holds every ChatGPT chat's guide: a chat or Codex, and Dots (`chatgpt` in `GROUPS`, `server/connector/guides.py`). The bot is named ChatGPT, with the OpenAI mark on white (`server/static/chatgpt-avatar.png`), never a generated picture.

**MCP events** ([OpenAI: MCP Events](https://developers.openai.com/plugins/build/mcp-events)). The connector declares `events` (for ChatGPT only) and the event `bot.inbox` with `{"bot": "@<bot>"}` (`server/connector/mcp_events.py`). `router_setup` tells the chat to subscribe (its LISTEN line). ChatGPT calls `events/subscribe` with a webhook URL and a `whsec_` secret; the server checks the bot is the sign-in's, verifies the callback with a challenge, and keeps the subscription in `_cloud/events.json` (persisted). When a message arrives (and every second, as a fallback), a bot with a subscription checks for new messages (`event_tick`): a new batch is held for the chat and POSTed as a signed event (Standard Webhooks); the chat wakes in a new turn and answers. A batch not picked up is sent again after `REWAKE_S`. While a chat is subscribed, the tick counts as listening for the watchdog.

**The event carries the messages.** `bot.inbox`'s data has the whole ANSWER block (`answer`) and a batch id (`batch`), so the chat answers in its first call, with no `next_events` first. ChatGPT takes 14-20 s to start a run for any event (measured 2026-12-23 with a one-tool server; typing the same request takes 3 s), so a trip less counts. The chat passes the batch in every `send`, `progress`, `claim` and `skip`; the first call that names it picks the held batch up (`take_event` in `server/bot.py`). A run whose batch `next_events` or an earlier event already handed over gets `ALREADY_HANDLED`, so nothing is answered twice. If newer messages came while the chat was waking, its first `send` or `skip` isn't done: it returns `NOT_SENT` with everything, to answer together. A block over 48,000 characters isn't carried: the event says to fetch it. `bot.message` is the older event, with only a preview, for chats that subscribed before `bot.inbox`; they fetch with `next_events` as before. A bot subscribed to both gets only `bot.inbox`.

**One open call after a reply.** `send` and `skip` end with `NEXT`: the chat calls `next_events` once more with `wait_s` 30 (`CLOUD_LINGER_S`). A message that comes meanwhile is returned by that call and starts no event, so a quick follow-up skips ChatGPT's start time. Messages that come in the few seconds before that call opens wait for it (`LINGER_DUE_S`), instead of starting a second run. At `NO ACTIONS` the turn ends, and events wake the chat again.

**The chat's subscription.** A chat on Medium or higher has a subscribe tool for the connector's events (`mcp__codex_apps__<connector>_subscribe_to_events`: a title, a prompt, and triggers `{event: "bot.inbox", params: {bot}}`); each event runs that prompt as a new turn in the same chat. `router_setup` gives it a LISTEN line with the prompt (`on_event` in `server/bot.py`: answer the event's `answer`, or call `next_events` if it has none), and the chat may end its turn. A missed event DMs the owner ("ChatGPT didn't pick up new messages… open the bot's ChatGPT chat and send: continue"), once per batch, but not while the chat is still at work on earlier messages; a new DM after that gets the same note ([Dots](../dot/ARCHITECTURE.md) has the details). A chat that didn't subscribe loops on `next_events` in its turn instead, in waits of up to 90 s, and is handed a message again that went out on a call its app had closed ([Codex](../codex/ARCHITECTURE.md)). When a chat subscribes after that, it gets that message as an event, `REWAKE_S` after it first went out. Tested on staging, 2026-12-15 (GPT-6.2 Sol Light, with `bot.message`): "Start Switchboard" in a new chat set up the bot, subscribed 5 s later and ended its turn; DMs were answered in 31-41 s, each in a new turn of that chat.

**A renewal finds its bot even if the bot's name changed.** ChatGPT renews a subscription with the name it first had, and a WhatsApp agent's can change at a restart (its id at first, then the person's WhatsApp name). So a renewal is matched to the bot it was made for (`Events._bot`), as long as that bot is still in the sign-in; a new subscription can use the bot's name or its id.

**Moving a bot ends the old chat's events.** When `router_setup` moves a bot to another chat, the old chat's subscriptions end (`EVENTS.moved`), and their URLs are kept in `_revoked` in `events.json`: ChatGPT renews a subscription by subscribing again, and that renewal is refused ("now runs in another chat"), so two chats never answer one bot. A new subscription from the new chat is accepted. A chat that sets the bot up again after the connector was connected again only loses the subscriptions of its earlier sign-in (`EVENTS.connected_again`), and may subscribe again from the same URL. If it calls `next_events` without setting up again, it's told to (`ROUTER_NOT_SET_UP`).

**ChatGPT caches a connector's tools.** After a server change, open Settings → Plugins → the connector → Settings → **Refresh tools**.

**Waits.** ChatGPT ends a connector call after about 120 s, whether or not the server sends SSE pings (the call fails with "MCP request timed out"). There's no `MCP_TOOL_TIMEOUT` to ask about, so a ChatGPT token never gets `CHECK_TIMEOUT`: a `next_events` call that waits (a chat that isn't subscribed) waits up to `CLOUD_CHATGPT_WAIT` (default 90 s).

**Sessions.** ChatGPT opens a new MCP session (`Mcp-Session-Id`) for every tool call, so the server can't tell its chats apart by session. A ChatGPT chat makes up one id for itself and passes it as `session_id` to `router_setup` and `bots`; the server stores it as `chatgpt:<id>` (`chatgpt_session` in `server/app.py`). The person sees "a ChatGPT chat (<id>)" where a Claude session shows its claude.ai/code link.

| Component | Where it runs | Role |
|---|---|---|
| `server/app.py` | the server | A `chatgpt` token gets the session tools (`router_setup`, `next_events`, the reply tools) and the account tools (`bots`, `add_bot`), with its `session_id` stored as `chatgpt:<id>`; `chatgpt_kind` knows by its calls which kind of chat it is. |
| `server/bot.py` | the server | `next_events(chatgpt=True)`: returns at once while the chat is subscribed (or waits `LINGER_S` after a reply), otherwise waits up to `CHATGPT_WAIT`; no `CHECK_TIMEOUT`. The watchdog's DM tells the owner how to restart the chat. |
| `server/connector/mcp_events.py` | the server | MCP events: `events/list`, `events/subscribe` (challenge-verified webhook, `whsec_` secret), `events/unsubscribe`; signed delivery with retries; subscriptions and `_revoked` in `_cloud/events.json`; `moved` when a bot changes chat. |
| `server/app.py` `_events_loop` | the server | When a message arrives, and every second, each subscribed bot's `event_tick` (in `server/bot.py`) holds a new batch and delivers it as `bot.inbox`, again after `REWAKE_S` if it isn't picked up. |
| `server/connector/guides.py` | the server | `Setup (ChatGPT)` and `Loop (Codex)` in the ANSWER guide (`next_events`' description): the chat's loop part is named for its MCP client. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant S as Switchboard
    participant G as ChatGPT
    participant C as Chat
    Note over S: a message arrives, event_tick: held as a batch
    S->>G: POST bot.inbox: the ANSWER block and its batch id (signed)
    G->>C: a new turn, with the subscription's prompt
    C->>S: send · progress · skip, with the batch
    S-->>C: NEXT (or MORE_WAITING: more came meanwhile)
    C->>S: next_events (wait_s 30)
    S-->>C: a quick follow-up to answer, or NO ACTIONS
    Note over C: ends its turn
    opt not picked up after REWAKE_S (5 min)
        S->>G: bot.inbox again
    end
```

## A chat on Instant

ChatGPT's picker next to the message box has five levels, and Instant is the first. On it, a chat has the connector's tools, but not ChatGPT's own tools to subscribe to events, so nothing would ever wake it. Tested with the real ChatGPT (web, a Plus account, 2 January 2027): two of two setups on Instant never subscribed, and the same chat changed to Medium subscribed 10 s after "Start Switchboard". A chat that subscribed goes on answering when it's changed back to Instant: ChatGPT runs its events on the level they were made with. A new chat starts on the level the person used last.

So `router_setup` from such a chat sets nothing up and moves no bot. It returns `ON_INSTANT`, with the words for the person: choose Medium, and send "Start Switchboard" (`plain_chat` in `server/app.py`). If the chat already runs the bot and has its subscription, it hears that nothing is needed. Its `next_events` hands over what waits, at once, and ends with the same words.

The server knows it by its calls (`chatgpt_kind`). Their User-Agent is a plain `openai-mcp/1.0.0`, as for Dots. But `_meta` has the person's browser (`openai/userAgent`), and no `sessionId`, which Dots' calls and a chat's on Medium have. If ChatGPT changes that, such a chat is taken for Dots again, as before January 2027.

An account that still has the separate Work mode has levels in its plain chat too, and there Medium doesn't help: such a chat sends the same as one on Instant (tested). When a chat of the same sign-in asks again within an hour, the words also have Work, at the top of ChatGPT (`STILL_ON_INSTANT`).

A bot that such a chat set up before January 2027 waits for a subscription that never comes, and its owner was sent to Dots. So they are told once more, in a new message that takes the old one's place, what really helps (`_told_of_dots` in `server/bot.py`, `instant_told` in `cloud_ready.json`).

## Session model

One chat runs a bot and answers every chat of it.

| | ChatGPT chat |
|---|---|
| Waking | MCP events: each starts a new turn |
| Wait per call | none while subscribed (`next_events` returns at once); up to 90 s otherwise |
| Session id | an id the chat makes up, stored as `chatgpt:<id>` |
| When it stops answering | there's no loop to stop; a missed event DMs the owner to send "continue" |
| `/status` | names the chat by its id |

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant G as ChatGPT
    participant C as Chat
    participant S as Switchboard
    P->>G: Plugins → Add custom MCP server (Switchboard Chat, the URL)
    G->>S: OAuth sign-in (chatgpt.com callback)
    P->>S: Connect: signs in, picks Telegram or WhatsApp and the bot
    P->>C: "Start Switchboard"
    C->>S: router_setup {"session_id": "#lt;an id it makes up#gt;"}
    S-->>C: RUNNING @bot, and the LISTEN line
    C->>G: subscribe to bot.inbox {"bot": "@bot"}
    G->>S: events/subscribe (webhook URL, whsec_ secret)
    S->>G: challenge
    S-->>G: subscribed
    Note over C: ends its turn
```

1. In ChatGPT: open chatgpt.com/plugins → **Add** → **Add custom MCP server**: name `Switchboard Chat`, URL `https://mcp.useswitchboard.chat/mcp`; tick "I understand" and **Create as a plugin**, then say "@Switchboard Chat installed". ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs).
2. In a new chat with the connector on, and its level on Medium or higher: "Start Switchboard". The connector's instructions point the chat at `next_events`' guide, so no setup link is needed (ChatGPT's chats often can't fetch `/setup.md` anyway).
3. The chat calls `router_setup` with its id. `RUNNING @<bot>` means it runs the bot. It then subscribes to `bot.inbox` (the LISTEN line) and ends its turn.

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. The person adds the custom MCP server with the address that `python3 -m server setup` printed (`<address>/mcp/<key>`) and **No authentication**. The server needs a public address: ChatGPT calls it. Events go the other way, from the server to ChatGPT, as on the hosted service. A new key ends the old one's subscriptions.

## Limits

- **Models.** Use a model that keeps tool-calling. Tests used GPT-6.2 Sol.
- **WhatsApp.** The sign-in offers WhatsApp too; tests so far used Telegram.
