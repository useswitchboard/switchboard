# The relay (`relay/`)

Switchboard's Telegram relay, shared by every platform: all the Telegram logic, the single poller, and an MCP server with the reply tools. Stdlib only; never prints or logs the bot token. Each platform's own triggers, pollers and scripts live in `platforms/<id>/run/`.

| Module | What it does |
|---|---|
| `config.py` | Settings from the environment, and the state dir (`RELAY_STATE_DIR`, default: the repo). |
| `telegram.py` | The Telegram Bot API: replies (Rich Markdown with HTML and plain-text fallbacks, `BUTTONS:`, `APPROVAL`, `EFFECT:`, `FILE:`), edits, reactions, images, forum topics, the typing indicator and Thinking…. |
| `access.py` | Who may use the bot (`access.json`), member rate limits, bot-to-bot loop guards, and the group context buffer. |
| `identity.py` | The bot's name and avatar on first setup. The generator is `platforms/<id>/avatar.py`, loaded through `avatar.py`. |
| `events.py` | Where events go: a sink the platform's poller or the MCP server sets. |
| `share.py` | Get your own: says how to get a Switchboard agent where people meet one that isn't theirs (profile text, group welcome and `/help`, a stranger's DM). `RELAY_SHARE=0` turns it off. |
| `handler.py` | One Telegram update in, events out: the owner claim, group membership (and group → supergroup migration), owner commands, smart mode, the event fields. |
| `poller.py` | The single `getUpdates` loop, with the poll lock and the 409 backoff. |
| `server.py` | The MCP server: the reply tools for every platform, and the Claude router's poller and tools. |
| `router.py` | The Claude router's planner: turns a batch of events into the exact tool calls (`ACTIONS`) the router makes, and parses worker messages. |
| `state.py` | Routing state in code: `routes.json`, the GrokBot direct-route files, `router.json`, `migrated.json` (groups that became supergroups). Atomic writes, mode 600, under a lock; a broken file raises instead of being overwritten. `python3 -I relay/state.py export` / `import` move the router state to another environment. |
| `format.py` | Repairs a reply before it's rendered: a literal `\n`, and items joined with ` • `. `hard_breaks()` keeps single newlines as line breaks in Rich Markdown. |
| `prompts.py` | Renders the prompt templates (`{{VAR}}` and `{{> include}}`, strict). `python3 -I relay/prompts.py <name> [VAR=value …]`. Shared pieces are in `templates/`, platform prompts in `platforms/<id>/prompts/`. |
| `doctor.py` | Preflight checks for setup: `python3 -I relay/doctor.py router` or `grokbot`. Prints one word last: `OK`, `NEEDS_TOKEN`, `BAD_TOKEN`, `NO_NETWORK`, `POLLER_BUSY`, `NEEDS_WEBHOOK` or `NEEDS_AVATAR`. |
| `render_svg.js` | Renders an SVG to a PNG (for `set_group_photo`). |

How each platform uses it: see [platforms/README.md](../platforms/README.md).

## The MCP server (`server.py`)

Any MCP host starts it as a local (stdio) server: `python3 -I relay/server.py`. The repo's `.mcp.json` does this for Claude Code, and `.claude/settings.json` enables it.

- **Reply tools** for every platform (below).
- **Polling** only after `start_polling`. Each event then goes to `inbox.jsonl` as one JSON line, and the Claude router's `wait.py` turns it into tool calls.

### Why inbox.jsonl and not channel push

The server can also push events straight into the session as Claude Code **channel** events (`RELAY_EVENTS=channel`). Channels are a research preview: they need the `--dangerously-load-development-channels` flag and an **interactive** session. Claude Code on the web starts Claude Code itself, so neither is possible there and pushed events would be silently dropped. That's why the default is `inbox.jsonl` + `wait.py`, which works everywhere. Use channel mode only for a router in an interactive local session started with that flag:

```bash
claude --dangerously-load-development-channels server:telegram-relay
```

with `RELAY_EVENTS=channel` in the server's environment. In channel mode, don't run `wait.py`: `RELAY_DOWN` arrives as a `kind="status"` event instead.

### Settings

None are needed. All of them, including the server's own `RELAY_EVENTS`, are in [docs/REFERENCE.md](../docs/REFERENCE.md#environment-variables).

### Safety: one poller

- The server polls **only** after `start_polling`. Otherwise it only replies and never calls `getUpdates`, so other sessions that load it (for example, to develop the repo) never poll.
- Every poller (the server, or GrokBot's `run/poller.py`) takes an exclusive `flock` on `$RELAY_STATE_DIR/poll.lock` for as long as it polls, so only one can poll a state dir. `wait.py` has the router call `start_polling` when nothing holds it.
- If another poller already serves the bot (a poller process with the same token, or any process holding the lock), the server hides `start_polling` and refuses to poll. That's how GrokBot uses it, with no settings.
- After 3 consecutive `409 Conflict` responses (30 s apart), polling stops, the lock is released, and a status notice is posted. `wait.py` then tells the router, which calls `start_polling` again once the other poller is gone.
- It polls with `allowed_updates=[]`, Telegram's default set, which includes `my_chat_member`.
- The token is never printed. Errors are redacted, stderr is redacted, any stray `print` is redirected to stderr, and stdout carries only the MCP protocol.

### Inbox events

Each line in `inbox.jsonl` is one event ([docs/REFERENCE.md](../docs/REFERENCE.md#event-format)). Poller notices (errors for over 2 minutes, recovery, a blocked lock, a 409 stop) are lines of the form `{"status": "..."}`.

### Channel events (`RELAY_EVENTS=channel` only)

In channel mode, each event reaches Claude as a `<channel source="telegram-relay" ...>` tag instead of an `inbox.jsonl` line. The body is the event's `text` (or a short readable line for commands and system events), and its other fields become string attributes. Two are added:

- `kind`: `message`, `button` (including `[approval] …` taps), `command`, `pairing`, `owner_claimed`, `group_added`, `group_removed`, `group_migrated`, or `status` (poller notices).
- `message_id`: the triggering message, for `react` and `reply_to_message_id`.

### Tools

- `start_polling()`: makes this server the bot's single poller. The Claude router calls it at setup and on `RELAY_DOWN`. It returns `polling`, `already polling`, or why it can't poll. It's hidden when another poller already serves the bot (GrokBot's).
- `send(chat, text, buttons?, approval?, thread_id?, reply_to_message_id?, parse_mode?)`: a reply in the [reply format](../docs/REFERENCE.md#reply-format-the-send-tool), so worker replies pass through unchanged. `buttons` and `approval` are shortcuts for the `BUTTONS:` and `APPROVAL` lines. `chat` can be `<chat_id>:<thread_id>`; without a thread, it replies outside any topic if a request there is waiting, else in the topic of the oldest waiting request, else in the topic of the latest forwarded message. In groups, each reply answers one waiting request in its chat or topic and quotes it: `reply_to_message_id` if given, else the oldest one ([details](../docs/REFERENCE.md#reply-format-the-send-tool)). `parse_mode`: omit it for Rich Markdown, use `HTML` or `MarkdownV2` for classic, or `none` for plain text. It also clears any progress message and answers one pending request: the typing indicator and Thinking… stop once no request in that chat or topic is left.
- After `/stop` or the Stop button, `send`, `progress`, `send_file` and `forward_worker_message`'s `REPLY`/`PROGRESS` send nothing to that chat or topic until its next message (or `RELAY_STOP_TTL`), and return `dropped: the user stopped this task …` instead of an error, so the agent doesn't retry. `claim` of a message from before the stop returns `nothing pending`. See [Stop in docs/REFERENCE.md](../docs/REFERENCE.md#reply-format-the-send-tool).
- `edit(chat, message_id, text, buttons?, approval?, parse_mode?)`
- `react(chat, message_id, emoji)`: Telegram accepts only its fixed set of reaction emoji.
- `send_file(chat, path, caption?, thread_id?)`: images are sent as photos and everything else as documents (50 MB max). Like `send`, it answers (and quotes) the oldest waiting request in its chat or topic. It refuses files in the state dir other than `media/`, such as `access.json`.
- `set_group_photo(chat, path)`: sets a group's photo from a PNG/JPEG, or an SVG rendered to 512×512 with `relay/render_svg.js` (Node and Playwright). It refuses relay state files.
- `set_group_description(chat, text)`: sets a group's description (255 characters max).
- `progress(chat, text)`: in a private chat showing Thinking…, the placeholder's text; elsewhere one "⏳ …" message per chat or topic, edited in place, which the next `send` deletes.
- The Claude router's tools, hidden when another poller serves the bot: `forward_worker_message(text)` (a worker's whole message: `REPLY` (optionally `claim=<message_id>` after the target)/`PROGRESS`/`CLAIM`/`SKIP`/`SUMMARY`/`GROUPPHOTO`/`GROUPDESC`, parsed in code; only chats with a route can be answered), `route_set(key, session_id, title?)`, `route_replace(old, new)`, `worker_lost(session_id, message?)`, `router_setup(session_id, notify_session_id?)` and `size_check(results)`. Each prints `ACTIONS` when the router has more calls to make. See [platforms/claude/ARCHITECTURE.md](../platforms/claude/ARCHITECTURE.md).
- `claim(chat, message_id)`: smart mode, when the agent will answer a `maybe_for_you` message (pass the event's `message_id`; without it, the latest pending one): it's handled like a mention from then on (👀, typing indicator, quoted reply). If `claim` wasn't called, `send` with `reply_to_message_id` claims that message, and `send`/`progress` otherwise claim the latest one in the same chat or topic received since the agent's last reply there, unless a request there is waiting for its reply. Messages left unanswered for 15 minutes are no longer claimed implicitly.

## Tests

```bash
env -u TELEGRAM_BOT_TOKEN python3 -m unittest discover -s tests -v
```

The tests never use a real token. They run against a fake Telegram HTTP server (`TELEGRAM_API_BASE`), with a fake token.

- `test_relay_mcp.py` covers the MCP server as a subprocess: the handshake and tools, the relay's behaviour through it (owner claim and identity, group membership, access and rate limits, bot loop guards, rich messages, Thinking… and streaming, receipts, buttons and approvals, progress, owner commands, `/stop` dropping late replies, topics, group photo and description), the inbox mode with `start_polling` and `wait.py`, the router's tools (`forward_worker_message` and the route tools), the poll lock, reply-only mode next to another poller, the 409 stop, token redaction, and the official MCP SDK client if `mcp` is installed (`pip install -r tests/requirements-dev.txt`).
- `test_grokbot_run.py` covers GrokBot's `run/poller.py` and `run/cli.py`, and pins the exact event JSON for messages, buttons, approvals, commands, the Stop button, membership and pairing. It also covers the bookkeeping the poller does in code (system events, group cleanup, `/status`, the setup notices, the `route` field and the HANDOFF block), the CLI's routing commands, the supervisor and install scripts, and direct routes: a listed chat is posted to its own webhook, and unknown chats and a bad route stay on the router.
- `test_avatar.py` covers the avatar loader and every platform's generator.
- `test_codified.py` covers what used to be prompt instructions and is now code: the reply formatter, the prompt templates (each renders; each setup page shows its template exactly; scripts and tools they name exist), the Claude router's planner and `wait.py`, the state files and export/import, the doctor, the docs' env-var and command tables against the code, and that every state path the code uses is git-ignored and listed in the docs.
