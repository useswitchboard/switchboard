# Claude Duet platform

## Architecture

Claude Duet is Anthropic's proactive agent. It runs on Claude, shares the Claude account's connectors (so it signs in to Switchboard like Claude does), and works in **channels**. What sets it apart from Claude Code on the web: **a Duet channel can't create sessions**. So Duet can't hand each chat to a worker session. It is the router *and* the one who answers, from one channel. That is the router's **solo mode** (`relay/router.py`).

```mermaid
flowchart TB
    tg["Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · typing · inbox.jsonl"]
        answer["router.answer()<br/>events per chat + history/"]
    end
    subgraph duet["Claude Duet"]
        ch["the Switchboard channel<br/>next_events loop"]
        rt["hourly routine<br/>Resume the Switchboard loop"]
    end
    tg -- "webhook" --> relay --> answer
    ch -- "next_events (50 s calls)" --> answer
    ch -- "forward_worker_message REPLY &lt;key&gt;" --> relay -- "Bot API" --> tg
    rt -. "wakes" .-> ch
```

**Setup.** Duet reads `/setup.md` like any agent; its section 6 has it call `router_setup` with `{"session_id": "duet", "agent": "duet"}`. That sets `solo` in `router.json`, points every route (the owner's DM first) at the router itself, says "I'm ready" at once, and replies "Duet mode is on". Duet's answering rules are in `router_setup`'s description (`DUET` in [cloud/guides.py](../../cloud/guides.py)), which builds on the workers' brief.

**The loop.** `next_events` works as it does for Claude (`CHECK_TIMEOUT`, then 50 s calls, because Duet's `MCP_TOOL_TIMEOUT` is 60000), but when events arrive it returns an `ANSWER` block instead of tool calls: per chat a `CHAT` line, its `HISTORY` (the last 20 messages, kept in the cloud under `history/`), and its `EVENT` lines. The block is only data: when Duet replaces a channel's session, the new session reads the rules again from `router_setup`'s description. (Off the cloud, as in the test harness, the rules from [prompts/answer.md](prompts/answer.md) come along in the block at most once an hour, `RELAY_SOLO_BRIEF_EVERY`.) Duet answers with the same messages a worker sends (`REPLY <key>`, `PROGRESS`, `SKIP`) through `forward_worker_message`, and every reply joins the chat's history.

**Staying awake.** Nothing outside Duet can wake it: no webhook, and a connector event doesn't. It wakes for its own scheduled messages and routines (at most hourly). So the channel keeps a `next_events` call open, schedules a one-off message to itself 2 minutes ahead before a turn would end without one (the rule is in `router_setup`'s description, so it holds after setup.md is long gone), and an hourly routine restarts the loop after Duet replaces the session. The watchdog allows for that gap (`CLOUD_WATCHDOG_DUET_S`, 75 minutes) before it tells the owner.

**Approvals.** Duet sends without asking in the owner's own DM, which the ANSWER block marks `OWNER` (in a new channel Duet can't otherwise tell that the DM's sender is the person it works for). In a group, Duet's own rules may have it show the owner the reply first: that's Duet's policy, not Switchboard's.

## Measured (December 10, 2026)

On a real Duet channel: `next_events` held its full 50 s; two owner DMs were answered with no approval, 16 and 19 s from the Telegram message to the reply (the batch wait included).

## Session model

| | Claude | Claude Duet |
|---|---|---|
| Router | a Claude Code session | a Duet channel |
| One per chat | a worker session per chat or topic | none: the channel answers every chat, with each chat's history from the cloud |
| Event in | `next_events` → `send_message` → `EVENT <json>` | `next_events` → `ANSWER` block |
| Reply out | worker → `forward_worker_message` | the channel → `forward_worker_message` |
| `/new` | archive the worker | clear the chat's history |
| `/stop` | `interrupt_session` | a `STOP <key>` line in the next ANSWER block |
| `/status` | lists the sessions | says Claude Duet answers every chat |
| Handing over | `router_setup` from a new session | a Claude Code session's `router_setup` asks first while Duet is listening (`LIVE_ELSEWHERE`); with `take_over` it turns solo off, and each chat's next message starts a worker. Usually Duet and Claude Code each get a bot of their own (`add_bot`) |
