# Platforms

Every platform folder has the same shape:

```
platforms/<id>/
  ARCHITECTURE.md    how it's wired: a diagram, the components, and the session model
  SETUP_PROMPT.md    a one-paste setup prompt (its code block is prompts/<the setup template>.md)
  prompts/           the platform's prompt templates, rendered by relay/prompts.py
  avatar.py          optional: the bot's generated avatar, avatar(seed=None, size=512) -> PNG bytes
  run/               the platform's own triggers, pollers and scripts
```

Everything shared lives in [`relay/`](../relay/README.md): the Telegram logic, the single poller, and the MCP server with the reply tools.

| Platform | How events reach the agent | Replies | `run/` |
|---|---|---|---|
| **Claude** (Claude Code on the web) | The MCP server (`relay/server.py`) polls inside the router session and writes `inbox.jsonl`. `run/wait.py` wakes the router with the exact tool calls to make, which forward events to one worker session per chat. | worker → router → `forward_worker_message` | `wait.py` |
| **GrokBot** (Grok Bot agents) | `run/poller.py` polls, handles system events and `/status` itself, and POSTs each event. A chat listed in `direct_routes.json` goes straight to that chat Bot's own webhook routine. Every other chat goes to the router routine, with a `route` that says what to do, until a direct route exists. | the MCP `send` tool (the server only replies), or `run/cli.py` | `install.sh`, `start.sh`, `stop.sh`, `update.sh`, `supervise.sh`, `poller.py`, `cli.py` |
| **Muse** (Meta's personal agent) | `run/poller.py` polls on the Muse's computer and writes each event to a spool file. Muse hooks (bash detectors Muse runs every 5 s, a fixed set of lanes) start a background worker that reads the events and the chat's recent history with `run/cli.py take` and answers on Telegram itself, posting nothing in the Muse app. The token is a Muse connection: the relay only sees a surrogate. | `run/cli.py send` (no stdio MCP on Muse) | `install.sh`, `start.sh`, `stop.sh`, `update.sh`, `supervise.sh`, `poller.py`, `spool.py`, `hook.sh`, `cli.py` |

## Adding a new platform

Every platform plugs into the same relay, so a new agent only needs a small adapter:

1. **Receive events.** Pick how events reach your agent, and put that code in `platforms/<id>/run/`:
   - **The agent stays running and speaks MCP** (like Claude): load `relay/server.py`, call `start_polling`, and wake the agent when `inbox.jsonl` grows (see Claude's `run/wait.py`). Keep the decisions in code, like `relay/router.py`, so the agent only makes the calls it's given.
   - **The agent is woken per event** (like GrokBot): run your own poller on the relay. Set an event sink with `relay.events.set_emit(fn)`, take the lock with `relay.poller.acquire_lock()`, and call `relay.poller.run()`. GrokBot's `run/poller.py` POSTs each event to a webhook.

   The event format is in [docs/REFERENCE.md](../docs/REFERENCE.md#event-format).
2. **Keep sessions per conversation.** Key = `<chat_id>` or `<chat_id>:<thread_id>`. Support the `command` events `new` (fresh context), `stop` (cancel work) and `status` (list sessions).
3. **Reply** with the MCP server's `send` tool (Markdown, `BUTTONS:`, `APPROVAL`, `EFFECT:` and `FILE:` blocks), and `progress` for long tasks. If your agent can't load MCP servers, add a CLI like GrokBot's `run/cli.py`.
4. **Identity.** Add your platform's display name to `PLATFORM_NAMES` in `relay/identity.py`. Users then set `RELAY_PLATFORM=<id>`. Add `platforms/<id>/avatar.py` with `avatar(seed=None, size=512)` returning PNG bytes, using the PNG helpers in `relay/avatar.py`, and keep it dependency-free. Without a generator, the bot uses the platform's own image (`RELAY_AVATAR`) and has no `/newavatar`.
5. **Prompts and docs.** Put each prompt in `prompts/` as a template (`relay/prompts.py` renders it; include `format_rules` for the reply format). Add `ARCHITECTURE.md` (a diagram, a components table, and a session-model table like the others) and `SETUP_PROMPT.md`, whose code block is the setup template exactly (a test checks it). Add a preflight check to `relay/doctor.py` if setup depends on anything.

Rules that every platform inherits from the relay: one poller per token, owner-only DMs, owner-added groups only, member rate limits, bot loop prevention, and never logging the token.
