# Claude Duet platform

## Architecture

Claude Duet is Anthropic's proactive agent. It runs on Claude, shares the Claude account's connectors (so it signs in to Switchboard like Claude does), and works in a main thread and channels. Duet runs one bot and answers every chat of it itself. What sets it apart: **Duet can't wait for messages**. So a small Claude Code session, the **waker**, waits for messages and wakes Duet when messages arrive.

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        wake["wake_duet"]
        answer["ANSWER block<br/>held for Duet"]
        tools["reply tools"]
    end
    subgraph code["Claude Code"]
        waker["the waker session"]
    end
    subgraph duet["Claude Duet"]
        main["Duet's chat"]
    end
    waker -- "wake_duet (270 s calls)" --> wake
    wake -- "WAKE" --> waker
    waker -- "send_message: call next_events" --> main
    main -- "next_events" --> answer
    main -- "send · progress · skip" --> tools
```

**Setup.** Duet follows `/setup.md` (its Claude Duet line), or, when it can't fetch the page, the connector's own instructions, which lead to the same place: `router_setup` with `{"session_id": "duet", "agent": "duet"}`. That sets `duet` in `router.json`, points every route (the owner's DM first) at Duet itself, renames the bot Claude Duet (unless its owner named it), and replies "Duet mode is on". Nothing wakes Duet until its waker runs, so the bot doesn't say "I'm ready" yet: it tells its owner "⏳ Almost there: go back to your Claude Duet chat and tap Start on the waker card" (`DUET_WAKER_NOTE`; `/start` and the first DM before the waker say the same, and messages are still taken). The waker's first `wake_duet` call makes it ready, and only then does it say "🟢 I'm ready". A Duet set up again while its waker runs is ready at once. Everything after that is in `router_setup`'s description (`DUET` in [server/connector/guides.py](../../connector/guides.py)), so it holds when Duet never saw setup.md: Duet offers a Start card for the waker, whose first message (`SWITCHBOARD WAKER. Bot: @x. Claude Duet session: <id>.`) points it at `wake_duet`. One paste, in whatever chat the person is in, and no channel of its own: Duet never sits in a wait, so it doesn't block that chat. When the bot isn't clear (several bots, none, or one running elsewhere), `router_setup` returns `CHOOSE` and the person picks it in the Switchboard manager bot, which sends the menu to each of their Telegram accounts (linked accounts: [server/ARCHITECTURE.md](../../ARCHITECTURE.md)); Duet only says to choose in Telegram, and never lists or suggests bots. Calling again while that choice waits returns the same one, so the link Duet showed keeps working.

**Waiting on its own (MCP tasks).** Duet's connector client is Claude Code inside (`claude-code …-ccs`): it speaks MCP 2026-07-28 and offers the tasks extension, so `server/discover` answers it (and only it) on that protocol (`connector/tasks.py`). Its `router_setup` then sets `duet_tasks` and returns `DUET_TASKS_NEXT` instead of the waker card, and the bot is ready at once. Duet calls `next_events`, which returns a task at once (`pollIntervalMs` 1000); Duet ends its turn. Anthropic's `mcp-poller-worker` polls `tasks/get`, and when the task completes it resumes Duet with the result: the `ANSWER` block the moment messages arrive, or `NO ACTIONS` after `CLOUD_TASK_RENEW_S` (55 s), and Duet waits again with no text in its chat. The poller polls every ~1.3 s for about a minute, then every ~10 s, then ~30 s after ten minutes, whatever `createdAt` says, hence the short tasks. A newer wait (or `tasks/cancel`) ends the older one with `SUPERSEDED` before it takes any messages. After a restart, `tasks/get` on an old id completes with `RESTARTED` and Duet waits again. Messages count as delivered only when Duet collects the result: until then they stay held (`duet_answer.txt`, saved with the bot's state), the next wait gets them, and a late collection of the first one gets `SUPERSEDED`, so nothing is lost or answered twice. The poller can also go quiet: the log then says `result not collected` after 60 s, and `polled again after N s` when it returns. A waker still running from before gets `NOT_DUET` and stops. Measured live (December 21): wakes picked up 1.0–1.9 s after the message, renewals silent, one task at a time, and the person could chat with Duet meanwhile. A Duet whose client offers no tasks keeps the waker below.

**The waker.** A Claude Code session that loops on `wake_duet` (`WAKER` in guides.py). It finds Duet's project id once (`resolve_project_session` for each of the person's projects, keeping the one whose session is Duet's) and hands it to the server, which keeps it with the bot. `wake_duet` waits up to 270 s, but Claude Code cuts a connector call at 60 s unless `MCP_TOOL_TIMEOUT` is higher, and Duet can't change the waker's environment. So the waker's first call returns `CHECK_TIMEOUT` with one Bash command, which merges `MCP_TOOL_TIMEOUT=2400000` into the session's own `~/.claude/settings.json` and prints the number. Claude Code reads `env` from its settings again before the next tool call, and a value there wins over the environment's, so there's no restart and nothing for the person to approve (tested in a claude.ai/code session, December 22). The waker reports the number, and calls wait 270 s. A short timeout waits 50 s and gets `CHECK_TIMEOUT` again every `CLOUD_TIMEOUT_RECHECK` (10 minutes), so a waker that read an older guide upgrades. The settings file lives on the session's machine: when a call "timed out" (a new machine), the waker runs the command again. When events arrive, the server turns them into Duet's `ANSWER` block itself and holds it; a batch that needs nothing (the bot added to a group, a group message not for the bot, `/status`) is handled in code and wakes no one. Otherwise it returns `WAKE {"bot","project"}` (again after `CLOUD_REWAKE_S`, 5 minutes, if Duet still hasn't fetched the block), never the messages; Duet's next `next_events` returns the held block at once. The waker then resolves the project's *current* session (Duet replaces its session every few hours; the project id stays) and `send_message`s it "Switchboard: new Telegram messages for @x. Call next_events." The person allows that once, on the first message ("Always allow" covers the project's later sessions too). `NOT_DUET` tells the waker to stop when Duet no longer runs the bot. A second Duet chat that sets up while a waker has called in within 5 minutes gets `DUET_RUNNING @bot`, and offers no waker of its own.

**Answering.** Woken, Duet calls `next_events` with `wait_s` 5 and gets the `ANSWER` block ([its format](../claude/ARCHITECTURE.md#what-next_events-returns)): per chat a `CHAT` line, its `HISTORY` and its `EVENT` lines. It answers with the same reply tools, by the same rules (`next_events`' description), and when `next_events` says `NO ACTIONS` it ends its turn. No loop and no self-scheduling: a Duet check can't book the next one, and each would post a message in the chat (seen live, December 13).

**The watchdog** counts the waker's calls, and Duet's own task waits, as listening. Without a waker (the person skipped the Start card), Duet answers whenever the person talks to it, and the watchdog allows `CLOUD_WATCHDOG_DUET_S` (75 minutes) before it tells the owner to ask Claude Duet to restart Switchboard.

**Approvals.** Duet sends without asking in the owner's own DM, which the ANSWER block marks `OWNER` (in a new channel Duet can't otherwise tell that the DM's sender is the person it works for). In a group, Duet's own rules may have it show the owner the reply first: that's Duet's policy, not Switchboard's.

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant D as Claude Duet
    participant S as Switchboard
    participant W as Waker (Claude Code)
    P->>D: pastes the setup link
    D->>P: "search for Switchboard Chat in Settings > Plugins"
    P->>S: Connect: signs in, picks Telegram or WhatsApp and the bot
    D->>S: router_setup {"session_id": "duet", "agent": "duet"}
    S-->>D: RUNNING @bot (Duet mode on, the bot named Claude Duet)
    D->>P: Start card for the waker
    P->>W: Start: "SWITCHBOARD WAKER. Bot: @bot. Claude Duet session: #lt;id#gt;."
    W->>W: finds Duet's project (resolve_project_session)
    W->>S: wake_duet, with the project
    Note over W: from here, the loop. The first send_message asks once (Always allow)
```

The details are above (**Setup**, **The waker**).

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant W as Waker (Claude Code)
    participant S as Switchboard
    participant D as Claude Duet
    loop
        W->>S: wake_duet (up to 270 s)
        alt events that need Duet
            Note over S: builds Duet's ANSWER block and holds it
            S-->>W: WAKE {"bot", "project"}
            W->>D: send_message to the project's current session: "call next_events"
            D->>S: next_events (wait_s 5)
            S-->>D: the held ANSWER block, at once
            D->>S: send · progress · skip
            D->>S: next_events
            S-->>D: NO ACTIONS (Duet ends its turn)
        else nothing (or handled in code)
            S-->>W: NO WAKE
        end
    end
    Note over S: a block Duet hasn't fetched after 5 min: WAKE again
```

## Measured (December 10, 2026)

On a real Duet channel: `next_events` held its full 50 s; two owner DMs were answered with no approval, 16 and 19 s from the Telegram message to the reply (the batch wait included).

## Session model

| | Claude Duet |
|---|---|
| Runs the bot | Duet itself, woken by a Claude Code waker session |
| Every chat | Duet answers every chat, with each chat's history from the cloud |
| Event in | waker: `wake_duet` → `send_message` (a wake signal only); Duet: `next_events` → `ANSWER` block |
| Reply out | `send`, `progress`, `skip`, `claim` |
| `/new` | clears the chat's history; the block says `NEW <key>` |
| `/stop` | a `STOP <key>` line in the next ANSWER block |
| `/status` | says Claude Duet answers every chat |
| Handing over | while Duet is listening, another session's `router_setup` answers `CHOOSE`, and the person moves the bot (or creates a new one) in the Switchboard manager bot. Usually each agent gets a bot of its own (`add_bot`) |
