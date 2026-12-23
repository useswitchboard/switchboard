# Antigravity platform (Google's agent)

## Architecture

Switchboard Cloud holds the bot and receives its messages. One Antigravity **chat**, the one the person set Switchboard up in, listens for them and answers. A cloud chat (Antigravity calls it a remote conversation) answers with every app and tab closed. A chat on the person's computer answers while the computer is on and awake. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

It works like [Grok Build](../grokbuild/ARCHITECTURE.md), and shares its code: the same `listen` and `messages`, and the same bell. Two things differ.

```mermaid
sequenceDiagram
    participant P as The person
    participant C as The chat
    participant S as Switchboard Cloud
    C->>S: sb login (registers, makes a link)
    C->>P: [Sign in to Switchboard]
    P->>S: signs in, picks the bot in Telegram
    S-->>C: sb login wait: SIGNED_IN
    C->>S: sb listen
    loop until STOP
        C->>S: the waiting command, in the background: the bell. The chat's turn ends
        S-->>C: WAKE at a message, or AGAIN after a few minutes: its end wakes the chat
        C->>S: sb messages, sb send
    end
```

- **A script instead of a connector.** A cloud chat can only use connectors from Antigravity's marketplace. A chat on the computer can add one, but its sign-in ends with a code the person must copy, and a new chat is needed. So the setup page (`/setup-antigravity.md`) has the chat save [sb.py](sb.py), which signs in and calls the connector's tools at `/mcp`. A chat that does have the connector uses it the same way.
- **The sign-in.** The script has no address to come back to, so the browser returns to `/antigravity/signed-in`, and the script fetches the code by its `state` (`OAuth.hold_code`, `held_code`: once, within two minutes). The code is worth nothing without the script's PKCE verifier, which never leaves the chat's computer. The tokens are in `~/.switchboard-cloud/<host>/login.json`, readable only by that user.
- **On the person's computer**, the setup asks first, and the script refuses `listen` until the person said yes (`ON_COMPUTER`).
- **Short waits, one after another.** The command ends by itself after about 9 minutes at most (`WAIT_S`), and its end wakes the chat, which starts it again. So a quiet bot costs one short model turn each time.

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
