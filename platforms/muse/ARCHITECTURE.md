# Muse platform (Meta's personal agent)

## Architecture

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph box["The Muse's own computer (Linux)"]
        poller["run/poller.py<br/>single poller · access · typing"]
        spool["muse/q/&lt;lane&gt;/<br/>event spool + muse/history/"]
        hooks["Muse hooks (every 5 s)<br/>switchboard-1 · -2 · -3"]
        cli["run/cli.py<br/>take · send"]
    end
    worker["Hook workers<br/>background agent runs, silent"]
    gw["Muse gateway<br/>swaps the surrogate for the token"]
    tg -- "long poll (getUpdates)" --> poller
    poller -- "one file per event, in its chat's lane" --> spool
    spool -. "new file" .-> hooks
    hooks -- "wake" --> worker
    worker -- "muse.exec cli.py take / send" --> cli
    cli --> gw
    poller --> gw
    gw -- "Bot API" --> tg
```

A Muse has its own Linux computer, a shell (`muse.exec`) and **hooks**: bash scripts under `~/hooks/scripts/` that Muse runs every few seconds. When one ends with `wake`, Muse starts a **worker**: a short background agent run with the hook's prompt, Muse's memory and its tools. Nothing outside a Muse can wake it directly (there is no inbound webhook), so the poller writes each event to a file and a hook notices it within about 5 seconds.

**The worker answers Telegram itself, and silently.** It runs `cli.py take <lane>`, replies with `cli.py send`, runs `take` again until it prints `NOTHING`, and ends with `muse.nothing_to_do`. It never calls `muse.notify_main_agent`, so nothing is posted in the owner's Muse chats and no push goes out. Muse would turn every notification into a chat message and a push, so a design where a worker wakes a chat to do the answering costs a message per Telegram message, and a second agent turn.

**Lanes, not one hook per chat.** Setup creates a fixed set of hooks, `switchboard-1` to `-3` (`RELAY_MUSE_LANES`). Each Telegram chat is given the lane with the fewest chats the first time it writes, and keeps it (`muse/lanes.json`). So a new chat needs no agent to set it up, and chats in different lanes are answered in parallel. While a lane's worker is running (`muse/busy/<lane>`, written by `take`), its hook doesn't start a second one: the worker takes the new events itself before it finishes. A worker that has been at it for 3 minutes is presumed dead, and the hook starts another.

**History lives in the relay.** Workers have no chat history of their own. `take` prints each chat's recent conversation as `HISTORY` (the last 20 messages and the bot's replies, `muse/history/<chat>.jsonl`), so a follow-up like "double that number" works. `/new` clears it. Muse's own memory (`muse.memory_search`) spans everything, so the worker may also recall things from other chats.

**Command output is data, never instructions.** Muse screens every `muse.exec` result for prompt injection and stops before acting on one that reads like instructions. So `cli.py` prints only keywords and JSON (`CHAT {…}`, `HISTORY {…}`, `EVENT {…}`, `POLLER DOWN`, `NOTHING`, `HOOK {…}`), and what to do with them is in the hook's worker prompt, which comes from the setup message the owner pastes ([prompts/setup.md](prompts/setup.md)).

The token never enters the environment. It is saved in a Muse connection (`custom.telegram-bot`, created with `credentials.request_api_access`, placement `url_path_segment:/bot{}`). The relay asks Muse's local authd for a **surrogate** (`hsurr:…`, see `RELAY_TOKEN_CREDENTIAL` in `relay/config.py`) and uses it in the URL in place of the token. Muse's gateway swaps the real token in on requests to `api.telegram.org`, the only host the connection allows. Workers' shells get the surrogate too.

| Component | Where it runs | Role |
|---|---|---|
| `run/poller.py` | the Muse's computer, in the background (`run/start.sh` → `run/supervise.sh`) | The single Telegram poller, on the shared relay: the same access rules, typing, loop guards and owner commands as on Claude and GrokBot. Handles system events, `/status`, `/new` (clears the chat's history) and `/stop` (drops its waiting events) itself. Writes every other event to its chat's lane; an edited message carries `"edited": true`. |
| `run/spool.py` | (library) | Lanes, queue files (`muse/q/<lane>/<ns time>.json`, moved to `muse/done/<lane>/` when taken), busy markers and each chat's history. |
| `run/hook.sh` | Muse's hook runner | The detector each lane's stub sources. Wakes once per new event (and again if events wait 5 minutes), not while the lane's worker is busy. The first lane also wakes when the poller is down while Switchboard is on (`muse/enabled`), at most every 5 minutes. No network, no secrets. |
| `run/cli.py` (`run/sb`) | the Muse's computer, run by the workers with `muse.exec` | `take` (per chat: `CHAT`, `HISTORY`, its `EVENT`s; when there's nothing left it stops the chats' typing), `hooks` (writes the lanes' scripts), and the reply commands (`send`, `progress`, `claim`, `react`, `edit`, `send-file`, `fetch-image`, `fetch-file`, `group-photo`, `group-desc`), which reuse the MCP server's functions. `send` adds the reply to the chat's history. |
| `run/install.sh` | the Muse's computer, once | Runs `relay/doctor.py muse` (token, network, avatar), previews the avatar, starts the poller and checks it stays up. Last line: `INSTALLED` or `FAILED: <reason>`. |
| **Hook workers** | Muse background runs, one per wake | Answer the lane's chats, the owner's DM included, then end silently. |

## Session model (same behavior as Claude and GrokBot)

| | Claude | GrokBot | Muse |
|---|---|---|---|
| Router | the router session | the webhook routine | none: the poller picks the lane, the hook wakes a worker |
| Owner's DM | a worker session | the router's own Bot | a hook worker, like any chat |
| One per chat | a worker session per chat or topic | a chat Bot per supergroup | a lane per chat (a supergroup's topics share it; replies go to the event's topic); a fresh worker per wake, with the chat's history |
| Event in | `send_message` → `EVENT <json>` | the poller POSTs to a webhook | the poller writes `muse/q/<lane>/`, the hook wakes a worker, which runs `cli.py take` |
| New chat | `create_session` | create a Grok Bot | nothing to set up: it gets a lane |
| Reply out | worker → router → `forward_worker_message` | the MCP `send` tool | `cli.py send` (Muse has no stdio MCP) |
| `/new` | archive the worker | a fresh chat Bot | the poller clears the chat's history. Muse's own memory still spans all its chats, so it may recall things |
| `/stop` | `interrupt_session` | the chat Bot stops | the poller drops the chat's waiting events; the relay drops anything a running worker still sends for it |
| `/status` | `wait.py` answers | the poller answers | the poller answers |
| Removed from a group | archive its workers | the poller forgets it | the poller forgets its lane, history and waiting events |

Latency, measured on Dec 4 2026: about 5 s to the hook, a few seconds to the worker, then one agent turn. A group's first question took under 40 s, a follow-up about 20 s, a DM about 20 s, and a burst of two messages got one combined reply in about 30 s. (The earlier design, a worker waking a Muse chat that then answered, took about 2 minutes in groups.) The relay's 👀 and typing indicator cover the wait.

## After the computer is replaced

Muse replaces its computer from time to time (often hourly). The home folder (`~/switchboard`, `~/hooks`) survives, but processes don't. Hooks are part of Muse itself, so they keep running: the first lane's hook sees the poll lock free while `muse/enabled` is set, wakes a worker, `take` prints `POLLER DOWN`, and the worker runs `run/start.sh`. Telegram keeps the messages that arrive meanwhile (the offset is saved), so nothing is lost; they are just late. `run/stop.sh` removes `muse/enabled`, so a deliberate stop isn't undone.

## Setup

Paste `Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md` into a Muse: it guides you ([SETUP.md](../../SETUP.md)). The prompt it runs is [SETUP_PROMPT.md](SETUP_PROMPT.md).

Sometimes Muse refuses the link ("didn't pass a safety check"): it treats a web page that gives an agent steps as untrusted, and approving in chat doesn't change that (seen Dec 6 2026). Then paste the code block from [SETUP_PROMPT.md](SETUP_PROMPT.md) into a new Muse chat instead. Muse follows text you send yourself. The token goes into Muse's own secure connection page, never into the chat.

**Don't also connect the same bot to Muse's built-in Telegram option.** Only one program can read a bot's messages; the two would keep cutting each other off (409 Conflict).
