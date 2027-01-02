# End-to-end: ChatGPT chats and Codex threads

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser on chatgpt.com (or computer use on the ChatGPT app). How it works: [server/agents/chatgpt/ARCHITECTURE.md](../../server/agents/codex/ARCHITECTURE.md).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (in a second chat) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- The chat is a ChatGPT chat with the Switchboard connector on, and its level (next to the message box) on **Medium** or higher: on Instant it can't run a bot. Pick a model that keeps calling tools in a long turn (GPT-6.2 Sol worked), and record which one you used.
- The chat subscribes to the connector's `bot.inbox` event, and each event starts a new turn in it (server log: `events: subscribed`, then `events: delivered` per batch). Without events, the bot is answered only while the chat's turn runs its `next_events` loop: then record whether it kept looping without being told, and for how long.
- The event carries the messages: the chat answers with `send` first, not `next_events` (server log: `events: messages picked up from the event`). A quick follow-up (within 30 s of a reply) is answered in the same turn, with no new event.
- ChatGPT ends a connector call at about 120 s, so expect `next_events` calls of up to 90 s.
- ChatGPT can't add the connector itself: the user adds it (below).
- In ChatGPT's composer, "@" opens a mention picker: name a bot without it (`chatgpt_x_bot`, not `@chatgpt_x_bot`).
- The chat's loop runs on ChatGPT's servers: it keeps going with the browser tab closed or asleep.

## Clean state

In ChatGPT's Plugins, remove custom MCP servers that point at the test server (only within the cleanup the user authorized).

## S1. First setup

1. The user adds the connector: **Plugins → Add → Add custom MCP server**, the test server's `/mcp` URL, OAuth. The sign-in page opens with ChatGPT's mark (the OpenAI mark): on a server with WhatsApp sign-in it asks **Where do you want to chat?** (pick Telegram here); on a Telegram-only server it says **Log in with Telegram**, with the button **Open Telegram**. Log in with Telegram as in [claude-code.md](claude-code.md) S1 step 5; the manager bot must name ChatGPT and chatgpt.com.
2. In a new chat on Medium with the connector on, send only: `Start Switchboard`.
3. Pass: the chat calls `router_setup` with an id it made up, says the bot is running, and subscribes to `bot.inbox` without being asked (or, without events, keeps looping on `next_events`); the bot says it's ready and is named ChatGPT, with the OpenAI mark as its picture.

## S1c. A Codex thread

1. In ChatGPT's Codex section, open a new thread (it runs on a cloud machine with a `/workspace` shell) and send only: `Set up <server>/setup.md`. It asks whether to keep answering until told to stop: answer `yes`. Move the S1 bot there from the manager bot's menu.
2. Pass: the thread calls `router_setup` with `app: "codex"`, says it can't subscribe, and loops on `next_events`; the bot is renamed Codex, with the Codex mark; the first chat's subscription ends (server log: `events: moved to another chat`).
3. DM the bot a marker and a question. Pass: answered within 2 min, and only the Codex thread answers.
4. Leave it alone for 2 hours, then DM the bot again. Pass: it never stopped calling `next_events` (server log), and the second message is answered too.
5. Type `stop` in the thread. Pass: its loop ends.

## S5

`/status` names the ChatGPT chat by its id (not a claude.ai link).

## S10

In a new chat on Medium, say `Start Switchboard` and ask to run the S1 bot here. Pass: the manager bot's menu says "a ChatGPT chat (<id>)", and after the tap the new chat runs the bot.

## Extra: the loop stops

Only for a chat that runs the loop (it couldn't subscribe to events): stop the chat's turn (the stop button) and send the bot a message. Pass: within about 7 minutes the owner gets a DM that ChatGPT stopped listening and how to restart it; after the words that it gives ("continue", or for a Codex thread "keep answering until I tell you to stop") in that chat, the bot answers again. That DM then says "🟢 I was disconnected, and now I'm connected again", and another stop in the next 6 hours edits it instead of sending a new one. A chat on events doesn't stop listening when a turn stops; if an event isn't picked up for 150 s while the chat is idle (15 minutes from its last call while it's at work), the owner gets "didn't pick up new messages… send: continue" instead.
