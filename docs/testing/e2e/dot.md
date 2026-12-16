# End-to-end: Dot (ChatGPT's assistant)

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser on chatgpt.com (or computer use on the ChatGPT app). How it works: [platforms/chatgpt/ARCHITECTURE.md](../../../platforms/chatgpt/ARCHITECTURE.md).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, photos and files | ✓ | ✓ |
| S4, S9 (groups) | ✓ | n/a |
| S6, S10 | n/a (one Dot per ChatGPT account: use [codex.md](codex.md)) | n/a |

## Things to know

- Dot uses the account's connectors: add the Switchboard connector as in [codex.md](codex.md) S1 step 1. Several connectors to the same server work side by side, each signed in to its own Telegram account; name the one to use when you start.
- Dot doesn't loop in its own chat. It subscribes to the connector's `bot.message` event, and each event wakes it in its own chat (check the server log: `events: subscribed`, then `events: delivered` per batch). Pass: no waiter task, each reply within 1 min. Without events, a background task of Dot's, "Switchboard waiter", calls `wait_dot`; when it finishes with WAKE, Dot wakes, calls `next_events`, answers, and sends that same task "wait again". Pass: the sidebar keeps one "Switchboard waiter" task. Expect 30 s to 2 min from a message to the reply. Record each message's time and the reply's, and any message that got no reply until the owner sent "continue".
- After a server change, refresh the connector's tools: Settings → Plugins → the connector → Settings → **Refresh tools**.

## Clean state

As in [codex.md](codex.md).

## S1. First setup

1. Tell Dot only: `Set up <server>/setup.md` (after a page change, add `?v=<n>`: ChatGPT's web tool caches pages).
2. Pass: Dot reads the page and sends the five steps to add the connector (name `Switchboard Chat` and URL inline, step 4 "Tick "I understand", tap Create as a plugin, and follow the steps there", step 5 "say: done, start listening"). Dot can't add the connector itself, and ChatGPT has no link that fills the form in.
3. Follow them: Plugins → Add → Add custom MCP server, the name (another one if it's taken) and URL, Create as a plugin, Continue, Open Telegram, pick or create the bot. Then send Dot `done, start listening`.
4. Pass: Dot calls `router_setup`, subscribes to `bot.message` and gives the bot its picture by URL, without asking again (no waiter task in the sidebar); the bot says it's ready, has Dot's look on a soft blue background, and is named as Dot's profile shows it. If Telegram is renaming too often (429), the name follows by itself once Telegram allows it, and Dot says so if asked.
5. DM the bot a marker and a question. Pass: answered within 3 min, without touching ChatGPT.
6. Ask Dot something in ChatGPT. Pass: it answers at once.

## S2b. Wake reliability

Send 5 Telegram messages, one at a time, waiting for each reply. Send one of them within 10 s of the previous reply, while Dot is still starting its next waiter. Pass: every one is answered without touching ChatGPT, each within 3 min.

## S5

`/status` names the ChatGPT chat by its id.
