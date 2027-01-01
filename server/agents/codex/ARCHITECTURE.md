# Codex platform (Codex threads in ChatGPT)

## Architecture

A **Codex thread** is a thread in ChatGPT's Codex section; it runs on a Codex Cloud Linux machine (`/workspace`). It runs a bot through the **Switchboard connector**, a custom MCP server added in ChatGPT, and answers every chat of it itself. Nothing can wake it: it has no subscribe tool for MCP events (checked 2026-12-16), so it **loops on `next_events` inside its own turn**. The bot is named Codex.

How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md). The ANSWER block's format and the reply tools: [What `next_events` returns](../claude/ARCHITECTURE.md#what-next_events-returns). `codex exec --cloud` tasks started from the CLI are out of scope.

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        ne["next_events<br/>waits up to 90 s"]
        tools["reply tools"]
    end
    subgraph gpt["ChatGPT's Codex section"]
        thread["the Codex thread<br/>one turn, looping"]
    end
    thread -- "next_events" --> ne
    ne -- "ANSWER block, or NO ACTIONS" --> thread
    thread -- "send · progress · skip" --> tools
```

**Which agent.** A Codex thread signs in through ChatGPT's connector (OAuth callback `https://chatgpt.com/connector/oauth/<id>`), so its token is marked `chatgpt` at sign-in. Its MCP client (User-Agent `openai-mcp/1.0.0 (Codex)`, an `exec-` call id in `_meta`; seen 2026-12-16) doesn't say it's a Codex thread, so the thread says so itself: it passes `app: "codex"` to `router_setup` (the setup guide tells it to, when it's in ChatGPT's Codex section with a `/workspace` shell). The server stores that as `chatgpt_app` "codex", and the bot is named Codex, with the Codex mark on white (`server/static/codex-avatar.png`).

**Sessions.** ChatGPT opens a new MCP session for every tool call, so the server can't tell its chats apart by session: the thread passes an id as `session_id` to `router_setup`, stored as `chatgpt:<id>` (`chatgpt_session` in `server/app.py`).

**Nothing wakes the thread.** ChatGPT has no hooks, no background commands and no channels for Codex, so the thread must hold the loop inside its own turn: call `next_events`, handle the ANSWER block, call it again at once. While its turn runs, the bot answers; when the turn ends, it doesn't. The guide in `next_events`' description (`Loop (Codex)` in `server/connector/guides.py`) tells it never to end the turn.

**It asks the person first.** The guide isn't enough: a thread set up with only the setup line ended its turn after 14 s, 2.5 min and 16.5 min. With a message of the person's own that asks it to go on, it kept its loop for over 2 hours, each time it was tried. So the setup page has the thread ask whether to keep answering until told to stop, with what that costs of the plan, and the person's "yes" is that message. `router_setup`'s `KEEP_ANSWERING` line says the same, for a thread that didn't read the page.

**Waits.** ChatGPT ends a connector call after about 120 s, so each `next_events` call waits up to `CLOUD_CHATGPT_WAIT` (default 90 s), with no `CHECK_TIMEOUT`. Each call counts as listening for the watchdog.

**A message on a dead call.** When the app closes or the computer sleeps, the open call looks alive to the server for a while, and a message can go out on it to nobody. So a batch no call came about (`send`, `progress`, `skip`…) is handed over again by the next `next_events`, twice at most, with a line that says so (`_unseen_batch` in `server/bot.py`), as for Claude. It also holds after a new `router_setup`, and for another chat that takes the bot over.

**When the loop stops.** The watchdog DMs the owner when no `next_events` call has come for `CLOUD_WATCHDOG_S` and messages wait, with a new message at most once in 6 hours ([one message](../../ARCHITECTURE.md#one-message-per-outage) per outage, which says when it's back): "Codex stopped listening, so messages to this bot aren't answered right now", with how to restart it (open the bot's Codex thread in ChatGPT and send "keep answering until I tell you to stop": the words that keep it going, `chatgpt_say` in `server/connector/router.py`).

| Component | Where it runs | Role |
|---|---|---|
| `server/bot.py` | the server | `router_setup` with `app: "codex"` names the bot Codex (`chatgpt_name`); `next_events(chatgpt=True)` waits up to `CHATGPT_WAIT`; the watchdog's DM says how to restart the thread. |
| `server/connector/guides.py` | the server | `Setup (ChatGPT)` (add `app: "codex"`) and `Loop (Codex)` in the ANSWER guide (`next_events`' description). |
| `server/static/codex-avatar.png` | the server | The bot's picture: the Codex mark (LobeHub Icons, MIT) on white. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant T as Codex thread
    participant S as Switchboard
    loop never ends its turn
        T->>S: next_events
        Note over S: waits up to 90 s (ChatGPT ends a call at ~120 s)
        alt new events
            S-->>T: ANSWER block
            T->>S: send · progress · skip
        else time's up
            S-->>T: NO ACTIONS
        end
    end
    Note over T,S: when ChatGPT ends the turn, the calls stop: the watchdog tells the owner to send<br/>"keep answering until I tell you to stop"
```

## Session model

One Codex thread runs a bot and answers every chat of it.

| | Codex thread |
|---|---|
| Waking | nothing: the loop runs inside one turn |
| Wait per call | up to 90 s (ChatGPT ends a call at ~120 s) |
| Session id | an id the thread makes up, stored as `chatgpt:<id>` |
| When the loop stops | the owner sends "keep answering until I tell you to stop" in that thread |
| `/status` | names the Codex thread by its id |

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant T as Codex thread
    participant S as Switchboard
    P->>S: adds the connector in ChatGPT and signs in (Plugins → Add custom MCP server)
    P->>T: "Set up https://mcp.useswitchboard.chat/setup.md"
    T->>P: Should I keep answering your bot until you tell me to stop?
    P->>T: "yes"
    T->>S: router_setup {"session_id": "#lt;an id it makes up#gt;", "app": "codex"}
    S-->>T: RUNNING @bot (named Codex)
    Note over T: starts the loop, in the same turn
```

1. In ChatGPT: open chatgpt.com/plugins → **Add** → **Add custom MCP server**: name `Switchboard Chat`, URL `https://mcp.useswitchboard.chat/mcp`; tick "I understand" and **Create as a plugin**. ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs), or WhatsApp.
2. In a new Codex thread with the connector on, paste "Set up https://mcp.useswitchboard.chat/setup.md". It asks whether to keep answering until told to stop: say "yes".
3. The thread calls `router_setup` with its id and `app: "codex"`. `RUNNING @<bot>` means it runs the bot, and it loops on `next_events` from then on.

End-to-end test: [docs/e2e/codex.md](../../../docs/e2e/codex.md).

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. The person adds the custom MCP server with the address that `python3 -m server setup` printed (`<address>/mcp/<key>`) and **No authentication**. The server needs a public address. The rest is the same.

## Limits

- **The bot answers only while the thread's turn runs.** A long turn is fine, but ChatGPT ends it eventually: in a test, a ChatGPT chat looped about 2 hours (165 calls) before ChatGPT ended the turn on its own. The owner gets the watchdog's DM once messages wait, and "keep answering until I tell you to stop" in that thread restarts it.
- **Listening uses the plan.** Each call of the loop is a step of the turn, also when nobody writes: on Plus, about 4% of the weekly limit a day for one quiet bot.
- **Models.** Use a model that keeps tool-calling in a long turn. Tests used GPT-6.2 Sol.
