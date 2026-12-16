# Platforms

Switchboard is hosted: Switchboard Cloud (`cloud/`) runs every bot, with its own copy of [`relay/`](../relay/README.md), and each agent platform plugs into it. Each platform has its own folder in `cloud/`, next to each messaging app's (`cloud/telegram/`, `cloud/whatsapp/`). Claude Duet and ChatGPT have no adapter of their own: they use `cloud/bot.py`'s tools, like Claude.

```
cloud/<id>/
  ARCHITECTURE.md    how it's wired: a diagram, the components, and the session model
  __init__.py        optional: the adapter, a class each bot creates (Grok Bot, Muse)
  prompts/           optional: the platform's prompt templates, rendered by relay/prompts.py
  avatar.py          optional: the bot's generated avatar, avatar(seed=None, size=512) -> PNG bytes
  *.py               optional: modules the adapter loads for each bot (an event sink, a CLI's commands)
```

The relay speaks to Telegram by default, or to WhatsApp agents ([docs/messaging-apps/whatsapp.md](../docs/messaging-apps/whatsapp.md)). Platforms don't change: they get the same events and call the same tools through `relay.messenger`, so a new platform works on both.

| Platform | How events reach the agent | Replies | Code |
|---|---|---|---|
| **Claude** (Claude Code on the web) | The bot's relay copy writes each event to `inbox.jsonl`. The bot's one session waits on the `next_events` connector tool, which returns `ANSWER` blocks (each chat's new events and recent history: `cloud/claude/wait.py`, `relay/router.py`, `relay/history.py`), and answers every chat itself. | the connector's `send`, `progress`, `skip`, `claim` | `cloud/bot.py`, `cloud/claude/wait.py`, `cloud/guides.py` (`ANSWER`, in `next_events`' description) |
| **Claude Duet** (Anthropic's proactive agent) | Like Claude, but Duet can't wait for messages: a Claude Code waker session waits on `wake_duet` and wakes Duet, which then calls `next_events` and answers the `ANSWER` block. | the same tools as Claude | `cloud/bot.py` (`wake_duet`), `cloud/guides.py` (`DUET` in `router_setup`'s description, `WAKER` in `wake_duet`'s) |
| **ChatGPT** (Work chats, Codex threads, Dot) | As for Claude, through the same connector. Work chats and Dot subscribe to the connector's `bot.message` **MCP event**, and each event wakes them in a new turn. A Codex thread can't subscribe, so it loops on `next_events` inside one turn, in waits of up to 90 s (ChatGPT ends a call at ~120 s), with no `CHECK_TIMEOUT`. Its chats name themselves (`chatgpt:<id>`). | the same tools as Claude | `cloud/events.py`, `cloud/bot.py` (`event_tick`, `CHATGPT_WAIT`), `cloud/guides.py` (`Setup (ChatGPT)`, `Loop (Codex)`, `Loop (Dot)`) |
| **GrokBot** (Grok Bot agents) | The cloud loads `sink.py` as the bot's event sink: it handles system events and `/status` itself, and POSTs the ANSWER block, signed, to the one webhook routine that answers every chat. | the connector's `send` tool | `cloud/grokbot/` (`__init__.py`, `sink.py`) |
| **Muse** (Meta's personal agent) | The cloud loads `sink.py` as the bot's event sink, which writes each event to the bot's lane (`spool.py`). The bot's one Muse hook asks the cloud's bell every 5 s, and wakes a worker that runs `SB take` and answers on Telegram itself. `SB` is `cloud/muse/sb.py`, which calls `POST /muse/<command>`; the cloud answers with its copy of `cli.py` and the relay's tools. | `SB send` (Muse has no MCP) | `cloud/muse/` (`__init__.py`, `sb.py`, `sink.py`, `spool.py`, `cli.py`) |

## Adding a new platform

Every platform plugs into the same relay, so a new agent needs a small adapter in the cloud. Look at `cloud/grokbot/__init__.py` and `cloud/muse/__init__.py`: each is a class the tenant creates per bot (`cloud/bot.py`).

1. **Sign-in.** The agent signs in to the cloud with OAuth, and its token is marked with its platform (`AGENTS` in `cloud/oauth.py`). The token's platform picks the tools and instructions the agent sees (`cloud/app.py`).
2. **Receive events.** Pick how events reach your agent:
   - **The agent can hold a connector call open** (like Claude and ChatGPT): it uses the `next_events` long poll. Keep the decisions in code, like `relay/router.py`, so the agent only makes the calls it's given.
   - **The agent is woken from outside** (like GrokBot): set the bot's event sink with `relay.events.set_emit(fn)` and POST each event to the agent.
   - **The agent can't be woken from outside** (like Muse): spool the events, and give the agent something it polls (Muse's bell).

   The event format is in [relay/README.md](../relay/README.md#event-format).
3. **Keep sessions per conversation.** Key = `<chat_id>` or `<chat_id>:<thread_id>`. Support the `command` events `new` (fresh context), `stop` (cancel work) and `status` (list sessions).
4. **Reply** with the relay's `send` tool (Markdown, `BUTTONS:`, `APPROVAL`, `EFFECT:` and `FILE:` blocks), and `progress` for long tasks. List the tools your agent gets in `Bot.tools()`. If your agent can't use MCP, give it commands over HTTP, like Muse's `POST /muse/<command>`.
5. **Identity.** Add your platform's display name to `PLATFORM_NAMES` in `relay/identity.py`, and the agent to `AGENT_PLATFORM` in `cloud/bot.py`. Add `cloud/<id>/avatar.py` with `avatar(seed=None, size=512)` returning PNG bytes, using the PNG helpers in `relay/avatar.py`, and keep it dependency-free. Without a generator, the bot shows a picture the adapter gives it (Grok Bot's mark, a Muse's own picture) and has no `/newavatar`.
6. **Prompts and docs.** Put each prompt in `cloud/<id>/prompts/` as a template (`relay/prompts.py` renders it; include `format_rules` for the reply format). Add a section for your agent to `cloud/SETUP.md`, the page agents read at `/setup.md`. Add `cloud/<id>/ARCHITECTURE.md` (a diagram, a components table, and a session-model table like the others).

Rules that every platform inherits from the relay: owner-only DMs, owner-added groups only, member rate limits, bot loop prevention, and never logging the token.
