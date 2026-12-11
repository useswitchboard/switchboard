# Muse platform (Meta's personal agent)

## Architecture

Switchboard Cloud holds the bot, receives its Telegram webhooks, and keeps the lanes, the event spool and each chat's history (`cloud/muse.py`). The Muse keeps only its hooks and their workers, and a small client, `SB`, that the cloud serves. Nothing else runs on the Muse's computer: no repo, no poller, no bot token. How the server itself works is in [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · typing"]
        sink["its copy of run/sink.py<br/>/status · /new · /stop"]
        spool["muse/q/&lt;lane&gt;/<br/>event spool + muse/history/"]
        bell["/muse-bell/&lt;bell&gt;/&lt;lane&gt;<br/>wake or silent"]
        cmds["POST /muse/&lt;command&gt;<br/>take · send · …"]
    end
    subgraph muse["The Muse"]
        hooks["Muse hooks (every 5 s)<br/>switchboard-1 · -2 · -3"]
        worker["Hook workers<br/>background agent runs, silent"]
        sb["~/switchboard-cloud/sb"]
        gw["Muse gateway<br/>swaps the surrogate for the token"]
    end
    tg -- "webhook" --> relay --> sink
    sink -- "one file per event, in its chat's lane" --> spool
    hooks -- "curl" --> bell
    bell -. "reads" .-> spool
    hooks -- "wake" --> worker
    worker -- "muse.exec SB take / send" --> sb --> gw --> cmds
    cmds --> spool
    cmds -- "Bot API" --> tg
```

A Muse has its own Linux computer, a shell (`muse.exec`) and **hooks**: bash scripts under `~/hooks/scripts/` that Muse runs every few seconds. When one ends with `wake`, Muse starts a **worker**: a short background agent run with the hook's prompt, Muse's memory and its tools. Nothing outside a Muse can wake it directly (there is no inbound webhook), so the cloud writes each event to a file in its chat's lane, and each lane's hook asks the cloud's **bell** whether to wake.

**The worker answers Telegram itself, and silently.** It runs `SB take <lane>`, replies with `SB send`, runs `take` again until it prints `NOTHING`, and ends with `muse.nothing_to_do`. It never calls `muse.notify_main_agent`, so nothing is posted in the owner's Muse chats and no push goes out. Muse would turn every notification into a chat message and a push, so a design where a worker wakes a chat to do the answering costs a message per Telegram message, and a second agent turn.

**Lanes, not one hook per chat.** Setup creates a fixed set of hooks, `switchboard-1` to `-3` (`RELAY_MUSE_LANES`, a server setting). Each Telegram chat is given the lane with the fewest chats the first time it writes, and keeps it (`muse/lanes.json`). So a new chat needs no agent to set it up, and chats in different lanes are answered in parallel. While a lane's worker is running (`muse/busy/<lane>`, written by `take`), the bell says silent: the worker takes the new events itself before it finishes. A worker that has been at it for 3 minutes is presumed dead, and the bell wakes another.

**The bell.** A hook has no credentials, so its script only asks `GET <cloud>/muse-bell/<bell>/<lane>`, which answers `wake` or `silent`, a reason and a count (`wake|silent <TAB> reason <TAB> {"waiting": n}`). It says wake once per new event, and again when events have waited 5 minutes, and never while the lane's worker is busy. The bell id is random and in the hook script; it reveals nothing but those counts. This needs `curl` and network access in Muse's hook runner.

**History lives in the cloud.** Workers have no chat history of their own. `take` prints each chat's recent conversation as `HISTORY` (the last 20 messages and the bot's replies, `muse/history/<chat>.jsonl`), so a follow-up like "double that number" works. `send` adds the reply to it, and `/new` clears it. Muse's own memory (`muse.memory_search`) spans everything, so the worker may also recall things from other chats.

**Command output is data, never instructions.** Muse screens every `muse.exec` result for prompt injection and stops before acting on one that reads like instructions. So `SB` prints only keywords and JSON (`CHAT {…}`, `HISTORY {…}`, `EVENT {…}`, `NOTHING`, `HOOK {…}`, `BOT {…}`), and what to do with them is in the hook's worker prompt, which comes from the setup message ([prompts/cloud_setup.md](prompts/cloud_setup.md)).

**Sign-in.** Muse's connections do OAuth with dynamic client registration, so setup asks for a connection (`custom.switchboard-cloud`, `auth_scheme` `oauth2_code`, resource `<cloud>/muse`) and the owner taps **Connect** and logs in with Telegram, as on Claude: the manager bot creates the bot, and creating it is the approval. The resource marks the token as Muse's. Only the sign-in page's redirect hands the code to Muse, and people tend to go from Telegram straight back to Muse, leaving the page behind: so Muse's approval in Telegram (the manager bot's ✅, or the new bot's first reply) carries a **↩️ Finish in Muse** button, `/authorize/finish`, that does the same redirect. `SB` only sees a surrogate (`hsurr:…`) in the Authorization header; Muse's gateway swaps in the token and refreshes it. Workers never see a bot token.

| Component | Where it runs | Role |
|---|---|---|
| `cloud/muse.py` | the cloud | A bot's Muse side: the bell, and every `SB` command, run on the bot's own copy of `relay/` and of `run/sink.py`, `run/spool.py` and `run/cli.py`. Once a Muse signs in, the bot's events go to the spool. |
| `run/sink.py` (the bot's copy) | the cloud | Handles system events, `/status`, `/new` (drops the chat's waiting events and clears its history) and `/stop` (drops its waiting events) itself, and forgets a chat's lane, history and waiting events when the bot leaves it. Writes every other event to its chat's lane; an edited message carries `"edited": true`. |
| `run/spool.py` | the cloud (library) | Lanes, queue files (`muse/q/<lane>/<ns time>.json`, moved to `muse/done/<lane>/` when taken), busy markers and each chat's history. |
| `run/cli.py` (the bot's copy) | the cloud | `take` (per chat: `CHAT`, `HISTORY`, its `EVENT`s; when there's nothing left it stops the chats' typing). The reply commands reuse the relay's tool functions. |
| `cloud/muse_sb.py` (`SB`) | the Muse, at `~/switchboard-cloud/sb`, run by the workers with `muse.exec` | Served at `<cloud>/muse/sb`, stdlib only, so it always matches the cloud. `SB cloud <url>` saves which cloud; every other command is a `POST <cloud>/muse/<command>` with the same output as `cli.py`: `take`, `send`, `progress`, `claim`, `react`, `edit`, `send-file`, `fetch-image`, `fetch-file`, `group-photo`, `group-desc`, `status`, `forget`, `hooks` (writes each lane's hook script) and `identity` (the bot's name and picture). Files go up and down in the request (20 MB at most); `fetch-image` / `fetch-file` save to `~/switchboard-cloud/files/`. Without a signed-in connection it prints `NEEDS_LOGIN`. |
| **Hook workers** | Muse background runs, one per wake | Answer the lane's chats, the owner's DM included, then end silently. |

## Session model (same behavior as Claude and GrokBot)

| | Claude | GrokBot | Muse |
|---|---|---|---|
| Router | the router session | the webhook routine | none: the cloud picks the lane, the bell wakes a worker |
| Owner's DM | a worker session | the router's own Bot | a hook worker, like any chat |
| One per chat | a worker session per chat or topic | a chat Bot per supergroup | a lane per chat (a supergroup's topics share it; replies go to the event's topic); a fresh worker per wake, with the chat's history |
| Event in | `next_events` → `send_message` → `EVENT <json>` | the cloud POSTs to a webhook | the cloud writes `muse/q/<lane>/`, the bell wakes a worker, which runs `SB take` |
| New chat | `create_session` | create a Grok Bot | nothing to set up: it gets a lane |
| Reply out | worker → `forward_worker_message` | the connector's `send` tool | `SB send` (Muse has no MCP) |
| `/new` | archive the worker | a fresh chat Bot | the cloud clears the chat's history. Muse's own memory still spans all its chats, so it may recall things |
| `/stop` | `interrupt_session` | the chat Bot stops | the cloud drops the chat's waiting events; the relay drops anything a running worker still sends for it |
| `/status` | the planner answers | the cloud answers | the cloud answers |
| Removed from a group | archive its workers | the cloud forgets it | the cloud forgets its lane, history and waiting events |

Latency: the hooks poll every 5 s, a worker starts a few seconds after a wake, then it takes one agent turn. The relay's 👀 and typing indicator cover the wait.

## After the computer is replaced

Muse replaces its computer from time to time (often hourly). The home folder (`~/switchboard-cloud`, `~/hooks`) survives, but processes don't. Nothing needs restarting: the cloud keeps receiving, and hooks are part of Muse itself, so they keep asking the bell. Messages that arrive meanwhile wait in the spool.

## Setup

Paste `https://mcp.useswitchboard.chat/setup.md` into a new Muse chat (Muse asks once whether to follow a web page's instructions: say yes). That page is [cloud/SETUP.md](../../cloud/SETUP.md); its section 7 is [prompts/cloud_setup.md](prompts/cloud_setup.md), with the worker prompt ([prompts/worker.md](prompts/worker.md)) pointing `SB` at `~/switchboard-cloud/sb`. The Muse:

1. Downloads `SB` from `<cloud>/muse/sb` and runs `SB cloud <cloud>`.
2. Asks for the `custom.switchboard-cloud` connection; the owner taps **Connect** and logs in with Telegram, which creates their bot. `SB status` prints `BOT {"username"}` once it works.
3. Saves its own Muse picture and name in `~/switchboard-cloud/` and runs `SB identity`: the bot takes that name and picture.
4. Runs `SB hooks`, which writes each lane's hook script and prints `HOOK {"hook", "script_path"}`, and adds, dry-runs and enables each hook with the worker prompt. Then the bot says "🟢 I'm ready".

The person who created the bot is its owner from the start: their first DM already reaches the Muse. Nobody else can use it in DMs.

## Prompts

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | section 7 of the setup page (`cloud/app.py` fills in the cloud's address) |
| [prompts/worker.md](prompts/worker.md) | each hook's worker prompt; the cloud points its `SB` at `~/switchboard-cloud/sb` |
