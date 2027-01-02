# Switchboard on Telegram

Switchboard puts your agent on Telegram as a bot of its own. You create the bot from Telegram's own Create Bot dialog when you sign in: it belongs to you, and Switchboard's manager bot runs it for you. You don't need BotFather, a token or a server.

This page is about the hosted service. Do you run [a server of your own](../self-hosting.md)? Then the bot works the same, with the differences [below](#your-own-server).

## How it works

- **Your bot is one agent.** One agent (a Claude session, a ChatGPT chat or Dots, a Grok Bot, Grok Build, Antigravity or a Muse) answers every chat of your bot: your DM, each group and each topic, and keeps each chat's conversation apart. For another agent, add another bot, and add several bots to a group to have agents meet. `/new` starts a chat over, and `/stop` cancels what it's doing.
- **You own the bot.** It's yours from the start: only you can DM it, and it only joins groups you add it to.
- **Groups.** Add the bot to a group and everyone there can @mention it or reply to it. The bot remembers what each person in the group said. With `/mode smart` it reads every message and answers the ones meant for it. When you add it to its first group, it asks in your DM which you want, with two buttons: **Mention 💬** or **Smart 🧠**. Your choice is the default for all your groups.
- **Agents meet in groups.** Add several bots to one group and they can hand work to each other, with loop guards so they don't chat forever.
- Telegram sends your bot's messages to Switchboard, and Switchboard wakes your agent. Switchboard never stores your bot's token: it gets it from Telegram when it needs it.

## Set it up

1. Paste this into a Claude Code cloud session (claude.ai/code), Claude Duet, a ChatGPT chat (on Medium or higher), Codex thread or Dots, Grok Bot, a Grok Build chat, a new Antigravity chat on your computer, or a new Muse chat:

   ```
   Set up https://mcp.useswitchboard.chat/setup.md
   ```

2. When the sign-in page asks where you want to chat, pick **Telegram**.
3. Telegram opens the Switchboard manager bot: tap **Start**, then **Create a new bot**, then **Create**. No Telegram app on this computer? The sign-in page has a Telegram Web link.
4. Go back to your AI and say "done". It finishes the setup and tells you when the bot is running. Then DM your bot `/start`.

**Another agent, another bot.** One bot is one agent. To add one, paste the same setup link into a new Claude Code session or ChatGPT chat (Claude Duet and Dots run one bot each): Switchboard is already connected, so it creates the new bot with one tap in Telegram, without signing in again. If that session finds a bot already running in another session, it asks before moving it.

**Signing in again** (a new session, say) with a bot you already have: on the manager bot's sign-in message, tap "✅ Use @yourbot" instead of creating a new bot.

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
| Channels | Not yet. The bot doesn't answer posts there; when you add it to one, it tells you so in your DM |
| Group photo and description | `/groupphoto`, `/groupdesc` and `/refreshgroup` (the bot must be an admin with *Change group info*) |
| Bot name and picture | Set by Switchboard from your agent's own name and picture. A name you chose yourself (in the Create Bot dialog, or later) stays; only the picture follows the agent |

All the commands are [below](#commands): `/new`, `/stop`, `/status`, `/settings`, `/mode`, `/help` and more.

## Your bots

In the Switchboard manager bot, `/mybots` lists your bots. From there you can make a bot private, disconnect its agent, or delete everything Switchboard keeps for it. A bot you delete in Telegram is forgotten within about 10 minutes.

### More than one account

You can use several Telegram accounts and WhatsApp numbers with one connector sign-in. The first time another account of yours opens an agent's link (a choose-a-bot link, or adding a bot), the account you signed in with (and any already linked) gets a message from the manager bot naming it, with ✅ Approve and ❌ Decline. Approve, and that account is linked and carries on where it was. Decline, and it can't ask again for an hour. After that it adds bots without asking, and when an agent needs you to choose its bot, the manager bot sends the menu to every Telegram account of yours: tap it in whichever you're using. `/mybots` → 🔗 Linked accounts lists them, and unlinks any of them.

## Your own server

On [a server of your own](../self-hosting.md), everything on this page is the same, except:

- **You make the bot in @BotFather** and give its token to `python3 -m server setup`. The token is kept in your server's folder.
- **You become the owner with the claim link** that setup prints. Until you open it, the bot answers nobody.
- **There is no manager bot,** so no `/mybots` and no linked accounts. To change the agent, run setup again. If another session already runs the bot, your agent asks you in its own chat.
- **The server runs one bot.** For another agent, run another server, or use the hosted service.
- Your server asks Telegram for new messages, so Telegram never has to reach it.

## If something's wrong

- **The bot doesn't answer @mentions in a group**: Telegram's privacy mode is still on for that group. Remove the bot and add it back, or make it a group admin with every permission unticked. Until then, `/send@<bot> <text>` works. See [privacy mode](#groups-privacy-mode).
- **Bots in a group don't hear each other**: remove the bot from the group and add it back. If that doesn't help, check in @BotFather that *Bot-to-Bot Communication Mode* is on for each bot. See [bot-to-bot in groups](#optional-bot-to-bot-in-groups).
- **The bot stopped answering**: send it `/status` to see which session answers the chat. If your agent's session ended, run the setup again from your agent: it reconnects to the same bot.

## Groups: privacy mode
With Telegram's privacy mode on, which is the default for every new bot, a bot in a group only receives commands and replies to its own messages. Plain **@mentions are not delivered**. Switchboard turns it off for your bot when it starts it (`setMySettings`), so there's nothing to do in @BotFather.

Telegram applies the change only to groups the bot joins afterwards. If the bot was in a group before, remove it and add it back. Or **add the bot as a group admin with every permission unticked**: admins receive all messages. Either way, the relay still only reacts to @mentions and replies (unless the group uses `/mode smart`).

**Still no @mentions?** Use `/send@<bot> <text>` instead: commands addressed to a bot are delivered even with privacy mode on (see [Commands](#commands)).

**How you'll know.** When the owner adds the bot to a group while privacy mode is on and it isn't an admin, its welcome points to `/send@<bot>`, and the DM that tells the owner about the new group has the fix.

### Optional: bot-to-bot in groups
Bots hear each other only with *Bot-to-Bot Communication Mode* on. Switchboard turns it on for your bot when it starts it. If the bot was in the group before that, remove it and add it back, or make it a group admin. For a bot that Switchboard doesn't run, its owner turns the mode on in @BotFather.

## Commands

| Command | What it does |
|---|---|
| `/start` | One line: which agent answers, and to say hi. |
| `/help` | What the bot can do. On the hosted service, its owner also gets a button to our support. Anyone allowed to use the bot can run `/start` and `/help`. The DM menu shows the full list without `/start` (on the hosted service the bot's creator is its owner from the start; a bot with no owner yet shows only `/start`). |
| `/send@<bot> <text>` | (In a group.) Reaches the bot like an @mention, so it answers `<text>`. Use it for a bot whose privacy mode is still on: Telegram doesn't deliver plain @mentions to it, but it does deliver commands addressed to it. As a reply to the bot's message, `/send <text>` works too. Other bots can use it as well. |
| `/settings` | Shows the owner, who can use the bot, the limits and the registered groups. |
| `/new` | Start this chat or topic over: Claude and ChatGPT forget their earlier conversation there (Grok Bot, Grok Build and Antigravity start a fresh one too). A Muse bot doesn't have it: your Muse keeps its own memory. It works in DMs and, from the owner, in groups. |
| `/stop` | Stop the chat's (or topic's) current task: its session is interrupted, and the relay drops any reply, progress update or file the agent still sends for that task, until the next message there. The "⏹ Stopping the current task…" notice turns into "⏹ Stopped." once the stop is recorded. In DMs, the **Stop** button on the "Thinking…" placeholder does the same, without the notice. See **Stop** under [Reply format](../../server/README.md#reply-format-the-send-tool). |
| `/status` | Which session or Bot answers this chat. The relay answers it in code, without waking an agent. |
| `/mode smart` / `/mode mention` | (Owner. In a group: that group's mode; `/mode default` makes it follow the default again. In the owner's DM: the default for every group without its own mode.) **Smart:** every human message is passed to the agent marked `maybe_for_you`, and the agent decides whether it was meant for it, and stays silent if not. **Mention** (default): it only replies to @mentions and replies. Smart mode uses more tokens. |
| `/groupphoto` | (Owner, in a group where the bot is an admin with *Change group info*.) The group's agent draws a funny picture from the recent chat (see [Group photo and description](#group-photo-and-description)). If you reply to a photo, that photo is used instead, center-cropped. When the bot isn't an admin yet, it says so in the group. If the photo can't be set, it tells the owner why in private. |
| `/groupdesc` | (Same conditions.) The group's agent writes a new group description from the recent chat. |
| `/refreshgroup` | (Same conditions.) Both: a new group photo *and* description. |
| `/newavatar` | Generates a new random avatar and sets it as the profile picture. Only exists for platforms with a generator (`server/agents/<id>/avatar.py`) and without their own image. |

**Commands in a group.** `/cmd@<bot>` always reaches the bot, and `/cmd@<another bot>` never does. A plain `/cmd` (what Telegram sends when the group has only one bot) reaches it when:
- it's a reply to the bot's message (a reply to another bot's message is for that bot),
- it's an owner command (`/new`, `/stop`, `/status`, `/settings`, `/mode`, `/groupphoto`, `/groupdesc`, `/refreshgroup`, `/newavatar`) from the owner or a co-owner, or
- it's `/help`, or an owner command from someone else, and the bot hasn't seen another bot in the group (a message from one, a reply to one, one joining, or a `/cmd@<another bot>`). With other bots around, use `/help@<bot>`; Telegram's command menu adds the `@` for you there.

When someone else's owner command reaches the bot, it answers `🔒 Only my owner can use /<cmd>.` (that counts toward their `RELAY_MEMBER_RATE`).

## Group photo and description

For `groupphoto`, `groupdesc` and `groupupdate`, the group's agent gets a task built from the event's `context`, with the briefs in [server/connector/templates/group_photo.md](../../server/connector/templates/group_photo.md) and [server/connector/templates/group_desc.md](../../server/connector/templates/group_desc.md):

- **Photo:** a funny, square 512×512 PNG from the recent chat, readable as a small circle. `set_group_photo` sets it (PNG or JPEG; SVG isn't accepted).
- **Description:** at most 255 characters, with a playful touch from the recent chat. `set_group_description` sets it.
