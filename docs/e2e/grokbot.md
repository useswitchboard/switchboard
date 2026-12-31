# End-to-end: Grok Bot

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser or computer use for the Grok Bot app.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (in a second Grok Bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- Grok Bot answers through a webhook routine named "Switchboard @<bot>". Switchboard wakes it for every message to the bot, and its run hands the message over to the Bot's own conversation, which answers. Expect each reply to take tens of seconds.
- That conversation is the memory of every chat. Until a check after the setup has shown that the handover works, the run answers itself, with the history Switchboard keeps.

## Clean state

Remove Switchboard connectors for the test server from Grok Bot's connectors, and delete any "Switchboard …" routines left from earlier runs (only within the cleanup the user authorized).

## S1. First setup

1. In Grok Bot, paste only the setup link.
2. Grok Bot adds the custom connector itself (or gives the manual steps). The user taps **Connect** and signs in as in [claude-code.md](claude-code.md) S1 step 5.
3. Grok Bot runs the setup: it picks the bot, gets the webhook key, creates the routine "Switchboard @<bot>" and connects it.
4. Pass: Grok Bot says the bot is running, the routine exists with that name, and the bot says it's ready. Grok Bot never prints the key or the webhook URL.
5. Pass: within about two minutes, the server's log says "the handover works: its own conversation answers from now on" for the bot.

## Memory

1. Tell the bot your favorite color, then a few other things, then ask for the color. Pass: it knows.
2. Send a message of about 4,000 characters that ends with the word FINISH, and ask for its last word. Pass: FINISH.
3. In a group, ask what you told the bot in the DM. Pass: it doesn't say.
4. Send `/new`, then ask for the color. Pass: it doesn't know.

## A routine that takes no messages

Use a test bot. The user pauses its routine "Switchboard @<bot>" in the Grok Bot app, or tells Grok Bot to. If Grok Bot still accepts the wakes (no `wake failed` in the server's log), delete the routine instead, and record which of the two refused.

1. **It's told, and nothing is lost.** Send two messages in the DM. Pass: one ⚠️ note says what to paste in Grok Bot, "Thinking…" doesn't stay, and the log has one `wake failed` line per try, with the reason that Grok Bot gave.
2. **A new setup.** Delete the routine, send two messages, and paste "Set up <link> again" in the Grok Bot. Pass: it makes the routine again for the same bot and doesn't offer a new bot, both messages are answered, each once, and no "Still working…" shows in the next 5 minutes.
3. **No new setup.** Pause the routine, send a message, and wait more than a minute after its ⚠️ note. Resume the routine, and send another message right away. Pass: both are answered, each once, and no second ⚠️ note comes.

## A Grok Bot that stays silent

Use a test bot whose Grok account has no usage left, with on-demand usage off. If there's none, tell the Bot in the Grok Bot app not to answer or call anything for its next message.

1. Send a message in the DM and wait 31 minutes. Pass: one ⏳ message says that it hasn't answered for 30 minutes: from the manager bot, with buttons, on the hosted service, and from the bot itself on a server of your own. On the hosted service, tap "😅 I'm not sure", follow the guide and tap what you found: the same message changes each time. And the log says "silent for 30 min".
2. Send another message and wait 31 minutes. Pass: no second note.
3. Let Grok Bot answer again, and send a message. Pass: it's answered. Record whether the messages from before are answered too, and how often.

## Several messages, one reply

The Bot's own conversation can answer several messages in one reply. In the DM:

1. Send a question that takes Grok Bot about a minute, and 5 seconds later a second one. If one reply answers both, and it came more than 20 seconds after the second message: pass if "Thinking…" and typing stop with that reply, and no "Still working…" shows in the next 5 minutes. If it sent two replies, record that and try again.
2. Send a question that takes over 30 seconds, and another just before its reply comes. Pass: "Thinking…" comes back under the first reply, and stops after the second.
3. In a group, @mention the bot twice in a row and wait for the reply to both, then @mention it again. Pass: typing stops after the first reply, and the next reply quotes the third message.

## A bot on the old version

A bot set up before the handover (its log says "memory: our history" at a start) and never set up again. To get one, set the bot up on a server version from before the handover, then upgrade the server. A bot that a newer version already set up doesn't become one that way: the older version leaves `own` in its `grok.json`, so take that out first. The log at the start of the upgraded server says which kind you have.

1. In the DM, send ten messages of about 800 characters, then "My city is Lisbon. Which city did I just say?". Pass: Lisbon, and no note that something is too long.
2. The same in a group, with a short question that @mentions the bot at the end. Pass: it answers there, and neither the group nor the owner's DM gets a note.
3. Send one message of about 4,000 characters that ends with the word FINISH, and ask for its last word. Pass: the bot says it couldn't read it and how to update, and doesn't answer something else. The next short message is answered.
4. Paste "Set up <link> again" in the Grok Bot and repeat step 3. Pass: FINISH.

## S5

`/status` names Grok Bot. `/stop` may come after the routine has already answered: record what happened.

## S6. Second bot

In a second Grok Bot on the same account and connector, paste the setup link. Pass:
- **Telegram:** it sees the first bot is taken and gives a link that creates a new bot with one tap, then makes its own routine for it.
- **WhatsApp:** it says to create another agent in WhatsApp and connect it the same way, and stops.

## S7

Paste the setup link again in the first Grok Bot. Pass: it updates its existing routine instead of making a second one, and the check passes again. Do the same with a bot set up before the handover, with "Set up <link> again": it says the routine delivers to this chat now, and the log says the handover works.

## S10. Moving the bot

Ask a second Grok Bot to take over the S1 bot. Pass: it does so only because it was asked; afterwards the bot's messages wake the new routine only.
