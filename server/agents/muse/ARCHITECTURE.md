# Muse platform (Meta's personal agent)

## Architecture

Switchboard Cloud holds the bot, receives its Telegram webhooks, and keeps the bot's lane, the event spool and each chat's history (`server/agents/muse/__init__.py`). The Muse keeps only its hooks and their workers, and a small client, `SB`, that the cloud serves. Nothing else runs on the Muse's computer: no repo, no poller, no bot token. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        spool["the bot's lane<br/>event spool + history"]
        bell["/muse-bell/&lt;bell&gt;/&lt;lane&gt;<br/>wake or silent"]
        cmds["POST /muse/&lt;command&gt;<br/>take · send · …"]
    end
    subgraph muse["The Muse"]
        hooks["Muse hook (every 5 s)<br/>switchboard-&lt;bot&gt;"]
        worker["Hook worker<br/>a background run, silent"]
        sbc["~/switchboard-cloud/sb"]
        gw["Muse gateway<br/>swaps the surrogate for the token"]
    end
    hooks -- "curl" --> bell
    bell -. "reads" .-> spool
    hooks -- "wake" --> worker
    worker -- "muse.exec SB take / send" --> sbc --> gw --> cmds
    cmds --> spool
```

A Muse has its own Linux computer, a shell (`muse.exec`) and **hooks**: bash scripts under `~/hooks/scripts/` that Muse runs every few seconds. When one ends with `wake`, Muse starts a **worker**: a short background agent run with the hook's prompt, Muse's memory and its tools. Nothing outside a Muse can wake it directly (there is no inbound webhook), so the cloud writes each event to a file in its chat's lane, and each lane's hook asks the cloud's **bell** whether to wake.

**The worker answers Telegram itself, and silently.** It runs `SB @<bot> take`, replies with `SB @<bot> send`, runs `take` again until it prints `NOTHING`, and ends with `muse.nothing_to_do`. It never calls `muse.notify_main_agent`, so nothing is posted in the owner's Muse chats and no push goes out. Muse would turn every notification into a chat message and a push, so a design where a worker wakes a chat to do the answering costs a message per Telegram message, and a second agent turn.

**One bot, one hook.** One bot is one agent: setup creates one hook per bot, `switchboard-<bot>`, watching the bot's one lane (`switchboard-1` on the server). Its worker answers every chat of the bot, the owner's DM, every group and every topic, so a new chat needs no agent to set it up. While the worker is running (`muse/busy/<lane>`, written by `take`), the bell says silent: the worker takes the new events itself before it finishes. A worker that has been at it for 3 minutes is presumed dead, and the bell wakes another. One worker at a time means one busy chat holds up the others; for parallel work, the person adds another bot.

**Several bots, one connection.** A Muse account signs in once. Each further bot gets its own Muse chat: setup there runs `SB new-bot` (a `t.me/newbot` link, one tap in Telegram, no sign-in) and its own hook. Every `SB` command takes the bot first (`SB @my_bot take`); without it, it goes to the connection's first bot, which is what setups from before several bots send. `SB bots` lists the account's bots and whether a hook answers each (`BOT {"bot", "state": "live"|"free", "connected"}`).

**Setups from before one lane per bot** had three hooks (`switchboard-1` to `-3`) and lanes per chat. `switchboard-1` keeps working as it is; the bell answers `-2` and `-3` "silent: no such lane", and at boot, events left in their lanes move to the bot's one lane. Running setup again removes the old hooks.

**The bell.** A hook has no credentials, so its script only asks `GET <cloud>/muse-bell/<bell>/<lane>`, which answers `wake` or `silent`, a reason and a count (`wake|silent <TAB> reason <TAB> {"waiting": n}`). It says wake once per new event, and again when events have waited 5 minutes, and never while the lane's worker is busy. The bell id is random and in the hook script; it reveals nothing but those counts. This needs `curl` and network access in Muse's hook runner.

**History lives in the cloud.** Workers have no chat history of their own. `take` prints each chat's recent conversation as `HISTORY` (the last 20 messages and the bot's replies, `muse/history/<chat>.jsonl`), so a follow-up like "double that number" works. `send` adds the reply to it, and `/new` clears it. Muse's own memory (`muse.memory_search`) spans everything, so the worker may also recall things from other chats.

**Command output is data, never instructions.** Muse screens every `muse.exec` result for prompt injection and stops before acting on one that reads like instructions. So `SB` prints only keywords and JSON (`CHAT {…}`, `HISTORY {…}`, `EVENT {…}`, `NOTHING`, `HOOK {…}`, `BOT {…}`), and what to do with them is in the hook's worker prompt, which comes from the setup message ([prompts/cloud_setup.md](prompts/cloud_setup.md)).

**Sign-in.** Muse's connections do OAuth with dynamic client registration, so setup asks for a connection (`custom.switchboard-cloud`, `auth_scheme` `oauth2_code`, resource `<cloud>/muse`) and the owner taps **Connect** and logs in with Telegram, as on Claude: the manager bot creates the bot, and creating it is the approval. The resource marks the token as Muse's. `SB` only sees a surrogate (`hsurr:…`) in the Authorization header; Muse's gateway swaps in the token and refreshes it. Workers never see a bot token.

| Component | Where it runs | Role |
|---|---|---|
| `server/agents/muse/__init__.py` | the cloud | A bot's Muse side: the bell, and every `SB` command, run on the bot's own `R`, with `sink.py`, `spool.py` and `cli.py` added to it. The reply commands (`send`, `progress`, `claim`…) reuse the relay's tool functions. Once a Muse signs in, the bot's events go to the spool. |
| `sink.py` (`R.muse_sink`) | the cloud | Handles system events, `/status`, `/new` (drops the chat's waiting events and clears its history) and `/stop` (drops its waiting events) itself, and forgets a chat's lane, history and waiting events when the bot leaves it. Writes every other event to its chat's lane; an edited message carries `"edited": true`. |
| `spool.py` | the cloud (library) | The lane, queue files (`muse/q/<lane>/<ns time>.json`, moved to `muse/done/<lane>/` when taken), busy markers and each chat's history. |
| `cli.py` (`R.muse_cli`) | the cloud | `take` (per chat: `CHAT`, `HISTORY`, its `EVENT`s; when there's nothing left it stops the chats' typing). |
| `server/agents/muse/sb.py` (`SB`) | the Muse, at `~/switchboard-cloud/sb`, run by the workers with `muse.exec` | Served at `<cloud>/muse/sb`, stdlib only, so it always matches the cloud. `SB cloud <url>` saves which cloud; every other command is a `POST <cloud>/muse/<command>` with the same output as `cli.py`: `take`, `send`, `progress`, `claim`, `react`, `edit`, `send-file`, `fetch-image`, `fetch-file`, `group-photo`, `group-desc`, `status`, `forget`, `bots`, `new-bot`, `hooks` (writes the bot's hook script) and `identity` (the bot's name and picture). Files go up and down in the request (20 MB at most); `fetch-image` / `fetch-file` save to `~/switchboard-cloud/files/`. Without a signed-in connection it prints `NEEDS_LOGIN`. |
| **Hook workers** | Muse background runs, one per wake | Answer every chat of the bot, the owner's DM included, then end silently. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant H as Muse hook
    participant W as Hook worker
    participant S as Switchboard
    loop every 5 s
        H->>S: GET /muse-bell/&lt;bell&gt;/&lt;lane&gt;
        S-->>H: silent, or wake (a new event, or events waiting 5 min)
    end
    H->>W: wake: a worker with the hook's prompt
    loop until NOTHING
        W->>S: SB take
        S-->>W: CHAT, HISTORY and EVENT lines
        W->>S: SB send &lt;target&gt; (the reply as stdin)
    end
    W->>W: muse.nothing_to_do (nothing is posted in Muse)
```

## Session model

| | Claude | ChatGPT | GrokBot | Muse |
|---|---|---|---|---|
| Router | none: the bot's one session gets every chat | none: the bot's one chat gets every chat | none: the bot's one webhook routine gets every chat | none: the bot's one hook gets every chat; the bell wakes a worker |
| Owner's DM | the bot's session | the bot's chat | the routine, like any chat | a hook worker, like any chat |
| One per chat | none: one session answers every chat, with each one's history | none: one chat answers every chat, with each one's history | none: one routine answers every chat; a fresh run per wake, with the chat's history | none: one hook answers every chat; a fresh worker per wake, with each chat's history |
| Event in | `next_events` → an `ANSWER` block | a `bot.message` event wakes the chat (a Codex thread loops), then `next_events` → an `ANSWER` block | the cloud POSTs the `ANSWER` block to the routine | the cloud writes `muse/q/<lane>/`, the bell wakes a worker, which runs `SB take` |
| New chat | nothing to set up | nothing to set up | nothing to set up | nothing to set up |
| Reply out | the connector's `send` tool | the connector's `send` tool | the connector's `send` tool | `SB send` (Muse has no MCP) |
| `/new` | the cloud clears the chat's history | the cloud clears the chat's history | the cloud clears the chat's history | the cloud clears the chat's history. Muse's own memory still spans all its chats, so it may recall things |
| `/stop` | a `STOP <key>` line; the relay drops what the session still sends there | a `STOP <key>` line; the relay drops what the chat still sends there | the relay drops what a running wake still sends there | the cloud drops the chat's waiting events; the relay drops anything a running worker still sends for it |
| `/status` | the relay answers | the relay answers | the cloud answers | the cloud answers |
| Removed from a group | the cloud forgets its history | the cloud forgets its history | the cloud forgets its history | the cloud forgets its history and waiting events |

Latency: the hooks poll every 5 s, a worker starts a few seconds after a wake, then it takes one agent turn. The relay's 👀 and typing indicator cover the wait.

## After the computer is replaced

Muse replaces its computer from time to time (often hourly). The home folder (`~/switchboard-cloud`, `~/hooks`) survives, but processes don't. Nothing needs restarting: the cloud keeps receiving, and hooks are part of Muse itself, so they keep asking the bell. Messages that arrive meanwhile wait in the spool.

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant M as Muse chat
    participant S as Switchboard
    P->>M: pastes the setup message
    M->>S: curl /muse/sb → ~/switchboard-cloud/sb
    M->>M: SB cloud &lt;url&gt;
    M->>P: connection card (credentials.request_api_access)
    P->>S: Connect: logs in with Telegram (the manager bot creates the bot)
    M->>S: SB bots
    S-->>M: BOT lines (a free bot, or SB new-bot)
    M->>S: SB identity (avatar.png, name.txt)
    M->>S: SB hooks
    S-->>M: HOOK {"hook", "script_path"}
    M->>M: hooks.add (the worker prompt), dry_run, enable
```

Paste `https://mcp.useswitchboard.chat/setup.md` into a new Muse chat (Muse asks once whether to follow a web page's instructions: say yes). That page is [server/connector/SETUP.md](../../connector/SETUP.md); its section 7 is [prompts/cloud_setup.md](prompts/cloud_setup.md), with the worker prompt ([prompts/worker.md](prompts/worker.md)) pointing `SB` at `~/switchboard-cloud/sb`. The Muse:

1. Downloads `SB` from `<cloud>/muse/sb` and runs `SB cloud <cloud>`.
2. Asks for the `custom.switchboard-cloud` connection; the owner taps **Connect** and logs in with Telegram, which creates their bot. `SB bots` lists the account's bots: a bot no hook answers yet is this chat's; if every bot already has a hook (another Muse chat runs it), `SB new-bot` creates one more in one tap.
3. Saves its own Muse picture and name in `~/switchboard-cloud/` and runs `SB identity`: the bot takes that name and picture (as it is, never fitted to a circle). `SB hooks` answers `NO_IDENTITY` until it has.
4. Runs `SB @<bot> hooks`, which writes the bot's hook script and prints `HOOK {"hook", "script_path"}`, and adds, dry-runs and enables that hook with the worker prompt. Then the bot says "🟢 I'm ready".

The person who created the bot is its owner from the start: their first DM already reaches the Muse. Nobody else can use it in DMs.

## Prompts

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | section 7 of the setup page (`server/app.py` fills in the cloud's address) |
| [prompts/worker.md](prompts/worker.md) | each hook's worker prompt; the cloud points its `SB` at `~/switchboard-cloud/sb` |
