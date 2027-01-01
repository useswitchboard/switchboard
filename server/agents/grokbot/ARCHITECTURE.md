# GrokBot platform (Grok Bot agents)

## Architecture

Switchboard holds the bot and receives its messages; Grok Bot answers through the **Switchboard connector** (a remote MCP server) and is woken through its own **webhook routines**. Nothing runs on the Bot's computer: no repo, no poller, no bot token. How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        sink["the bot's sink.py<br/>the ANSWER block · /status"]
        mcp["Switchboard connector<br/>reply and setup tools"]
    end
    subgraph grok["Grok Bot"]
        routine["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+R3Jva0JvdDwvdGl0bGU+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iI2ZmZiIvPjxnIHRyYW5zZm9ybT0idHJhbnNsYXRlKDIuNCAyLjQpIHNjYWxlKC44KSIgZmlsbD0iIzAwMCIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBkPSJNIDIxLjY3NSA4LjM2NCBDIDIyLjE4MSA5LjcxMSAyMi40MDEgMTEuMTYwIDIyLjMxOCAxMi41OTYgQyAyMi4yNDAgMTMuOTQ3IDIxLjg5MyAxNS4yODEgMjEuMzA1IDE2LjUwMCBDIDE5LjI4NiAyMC42NzQgMTQuNzA3IDIzLjAwMCAxMC4xNDUgMjIuMTY3IEMgOS4wNjQgMjEuOTcwIDguMDE1IDIxLjU5OSA3LjA0OSAyMS4wNzMgQyA2LjAxMCAyMC41MDYgNS4wNzAgMTkuNzU4IDQuMjgzIDE4Ljg3NCBDIDMuNDM4IDE3LjkyNyAyLjc3MiAxNi44MjQgMi4zMjUgMTUuNjM2IEMgMS44MTkgMTQuMjg5IDEuNTk5IDEyLjg0MCAxLjY4MiAxMS40MDQgQyAxLjc2MCAxMC4wNTMgMi4xMDcgOC43MTkgMi42OTUgNy41MDAgQyA0LjcxNCAzLjMyNiA5LjI5MyAxLjAwMCAxMy44NTUgMS44MzMgQyAxNC45MzYgMi4wMzAgMTUuOTg1IDIuNDAxIDE2Ljk1MSAyLjkyNyBDIDE3Ljk5MCAzLjQ5NCAxOC45MzAgNC4yNDIgMTkuNzE3IDUuMTI2IEMgMjAuNTYyIDYuMDczIDIxLjIyOCA3LjE3NyAyMS42NzUgOC4zNjQgWiBNIDEyLjAxMiA2LjEzNyBMIDEyLjMwOSA2LjEzOSBMIDEyLjU5OSA2LjE5OCBMIDEyLjg3MSA2LjMxNCBMIDEzLjExNCA2LjQ4NSBMIDEzLjMxMCA2LjcwNiBMIDEzLjQ5MCA2Ljk0MyBMIDEzLjY2NSA3LjE4MyBMIDEzLjgzOCA3LjQyMyBMIDE0LjAxMCA3LjY2NiBMIDE0LjE3OCA3LjkxMSBMIDE0LjM0NCA4LjE1NyBMIDE0LjUwOSA4LjQwNSBMIDE0LjY3MCA4LjY1MyBMIDE0LjgzMCA4LjkwMyBMIDE0Ljk4NiA5LjE1NSBMIDE1LjEyNCA5LjQxOCBMIDE1LjIwNiA5LjcwMyBMIDE1LjIyMiA5Ljk5OCBMIDE1LjE3MSAxMC4yOTAgTCAxNS4wNTIgMTAuNTYyIEwgMTQuODcyIDEwLjc5NyBMIDE0LjY0MSAxMC45ODIgTCAxNC4zNzQgMTEuMTA4IEwgMTQuMDgzIDExLjE2OCBMIDEzLjc4NyAxMS4xNjAgTCAxMy41MDAgMTEuMDg2IEwgMTMuMjM1IDEwLjk1NCBMIDEzLjAwMyAxMC43NjcgTCAxMi44MTcgMTAuNTM3IEwgMTIuNjU5IDEwLjI4NyBMIDEyLjQ5NyAxMC4wMzcgTCAxMi4zMzQgOS43OTAgTCAxMi4xNzAgOS41NDIgTCAxMi4wMDMgOS4yOTYgTCAxMS44MzcgOS4wNTEgTCAxMS42NjcgOC44MDcgTCAxMS40OTUgOC41NjUgTCAxMS4zMjIgOC4zMjMgTCAxMS4xNDggOC4wODQgTCAxMC45NzggNy44MzkgTCAxMC44NjkgNy41NjUgTCAxMC44MzkgNy4yNzEgTCAxMC44OTAgNi45NzkgTCAxMS4wMTYgNi43MTIgTCAxMS4yMDkgNi40ODYgTCAxMS40NDkgNi4zMTIgTCAxMS43MjEgNi4xOTUgWiBNIDE2LjM4NSA0LjA1NSBMIDE2LjY1MyA0LjA4MiBMIDE2LjkxMSA0LjE1OSBMIDE3LjE1NyA0LjI3MiBMIDE3LjM4NiA0LjQxMiBMIDE3LjYwMCA0LjU3NiBMIDE3Ljc5MyA0Ljc2NCBMIDE3Ljk3MiA0Ljk2NyBMIDE4LjE0NCA1LjE3NSBMIDE4LjMxMyA1LjM4NiBMIDE4LjQ3NSA1LjYwMSBMIDE4LjYzMyA1LjgxOCBMIDE4Ljc4NyA2LjA0MSBMIDE4LjkzNCA2LjI2NyBMIDE5LjA3NyA2LjQ5NSBMIDE5LjIxNCA2LjcyOCBMIDE5LjM0NyA2Ljk2MyBMIDE5LjQ3NCA3LjIwMCBMIDE5LjU5NCA3LjQ0MSBMIDE5LjY4NSA3LjY5NiBMIDE5LjczNiA3Ljk2MCBMIDE5LjczNCA4LjIyOSBMIDE5LjY1OSA4LjQ4NiBMIDE5LjQ4OCA4LjY5MiBMIDE5LjIzOSA4Ljc4OCBMIDE4Ljk3MSA4Ljc2OSBMIDE4LjcyMCA4LjY3MyBMIDE4LjQ5NCA4LjUyOCBMIDE4LjI5MyA4LjM0NyBMIDE4LjExOSA4LjE0MSBMIDE3Ljk3MiA3LjkxNSBMIDE3Ljg0NiA3LjY3NyBMIDE3LjcxNiA3LjQ0MiBMIDE3LjU4MiA3LjIwNiBMIDE3LjQ0MiA2Ljk3NiBMIDE3LjI5OCA2Ljc0OCBMIDE3LjE1MCA2LjUyMyBMIDE2Ljk5NyA2LjMwMCBMIDE2LjgzOCA2LjA4MyBMIDE2LjY3NiA1Ljg2OCBMIDE2LjUwOCA1LjY1NSBMIDE2LjMzNiA1LjQ0OSBMIDE2LjE1OCA1LjI0NSBMIDE2LjAwMSA1LjAyNiBMIDE1Ljg4NCA0Ljc4MyBMIDE1LjgzNyA0LjUxOSBMIDE1LjkxMSA0LjI2NCBMIDE2LjEyMSA0LjEwMSBaIj48L3BhdGg+PC9nPjwvc3ZnPg==' width='40' height='40'/><br/>Webhook ROUTINE<br/>one run per event"]
        chat["The Bot's own conversation<br/>the one agent: answers and remembers"]
    end
    sink -- "every chat: the ANSWER block (signed)" --> routine
    routine -- "hands it over (WakeParent)" --> chat
    chat -- "send · progress · edit · react" --> mcp
```

Incoming events and replies take different paths. GrokBot has no session that stays alive: each event starts a fresh routine run, so the server pushes every event to a webhook. The run knows nothing of earlier messages, so it hands the event over to the Bot's own conversation in the app, which does. Each bot adds `sink.py` to its `R` as its event sink (`server/agents/grokbot/__init__.py`).

**One bot is one agent.** The Bot the owner set Switchboard up in owns one webhook routine, and that routine answers every chat of the bot: the owner's DM, every group and every topic. Each wake carries the ANSWER block (`server/connector/router.py`): the chat's key, `OWNER` on the owner's DM, and the new event. For another agent, the person creates another Bot in Grok Bot and pastes the setup link there: it gets a bot of its own.

**The Bot remembers, not Switchboard.** A wake starts with `HAND OVER`: the run calls Grok Bot's `WakeParent` with the messages, and the Bot's own conversation in the app, the one the bot was set up in, answers them with `send`. Grok Bot keeps that conversation and shortens it itself, so Switchboard keeps and sends no history for the bot. What the wake says is up to the server, so it can change without a new setup.

**What a reply answers.** The conversation often answers several messages in one reply, and Switchboard can't see what it has read. So a reply closes every message of its chat that was handed over 20 seconds or more before the reply was started (`READ_S`, `still_open` in `sink.py`), and typing stops. A newer one stays open until the next reply: handing over and writing take that long. In production (26 to 29 December 2026), all 24 replies that went out sooner than that after the newest of several messages were followed by another within a minute. `skip` closes one message. While the routine run still answers, each reply closes one, as each message has its own run.

- **Shown to work first.** A routine that delivers to no one (`deliverTo: []`) can't wake the conversation, and the bot would go silent. So `set_router_webhook` gives the conversation a code, and the server sends the routine a check that asks for it: only a conversation that a handover reaches can answer, with `skip` (a run doesn't know the code). Until then the run answers itself, with the chat's recent conversation (`HISTORY`) in the block, as for the bots below. An unanswered check is sent again with a later message, 3 times at most.
- **Bots set up before this** go on as they were: their run answers, with `HISTORY`. Pasting "Set up <link> again" in the Bot moves the bot over. An update asks nobody to. A run sees only about the first 4,000 characters (below), so in a long chat the oldest history is left out until the new message fits. When a message doesn't fit even without history, the bot doesn't wake the run: it says how to update. In a group it says so briefly, and the owner is told in their own chat, at most once a day. The server can't do that alone: the routine's text and where it delivers are the Bot's, and it rightly takes no setup changes from an incoming message. The log says `grokbot: memory: our history` at each start for a bot that hasn't moved. When none is left, `HISTORY` can go from here.
- **At the move**, a chat's first handover carries what we kept of it (`EARLIER`), once, and it's then deleted.
- **Long messages.** Grok Bot hands a run only about the first 4,000 characters of a webhook. A wake is at most 3,500: longer messages wait in the inbox, and the conversation fetches them with `messages`.

The bookkeeping is code, not prompt: the server handles system events, `/status`, `/new` and `/stop` itself, and only wakes the routine for messages and group tasks.

**Keys come from the server, and wakes are signed.** A Bot can't pass a routine secret it generated to a connector, so the connector's `webhook_key` tool issues the key, the Bot creates its routine with that key, and only the routine's URL comes back. Every POST carries `Authorization: t=<unix seconds>,v1=<hex HMAC-SHA256(key, "<t>.<raw body>")>`, which Grok Bot checks. `webhook_key` names that header every time it issues a key, and the setup prompt repeats it: a Bot that picks its own header (one chose `X-Switchboard-Signature`) gets a 401 on every POST. A routine URL must be `https` on a Grok Bot host (`cursor.sh` or `cursor.com`).

| Component | Where it runs | Role |
|---|---|---|
| `server/bot.py` | the server | One bot and its own relay, `R` (each app's side: `server/apps/telegram/bot.py`, `server/apps/whatsapp/bot.py`), with its access rules, typing indicator, Thinking…, loop guards and owner commands. |
| `server/agents/grokbot/__init__.py` | the server | GrokBot's side of a bot: adds `sink.py` to the bot's `R` (`R.add`), makes it the event sink once the routine's webhook is set, signs every POST, and offers the setup tools (below). Until then, messages wait in the inbox, and a DM gets "⏳ Grok Bot is setting me up…" (on WhatsApp, "⏳ Connecting Grok Bot to me…"). |
| `sink.py` (`R.grok_sink`) | the server | Answers `/status` itself, and POSTs `{"bot": "@<bot>", "answer": "<ANSWER block>"}` for every message and group task. System events, `/new` and `/stop` only update the chats (`server/connector/router.py`), with no wake. A network error or a 5xx answer is tried 3 times, a 408 or 429 once; then the server answers Telegram with an error, so Telegram sends the update again. It goes out as the same event, so it counts as one message. Any other 4xx is a refusal: `kept.py` has the message then. |
| `kept.py` (`Grok.kept`) | the server | Keeps the messages that the routine doesn't take, tells the owner, and sends them once it does ([below](#when-the-routine-doesnt-take-messages)). |
| `quiet.py` (`Grok.quiet`) | the server | Since when each chat waits for an answer, and when the owner is told ([below](#when-grok-bot-takes-a-message-and-stays-silent)). |
| The connector | the server | The reply tools (`send`, `progress`, `skip`, `claim`, `edit`, `react`, `fetch_image`, `fetch_file`, `set_group_description`) the setup tools (`prompt`, `identity`, `webhook_key`, `set_router_webhook`, `setup_problem`), `messages` for what is too long for a wake, and the account's `bots` and `add_bot`. Every bot tool takes an optional `bot`, so one connector can run several bots. A reply can only go to a chat that reached the bot. `webhook_key` returns a key once, when it issues it; no tool returns a webhook URL. |
| **Webhook routine** | the setup Bot | Woken once per message, for every chat. Hands it over to the Bot's conversation, following [prompts/cloud_routine.md](prompts/cloud_routine.md); answers it itself while the handover isn't shown to work. |
| **The Bot's conversation** in the app | the setup Bot | Answers every chat with `send`, and remembers them. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant S as Switchboard
    participant R as Webhook routine
    participant B as The Bot's conversation
    Note over S: a new message: the bot's sink.py builds the ANSWER block<br/>(/status, /new, /stop and group changes are handled in code)
    S->>R: POST {"bot", "answer"} (signed, a 5xx or network error is tried 3 times)
    R->>B: WakeParent, with the messages (the run ends)
    opt too long for a wake
        B->>S: messages
    end
    B->>S: send · progress · claim · skip, with "bot"
```

## When the routine doesn't take messages

It refuses the wake (a 4xx such as 400, but not 408 or 429), or it's from before one routine answered every chat. Then:

- **The messages are kept** in `grok.json` (300 at most: past that the oldest go, a group's messages that didn't address the bot first), and the app is told that all is well, so it doesn't send the same one for hours. Each change to them is saved at once, so a crash neither loses one nor sends one again.
- **The owner is told once**, in their DM, what to paste in Grok Bot. If they never opened the bot, they hear it when they do. Whoever writes meanwhile, or sends `/start`, gets the same note (at most once a minute, and only once Grok Bot has refused that message too: it may take them again by now), and someone who isn't the owner a shorter one, without the steps. In a group nothing is said.
- **Nothing shows "typing"**, and a kept message doesn't count as open until it's sent.
- **They go out** (and on Telegram the owner's note changes to say that Grok Bot is back) when the bot is set up again (`set_router_webhook`), and also with no new setup: a routine that refused for two hours has taken the same message again. So a refusing routine is tried again when a message comes, and after 1, 2, 4… minutes, 30 at most. One wake carries a chat's waiting messages, as many as fit. `/new` and `/stop` drop what waits in that chat. When the owner disconnects the bot, they wait in the inbox for the next agent, and go out again if that is Grok Bot.
- **One that is too long** right after a setup waits until the setup's check is answered (about 15 minutes at most), with the later ones of its chat: the Bot's own conversation can fetch it.
- **One that is too long for a bot set up before 26 December** isn't kept (`too_long`). Whoever wrote it hears there that it has to be shorter, and the owner hears in their own chat how to update the bot. That is one message (`retell_owner`): it comes again after a day at the earliest, in place of the old one. When the bot can read them, a new message says so, in its place too.
- **While a new setup of the bot is under way** (a sign-in picked it again, so it's reconnecting), the routine on record isn't asked for 5 minutes: it's the one being replaced, and its refusal would tell the owner to set up again in the middle of doing so. What comes meanwhile is kept, whoever writes hears once that Grok Bot is setting the bot up and that it takes a minute or two, and the new routine gets it at `set_router_webhook`. A setup that hasn't ended by then counts as not coming: the routine on record is asked, and the owner hears it if it refuses.
- **One message that Grok refuses while it takes others** is given up after 3 refusals, at least a minute apart, so it can't hold up the rest. A refusal counts only when a later message got through in the same try. While nothing gets through, all of them are kept, and after a few minutes the owner is told as above. A try ends after 4 refusals in a row, and each further one goes a message deeper (10 at most), so a few refused ones at the front don't block the rest.

The log has what Grok said about a refusal (`grokbot: wake failed after …`), shortened, and without the routine's address, its key or the message's text.

## When Grok Bot takes a message and stays silent

The routine says "ok" to a wake also when no one works on it after that, such as when the owner's Grok usage ran out. No call fails, and Grok Bot can't say so itself. `quiet.py` notices it from the calls of its tools:

- **Who waits:** per chat, since when a message that Grok Bot took has no answer. Not one from another bot, a smart group's "maybe for you", a command, a reaction or a correction. `send`, `skip`, `react` and `set_group_description` end every wait, as one conversation answers all chats. Any other call, such as `progress`, starts the half hour again. `/stop`, `/new` and leaving a group end that chat's wait.
- **After 30 minutes the owner hears it**, in private, wherever the message was. The server calls `Bot.on_silent`, as for a Muse: the hosted service asks them what happened, with buttons. A server of your own, and WhatsApp, has the bot say in the owner's chat that Grok Bot may be out of usage or still working, and where to look. It's [one message](../../ARCHITECTURE.md#one-message-per-outage) per outage: once Grok Bot does something again, it turns into "🟢 I'm answering again. All good.", and it turns back at the next silence. A new one comes only after Grok Bot wrote in a chat, at most once a day. In a group nothing is said.
- **It's not sent again.** We can't see whether Grok Bot still has the message, and a second wake could bring a second answer.

It's checked every 30 seconds with the bot's other checks, from `grok.json` alone: Grok Bot is asked nothing. A restart keeps it. While the routine refuses messages, only the note above is sent. The log says `grokbot: silent for 30 min, …`.

## Session model

| | GrokBot |
|---|---|
| Who answers | the setup Bot's own conversation, woken by the bot's one webhook routine: every chat and topic |
| Key | `<chat_id>`, or `<chat_id>:<thread_id>` for a topic |
| Event in | the server POSTs the `ANSWER` block to the routine, which hands it over |
| Memory | the Bot's own conversation. Until its handover is shown to work: `HISTORY`, as each run starts fresh |
| Reply out | `send` |
| `/new` | no wake: the chat's next handover says that it starts over (`NEW`) |
| `/stop`, or the Stop button | the relay drops what a running wake still sends there (no wake) |
| `/status` | the server says the setup Bot answers |
| Removed from a group | the group's history is forgotten |
| Group became a supergroup | the relay moves its routes and history |

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant B as Grok Bot
    participant S as Switchboard
    P->>B: pastes the setup link
    B->>S: adds the connector (remote MCP, registers itself)
    P->>S: Connect: signs in, picks Telegram or WhatsApp and the bot
    B->>S: prompt {"name": "setup"}
    S-->>B: the setup steps
    B->>S: bots (or add_bot for a new bot)
    B->>S: identity {"name": …}
    S-->>B: UPLOAD link (it uploads its picture)
    B->>S: webhook_key
    S-->>B: the routine's signing key (once)
    B->>B: creates the "Switchboard @bot" routine (that key, prompt "routine")
    B->>S: set_router_webhook (the routine's URL)
    S-->>B: ok, and a code
    Note over S: the bot says "🟢 I'm ready"
    S->>B: a check, through the routine
    B->>S: skip, with the code: from now on this conversation answers
```

Paste `https://mcp.useswitchboard.chat/setup.md` into Grok Bot. That page is [server/connector/SETUP.md](../../connector/SETUP.md). Grok Bot adds the Switchboard connector (a remote HTTPS MCP server; it registers itself), and the user taps **Connect** and picks Telegram (the manager bot creates their new bot) or WhatsApp (they paste their agent's key on the sign-in page). Then Grok Bot calls the connector's `prompt` tool with name `setup` and follows [prompts/cloud_setup.md](prompts/cloud_setup.md):

1. Pick the bot: `bots`, or `add_bot` for a new one. A bot another Bot's routine answers shows as `live`, and setup gets a new bot instead of taking it over. A sign-in where the person picked an existing bot in the manager bot marks that bot as reconnecting: `bots` shows it `free` until the new routine's `set_router_webhook`, so the new Bot sets it up. Grok Bot can't tell the server when a routine is deleted, so that pick is the person's say. When the person asks to set up "again" and the Bot has no such routine, it takes the bot whose routine refuses messages and asks which one when that isn't clear. `bots` says so after the agent's name, with what to do: a Bot often follows the setup text already in its conversation, and calls only `bots` anew. The state stays `live`: the routine may only be paused, and another agent mustn't take the bot without asking.
2. `identity`: the bot takes the Bot's name and picture (a one-time upload link).
3. `webhook_key`: the routine's signing key.
4. Create the "Switchboard @<bot>" webhook routine with that key, and the prompt `prompt` returns for name `routine`. It must deliver to the Bot's chat (`deliverTo: ["app_chat"]`), or it can't hand messages over to it. An existing routine for the bot is updated in place.
5. `set_router_webhook` with the routine's URL. From then on every Telegram event wakes that routine, and the bot says "🟢 I'm ready". A check of the handover follows ([above](#architecture)).

When the Bot can't do one of these steps, it stops and calls `setup_problem` with the step and what its app or the person said, and tells the person. Only the Bot sees that: without it, the server sees a setup that just stops. The words go to the log ("its setup can't go on"), without keys or addresses. It can't say so while the app waits for the person's approval, or when its own run ends: then the server still sees nothing.

**Bots set up before one routine per bot.** Their routine expected a routing handoff. At the first boot after the update, the server DMs the owner once: paste the setup link in that Grok Bot again, which replaces the routine's prompt in place. If Telegram refuses the DM because the owner can't get the bot's messages (chat not found, blocked, deleted account), it isn't tried again; any other refusal is tried again at the next boot. Whoever writes or sends `/start` meanwhile is told so. Messages wait ([above](#when-the-routine-doesnt-take-messages)), and go to the routine once it's set up again. The chat Bots Switchboard created per group are no longer used; the owner can delete them in the app.

**Name and avatar.** The bot looks like the Bot that runs it, never a generated picture. Setup's `identity` tool sets the bot's name to the Bot's own and returns a one-time link (10 minutes); the Bot saves its own avatar on its computer and uploads it there with `curl`. The server keeps both (`name.txt`, `avatar.png` in the bot's state) and sets the picture as it is, transparent parts on white. Until then, or if the Bot can't upload it, the bot has Grok Bot's mark (`server/static/grokbot-avatar.png`). A Bot that takes over the bot runs setup, so the bot takes its name and picture.

**Routine limits.** Each message starts one routine run. Grok Bot allows each routine up to 200 runs an hour, and all your routines together up to 300 ([Rate limits](https://docs.grok.com/grok-bot/skills-routines-and-automations#rate-limits)). A run past either limit fails with `Automation run rate limit exceeded`. In busy groups, keep `/mode mention` (the default) and the member rate limit (20 messages an hour per member) on. System events, `/status`, `/new` and `/stop` don't cost a run.

**Not on GrokBot.** The connector doesn't offer `send_file` or `set_group_photo` to Grok Bot, so the routine can't send a file from disk or set a group photo (`/groupphoto` gets one line saying so).

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in and no Connect card. The person adds a custom connector in Grok Bot, with the address that `python3 -m server setup` printed (`<address>/mcp/<key>`), and has it run on **Grok Bot's computer**: a connector on "This computer" isn't there for the routine. The server needs a public address. The server still wakes the routine by calling its webhook.

## Prompts

The prompts are files, rendered by code on the server: the connector's `prompt` tool returns them filled in (`python3 -I server/connector/prompts.py <name> [VAR=value …]` prints one, `--vars` lists the variables). Tests check that each renders.

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | `prompt` name `setup`: the setup steps |
| [prompts/cloud_routine.md](prompts/cloud_routine.md) | `prompt` name `routine`: the webhook routine, which answers every chat (`BOT`) |
| `INSTRUCTIONS` in `server/agents/grokbot/__init__.py` | the connector's server instructions for Grok Bot |
