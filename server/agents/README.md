# Platforms

One server (`server/`) runs every bot on the shared [relay](../README.md), each with its own state, and each agent platform plugs into it. All of them work on the hosted service and on [a server of your own](../../docs/self-hosting.md), with the same code. The exception is Antigravity: it works on the hosted service only, because its script signs in there. Each platform has its own folder in `server/agents/`, as each messaging app has in `server/apps/` (`telegram/`, `whatsapp/`). Claude Duet, ChatGPT, Codex and Dots have no adapter of their own: they use `server/bot.py`'s tools, like Claude.

```
server/agents/<id>/
  ARCHITECTURE.md    how it's wired: a diagram, the components, and the session model; and what the person sees, for each interface
  SETUP.md           its lines on the setup page: "## Which agent" (its bullet), "## Connector" if it hosts one, "## Page" for a section of its own.
                     A heading that ends in ", self-hosted" takes its place on a self-hosted server's page (no sign-in there)
  __init__.py        optional: the adapter, a class each bot creates (Grok Bot, Grok Build, Antigravity, Muse)
  prompts/           optional: the platform's prompt templates, rendered by server/connector/prompts.py
  avatar.py          optional: the bot's generated avatar, avatar(seed=None, size=512) -> PNG bytes
  *.py               optional: modules the adapter adds to each bot's `R` (`R.add`: an event sink, a CLI's commands)
```

The relay speaks to Telegram by default, or to WhatsApp agents ([docs/messaging-apps/whatsapp.md](../../docs/messaging-apps/whatsapp.md)). Platforms don't change: they get the same events and call the same tools through `R.messenger`, so a new platform works on both.

| Platform | How events reach the agent | Replies | Code |
|---|---|---|---|
| **Claude Code** | The bot's relay writes each event to `inbox.jsonl`. The bot's one session waits on the `next_events` connector tool, which returns `ANSWER` blocks (each chat's new events and recent history: `server/agents/claude/wait.py`, `server/connector/router.py`, `server/connector/history.py`), and answers every chat itself. | the connector's `send`, `progress`, `skip`, `claim` | `server/bot.py`, `server/agents/claude/wait.py`, `server/connector/guides.py` (`ANSWER`, in `next_events`' description) |
| **Claude Duet** (Anthropic's proactive agent) | Like Claude, but Duet can't wait for messages: a Claude Code waker session waits on `wake_duet` and wakes Duet, which then calls `next_events` and answers the `ANSWER` block. | the same tools as Claude | `server/bot.py` (`wake_duet`), `server/connector/guides.py` (`DUET` in `router_setup`'s description, `WAKER` in `wake_duet`'s) |
| **ChatGPT** (Work chats) | As for Claude, through the same connector. The chat subscribes to the connector's `bot.inbox` **MCP event**, and each event wakes it in a new turn with the messages in it; after a reply, one `next_events` call stays open for up to 30 s. It names itself (`chatgpt:<id>`). | the same tools as Claude | `server/connector/mcp_events.py`, `server/bot.py` (`event_tick`), `server/connector/guides.py` (`Setup (ChatGPT)`, `Loop (Codex)`) |
| **Codex** (Codex threads in ChatGPT) | As for a Work chat, but a Codex thread can't subscribe to events, so it loops on `next_events` inside one turn, in waits of up to 90 s (ChatGPT ends a call at ~120 s), with no `CHECK_TIMEOUT`. Each answer tells it to go on (`KEEP_LISTENING`). It says it's Codex with `router_setup`'s `app: "codex"`. | the same tools as Claude | `server/bot.py` (`CHATGPT_WAIT`), `server/connector/guides.py` (`Loop (Codex)`) |
| **Dots** (ChatGPT's personal assistant) | As for a Work chat: MCP events wake it in its own chat, with the messages in them. The server knows it by its MCP client; the bot takes Dots' own name and picture. | the same tools as Claude | `server/bot.py` (`dot_picture`, `DOT_MISSED_S`), `server/connector/guides.py` (`Loop (Dots)`) |
| **Grok Bot** (xAI's AI teammate) | The adapter adds `sink.py` to the bot's `R` (`R.add`) as its event sink (`R.events.set_emit`): it handles system events and `/status` itself, and POSTs the ANSWER block, signed, to the one webhook routine that answers every chat. | the connector's `send` tool | `server/agents/grokbot/` (`__init__.py`, `sink.py`) |
| **Grok Build** | As for Claude, one chat runs the bot, but it waits in its own computer (the cloud's, or the person's): a command asks the bot's bell (`/grok-build/bell/<bell>`) until messages wait, then the chat takes them with `messages`. In the cloud, a timer of its own restarts it. | the connector's `send` tool | `server/agents/grokbuild/` (`__init__.py`) |
| **Antigravity** (Google's agent) | As for Grok Build, one chat runs the bot, and a command asks the bot's bell (`/antigravity/bell/<bell>`). The command's end wakes the chat. It runs only in a chat on the person's computer: a cloud chat's machine has a daily allowance of time. | the connector's `send` tool, through our script (`sb.py`): the chat needs no connector | `server/agents/antigravity/` (`__init__.py`, `sb.py`) |
| **Muse** (Meta's personal agent) | The adapter adds `sink.py` to the bot's `R` as its event sink, which writes each event to the bot's lane (`spool.py`). The bot's one Muse hook asks the server's bell every 5 s, and wakes a worker that runs `SB take` and answers on Telegram itself. `SB` is `server/agents/muse/sb.py`, which calls `POST /muse/<command>`; the server answers with `cli.py` and the relay's tools. | `SB send` (Muse has no MCP) | `server/agents/muse/` (`__init__.py`, `sb.py`, `sink.py`, `spool.py`, `cli.py`) |

## Adding a new platform

Every platform plugs into the same relay, so a new agent needs a small adapter on the server. Look at `server/agents/grokbot/__init__.py` and `server/agents/muse/__init__.py`: each is a class that every bot creates (`server/bot.py`).

1. **Who calls.** The caller's platform picks the tools and instructions the agent sees (`server/app.py`). There are two ways in, and a new agent needs both:
   - **A server of your own** has a key, and one agent, which its owner named at setup. Add the agent to `AGENTS` and `NAMES` in `server/selfhosted/folder.py`, its last step to `CONNECT` in `server/selfhosted/setup.py` (and to `ON_THIS_COMPUTER`, if it can run on the same computer), and its platform's name to `AGENT` in `server/selfhosted/start.py`.
   - **The hosted service** has a sign-in: the agent signs in with OAuth, and its token is marked with its platform (the sign-in's code isn't in this repo).
2. **Receive events.** Pick how events reach your agent:
   - **The agent can hold a connector call open** (like Claude and ChatGPT): it uses the `next_events` long poll. Keep the decisions in code, like `server/connector/router.py`, so the agent only makes the calls it's given.
   - **The agent is woken from outside** (like Grok Bot): set the bot's event sink with `R.events.set_emit(fn)` and POST each event to the agent.
   - **The agent can't be woken from outside** (like Muse): spool the events, and give the agent something it polls (Muse's bell).

   The event format is in [server/README.md](../README.md#event-format).
3. **Keep sessions per conversation.** Key = `<chat_id>` or `<chat_id>:<thread_id>`. Support the `command` events `new` (fresh context), `stop` (cancel work) and `status` (list sessions).
4. **Reply** with the relay's `send` tool (Markdown, `BUTTONS:`, `APPROVAL`, `EFFECT:` and `FILE:` blocks), and `progress` for long tasks. List the tools your agent gets in `Bot.tools()`. If your agent can't use MCP, give it commands over HTTP, like Muse's `POST /muse/<command>`.
5. **Identity.** Add your platform's display name to `PLATFORM_NAMES` in `server/apps/identity.py`, and the agent to `AGENT_PLATFORM` in `server/bot.py`. Add `server/agents/<id>/avatar.py` with `avatar(seed=None, size=512)` returning PNG bytes, using the PNG helpers in `server/agents/avatar.py`, and keep it dependency-free. Without a generator, the bot shows a picture the adapter gives it (Grok Bot's mark, a Muse's own picture) and has no `/newavatar`.
6. **Prompts and docs.** Put each prompt in `server/agents/<id>/prompts/` as a template (`server/connector/prompts.py` renders it; include `format_rules` for the reply format). Add `server/agents/<id>/SETUP.md`, your agent's lines on the page agents read at `/setup.md` (with its id in `AGENTS` in `server/connector/setup_page.py`; `server/connector/SETUP.md` holds what every agent shares). Under headings that end in `, self-hosted`, say how it connects with a key. Add `server/agents/<id>/ARCHITECTURE.md` (a diagram, a components table, and a session-model table like the others), with a "What the person sees" section like [Grok Build's](grokbuild/ARCHITECTURE.md#what-the-person-sees): every step and its exact words, for each place the agent runs and each app it opens in, what happens when it stops, and what nobody tested. What we write about the agent is based on it, so change it together with the texts it quotes.

Rules that every platform inherits from the relay: owner-only DMs, owner-added groups only, member rate limits, bot loop prevention, and never logging the token.
