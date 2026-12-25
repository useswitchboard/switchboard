# End-to-end: Grok Build

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser signed in to cursor.com and grok.com.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (a second bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- One Grok Build chat answers the bot: the chat Switchboard was set up in. It shows as working while it listens, and "Triggers 1" is a cloud chat's restart timer.
- What matters is where the chat runs. A cloud chat shows the same in the browser and in the desktop app, but each signs in its own way: the desktop app gets the sign-in back on the computer (`http://localhost:8787/callback`). A chat on the computer answers only while the computer is on and awake, with Grok Build open.
- The MCP server's address is `<server>/grok-build`. GrokBot's connector (`/mcp`) works too. A cloud chat sees the MCP servers added on the website, and none that were added only on the computer.
- Grok Build can remember a sign-in by address. If the Sign In card doesn't show, remove every MCP server with that address and start a new chat.
- What each case should look like, step by step, with the exact words: [What the person sees](../../server/agents/grokbuild/ARCHITECTURE.md#what-the-person-sees). If a run shows something else, fix that section too.

## Clean state

Archive the test chats, and remove the test MCP servers at grok.com/dashboard/plugins (only within the cleanup the user authorized). Stop a chat that still listens before you use its bot in another one.

## Regular run

A first-time user: a cloud chat in the browser, no Switchboard connector in the account, and a new bot. It goes through every step a person can meet in the setup, and through the wake-up, the answers and the commands.

1. **S1.** In a new chat with Cloud selected, paste only the setup link.
   - It gives the address where to add the MCP server, with the name and address to type. Add it, and say "done" in the same chat.
   - A Sign In card shows in the chat. Once you signed in, it goes on by itself.
   - Pass: the chat says the bot is ready before it starts to listen, and the bot says so too. Everything happened in this one chat, and nothing had to be pasted from Grok Build into Switchboard.
2. **S2, S3.** Pass: each message is answered within about 10 seconds.
3. **Closed app.** Close every cursor.com tab, and quit the Grok Build app if it's open. Check that no process of the app is left: its folder may still be `Cursor.app`. Send the bot a message. Pass: it answers as fast as before.
4. **S5.** Pass, for `/status`: it links to the Grok Build chat.

## Complete suite

The regular run, then the rest of the setup cases, then the rest of the tests of the running bot.

### Setup cases

Run S1 and S2 in each. For the cases in the browser, start with only the connector that the case names.

| Where the chat runs | Opened in | Connector already in the account | Pass |
|---|---|---|---|
| Cloud | Browser | none | the regular run |
| Cloud | Browser | Grok Build's | nothing to add and no sign-in. If another chat answers its bot, the manager bot sends a menu: **↪️ Move @<bot> here** or **🤖 Create a new bot**. Tap one: the chat starts listening by itself. Run it once with each button |
| Cloud | Browser | GrokBot's | the same, with GrokBot answering its bot. The menu says "Grok Build". After Move, the bot has Grok Build's name and picture, and GrokBot's routine isn't woken any more. After Create, the new bot has them, and GrokBot's own bot still answers as before |
| Cloud | Browser | only one added on the computer | the chat doesn't see it, and goes on as with none |
| Cloud | Desktop app | none, or one of the above | the same as in the browser. With none, click Sign In in the desktop app: once you connected, the chat there goes on by itself |
| Computer | Desktop app | none on this computer | first it says that the bot will answer only while the computer is on and awake, with Grok Build open, and asks whether to go on or use a cloud chat. On yes, it opens the screen that adds the MCP server: click Install, then Sign In. The bot answers, and `/status` says the chat is on your computer |
| Computer | Desktop app | any | the same question. Answer that you'd rather use the cloud: it sets up nothing |

### The running bot

The chat and the server are the same whichever way the bot was set up, so run these on one case, or two to feel safe:

1. **An hour of quiet.** Leave the bot alone for an hour with the app and every tab closed, then send a message. Pass: it answers within seconds.
2. **A stopped chat.** Press Stop in the listening chat, and send a message. Pass: the timer starts the chat again within about 10 minutes, the log shows a `listen` call, and the message is answered.
3. **A server restart.** Deploy the test server again while the chat listens, and send a message once it's up. Pass: it answers.
4. **S4**, **S6**, **S8** and **S9**.
5. **S7.** Paste the setup link in the chat that listens. It's read only once the chat's turn ends, so press Stop first.
6. **The computer asleep** (a chat on the computer). Let the computer sleep for 10 minutes, then send a message. Pass: the owner is told once that messages wait and why, and nothing before the message. Once the computer is awake, the message is answered.
7. **S10.** In another new chat, paste the setup link and ask to move @<bot> there. Tap **↪️ Move @<bot> here** in the manager bot's menu. Pass: the new chat answers, and the old one says it no longer runs the bot and stops.
