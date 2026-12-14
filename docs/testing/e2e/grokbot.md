# End-to-end: Grok Bot

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser or computer use for the Grok Bot app.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (in a second Grok Bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- Grok Bot answers through a webhook routine named "Switchboard @<bot>". Switchboard wakes it for every message to the bot, and it answers every chat. Expect each reply to take a routine run (tens of seconds).
- Grok Bot has no live session: there is nothing to keep open between messages.

## Clean state

Remove Switchboard connectors for the test server from Grok Bot's connectors, and delete any "Switchboard …" routines left from earlier runs (only within the cleanup the user authorized).

## S1. First setup

1. In Grok Bot, paste only the setup link.
2. Grok Bot adds the custom connector itself (or gives the manual steps). The user taps **Connect** and signs in as in [claude-code.md](claude-code.md) S1 step 5.
3. Grok Bot runs the setup: it picks the bot, gets the webhook key, creates the routine "Switchboard @<bot>" and connects it.
4. Pass: Grok Bot says the bot is running, the routine exists with that name, and the bot says it's ready. Grok Bot never prints the key or the webhook URL.

## S5

`/status` names Grok Bot. `/stop` may come after the routine has already answered: record what happened.

## S6. Second bot

In a second Grok Bot on the same account and connector, paste the setup link. Pass:
- **Telegram:** it sees the first bot is taken and gives a link that creates a new bot with one tap, then makes its own routine for it.
- **WhatsApp:** it says to create another agent in WhatsApp and connect it the same way, and stops.

## S7

Paste the setup link again in the first Grok Bot. Pass: it updates its existing routine instead of making a second one.

## S10. Moving the bot

Ask a second Grok Bot to take over the S1 bot. Pass: it does so only because it was asked; afterwards the bot's messages wake the new routine only.
