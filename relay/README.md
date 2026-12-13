# The relay (`relay/`)

Switchboard's messaging core, shared by every platform: all the Telegram (and WhatsApp) logic, the reply tools, and the Claude router's planner. Switchboard Cloud runs one copy of it per bot ([cloud/tenant.py](../cloud/tenant.py)) and exposes its tools through the cloud's MCP connector ([cloud/ARCHITECTURE.md](../cloud/ARCHITECTURE.md)). Stdlib only; never prints or logs the bot token. Each platform's own event sink and helpers live in `platforms/<id>/run/`.

| Module | What it does |
|---|---|
| `config.py` | Settings from the environment, and the state dir (`RELAY_STATE_DIR`, default: the repo; the cloud gives each bot its own). |
| `telegram.py` | The Telegram Bot API: replies (Rich Markdown with HTML and plain-text fallbacks, `BUTTONS:`, `APPROVAL`, `EFFECT:`, `FILE:`), edits, reactions, images, forum topics, the typing indicator and Thinking…. |
| `access.py` | Who may use the bot (`access.json`), member rate limits, bot-to-bot loop guards, and the group context buffer. |
| `identity.py` | The bot's name and avatar on first setup (a name its owner chose is kept). The generator is `platforms/<id>/avatar.py`, loaded through `avatar.py`. |
| `events.py` | Where events go: a sink the cloud sets for each bot. |
| `share.py` | Get your own: says how to get a Switchboard agent where people meet one that isn't theirs (profile text, group welcome and `/help`, a stranger's DM). `RELAY_SHARE=0` turns it off. |
| `handler.py` | One Telegram update in, events out: the owner claim, group membership (and group → supergroup migration), owner commands, smart mode, the event fields. |
| `server.py` | The tools: the reply tools for every platform, and the Claude router's tools. The cloud uses its tool functions and `TOOLS` list. |
| `router.py` | The Claude router's planner: turns a batch of events into the exact tool calls (`ACTIONS`) the router makes, and parses worker messages. |
| `state.py` | Routing state in code: `routes.json`, the GrokBot direct-route files, `router.json`, `migrated.json` (groups that became supergroups). Atomic writes, mode 600, under a lock; a broken file raises instead of being overwritten. |
| `format.py` | Repairs a reply before it's rendered: a literal `\n`, and items joined with ` • `. `hard_breaks()` keeps single newlines as line breaks in Rich Markdown. |
| `prompts.py` | Renders the prompt templates (`{{VAR}}` and `{{> include}}`, strict). `python3 -I relay/prompts.py <name> [VAR=value …]`. Shared pieces are in `templates/`, platform prompts in `platforms/<id>/prompts/`. |

How each platform uses it: see [platforms/README.md](../platforms/README.md).

## The tools (`server.py`)

Each bot's copy of `server.py` holds its tools: `FUNCS` (the functions) and `TOOLS` (their MCP schemas). The cloud lists them on its connector, minus `send_file` and `set_group_photo`, which need files in the router's own container (`HIDDEN` in `cloud/tenant.py`). It adds `next_events` and the account's `bots` and `add_bot` (`cloud/bots.py`), gives every bot's tool an optional `bot` argument (one connector may run several bots), and swaps in its own `fetch_image`, `fetch_file` and `router_setup`. A Grok Bot gets only the reply tools, plus its own routing tools (`cloud/grokbot.py`); a Muse reaches the same code through `POST /muse/<command>` (`cloud/muse.py`).

Events reach the router through `inbox.jsonl`: `event_sink` appends each event as one JSON line, and the cloud's `next_events` turns new ones into the router's tool calls with `platforms/claude/run/wait.py`.

### The test harness

The tests run the relay as a stdio MCP server with its own Telegram poller (`tests/harness/server.py` and `poller.py`), against a fake Telegram API. Switchboard Cloud doesn't use it. In that harness:

- It polls **only** after `start_polling`; otherwise it only replies and never calls `getUpdates`.
- Every poller takes an exclusive `flock` on `$RELAY_STATE_DIR/poll.lock` for as long as it polls, so only one can poll a state dir. If another poller already serves the bot, the server hides the router tools and refuses to poll.
- After 3 consecutive `409 Conflict` responses (30 s apart), polling stops, the lock is released, and a `{"status": "..."}` notice is delivered like an event.
- With `RELAY_EVENTS=channel`, events are pushed as Claude Code channel events instead of inbox lines.
- The token is never printed. Errors are redacted, stderr is redacted, any stray `print` is redirected to stderr, and stdout carries only the MCP protocol.

Settings: none are needed. All of them are in [docs/REFERENCE.md](../docs/REFERENCE.md#environment-variables).

### Tools

- `send(chat, text, buttons?, approval?, thread_id?, reply_to_message_id?, parse_mode?)`: a reply in the [reply format](../docs/REFERENCE.md#reply-format-the-send-tool), so worker replies pass through unchanged. `buttons` and `approval` are shortcuts for the `BUTTONS:` and `APPROVAL` lines. `chat` can be `<chat_id>:<thread_id>`; without a thread, it replies outside any topic if a request there is waiting, else in the topic of the oldest waiting request, else in the topic of the latest forwarded message. In groups, each reply answers one waiting request in its chat or topic and quotes it: `reply_to_message_id` if given, else the oldest one ([details](../docs/REFERENCE.md#reply-format-the-send-tool)). `parse_mode`: omit it for Rich Markdown, use `HTML` or `MarkdownV2` for classic, or `none` for plain text. It also clears any progress message and answers one pending request: the typing indicator and Thinking… stop once no request in that chat or topic is left.
- After `/stop` or the Stop button, `send`, `progress`, `send_file` and `forward_worker_message`'s `REPLY`/`PROGRESS` send nothing to that chat or topic until its next message (or `RELAY_STOP_TTL`), and return `dropped: the user stopped this task …` instead of an error, so the agent doesn't retry. `claim` of a message from before the stop returns `nothing pending`. See [Stop in docs/REFERENCE.md](../docs/REFERENCE.md#reply-format-the-send-tool).
- `edit(chat, message_id, text, buttons?, approval?, parse_mode?)`
- `react(chat, message_id, emoji)`: Telegram accepts only its fixed set of reaction emoji.
- `send_file(chat, path, caption?, thread_id?)`: hidden in the cloud as a tool (a Muse's `send-file` uses it). Images are sent as photos and everything else as documents (50 MB max). Like `send`, it answers (and quotes) the oldest waiting request in its chat or topic. It refuses files in the state dir other than `media/`, such as `access.json`.
- `set_group_photo(chat, path)`: sets a group's photo from a PNG or JPEG (SVG isn't accepted). It refuses relay state files. The cloud hides it as a tool, and calls it for a worker's `GROUPPHOTO` and a Muse's `group-photo`.
- `set_group_description(chat, text)`: sets a group's description (255 characters max).
- `progress(chat, text)`: in a private chat showing Thinking…, the placeholder's text; elsewhere one "⏳ …" message per chat or topic, edited in place, which the next `send` deletes.
- The Claude router's tools: `forward_worker_message(text)` (a worker's whole message: `REPLY` (optionally `claim=<message_id>` after the target)/`PROGRESS`/`CLAIM`/`SKIP`/`SUMMARY`/`GROUPPHOTO`/`GROUPDESC`, parsed in code; only chats with a route can be answered), `route_set(key, session_id, title?)`, `route_replace(old, new)`, `worker_lost(session_id, message?)`, `router_setup(session_id)` and `size_check(results)`. Each prints `ACTIONS` when the router has more calls to make. See [platforms/claude/ARCHITECTURE.md](../platforms/claude/ARCHITECTURE.md).
- `claim(chat, message_id)`: smart mode, when the agent will answer a `maybe_for_you` message (pass the event's `message_id`; without it, the latest pending one): it's handled like a mention from then on (👀, typing indicator, quoted reply). If `claim` wasn't called, `send` with `reply_to_message_id` claims that message, and `send`/`progress` otherwise claim the latest one in the same chat or topic received since the agent's last reply there, unless a request there is waiting for its reply. Messages left unanswered for 15 minutes are no longer claimed implicitly.

## Tests

```bash
env -u TELEGRAM_BOT_TOKEN python3 -m unittest discover -s tests -v
```

The tests never use a real token. They run against a fake Telegram HTTP server (`TELEGRAM_API_BASE`), with a fake token.

- `test_relay_mcp.py` covers the relay through the test harness's stdio MCP server (`tests/harness/`), as a subprocess: the handshake and tools, the relay's behaviour through it (owner claim and identity, group membership, access and rate limits, bot loop guards, rich messages, Thinking… and streaming, receipts, buttons and approvals, progress, owner commands, `/stop` dropping late replies, topics, group photo and description), the inbox mode with `start_polling`, the router's tools (`forward_worker_message` and the route tools), the poll lock, reply-only mode next to another poller, the 409 stop, token redaction, and the official MCP SDK client if `mcp` is installed (`pip install -r tests/requirements-dev.txt`).
- `test_avatar.py` covers the avatar loader and every platform's generator.
- `test_codified.py` covers what used to be prompt instructions and is now code: the reply formatter, the prompt templates (each renders; scripts and tools they name exist), the Claude router's planner and `wait.py`, the state files, the docs' env-var and command tables against the code, and that every state path the code uses is git-ignored and listed in the docs.
- `test_cloud*.py` cover Switchboard Cloud, with each bot's relay copy inside it.
