# End-to-end: Grok Build

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser signed in to cursor.com and grok.com.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (a second bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- Grok Build answers through a webhook automation named "Switchboard @<bot>", in its cloud. A first message takes 10 to 15 seconds; one sent within 45 seconds of an answer takes about half that.
- The MCP server's address is `<server>/grok-build`. GrokBot's connector (`/mcp`) works too.

## Clean state

Delete any "Switchboard …" automations for the test server at cursor.com/automations, and its MCP server at grok.com/dashboard/plugins (only within the cleanup the user authorized).

## S1. First setup

1. In a new Grok Build chat, paste only the setup link. Without the MCP server, it gives the link where to add it.
2. Add it, and say "done" in the same chat. Pass: a Sign In card shows in the chat, and once you signed in it goes on by itself. Everything happens in this one chat.
3. Pass: it ends its turn with the link to Switchboard's page.
4. On the page: **Open Grok Build**, **Create**, **Edit**, then paste the webhook address and the auth header, and **Connect**. Never put the header in a chat, a screenshot or a log.
5. Pass: the page says "Connected", and the bot (or the manager bot, if the bot's chat wasn't started) says it's ready.

## Closed app

1. Wait a minute after the last answer, so no run is waiting.
2. Quit the Grok Build app and close every cursor.com tab. Check that no process of the app is left: its folder may still be `Cursor.app`.
3. Send the bot a message. Pass: it answers, and the server's log shows a new wake ("woke the routine").

## S5

`/status` names Grok Build.

## S1 on GrokBot's connector

With GrokBot's connector in the account and no Grok Build one, paste the setup link in a new Grok Build chat. Pass: nothing to add and no sign-in; it adds a new bot, or uses a free one, and gives the page's link. Once connected, the bot has Grok Build's name and picture.

## S7

Paste the setup link again and name the bot: "Set up @<bot> again". (Without a name, a live bot is left alone and a new one is added.) Pass: the new automation answers, and the old one is no longer woken.
