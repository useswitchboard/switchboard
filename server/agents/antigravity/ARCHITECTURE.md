# Antigravity platform (Google's agent)

## Architecture

Switchboard Cloud holds the bot and receives its messages. One Antigravity **chat**, the one the person set Switchboard up in, listens for them and answers. The chat runs on the person's computer, and answers while the computer is on and awake, with Antigravity open. A cloud chat (Antigravity calls it a remote conversation) [can't run a bot](#why-not-in-a-cloud-chat). How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

It works like [Grok Build](../grokbuild/ARCHITECTURE.md), and shares its code: the same `listen` and `messages`, and the same bell. Two things differ.

```mermaid
sequenceDiagram
    participant P as The person
    participant C as The chat
    participant S as Switchboard Cloud
    C->>S: sb login (registers, makes a link)
    C->>P: [Sign in to Switchboard]
    P->>S: signs in, picks the bot in Telegram
    S-->>C: sb login wait: SIGNED_IN
    C->>S: sb listen
    C->>S: starts the waiting command, in the background: the bell. The chat's turn ends
    S-->>C: WAKE: the command ends, and that wakes the chat
    C->>S: sb messages, sb send. Then the command again
```

- **A script instead of a connector.** A chat on the computer can add a connector, but its sign-in ends with a code the person must copy, and a new chat is needed. So the setup page (`/setup-antigravity.md`) has the chat save [sb.py](sb.py), which signs in and calls the connector's tools at `/mcp`. A chat that does have the connector uses it the same way.
- **The sign-in.** The script has no address to come back to, so the browser returns to `/antigravity/signed-in`, and the script fetches the code by its `state` (`OAuth.hold_code`, `held_code`: once, within two minutes). The code is worth nothing without the script's PKCE verifier, which never leaves the chat's computer. The tokens are in `~/.switchboard-cloud/<host>/login.json`, readable only by that user.
- **The person chooses it knowingly.** The setup asks first, and `listen` is refused until they said yes (`ON_COMPUTER`). In a cloud chat the setup stops there, and the script does nothing (`CLOUD_CHAT`).
- **Two copies of the command are harmless.** The bell tells the older one `replaced`: it ends half a minute later with REPLACED, and nobody starts it again. A model sometimes starts its command again while the first still runs (1 of 10 did, in a test on 2026-12-24).
- **One command waits** for as long as it takes, with no model calls.

## What the person sees

The exact experience. **This section is the source of truth for anything we write about Antigravity** (website, listings, posts, support answers): change it together with the texts it quotes. Text in quotes is what the screen says. `@your_bot` stands for the bot. Antigravity's own screens are as seen on 2026-12-24, and [what was tested](#what-was-tested) says which parts nobody has tried yet.

| Where the chat runs | Opened in | Can it run a bot? |
|---|---|---|
| **This Computer** ("Runs on this machine") | Desktop app only | Yes, while the computer is on and awake, with Antigravity open. Antigravity asks for permission, also before each answer, until the person picks "Yes, and always allow" |
| **Remote** ("Runs in a cloud environment") | Browser (antigravity.google.com) or desktop app: the same chat | No |

The person picks the place above the message box of a new chat in the desktop app: **This Computer**, **Remote** or **SSH Host**. It showed This Computer selected. A chat started in the browser is always a remote one.

In a new chat in the desktop app, with **This Computer** selected, the person sends:

```
Set up https://mcp.useswitchboard.chat/setup.md
```

All of it happens in that one chat. There's no connector to add, and nothing to copy from one place to another. They stay on whatever model the chat has.

When a turn of the chat ends, Antigravity folds everything it did into a line such as "Worked for 57s", and only the last thing it wrote stays visible. So each step below is the last line of a turn. After a turn with nothing to say, the chat shows a single dot.

### The setup

1. The chat first asks: "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Antigravity open. Should I set it up? If so, when Antigravity asks to allow a Switchboard command, choose the "Yes, and always allow" that ends with "in this conversation": otherwise it asks again before every answer."
2. Any kind of yes ("yes", "go", "sure") goes on. On a no, it sets up nothing, and says so in its own words.
3. The chat shows one link, "Sign in to Switchboard". They click it, and [connect their bot](#connecting-the-bot) in their browser. The chat goes on by itself: they don't have to say "done". If this computer is signed in already, there's no link. The chat then uses one of their bots that nothing answers yet, or writes "Create your bot, then come back here." with a link, and goes on by itself once the bot is there.
4. **Antigravity may ask before a Switchboard command**, in a card with a title in its own words (such as "Allow send Telegram reply?"), a reason, the command, and four choices, then **Skip** and **Submit**:
   - "Yes, allow this time"
   - "Yes, and always allow '…/sb' in this conversation"
   - "Yes, and always allow '…/sb'"
   - "No (tell the agent what to do instead)"

   The sidebar moves the chat to "Needs Input" meanwhile. With "Yes, allow this time", the card came back before every answer. After "Yes, and always allow" for this conversation, the next message was answered with no card and nobody at the computer. In the setup it came at some steps, and at more of them in a second chat on the same computer.
5. The chat writes: "@your_bot is ready, and this chat answers it from now on, while your computer is on and awake, with Antigravity open. Use a new chat for anything else." The bot says "🟢 I'm ready. Antigravity is listening: say hi!"

A setup here takes a few minutes. Antigravity checks each step before it runs it (its Auto mode), 10 to 20 seconds each time.

If nobody uses the sign-in link for about 25 minutes, the chat writes: "The sign-in link expired. Send me any message for a new one." It then gives a new link.

### In a cloud chat

The chat sets up nothing, and says only: "Your bot can't run in a Remote chat: Antigravity stops those after some hours each day. Open the Antigravity app on your computer, start a new chat with This Computer selected, and paste the setup link there."

### Connecting the bot

**The sign-in page** asks "Where do you want to chat?", with two cards: **Telegram** and **WhatsApp**. (On a server without WhatsApp it says "Log in with Telegram" and "Plug the cord into Telegram to connect Antigravity.") Once the bot is connected, the page says "You're connected" and "Go back to Antigravity to finish the setup." With a link that no longer works it says "This sign-in isn't plugged in" and "Ask your Antigravity chat for a new link."

**Telegram** opens Switchboard's manager bot. The person taps **Start**, and one of these comes:

| The person | The manager bot says | Buttons |
|---|---|---|
| has no bot it can offer | "Let's create a new Telegram bot for Antigravity. Tap the button, then Create, and Antigravity is connected to it." | **🤖 Create a new bot**, then **Create** in Telegram's own window |
| has a bot that's free, or already Antigravity's | "Connect Antigravity to your bot: tap it below. Or create a new bot for Antigravity." | **✅ Use @your_bot** (one for each), or **🤖 Create a new bot instead** |
| came from the chat's "Create your bot" link | "Antigravity asked for a Telegram bot. Which one should it run?" | **✅ Use @your_bot**, or **🤖 Create a new bot** |

- The first two add: "This sign-in is for the app at your Antigravity chat's computer. Do this only if you just started it from Antigravity yourself." The third says "For the Antigravity app at your Antigravity chat's computer. Only if you just asked for this yourself."
- Picking a bot they already have at sign-in is asked once more: "Connect @your_bot to the app at your Antigravity chat's computer? It gets full control of the bot.", with **✅ Connect @your_bot**.
- Then: "✅ Antigravity is connected to @your_bot. Go back to Antigravity to finish the setup. @your_bot will message you when it's ready."
- "Create your bot" opens a page of ours first: "Add a bot for Antigravity", then "Added" and "Go back to Antigravity: it takes it from here."
- In a new bot's chat, the person taps **Start**, and it says "⏳ Almost there: finish the setup in your Antigravity chat. I'll message you here when I'm ready." If they never open it, the manager bot tells them instead: "🟢 @your_bot is ready. Antigravity is listening: say hi!"
- A new bot is called Antigravity and has its picture. A name the person chose stays.

**WhatsApp** opens a guide on the sign-in page: **Add an agent** (in WhatsApp: Settings → Agents → Add agent), **Copy its API key**, **Paste it here** (only on that page, never in a chat), **Say hi to it**. The rest is in [WhatsApp](../../../docs/messaging-apps/whatsapp.md).

### While the bot runs

| | |
|---|---|
| An answer takes | The chat reads the message 18 to 29 seconds after it was sent. Then it waits for **Submit**, unless the person chose "always allow": then the answer took 15 seconds |
| In Antigravity | "1 task running" |
| Closing the window | The chat keeps reading messages. A permission card waits for the window to be opened |
| Quitting the app | The app quits without a warning, and the bot stops. **Opening the app again starts it by itself**: it read a message that waited about 45 seconds later |
| The computer sleeps or is off | The bot stops answering. After the Mac woke, it answered in 16 seconds |
| **Stop** pressed in the chat | "User cancelled agent execution." The bot stops |
| To restart it | Open the chat, and send "continue". It answers the messages that waited |

Other work goes in another chat. What the person types while a command of ours waits is queued ("Queued Messages", "Waiting on 1 background task"), until the command ends or they click **Send Now**. Seen in a cloud chat, while the sign-in waited.

**What the owner is told when it stops**, in Telegram or WhatsApp: only when messages wait or a permission card was left open (after about 6 minutes), once until the chat reads the messages, and at most once in 6 hours: "⚠️ Messages to this bot are waiting, and Antigravity isn't answering. It runs on your computer, and answers while the computer is on and awake, with Antigravity open. If it still doesn't answer then, open its chat in Antigravity: if it asks to allow a Switchboard command, choose the "Yes, and always allow" that ends with "in this conversation", or send: continue". A computer that sleeps with no messages waiting sends nothing, and nothing says that it's back.

**`/status`** answers "One Antigravity chat on your computer answers every chat with this bot, while the computer is on and awake, with Antigravity open.", and "If it doesn't answer, open it and send: continue". There's no link to the chat: the chat doesn't know its own address.

**One chat runs one bot.** Another chat with the setup link gets another bot. To move a bot, the person picks it at the new chat's sign-in, or asks for it there. The old chat then says that it no longer runs the bot, and stops. A message sent during the move gets "⏳ Reconnecting Antigravity to me. Finish the setup in Antigravity (if it's waiting, say: done). I'll answer this as soon as it's set up.", and the new chat answers it.

**In a group**, the bot says "👋 Hi! Ann added me. Mention me or reply to my messages to talk to me." (with the name of whoever added it), and answers when it's mentioned or replied to. Asked there about a private chat, it answered: "I keep every chat private and can't share anything from other chats in a group — ask me in our DM instead."

**Disconnecting**: in the manager bot, `/mybots`, then the bot, then **🔌 Disconnect Antigravity**. On WhatsApp, the person deletes the agent in WhatsApp.

**What it can't do**: send files, or set a group's photo. Everything else is as in [Telegram](../../../docs/messaging-apps/telegram.md) and [WhatsApp](../../../docs/messaging-apps/whatsapp.md).

### What was tested

Live, on a test server, with Telegram, on 2026-12-24 and again with the version for the computer only on 2026-12-26, on a Google AI Pro account and the default model:

| Tested on a Mac | Not tested |
|---|---|
| Yes and no to the question, a bot they already had, and a new one with the computer signed in already. A server restart, the window closed, the app quit and opened again, a card left open, and the alert. "Yes, and always allow" in this conversation: the next message was answered in 15 seconds, untouched. After the Mac had slept and woken, a message was answered in 16 seconds. Two chats with a bot each. On 2026-12-26: the whole setup from the link, with a new sign-in and a bot moved from another chat (the old chat said that it no longer runs it), messages answered within a minute, `/status`, `/stop` during a long task, `/new`, and a group (no answer without a mention, and nothing from the private chat told there) | Windows and Linux. Creating a new bot at the sign-in on a computer. An unused sign-in link, and Stop followed by "continue" (both passed in a cloud chat, with the same script). A message sent during a move (a test covers it) |

A cloud chat opened in the browser said only that the bot can't run there, with no sign-in link (2026-12-26).

Not tested with Antigravity: WhatsApp (its texts here come from the code), the free plan, and **SSH Host**.

## Why not in a cloud chat

A cloud chat ran the bot well, with everything closed, until its account's daily allowance of machine time ran out. We found no way for one to wait without using it up. If Antigravity gets a way to wake a chat from outside, this is worth another look. The code of the cloud version is in the history of [#138](https://github.com/useswitchboard/switchboard/pull/138).

**The daily limit.** An account has a daily allowance of time for its cloud chats' machines, and a waiting command keeps the machine on. **One bot alone, with one message all day, used it up in 16.5 hours** (Google AI Pro, from 08:05 on 2026-12-25 to 00:36 UTC, no other cloud chat running): "The environment was stopped because today's allowance of remote agent environment time is used up. It resets at midnight Pacific Time." The chat ended with "Agent terminated due to error".

- **The chat doesn't go on by itself after the reset.** "continue" started it again.
- Other cloud chats seem to use the same allowance: on 2026-12-24 it ran out after about 6 hours of one bot and many test chats.
- Google's docs and the usage page don't give the allowance. Other plans weren't tested. A chat on the computer isn't affected.

**What can wake a chat** (tested 2026-12-23 to 2026-12-26, in cloud chats unless it says otherwise):

| Way | Result |
|---|---|
| MCP events, webhooks | none for a cloud chat: no custom connector, no address on its computer, no API that writes to a chat |
| Its automations | **no** (2026-12-26). Three runs, one of them scheduled, each opened a new chat. Hourly is the most often the form offers, and the scheduled run came about 4 minutes late. A cloud chat has no tool to make one |
| A message from another chat (`send_message`), also from an automation's run | "recipient … not found" |
| A shared computer | two chats in one project each had their own |
| Its timers (`schedule`) | only in chats on the computer |
| A background command | **its end wakes the chat.** One that runs 10 minutes is stopped (exit code -1) |
| The same with a longer `NotificationTimeoutSeconds` | still stopped at 10 minutes |
| A daemon command (`IsDaemon`) | not stopped, but its end doesn't wake the chat. The notice after about 90 seconds only says that it started |
| A long daemon | the computer freezes about 11 minutes after the turn ended, until the next message, also while it keeps making requests |
| 9-minute commands, one after another | 4 of 4 woke the chat, 7 to 9 seconds between them |
| A command in a helper, while the chat waits on an open question | still stopped at 10 minutes |
| Hooks (`Stop`), Dynamic Workflows | don't run in cloud chats |
| A file read that blocks (a named pipe) | refused |
| A slow web read | its web reader refused every page we tried, public ones too |
| A tool call that waits outside the computer | the computer stays on: 18 minutes with an open question, a clock on it never paused. A connector's own long call wasn't tested: a cloud chat takes only connectors from the marketplace |
| Several commands queued in one response (`waitForPreviousTools`) | each one goes to the background after 10 seconds, so they overlap |
| One long command in a chat on the computer | **ran 46 minutes, and its end woke the chat** (2026-12-24, the app's window open). It needs `BypassSandbox`: the app's sandbox has no network |

On the computer, waiting makes no model calls. An answer uses the plan of the person, as any message in Antigravity does.
