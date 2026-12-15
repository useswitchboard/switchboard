# End-to-end: Dot (ChatGPT's assistant)

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser on chatgpt.com (or computer use on the ChatGPT app). How it works: [platforms/chatgpt/ARCHITECTURE.md](../../../platforms/chatgpt/ARCHITECTURE.md).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8 | ✓ | ✓ |
| S4, S9 (groups) | ✓ | n/a |
| S6, S10 | n/a (one Dot per ChatGPT account: use [codex.md](codex.md)) | n/a |

## Things to know

- Dot uses the account's connectors: add the Switchboard connector as in [codex.md](codex.md) S1 step 1. Several connectors to the same server work side by side, each signed in to its own Telegram account; name the one to use when you start.
- Dot doesn't loop in its own chat. A background task of Dot's, "Switchboard waiter", calls `wait_dot`; when it finishes with WAKE, Dot wakes, calls `next_events`, answers, and sends that same task "wait again". Pass: the sidebar keeps one "Switchboard waiter" task. Expect 30 s to 2 min from a message to the reply. Record each message's time and the reply's, and any message that got no reply until the owner sent "continue".
- After a server change, refresh the connector's tools: Settings → Plugins → the connector → Settings → **Refresh tools**.

## Clean state

As in [codex.md](codex.md).

## S1. First setup

1. Add the connector and sign in, as in [codex.md](codex.md) S1 step 1.
2. Tell Dot only: `Start Switchboard, using the <connector name> connector`.
3. Pass: Dot calls `router_setup`, says the bot is running, starts a "Switchboard waiter" background task (in Activity) and doesn't loop in its own chat. The bot says it's ready (on Telegram, after the user presses Start in the bot). The bot is named Dot (or Dot's own name, if it was renamed in ChatGPT).
4. Dot asks to upload its picture. Allow it. Pass: Dot says "picture set" and the bot's picture is Dot's own look on a soft blue background. If you decline, the bot keeps Blossie, Dot's default.
5. While the waiter runs, ask Dot something in ChatGPT. Pass: it answers at once.

## S2b. Wake reliability

Send 5 Telegram messages, one at a time, waiting for each reply. Send one of them within 10 s of the previous reply, while Dot is still starting its next waiter. Pass: every one is answered without touching ChatGPT, each within 3 min.

## S5

`/status` names the ChatGPT chat by its id.
