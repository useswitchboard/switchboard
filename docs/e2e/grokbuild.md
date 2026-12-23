# End-to-end: Grok Build

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser signed in to cursor.com and grok.com.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (a second bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- One Grok Build cloud chat answers the bot: the chat Switchboard was set up in. It shows as working while it listens, and "Triggers 1" is its restart timer.
- The MCP server's address is `<server>/grok-build`. GrokBot's connector (`/mcp`) works too.
- An account can have 20 Telegram bots. At the limit, Telegram's Create button does nothing but show a short "Bot Limit Exceeded" notice.

## Clean state

Archive the test chats, and remove the test MCP server at grok.com/dashboard/plugins (only within the cleanup the user authorized).

## S1. First setup

1. In a new Grok Build chat with Cloud selected, paste only the setup link. Without the MCP server, it gives the link where to add it.
2. Add it, and say "done" in the same chat. Pass: a Sign In card shows in the chat, and once you signed in it goes on by itself. Everything happens in this one chat.
3. Pass: the bot says it's ready, and nothing had to be pasted from Grok Build into Switchboard.
4. Send the bot a message, then a follow-up. Pass: each is answered within about 10 seconds.

## Closed app

1. Quit the Grok Build app and close every cursor.com tab. Check that no process of the app is left: its folder may still be `Cursor.app`.
2. Send the bot a message. Pass: it answers.

## Long run

1. Leave the bot alone for over an hour, then send a message. Pass: it answers within seconds.
2. Do the same after a night, with the app and every tab closed.
3. Press Stop in the listening chat, and send a message. Pass: the timer starts the chat again within about 10 minutes, the log shows a `listen` call, and the message is answered.

## A chat on the computer

In the desktop app, start a chat that runs on this computer and paste the setup link. Pass: it says to start a new chat with Cloud selected, and sets up nothing.

## S5

`/status` links to the Grok Build chat.

## S1 on GrokBot's connector

With GrokBot's connector in the account and no Grok Build one, paste the setup link in a new Grok Build chat and ask for a new bot. Pass: nothing to add and no sign-in; it shows the link to create the bot, waits, and starts listening by itself. The new bot has Grok Build's name and picture, and GrokBot's own bot still answers as before.

## S7

In another new chat, paste the setup link and ask to move @<bot> there. Pass: the new chat answers, and the old one says it no longer runs the bot and stops.
