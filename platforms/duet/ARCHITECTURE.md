# Claude Duet platform

## Architecture

Claude Duet is Anthropic's proactive agent. It runs on Claude, shares the Claude account's connectors (so it signs in to Switchboard like Claude does), and works in a main thread and channels. What sets it apart from Claude Code on the web: **Duet can't create sessions, and can't wait for messages**. So Duet answers every chat itself (the router's **solo mode**, `relay/router.py`), and a small Claude Code session, the **waker**, waits for Telegram and wakes Duet when messages arrive.

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · typing · inbox.jsonl"]
        answer["router.answer()<br/>events per chat + history/"]
        wake["wake_duet<br/>WAKE once per batch"]
    end
    subgraph code["Claude Code"]
        waker["the waker session<br/>wake_duet loop (270 s calls)"]
    end
    subgraph duet["Claude Duet"]
        main["Duet's chat"]
    end
    tg -- "webhook" --> relay --> answer
    waker -- "wake_duet" --> wake
    waker -- "send_message: new Telegram messages" --> main
    main -- "next_events (short)" --> answer
    main -- "forward_worker_message REPLY &lt;key&gt;" --> relay -- "Bot API" --> tg
```

**Setup.** Duet follows `/setup.md` section 6, or, when it can't fetch the page, the connector's own instructions, which lead to the same place: `router_setup` with `{"session_id": "duet", "agent": "duet"}`. That sets `solo` in `router.json`, points every route (the owner's DM first) at Duet itself, renames the bot Claude Duet (unless its owner named it), says "I'm ready", and replies "Duet mode is on". Everything after that is in `router_setup`'s description (`DUET` in [cloud/guides.py](../../cloud/guides.py)), so it holds when Duet never saw setup.md: Duet offers a Start card for the waker, whose first message (`SWITCHBOARD WAKER. Bot: @x. Claude Duet session: <id>.`) points it at `wake_duet`. One paste, in whatever chat the person is in, and no channel of its own: Duet never sits in a wait, so it doesn't block that chat.

**The waker.** A Claude Code session that loops on `wake_duet` (`WAKER` in guides.py). It finds Duet's project id once (`resolve_project_session` for each of the person's projects, keeping the one whose session is Duet's) and hands it to the server, which keeps it with the bot. `wake_duet` waits up to 270 s. When events arrive, the server turns them into Duet's `ANSWER` block itself and holds it; a batch that needs nothing (the bot added to a group, a group message not for the bot, `/status`) is handled in code and wakes no one. Otherwise it returns `WAKE {"bot","project"}` (again after `CLOUD_REWAKE_S`, 5 minutes, if Duet still hasn't fetched the block), never the messages; Duet's next `next_events` returns the held block at once. The waker then resolves the project's *current* session (Duet replaces its session every few hours; the project id stays) and `send_message`s it "Switchboard: new Telegram messages for @x. Call next_events." The person allows that once, on the first message ("Always allow" covers the project's later sessions too). `NOT_DUET` tells the waker to stop when Duet no longer runs the bot.

**Answering.** Woken, Duet calls `next_events` with a short wait and gets an `ANSWER` block instead of tool calls: per chat a `CHAT` line, its `HISTORY` (the last 20 messages, kept in the cloud under `history/`), and its `EVENT` lines. The block is only data: the rules are in `router_setup`'s description. (Off the cloud, as in the test harness, the rules from [prompts/answer.md](prompts/answer.md) come along in the block at most once an hour, `RELAY_SOLO_BRIEF_EVERY`.) Duet answers with the same messages a worker sends (`REPLY <key>`, `PROGRESS`, `SKIP`) through `forward_worker_message`, every reply joins the chat's history, and when `next_events` says `NO ACTIONS` Duet ends its turn. No loop and no self-scheduling: a Duet check can't book the next one, and each would post a message in the chat (seen live, December 13).

**The watchdog** counts the waker's calls as listening. Without a waker (the person skipped the Start card), Duet answers whenever the person talks to it, and the watchdog allows `CLOUD_WATCHDOG_DUET_S` (75 minutes) before it tells the owner.

**Approvals.** Duet sends without asking in the owner's own DM, which the ANSWER block marks `OWNER` (in a new channel Duet can't otherwise tell that the DM's sender is the person it works for). In a group, Duet's own rules may have it show the owner the reply first: that's Duet's policy, not Switchboard's.

## Measured (December 10, 2026)

On a real Duet channel: `next_events` held its full 50 s; two owner DMs were answered with no approval, 16 and 19 s from the Telegram message to the reply (the batch wait included).

## Session model

| | Claude | Claude Duet |
|---|---|---|
| Router | a Claude Code session | Duet itself, woken by a Claude Code waker session |
| One per chat | a worker session per chat or topic | none: Duet answers every chat, with each chat's history from the cloud |
| Event in | `next_events` → `send_message` → `EVENT <json>` | waker: `wake_duet` → `send_message` (a wake signal only); Duet: `next_events` → `ANSWER` block |
| Reply out | worker → `forward_worker_message` | Duet → `forward_worker_message` |
| `/new` | archive the worker | clear the chat's history |
| `/stop` | `interrupt_session` | a `STOP <key>` line in the next ANSWER block |
| `/status` | lists the sessions | says Claude Duet answers every chat |
| Handing over | `router_setup` from a new session | a Claude Code session's `router_setup` asks first while Duet is listening (`LIVE_ELSEWHERE`); with `take_over` it turns solo off, and each chat's next message starts a worker. Usually Duet and Claude Code each get a bot of their own (`add_bot`) |
