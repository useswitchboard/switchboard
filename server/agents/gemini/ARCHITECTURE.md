# Gemini platform (Gemini's Agent chat)

> **Parked.** Gemini ends a listening task after about 116 tool calls, under two hours, and no new one starts until the person writes "continue". So a bot can't run for good.

## Architecture

**Gemini's Agent** ([gemini.google.com/agent](https://gemini.google.com/agent)) is one lasting chat per Google account, which works on tasks on Google's servers. It runs a bot through the **Switchboard connector**, a custom connector added in Gemini, and answers every chat of the bot itself. Nothing of ours can wake it ([Ways to wake it](#ways-to-wake-it)), so it **loops on `next_events` inside a task**, one task after another. The bot is named Gemini. Gemini's other chats can't run a bot.

How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md). The ANSWER block's format and the reply tools: [What `next_events` returns](../claude/ARCHITECTURE.md#what-next_events-returns).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        ne["next_events<br/>waits up to 50 s"]
        tools["reply tools"]
    end
    subgraph g["Gemini"]
        chat["the Agent chat<br/>listening tasks, one after another"]
    end
    chat -- "next_events" --> ne
    ne -- "ANSWER block, or NO ACTIONS" --> chat
    chat -- "send · progress · skip" --> tools
```

**Which agent.** Gemini's connectors sign in with the OAuth callbacks `https://oauth-redirect.googleusercontent.com/r/…` and `/a/…` (six are registered, with `-sandbox` and `-test` hosts too), and a `state` of over 1,000 characters (seen 2026-12-28). The callback marks the token `gemini`.

**Sessions.** A Google account has one Agent chat and one sign-in to the server, so the server names the session itself: `gemini:<the sign-in>` (`gemini_session` in `server/app.py`). Whatever `session_id` Gemini passes is ignored: it has no id to make up or to remember.

**Waits.** Gemini ends a connector call after about 60 s ("DEADLINE_EXCEEDED: MCP request timed out", tested 2026-12-28), so each `next_events` call waits up to `CLOUD_GEMINI_WAIT` (default 50 s), with no `CHECK_TIMEOUT`.

**Signed in again.** Removing the connector ends the loop: its next call gets a 401, and Gemini says so in the chat (tested 2026-12-28). After a new sign-in, a chat told to go on calls `next_events` right away, while the bot waits for a new `router_setup`. For Gemini, such a call returns `ROUTER_NOT_SET_UP` at once, and the guide has it call `router_setup` again.

**One task after another.** Gemini ends a task after some number of tool calls ("the maximum number of tool calls for a single turn"): after 115 to 118 of them in the three runs we saw, which is 1 hour 50 minutes with waits of 50 s. Its Agent chat then reads what the task reported. So from the 80th call on (`CLOUD_GEMINI_CALLS`), the first `next_events` with nothing waiting returns `TASK_LIMIT`: the task ends with a report that asks the Agent chat to start the next one. If Gemini ends a task before that, the guide has the Agent chat start a new one too, and a message that the last call took along is handed over again. Messages that come between two tasks wait on the server. **Neither works with the real Gemini** (tested 2026-12-29): Google's policy check refuses the `TASK_LIMIT` answer (`POLICY_DECISION_DENY`), and after a task that Gemini ended, the Agent chat asked for "continue" instead of starting a new one.

**When the loop stops.** The watchdog tells the owner as it does for Claude: "Gemini stopped listening, so messages to this bot aren't answered right now. To restart it, open https://gemini.google.com/agent and send: continue".

| Component | Where it runs | Role |
|---|---|---|
| `server/app.py` | the server | `gemini_session`: the session's id, from the sign-in; logs which MCP features Gemini says it has. |
| `server/bot.py` | the server | `next_events(gemini=True)` waits up to `GEMINI_WAIT`; the watchdog's message. |
| `server/connector/guides.py` | the server | `Setup (Gemini)` and `Loop (Gemini)` in `next_events`' description. |
| `server/static/gemini-avatar.png` | the server | The bot's picture: the Gemini mark (LobeHub Icons, MIT) on white. |

## Ways to wake it

What would let Gemini rest between messages, best first:

| Way | What we know |
|---|---|
| MCP events | Not supported, as far as we can tell: Google documents none for custom connectors (searched 2026-12-28). The server logs what Gemini declares when it connects, so we'd see it. |
| A webhook or a push | None for the Agent chat. Email can start it, but only from the person's own Gmail address ([Google's help](https://support.google.com/gemini/answer/18745518)). |
| MCP tasks | Not supported, as far as we can tell: no mention in Google's documentation (searched 2026-12-28). |
| A schedule | Hourly at most, on Pro and Ultra; daily on the free account we tested ([Google's help](https://support.google.com/gemini/answer/17094710)). Too slow to answer messages. Whether a scheduled task can use a custom connector isn't tested. |
| Its own computer | It has no internet access (tested 2026-12-28), so nothing on it can wait for messages. |
| **Long polling** | What it does: tested 2026-12-28. |

## The loop

```mermaid
sequenceDiagram
    participant G as Gemini's Agent chat
    participant S as Switchboard
    loop one task, up to TASK_LIMIT
        G->>S: next_events
        Note over S: waits up to 50 s (Gemini ends a call at ~60 s)
        alt new events
            S-->>G: ANSWER block
            G->>S: send · progress · skip
        else time's up
            S-->>G: NO ACTIONS
        end
    end
    Note over G,S: after TASK_LIMIT the Agent chat should start the next task, but doesn't. The watchdog tells the owner to send "continue"
```

If Gemini is asked to report in its chat while it loops, it ends the task: the guide tells it to write nothing there.

## Session model

| | Gemini's Agent chat |
|---|---|
| Waking | nothing: the loop runs inside a task, and the Agent chat starts the next one |
| Wait per call | up to 50 s (Gemini ends a call at ~60 s) |
| Session id | the server's, `gemini:<the sign-in>` |
| Bots | one: an account has one Agent chat |
| When the loop stops | the owner sends "continue" in the Agent chat |
| `/status` | links the Agent chat |

## Setup

```mermaid
sequenceDiagram
    actor P as Person
    participant G as Gemini's Agent chat
    participant S as Switchboard
    P->>G: Set up <server>/setup.md
    G-->>P: a link that opens Gemini's "custom connector" form, filled in
    P->>S: connects and signs in
    P->>G: done
    G->>S: router_setup
    S-->>G: RUNNING @bot (named Gemini)
    Note over G: starts the loop, in the same task
```

The link, `https://gemini.google.com/customize/connectors?mcp_url=<address>`, fills in the address. Google doesn't document it (tried 2026-12-28), so it can stop working. Without it, the person opens **Customize**, **Connectors**, and adds a custom connector with the address.

Gemini asks once for each tool, the first time it uses it, so "I'm ready" can come while it still waits for a permission. The setup text has the person allow both groups of tools first, on the connector's page (**Read only**, **Write/delete**): then it asks for none (seen 2026-12-28). **Always allow** lasts, also after the connector is disconnected and connected again. But after an update of the server, Gemini asked again for `next_events` (seen 2026-12-29), probably because its description had changed.

End-to-end test: [docs/e2e/gemini.md](../../../docs/e2e/gemini.md).

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. The setup prints the same link, with the address that holds the key. The server needs a public address. Not tested with the real Gemini yet.

## Limits

- **Who has it.** Custom connectors are for personal Google accounts, 18 or over, in the US, in English ([Google's help](https://support.google.com/gemini/answer/17209137)).
- **The bot answers only while a listening task runs.** After it ends, messages wait until the owner sends "continue".
- **The Agent chat is taken.** While it runs the bot, it's the person's only Agent chat.
- **One bot.** An account has one Agent chat, so it runs one bot.

## What was tested

On 2026-12-28, in the browser, on a personal account in the US, with a bot on Telegram:

| Tested | Result |
|---|---|
| The filled-in link, the sign-in | work |
| Answers | in 11 to 20 s, and it remembers earlier messages |
| The browser closed | the loop goes on |
| Disconnected and connected again | the tools stay allowed; the loop has to be started again |
| How long a task runs | 1 hour 50 minutes, about 116 calls. Then Gemini ends it, and "continue" starts a new one within a minute |
| Usage on a free account, nearly 2 hours of waiting and 2 messages | 7% of the 5-hour allowance; the week's went from 1% to 2% |

Not tested: setup from the setup link by someone new, a full day, how much of a plan's allowance a day of waiting takes, WhatsApp, Gemini's phone apps, groups.
