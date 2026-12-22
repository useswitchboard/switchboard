# Platforms

Switchboard is hosted: one server (`server/`) runs every bot on the shared [relay](../README.md), each with its own state, and each agent platform plugs into it. Each platform has its own folder in `server/agents/`, as each messaging app has in `server/apps/` (`telegram/`, `whatsapp/`). Claude Duet, ChatGPT, Codex and Dots have no adapter of their own: they use `server/bot.py`'s tools, like Claude.

```
server/agents/<id>/
  ARCHITECTURE.md    how it's wired: a diagram, the components, and the session model
  SETUP.md           its lines on the setup page: "## Which agent" (its bullet), "## Connector" if it hosts one, "## Page" for a section of its own
  __init__.py        optional: the adapter, a class each bot creates (Grok Bot, Muse)
  prompts/           optional: the platform's prompt templates, rendered by server/connector/prompts.py
  avatar.py          optional: the bot's generated avatar, avatar(seed=None, size=512) -> PNG bytes
  *.py               optional: modules the adapter adds to each bot's `R` (`R.add`: an event sink, a CLI's commands)
```

The relay speaks to Telegram by default, or to WhatsApp agents ([docs/messaging-apps/whatsapp.md](../../docs/messaging-apps/whatsapp.md)). Platforms don't change: they get the same events and call the same tools through `R.messenger`, so a new platform works on both.

| Platform | How events reach the agent | Replies | Code |
|---|---|---|---|
| **Claude** (Claude Code on the web) | The bot's relay writes each event to `inbox.jsonl`. The bot's one session waits on the `next_events` connector tool, which returns `ANSWER` blocks (each chat's new events and recent history: `server/agents/claude/wait.py`, `server/connector/router.py`, `server/connector/history.py`), and answers every chat itself. | the connector's `send`, `progress`, `skip`, `claim` | `server/bot.py`, `server/agents/claude/wait.py`, `server/connector/guides.py` (`ANSWER`, in `next_events`' description) |
| **Claude Duet** (Anthropic's proactive agent) | Like Claude, but Duet can't wait for messages: a Claude Code waker session waits on `wake_duet` and wakes Duet, which then calls `next_events` and answers the `ANSWER` block. | the same tools as Claude | `server/bot.py` (`wake_duet`), `server/connector/guides.py` (`DUET` in `router_setup`'s description, `WAKER` in `wake_duet`'s) |
| **ChatGPT** (Work chats) | As for Claude, through the same connector. The chat subscribes to the connector's `bot.message` **MCP event**, and each event wakes it in a new turn; `next_events` returns at once. It names itself (`chatgpt:<id>`). | the same tools as Claude | `server/connector/mcp_events.py`, `server/bot.py` (`event_tick`), `server/connector/guides.py` (`Setup (ChatGPT)`, `Loop (Codex)`) |
| **Codex** (Codex threads in ChatGPT) | As for a Work chat, but a Codex thread can't subscribe to events, so it loops on `next_events` inside one turn, in waits of up to 90 s (ChatGPT ends a call at ~120 s), with no `CHECK_TIMEOUT`. It says it's Codex with `router_setup`'s `app: "codex"`. | the same tools as Claude | `server/bot.py` (`CHATGPT_WAIT`), `server/connector/guides.py` (`Loop (Codex)`) |
| **Dots** (ChatGPT's personal assistant) | As for a Work chat: MCP events wake it in its own chat, and its `next_events` always returns at once. The server knows it by its MCP client; the bot takes Dots' own name and picture. | the same tools as Claude | `server/bot.py` (`dot_picture`, `DOT_MISSED_S`), `server/connector/guides.py` (`Loop (Dots)`) |
| **GrokBot** (Grok Bot agents) | The adapter adds `sink.py` to the bot's `R` (`R.add`) as its event sink (`R.events.set_emit`): it handles system events and `/status` itself, and POSTs the ANSWER block, signed, to the one webhook routine that answers every chat. | the connector's `send` tool | `server/agents/grokbot/` (`__init__.py`, `sink.py`) |
| **Muse** (Meta's personal agent) | The adapter adds `sink.py` to the bot's `R` as its event sink, which writes each event to the bot's lane (`spool.py`). The bot's one Muse hook asks the cloud's bell every 5 s, and wakes a worker that runs `SB take` and answers on Telegram itself. `SB` is `server/agents/muse/sb.py`, which calls `POST /muse/<command>`; the cloud answers with `cli.py` and the relay's tools. | `SB send` (Muse has no MCP) | `server/agents/muse/` (`__init__.py`, `sb.py`, `sink.py`, `spool.py`, `cli.py`) |

## How agents wake

An agent must notice a message without a person prompting it. There are three ways, best first. For a new platform, use push if it supports it, and long polling if it doesn't: no agent uses tasks today (see below).

| | How it works | Who uses it | Model calls while idle |
|---|---|---|---|
| **1. Push** | Switchboard calls the agent when a message arrives: an MCP event, or a POST to the agent's webhook. | MCP events: ChatGPT Work chats, Dots. Webhook: Grok Bot. | None |
| **2. MCP tasks** | `next_events` returns a task at once and the agent's turn ends. The agent's client polls the task, and wakes the agent when it completes. | None today | 2 or 3 per renewal |
| **3. Long polling** | The agent holds a `next_events` call open, and calls again when it ends. | Claude Code (270 s calls), Codex (90 s at most), Claude Duet through its waker (a Claude Code session) | 1 per call, or 2 or 3 when the call runs over 120 s in Claude Code |

Muse polls too, but outside the model: a hook on its computer asks the bell, and wakes a worker only when there are messages.

**Why no agent uses tasks.** Claude Duet was tried on them without a waker (December 22, branch `duet-mcp-tasks`). It renewed 55 s tasks cleanly for about 1 h 37 min. Then its client called `next_events` without task support, and after three ordinary waits Duet stopped listening, with nothing to start it again. In an earlier run, a finished task was not collected for about 23 minutes. An agent on tasks needs a backup that starts it again.

**Tasks or long polling?** For the same wait, both cost about the same. Tasks aren't cut by a tool timeout, recover from a server restart, and leave the session free from the first second. A long poll blocks it: Claude Code moves a call to the background only after 120 s, and until then what the person types waits. Typed 20 s into a wait, a question was answered after 105 s with a long poll, and after 1.3 s with a task.

How long a task may wait depends on who polls it:

- **Claude Code on a person's computer** polls a task itself, every second, however long the task has run (measured to 12 minutes).
- **In Anthropic's cloud** (Claude Duet, claude.ai/code) a poller does it: every ~1.3 s for about the first minute, then every ~10 s, then every ~30 s after ten minutes. A longer task is cheaper but notices a message later.

Measured on December 22 with Claude Code 2.1.354 (Sonnet, a ~40k-token context) against this server and a fake Telegram, 12 idle minutes and 8 messages for each row:

| Wait | Model calls per idle hour | Idle cost per hour, in input tokens* | Message to reply on a computer | Extra delay in the cloud** | Session blocked while it waits |
|---|---|---|---|---|---|
| Long poll, 270 s | 33 | 156k | 5.8 s | none | first 120 s of each call |
| Long poll, 50 s (the cloud's default 60 s timeout) | 70 | 322k | 5.7 s | none | always |
| Task, 55 s | 132 | 648k | 5.8 s | 0.7 s on average, 1.3 s at most | no |
| Task, 270 s | 33 | 148k | 6.3 s | 4 s on average, 10 s at most | no |
| Task, 25 min | about 5 (estimated) | about 27k (estimated) | 5.8 s | 11 s on average, 30 s at most | no |

About 4.4 s of each reply is the relay waiting for the sender to finish (`RELAY_BATCH_SECS`).

\* Weighted by price: a cached token counts 0.1, a token written to the cache 2, an output token 5. It grows with the session's context.
\*\* Calculated from the poll gaps measured in a claude.ai/code session, for a message at a random moment. Not timed with messages.

## Adding a new platform

Every platform plugs into the same relay, so a new agent needs a small adapter in the cloud. Look at `server/agents/grokbot/__init__.py` and `server/agents/muse/__init__.py`: each is a class the tenant creates per bot (`server/bot.py`).

1. **Sign-in.** The agent signs in to the cloud with OAuth, and its token is marked with its platform (`AGENTS` in `server/account/oauth.py`). The token's platform picks the tools and instructions the agent sees (`server/app.py`).
2. **Receive events.** Pick how events reach your agent:
   - **The agent can hold a connector call open** (like Claude and ChatGPT): it uses the `next_events` long poll. Keep the decisions in code, like `server/connector/router.py`, so the agent only makes the calls it's given.
   - **The agent is woken from outside** (like GrokBot): set the bot's event sink with `R.events.set_emit(fn)` and POST each event to the agent.
   - **The agent can't be woken from outside** (like Muse): spool the events, and give the agent something it polls (Muse's bell).

   The event format is in [server/README.md](../README.md#event-format).
3. **Keep sessions per conversation.** Key = `<chat_id>` or `<chat_id>:<thread_id>`. Support the `command` events `new` (fresh context), `stop` (cancel work) and `status` (list sessions).
4. **Reply** with the relay's `send` tool (Markdown, `BUTTONS:`, `APPROVAL`, `EFFECT:` and `FILE:` blocks), and `progress` for long tasks. List the tools your agent gets in `Bot.tools()`. If your agent can't use MCP, give it commands over HTTP, like Muse's `POST /muse/<command>`.
5. **Identity.** Add your platform's display name to `PLATFORM_NAMES` in `server/apps/identity.py`, and the agent to `AGENT_PLATFORM` in `server/bot.py`. Add `server/agents/<id>/avatar.py` with `avatar(seed=None, size=512)` returning PNG bytes, using the PNG helpers in `server/agents/avatar.py`, and keep it dependency-free. Without a generator, the bot shows a picture the adapter gives it (Grok Bot's mark, a Muse's own picture) and has no `/newavatar`.
6. **Prompts and docs.** Put each prompt in `server/agents/<id>/prompts/` as a template (`server/connector/prompts.py` renders it; include `format_rules` for the reply format). Add `server/agents/<id>/SETUP.md`, your agent's lines on the page agents read at `/setup.md` (with its id in `AGENTS` in `server/connector/setup_page.py`; `server/connector/SETUP.md` holds what every agent shares). Add `server/agents/<id>/ARCHITECTURE.md` (a diagram, a components table, and a session-model table like the others).

Rules that every platform inherits from the relay: owner-only DMs, owner-added groups only, member rate limits, bot loop prevention, and never logging the token.
