# Antigravity platform (Google's agent)

## Architecture

Switchboard Cloud holds the bot and receives its messages. One Antigravity **chat**, the one the person set Switchboard up in, listens for them and answers. A cloud chat (Antigravity calls it a remote conversation) answers with every app and tab closed. A chat on the person's computer answers while the computer is on and awake, with Antigravity open. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

It works like [Grok Build](../grokbuild/ARCHITECTURE.md), and shares its code: the same `listen` and `messages`, and the same bell. Two things differ.

```mermaid
sequenceDiagram
    participant P as The person
    participant C as The chat
    participant H as Its light helper
    participant S as Switchboard Cloud
    C->>S: sb login (registers, makes a link)
    C->>P: [Sign in to Switchboard]
    P->>S: signs in, picks the bot in Telegram
    S-->>C: sb login wait: SIGNED_IN
    C->>S: sb listen
    C->>H: starts it with the waiting command. The chat's turn ends
    loop until a message
        H->>S: the command, in the background: the bell
        S-->>H: AGAIN after about 9 minutes: its end wakes the helper, which starts it again
    end
    S-->>H: WAKE
    H->>C: WAKE: wakes the chat
    C->>S: sb messages, sb send. Then a new helper
```

- **A script instead of a connector.** A cloud chat can only use connectors from Antigravity's marketplace. A chat on the computer can add one, but its sign-in ends with a code the person must copy, and a new chat is needed. So the setup page (`/setup-antigravity.md`) has the chat save [sb.py](sb.py), which signs in and calls the connector's tools at `/mcp`. A chat that does have the connector uses it the same way.
- **The sign-in.** The script has no address to come back to, so the browser returns to `/antigravity/signed-in`, and the script fetches the code by its `state` (`OAuth.hold_code`, `held_code`: once, within two minutes). The code is worth nothing without the script's PKCE verifier, which never leaves the chat's computer. The tokens are in `~/.switchboard-cloud/<host>/login.json`, readable only by that user.
- **On the person's computer**, the setup asks first, and the script refuses `listen` until the person said yes (`ON_COMPUTER`).
- **In the cloud, a light helper waits.** A command there is stopped after 10 minutes, so ours ends by itself before that (`WAIT_S`) and is started again. Each start is a model call. A small helper (a subagent) on Antigravity's lightest model, `flash_lite`, makes those calls, and wakes the chat only for a message. The person's own model choice stays as it is. After 12 quiet hours the bell wakes the chat anyway, for a new helper with an empty context (`RENEW_S`).
- **Two copies of the command are harmless.** The bell tells the older one `replaced`: it ends half a minute later with REPLACED, and nobody starts it again. In a test on 2026-12-24, 1 of 10 helpers started its command again while the first still ran, and every copy then restarted itself. The bell used to say `stop` there, which would have ended the listening.
- **On the person's computer, one command waits** for as long as it takes, with no helper and no model calls.

## How a chat can be woken (tested in a cloud chat, 2026-12-23, everything closed)

| Way | Result |
|---|---|
| MCP events, webhooks | none for a cloud chat: no custom connector, no address on its computer, no API that writes to a chat |
| Its automations | they start a new chat each time |
| Its timers (`schedule`) | only in chats on the computer |
| A background command | **its end wakes the chat.** One that runs 10 minutes is stopped (exit code -1) |
| The same with a longer `NotificationTimeoutSeconds` | still stopped at 10 minutes |
| A daemon command (`IsDaemon`) | not stopped, but its end doesn't wake the chat. The notice after about 90 seconds only says that it started |
| A long daemon | the computer freezes about 11 minutes after the turn ended, until the next message, also while it keeps making requests |
| 9-minute commands, one after another | 4 of 4 woke the chat, 7 to 9 seconds between them |
| A command in a helper, while the chat waits on an open question | still stopped at 10 minutes |
| Hooks (`Stop`), Dynamic Workflows | don't run in cloud chats |
| A file read that blocks (a named pipe), a slow web read | refused, and not made from the chat's computer |
| Several commands queued in one response (`waitForPreviousTools`) | each one goes to the background after 10 seconds, so they overlap |
| One long command in a chat on the computer | **ran 46 minutes, and its end woke the chat** (2026-12-24, the app's window open). It needs `BypassSandbox`: the app's sandbox has no network |

## What waiting costs (Google AI Pro, the default model, 2026-12-24)

| Who starts the command again | 80 quick starts, of the 5-hour limit |
|---|---|
| The chat | about 12% |
| A helper on the chat's model | 7% |
| A helper on `flash_lite` | 1% or less |

The chat doing it itself for 10.6 real hours used about 3% of the weekly limit, so about half of it in a quiet week.
