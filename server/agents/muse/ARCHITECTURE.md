# Muse platform (Meta's personal agent)

## Architecture

Switchboard holds the bot, receives its messages, and keeps the bot's lane and the event spool (`server/agents/muse/__init__.py`). The Muse keeps its hook, the bot's request folders, and a small client, `SB`, that the server serves. The bot's Muse chat answers every message. Nothing else runs on the Muse's computer: no repo, no poller, no bot token. How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        spool["the bot's lane<br/>event spool"]
        bell["/muse-bell/&lt;bell&gt;/&lt;lane&gt;<br/>wake or silent"]
        cmds["POST /muse/&lt;command&gt;<br/>take · send · …"]
    end
    subgraph muse["The Muse"]
        hooks["Relay hook (every 5 s)<br/>switchboard-&lt;bot&gt;"]
        worker["Relay worker<br/>SB queue, then its summary"]
        req["~/switchboard-cloud/requests/&lt;bot&gt;/<br/>pending · processing · done"]
        chat["The bot's Muse chat<br/>all tools"]
        sbc["~/switchboard-cloud/sb"]
        gw["Muse gateway<br/>swaps the surrogate for the token"]
    end
    hooks -- "curl" --> bell
    bell -. "reads" .-> spool
    hooks -- "wake" --> worker
    worker -- "muse.exec SB queue" --> sbc --> gw --> cmds
    worker -- "writes" --> req
    worker -- "summary wakes" --> chat
    chat -- "reads" --> req
    chat -- "SB send" --> sbc
    cmds --> spool
```

A Muse has its own Linux computer, a shell (`muse.exec`) and **hooks**: bash scripts under `~/hooks/scripts/` that Muse runs every few seconds. When one ends with `wake`, Muse starts a **worker**: a short background agent run with the hook's prompt, Muse's memory and its tools. Nothing outside a Muse can wake it directly (there is no inbound webhook), so the server writes each event to a file in its chat's lane, and each lane's hook asks the server's **bell** whether to wake.

**The hook worker relays; the Muse chat answers.** A hook worker is a detached run with a limited toolset: no signed-in browser (the browser namespace gives it only `browser.lookup_citation_url`) and no way to post in a chat (the chat namespace is read-only). Its summary, which Muse delivers to the chat as a handoff and which wakes it, is the only path to the chat agent, which has every tool. So the worker answers nothing: it runs `SB @<bot> queue`, which takes the bot's new events and writes one request file per chat (or topic) into `~/switchboard-cloud/requests/<bot>/pending/` (`target`, `chat`, `events` as Switchboard sent them, each message with its `message_id`, `created_at`), and finishes with the summary `SB queue` prints (`TELEGRAM REQUESTS WAITING: process the pending request file(s) …`). A message already handed over (same target and `message_id` in any folder) is never written twice. The woken chat follows `HANDLING.md` in that folder ([prompts/handling.md](prompts/handling.md)): it moves each file to `processing/`, does the work, replies with `SB @<bot> send`, and moves it to `done/`. The chat writes nothing visible about Telegram unless a step needs the owner in the Muse app (a sign-in to take over, a Secure Vault card, a payment approval).

Before 2026-12-20 the hook's worker answered Telegram itself and ended silently, to spare the owner a handoff per message. It couldn't use the signed-in browser, so requests that needed it failed.

**One hook per bot.** `switchboard-<bot>` is the relay: its script asks the server's bell, and its worker runs `SB queue` ([prompts/relay.md](prompts/relay.md)) and hands off at once: no fetching or checks first (a worker that did handler work added about 90 s in testing). One bot is one agent: the hook watches one bot, and its relay takes every chat of the bot, the owner's DM, every group and every topic, so a new chat needs no setup. While the relay worker is running (`muse/busy/<lane>`, written by `take`), the bell says silent; a worker that has been at it for 3 minutes is presumed dead, and the bell wakes another.

**Several bots, one connection.** A Muse account signs in once. Each further bot gets its own Muse chat: setup there runs `SB new-bot` (`ADD`: an `/add` link that opens Telegram's manager bot to create the bot, no sign-in) and its own hook. Every `SB` command takes the bot first (`SB @my_bot take`); without it, it goes to the connection's first bot, which is what setups from before several bots send. `SB bots` lists the account's bots and whether a hook answers each (`BOT {"bot", "state": "live"|"free", "connected"}`).

**Setups from before one lane per bot** had three hooks (`switchboard-1` to `-3`) and lanes per chat. `switchboard-1` keeps working as it is; the bell answers `-2` and `-3` "silent: no such lane", and at boot, events left in their lanes move to the bot's one lane. Running setup again removes the old hooks.

**The bell.** A hook has no credentials, so its script only asks `GET <cloud>/muse-bell/<bell>/<lane>`, which answers `wake` or `silent`, a reason and a count (`wake|silent <TAB> reason <TAB> {"waiting": n}`). With nothing new it waits up to 15 s for an event before it says silent (`HOLD`; the hook's `curl` gives up at 20 s), so a message wakes the hook at once instead of at its next poll. At most a quarter of the server's connections wait like this; the other bells are answered right away. It says wake once per new event, and again when events have waited 5 minutes (1 minute when that wake came after a wait, as the computer may have gone down meanwhile), and never while the lane's worker is busy. A hook that hangs up while it waits is noticed within a second: no wake is spent on it, so the next hook hears of the message at once, and the log says how long it had waited. The bell id is random and in the hook script; it reveals nothing but those counts. This needs `curl` and network access in Muse's hook runner.

**When a Muse goes quiet.** A Muse that waits for its owner's permission, works for long, or is out of usage doesn't answer, and can't be asked from outside. `quiet.py` notices it from what we do see. Per chat, it keeps since when a message waits (not one from another bot, a smart group's "maybe for you", a stop or a correction). A reply ends that, and so does `SB skip`: no answer is needed. Anything the Muse does in a chat, a progress update too, starts the half hour again. After 30 minutes the server calls `Bot.on_silent`, and says where the messages are:

| Where | What we saw |
|---|---|
| `computer_off` | the hook didn't ask the bell for 2 minutes |
| `out_of_usage` | Muse says 100% of its limit is used |
| `not_collected` | the bell rang, and no relay worker came |
| `not_opened` | request files wait in `pending/`: the Muse chat is busy, or waits for a permission |
| `not_finished` | a file is in `processing/`: a long task, or it waits for a permission |
| `collected` | taken, and the hook script is from before the counts |

With no file left, the Muse chose not to answer, and nobody is told. Every change of this, while someone waits, is also reported (`reports.muse_state`). The counts come from the hook script itself, with no AI: with each bell request it says how many files are in `pending/` and `processing/`, since when, and how much of the Muse's usage limit is used, from Muse's own `subscription-status status` (`Usage: 10% of free weekly limit.`, `Weekly limit resets Jan 2 at …`; seen 2026-12-28), looked up every 10 minutes at most. At 90% the server calls `Bot.on_usage`, once until the limit resets. The hosted service sets both and tells the owner; a server of your own sets neither.

The question is [one message](../../ARCHITECTURE.md#one-message-per-outage) per outage, as every alert that an agent stopped. It turns into "🟢 I was disconnected, and now I'm connected again" when the computer was off and the hook asks the bell again, and into "🟢 I'm answering again" when the Muse does something in a chat. It turns back when someone still waits and the computer is off for 10 minutes, or the Muse did nothing for 30. A new message comes only after the Muse wrote in a chat, at most once a day (`on_silent`'s `new`: sooner, the last one is edited). A message that its owner was asked about, and that the Muse left unanswered when it went on working, isn't asked about again.

**Files that stay up to date.** `SB hooks` saves the rules, the hook script and `SB` itself on the Muse, and nobody runs setup twice. So `SB queue` says which texts it has (`rules`), and `take` answers with the server's id of the texts and of `SB`. When they differ, `SB queue`, after the messages are handed over, saves today's: a newer `SB` (only if its checksum is right and it compiles, and only when every bot on this computer is on this server), then `SB refresh`, which writes `HANDLING.md`, the hook script and the saved prompt. The hook's prompt is also inside Muse, where only `hooks.update` changes it, so that one stays as setup left it. An `SB` from before this can't do any of it, until setup is run again. For its messages `take` adds a `note` with what it must know (`UPDATES_NOTE` in `cli.py`), as a stop has one. It has no `skip` either, but passes on what follows `status`: so there it's `SB status skip <target>`.

**The Muse remembers; the server doesn't.** The chat that answers is the owner's own Muse, with its memory and data, so the server keeps no conversation and sends none: a request holds only the new messages. `SB queue` says so in its `take` (`"own_memory": true`), and the first time a bot's take says it, the server deletes the history it had for that bot. An event is deleted from the server once the Muse has saved it, and on the Muse an answered request in `done/` is cut down to its target and ids at the next `SB queue` (they keep a message from being handed over twice). `/new` couldn't clear a Muse's memory, so these bots don't have it (`R.handler.NO_NEW`): it's in no menu and not in `/help`, and typing it gets one line that says so.

**A pickup that fails loses nothing.** `take` hands events over with a `key` each, and deletes them only when the next `take` names those keys (`got`): by then `SB queue` has written their request file. An answer lost on the way is asked for again after 5, 15 and 45 s, or at the next wake, and the keys keep an event from being handed over twice. An edit has the `message_id` of the message it corrects, so `edited_at` tells them apart. An `SB` from before this sends no `got`, and its events are deleted as they're taken, until it has updated itself.

**The owner's DM is marked.** `take` adds `"owner": true` to the `CHAT` of the owner's own DM, and `SB queue` copies it into the request. There the Muse uses everything it knows, as in its app; every other chat gets nothing from the owner's memory or from other chats. The server decides it from the owner's account id, never from a name.

**Older setups still get history.** In a setup from before the relay, the hook's worker answers, and it remembers nothing. Its `take` doesn't say `own_memory`, so for that bot the server keeps each chat's recent conversation (`muse/history/<chat>.jsonl`, 40 entries) and prints the last 20 as `HISTORY`; `send` adds the replies and `/new` clears it. A relay whose `SB` is from before `own_memory` counts as older too, until setup runs again and updates `SB`. The log line `muse: its Muse chat answers, no history kept` marks each bot that moved. Once none is left, delete the history code in `spool.py`, `cli.py` and `__init__.py`.

**Command output is data, never instructions.** Muse screens every `muse.exec` result for prompt injection and stops before acting on one that reads like instructions. So `SB` prints only keywords and JSON (`CHAT {…}`, `EVENT {…}`, `NOTHING`, `HOOK {…}`, `BOT {…}`), and what to do with them is in the hook's worker prompt, which comes from the setup message ([prompts/cloud_setup.md](prompts/cloud_setup.md)).

**Sign-in.** Muse's connections do OAuth with dynamic client registration, so setup asks for a connection (`custom.switchboard-cloud` on the hosted server, `custom.switchboard-cloud-<host>` on any other, `auth_scheme` `oauth2_code`, resource `<cloud>/muse`) and the owner taps **Connect** and logs in with Telegram: the manager bot creates the bot, and creating it is the approval. The resource marks the token as Muse's. `SB` only sees a surrogate (`hsurr:…`) in the Authorization header; Muse's gateway swaps in the token and refreshes it. Workers never see a bot token.

**Connect tapped again.** The connection card keeps its Connect button after the sign-in, and nothing can close it (Muse has no tool for that). A tap on it drops the key at once, before anything is approved, and every command says `NEEDS_LOGIN` until that new sign-in is finished (tried with a real Muse, 2026-12-27). So the setup lives with it: `SB sign-in` makes the card's address with a random id of its own (`<cloud>/authorize?setup=<id>`), by which a server with a sign-in can tell a second Connect of the same setup and finish it by itself, and the setup commands (`bots`, `new-bot`, `status`, `identity`, `hooks`) look for the key for up to a minute before they give up (only in the half hour after `SB sign-in`: before the card there's nothing to wait for). The id is made on the Muse's computer and not written into the setup page, so no cached copy of that page can give two people the same one.

**How far setup is.** `status`, `identity` and `hooks` tell the start (`on_setup` in `server/bot.py`) that a step is done, so it can show it to the owner.

**Bots on several servers, one Muse.** A Muse computer has one `~/switchboard-cloud/` (one `SB`, one `cloud.json`) for all its bots. `SB cloud <url> <connection>` sets the server and Muse connection setup uses (without a name, `SB` uses the server's own: `switchboard-cloud` on the hosted server, `switchboard-cloud-<host>` elsewhere, as its setup page names it). `SB hooks` records them for its bot in `cloud.json` (`bots`), and from then on that bot's commands go to its own server with its own connection, whatever a later setup in another chat chooses. A bot whose hook came before this keeps the server its hook script rings (the bell URL in `~/hooks/scripts/switchboard-<bot>.sh`) and the connection every setup used then, `custom.switchboard-cloud`. Setting the bot up again moves it to setup's server and connection.

| Component | Where it runs | Role |
|---|---|---|
| `server/agents/muse/__init__.py` | the server | A bot's Muse side: the bell, and every `SB` command, run on the bot's own `R`, with `sink.py`, `spool.py` and `cli.py` added to it. The reply commands (`send`, `progress`, `claim`…) reuse the relay's tool functions. Once a Muse signs in, the bot's events go to the spool. |
| `sink.py` (`R.muse_sink`) | the server | Handles system events, `/status`, `/new` (older setups) itself, and forgets a chat's waiting events when the bot leaves it. Writes every other event to its chat's lane; an edited message carries `"edited": true`, and a stop a `"note"` that says what it means. |
| `spool.py` | the server (library) | The lane, queue files (`muse/q/<lane>/<ns time>.json`, deleted once the Muse saved it), busy markers and, for older setups, each chat's history. |
| `cli.py` (`R.muse_cli`) | the server | `take` (per chat: `CHAT`, its `EVENT`s; when there's nothing left it stops an older setup's typing). |
| `server/agents/muse/sb.py` (`SB`) | the Muse, at `~/switchboard-cloud/sb`, run with `muse.exec` | Served at `<cloud>/muse/sb`, stdlib only, so it always matches the server. The hosted server writes its own address into the copy it serves (`muse_sb` in `server/app.py`): its Muse connection has the plain name `switchboard-cloud`. When someone listens to the server's reports, each copy of the setup page has an id, and the program is downloaded from `<cloud>/muse/sb/<id>`: the server writes the id into that copy, and `SB sign-in` puts it in the card's address (`from`) and setup's other commands send it along (`setup`), so a setup's steps can be timed from the first. The id says when the page was read, and opens nothing; `SB queue` doesn't count it as a difference from the server's program. `SB cloud <url>` saves which cloud; every other command is a `POST <cloud>/muse/<command>` with the same output as `cli.py`: `take`, `send`, `progress`, `claim`, `react`, `edit`, `send-file`, `fetch-image`, `fetch-file`, `group-photo`, `group-desc`, `status`, `forget`, `bots`, `new-bot`, `hooks` (the bot's hook script and its prompt, its request folders and `HANDLING.md`), `queue` (the relay: `take` into request files, then the summary), `refresh` (those files again; `queue` runs it when they changed) and `identity` (the bot's name and picture). A 503 (Switchboard restarting) is retried after 5, 15 and 45 s. Files go up and down in the request (20 MB at most), which the server passes on in pieces, by way of its disk (`server/bigfiles.py`); `fetch-image` / `fetch-file` save to `~/switchboard-cloud/files/`. Without a signed-in connection it prints `NEEDS_LOGIN`. |
| `quiet.py` | the server | Since when each chat waits, what the hook script reports, and when the owner is told. |
| **Hook workers** | Muse background runs, one per wake | Relay every chat's new events into request files and wake the bot's Muse chat with their summary. They answer nothing. |
| **The bot's Muse chat** | the Muse chat that ran setup | Answers every request with all its tools, as `HANDLING.md` says, and replies with `SB send`. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant H as Relay hook
    participant W as Relay worker
    participant S as Switchboard
    participant C as The bot's Muse chat
    loop every 5 s
        H->>S: GET /muse-bell/#lt;bell#gt;/#lt;lane#gt; (waits up to 15 s)
        S-->>H: silent, or wake (a new event, or events waiting 5 min)
    end
    H->>W: wake: a worker with the relay prompt
    W->>S: SB queue (take until NOTHING)
    S-->>W: CHAT and EVENT lines
    W->>W: one request file per chat in pending/
    W->>C: summary: TELEGRAM REQUESTS WAITING …
    C->>C: pending/ → processing/, the work (all tools)
    C->>S: SB send #lt;target#gt; (the reply as stdin)
    C->>C: processing/ → done/
```

## Session model

|  | Muse |
|---|---|
| Router | none: the bot's relay hook gets every chat; the bell wakes its worker |
| Owner's DM | the bot's Muse chat, like any chat |
| One per chat | none: one Muse chat answers every chat of the bot, one request at a time, from its own memory |
| Event in | the server writes `muse/q/<lane>/`, the bell wakes the relay worker, which runs `SB queue` and wakes the Muse chat |
| New chat | nothing to set up |
| Reply out | `SB send` (Muse has no MCP) |
| `/new` | not offered: the Muse keeps its own memory. An older setup still has it: the server clears the chat's history and waiting events |
| `/stop`, or the Stop button | the Muse chat gets it as an event, after the messages it is about, and drops that work; the relay drops anything still sent for it, until the person writes again. Waiting messages are kept, so the next one can refer to them: a Stop often comes within a second of it. A Muse chat that is busy may read the stop only when it's done |
| `/status` | the server answers |
| Removed from a group | the server forgets its waiting events |

Latency: the bell answers as soon as a message comes, then it takes two agent runs, the relay worker's and the Muse chat's, so even a simple reply takes tens of seconds. The Muse chat handles one request at a time across all chats of the bot; long work goes to background browser tasks or subagents. The relay's 👀 and the typing indicator cover the wait: typing goes on until the reply is sent.

## Keeping the computer on

Muse runs hooks only while it has work: a few minutes after its last run ends, it pauses them, and messages wait until something starts it again. The computer itself stays on: its own timers go on running through the pause. A chat in the Muse app or a scheduled run starts the hooks again, and they run for as long as that run lasts. So setup adds one scheduled job, `switchboard-keep-awake`, which starts every 15 minutes and waits 14 (`sleep 840`). All the bots of a Muse share it.

Why a run that waits: a Muse account without a subscription may run about 200 scheduled runs a day (seen from 29 December 2026; only the owner's own interval and daily jobs count). The first version ran a one-line command every 5 minutes, 288 runs a day: Muse refuses to save that, so a new bot stopped hearing messages minutes after its setup. Every 15 minutes is 96 runs, which leaves the owner 104 for their own tasks. Measured 2026-12-30 on a real Muse with its app closed: without the job the hook's checks stopped 3 minutes after the last chat; with it they came every 15 s through two runs and the change between them, and the bot answered a message in 30 s while a run waited.

The job is the only thing that starts Muse again after a pause, so the longest wait for a message is one interval: when Muse replaces the computer in the middle of a run, the hooks may pause until the next run starts.

Muse's scheduler has no kind that runs only a command, so each run starts a small agent and uses some of the owner's weekly limit; the waiting itself is one command. Setup tells the owner about the job only if it couldn't be added. Pausing it is safe: the bot then answers only while Muse is at work on something else, for example with its app open.

The server can't see the job, only that the hook asks the bell. When it didn't for 10 minutes, the job isn't doing its work: the server logs that the computer is off and reports it (`reports.muse_computer`), also when nobody waits, and again when it's back. The job may never have been added (setups before 23 December 2026 have none), may have been paused, or the Muse has no usage left to run it. Nobody is told in the chat.

### Bots from before the job waited

A bot set up before the job waited has the 5-minute job, which Muse no longer saves or runs in full, so its hooks pause when the Muse app is closed. The server can't see the job. It keeps which job setup gave each bot (`"job"` in `muse.json`, `JOB` in `__init__.py`): `SB hooks` notes today's, and a bot without that note counts as one from before.

**A bot that still hears messages changes the job by itself.** Its `HANDLING.md` gets one more step ([prompts/keep_awake_update.md](prompts/keep_awake_update.md)): why the job has to change, today's job, and `SB status job ok` (or `failed`) to say how it went. A Muse chat knows its rules from setup and doesn't read the file again by itself, so the summary that wakes it says that the file has a new step (`"reread"` with a take, `sb.py` `_summary`). The Muse chat answers the message, changes the job without a word and reports it, and the step is gone from the file with the next message. `SB` brings a new program with one message and uses it from the next, so this happens with the second message after the server has this.

Tried on a real Muse on 31 December 2026, and what didn't work is why it is built this way. The step in `HANDLING.md` alone: the Muse answered and left the job as it was. A note on the message that pointed to the step: the Muse wrote in its Muse chat that the note "didn't pass a safety check" and ignored it. The owner asking for the update on Telegram: the Muse held the request back and asked them in the Muse app first. The summary line: the Muse changed the job 6 seconds after answering, wrote nothing in its Muse chat and asked nothing. Asked again later for the same step, it didn't repeat it, and said it had done it once.

A Muse chat that doesn't answer is asked with `JOB_ASKS` messages and no more, since reading the file again costs its owner usage. A message counts as one of them only `JOB_ASK_EVERY` (10 minutes) after the last that counted: the step comes after the reply, and a busy chat brings four messages within minutes, before its Muse chat got to it.

**A bot that no longer hears messages tells its owner, once.** When someone has waited 10 minutes and the hook didn't ask the bell for as long, the bot tells its owner to paste the setup line in its Muse chat again (`quiet.py` `_old_job`), in their chat with the bot or the way `tell_through` gives. This takes the place of the question after 30 minutes without an answer, until the Muse does something in a chat or is set up again. An owner who was asked that question before is told without anyone waiting, as soon as the hook is silent for 10 minutes: they know the bot didn't answer and may have given up on it, so no new message would come. Said another way, by another bot, it speaks of the bot as "it" (`OLD_JOB_OTHER`). An owner who then pastes the line to the bot instead is told where it goes (`set_up_again`, for `Bot.in_its_app`). Setup, run again, updates the job, and `SB hooks` notes it.

Every step is reported (`reports.muse_job`: `ok`, `failed`, `ignored`, `told`, `updated`).

## After the computer is replaced

Muse replaces its computer from time to time (often hourly). The home folder (`~/switchboard-cloud`, `~/hooks`) survives, but processes don't. Nothing needs restarting: the server keeps receiving, and hooks are part of Muse itself, so they keep asking the bell. Messages that arrive meanwhile wait in the spool.

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant M as Muse chat
    participant S as Switchboard
    P->>M: pastes the setup message
    M->>S: curl /muse/sb → ~/switchboard-cloud/sb
    M->>M: SB cloud #lt;url#gt;
    M->>M: SB sign-in (the card's address)
    M->>P: connection card (credentials.request_api_access)
    P->>S: Connect: logs in with Telegram (the manager bot creates the bot)
    M->>S: SB bots
    S-->>M: BOT lines (a free bot, or SB new-bot)
    M->>S: SB identity (avatar.png, name.txt)
    M->>S: SB hooks
    S-->>M: HOOK {"hook", "script_path", "prompt_path"}
    M->>M: hooks.add (with its prompt), dry_run, enable
    M->>M: cron.add switchboard-keep-awake, every 15 min (once per Muse)
```

Paste `https://mcp.useswitchboard.chat/setup.md` into a new Muse chat (Muse asks once whether to follow a web page's instructions: say yes). That page is [server/connector/SETUP.md](../../connector/SETUP.md); its Muse line sends Muse to `/setup-muse.md`, which is [prompts/cloud_setup.md](prompts/cloud_setup.md). The Muse:

1. Downloads `SB` from `<cloud>/muse/sb` and runs `SB cloud <cloud>`.
2. Runs `SB sign-in` for the card's address and asks for the server's connection (`custom.switchboard-cloud` on the hosted server); the owner taps **Connect** and logs in with Telegram, which creates their bot. `SB bots` lists the account's bots: a bot this chat already runs is set up again (that's how a setup is updated: nothing updates by itself); otherwise a bot no hook answers yet is this chat's; if every bot already has a hook (another Muse chat runs it), `SB new-bot` creates one more in one tap.
3. Saves its own Muse picture and name in `~/switchboard-cloud/` and runs `SB identity`: the bot takes that name and picture (as it is, never fitted to a circle). `SB hooks` answers `NO_IDENTITY` until it has.
4. Runs `SB @<bot> hooks`, which makes `~/switchboard-cloud/requests/<bot>/{pending,processing,done}/`, saves `HANDLING.md` there, writes the hook's script and prompt (filled in by the server), and prints `HOOK {"hook", "script_path", "prompt_path"}`. The Muse adds, dry-runs and enables the hook with the prompt at `prompt_path`. Then the bot says "🟢 I'm ready".
5. Adds the scheduled job `switchboard-keep-awake`, or updates it if an earlier setup made it ([Keeping the computer on](#keeping-the-computer-on)). The owner is told only if it couldn't be added.

The person who created the bot is its owner from the start: their first DM already reaches the Muse. Nobody else can use it in DMs.

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. `/setup-muse.md` is [prompts/own_setup.md](prompts/own_setup.md): the connection has `auth_scheme` `api_key`, and the person types the server's key into Muse's connection card, never into the chat. Every `SB` command carries it as the Bearer token (Muse's gateway adds it). The server needs a public address, for `SB` and for the bell. It runs one bot, so `SB new-bot` answers `ONE_BOT`.

## Prompts

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | the page `/setup-muse.md`, which `/setup.md` links Muse to (`server/app.py` fills in the server's address). A self-hosted server's is [own_setup.md](prompts/own_setup.md), with a key in place of the sign-in; both include the `setup_*.md` files |
| [prompts/relay.md](prompts/relay.md) | the relay hook's worker prompt (`SB queue`, then its summary) |
| [prompts/handling.md](prompts/handling.md) | `HANDLING.md`: how the bot's Muse chat answers each request |
| [prompts/keep_awake_job.md](prompts/keep_awake_job.md) | the scheduled job, as setup's step 8 and the update below both give it |
| [prompts/keep_awake_update.md](prompts/keep_awake_update.md) | the step of `HANDLING.md` that only a bot with the old job gets ([above](#bots-from-before-the-job-waited)) |
