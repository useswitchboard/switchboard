# End-to-end: Gemini's Agent chat

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser on gemini.google.com, signed in to a personal Google account in the US that has the Agent. How it works: [server/agents/gemini/ARCHITECTURE.md](../../server/agents/gemini/ARCHITECTURE.md).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8 | ✓ | ✓ |
| S4 (groups) | ✓ | n/a |
| S6, S9 | ✓, with another agent as the second bot (an account has one Agent chat) | n/a |
| S10 | n/a (one Agent chat) | n/a |

## Things to know

- A Google account has one Agent chat. It keeps its history, so it remembers earlier runs: use new markers, and tell the user that the test's messages stay in it.
- The chat loops on `next_events` in a task, in waits of up to 50 s, and starts a new task about every hour (`TASK_LIMIT`). Its calls go on with the browser tab closed.
- Writing in the chat interrupts the loop, and Gemini may end its task to answer. Don't ask it how it's doing: read the server log.
- Gemini asks once for each tool. Only the user answers these.

## Clean state

Tell the Agent chat to stop, then remove custom connectors that point at the test server under **Customize**, **Connectors** (disconnect, then delete; only within the cleanup the user authorized).

## S1. First setup

1. In the Agent chat, send only: `Set up <server>/setup.md`.
2. Pass: it answers with a link to Gemini's connectors page, where the form already has the test server's address. The sign-in page opens with the Gemini mark. Log in with Telegram as in [claude-code.md](claude-code.md) S1; the manager bot names Gemini and oauth-redirect.googleusercontent.com.
   Back in Gemini, finish what the chat's message says: the last **Connect** (in "Save your custom app"), then **Read only** and **Write/delete** set to **Allow** on Switchboard's page. Pass: the message named both.
3. Back in the Agent chat, send `done`. Pass: the chat calls `router_setup`, says the bot is running, and loops on `next_events` without being told to or asking for a permission; the bot says it's ready and is named Gemini, with the Gemini mark as its picture.

## S5

`/status` links Gemini's Agent chat.

## Extra: connected again

While the loop runs, disconnect the connector (Gemini says that its listener stopped), sign in again with the same bot, and send `continue` in the Agent chat. Pass: the chat calls `router_setup` by itself, and the bot's next message is answered.

## Extra: one task after another

Both fail with the real Gemini (2026-12-29): [why](../../server/agents/gemini/ARCHITECTURE.md).

Run the server with `CLOUD_GEMINI_WAIT=5`, so a task's calls are used up in minutes, and write nothing in Gemini during the test.

1. With `CLOUD_GEMINI_CALLS=12`: wait for three changes of task. Pass: after each `TASK_LIMIT` in the server log, "Gemini listens again" follows by itself, and a message sent between two tasks is answered.
2. With `CLOUD_GEMINI_CALLS=1000`: wait until Gemini ends the task by itself. Pass: a new task listens without anyone writing in Gemini. Note how many calls the task made.

## Extra: the loop stops

Stop the chat's task and send the bot a message. Pass: the owner gets a DM that Gemini stopped listening and how to restart it; after "continue" in the Agent chat, the bot answers again and the owner hears that Gemini is back.
