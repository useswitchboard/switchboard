# End-to-end: Claude Duet

Read [README.md](README.md) first. Runner: Codex or Claude, driving the Duet app if its tools can; where they can't, the user does that tap or paste.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (in a second Duet channel) | ✓ (a new agent) |
| S4 (groups) | ✓, see below | n/a |
| S9 | not yet: Claude Duet runs one bot for now | n/a |

## Things to know

- Duet uses the Claude account's connectors. If a Switchboard connector for the test server is already on the account, Duet reuses it, so a true first setup needs the clean state from [claude-code.md](claude-code.md#clean-state).
- Duet answers the bot itself, in its channel. A small Claude Code session (the waker) wakes it when messages arrive: setup shows the waker's Start card, which the user taps.
- Duet answers the owner's DM on its own. For anyone else, including groups, it may show the owner a draft first: record that as expected, not a failure, and approve only if the user agrees.

## S1. First setup

1. In a new Duet channel, paste only the setup link.
2. If Duet asks the user to search for "Switchboard Chat" in Settings > Plugins, the user connects it and picks Telegram or WhatsApp, then signs in as in [claude-code.md](claude-code.md) S1 step 5.
3. Before the user taps it: the bot tells them to go back to the Claude Duet chat and tap Start on the waker card (not "I'm ready"); `/start` and a DM say the same, and a DM shows no typing.
4. The user taps the waker's **Start** card.
5. Pass: Duet says Switchboard is running and names the bot, and the bot says it's ready once the waker runs.

Without the waker: don't tap the card, send the bot a DM, then write anything to Duet in its chat. Pass: Duet answers the DM and offers the waker's Start card again (once, and not after the user declines it). After Start, the bot says it's ready and answers the next DM by itself.

## S5

`/status` names Claude Duet. `/stop` stops Duet's current answer.

## S6. Second bot

In a second Duet channel, paste the setup link while the first channel's waker runs. Pass: it doesn't take over the first channel's bot, and offers no second waker. For now Claude Duet runs one bot: Duet says Switchboard already runs @<bot> in another Claude Duet chat, which answers it. The bot still answers from the first channel. (One bot per Duet channel is planned; then this becomes a new bot, as for Claude Code.)

## S10. Moving the bot

Paste the setup link in a new Claude Code cloud session while Duet runs the bot. Pass: after the user confirms, the Claude Code session runs the bot, and Duet's waker gets `NOT_DUET` and says Claude Duet no longer answers the bot (Duet itself is usually not told: it only hears `MOVED` in a `next_events` call open at that moment).
