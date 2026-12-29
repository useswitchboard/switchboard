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

**Setup.** Duet follows `/setup.md` (its Claude Duet line), or, when it can't fetch the page, the connector's own instructions, which lead to the same place: `router_setup` with `{"session_id": "duet", "agent": "duet"}`. That sets `duet` in `router.json`, points every route (the owner's DM first) at Duet itself, renames the bot Claude Duet (unless its owner named it), and replies "Duet mode is on". Nothing wakes Duet until its waker runs, so the bot doesn't say "I'm ready" yet: it tells its owner "⏳ Almost there: go back to your Claude Duet chat and tap Start on the waker card" (`DUET_WAKER_NOTE`; `/start` and every DM before the waker say the same, and messages are still taken: **Without a waker** below). The waker's first `wake_duet` call makes it ready, and only then does it say "🟢 I'm ready". A Duet set up again while its waker runs is ready at once. Everything after that is in `router_setup`'s description (`DUET` in [server/connector/guides.py](../../connector/guides.py)), so it holds when Duet never saw setup.md: Duet offers a Start card for the waker, whose first message (`SWITCHBOARD WAKER. Bot: @x. Claude Duet session: <id>.`) points it at `wake_duet`. One paste, in whatever chat the person is in, and no channel of its own: Duet never sits in a wait, so it doesn't block that chat. When the bot isn't clear (several bots, none, or one running elsewhere), `router_setup` returns `CHOOSE` and the person picks it in the Switchboard manager bot, which sends the menu to each of their Telegram accounts (linked accounts: [server/ARCHITECTURE.md](../../ARCHITECTURE.md)); Duet only says to choose in Telegram, and never lists or suggests bots. Calling again while that choice waits returns the same one, so the link Duet showed keeps working.

**The waker.** A Claude Code session that loops on `wake_duet` (`WAKER` in guides.py). It finds Duet's project id once (`resolve_project_session` for each of the person's projects, keeping the one whose session is Duet's) and hands it to the server, which keeps it with the bot. `wake_duet` waits up to 270 s, but Claude Code cuts a connector call at 60 s unless `MCP_TOOL_TIMEOUT` is higher, and Duet can't change the waker's environment. So the waker's first call returns `CHECK_TIMEOUT` with one Bash command, which merges `MCP_TOOL_TIMEOUT=2400000` into the session's own `~/.claude/settings.json` and prints the number. Claude Code reads `env` from its settings again before the next tool call, and a value there wins over the environment's, so there's no restart and nothing for the person to approve (tested in a claude.ai/code session, December 22). The waker reports the number, and calls wait 270 s. A short timeout waits 50 s and gets `CHECK_TIMEOUT` again every `CLOUD_TIMEOUT_RECHECK` (10 minutes), so a waker that read an older guide upgrades. The settings file lives on the session's machine: when a call "timed out" (a new machine), the waker runs the command again. When events arrive, the server turns them into Duet's `ANSWER` block itself and holds it; a batch that needs nothing (the bot added to a group, a group message not for the bot, `/status`) is handled in code and wakes no one. Otherwise it returns `WAKE {"bot","project"}` (again after `CLOUD_REWAKE_S`, 5 minutes, if Duet still hasn't fetched the block), never the messages; Duet's next `next_events` returns the held block at once, with whatever arrived since, so a follow-up sent while Duet wakes is answered together with the message before it. The waker then resolves the project's *current* session (Duet replaces its session every few hours; the project id stays) and `send_message`s it "Switchboard: new messages for @x. Call next_events." The person allows that once, on the first message ("Always allow" covers the project's later sessions too). `NOT_DUET` tells the waker to stop when Duet no longer runs the bot. A second Duet chat that sets up while a waker has called in within 5 minutes gets `DUET_RUNNING @bot`, and offers no waker of its own.

**The waker on a task.** A call held open is lost when Claude ends its session's process, and nothing starts that session again. So for an app that takes MCP tasks (protocol 2026-07-28, [server/connector/tasks.py](../../connector/tasks.py)), `wake_duet` returns a task at once, with no `CHECK_TIMEOUT`, and the waker ends its turn. Claude asks for the task's state (`tasks/get`) by itself, also while the session's process is gone, and the result (`WAKE`, or `NO WAKE` after `CLOUD_WAKE_TASK_S`, 6 hours) starts the session again. The task is kept in the bot's `duet_waker.json`, so a restart of this server doesn't end it. The newer waker always wins, whichever way it waits. Every app that takes tasks is told we have them, whoever it's for: Claude remembers a "no" for later sessions, and most people connect before they set Duet up. Only `wake_duet` is ever a task.

**Answering.** Woken, Duet calls `next_events` with `wait_s` 5 and gets the `ANSWER` block ([its format](../claude/ARCHITECTURE.md#what-next_events-returns)): per chat a `CHAT` line, its `HISTORY` and its `EVENT` lines. It answers with the same reply tools, by the same rules (`next_events`' description), and when `next_events` says `NO ACTIONS` it ends its turn. No loop and no self-scheduling: a Duet check can't book the next one, and each would post a message in the chat (seen live, December 13).

**Without a waker** (`no_waker` in server/bot.py: it never started, or hasn't called for 5 minutes, counted from a deploy too), nothing hands Duet its messages: it reads them only when the person writes to it. The bot says so, and never looks as if someone is working on them:

- No typing, Thinking… or "Still working…". A DM is answered with what to do instead: tap Start on the waker card, or tell Claude Duet to restart Switchboard (`away_note`; at most once a minute per chat). `/start`, `/mybots` and joining a group (in the owner's "You added me to…" DM, never in the group) say it too.
- When Duet does read its messages, `next_events` ends with `NO ACTIONS` and a `NO_WAKER` line, which asks Duet to offer the waker's Start card again, unless the person declined it.
- A waker that starts puts all of this right by itself, and hands over the messages that waited.

A Duet set up before the waker existed loops on `next_events` itself, so none of this is for it.

**A wake Duet doesn't pick up.** After `WAKE`, the rest happens in the person's Claude account: the waker messages Duet, and Duet calls `next_events`. Now and then that call never comes (an approval nobody answered, for example), and the server can't see why. So when a batch still waits `CLOUD_DUET_MISSED_S` (90 s) after its first `WAKE`, the bot tells its owner, in their own chat with it: "⚠️ Claude Duet didn't pick up new messages…", and to send Duet "check Switchboard" (`_overdue` in server/bot.py; the watchdog looks every 30 s).

- With a waker on a task, its paused session first has to start again. It gets `CLOUD_WAKE_TASK_RESUME_S` (5 minutes) for that, and the 90 s count from its next `wake_duet` call.
- The 90 s start again at each call Duet itself makes, whatever it calls. The waker's calls don't count, and nor does a second `WAKE` for the same batch. From the moment Duet takes messages until `next_events` tells it `NO ACTIONS` (`in_hand`), it may be on a long task, also after a reply such as "I'll take it on": then it gets 15 minutes from its last call (`RELAY_TYPING_TTL`, as long as "typing" lasts).
- One alert per batch (`wake_missed` in `router.json`, so a restart doesn't repeat it). While that batch waits, the watchdog's alert below doesn't come on top. If the waker is known to be gone by then, the text is the waker's (`DUET_STOPPED_NOTE`). If every wake takes longer than 90 s, for example because the person approves each one by hand, every batch brings an alert.
- Until Duet takes the messages, nothing shows "typing", a DM is answered with the same note, and `/start`, `/mybots` and joining a group say it, as they do without a waker. A group itself only sees typing stop. Once Duet takes them, all of this ends by itself. There is no "back" message: the answer shows it. Other calls of Duet's (`progress`, for example) don't end it.
- After a restart the time counts from the next `WAKE`. If the waker doesn't come back, the alert comes after 5 minutes.
- Too early: Duet is busy with something else in its own chat for more than 90 s, which the server can't tell from a lost wake. Or the server restarts during a long answer: `in_hand` is only in memory.
- Too late, or never: a Duet that answers and ends its turn without asking for more is reported 15 minutes after its last call at the earliest. One that took a message and stopped isn't reported while no other message waits.

**The watchdog** also tells the owner once when neither the waker nor Duet has called for `CLOUD_WATCHDOG_DUET_S` (75 minutes) that the waker hasn't started, or, if it ran before, after `CLOUD_WATCHDOG_WAKER_S` (10 minutes) that Claude Duet stopped listening. Only a waker's call counts as "back and listening again": Duet reading its messages because the person wrote to it doesn't.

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

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. The person adds a custom connector at claude.ai/settings/connectors, with the address that `python3 -m server setup` printed (`<address>/mcp/<key>`). The server needs a public address. The rest is the same, the waker too.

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
            S-->>D: the held ANSWER block, with what arrived since
            D->>S: send · progress · skip
            D->>S: next_events
            S-->>D: NO ACTIONS (Duet ends its turn)
        else nothing (or handled in code)
            S-->>W: NO WAKE
        end
    end
    Note over S: a block Duet hasn't fetched after 90 s: the owner is told, once
    Note over S: after 5 min: WAKE again
```

## Measured (December 10, 2026)

On a real Duet channel: `next_events` held its full 50 s; two owner DMs were answered with no approval, 16 and 19 s from the Telegram message to the reply (the batch wait included).

## Session model

| | Claude Duet |
|---|---|
| Runs the bot | Duet itself, woken by a Claude Code waker session |
| Every chat | Duet answers every chat, with each chat's history from the server |
| Event in | waker: `wake_duet` → `send_message` (a wake signal only); Duet: `next_events` → `ANSWER` block |
| Reply out | `send`, `progress`, `skip`, `claim` |
| `/new` | clears the chat's history; the block says `NEW <key>` |
| `/stop` | a `STOP <key>` line in the next ANSWER block |
| `/status` | says Claude Duet answers every chat |
| Handing over | while Duet is listening, another session's `router_setup` answers `CHOOSE`, and the person moves the bot (or creates a new one) in the Switchboard manager bot. Usually each agent gets a bot of its own (`add_bot`) |
