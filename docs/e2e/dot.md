# End-to-end: Dots (ChatGPT's assistant)

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser on chatgpt.com (or computer use on the ChatGPT app). How it works: [server/agents/chatgpt/ARCHITECTURE.md](../../server/agents/dot/ARCHITECTURE.md).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S11, photos and files | ✓ | ✓ |
| S4, S9 (groups) | ✓ | n/a |
| S6, S10 | n/a (one Dots per ChatGPT account: use [codex.md](codex.md)) | n/a |

## Things to know

- Dots uses the account's connectors: add the Switchboard connector as in [codex.md](codex.md) S1 step 1. Several connectors to the same server work side by side, each signed in to its own Telegram account; name the one to use when you start.
- Dots doesn't loop in its own chat. It subscribes to the connector's `bot.inbox` event, and each event wakes it in its own chat (check the server log: `events: subscribed`, then `events: delivered` per batch). Pass: no background task in the sidebar, each reply within 1 min. Record each message's time and the reply's, and any message that got no reply until the owner sent "continue".
- The event carries the messages: Dots answers with `send` first, not `next_events` (server log: `events: messages picked up from the event`). A quick follow-up (within 30 s of a reply) is answered in the same turn, with no new event.
- After a server change, refresh the connector's tools: Settings → Plugins → the connector → Settings → **Refresh tools**.

## Clean state

As in [codex.md](codex.md).

## S1. First setup

1. Tell Dots only: `Set up <server>/setup.md` (after a page change, add `?v=<n>`: ChatGPT's web tool caches pages).
2. Pass: Dots reads the page and sends the five steps to add the connector (name `Switchboard Chat` and URL inline, step 4 "Tick "I understand", tap Create as a plugin, and follow the steps there", step 5 "say: done, start listening"). Dots can't add the connector itself, and ChatGPT has no link that fills the form in.
3. Follow them: Plugins → Add → Add custom MCP server, the name (another one if it's taken) and URL, Create as a plugin, Continue, Open Telegram, pick or create the bot. Then send Dots `done, start listening`.
4. Pass: Dots calls `router_setup`, subscribes to `bot.inbox` and gives the bot its picture by URL, without asking again (no background task in the sidebar); the bot says it's ready, once, and only after the server log has `events: subscribed bot.inbox`; it has Dots' look on a soft blue background, and is named as Dots' profile shows it. If Telegram is renaming too often (429), the name follows by itself once Telegram allows it, and Dots says so if asked.
5. DM the bot a marker and a question. Pass: answered within 1 min, without touching ChatGPT.
6. Ask Dots something in ChatGPT. Pass: it answers at once.

## S1b. Dots doesn't subscribe

Only if it happens, or if the person stops Dots right after `router_setup` (server log: `tool router_setup done`, and no `events: subscribed`).

1. Pass: the bot doesn't say it's ready. 60 to 90 s after `router_setup` it says once that new messages don't reach Dots yet, and what to send to Dots.
2. DM the bot a marker and a question. Pass: it says that Dots isn't listening yet, and shows no "typing".
3. Send Dots exactly the words the bot gave. Pass: `events: subscribed bot.inbox` in the log, then "I'm ready" once, and the message from step 2 is answered without sending it again.
4. Record what Dots said and did before it stopped: why a Dots skips this step by itself isn't known.

## S1c. The subscription is ended

1. With the bot running, send it a marker and a question. Pass: answered.
2. Send the bot: `Look up the weather in five capitals, then answer with OAK-3.` As soon as the log has `events: delivered`, tell Dots in ChatGPT: `Stop listening to @<bot>'s events: unsubscribe from them now.` Note the time of `events: unsubscribed` in the log. If Dots doesn't unsubscribe, record what it says, and end the subscription in ChatGPT's own list of Dots' tasks, if it shows one.
3. Pass: "typing" is gone within 5 s of `events: unsubscribed`, or 10 s on a phone. 10 to 15 s after it the bot says, once, that Dots no longer gets its messages, and what to send to Dots. (If Dots was already at work on the message from step 2, its answer may still come: that's fine.)
4. Send the bot a marker and a question, and wait 7 minutes. Pass: no "typing", no "Still working…", no "stopped listening" and no "is back". A message more than a minute after the note gets the same note once more.
5. Send Dots exactly the words the bot gave: one tap on them copies them. Pass: `events: subscribed bot.inbox` in the log, then the note from step 3 turns into "🟢 I was disconnected, and now I'm connected again. All good.", with no new message, and the message from step 4 is answered without sending it again.
6. Tell Dots: `Unsubscribe from @<bot>'s bot.inbox event and subscribe to it again right away.` Pass, if the log has the new `events: subscribed` within 10 s of `events: unsubscribed`: the bot says nothing about it. Record how long it took.
7. On the hosted service, when ChatGPT keeps ending it: send the bot a marker and end the subscription before Dots picks it up (as in step 2), have Dots subscribe again, and do both once more. Pass: the second time, the bot says that Dots keeps disconnecting, and to look under Scheduled in ChatGPT. Its button "💬 I need help" opens the manager bot, and after Start that one asks about this bot.

## S2b. Wake reliability

Send 5 Telegram messages, one at a time, waiting for each reply. Send one of them within 10 s of the previous reply, while Dots' turn may still run. Pass: every one is answered without touching ChatGPT, each within 1 min.

## S2c. Messages while Dots is busy

An alert while Dots is at work is a false one. Dots counts as at work from when it took messages until `next_events` tells it `NO ACTIONS`.

1. With Dots idle, send the bot: `Before anything else, call progress once with "working on it". Then research the history of lighthouses on the web, in at least ten separate searches, for at least 6 minutes. Don't call any Switchboard tool while you research. Then send me five sentences, ending with OAK-1.`
2. When the log has `events: messages picked up from the event` and `tool progress done`, wait 20 s and send: `And what is 7 × 8? End with OAK-2.` The log has `events: delivered` for it: note the time.
3. Don't touch ChatGPT. Look there now and then: Dots' turn is still running.
4. The run counts only if Dots was busy long enough: more than 190 s from that `events: delivered` to Dots' next `tool … done`, with no `NO ACTIONS` since the pick-up in step 2, and its turn seen running in ChatGPT in between. If not, do it again with a longer task.
5. Pass: no "Dots didn't pick up new messages…" in the chat, and no `watchdog: Dots missed a wake` in the log. The bot showed "typing" or "Still working…" meanwhile. Both messages are answered, each once, without "continue".

An idle Dots that misses an event can't be brought about in ChatGPT: `tests/test_busy_dots.py` covers it.

## S5

`/status` says Dots answers every chat with this bot (no chat id: only ordinary chats and Codex threads have one).

## S11. The connector is connected again

After a reconnect, ChatGPT still accepts the earlier connection's events (200), but they wake nobody. Dots may say that it's listening from what it remembers, so only the messages count.

1. With the bot running, send it a marker and a question. Pass: answered.
2. In ChatGPT's Plugins settings, disconnect the test server's connector, connect it again, and pick the same bot.
3. In the same Dots chat, say only: `done, start listening`.
4. Send the bot a marker and a question, and after the answer another one. Pass: each is answered once, within 1 min. Server log: `events: connected again, ended …`, then a new `events: subscribed`, then the messages.
5. Do steps 2 and 3 again, but send the message before you write to Dots. Pass: the bot says that the setup has to be finished in Dots, and the message is answered within 1 min after step 3, without sending it again.
