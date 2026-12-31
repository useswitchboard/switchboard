# Grok Build platform (formerly Cursor)

## Architecture

Switchboard holds the bot and receives its messages. One Grok Build **chat**, the one the person set Switchboard up in, listens for them and answers through a **Switchboard MCP server**. A cloud chat answers with the app and the browser closed. A chat on the person's computer answers while the computer is on and awake, with Grok Build open. No repo, no bot token, nothing to paste. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

```mermaid
sequenceDiagram
    actor P as Person
    participant S as Switchboard
    participant C as The chat's computer
    participant G as The chat
    G->>S: listen
    S-->>G: the waiting command, and how to answer
    G->>C: runs the command, and waits for it (AwaitShell)
    C->>S: GET /grok-build/bell/<bell> (one request, held up to 90 minutes, then asked again)
    loop until a message comes
        S-->>C: a few dots every 30 s, so nothing on the way closes it
    end
    P->>S: a message to the bot
    S-->>C: wake
    C-->>G: the command ends: WAKE
    G->>S: messages
    S-->>G: the ANSWER block
    G->>S: send
    S-->>P: the answer
    G->>C: runs the command again
```

- **The bell** (`GrokBuild.ring`) says only `wake`, `wait` or `stop`: no text, no credentials. Its id is random. The messages come through the signed-in connector (`messages`).
- **One request waits for 90 minutes** (`HOLD`; Render ends a response after 100), so a quiet bot makes about 16 requests a day. It sends 64 dots every 30 s: proxies close a silent connection after a minute or more, and curl gives up a dead one after 90 s without dots. A single dot isn't enough, since curl counts whole bytes a second. When the server restarts, the command asks again within seconds. On Render's free plan it's 14 minutes (`CLOUD_GROKBUILD_HOLD_S`, 840), about 100 requests a day: that plan stops a server that gets no new request for 15 minutes, even with one open (seen 2026-12-24).
- **Waiting costs about 27 model calls a day.** The chat sleeps in one `AwaitShell` call while the command loops, and nothing is called meanwhile. But in the cloud Grok Build ends that wait after about 54 minutes, though we ask for 119, and the chat makes one model call to wait again. Each one reads the whole chat again, mostly uncached, so a longer chat costs more.
- **What a quiet bot uses** (measured 2026-12-24, Premium plan, model on Auto, a chat of about 70,000 tokens): one call of 70,763 tokens in 64 silent minutes. That makes about 1.9M tokens a day and 56M a month, roughly 10% of the plan's weekly usage. The 10% is an estimate, between 3% and 17%: the page shows whole percents only, and Grok Build doesn't say how much less a cached token counts. The page lists no charge for the computer's running time, and neither do [the docs](https://docs.grok.com/build/agents-window/cloud-agent). The percent didn't move in that hour, which rules out only a large one. In the next two silent hours there was again one call about every 54 minutes, with more of it cached, so the 10% may be a bit high.
- **The computer stays awake while the chat waits.** After 12, 32, 64 and 127 silent minutes its clock (`/proc/uptime`) had grown by the time that had really passed, and the chat took the message 2 to 12 s after the server got it (2026-12-24). The 127 minutes include a restart of the test server and the end of a 90-minute request: the chat asked again by itself both times.
- **No daily limit on the computer's running time showed up** (tested 2026-12-24 to 26, Premium plan). One bot waited silently for 24 hours and 17 minutes, past midnight UTC and midnight Pacific. Its computer's clock grew by exactly that time, to 30.3 hours in all, nothing stopped, and it answered the next message within 15 s. Two other cloud chats ran in the account that day. The bot made 29 model calls while it waited, of about 110,000 tokens each, half of them mostly uncached. Grok Build's part of the weekly usage went from 1% to 3%, those two chats included, so 10% a week still fits. Not tested: a limit per week or month, several bots waiting at once, and more than 30 hours on one computer. The docs name a maximum only for [Mac computers](https://docs.grok.com/build/agents-window/cloud-agent/macos): 7 days.
- **The timer.** A cloud chat sets one for itself with Grok Build's `subscribe_timer`. It starts the chat again if its turn ends, and the chat calls `listen` again. Grok Build removes such a timer after 7 days, and its tool has no setting for that. So after 5 days the server wakes the chat, and `messages` tells it to set a new one (`RENEW_TIMER`): one more wake in 5 days. While the chat listens, the timer's messages, and anything the person types there, are held until the turn ends: the chat is the bot's. The held timer messages then arrive in batches: after a day, 96 of them in two batches, one short turn each (seen 2026-12-26).
- **Cloud, or the person's computer.** A cloud chat (Premium plan or above) is the better place, since a chat on the computer stops when the computer does. So the setup asks first: here, knowing that, or in a cloud chat. `listen` refuses a chat that isn't in the cloud until its person said yes (`ON_COMPUTER`).
- **On the computer**, the app asks the person before each command that leaves its sandbox, with Run and no "always". So the chat runs one command that doesn't end (`lasting_command`), approved once: it prints `WAKE <number>` for each batch, and `messages` gives the number to wait for next (`AwaitShell`'s `pattern`). For the connector's tools the app offers Always Run, and the person is told to choose it. Closing Grok Build's window on a Mac changes nothing. Quitting the app kills the command, after a warning: the person then opens the chat and sends "continue". The chat's id is `$CURSOR_CONVERSATION_ID`. It has no `subscribe_timer`.
- **Which bot a chat runs.** `listen` finds it, as `router_setup` does for Claude and ChatGPT, with the same code (`bots.choose`, `Picker`). When there's nothing to choose (one bot, and nothing answers it), the chat listens on it. When there is (several bots, or something else answers the bot right now), the manager bot sends the person a menu in Telegram, `listen` waits for the tap (`CHOOSE`, `WAITING`, `EXPIRED`), and the chat runs the bot they picked. Only the person moves a bot: `take_over` from a chat brings the menu and moves nothing. A sign-in with no Telegram account (WhatsApp only, none linked) and a server of your own have no menu: the chat asks, and `take_over` counts.
- **A chat that names a bot hears `LIVE_ELSEWHERE`, not a menu,** if something else answers that bot. A cloud chat's timer calls `listen` with its bot's name, also after the bot moved to another chat. It must stop then, and not send the person a menu every 10 minutes. A chat that is being set up calls `listen` again without the name, or with `take_over` if the person asked to move that bot, and that brings the menu.
- **One chat at a time.** A chat that takes the bot over gets a new bell. The old chat's command prints STOP, and that chat ends. The same chat calling `listen` again keeps its bell.
- **If it stops**, the owner is told in Telegram or WhatsApp once, with a link to the chat (`Bot._watchdog_tick`). A computer sleeps every night, so for a chat there the owner is told only when messages wait for it, once until the chat reads them, and with a new message at most once in 6 hours (`_computer_tick`). When it's back, that message says so. A batch the command announced and the chat doesn't take, since it waits for the person's approval, counts as not listening too.

| | GrokBot | Grok Build |
|---|---|---|
| Connector address | `<server>/mcp` | `<server>/grok-build`, or GrokBot's |
| Who adds the connector | the Bot | the person (a chat on the computer opens a filled-in screen for them) |
| What answers | a new routine run per message | the chat that listens |
| When its bot is answered elsewhere | the Bot adds a new bot, and moves one only if the person asks | the person picks in Telegram: move it, use another, or create one |
| Name and picture | the Bot's own | "Grok Build" and its mark |

**Why its own address.** Both apps register the same OAuth callback (`www.cursor.com`), so the callback can't tell them apart. The address can: a sign-in for `<server>/grok-build` is Grok Build's, as Muse's `/muse` is.

**On GrokBot's connector.** A connector GrokBot added is in Grok Build's list too, already signed in, and calls from the two apps look the same (`User-Agent: Cursor/1.0.0`, seen 2026-12-23). So Grok Build says who it is: it passes `agent: "grok-build"` to `prompt` and `add_bot`, and only Grok Build calls `listen`. The menu there says "Grok Build" too, and offers GrokBot's bots on that connector: the person moves one, or creates a new one next to it. A bot becomes Grok Build's, name and picture included, when its chat calls `listen` (`Grok.answers_for`).

**On a server of your own** (`python3 -m server`, [the guide](../../../docs/self-hosting.md)) the connector is at `<address>/mcp/<key>`, like every other agent's there, and `/grok-build` answers 404: the server has one agent, so nothing needs telling apart. The bell stays at `<address>/grok-build/bell/<bell>`. A Cloud chat reaches both from outside, so it needs a public address. A chat on the same computer doesn't: `python3 -m server setup` prints the command that opens the filled-in screen there. No real Grok Build has tried either yet.

## What the person sees

The exact experience, for each place a Grok Build chat can run and be opened. **This section is the source of truth for anything we write about Grok Build** (website, listings, posts, support answers): change it together with the texts it quotes. Text in quotes is what the screen says. `@your_bot` stands for the bot. Grok Build's own screens are as seen on 2026-12-23 and 24, and [what was tested](#what-was-tested) says which parts nobody has tried yet.

| Where the chat runs | Opened in | Adds the MCP server | When the bot answers |
|---|---|---|---|
| **Cloud** (Premium plan or above) | Browser (cursor.com/agents) or desktop app: the same chat | On Grok Build's page, by typing a name and an address | All the time, with the app and the browser closed |
| **This Mac** (the person's computer) | Desktop app only | In a filled-in screen the chat opens: one click | While the computer is on and awake, with Grok Build open |

The person picks where the chat runs above the message box of a new chat. In the desktop app that menu is titled "Run on": **Cloud**, **This Mac** or **Remote Machine**. It showed Cloud selected.

Every setup starts the same way. In a new chat, the person sends:

```
Set up https://mcp.useswitchboard.chat/setup.md
```

All of it happens in that one chat, and nothing is copied from Grok Build into Switchboard. The chat writes in its own words between the steps. The lines quoted here are the ones Switchboard gives it, and it may add a short sentence of its own.

### Cloud chat, in the browser

**With no Switchboard MCP server in the account:**

1. The chat writes: "Open https://grok.com/dashboard/plugins?mcp=add, enter the name `Switchboard` and the URL `https://mcp.useswitchboard.chat/grok-build`, and click Add server. Then say done here."
2. The link opens the "Add MCP server" window on Grok Build's Plugins page. The person fills in two fields, **Name** and **URL**, leaves the rest as it is, and clicks **Add server**.
3. Back in the chat, they send "done".
4. A sign-in card shows in the chat, with **Skip** and **Sign In**. They click **Sign In**, and [connect their bot](#connecting-the-bot).
5. The chat goes on by itself, and writes: "@your_bot is ready, and this chat answers it from now on. What you write here waits while it listens, so use a new chat for anything else."
6. The bot says "🟢 I'm ready. Grok Build is listening: say hi!" ([more](#connecting-the-bot)).

**With Switchboard already there** (Grok Build's own, or the one Grok Bot added), there's nothing to add and no sign-in:

1. If the person has one bot there, and nothing answers it, the chat uses that bot, and goes straight to step 5 above.
2. Otherwise the manager bot sends them [a menu in Telegram](#picking-the-chats-bot), and the chat waits. Once they tapped, it goes on by itself with step 5: they don't have to say "done". If they take longer than about a minute, the chat writes: "[Choose this session's bot in Telegram](#picking-the-chats-bot): the Switchboard manager bot sent you a menu.", with the link that opens the menu again.

If the MCP server is there but isn't signed in, the chat shows the sign-in card, and the person [connects their bot](#connecting-the-bot). The chat then uses the bot they made or picked at the sign-in, also when they asked for "a new bot".

### Cloud chat, in the desktop app

It's the same chat, with the same steps and the same texts. A chat started in one shows in the other. Two things differ:

- **Sign In** opens the sign-in page in the person's browser, and then hands over to the app on their computer.
- The manager bot therefore says that the sign-in is "for the app at localhost (your computer)". In the browser it says "for the app at www.cursor.com".

### Chat on the person's computer (This Mac), in the desktop app

An MCP server added to the account doesn't reach this chat. It needs one on this computer, called Switchboard Local, once per computer.

1. The chat first asks: "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Grok Build open. Should I set it up here anyway? To have it answer all the time, start a new chat with Cloud selected (Premium plan or above), and paste the setup link there."
2. Any kind of yes ("yes", "go", "sure") goes on. On a no, it sets up nothing.
3. The app may ask before the chat opens the install screen: **Run**.
4. The "Install MCP server?" screen opens over the app, filled in: the name Switchboard Local, and Switchboard's address. The chat writes: "Click Install, then say done here." The person clicks **Install**, goes back to the chat, and sends "done".
5. A card shows above the message box: "Connect with Switchboard Local", with **Skip** and **Sign In**. They click **Sign In**, and [connect their bot](#connecting-the-bot) in their browser. The chat goes on by itself.
6. **The app asks before each Switchboard step**, in a card with **Skip**, **Always Run** and **Run**. The cards are named "Get the setup steps", "List your bots", "Listen for the bot's messages", "Get the bot's new messages" and "Send a message". **Always Run** stops the app from asking about that step again.
7. The chat writes: "@your_bot is ready, and this chat answers it from now on, while your computer is on and awake, with Grok Build open. What you write here waits while it listens, so use a new chat for anything else. If Grok Build asks before a Switchboard step, choose Always Run, or your bot waits for you."
8. The app asks once more, before the command that waits for messages. This card shows the command, with **Skip** and **Run**, and no **Always Run**. One **Run** lasts for as long as the chat listens.
9. The first message to the bot brings up the last two cards, "Get the bot's new messages" and "Send a message". After **Always Run** on both, the bot answers with nobody at the computer.

### Connecting the bot

**The sign-in page** asks "Where do you want to chat?", with two buttons: **Telegram** and **WhatsApp**. (On a server without WhatsApp it says "Log in with Telegram", with one button: **Open Telegram**.) Once the bot is connected, the page says "You're connected. Taking you back to Grok Build…".

**Telegram** opens Switchboard's manager bot. The person taps **Start**, and one of these comes:

| The person | The manager bot says | Buttons |
|---|---|---|
| has no bot it can offer | "Let's create a new Telegram bot for Grok Build. Tap the button, then Create, and Grok Build is connected to it." | **🤖 Create a new bot**, then **Create** in Telegram's own window |
| has a bot that's free, or already Grok Build's | "Connect Grok Build to your bot: tap it below. Or create a new bot for Grok Build." | **✅ Use @your_bot**, or **🤖 Create a new bot instead** |
| came from a chat's "Create your bot" link (a chat set up with the older steps, or a WhatsApp sign-in) | "Grok Build asked for a Telegram bot. Which one should it run?" | **✅ Use @your_bot**, or **🤖 Create a new bot** |

- Each of them also names the app that asks, and says to go on only if the person started it.
- Picking a bot they already have at sign-in is asked once more: "Connect @your_bot to the app at www.cursor.com? It gets full control of the bot.", with **✅ Connect @your_bot**.
- Then: "✅ Grok Build is connected to @your_bot." For a bot they already had, it adds: "Go back to Grok Build to finish the setup. @your_bot will message you when it's ready."
- When the chat starts listening, the bot itself says "🟢 I'm ready. Grok Build is listening: say hi!" If the person never opened the bot's chat, Telegram doesn't let it write first, so the manager bot says it: "🟢 @your_bot is ready. Grok Build is listening: say hi!", with **💬 Open @your_bot**.
- A new bot is called Grok Build and has its picture. A name the person chose stays.
- With an MCP server at GrokBot's address, the manager bot's sign-in messages say "Grok Bot", and a bot created there is called GrokBot. It becomes Grok Build, name and picture, when the chat starts listening.

**WhatsApp** opens a guide on the sign-in page: **Add an agent** (in WhatsApp: Settings → Agents → Add agent), **Copy its API key**, **Paste it here** (only on that page, never in a chat), **Say hi to it**. The rest is in [WhatsApp](../../../docs/messaging-apps/whatsapp.md).

### Picking the chat's bot

When a chat sets up on a connector that's already signed in, and there's a choice to make, the manager bot sends this in Telegram. For example, when GrokBot answers the person's only bot:

> Grok Build needs a bot for this session:
> https://cursor.com/agents/bc-…
>
> Which bot should it run?
>
> Moving @your_bot here makes the session that runs it now stop answering it.
>
> For the Grok Build app at www.cursor.com. Only if you just set it up yourself.

| Button | Shown for | After the tap |
|---|---|---|
| **↪️ Move @your_bot here** | each bot that something answers right now | "✅ @your_bot now runs in that Grok Build session. Its other session stops answering it." |
| **✅ Use @your_bot** | each bot that nothing answers | "✅ @your_bot now runs in that Grok Build session." |
| **🤖 Create a new bot** | always | Telegram's own window opens, with the name Grok Build filled in. Then: "✅ @your_new_bot now runs in that Grok Build session." |

- For a chat on the computer, the second line says "a Grok Build chat on your computer", since it has no link.
- The line about moving shows only when there's a bot to move.
- The menu is the same on Grok Build's MCP server and on GrokBot's, and says "Grok Build" on both. On Grok Build's own, it offers no bot that another agent answers.
- What answered a moved bot goes on until the new chat listens, which is right after the tap. Then it stops: GrokBot's routine isn't woken any more, and an older chat says that it no longer runs the bot.
- A menu waits for 10 minutes. A tap after that says "This request has expired. Ask your agent again."

**Without a Telegram account** (a WhatsApp sign-in with none linked) there's no menu, and the chat asks in its own words: move the bot here, or add a new one. For a new one it writes "[Create your bot](#connecting-the-bot), then come back here.", with the link.

### While the bot runs

| | Cloud chat | Chat on the computer |
|---|---|---|
| An answer takes | 4 to 8 seconds (11 after an hour of quiet) | 4 to 6 seconds, once **Always Run** is chosen |
| In Grok Build | The chat shows as working all the time, with "Waiting up to … for shell" and "Triggers 1" (its restart timer) | The same, with "Terminal 1" |
| Closing the window, or the browser | The bot keeps answering | On a Mac, the bot keeps answering |
| Quitting the app | The bot keeps answering | The app warns "Background terminal is still running. Stopping now will kill the background terminal.", with **Cancel** and **Quit Anyway**. Quitting stops the bot, and opening the app again doesn't start it |
| The computer sleeps or is off | The bot keeps answering | The bot stops answering |
| If the chat stopped | It starts again by itself within about 10 minutes. To restart it at once, the person opens it and sends "continue" | The person opens the chat and sends "continue". They may have to click **Run** once more. It answers the messages that waited |

What the person writes in the chat itself waits while it listens. For other work they use another chat.

**What the owner is told when it stops**, in Telegram or WhatsApp:

- **Cloud**, once: "⚠️ Grok Build stopped listening, so messages to this bot aren't answered right now. To restart it, open (the chat's link) and send: continue". Then that message turns into "🟢 I was disconnected, and now I'm connected again. All good." ([one message](../../ARCHITECTURE.md#one-message-per-outage) per outage)
- **On the computer**, only when messages wait, once until the chat reads them, and with a new message at most once in 6 hours: "⚠️ Messages to this bot are waiting, and Grok Build isn't answering. It runs on your computer, and answers while the computer is on and awake, with Grok Build open. If it still doesn't answer then, open its chat in Grok Build: choose Always Run if it asks to run a step, or send: continue". A computer that sleeps with no messages waiting sends nothing. Once it's back, the message says so, as above.

**`/status`** answers:

- **Cloud**: "One Grok Build chat answers every chat with this bot: open it" (a link), and "If it doesn't answer, open it and send: continue".
- **On the computer**: "One Grok Build chat on your computer answers every chat with this bot, while the computer is on and awake, with Grok Build open.", and "If it doesn't answer, open that chat in Grok Build and send: continue".

**One chat runs one bot.** When the person pastes the setup link in another chat, [they pick its bot in Telegram](#picking-the-chats-bot): the same one, which moves, or another. After a move, the old chat says that it no longer runs the bot and stops.

**Disconnecting**: in the manager bot, `/mybots`, then the bot, then **🔌 Disconnect Grok Build**. On WhatsApp, the person deletes the agent in WhatsApp.

**What it can't do**: send files, or set a group's photo. Everything else is as in [Telegram](../../../docs/messaging-apps/telegram.md) and [WhatsApp](../../../docs/messaging-apps/whatsapp.md).

### What was tested

Live, on a test server, on 2026-12-23 and 24, with Telegram:

| Where | Tested | Not tested |
|---|---|---|
| Cloud, browser | With no MCP server, and with Grok Build's (new bots). With one at GrokBot's address (a bot the person already had) | An MCP server that the Grok Bot app added itself: tried on 2026-12-25, see below |
| Cloud, desktop app | With no MCP server, and with Grok Build's (a bot the person already had). With one at GrokBot's address that wasn't signed in: a new bot, created at the sign-in. The chat then asked for one more bot, because the person had written "with a new bot". After the fix, the same message with that same bot picked at the sign-in went through | Creating a bot and going through in one run, after that fix. In the GrokBot run, **Sign In** was clicked on the website, with the same chat open in the app |
| Computer, desktop app | On a Mac: the whole setup (a bot the person already had), window closed, app quit, and "continue". The words "with Grok Build open" were added after this run | Windows and Linux. Creating a new bot. The computer really sleeping while the chat waits for messages: only its waiting command was tried, frozen for up to 25 s against a server on the same computer. It went on by itself, and printed the message sent meanwhile 5 s after it resumed |

Not tested with Grok Build: WhatsApp (its texts here come from the code), and **Remote Machine**.

**The menu in Telegram** ([Picking the chat's bot](#picking-the-chats-bot), added 2026-12-25) was tried once with a real Grok Build, on a test server on 2026-12-25: a cloud chat in the browser, on an MCP server that the Grok Bot app had added itself, with one bot that GrokBot answered. The chat called `listen` with no bot, the menu came in Telegram 3 seconds later with **↪️ Move** and **🤖 Create a new bot**, and the tap on Move came 22 seconds after that, during the wait, so the chat showed no link. The bot took Grok Build's picture, the chat waited for messages, and it answered a message 10 seconds after it came. The chat wrote nothing between "pulling the setup steps" and the wait. Not tried with a real Grok Build: **✅ Use**, **🤖 Create a new bot**, a tap slow enough for the chat to show the link, Grok Build's own MCP server, and a chat on the computer. For those, only the tests have run it (`tests/hosted/test_cloud_grokbuild.py`), and their texts here come from the code.

## Why a chat that listens

What we tried on 2026-12-23, in Switchboard's order of preference:

| Way to wake it | In Grok Build |
|---|---|
| MCP events | not released: automations have an MCP event trigger in their data, but the editor calls it invalid and won't save it |
| Webhook automation | works, but Grok Build makes its key, and shows it only in the automation's editor: the person has to paste an address and a key into Switchboard. A chat can't do it for them: asked to with a key of ours (2026-12-24), a cloud chat had no tool that creates an automation, or sets or reads a key. On the computer, Grok Build's own `/automate` skill only opens the editor with a draft. A message also starts a new run (10 to 25 s) |
| A follow-up through Grok Build's API | not tried: the person has to create an API key of their account and paste it into Switchboard |
| Background MCP tasks | not available |
| A background command that wakes an idle chat | the tool's text promises it, but a finished command didn't wake a chat whose turn had ended |
| **A chat that waits for a command** | **used**: nothing to paste, answers in 5 to 6 s |

## Adding the connector

What matters is where the chat runs, not where it's opened: a cloud chat uses the connectors of the account, in the browser and in the desktop app. A chat on the computer doesn't see those, only the ones added on that computer. The install link below adds one there (`install_link`). When the account has a connector of the same name, the app closes the screen and saves nothing (2026-12-24), so ours is called Switchboard Local.

**Signing in differs.** The app registers two return addresses, `https://www.cursor.com/agents/mcp/oauth/callback` and `http://localhost:8787/callback`. The website signs in with the first and the desktop app with the second, on the person's own computer. The hosted service's sign-in keeps https addresses only, so it allows exactly that one, and only for an app that registered the first.

A cloud chat can't add a connector or show a prefilled one. What we tried on 2026-12-23:

- **The install link** (`cursor://anysphere.cursor-deeplink/mcp/install`, or `cursor.com/install-mcp`) opens a filled-in screen, only in the desktop app, and saves the connector in `~/.cursor/mcp.json` on that computer. A new cloud chat asked for it answered "not found", and Grok Build's docs say the same: "Hosted Cloud Agents don't read `~/.cursor/mcp.json`" ([MCP](https://docs.grok.com/build/agents-window/mcp)).
- **The dashboard's form** (`?mcp=add`) ignores a name or URL in its address. The web app's "New MCP Server" leads to the same dashboard.

So without a connector, a cloud chat's person adds it on Grok Build's page, and its Sign In card then shows in the chat (`mcp_auth`).

## Prompts

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | `prompt` name `setup`: the setup steps |
| [prompts/cloud_listen.md](prompts/cloud_listen.md) | `listen`'s result: how to wait, and how to answer |
| `INSTRUCTIONS` in `server/agents/grokbuild/__init__.py` | the connector's server instructions for Grok Build |

**Not on Grok Build.** Like GrokBot, it has no `send_file` or `set_group_photo`.
