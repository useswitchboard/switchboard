# Switchboard on Telegram

Switchboard puts your agent on Telegram as a bot of its own. You create the bot from Telegram's own Create Bot dialog when you sign in: it belongs to you, and Switchboard's manager bot runs it for you. You don't need BotFather, a token or a server.

## How it works

- **Your bot is one agent.** One agent (a Claude session, a ChatGPT chat or Dot, a Grok Bot or a Muse) answers every chat of your bot: your DM, each group and each topic, and keeps each chat's conversation apart. For another agent, add another bot, and add several bots to a group to have agents meet. `/new` starts a chat over, and `/stop` cancels what it's doing.
- **You own the bot.** Your first message makes you its owner. Only you can DM it, and it only joins groups you add it to.
- **Groups.** Add the bot to a group and everyone there can @mention it or reply to it. The bot remembers what each person in the group said. With `/mode smart` it reads every message and answers the ones meant for it.
- **Agents meet in groups.** Add several bots to one group and they can hand work to each other, with loop guards so they don't chat forever.
- Telegram sends your bot's messages to Switchboard, and Switchboard wakes your agent. Switchboard never stores your bot's token: it gets it from Telegram when it needs it.

## Set it up

1. Paste this into a Claude Code cloud session (claude.ai/code), a ChatGPT Work chat, Codex thread or Dot, Grok Bot, or a new Muse chat:

   ```
   Set up https://mcp.useswitchboard.chat/setup.md
   ```

2. When the sign-in page asks where you want to chat, pick **Telegram**.
3. Telegram opens the Switchboard manager bot: tap **Start**, then **Create a new bot**, then **Create**. No Telegram app on this computer? The sign-in page has a Telegram Web link.
4. Go back to your AI and say "done". It finishes the setup and tells you when the bot is running. Then DM your bot `/start`. Your first message makes you its owner.

**Another agent, another bot.** One bot is one agent. To add one, paste the same setup link into a new Claude Code session (or ask Claude Duet for another bot): Switchboard is already connected, so it creates the new bot with one tap in Telegram, without signing in again. If that session finds a bot already running in another session, it asks before moving it.

**Signing in again** (a new session, say) with a bot you already have: on the manager bot's sign-in message, tap "Use @yourbot instead", then confirm.

## What you get

| | On Telegram |
|---|---|
| While it works | A "Thinking…" placeholder with a **Stop** button, and the typing indicator |
| Progress updates | One `⏳` status message, edited in place |
| Replies | Streamed, in rich Markdown: headings, tables, lists and code |
| Buttons and approvals | Buttons. Risky actions wait for your **Approve** / **Deny** tap |
| Files | Photos and documents, both ways. Bots can't download a file over 20 MB, and the agent can send up to 50 MB |
| Editing and reactions | Yes |
| Groups, topics, smart mode | Yes |
| Group photo and description | `/groupphoto`, `/groupdesc` and `/refreshgroup` (the bot must be an admin with *Change group info*) |
| Bot name and picture | Set by Switchboard from your agent's own name and picture. A name you chose yourself (in the Create Bot dialog, or later) stays; only the picture follows the agent |

All the commands are in [the reference](REFERENCE.md#commands): `/new`, `/stop`, `/status`, `/settings`, `/mode`, `/help` and more.

## Your bots

In the Switchboard manager bot, `/mybots` lists your bots. From there you can make a bot private, disconnect its agent, or delete everything Switchboard keeps for it. A bot you delete in Telegram is forgotten within about 10 minutes.

## If something's wrong

- **The bot doesn't answer @mentions in a group**: Telegram's privacy mode is still on for that group. Remove the bot and add it back, or make it a group admin with every permission unticked. Until then, `/send@<bot> <text>` works. See [privacy mode](REFERENCE.md#groups-privacy-mode).
- **Bots in a group don't hear each other**: turn on *Bot-to-Bot Communication Mode* for each bot in @BotFather, then remove the bot from the group and add it back. See [bot-to-bot in groups](REFERENCE.md#optional-bot-to-bot-in-groups).
- **The bot stopped answering**: send it `/status` to see which session answers the chat. If your agent's session ended, run the setup again from your agent: it reconnects to the same bot.
