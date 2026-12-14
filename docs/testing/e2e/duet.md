# End-to-end: Claude Duet

Read [README.md](README.md) first. Runner: Claude. The user does the taps and pastes in the Duet app when your tools can only view it. Codex can't run this one.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (in a second Duet channel) | ✓ (a new agent) |
| S4, S9 (groups) | ✓, see below | n/a |

## Things to know

- Duet uses the Claude account's connectors. If a Switchboard connector for the test server is already on the account, Duet reuses it, so a true first setup needs the clean state from [claude-code.md](claude-code.md#clean-state).
- Duet answers the bot itself, in its channel. A small Claude Code session (the waker) wakes it when messages arrive: setup shows the waker's Start card, which the user taps.
- Duet answers the owner's DM on its own. For anyone else, including groups, it may show the owner a draft first: record that as expected, not a failure, and approve only if the user agrees.

## S1. First setup

1. In a new Duet channel, paste only the setup link.
2. If Duet sends the "Add Switchboard to Claude" link, the user connects it and picks Telegram or WhatsApp, then signs in as in [claude-code.md](claude-code.md) S1 step 5.
3. The user taps the waker's **Start** card.
4. Pass: Duet says Switchboard is running and names the bot, and the bot says it's ready.

## S5

`/status` names Claude Duet. `/stop` stops Duet's current answer.

## S6. Second bot

In a second Duet channel, paste the setup link. Pass: it doesn't take over the first channel's bot. On Telegram the manager bot offers a new bot, named for Claude Duet; on WhatsApp it asks for a new agent.

## S10. Moving the bot

Paste the setup link in a new Claude Code cloud session while Duet runs the bot. Pass: after the user confirms, the Claude Code session runs the bot and Duet is told the bot moved, and stops.
