# Switchboard reference

The commands, settings and formats every platform shares. Back to the [README](../README.md). Setting up and what works on each messenger: [Telegram](TELEGRAM.md), [WhatsApp](WHATSAPP.md).

## Groups: privacy mode
With Telegram's privacy mode on, which is the default for every new bot, a bot in a group only receives commands and replies to its own messages. Plain **@mentions are not delivered**. Switchboard Cloud turns it off for your bot when it starts it (`setMySettings`), so there's nothing to do in @BotFather.

Telegram applies the change only to groups the bot joins afterwards. If the bot was in a group before, remove it and add it back. Or **add the bot as a group admin with every permission unticked**: admins receive all messages. Either way, the relay still only reacts to @mentions and replies (unless the group uses `/mode smart`).

**Still no @mentions?** Use `/send@<bot> <text>` instead: commands addressed to a bot are delivered even with privacy mode on (see [Commands](#commands)).

**How you'll know.** When the owner adds the bot to a group while privacy mode is on and it isn't an admin, its welcome says so and points to `/send@<bot>`, and the owner gets a DM with the fix.

### Optional: bot-to-bot in groups
In @BotFather, turn on *Bot-to-Bot Communication Mode*. Then remove the bot from the group and add it back, or make it a group admin.

## Commands

| Command | What it does |
|---|---|
| `/help`, `/start` | What the bot can do. Anyone allowed to use the bot can run these. Before the bot has an owner, its DM menu shows only `/start` (the bot's creator becomes the owner with their first message); after that it shows the full list without `/start`. |
| `/send@<bot> <text>` | (In a group.) Reaches the bot like an @mention, so it answers `<text>`. Use it for a bot whose privacy mode is still on: Telegram doesn't deliver plain @mentions to it, but it does deliver commands addressed to it. As a reply to the bot's message, `/send <text>` works too. Other bots can use it as well. |
| `/settings` | Shows the owner, who can use the bot, the limits and the registered groups. |
| `/new` | Start a fresh agent session for this chat or topic. It works in DMs and, from the owner, in groups. |
| `/stop` | Stop the chat's (or topic's) current task: its session is interrupted, and the relay drops any reply, progress update or file the agent still sends for that task, until the next message there. The "⏹ Stopping the current task…" notice turns into "⏹ Stopped." once the stop is recorded. In DMs, the **Stop** button on the "Thinking…" placeholder does the same, without the notice. See **Stop** under [Reply format](#reply-format-the-send-tool). |
| `/status` | Which session or Bot answers this chat. In the owner's DM: every routed chat. The relay answers it in code, without waking an agent. |
| `/mode smart` / `/mode mention` | (Owner. In a group: that group's mode; `/mode default` makes it follow the default again. In the owner's DM: the default for every group without its own mode.) **Smart:** every human message is passed to the agent marked `maybe_for_you`, and the agent decides whether it was meant for it, and stays silent if not. **Mention** (default): it only replies to @mentions and replies. Smart mode uses more tokens. |
| `/groupphoto` | (Owner, in a group where the bot is an admin with *Change group info*.) The group's agent draws a funny picture from the recent chat (see [Group photo and description](#group-photo-and-description)). If you reply to a photo, that photo is used instead, center-cropped. |
| `/groupdesc` | (Same conditions.) The group's agent writes a new group description from the recent chat. |
| `/refreshgroup` | (Same conditions.) Both: a new group photo *and* description. |
| `/newavatar` | Generates a new random avatar and sets it as the profile picture. Only exists for platforms with a generator (`platforms/<id>/avatar.py`) and without their own image. |

**Commands in a group.** `/cmd@<bot>` always reaches the bot, and `/cmd@<another bot>` never does. A plain `/cmd` (what Telegram sends when the group has only one bot) reaches it when:
- it's a reply to the bot's message (a reply to another bot's message is for that bot),
- it's an owner command (`/new`, `/stop`, `/status`, `/settings`, `/mode`, `/groupphoto`, `/groupdesc`, `/refreshgroup`, `/newavatar`) from the owner or a co-owner, or
- it's `/help` and the bot hasn't seen another bot in the group (a message from one, a reply to one, one joining, or a `/cmd@<another bot>`). With other bots around, use `/help@<bot>`; Telegram's command menu adds the `@` for you there.

When someone else sends an owner command addressed to the bot, it answers `🔒 Only my owner can use /<cmd>.` (that counts toward their `RELAY_MEMBER_RATE`).

## Repo layout

```
relay/              the relay, shared by every platform (see relay/README.md); Switchboard Cloud runs one copy per bot
  config.py · telegram.py · access.py · identity.py · events.py · handler.py · share.py
  messenger.py      picks the messenger (RELAY_MESSENGER): telegram.py, or whatsapp.py · wa_handler.py · wa_format.py
  server.py         the tools: replies for every platform, and the Claude router's tools; the event inbox
  router.py         the Claude router's planner: which tool calls to make for a batch of events
  state.py          routing state (routes, direct routes, router.json), locked and atomic
  format.py         repairs a reply's literal \n and " • " lists before it's sent; keeps single newlines in Rich Markdown
  prompts.py        renders the prompt templates ({{VAR}}, {{> include}}); templates/ holds the shared pieces
  avatar.py         PNG helpers and the loader for each platform's avatar generator
platforms/          one folder per platform (see platforms/README.md)
  claude/           ARCHITECTURE.md · prompts/ · avatar.py (pixel mascot) · run/wait.py
  grokbot/          ARCHITECTURE.md · prompts/ · run/sink.py (avatar: the Bot's own picture)
  muse/             ARCHITECTURE.md · prompts/ · run/sink.py, spool.py, cli.py
cloud/              Switchboard Cloud, the hosted relay for many bots (see cloud/ARCHITECTURE.md)
                    (cloud/local.py: the connector's tools as a local stdio server, for directories that run it)
tests/              tests against a fake Telegram API; harness/ runs the relay as a stdio MCP server for them
```

The runtime state lives in the repo folder, or in `RELAY_STATE_DIR` (on Switchboard Cloud, each bot's own folder on the server), and is git-ignored: `access.json`, `routes.json` (route key → `{"id", "name"}`), `migrated.json` (basic groups that became supergroups: old chat id → new), `router.json` (the Claude router's session id and repo URL; for Claude Duet, solo mode and when it last got its brief), `history/` (each chat's recent conversation, for Claude Duet), `state.lock`, `direct_routes.json`, `direct_names.json` (the Bot name each GrokBot direct route was set up for), `direct_setup.json` (which setup notices a GrokBot group has already been sent), `direct/` (per-chat webhook secrets), `muse/` (Muse's event spool: the lanes, the waiting events per lane, the last ones taken, each chat's recent history, and its on/off marker; see [platforms/muse/ARCHITECTURE.md](../platforms/muse/ARCHITECTURE.md)), `inbox.jsonl`, `done`, `sizecheck`, `context.json`, `share.json` (whether the profile text was set, and which strangers were told how to get their own bot this week), `media/`, `avatar.png` (your own bot picture, if you saved one), `name.txt` (your own bot name, if you saved one: Muse saves its own), `typing/`, `thinking/`, `stopped/`, `quote/`, `thread/`, `maybemsg/` and `progress/`. The per-conversation ones are keyed `<chat_id>` or `<chat_id>:<thread_id>`: `typing/` (how many requests are waiting), `quote/` (the waiting group messages to quote, oldest first) `progress/` (the ⏳ message) and `stopped/` (when `/stop` or Stop last dropped that conversation's work). Per chat: `thinking/` (a DM's placeholder), `maybemsg/` (smart-mode messages not yet claimed, with their topic) and `thread/` (the topic of the latest forwarded message, the fallback described under [Replies](#reply-format-the-send-tool)).

## access.json (auto-created)

| key | default | meaning |
|---|---|---|
| `owner`, `allowFrom` | the bot's creator, set as soon as Switchboard Cloud starts the bot (no claim step) | Telegram user IDs allowed in DMs. |
| `coowners` | `[]` | Telegram user IDs with owner powers **in groups**: owner commands, settings, approvals, and no rate limit. DMs stay with the owner. |
| `approvers` | `[]` | Extra Telegram user IDs whose taps on owner-only **APPROVAL** buttons count. Owner commands and DMs stay owner-only. |
| `allowGroupMembers` | `true` | Anyone in an owner-added group can use the bot by mention or reply. |
| `allowAllBots` | `true` | Any bot in a group can talk to yours, capped by `RELAY_BOT_MAX`. Set it to `false` to use `botAllow` (`{"<chat_id>": ["bot_username"]}`) instead. |
| `groups` | auto | Groups the owner added the bot to. |
| `bot_id`, `identity_set` | auto | Which bot this state belongs to, and whether its name and avatar were set (on the first DM). If the token later belongs to a different bot, the relay gives that bot the name and avatar too, keeping the owner. |

## Environment variables

The relay's own settings, read from its environment. You don't set any of them: on Switchboard Cloud, the service gives each bot's copy of the relay its token or WhatsApp keys, `RELAY_STATE_DIR` and `RELAY_MESSENGER` (see `cloud/tenant.py`), and the rest keep their defaults. The service's own variables are in [cloud/ARCHITECTURE.md](../cloud/ARCHITECTURE.md#running-it).

| variable | meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The bot's token. Switchboard Cloud fetches it from Telegram (`getManagedBotToken`) and never stores it. Never print or commit it. |
| `RELAY_MUSE_LANES` | Muse only. How many hooks (lanes) answer Telegram at once (default 3). |
| `RELAY_MESSENGER` | `telegram` (default) or `whatsapp`: the messenger the relay talks to. WhatsApp uses the [Agent Platform](WHATSAPP.md), with `WHATSAPP_AGENT_KEYS` instead of `TELEGRAM_BOT_TOKEN`. |
| `WHATSAPP_AGENT_KEYS`, `WHATSAPP_AGENT_KEY` | WhatsApp only. The API keys of your WhatsApp agents (the ones you paste on the sign-in page), comma-separated, up to 5. `WHATSAPP_AGENT_KEY` takes a single one. Never print or commit them. |
| `WHATSAPP_API_BASE` | WhatsApp only, tests: the API's base URL. Default `https://api.whatsapp.com`. |
| `TELEGRAM_BOT_USERNAME` | Optional. The bot's username without `@`; if it's not set, it is looked up with `getMe`. |
| `RELAY_PLATFORM` | `claude` (default), `grokbot` (`grok` also works) or `muse`. Sets the first-setup name ("Claude", "GrokBot" or "Muse") and which `platforms/<id>/avatar.py` generates the avatar. |
| `RELAY_BOT_NAME` | Overrides the first-setup name. Without it, `name.txt` in the state dir (Muse writes its own name there), else the platform's name. |
| `RELAY_SHARE` | Default `1`. Says how to get a Switchboard agent where people meet one that isn't theirs: the bot's profile text (only while the owner hasn't written their own), one line under the group welcome and the group `/help`, and one reply, at most once a week, to someone who DMs a bot that only talks to its owner. Set it to `0` to turn all of these off. See `relay/share.py`. |
| `RELAY_AVATAR` | Path to the platform's own avatar image (PNG; other formats need Pillow). Default: `avatar.png` in the relay's state dir, if it exists. GrokBot always uses its own picture this way. It's fitted to Telegram's circular crop before it's set (see `fit_to_circle()` in `relay/avatar.py`), if it's at most 1024×1024 pixels: a larger picture is set as it is. If it's not set, an avatar is generated. |
| `RELAY_MEMBER_RATE` | Messages per hour per non-owner group member. Default 20. Over the limit, the member gets one polite notice and later messages are dropped. |
| `RELAY_STOP_TTL` | How long a `/stop` (or Stop) keeps dropping the agent's late replies in that chat or topic when no new message arrives there. Default 1800 (seconds). |
| `RELAY_TYPING_TTL` | How long the typing indicator and the Thinking… placeholder stay up with no activity (no new request or progress update) while a request is still unanswered. Default 900 (seconds). |
| `RELAY_BOT_MIN_INTERVAL`, `RELAY_BOT_TIMEOUT` | Bot-to-bot loop prevention, per Telegram's requirements. A minimum gap between replies to the same bot (default 5s), plus a maximum exchange length (default 900s). Repeated identical bot messages are dropped for 10 min. These checks, and `RELAY_BOT_MAX`, apply only to bot messages addressed to this bot (an @mention, a reply to it, or `/send@<bot>`). Other bot messages never get a reply, so they just go to the `RELAY_CONTEXT` buffer, and so do the ones these checks drop. |
| `RELAY_CONTEXT` | Default 15. In groups, the bot quietly keeps the last N messages that weren't addressed to it, and passes them along as `context` with the next message that is. Untriggered messages still never get a reply. Set it to `0` to turn this off. |
| `RELAY_BATCH_SECS` / `RELAY_UNFINISHED_SECS` / `RELAY_BATCH_MAX` | Claude only. Defaults 4 and 9. `run/wait.py` batches a burst into one wake-up: it closes the batch after a quiet gap of 4s, or 9s when the last message looks unfinished (ends with a comma, or a word like "and" or "so"), because the sender is probably still typing. The total wait is capped by `RELAY_BATCH_MAX` (default 25s). Telegram doesn't tell bots when someone is typing, so this is a heuristic. |
| `RELAY_SIZECHECK_EVERY` | Claude only. Default 25. Every this many routed events, `run/wait.py` has the router check its workers' context sizes. |
| `RELAY_SOLO_BRIEF_EVERY` | Claude Duet only. Default 3600. How often, in seconds, `next_events` repeats the answering rules in its ANSWER block (Duet replaces its session every few hours). Not used on Switchboard Cloud, where the rules are in `router_setup`'s description. |
| `RELAY_SIZECHECK_TOKENS` | Claude only. Default 150000. A worker whose context is larger than this is summarized and replaced at the next size check. |
| `RELAY_WORKER_MODEL` | Claude only. Default `opus`. The model of every worker session the router creates. |
| `RELAY_TIME_SCALE` | Tests only. Default `1`. Multiplies the relay's fixed waits (a supergroup join's welcome hold, the typing refresh, delivery retries); the test suite sets `0.1`. |
| `RELAY_BOT_MAX` | Most consecutive bot messages addressed to this bot per group before a human posts again. Default 5. |
| `RELAY_DIRECT_ALLOW_HTTP` | GrokBot only. Set to `1` to allow `http://` direct webhook URLs (the tests' local fake). Default: `https://` only. |
| `RELAY_STATE_DIR` | Where state files live. Default: the repo folder. Switchboard Cloud gives each bot its own. |
| `RELAY_CA_BUNDLE` | CA file for proxied environments. Default: `/root/.ccr/ca-bundle.crt` if it exists. |
| `TELEGRAM_API_BASE` | Bot API base URL. Default `https://api.telegram.org`. Only the tests change it, to point at a fake API. |

Telegram sends each bot's updates to the server by webhook (`cloud/tenant.py`).

## GrokBot direct routing

On GrokBot the router webhook routine runs isolated: it cannot message another agent. Routing every group event router → parent Bot → chat Bot added two hops, and replies took a minute or more. Direct routing skips both: once a group is listed, the sink posts its events straight to that chat Bot's own webhook routine. On Switchboard Cloud the sink is the server's copy of `platforms/grokbot/run/sink.py`, the Bots call the Switchboard connector's tools to change the routes, and the server issues each routine's key (`webhook_key`) and signs every POST with it (`cloud/grokbot.py`).

| File (state dir) | Holds | Written by |
|---|---|---|
| `routes.json` | chat id → the chat Bot's id and name | `set_chat_bot` (the router routine) |
| `direct_routes.json` | chat id → the chat Bot's webhook URL (`https://`) | `set_direct_webhook` (the parent Bot) |
| `direct/<chat_id>.secret` | that webhook's key, mode 600 | `set_direct_webhook`, with the key `webhook_key` gave the chat Bot |
| `direct_names.json` | the Bot name the route was set up for | `set_direct_webhook`, and the sink |
| `direct_setup.json` | which setup notices a group has had | the sink |

The sink reads them on every delivery, so no restart is needed. It posts to the direct webhook only for a group event whose chat has a URL and a non-empty secret, and whose bot tag hasn't changed. Everything else goes to the router: DMs (the owner's included), chats with no usable entry, a changed tag, and a direct webhook that still fails after its retries. System events and `/status` are handled by the sink itself.

**While a group is connecting.** The sink posts `⚙️ Setting up this group: connecting it to my bot "<name>"… ⏳ This can take a few minutes. I'll let you know once I'm ready.` on its first message and `⚙️ Still setting up… ⏳ Your message is queued.` on the next, then nothing. When the route is saved, `set_direct_webhook` with `notify` posts `✅ Direct connection ready: replies will be faster now.` Another person's first DM, while its chat Bot is being created, gets `⚙️ Starting a new session for this chat… ⏳ It'll take a few moments.`, removed by the first reply.

**Existing Bots.** A Bot that already existed can hold the new chat until the owner approves it in the Grok Bot app. `approval_notice` posts the exact sentence to send it, and the other option: set the bot's title in the group to `Telegram: <group>` to get a fresh Bot.

**Rollback.** `drop_direct` sends a chat back through the router. When the bot leaves a group (`group_removed`), the sink removes everything about that chat. Never print a secret or a webhook URL.

The full flow, with the handoff block, is in [platforms/grokbot/ARCHITECTURE.md](../platforms/grokbot/ARCHITECTURE.md#direct-routing).

## Group → supergroup migration

Making the bot an admin of a basic group (needed for `/groupphoto`), or turning on Topics, makes Telegram turn it into a supergroup with a **new chat id**. Telegram sends a service message with `migrate_to_chat_id` in the old chat and one with `migrate_from_chat_id` in the new chat, and the bot joins the new chat (`my_chat_member`). The relay treats it as the same group:

- It moves everything kept under the old id to the new one: `access.json` `groups` (the group's `/mode` and title) and `botAllow`, `routes.json` (the chat and its topics, so the **same** Claude worker or GrokBot chat Bot answers), the GrokBot direct-route files and secret, the `context.json` buffer, and `thread/`, `typing/` and `stopped/`. `quote/`, `maybemsg/` and `progress/` hold message ids of the old chat, so they are dropped. The move is recorded in `migrated.json`.
- No second welcome, no second "✅ You added me" DM, no `group_added`, and the bot doesn't leave, whoever made the change. Telegram usually delivers the new chat's join a moment before the service messages (about 2s, in an earlier batch), so the welcome for a join into a supergroup waits 5s: a migration in that time cancels it. If a migration comes even later, the join is greeted as usual and both notices are deleted when it arrives. A new supergroup that isn't a migration is greeted after the same 5s.
- It emits `group_migrated` once, however many service messages arrive. Nothing needs to act on it, unless it lists `replaced`: on Claude, those workers are archived.
- A worker that still answers the old id (`REPLY <old id>`, or `SB send <old id>`) reaches the new chat. A `claim=` message id from before the move is ignored.

## Event format

Each event is one JSON object: a line in Claude's `inbox.jsonl`, or the `event` in GrokBot's webhook body.

| Event | Fields |
|---|---|
| **Message** | `chat_id`, `from` (full name, `@username`, and `[bot]` for bots), `text`. Optional: `reply_to` (quoted text, up to 500 chars), `image` (a small copy, as a local file path in the poller's container) and `image_file_id` (the photo's Telegram id: the `fetch_image` tool downloads it full size in any session, which is how Claude workers, in their own containers, see photos). For any other file (a PDF, text, audio, voice note, video): `file_id`, `file_name`, `file_type` (MIME) and `file_size`; the `fetch_file` tool downloads it. Telegram doesn't let bots download files over 20 MB, so those come with `file_note` instead of `file_id`. A file with no caption has the text `[file: <name>]`. In groups also `group`, `user_id`, `thread_id` and `topic` (forum topics), `bot_title` (the bot's title in the group; Telegram's default "Admin" label counts as no title), and `context` (recent messages not addressed to the bot, as "Name: text"). |
| **WhatsApp** (`RELAY_MESSENGER=whatsapp`) | The same events, plus `messenger: "whatsapp"` and the message's `message_id` (a `wamid…` string). `chat_id` is the agent's numeric id (each agent is one chat, so one session), and `from` the person's WhatsApp name. Media ids are WhatsApp media ids: `image_file_id` for photos and stickers, `file_id` for audio, video and documents (a voice note also has `voice: true`); `fetch_image` / `fetch_file` download them. `reply_to` is the quoted message's text. A numbered choice answered with its number arrives as `[button] <option>`, a yes/no approval as `[approval] ✅ Approve` / `❌ Deny` with `by_owner: true`, and a reaction to the agent's last reply as `[reaction] <emoji>`. No groups, topics, smart mode, `pairing_request` or group events. See [WHATSAPP.md](WHATSAPP.md). |
| **Smart mode** | A group message with `maybe_for_you: true` and its `message_id` (see `/mode`): reply only if it's meant for the bot, otherwise answer nothing (Claude workers send nothing; when they do answer, `REPLY <target> claim=<message_id>` claims and quotes it in one message). Photos, image files and other files are forwarded too (text `[image]` or `[file: <name>]` without a caption). Once the agent decides to answer, the message is handled like a mention: the `claim` tool with that `message_id` (a Claude worker's `CLAIM <target> <message_id>` line) adds 👀 and the typing indicator, and the reply quotes it. |
| **Button tap** | A message whose `text` is `[button] <option>`. An owner-only approval tap is `[approval] <option>`, with `by_owner: true` (or `by_approver: true`). |
| **Command** | `command`, `chat_id`, `from`, and `thread_id` in a topic: `new`, `stop` (also the Stop button, with `from: "Stop button"`), `status`, or `groupphoto` / `groupdesc` / `groupupdate` (both), which carry `group` and `context`. |
| **System** | `owner_claimed`, `group_added`, `group_removed`, `group_migrated`, `pairing_request`. The relay already handled them; no reply is needed. On GrokBot the sink handles them and doesn't post them, except `group_added`, which it sends the router as a setup-only handoff so the group's Bot and direct route are ready before its first message; on Claude, `wait.py` acts on `owner_claimed` (setup notice), `group_added` (opens the group's worker ahead of its first message), `group_removed` (archives the group's workers) and `group_migrated` (archives only the workers listed in `replaced`). |
| **Group migration** | `{"group_migrated": <new chat_id>, "old_chat_id": <old chat_id>, "group": <title>}`, plus `replaced` (route ids the move displaced) when the new id already had its own. See [Group → supergroup migration](#group--supergroup-migration). |
| **Brief** (GrokBot) | `groupphoto` / `groupdesc` / `groupupdate` commands carry `brief`: the exact task for the chat Bot. |

## Group photo and description

For `groupphoto`, `groupdesc` and `groupupdate`, the group's agent gets a task built from the event's `context`, with the briefs in [relay/templates/group_photo.md](../relay/templates/group_photo.md) and [relay/templates/group_desc.md](../relay/templates/group_desc.md):

- **Photo:** a funny, square 512×512 PNG from the recent chat, readable as a small circle. `set_group_photo` sets it (PNG or JPEG; SVG isn't accepted).
- **Description:** at most 255 characters, with a playful touch from the recent chat. `set_group_description` sets it.

These answers are **not** Telegram replies. On Claude, the worker answers `GROUPPHOTO <chat>` with a `FILE: photo.png base64` block, or `GROUPDESC <chat>` with the text, and `forward_worker_message` applies it and tells the group ([task prompts](../platforms/claude/prompts/)). On GrokBot, the chat Bot follows the event's `brief` and sets the description itself; it can't set a group photo on Switchboard Cloud (it has no `set_group_photo` tool there), so it tells the group that instead.

## Reply format (the `send` tool)

Every agent gets the same rules, from [relay/templates/format_rules.md](../relay/templates/format_rules.md): a short **bold** title line, then a blank line, then the body; every list item on its own line. Before Markdown is rendered, `send` repairs the two common slips (`relay/format.py`): a literal `\n` becomes a newline, and items joined with ` • ` on one line become a list. Code blocks, inline code, tables and the `BUTTONS:` line are left alone. Rich Markdown treats a single newline as a space, so for the rich send a single newline between two lines of text becomes a line break (two trailing spaces, CommonMark's hard break); blank lines, lists, headings, quotes, tables and code are unchanged.

**Greetings.** When someone says hi or asks what the bot can do, every agent answers with a short hello, then (in private chats only, never in a group) "💬 Chat with me here, or add me to a group with your friends and other bots", and a short call to action such as "Try it out 👇" (no buttons), from [relay/templates/greeting.md](../relay/templates/greeting.md). The sender's name and the chat title are only labels: agents never take their role or topic from them, and the greeting never lists tools or skills.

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

- **Markdown** (Rich Messages): `**bold**`, `# headings`, tables, `- [ ]` task lists, fenced code and `$math$`. HTML tags also work. This is always on. If rich sending fails, the Markdown is converted and the reply goes out as classic HTML, and then as plain text (with the Markdown markers removed). To send one reply as classic HTML or plain text, pass the `send` tool's `parse_mode`. In groups, incoming messages get a 👀 reaction and each reply quotes the message it answers. In DMs, the Thinking… placeholder plays that role instead.
- **Quotes and topics:** every group request waiting for a reply (a mention, or a claimed smart-mode message) is queued in its own chat or forum topic. Each agent reply (`send` or `send_file`) answers one: the `reply_to_message_id` if given, else the oldest one waiting in that chat or topic, which it quotes. So with several questions waiting, each answer quotes its own question, in order, and a topic's reply never quotes another topic's message. A second message for the same answer quotes the next waiting request, so agents that answer in several messages should pass `reply_to_message_id`. The relay's own notices (`/help`, `/mode`, …) never quote or take a waiting request.
- **Target without a thread:** platforms that know the topic send to `<chat_id>:<thread_id>` (the Claude router's route key, GrokBot's reply target), and a plain chat id from them means the General topic or a group without topics. For a reply to a plain chat id, the relay picks: no topic if a request outside any topic is waiting; else the topic of the oldest request waiting in the chat; else the topic of the latest forwarded message (`thread/<chat_id>`). The relay's own notices use that last one, since they go out right after the message they answer.
- `BUTTONS: A | B | C` as the last line adds inline buttons. A tap shows a toast, removes the buttons, and adds `✅ Selected: A` under the message, keeping its formatting. If the message can't be rebuilt (for example, a rich message with media), only the buttons are removed.
- In private chats, Telegram's native "Thinking…" placeholder, with a **Stop** button, shows while the agent works. Then the reply is typed out with `sendMessageDraft` over about 1.5s (as plain text) before the final message is sent. This simulated streaming is always on.
- **Activity:** the typing indicator (per forum topic in groups) and Thinking… stay up while any request in that chat or topic is unanswered. Each agent reply answers one request; when more are waiting, a fresh Thinking… appears under the reply. After 3 min with no new request or progress update, a DM's Thinking… says "⏳ Still working…" (a new progress update replaces it). They stop on Stop or `/stop`, or after `RELAY_TYPING_TTL` (default 15 min) with no new request or progress update.
- **Stop:** an agent can't always be halted mid-task (an interrupted worker may still finish a reply it was writing), so after `/stop` or the Stop button the relay drops the agent's replies, progress updates and files for that chat or topic itself. The tool call still succeeds, returning `dropped: the user stopped this task …`, so the agent doesn't retry. The next message there (a mention, a DM, a button tap, or in smart mode a message received after the stop that the agent then claims) makes its answers count again, and so does `RELAY_STOP_TTL` (default 30 min) passing. Each topic is stopped on its own, and the relay's own notices always go out.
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
  Use `FILE: chart.png base64` for small binary files.

