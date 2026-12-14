# End-to-end: Dot (ChatGPT's assistant)

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser on chatgpt.com (or computer use on the ChatGPT app). How it works: [platforms/chatgpt/ARCHITECTURE.md](../../../platforms/chatgpt/ARCHITECTURE.md).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8 | ✓ | ✓ |
| S4, S9 (groups) | ✓ | n/a |
| S6, S10 | n/a (one Dot per ChatGPT account: use [codex.md](codex.md)) | n/a |

## Things to know

- Dot uses the account's connectors: add the Switchboard connector as in [codex.md](codex.md) S1 step 1. Several connectors to the same server work side by side, each signed in to its own Telegram account; name the one to use when you start.
- Like a Codex chat, Dot answers only while its turn runs the `next_events` loop. Record whether it kept looping without being told, and when it stopped.

## Clean state

As in [codex.md](codex.md).

## S1. First setup

1. Add the connector and sign in, as in [codex.md](codex.md) S1 step 1.
2. Tell Dot only: `Start Switchboard, using the <connector name> connector`.
3. Pass: Dot calls `router_setup`, says the bot is running, and keeps looping on `next_events`; the bot says it's ready (on Telegram, after the user presses Start in the bot). The bot is named Dot (or the Dot's own name, if it was renamed in ChatGPT) and its picture is Dot's white cloud.

## S5

`/status` names the ChatGPT chat by its id.
