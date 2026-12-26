# Antigravity platform (Google's agent)

## Architecture

Switchboard Cloud holds the bot and receives its messages. One Antigravity **chat**, the one the person set Switchboard up in, listens for them and answers. A cloud chat (Antigravity calls it a remote conversation) answers with every app and tab closed. A chat on the person's computer answers while the computer is on and awake, with Antigravity open. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

It works like [Grok Build](../grokbuild/ARCHITECTURE.md), and shares its code: the same `listen` and `messages`, and the same bell. Two things differ.

```mermaid
sequenceDiagram
    participant P as The person
    participant C as The chat
    participant H as Its light helper
    participant S as Switchboard Cloud
    C->>S: sb login (registers, makes a link)
    C->>P: [Sign in to Switchboard]
    P->>S: signs in, picks the bot in Telegram
    S-->>C: sb login wait: SIGNED_IN
    C->>S: sb listen
    C->>H: starts it with the waiting command. The chat's turn ends
    loop until a message
        H->>S: the command, in the background: the bell
        S-->>H: AGAIN after about 9 minutes: its end wakes the helper, which starts it again
    end
    S-->>H: WAKE
    H->>C: WAKE: wakes the chat
    C->>S: sb messages, sb send. Then a new helper
```

- **A script instead of a connector.** A cloud chat can only use connectors from Antigravity's marketplace. A chat on the computer can add one, but its sign-in ends with a code the person must copy, and a new chat is needed. So the setup page (`/setup-antigravity.md`) has the chat save [sb.py](sb.py), which signs in and calls the connector's tools at `/mcp`. A chat that does have the connector uses it the same way.
- **The sign-in.** The script has no address to come back to, so the browser returns to `/antigravity/signed-in`, and the script fetches the code by its `state` (`OAuth.hold_code`, `held_code`: once, within two minutes). The code is worth nothing without the script's PKCE verifier, which never leaves the chat's computer. The tokens are in `~/.switchboard-cloud/<host>/login.json`, readable only by that user.
- **On the person's computer**, the setup asks first, and the script refuses `listen` until the person said yes (`ON_COMPUTER`).
- **In the cloud, a light helper waits.** A command there is stopped after 10 minutes, so ours keeps one request open for about nine, ends by itself (`WAIT_S`), and is started again. Each start is a model call. A small helper (a subagent) on Antigravity's lightest model, `flash_lite`, makes those calls, and wakes the chat only for a message. The person's own model choice stays as it is. After 12 quiet hours the bell wakes the chat anyway, for a new helper with an empty context (`RENEW_S`).
- **Two copies of the command are harmless.** The bell tells the older one `replaced`: it ends half a minute later with REPLACED, and nobody starts it again. In a test on 2026-12-24, 1 of 10 helpers started its command again while the first still ran, and every copy then restarted itself. The bell used to say `stop` there, which would have ended the listening.
- **On the person's computer, one command waits** for as long as it takes, with no helper and no model calls.

## What the person sees

The exact experience, for each place an Antigravity chat can run and be opened. **This section is the source of truth for anything we write about Antigravity** (website, listings, posts, support answers): change it together with the texts it quotes. Text in quotes is what the screen says. `@your_bot` stands for the bot. Antigravity's own screens are as seen on 2026-12-24, and [what was tested](#what-was-tested) says which parts nobody has tried yet.

| Where the chat runs | Opened in | When the bot answers | Does Antigravity ask for permission? |
|---|---|---|---|
| **Remote** ("Runs in a cloud environment") | Browser (antigravity.google.com) or desktop app: the same chat | All the time, with the app and the browser closed | No |
| **This Computer** ("Runs on this machine") | Desktop app only | While the computer is on and awake, with Antigravity open | Yes, also before each answer, until the person picks "Yes, and always allow" |

The person picks the place above the message box of a new chat in the desktop app: **This Computer**, **Remote** or **SSH Host**. It showed This Computer selected, so someone who doesn't look gets a chat on their computer. A chat started in the browser is always a remote one.

Every setup starts the same way. In a new chat, the person sends:

```
Set up https://mcp.useswitchboard.chat/setup.md
```

All of it happens in that one chat. There's no connector to add, and nothing to copy from one place to another. They stay on whatever model the chat has.

When a turn of the chat ends, Antigravity folds everything it did into a line such as "Worked for 57s", and only the last thing it wrote stays visible. So each step below is the last line of a turn. After a turn with nothing to say, the chat shows a single dot.

### Remote chat, in the browser

1. After about a minute, the chat shows one link: "Sign in to Switchboard".
2. They click it, and [connect their bot](#connecting-the-bot).
3. The chat goes on by itself: they don't have to say "done". It writes: "@your_bot is ready, and this chat answers it from now on. Use a new chat for anything else."
4. The bot says "🟢 I'm ready. Antigravity is listening: say hi!" That comes about 30 to 50 seconds after they picked or created the bot.

If nobody uses the link for about 25 minutes, the chat writes: "The sign-in link expired. Send me any message for a new one." It then gives a new link (22 seconds in the test).

### Remote chat, in the desktop app

It's the same chat, with the same steps and the same texts, once the person chose **Remote** above the message box. The sign-in link opens in their browser. A chat started in one shows in the other.

### Chat on the person's computer (This Computer), in the desktop app

1. The chat first asks: "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Antigravity open. Should I set it up here anyway? If so, when Antigravity asks to allow a Switchboard command, choose the "Yes, and always allow" that ends with "in this conversation": otherwise it asks again before every answer. To have your bot answer all the time, start a new chat with Remote instead of This Computer, and paste the setup link there."
2. Any kind of yes ("yes", "go", "sure") goes on. On a no, it sets up nothing, and says so in its own words.
3. The same "Sign in to Switchboard" link shows, and they [connect their bot](#connecting-the-bot) in their browser. If this computer is signed in already, there's no link. The chat then uses one of their bots that nothing answers yet, or writes "Create your bot, then come back here." with a link, and goes on by itself once the bot is there.
4. **Antigravity may ask before a Switchboard command**, in a card with a title in its own words (such as "Allow send Telegram reply?"), a reason, the command, and four choices, then **Skip** and **Submit**:
   - "Yes, allow this time"
   - "Yes, and always allow '…/sb' in this conversation"
   - "Yes, and always allow '…/sb'"
   - "No (tell the agent what to do instead)"

   The sidebar moves the chat to "Needs Input" meanwhile. With "Yes, allow this time", the card came back before every answer. After "Yes, and always allow" for this conversation, the next message was answered with no card and nobody at the computer. In the setup it came at some steps, and at more of them in a second chat on the same computer.
5. The chat writes: "@your_bot is ready, and this chat answers it from now on, while your computer is on and awake, with Antigravity open. Use a new chat for anything else." The bot says that it's ready, as above.

A setup here takes a few minutes. Antigravity checks each step before it runs it (its Auto mode), 10 to 20 seconds each time.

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

| | Remote chat | Chat on the computer |
|---|---|---|
| An answer takes | 22 to 32 seconds, also after an hour of quiet | The chat reads the message 18 to 29 seconds after it was sent. Then it waits for **Submit**, unless the person chose "always allow": then the answer took 15 seconds |
| In Antigravity | "Started Switchboard Message Waiter", a helper under Subagents | "1 task running" |
| Closing the window, or the browser | The bot keeps answering | The chat keeps reading messages. A permission card waits for the window to be opened |
| Quitting the app | The bot keeps answering | The app quits without a warning, and the bot stops. **Opening the app again starts it by itself**: it read a message that waited about 45 seconds later |
| The computer sleeps or is off | The bot keeps answering | The bot stops answering |
| **Stop** pressed in the chat | "User cancelled agent execution." The bot stops | The same |
| To restart it | Open the chat, and send "continue". It answers the messages that waited (35 seconds) | The same |

Other work goes in another chat. What the person types while a command of ours waits is queued ("Queued Messages", "Waiting on 1 background task"), until the command ends or they click **Send Now**. Seen while the sign-in waited, in a Remote chat.

**What the owner is told when it stops**, in Telegram or WhatsApp:

- **Remote**, once, about 6 minutes after a message that nobody answered: "⚠️ Antigravity stopped listening, so messages to this bot aren't answered right now. To restart it, open the Antigravity chat that runs it and send: continue". Then: "✅ Antigravity is back and listening again."
- **On the computer**, only when messages wait or a permission card was left open (after about 6 minutes), once until the chat reads the messages, and at most once in 6 hours: "⚠️ Messages to this bot are waiting, and Antigravity isn't answering. It runs on your computer, and answers while the computer is on and awake, with Antigravity open. If it still doesn't answer then, open its chat in Antigravity: if it asks to allow a Switchboard command, choose the "Yes, and always allow" that ends with "in this conversation", or send: continue". A computer that sleeps with no messages waiting sends nothing, and nothing says that it's back.

**`/status`** answers "One Antigravity chat answers every chat with this bot." (or "One Antigravity chat on your computer answers every chat with this bot, while the computer is on and awake, with Antigravity open."), and "If it doesn't answer, open it and send: continue". There's no link to the chat: the chat doesn't know its own address.

**One chat runs one bot.** Another chat with the setup link gets another bot. To move a bot, the person picks it at the new chat's sign-in, or asks for it there. The old chat then says that it no longer runs the bot, and stops. A message sent during the move gets "⏳ Reconnecting Antigravity to me. Finish the setup in Antigravity (if it's waiting, say: done). I'll answer this as soon as it's set up.", and the new chat answers it.

**In a group**, the bot says "👋 Hi! Ann added me. Mention me or reply to my messages to talk to me." (with the name of whoever added it), and answers when it's mentioned or replied to. Asked there about a private chat, it answered: "I keep every chat private and can't share anything from other chats in a group — ask me in our DM instead."

**Disconnecting**: in the manager bot, `/mybots`, then the bot, then **🔌 Disconnect Antigravity**. On WhatsApp, the person deletes the agent in WhatsApp.

**What it can't do**: send files, or set a group's photo. Everything else is as in [Telegram](../../../docs/messaging-apps/telegram.md) and [WhatsApp](../../../docs/messaging-apps/whatsapp.md).

### What was tested

Live, on a test server, on 2026-12-24, with Telegram, on a Google AI Pro account and the default model:

| Where | Tested | Not tested |
|---|---|---|
| Remote, browser | A new bot, from the link to the second message. An hour of quiet with everything closed. A server restart. Stop, the alert, and "continue". A group, and its privacy. `/stop` during a long answer, `/status`, and `/new` | |
| Remote, desktop app | Started in the app, inside a project, with a bot the person already had. Its first message | Creating a new bot |
| Computer, desktop app | On a Mac: yes and no to the question, a bot they already had, and a new one with the computer signed in already. A server restart, the window closed, the app quit and opened again, a card left open, and the alert. "Yes, and always allow" in this conversation: the next message was answered in 15 seconds, untouched. After the Mac had slept and woken, a message was answered in 16 seconds. Two chats with a bot each | Windows and Linux. A message sent during a move (a test covers it) |

Not tested with Antigravity: WhatsApp (its texts here come from the code), the free plan, and **SSH Host**.

## How a chat can be woken (tested in a cloud chat, 2026-12-23, everything closed)

| Way | Result |
|---|---|
| MCP events, webhooks | none for a cloud chat: no custom connector, no address on its computer, no API that writes to a chat |
| Its automations | they start a new chat each time |
| Its timers (`schedule`) | only in chats on the computer |
| A background command | **its end wakes the chat.** One that runs 10 minutes is stopped (exit code -1) |
| The same with a longer `NotificationTimeoutSeconds` | still stopped at 10 minutes |
| A daemon command (`IsDaemon`) | not stopped, but its end doesn't wake the chat. The notice after about 90 seconds only says that it started |
| A long daemon | the computer freezes about 11 minutes after the turn ended, until the next message, also while it keeps making requests |
| 9-minute commands, one after another | 4 of 4 woke the chat, 7 to 9 seconds between them |
| A command in a helper, while the chat waits on an open question | still stopped at 10 minutes |
| Hooks (`Stop`), Dynamic Workflows | don't run in cloud chats |
| A file read that blocks (a named pipe), a slow web read | refused, and not made from the chat's computer |
| Several commands queued in one response (`waitForPreviousTools`) | each one goes to the background after 10 seconds, so they overlap |
| One long command in a chat on the computer | **ran 46 minutes, and its end woke the chat** (2026-12-24, the app's window open). It needs `BypassSandbox`: the app's sandbox has no network |

## What waiting costs (Google AI Pro, the default model, 2026-12-24)

| Who starts the command again | 80 quick starts, of the 5-hour limit |
|---|---|
| The chat | about 12% |
| A helper on the chat's model | 7% |
| A helper on `flash_lite` | 1% or less |

The chat doing it itself for 10.6 real hours used about 3% of the weekly limit, so about half of it in a quiet week. With the helper and a real bot, 65 quiet minutes didn't change either number on the usage page (it shows whole percents). Nor did about four quiet hours with the final version, one bot in the cloud and one on a Mac (2026-12-24): 77% of the weekly limit was left at the start, and 79% an hour later and at the end. The limits refill as time passes, so this shows only that waiting costs too little to see there, not how much. On the computer waiting makes no model calls at all.

**A daily limit on cloud machine time.** Apart from the models' limits, an account has a daily allowance of time for its cloud chats' machines, and a waiting command keeps the machine on. **One bot alone, with one message all day, used it up in 16.5 hours** (Google AI Pro, from 08:05 on 2026-12-25 to 00:36 UTC, no other cloud chat running). The helper's command ended with "The environment was stopped because today's allowance of remote agent environment time is used up. It resets at midnight Pacific Time.", and the chat with "Agent terminated due to error". The owner was told 22 minutes later that it stopped listening.

- **The chat doesn't go on by itself after the reset.** Five minutes after it the chat still showed the error. "continue" started it again, and it answered in 22 seconds.
- **Other cloud chats seem to use the same allowance.** On 2026-12-24 it ran out after about 6 hours of one bot and many test chats.
- Google's docs and the usage page don't give the allowance. Other plans weren't tested. A chat on the computer isn't affected.

In those 16.5 hours the weekly model limit stayed at 99% left, so waiting costs less than about 1% of it a day.
