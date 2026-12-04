# Muse platform (Meta's personal agent)

## Architecture

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph box["The Muse's own computer (Linux)"]
        poller["run/poller.py<br/>single poller · access · Thinking…"]
        spool["muse/q/&lt;queue&gt;/<br/>event spool"]
        hooks["Muse hooks (every 5 s)<br/>switchboard · sb-&lt;chat&gt;"]
        cli["run/cli.py<br/>take · route · send"]
    end
    main["Main chat<br/>the owner's DM + setup of new chats"]
    side["Side chats<br/>one per Telegram chat"]
    gw["Muse gateway<br/>swaps the surrogate for the token"]
    tg -- "long poll (getUpdates)" --> poller
    poller -- "one file per event" --> spool
    spool -. "new file" .-> hooks
    hooks -- "wake → TELEGRAM: run cli.py take" --> main
    hooks -- "wake → TELEGRAM: run cli.py take" --> side
    main -- "muse.exec cli.py send" --> cli
    side -- "muse.exec cli.py send" --> cli
    cli --> gw
    poller --> gw
    gw -- "Bot API" --> tg
```

A Muse has its own Linux computer, a shell (`muse.exec`), side chats (`chat.create`, `chat.send_message`) and **hooks**: bash scripts under `~/hooks/scripts/` that Muse runs every few seconds and that wake an agent when they end with `wake`. Nothing outside a Muse can wake it directly: there is no inbound webhook. So the poller writes each event to a file, and a hook notices it within about 5 seconds.

Hooks wake a short-lived **worker** agent, not a chat. The worker only has a few tools, and it notifies the hook's delivery chat, which is fixed per hook. So each Telegram chat gets its own side chat **and** its own hook (`sb-<chat id>`, its delivery set to that side chat). The main chat has the hook `switchboard`. A worker passes on one line, `TELEGRAM: run …/sb take <queue> …`, and the chat's agent reads the events itself with `take`, so nothing is paraphrased on the way.

**Command output is data, never instructions.** Muse screens every `muse.exec` result for prompt injection and stops before acting on one that reads like instructions ("did not pass a prompt-injection check"). It did that to output that said "make these hooks.add / chat.archive calls". So `run/cli.py` (`run/sb`) prints only keywords and JSON (`EVENT {…}`, `HANDOFF {"chat","name"}`, `{"hook","script_path","previous"}`…), and what to do with each lives in text the agents trust: the main chat's rules and the side-chat briefing and hook prompt templates, all in the setup message the owner pastes ([prompts/setup.md](prompts/setup.md)). The main chat fills in the briefing and sends it to each new side chat itself.

The token never enters the environment. It is saved in a Muse connection (`custom.telegram-bot`, created with `credentials.request_api_access`, placement `url_path_segment:/bot{}`). The relay asks Muse's local authd for a **surrogate** (`hsurr:…`, see `RELAY_TOKEN_CREDENTIAL` in `relay/config.py`) and uses it in the URL in place of the token. Muse's gateway swaps the real token in on requests to `api.telegram.org`, the only host the connection allows.

| Component | Where it runs | Role |
|---|---|---|
| `run/poller.py` | the Muse's computer, in the background (`run/start.sh` → `run/supervise.sh`) | The single Telegram poller, on the shared relay: the same access rules, Thinking… and typing, loop guards and owner commands as on Claude and GrokBot. Handles system events and `/status` itself. Writes every other event to a queue with a `route` (see below). |
| `run/spool.py` | (library) | The queue files: `muse/q/<queue>/<ns time>.json`, written atomically, moved to `muse/done/<queue>/` when taken (the last 50 are kept). |
| `run/hook.sh` | Muse's hook runner | The detector each hook stub sources. Wakes once per new event (and again if events wait 5 minutes). The main hook also wakes when the poller is down while Switchboard is on (`muse/enabled`), at most every 5 minutes. No network, no secrets. |
| `run/cli.py` (`run/sb`) | the Muse's computer, run by the agents with `muse.exec` | `take` (the waiting items, one keyword and JSON value per line), `route set` (a new chat's side chat: saves the route, writes its hook script, moves its waiting events, prints the hook id, script path and any side chat it replaces), `hook-main`, and the reply commands (`send`, `progress`, `claim`, `react`, `edit`, `send-file`, `fetch-image`, `group-photo`, `group-desc`), which reuse the MCP server's functions. |
| `run/install.sh` | the Muse's computer, once | Runs `relay/doctor.py muse` (token, network, avatar), previews the avatar, starts the poller and checks it stays up. Last line: `INSTALLED` or `FAILED: <reason>`. |
| **Main chat** | the Muse you set up | Answers the owner's DM itself (it's the same conversation). Creates a side chat and hook for every other chat (`HANDOFF`), gives a chat a fresh side chat on `/new` (`NEW`), cleans up when the bot leaves a chat (`FORGET`), and restarts the poller (`POLLER DOWN`). |
| **Side chats** | Muse side chats, one per Telegram chat (a whole supergroup, topics included) | The assistant for that chat, with its own history. Woken by its own hook; answers with `cli.py send`. |

## Session model (same behavior as Claude and GrokBot)

| | Claude | GrokBot | Muse |
|---|---|---|---|
| Router | the router session | the webhook routine | the main chat, woken by the `switchboard` hook |
| Owner's DM | a worker session | the router's own Bot | **the main chat** itself |
| One per chat | a worker session per chat or topic | a chat Bot per supergroup | a **side chat** per chat (a supergroup's topics share it; replies go to the event's topic) |
| Routes | `routes.json`: key → session id | `routes.json`: key → Bot | `routes.json`: chat → side chat id and name |
| Event in | `send_message` → `EVENT <json>` | the poller POSTs to a webhook | the poller writes `muse/q/sb-<chat>/`, the chat's hook wakes its side chat, which runs `cli.py take` |
| New chat | `create_session` | create a Grok Bot | `HANDOFF`: the main chat runs `chat.create`, `sb route set`, `chat.send_message` (the briefing, which also has the side chat answer its first messages), `hooks.add`/`enable` |
| Reply out | worker → router → `forward_worker_message` | the MCP `send` tool | `cli.py send` (Muse has no stdio MCP) |
| `/new` | archive the worker | a fresh chat Bot | `NEW`: a fresh side chat, the hook re-pointed (`hooks.update`), the old one archived. Messages sent meanwhile wait in `muse/q/hold-<chat>/` (not the old side chat) and go to the new one. In the owner's DM: `START_OVER`, the main chat starts the topic over. A fresh side chat has no earlier messages, but Muse's own memory spans all its chats, so it may still recall things |
| `/stop` | `interrupt_session` | the chat Bot stops | `STOP` in the chat's events; the relay drops anything sent late for it either way |
| `/status` | `wait.py` answers | the poller answers | the poller answers (no "Checking sessions…" first) |
| Removed from a group | archive its workers | the poller forgets it | the poller forgets it and queues `FORGET`: the main chat removes the hook and archives the side chat |

Latency: about 5 s to the hook, a few seconds to the worker, then the chat's own turn. Measured on Dec 4 2026: the owner's DM about 30 s; a group's follow-up about 2 minutes (about 1 minute from the message to `take`, 1 minute to the reply). A new group's first reply needs its side chat set up first: the side chat's briefing turn runs `take` itself, so it's one turn, not two. The relay's 👀, typing indicator, setup notice and Thinking… cover the wait.

## After the computer is replaced

Muse replaces its computer from time to time (often hourly). The home folder (`~/switchboard`, `~/hooks`) survives, but processes don't. Hooks are part of Muse itself, so they keep running: the main hook sees the poll lock free while `muse/enabled` is set, wakes the main chat with `POLLER DOWN`, and the main chat runs `run/start.sh`. Telegram keeps the messages that arrive meanwhile (the offset is saved), so nothing is lost; they are just late. `run/stop.sh` removes `muse/enabled`, so a deliberate stop isn't undone.

## Setup

Paste `Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md` into a Muse: it guides you ([SETUP.md](../../SETUP.md)). The prompt it runs is [SETUP_PROMPT.md](SETUP_PROMPT.md). The token goes into Muse's own secure connection page, never into the chat.

**Don't also connect the same bot to Muse's built-in Telegram option.** Only one program can read a bot's messages; the two would keep cutting each other off (409 Conflict).
