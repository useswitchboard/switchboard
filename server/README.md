# The relay

Switchboard's messaging core, shared by every platform, on the hosted service and on [a server of your own](../docs/self-hosting.md): each messaging app's logic (Telegram, WhatsApp), the reply tools, and the Claude router's planner. One copy serves every bot: each has its own `R` ([relay.py](relay.py)), and the server ([bot.py](bot.py), [ARCHITECTURE.md](ARCHITECTURE.md)) exposes its tools through the MCP connector. Stdlib only; never prints or logs the bot token. Paths below are under `server/`; each platform's event sink and helpers are in `agents/<id>/`.

| Module | What it does |
|---|---|
| `relay.py` | One bot's relay, `R`: each module for this bot (`R.access`, `R.handler`…), with the bot's own settings and state. The relay's functions that need the bot take `R` first. |
| `selfhosted/start.py`, `selfhosted/setup.py`, `selfhosted/folder.py` | The self-hosted server: its start, `python3 -m server`, its setup, `python3 -m server setup`, and the folder that setup writes and the start reads. [How it works](#the-self-hosted-server-selfhosted). |
| `config.py` | Settings: the relay's own from the environment, and each bot's (`settings()`: its state dir, messaging app and token). `HOSTED` is the hosted server's address, written only here: a server's own links and texts take `CLOUD_PUBLIC_URL`. |
| `reports.py` | What happened, said in one place: the core calls it (a message came in or went out, a bot's log line, a step of someone's onboarding, Telegram can't be reached), and so does the web server, `app.py` (a setup page was read, an app connected, a tool call ended). Neither calls the analytics or the plugins for these. A report holds named fields, never a request's headers. Whoever starts the server says who listens; with nobody, a report does nothing. |
| `outage.py` | The one message that tells a bot's owner that its agent stopped: when it's a new one, and when the last one is edited ([ARCHITECTURE.md](ARCHITECTURE.md#one-message-per-outage)). |
| `bigfiles.py` | Files on their way through the server, in pieces: a Muse's upload to disk, the form that sends it to Telegram, downloads, and a file in the answer to an agent. |
| `apps/telegram/api.py` | The Telegram Bot API: replies (Rich Markdown with HTML and plain-text fallbacks, `BUTTONS:`, `APPROVAL`, `EFFECT:`, `FILE:`), edits, reactions, images, forum topics, the typing indicator and Thinking…, and the outbox for replies that can't reach Telegram. |
| `apps/telegram/poll.py` | Telegram messages by polling (`getUpdates`), for a server with no public address: a bot made with `arrive="poll"` uses it instead of the webhook. [How it works](#telegram-by-polling-appstelegrampollpy). |
| `apps/telegram/connect.py` | How a call to Telegram connects: it gives up after a few seconds, tries once more, and its error names every address tried. |
| `apps/telegram/reach.py` | Whether the server reaches Telegram right now, for every bot at once: one log line and report when calls stop getting through, one when they get through again. |
| `apps/whatsapp/api.py` | The WhatsApp Agent Platform: replies (Markdown turned into WhatsApp's, split into WhatsApp-sized messages), numbered choices for buttons and approvals, reactions, files, typing. |
| `apps/replies.py` | What every app's replies share: `FILE:` blocks, the queue of messages a reply quotes, pending and typing markers, the `/stop` flag that drops late output, image squaring. |
| `apps/access.py` | Who may use the bot (`access.json`), member rate limits, bot-to-bot loop guards, and the group context buffer. |
| `apps/identity.py` | The bot's name and avatar on first setup and when its agent changes. A name its owner chose always stays; an agent's own name (a Muse's, a Grok Bot's, Dots') replaces only ours. The generator is `agents/<id>/avatar.py`, loaded through `agents/avatar.py`. |
| `apps/events.py` | Where events go: a sink the server sets for each bot. Also the last file ids its agent was given, to tell an id it copied wrong from a failure of ours. |
| `apps/share.py` | Get your own: says how to get a Switchboard agent where people meet one that isn't theirs (profile text, group welcome and `/help`, a stranger's DM). `RELAY_SHARE=0` turns it off. |
| `apps/telegram/handler.py` | One Telegram update in, events out: the owner claim, group membership (and group → supergroup migration), owner commands, smart mode, the event fields. |
| `apps/whatsapp/handler.py` | WhatsApp in: one long-poll loop per agent key, each message turned into the same events as Telegram's. |
| `apps/format.py` | Repairs a reply before it's rendered: a literal `\n`, and items joined with ` • `. `hard_breaks()` keeps single newlines as line breaks in Rich Markdown. |
| `apps/whatsapp/format.py` | Markdown into WhatsApp's formatting, and a reply split into WhatsApp-sized messages. |
| `connector/tools.py` | The tools: the reply tools for every platform, and the Claude router's tools. The server uses its tool functions and `TOOLS` list. |
| `connector/bot_tools.py` | The tools about the bots themselves, `bots` and `add_bot`, the `bot` argument every other tool takes, the `llm_model` argument every tool takes, and which bot a call is for: the one it names, else the one its session used last, else the only one. What the two tools answer comes from the server's start: `hosted/account/bots.py` on the hosted server, `selfhosted/start.py` on one of your own. |
| `connector/router.py` | The Claude session's view of a batch of events: the `ANSWER` block (each chat's `CHAT` line, history and events, and the commands), which chats the session may answer, and where that session is, in words. |
| `connector/history.py` | Each chat's recent conversation, for the `ANSWER` block. Not kept for a Grok Bot that answers from its own conversation. |
| `connector/prompts.py` | Renders the prompt templates (`{{VAR}}` and `{{> include}}`, strict). `python3 -I server/connector/prompts.py <name> [VAR=value …]`. Shared pieces are in `connector/templates/`, platform prompts in `agents/<id>/prompts/`. |
| `storage/state.py` | Routing state in code: `routes.json`, `router.json`, `migrated.json` (groups that became supergroups). Atomic writes, mode 600, under a lock; a broken file raises instead of being overwritten. |

How each platform uses it: see [server/agents/README.md](agents/README.md).

## The tools (`connector/tools.py`)

Each bot's `R.tools` holds its tools: `FUNCS` (the functions) and `TOOLS` (their MCP schemas). The server lists them on its connector, minus `send_file` and `set_group_photo`, which need files in the router's own container (`HIDDEN` in `server/bot.py`). It adds `next_events`, and swaps in its own `fetch_image`, `fetch_file` and `router_setup`. `server/app.py` hands each bot it starts the account's side (`extra_tools` and `extra_args` in `server/bot.py`): the tools `bots` and `add_bot`, and an optional `bot` argument on every tool of the bot (one connector may run several bots). A bot that is handed nothing lists only its own tools. In the tool list, every tool also takes an optional `llm_model`; the web server takes it out of each call before a tool sees it (`list_step` and `call_step` in `server/app.py`). A Grok Bot gets only the reply tools, plus its own routing tools (`server/agents/grokbot/__init__.py`); a Muse reaches the same code through `POST /muse/<command>` (`server/agents/muse/__init__.py`).

Events reach the router through `inbox.jsonl`: `event_sink` appends each event as one JSON line, and `next_events` turns new ones into the router's tool calls with `server/agents/claude/wait.py`. Once an event is handed over, its line becomes `{}` (`inbox_forget`): the file keeps no messages the agent already has, and `done`, the count of read lines, still fits.

### The test harness

The tests run the relay as a stdio MCP server with its own Telegram poller (`tests/harness/mcp_server.py` and `poller.py`), against a fake Telegram API. No server uses it. In that harness:

- It polls **only** after `start_polling`; otherwise it only replies and never calls `getUpdates`.
- Every poller takes an exclusive `flock` on `$RELAY_STATE_DIR/poll.lock` for as long as it polls, so only one can poll a state dir. If another poller already serves the bot, the server hides the router tools and refuses to poll.
- After 3 consecutive `409 Conflict` responses (30 s apart), polling stops, the lock is released, and a `{"status": "..."}` notice is delivered like an event.
- With `RELAY_EVENTS=channel`, events are pushed as Claude Code channel events instead of inbox lines.
- The token is never printed. Errors are redacted, stderr is redacted, any stray `print` is redirected to stderr, and stdout carries only the MCP protocol.

Settings: none are needed. All of them are [below](#environment-variables).

### Tools

- `send(chat, text, buttons?, approval?, thread_id?, reply_to_message_id?, parse_mode?)`: a reply in the [reply format](#reply-format-the-send-tool). `buttons` and `approval` are shortcuts for the `BUTTONS:` and `APPROVAL` lines. `chat` can be `<chat_id>:<thread_id>`; without a thread, it replies outside any topic if a request there is waiting, else in the topic of the oldest waiting request, else in the topic of the latest forwarded message. In groups, each reply answers one waiting request in its chat or topic and quotes it: `reply_to_message_id` if given, else the oldest one ([details](#reply-format-the-send-tool)). `parse_mode`: omit it for Rich Markdown, use `HTML` or `MarkdownV2` for classic, or `none` for plain text. It also clears any progress message and answers the messages that the agent was handed ([Activity](#reply-format-the-send-tool)): the typing indicator and Thinking… stop once no request in that chat or topic is left.
- After `/stop` or the Stop button, `send`, `progress` and `send_file` send nothing to that chat or topic until its next message (or `RELAY_STOP_TTL`), and return `dropped: the user stopped this task …` instead of an error, so the agent doesn't retry. `claim` of a message from before the stop returns `nothing pending`. See **Stop** under [Reply format](#reply-format-the-send-tool).
- `edit(chat, message_id, text, buttons?, approval?, parse_mode?)`: a text over Telegram's 4,096 characters changes nothing, and the error says so.
- `react(chat, message_id, emoji)`: Telegram accepts only its fixed set of reaction emoji. When it refuses one, the error lists them.
- `send_file(chat, path, caption?, thread_id?)`: not listed as a tool (a Muse's `send-file` uses it). Images are sent as photos (or as a document, when Telegram refuses one as a photo, such as a very wide or tall one) and everything else as documents (50 MB max). A caption over 1,024 characters comes after the file, as messages. Like `send`, it answers (and quotes) the oldest waiting request in its chat or topic. It refuses files in the state dir other than `media/`, such as `access.json`.
- `set_group_photo(chat, path)`: sets a group's photo from a PNG or JPEG (SVG isn't accepted). It refuses relay state files. The connector offers it as `set_group_photo(chat, png_base64)` (the picture itself: a session can't pass a path on the server), and calls it for a Muse's `group-photo`.
- `set_group_description(chat, text)`: sets a group's description (255 characters max).
- `progress(chat, text)`: in a private chat showing Thinking…, the placeholder's text; elsewhere one "⏳ …" message per chat or topic, edited in place, which the next `send` deletes.
- The Claude session's tools: `skip(chat)` (no reply is coming: stops the typing indicator), `claim(chat, message_id)` (smart mode: 👀, typing, and the reply quotes the message) and `router_setup(session_id, agent?)`. A Claude session may answer only chats that reached its bot. See [server/agents/claude/ARCHITECTURE.md](agents/claude/ARCHITECTURE.md).
- `claim(chat, message_id)`: smart mode, when the agent will answer a `maybe_for_you` message (pass the event's `message_id`; without it, the latest pending one): it's handled like a mention from then on (👀, typing indicator, quoted reply). If `claim` wasn't called, `send` with `reply_to_message_id` claims that message, and `send`/`progress` otherwise claim the latest one in the same chat or topic received since the agent's last reply there, unless a request there is waiting for its reply. Messages left unanswered for 15 minutes are no longer claimed implicitly.

## Telegram by polling (`apps/telegram/poll.py`)

Telegram calls the hosted server for each message (a webhook), and that is the default. A server that Telegram can't call asks for its messages instead: `TelegramBot(…, arrive="poll")`, which `app.py` passes on from its `TELEGRAM` setting. Everything after a message arrives is the same code, `TelegramBot.take_update`.

- The bot's webhook is removed first, because Telegram refuses `getUpdates` while one is set. The bot never sets one, also not after a new token: polling goes on with the new token from the same place.
- By webhook, Telegram sends an update again when its call ended before the answer. `handled.json` in the bot's state folder holds the last 200 updates that are done with, for a day, so the agent doesn't get one twice. One that couldn't be delivered isn't in it.
- A question with buttons gets one answer: the first tap that reaches the agent. `answered.json` in the bot's state folder holds the last 200 of them, so a later tap (a quick double tap, or buttons that stayed because Telegram couldn't be reached) isn't handed over, and removes buttons that stayed. When the agent puts new buttons on the message (the `edit` tool), it's a new question.
- `poll.json` in the bot's state folder holds the place: the first update not handled yet, written after each one. A restart goes on from there. A process killed in the moment between handling an update and writing that gets this one update again. A place older than 3 days isn't used: Telegram keeps an update for a day, and after a week without any it numbers a bot's updates anew.
- An update that can't be delivered to the agent is tried again after 5 s, and the ones after it wait, so nothing is lost or out of order.
- An exclusive `flock` on `poll.lock` in the state folder lets one server on the computer poll the bot. A second one's `start()` raises `poll.Taken` before it does anything to the bot.
- When Telegram answers 409 (another program polls the bot, or set a webhook for it), polling stops, the log says so once, and it's tried again every 30 s.
- `stop()` waits for the update being handled (10 s at most) and begins no other. Then the next server can have the bot. A call still open at Telegram ends by itself within 15 s, and what it brings stays with Telegram.
- The token is in every address of the Bot API, so the log gets only what Telegram answered or the kind of error, never the error's own text.

## The self-hosted server (`selfhosted/`)

```bash
python3 -m server setup    # once: the messaging app, the bot's token or key, the agent, the server's address
python3 -m server          # at port 8765, or $PORT
```

One person's one bot, on Telegram or WhatsApp, on their own computer or server. The guide for that person is [docs/self-hosting.md](../docs/self-hosting.md); this is how it works. There is no sign-in, database or analytics: whoever has the key may call, messages come by polling, and everything is kept in one folder. The rest is the hosted server's code, so the tools, the guides and the messages are the same ([ARCHITECTURE.md](ARCHITECTURE.md#the-web-server-and-the-hosted-side)).

**Setup** (`selfhosted/setup.py`) asks for the messaging app, the bot's token (it isn't shown, and Telegram is asked whose it is), the agent and the public address. Claude Code and Grok Build need no address when they run on the same computer; in the cloud they do, and so does every other agent. It makes the key and the claim code itself, writes `config.json`, and says what to do next: open the claim link, start the server, and connect the agent. Only that last step shows the key.

- Run again, it's the same questions, and Enter keeps an answer. The bot's owner and chats aren't in `config.json`, so they stay.
- The key stays too, unless the new agent is in another app: then the last agent must not get in. The claim code stays unless it's another bot.
- `python3 -m server setup --new-key` changes the key only. The old one works until the server starts again.
- Stopped half way, or when Telegram or WhatsApp can't be reached, it changes nothing.
- With the other messaging app, the last bot's token or key is taken out of `config.json`. Its chats stay in `state/`.

**On WhatsApp**, setup asks for the agent's API key instead, and checks it as the hosted server's page does (`apps/whatsapp/onboard.py`). Only WhatsApp knows which agent a key is for, so setup then waits for the person to say hi to the agent: the message names it. The server answers that hi when it starts, and whoever wrote it owns the agent. There is no claim link: only the person who made the agent can write to it. A Muse can't run a WhatsApp agent, so it isn't offered.

**The folder** is `~/.switchboard`, or `SWITCHBOARD_HOME`:

| File | What it holds |
|---|---|
| `config.json` | What setup writes. It holds secrets, so its mode is 600: the server doesn't use one that other people on the computer can read. |
| `state/` | What the server keeps while it runs, for its owner only: the bot's [state files](#state-files) in `bots/<bot id>/`, ChatGPT's subscriptions in `_cloud/`. The server makes it. A restart goes on from there. |

| In `config.json` | |
|---|---|
| `agent` | Which agent runs the bot: `claude`, `duet`, `chatgpt`, `codex`, `dot`, `grokbot`, `grokbuild` or `muse`. When it's changed to an agent of another app, the next start lets the last one go. The bot's owner stays. |
| `token` | Telegram: the bot's token from @BotFather. |
| `key` | The key: letters, digits, `-` and `_`, 32 or more. A new one ends what the old one had, ChatGPT's events too. |
| `claim` | Telegram: the claim code, 16 to 58 of the same characters. |
| `whatsapp`, `secret` | WhatsApp: the agent's key, sealed (`storage/keybox.py`), and what seals it. Setup makes a new secret with each key. Whoever can read this file can open the key: the seal keeps it out of copies of `state/`, searches and logs. |
| `bot`, `since` | WhatsApp: the bot's id, `wa<agent id>`, and when the key was given. Messages from before that aren't answered. |
| `address` | The server's public address, `https://…` with nothing after the host, or `""`. |

Without a folder that it can use, the server says why in one line and stops. It also stops when another server on the computer already runs the bot, and when Telegram or WhatsApp refuses the token or key as it starts. When they can't be reached, it goes on trying. A WhatsApp key that's refused later is logged, and kept until setup gets another.

**The key.** An agent's connector is at `<address>/mcp/<key>`. Any other key, and `/mcp` without one, answer like an address that doesn't exist (404). A Muse calls `/muse/<command>` with the key as its Bearer token, and gets a 401 without it. The key is taken out of the address before anything else sees the request, so no log line, error or report holds it. The setup pages are open to everyone and only say where it goes.

**The setup pages.** `/setup.md` is for the server's one agent: `selfhosted/SETUP.md`, with that agent's lines from `agents/<agent>/SETUP.md`. There, a heading that ends in `, self-hosted` takes the place of the one without it (`connector/setup_page.py`). `/setup-muse.md` is `agents/muse/prompts/own_setup.md`, which shares all but the connection step with the hosted one, `cloud_setup.md`. The start hands both to the web server (`hand_in`).

**The owner.** A new Telegram bot belongs to nobody, and answers nobody. Whoever opens `https://t.me/<bot>?start=claim_<claim>` first owns it, and the code does nothing after that. Then the owner decides who else may use the bot, as always.

**The address.** The server listens on this computer only (`127.0.0.1`). `$PORT` is the one way to choose another port than 8765. Set it for setup too, or the address that setup prints has the wrong one. With it set, as hosting services do, the server listens for everyone, not only this computer. An agent on the same computer reaches it at `http://localhost:<port>`. An agent that runs somewhere else needs a public address, such as a tunnel's, in `address`: the links that the server gives out are made from it. What the server sends out, ChatGPT's events and the wake-ups of a Grok Bot routine, works without one.

## Tests

```bash
python3 tests/run.py   # the test files in parallel, each in a process of its own
```

The tests never use a real token. They run against a fake Telegram HTTP server (`TELEGRAM_API_BASE`), with a fake token. They start a server with a key and one bot ([CONTRIBUTING.md](../CONTRIBUTING.md#writing-a-test)).

- `test_relay_mcp.py` covers the relay through the test harness's stdio MCP server (`tests/harness/`), as a subprocess: the handshake and tools, the relay's behaviour through it (owner claim and identity, group membership, access and rate limits, bot loop guards, rich messages, Thinking… and streaming, receipts, buttons and approvals, progress, owner commands, `/stop` dropping late replies, topics, group photo and description), the inbox mode with `start_polling`, the router's tools (`forward_worker_message` and the route tools), the poll lock, reply-only mode next to another poller, the 409 stop, token redaction, and the official MCP SDK client if `mcp` is installed (`pip install -r tests/requirements-dev.txt`).
- `test_avatar.py` covers the avatar loader and every platform's generator.
- `test_codified.py` covers what used to be prompt instructions and is now code: the reply formatter, the prompt templates (each renders; scripts and tools they name exist), the Claude router's planner and `wait.py`, the state files, the docs' env-var and command tables against the code, and that every state path the code uses is git-ignored and listed in the docs.
- `test_duet.py`, `test_chatgpt.py`, `test_grokbot.py`, `test_grokbuild.py` and `test_muse.py` cover each agent, and `test_events.py`, `test_listening.py`, `test_missed_wake.py`, `test_busy_dots.py`, `test_watchdog.py`, `test_outage.py`, `test_telegram_polling.py` and `test_limits.py` what they share, on the self-hosted server in the test's own process (`OwnBot` in `setups.py`).
- `test_outside*.py` run the server as its own process and use it over HTTP only (`outside.py`): what agents and apps get from it is what `tests/data/outside/` records ([CONTRIBUTING.md](../CONTRIBUTING.md#when-a-safety-test-fails)).
- `test_bot_tools.py` starts a bot with nothing handed in: it lists its own tools, and no `bots`, `add_bot` or `bot`. `test_which_bot.py` covers which bot a call is for.
- `test_owner_notices.py` covers what a bot's owner is told when they never opened its chat: every notice goes another way, and no code sends to the owner without one.
- `test_accounts.py` runs the web server (`app.py`) with small stand-ins for `accounts` and `saving`: one caller, one bot, no sign-in, no database.
- `test_selfhosted.py` covers the self-hosted server: each agent sets its bot up and answers, before and after a restart; who gets in; who becomes the owner; and that nothing says the key or the token. `test_outside_selfhosted.py` compares what its agents get with the hosted server's record. `test_selfhosted_setup.py` covers the setup command, that the server starts from what it wrote, and each agent's setup page. `test_selfhosted_whatsapp.py` covers setup and a server on WhatsApp, and `test_outside_selfhosted_whatsapp.py` what differs there from outside. They write its folder with `own_folder` and `own_whatsapp` in `setups.py`.
- `test_border.py` keeps the hosted service's code out: there is no `server/hosted/`, nothing in the repo imports it, and the server's code names no PostHog, Neon or Render. `tests/data/border.json` lists the places left, and there are none.
- `test_reports.py` covers `reports.py`: a listener that fails is logged and skipped, and the message still reaches the agent, a setup page is still served, an app still connects and a tool still answers; what those last three reports hold; that a message is reported as delivered only once the agent's side took it, as undelivered with the reason each time it didn't, and as handled when the agent's side dealt with it itself (a `/status` the server answers, an edit that changed nothing); and that setting the bot's picture is reported. `test_reports_outbound.py`: every request a bot makes to Telegram or WhatsApp is reported with its answer, also one that's refused or gets none.

# Reference

The relay's files, settings and formats. What the owner sees on each app: [docs/messaging-apps/](../docs/messaging-apps).

## State files

The runtime state lives in the repo folder, or in `RELAY_STATE_DIR` (on a server, each bot's own folder), and is git-ignored: `access.json`, `routes.json` (route key → `{"id", "name"}`), `migrated.json` (basic groups that became supergroups: old chat id → new), `answered.json` (the last questions with buttons that have their answer), `router.json` (the session that runs the bot, whether it's Claude Duet, or that Grok Bot's routine does), `history/` (each chat's recent conversation, handed to the bot's agent), `settings.json` (what Telegram has of the bot's own settings, so a start doesn't send it again: bot-to-bot mode, and a mark of each command menu), `state.lock`, `muse/` (Muse's event spool: the lanes, the waiting events per lane, the last ones taken, each chat's recent history, and its on/off marker; see [server/agents/muse/ARCHITECTURE.md](agents/muse/ARCHITECTURE.md)), `inbox.jsonl`, `done`, `context.json`, `held.json` (other bots' messages that wait to reach the agent), `share.json` (whether the profile text was set, and which strangers were told how to get their own bot this week), `media/`, `avatar.png` (your own bot picture, if you saved one), `name.txt` (your own bot name, if you saved one: Muse saves its own), `typing/`, `thinking/`, `stopped/`, `quote/`, `thread/`, `maybemsg/` and `progress/`. The per-conversation ones are keyed `<chat_id>` or `<chat_id>:<thread_id>`: `typing/` (how many requests are waiting), `quote/` (the waiting group messages to quote, oldest first) `progress/` (the ⏳ message) and `stopped/` (when `/stop` or Stop last dropped that conversation's work). Per chat: `thinking/` (a DM's placeholder), `maybemsg/` (smart-mode messages not yet claimed, with their topic) and `thread/` (the topic of the latest forwarded message, the fallback described under [Replies](#reply-format-the-send-tool)).

## access.json (auto-created)

| key | default | meaning |
|---|---|---|
| `owner`, `allowFrom` | on the hosted server, the bot's creator, set as soon as the bot starts; on a server of your own, whoever opened the claim link | Telegram user IDs allowed in DMs. |
| `coowners` | `[]` | Telegram user IDs with owner powers **in groups**: owner commands, settings, approvals, and no rate limit. DMs stay with the owner. |
| `approvers` | `[]` | Extra Telegram user IDs whose taps on owner-only **APPROVAL** buttons count. Owner commands and DMs stay owner-only. |
| `allowGroupMembers` | `true` | Anyone in an owner-added group can use the bot by mention or reply. |
| `allowAllBots` | `true` | Any bot in a group can talk to yours, capped by `RELAY_BOT_MAX`. Set it to `false` to use `botAllow` (`{"<chat_id>": ["bot_username"]}`) instead. |
| `groups` | auto | Groups the owner added the bot to. |
| `bot_id`, `identity_set` | auto | Which bot this state belongs to, and whether its name and avatar were set (on the first DM). If the token later belongs to a different bot, the relay gives that bot the name and avatar too, keeping the owner. |

## Environment variables

The relay's own settings. You don't set any of them. The server gives each bot its token or WhatsApp keys, its state dir, its app and its agent (`Relay(...)` in `server/relay.py`, from `server/bot.py`), so `TELEGRAM_BOT_TOKEN`, `RELAY_MESSENGER`, `WHATSAPP_AGENT_KEYS`, `RELAY_STATE_DIR` and `TELEGRAM_BOT_USERNAME` are read only when the relay runs on its own (`Relay.from_env()`, the test harness), and the server sets each bot's platform and picture on its `R` (`R.identity.platform`, `own_avatar`, `set_avatar` in `server/apps/telegram/bot.py`) rather than through `RELAY_PLATFORM` and `RELAY_AVATAR`; its name follows the platform, or `name.txt`. The others apply to every bot and keep their defaults. The server's own variables are in [ARCHITECTURE.md](ARCHITECTURE.md#running-it).

| variable | meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The bot's token. The hosted server fetches it from Telegram (`getManagedBotToken`) and never stores it; a server of your own has it in `config.json`. Never print or commit it. |
| `RELAY_MESSENGER` | `telegram` or `whatsapp`, required (no default): the messenger the relay talks to. WhatsApp uses the [Agent Platform](../docs/messaging-apps/whatsapp.md), with `WHATSAPP_AGENT_KEYS` instead of `TELEGRAM_BOT_TOKEN`. |
| `WHATSAPP_AGENT_KEYS`, `WHATSAPP_AGENT_KEY` | WhatsApp only. The API key of the WhatsApp agent (the one pasted on the sign-in page); on the hosted server a tenant holds one agent, comma-separated only while a new key replaces an old one. `WHATSAPP_AGENT_KEY` takes a single one. Never print or commit them. |
| `WHATSAPP_API_BASE` | WhatsApp only, tests: the API's base URL. Default `https://api.whatsapp.com`. |
| `TELEGRAM_BOT_USERNAME` | Optional. The bot's username without `@`; if it's not set, it is looked up with `getMe`. |
| `RELAY_PLATFORM` | `claude`, `grokbot` (`grok` also works), `grokbuild`, `muse`, `chatgpt`… No default: unset, the relay answers for no agent yet, and the bot's name is "Switchboard". The server sets each bot's on its `R` once an agent connects. Sets the first-setup name ("Claude", "GrokBot", "Muse"…) and which `server/agents/<id>/avatar.py` generates the avatar. |
| `RELAY_BOT_NAME` | Overrides the first-setup name. Without it, `name.txt` in the state dir (Muse writes its own name there), else the platform's name. |
| `RELAY_SHARE` | Default `1`. Says how to get a Switchboard agent where people meet one that isn't theirs: the bot's profile text (only while the owner hasn't written their own), one line under the group welcome and the group `/help`, and one reply, at most once a week, to someone who DMs a bot that only talks to its owner. Set it to `0` to turn all of these off. See `server/apps/share.py`. |
| `RELAY_AVATAR` | Path to the platform's own avatar image (PNG; other formats need Pillow). Default: `avatar.png` in the relay's state dir, if it exists. GrokBot always uses its own picture this way. It's fitted to Telegram's circular crop before it's set (see `fit_to_circle()` in `server/agents/avatar.py`), if it's at most 1024×1024 pixels: a larger picture is set as it is. If it's not set, an avatar is generated. |
| `RELAY_MEMBER_RATE` | Messages per hour per non-owner group member. Default 20. Over the limit, the member gets one polite notice, and later messages only reach the agent as `context`. |
| `RELAY_STOP_TTL` | How long a `/stop` (or Stop) keeps dropping the agent's late replies in that chat or topic when no new message arrives there. Default 1800 (seconds). |
| `RELAY_TYPING_TTL` | How long the typing indicator and the Thinking… placeholder stay up with no activity (no new request or progress update) while a request is still unanswered. They end at once when Telegram says the bot can't write there any more, as after a block. Claude Duet, Dots and a ChatGPT chat on events also have this long from their last call, while they're at work, before the owner is told that they didn't pick up new messages. Default 900 (seconds). |
| `RELAY_BOT_MIN_INTERVAL`, `RELAY_BOT_IDLE`, `RELAY_BOT_TIMEOUT` | Bot-to-bot loop prevention, as Telegram requires. It holds messages back and loses none. A bot's message that comes within `RELAY_BOT_MIN_INTERVAL` (default 5 s) of its last one reaches the agent when that time is over, and so does its edit of a message, in its last version; the same text twice within that time is one message. After `RELAY_BOT_MAX` in a row, or the same text 5 times in 10 minutes, messages wait until a person writes in the group (with `/stop` or `/new` they become context instead). `RELAY_BOT_IDLE` seconds (default 300) without a message let through end the exchange too, so a bot answering a request long after the last one gets through. `RELAY_BOT_TIMEOUT`: also end an exchange after this many seconds; default 0, off. At most 20 messages wait per group (`held.json`), older ones become context. All of this is only for bot messages addressed to this bot (an @mention, a reply to it, or `/send@<bot>`); others just go to the `RELAY_CONTEXT` buffer. |
| `RELAY_CONTEXT`, `RELAY_CONTEXT_CHARS` | Default 50 and 20000. In groups, the bot quietly keeps the last messages that weren't addressed to it, this many and this many characters in all, and passes them along as `context` with the next message that is. When older ones didn't fit, the first line says how many. One message is cut at 8,000 characters, and says so (a quoted message, `reply_to`, too). Untriggered messages still never get a reply. Set `RELAY_CONTEXT` to `0` to turn this off. |
| `RELAY_ALBUM_SECS` | Default 1. Agents that use `next_events` (Claude, Claude Duet, ChatGPT, Codex, Dots) get a message as soon as it arrives. Only when it's likely one of several the app sent together (an album's photo, a forwarded message, a long text Telegram split, a photo or video on WhatsApp) does `server/agents/claude/wait.py` first wait until this many seconds pass without another, 5 s at most. A message that comes within 5 s after that is answered together with it (`sent_together` in `server/bot.py`). |
| `RELAY_TIME_SCALE` | Tests only. Default `1`. Multiplies the relay's fixed waits (a supergroup join's welcome hold, the typing refresh, delivery retries); the test suite sets `0.1`. |
| `RELAY_BOT_MAX` | Most consecutive bot messages addressed to this bot per group before a human posts again. Default 50. The next ones wait for that. |
| `RELAY_STATE_DIR` | Where state files live. Default: the repo folder. The server gives each bot its own. |
| `RELAY_CA_BUNDLE` | CA file for proxied environments. Default: `/root/.ccr/ca-bundle.crt` if it exists. |
| `TELEGRAM_API_BASE` | Bot API base URL. Default `https://api.telegram.org`. Only the tests change it, to point at a fake API. |

Telegram sends each bot's updates to the hosted server by webhook (`server/apps/telegram/bot.py`). A server of your own [polls for them](#telegram-by-polling-appstelegrampollpy).

Each Bot API call has 5 s to connect to each of Telegram's addresses and 5 s for the TLS handshake (`CONNECT_TIMEOUT` in `server/apps/telegram/connect.py`). A connection that doesn't open is tried once more, right away. That is safe because nothing was sent yet: once the request may have been sent, `connect.py` never tries again. A file is the exception: when Telegram takes nothing of it for 20 s (`UPLOAD_STALL`), it's sent once more on a new connection, since Telegram can't post a file it has only a part of. If both tries fail, the error names every address tried. After connecting, the call gives up after 20 s per step (`CALL_TIMEOUT` in `server/apps/telegram/api.py`; 30 s for a message, `SEND_TIMEOUT`, and 120 s for the answer to a file). When a call never reaches Telegram (no route, refused, DNS, or a TLS handshake that times out: `server.config.no_network`), an agent's reply isn't lost and isn't retried as HTML and plain text: if nothing of it went out, it waits in the bot's outbox, and the `send` tool tells the agent it's queued and not to send it again. Replies sent while the outbox has some wait behind them, so they go out in order. The outbox tries every 15 s and sends them once Telegram answers; a reply for work the user stopped meanwhile is dropped, and so is one still waiting after an hour (logged). The outbox lives in memory, so a restart loses it. The relay's own notices aren't queued. A message goes out in another format only when Telegram refuses it. When the request went out and no clear answer came (a timeout, a cut connection, or an error from 500 up), the message may be in the chat, and Telegram has no way to look. An agent's message then goes out once more, since twice is better than not at all. If that isn't confirmed either, the agent is told that it may have arrived, and not to send it again. The relay's own notices, status messages and edits go out once. A message confirmed after more than 10 s is logged with the time it took (`Telegram confirmed a message after …`). When Telegram asks for a wait (429), an agent's message goes out once more after it, if it's 30 s at most (`WAIT_MAX`); after a longer one, the agent gets the error. `server/apps/telegram/reach.py` logs one `Telegram unreachable: …` line when calls stop getting through and one `Telegram reachable again after …` line when they do (PostHog: `sb_telegram_unreachable`, `sb_telegram_reachable`), and the 10-minute deleted-bot check stops at the first bot it can't check.

## Event format

Each event is one JSON object: a line in Claude's `inbox.jsonl`, or the `event` in GrokBot's webhook body.

| Event | Fields |
|---|---|
| **Message** | `chat_id`, `from` (full name, `@username`, and `[bot]` for bots), `message_id` (the message's Telegram id: pass it as `reply_to_message_id` to quote it, or to `react`, `edit` or `claim`), `text`. Optional: `reply_to` (quoted text, up to 500 chars), `image` (a small copy, as a local file path in the poller's container) and `image_file_id` (the photo's Telegram id: the `fetch_image` tool downloads it full size in any session, which is how an agent in its own container sees photos). For any other file (a PDF, text, audio, voice note, video): `file_id`, `file_name`, `file_type` (MIME) and `file_size`; the `fetch_file` tool downloads it. Telegram doesn't let bots download files over 20 MB, so those come with `file_note` instead of `file_id`. A file with no caption has the text `[file: <name>]`. In groups also `group`, `user_id`, `thread_id` and `topic` (forum topics), `context` (recent messages not addressed to the bot, as "Name: text"), and `bots` (the other bots seen in the group, as `@username`: to address one, mention it by that). |
| **WhatsApp** (`RELAY_MESSENGER=whatsapp`) | The same events, plus `messenger: "whatsapp"` and the message's `message_id` (a `wamid…` string). `chat_id` is the agent's numeric id (each agent is one chat, so one session), and `from` the person's WhatsApp name. Media ids are WhatsApp media ids: `image_file_id` for photos and stickers, `file_id` for audio, video and documents (a voice note also has `voice: true`); `fetch_image` / `fetch_file` download them. `reply_to` is the quoted message's text. A numbered choice answered with its number arrives as `[button] <option>`, a yes/no approval as `[approval] ✅ Approve` / `❌ Deny` with `by_owner: true`, and a reaction to the agent's last reply as `[reaction] <emoji>`. No groups, topics, smart mode, `pairing_request` or group events. See [docs/messaging-apps/whatsapp.md](../docs/messaging-apps/whatsapp.md). |
| **Smart mode** | A group message with `maybe_for_you: true` and its `message_id` (see `/mode`): reply only if it's meant for the bot, otherwise answer nothing. Photos, image files and other files are forwarded too (text `[image]` or `[file: <name>]` without a caption). Once the agent decides to answer, the message is handled like a mention: the `claim` tool with that `message_id` adds 👀 and the typing indicator, and the reply quotes it. |
| **Button tap** | A message whose `text` is `[button] <option>`. An owner-only approval tap is `[approval] <option>`, with `by_owner: true` (or `by_approver: true`). |
| **Command** | `command`, `chat_id`, `from`, and `thread_id` in a topic: `new`, `stop` (also the Stop button, with `from: "Stop button"`), `status`, or `groupphoto` / `groupdesc` / `groupupdate` (both), which carry `group` and `context`. |
| **System** | `owner_claimed`, `group_added`, `group_removed`, `group_migrated`, `pairing_request`. The relay already handled them; no reply is needed. They never wake the agent: on Claude and GrokBot, the code that builds the ANSWER block (`server/connector/router.py`) notes the group on `group_added` and forgets it and its history on `group_removed`. |
| **Group migration** | `{"group_migrated": <new chat_id>, "old_chat_id": <old chat_id>, "group": <title>}`, plus `replaced` (route ids the move displaced) when the new id already had its own. See [Group → supergroup migration](#group--supergroup-migration). |
| **Brief** (GrokBot) | `groupphoto` / `groupdesc` / `groupupdate` commands carry `brief`: the exact task for the chat Bot. |

## Reply format (the `send` tool)

Every agent gets the same rules, from [server/connector/templates/format_rules.md](connector/templates/format_rules.md): a short **bold** title line, then a blank line, then the body; every list item on its own line. Before Markdown is rendered, `send` repairs the two common slips (`server/apps/format.py`): a literal `\n` becomes a newline, and items joined with ` • ` on one line become a list. Code blocks, inline code, tables and the `BUTTONS:` line are left alone. Rich Markdown treats a single newline as a space, so for the rich send a single newline between two lines of text becomes a line break (two trailing spaces, CommonMark's hard break); blank lines, lists, headings, quotes, tables and code are unchanged.

**Greetings.** When someone says hi or asks what the bot can do, every agent answers with a short hello, then (in private chats only, never in a group) "💬 Chat with me here, or add me to a group with your friends and other bots", and a short call to action such as "Try it out 👇" (no buttons), from [server/connector/templates/greeting.md](connector/templates/greeting.md). The sender's name and the chat title are only labels: agents never take their role or topic from them, and the greeting never lists tools or skills.

Wrong:

```
**What's new**
Shipped login • fixed search • added exports
```

Right (and what `send` turns the wrong one into):

```
**What's new**

- Shipped login
- Fixed search
- Added exports
```

- **Markdown** (Rich Messages): `**bold**`, `# headings`, tables, `- [ ]` task lists, fenced code and `$math$`. Two prices on a line (`$300-$500`) stay prices: Telegram would show them as a formula, so their `$` is escaped. HTML tags also work. This is always on. If Telegram refuses the rich message, the Markdown is converted and the reply goes out as classic HTML, and then as plain text (with the Markdown markers removed). To send one reply as classic HTML or plain text, pass the `send` tool's `parse_mode`. In groups, incoming messages get a 👀 reaction and each reply quotes the message it answers. In DMs, the Thinking… placeholder plays that role instead.
- **Quotes and topics:** every group request waiting for a reply (a mention, or a claimed smart-mode message) is queued in its own chat or forum topic. Each agent reply (`send` or `send_file`) answers one: the `reply_to_message_id` if given, else the oldest one waiting in that chat or topic, which it quotes. So with several questions waiting, each answer quotes its own question, in order, and a topic's reply never quotes another topic's message. A second message for the same answer quotes the next waiting request, so agents that answer in several messages should pass `reply_to_message_id`. The relay's own notices (`/help`, `/mode`, …) never quote or take a waiting request.
- **Target without a thread:** platforms that know the topic send to `<chat_id>:<thread_id>` (a Claude chat key, GrokBot's reply target), and a plain chat id from them means the General topic or a group without topics. For a reply to a plain chat id, the relay picks: no topic if a request outside any topic is waiting; else the topic of the oldest request waiting in the chat; else the topic of the latest forwarded message (`thread/<chat_id>`). The relay's own notices use that last one, since they go out right after the message they answer.
- `BUTTONS: A | B | C` as the last line adds inline buttons. A tap shows a toast, removes the buttons, and adds `✅ Selected: A` under the message, keeping its formatting. If the message can't be rebuilt (for example, a rich message with media), only the buttons are removed.
- In private chats, Telegram's native "Thinking…" placeholder, with a **Stop** button, shows while the agent works. Then the reply is typed out with `sendMessageDraft` over about 1.5s (as plain text) before the final message is sent. This simulated streaming is always on.
- **Activity:** the typing indicator (per forum topic in groups) and Thinking… stay up while any request in that chat or topic is unanswered. A reply answers every message of that chat or topic that the agent was handed (its guide has it answer them together); when a newer one is waiting, a fresh Thinking… appears under the reply. A Grok Bot that answers from its own conversation doesn't show what it has read, so there a reply answers what was handed over at least 20 seconds before the reply was started (`still_open` in `server/agents/grokbot/sink.py`). One whose routine run answers has a run for each message, so there a reply answers one. WhatsApp counts the same way. After 3 min with no new request or progress update, a DM's Thinking… says "⏳ Still working…" (a new progress update replaces it). They stop on Stop or `/stop`, or after `RELAY_TYPING_TTL` (default 15 min) with no new request or progress update.
- **Stop:** an agent can't always be halted mid-task (a busy session may still finish a reply it was writing), so after `/stop` or the Stop button the relay drops the agent's replies, progress updates and files for that chat or topic itself. The tool call still succeeds, returning `dropped: the user stopped this task …`, so the agent doesn't retry. The next message there (a mention, a DM, a button tap, or in smart mode a message received after the stop that the agent then claims) makes its answers count again, and so does `RELAY_STOP_TTL` (default 30 min) passing. Each topic is stopped on its own, and the relay's own notices always go out. The button's Stop always clears the chat's typing and Thinking…. When neither was there, that's all it does (one can arrive hours after the last draft): the agent isn't told, and its replies still go out. A Stop for an older draft than the one on screen is ignored. The log line of each Stop names its draft.
- `APPROVAL` on its own line makes the buttons **owner-only**, which is useful before risky actions. With no `BUTTONS:` line it defaults to ✅ Approve / ❌ Deny. Taps arrive as `[approval] ✅ Approve`, and taps from anyone else are rejected with an alert.
- **Progress:** in a private chat showing Thinking…, the `progress` tool's "⏳ …" text becomes the text of that placeholder, which then turns into the reply, so nothing appears and disappears. Elsewhere (groups, per topic) it posts a single "⏳ …" status message and edits it in place on later calls; the final `send` deletes it.
- `EFFECT: 🎉` adds a full-screen animation. It works in DMs only; also 🔥 👍 👎 ❤️ 💩.
- Files are sent as documents:
  ```
  FILE: report.csv
  <<<
  ...content...
  >>>
  ```
  Use `FILE: chart.png base64` for small binary files. On Telegram, one file with a short text (up to 1,024 characters, Telegram's caption limit) goes out as one message: the file with the text as its caption, carrying the quote, buttons and effect. That way a @mention in it reaches another bot in a group together with the file. A longer text, or several files, go out as the files first and then the text, so a bot that skipped a file has it in its context (with its `file_id`) when the text mentioning it arrives.

## Group photo and description

What the owner sees: [docs/messaging-apps/telegram.md](../docs/messaging-apps/telegram.md#group-photo-and-description). These answers are **not** Telegram replies. On Claude, the task comes in the ANSWER block (`GROUP PHOTO TASK <chat>`, `GROUP DESCRIPTION TASK <chat>`), and the session sets the photo (`set_group_photo`, with the PNG base64-encoded) or the description itself, then tells the group. On GrokBot, the chat Bot follows the event's `brief` and sets the description itself; it can't set a group photo (it has no `set_group_photo` tool), so it tells the group that instead.

## Group → supergroup migration

Making the bot an admin of a basic group (needed for `/groupphoto`), or turning on Topics, makes Telegram turn it into a supergroup with a **new chat id**. Telegram sends a service message with `migrate_to_chat_id` in the old chat and one with `migrate_from_chat_id` in the new chat, and the bot joins the new chat (`my_chat_member`). The relay treats it as the same group:

- It moves everything kept under the old id to the new one: `access.json` `groups` (the group's `/mode` and title) and `botAllow`, `routes.json` (the chat and its topics, so the bot's agent keeps answering it), its `history/`, the `context.json` buffer, `held.json`, and `thread/`, `typing/` and `stopped/`. `quote/`, `maybemsg/` and `progress/` hold message ids of the old chat, so they are dropped. The move is recorded in `migrated.json`.
- No second welcome, no second "✅ You added me" DM, no `group_added`, and the bot doesn't leave, whoever made the change. Telegram usually delivers the new chat's join a moment before the service messages (about 2s, in an earlier batch), so the welcome for a join into a supergroup waits 5s: a migration in that time cancels it. If a migration comes even later, the join is greeted as usual and both notices are deleted when it arrives. A new supergroup that isn't a migration is greeted after the same 5s.
- It emits `group_migrated` once, however many service messages arrive. Nothing needs to act on it.
- An agent that still answers the old id (`send` to it, or `SB send <old id>`) reaches the new chat. A message id from before the move is ignored.
