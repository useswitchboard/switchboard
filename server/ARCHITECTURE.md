# Architecture

There are two ways to run this code. **Switchboard Cloud** is the hosted service, for many people. **[A server of your own](../docs/self-hosting.md)** (`python3 -m server`) is for one person with one bot. Both use the same web server, relay, agents and connector.

This page describes the hosted service first. [The web server and the hosted side](#the-web-server-and-the-hosted-side) says where the two differ, and [README.md](README.md#the-self-hosted-server-selfhosted) how a server of your own works. What only the hosted service needs (its start, the sign-in, analytics, the database copy) isn't in this repo, and a server of your own never uses it.

## The hosted service

Switchboard Cloud is the hosted relay. A person gets their own Telegram bot (or WhatsApp agent) answered by Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse, without cloning a repo, pasting a bot token or opening network access. One server runs every bot; each user's agent runs on that user's own subscription, and the server never sees an Anthropic (or other agent) credential.

Every bot shares `server/`, each with its own state (`R`).

## How it fits together

```mermaid
flowchart LR
    tg["Telegram<br/>each user's bot + the manager bot"]
    wa["WhatsApp<br/>agent chats"]
    subgraph cloud["Switchboard Cloud (one process)"]
        hook["webhooks<br/>/tg/&lt;bot_id&gt;/&lt;secret&gt;"]
        wapoll["WhatsApp poll threads<br/>one per agent key"]
        relay["server/, a state per bot<br/>access · routing · format"]
        q[("per-bot state<br/>inbox, routes, access")]
        mcp["MCP connector /mcp<br/>OAuth · tools · instructions"]
        mgr["manager bot<br/>onboarding · /mybots · alerts"]
    end
    proxy["the agent's<br/>connector proxy"]
    subgraph cc["The user's agent (their subscription)"]
        session["the bot's session<br/>answers every chat"]
    end
    tg -- "webhook push" --> hook --> relay --> q
    wa -- "GET /updates" --> wapoll --> relay
    session -- "next_events (long poll) · send · fetch_file" --> proxy --> mcp --> q
    mcp -- "Bot API" --> tg
    mgr -- "managed_bot → getManagedBotToken" --> tg
```

How the relay runs here:

- It runs on the server; the agent reaches it as a remote MCP **custom connector**.
- Telegram sends updates to the server by **webhook**, so the agent's container needs no network access. A server with no public address can poll Telegram instead (`apps/telegram/poll.py`); the hosted one never does.
- The `next_events` tool is the session's waiter: it is held open, and its result wakes the session. It uses `server/agents/claude/wait.py` to turn events into `ANSWER` blocks.
- ChatGPT (a chat on Medium or higher, or Dots) is woken by **MCP events** instead: it subscribes to `bot.inbox`, and the server POSTs a signed event with the ANSWER block to ChatGPT's webhook when messages arrive; the chat answers it, then keeps one `next_events` call open for up to 30 s for a quick follow-up (`connector/mcp_events.py`, [server/agents/chatgpt/ARCHITECTURE.md](agents/chatgpt/ARCHITECTURE.md), [server/agents/dot/ARCHITECTURE.md](agents/dot/ARCHITECTURE.md)). A Codex thread can't subscribe, so it loops on `next_events` in its turn ([server/agents/codex/ARCHITECTURE.md](agents/codex/ARCHITECTURE.md)).
- The session's rules are fixed text in the tools' descriptions (`server/connector/guides.py`), which survive compaction.
- The manager bot gets each bot's token with `getManagedBotToken`; tokens are never stored.
- State is in files on the server (the relay's own format), snapshotted to Postgres.

## Code

Paths are under `server/`. The hosted service's own code isn't here.

| File | What it does |
|---|---|
| `app.py` | The web server: each bot's webhook, `/mcp`, Muse's endpoints, `/setup.md` (and Muse's `/setup-muse.md`), `/healthz`, the one-time picture uploads (`/grok-avatar/…`, `/dot-avatar/…`), the connector icon (`/icon.png`, `/favicon.ico`). It starts and stops the bots. What it doesn't know itself, it asks what the start hands in ([below](#the-web-server-and-the-hosted-side)). |
| `selfhosted/start.py`, `selfhosted/setup.py`, `selfhosted/folder.py` | The self-hosted server's start, `python3 -m server`, and its setup command: one owner, one bot, and a key instead of a sign-in ([README.md](README.md#the-self-hosted-server-selfhosted)). |
| `bot.py` | One bot, in any messaging app: its relay (`R`), the `next_events` long poll, the tools, the watchdog. Each app's side is a subclass in its own file. |
| `relay.py`, `config.py` | One bot's relay, `R` (below), and its settings. The relay's modules are listed in [README.md](README.md). |
| `reports.py` | What happened, said in one place. The core (`bot.py`, `apps/`, `connector/`, `agents/`) calls it and never who listens. So does the web server, `app.py`: a setup page was read, an app connected, a tool call ended. The hosted service has its analytics and its plugins listen (`reports.listen`). A listener returns at once, so no message waits for one, and one that fails is logged and skipped. With no listener, a report does nothing. |
| `bigfiles.py` | Files on their way through the server, up to 20 MB each: from a request to disk, from disk to Telegram or into an agent's answer, in pieces of 64 KB or less. No code reads a whole one into memory: several at once would fill it. |
| `apps/telegram/bot.py` | Telegram: a bot the person made, its webhook, its commands and settings, its name and picture for its agent. |
| `apps/telegram/api.py`, `apps/telegram/handler.py` | Telegram's side of the relay (a bot's `R.messenger` and `R.handler`): the Bot API, and one update in, events out. |
| `apps/telegram/poll.py` | Telegram messages by polling instead of the webhook, for a server with no public address: the loop, its place, and the lock that lets one server on a computer poll a bot ([README.md](README.md#telegram-by-polling-appstelegrampollpy)). Off on the hosted server, on in the self-hosted one (`TELEGRAM` in `app.py`). |
| `apps/telegram/connect.py` | How a call to Telegram connects: a short limit, one more try while nothing was sent, and an error that names every address tried. |
| `apps/telegram/reach.py` | Whether the server reaches Telegram right now (one state for every bot): logs when calls stop and start getting through. |
| `apps/whatsapp/bot.py`, `apps/whatsapp/onboard.py`, `storage/keybox.py` | WhatsApp: a bot is one agent, its key polled from the server; what's behind the page where a key is pasted (the page itself is the hosted service's); the keys sealed at rest. |
| `static/` | The bots' default pictures and the connector icon. What the hosted service's pages are made of is in its own repo. |
| `apps/whatsapp/api.py`, `apps/whatsapp/handler.py`, `apps/whatsapp/format.py` | WhatsApp's side of the relay: the Agent Platform, the long-poll loops, and Markdown into WhatsApp's. |
| `apps/*.py` | What every app shares: access rules, where events go, replies, the bot's name and picture ([README.md](README.md)). |
| `connector/` | What agents call over MCP: the tools, the ANSWER block, each chat's history, the tool descriptions (`guides.py`), the prompts, and the setup page an agent reads at `/setup.md` (`SETUP.md`, what every agent shares, plus each agent's `agents/<agent>/SETUP.md`, put together by `setup_page.py`). |
| `connector/mcp_events.py` | MCP events for ChatGPT: `events/list`, `events/subscribe`, `events/unsubscribe`, signed webhook delivery of `bot.inbox` (and the older `bot.message`), subscriptions in `_cloud/events.json`; a bot that moves to another chat ends the old chat's. |
| `connector/bot_tools.py` | The `bots` and `add_bot` tools as agents see them, the `bot` and `llm_model` arguments, and which bot a call is for. `app.py` hands the tools to each bot it starts (`ACCOUNT_EXTRAS`): `bot.py` doesn't know them. |
| `agents/grokbot/` | Grok Bot: every event wakes the bot's one webhook routine with the ANSWER block, signed with a key the server issues. |
| `agents/grokbuild/` | Grok Build: the chat that listens for the bot, and the bell it waits on (`/grok-build/bell/<bell>`, which says only wake, wait or stop). |
| `agents/antigravity/` | Antigravity: Grok Build's side with its own values (`/antigravity/bell/<bell>`), and `sb.py`, the script its chat signs in and calls the tools with. |
| `agents/muse/` | Muse: events are spooled per lane for the Muse's hooks, and its `SB` client calls `POST /muse/<command>`. |
| `agents/claude/`, `agents/duet/`, `agents/chatgpt/`, `agents/codex/`, `agents/dot/` | How each agent is wired (`ARCHITECTURE.md`); Claude's avatar and `wait.py`, which turns new events into the ANSWER block. All agent platforms: [agents/README.md](agents/README.md). |
| `storage/state.py` | Routing state files, written atomically under a lock. |
| `connector/local.py` | The connector's tools as a local stdio MCP server, for directories that check servers that way (Glama). |

### One relay, a state per bot

Every bot uses the one `server/` package. What is a bot's own (its token, state directory, messaging app, event sink, group context buffer, locks) lives on its `R` (`server/relay.py` `Relay`), and the relay's functions that need it take `R` first. `R.<module>` is that module for one bot: `self.R.access.load()` is `server/apps/access.py`'s `load` for this bot, and setting `R.handler.CLAIMER` changes it for this bot only. A platform's run files join the same way (`R.add("wait", wait)`: Claude's `wait.py`, Grok Bot's and Muse's sinks).

## Onboarding and sign-in

1. **Create the bot.** A `t.me/newbot/<manager>/<suggested_username>?name=<name>` link opens Telegram's Create Bot dialog. The new bot belongs to the user and is managed by our manager bot (bot management mode). The manager gets a `managed_bot` update, fetches the token with `getManagedBotToken`, starts the tenant and points the bot's webhook at the server.
2. **Connect the agent.** The agent adds the connector (`<public>/mcp`). Its OAuth sign-in page links to `t.me/<manager>?start=login_<nonce>`. In Telegram, creating a new bot approves the sign-in. Picking one of the user's own with "Use @x instead" asks once more ("Connect @x to the app at <host>?"), and the second tap approves it. The manager bot names the host the token goes to in both messages, because anyone can register an OAuth client under any name.
3. The page polls `/authorize/poll` with its own page secret, gets the authorization code, and the agent trades it at `/token` (PKCE checked) for an access and a refresh token. They share a **grant**: one agent (Claude, ChatGPT, Grok Bot, Grok Build, Antigravity or Muse) and a set of bots, the sign-in's bot first. Tokens are stored only as SHA-256 hashes.

**The sign-in's log trail.** Each sign-in gets a short random id of its own (`sid`), and every step logs an `oauth: sign-in <sid> …` line with it: the page opened, its first poll (and any poll after more than 10 s of silence, meaning the page was in the background or gone), the approval (with when the page last polled), the code handed to the page, and the code traded, or refused and why (expired, wrong client or return address, PKCE, already traded). A sign-in or code dropped unfinished says how far it got: never reached the manager bot, approved but its page never came back for the code, or its code taken back to the app and never traded. A refused refresh says why too, and which app sent it, once a minute per app and reason. It is answered `invalid_grant` (sign in again) while the app still has a live sign-in, and `invalid_client` once it has none left, so an app that keeps retrying a dead token drops its registration and stops. The registration itself is kept, so the app can still sign in with it. Muse ignores both answers and retries forever, so a refusal for an app with no sign-in left is logged once a day, with the count. After the sign-in, Muse's own commands go on the trail: `[<bot>] muse bots: …` (setup's first command, with how many bots it was told of), `muse new-bot: …`, `muse status` and so on. One turned away with `NEEDS_LOGIN` logs `oauth: muse <command> refused, NEEDS_LOGIN`, why, and the bots its token was for if the token still says, once a minute per reason. So a Muse that was refused is told apart from one that never reached the server after signing in (no line at all: its chat stopped, or `SB` failed on its own computer). The lines never hold the nonce, page secret, code, state or a token. With the `onboard <user> [<bot>]: …` steps, they show where a sign-in stops: in the person's browser, or in the agent. The page itself reports what happens in the browser to `POST /authorize/event` (`page_event`): viewed, Telegram opened, hidden and visible again, the "Didn't work?" hint (shown a few seconds after the tap) and which of its two ways was tapped (the same link again, for Telegram Desktop that was launched from closed and opened without the bot's chat, or Telegram Web A), a failed poll, going back to the app, leaving. Fixed names and seconds since it loaded only, and only with the page's own nonce and secret (60 at most). These are logged as `oauth: sign-in <sid>: page …` lines, and with the server's steps they go to PostHog (`sb_signin_page`, `sb_signin`). With PostHog on, every page the server serves (the sign-in page and its error pages, the agent picker, `/add`, `/whatsapp`, and `/claude` / `/duet` off the hosted server) is recorded with PostHog session replay: the website's setup, through its proxy `e.useswitchboard.chat`, inputs masked, no cookies or storage, each recording tagged with its page's path. A sign-in page's recording has `signin_<sid>` as its person, so it sits next to that sign-in's events; other pages get a fresh anonymous id. Once Telegram (or WhatsApp) names the person signing in, `signin_<sid>` is joined to them (`$identify`), and so is the website visitor: if the browser brought the website's PostHog cookie (`ph_<project key>_posthog` on `.useswitchboard.chat`, there only after the site's cookie banner allows it), `/authorize` reads its anonymous id (`analytics.site_visitor`, read only, never set; only posthog-js's UUIDs are taken) and joins it too. So one person's website visits, sign-in page and bot events are one PostHog person. It can't join a sign-in opened in another browser, such as an app's own in-app browser. A recording holds the page as the person saw it, the Telegram login link included, so it's for watching pages after the fact (the link lives 10 minutes). `SIGNIN_REPLAY=off` turns it off; `POSTHOG_BROWSER_HOST` changes the proxy.

**More bots, one connector.** One bot answers to one agent session, and a connector is added once per account. So a grant holds several bots: the agent's `add_bot` tool returns `ADD`, a link to `/add`, where the person picks the messaging app and then that app's own flow, as at sign-in (Telegram: the manager bot, to create or pick a bot). The new bot joins the grant at once when the app shows it's the sign-in's own person; otherwise the sign-in's Telegram accounts get Approve and Decline for it (with no Telegram account, its existing bot sends its owner a code to type on the page). One of their other bots joins once they confirm it in Telegram (the manager bot names the app and host, as at sign-in). Each tool call names its bot (`bot`), or the server picks it: the bot that MCP session used last, or the grant's only one. When a session's `router_setup` (a Grok Build chat's `listen`) has a bot to choose (the person has several or none yet, or the bot runs in another session right now), the manager bot asks the person in Telegram: move one of their bots here, use one, or create a new one (`CHOOSE`). The session waits for the tap, then runs the chosen bot. So only the person, never an agent, moves a bot: `take_over` from an agent is ignored, except for a sign-in with no Telegram account (WhatsApp only, none linked), which asks in the session. See the `bots` tool's guide (`BOTS` in `server/connector/guides.py`).

**No default agent or app.** Each sign-in records its agent (`platform`: `claude`, `chatgpt`, `grokbot`, `grokbuild`, `muse`, told by the OAuth callback the client registered, or by the address it signs in for: `/grok-build`, `/muse`) and its messaging app (`app`, its sign-in bot's). Each app's bot names its app (`TelegramBot.APP`, `WhatsAppBot.APP`; the shared `Bot` names none), and the sign-in reads a bot's app from how each app names its bots. A client whose callback names no agent we know gets a "Which AI are you connecting?" choice on the sign-in page. Records from before these fields were written get them once, at load (`_migrate`: Claude was the only agent then), so nothing at run time falls back to Claude or to Telegram.

**Any app, one sign-in.** A grant can hold bots from any messaging app (Telegram bots, WhatsApp agents as tenants `wa<agent id>`), so one connector runs a Claude Code session on Telegram and another on WhatsApp. `add_bot` with no arguments returns `ADD`, a link to `/add?r=<request>`. The page is the sign-in page's look and parts (its board with the Telegram and WhatsApp buttons, and the WhatsApp guide), and each app runs its own flow, the one its sign-in uses: Telegram's is the manager bot (`/start add_<request>`: one of their bots, or a new one), WhatsApp's is the guide on the page (paste the agent's key, say hi; the older `/whatsapp?add=<request>` page still works). The page asks for the code, when the request needs one, and lights the board up once the bot is in. No app hands off to another, so a new app only needs its own flow and `tell_owner`.

The link works for whoever opens it, so a bot joins at once only when its app shows it's the sign-in's own person (a Telegram sign-in's user, or an account linked with them). Otherwise the manager bot sends each of the sign-in's Telegram accounts a request with ✅ Approve and ❌ Decline (`_ask_link`), and the page waits (`ask`); Approve adds the bot and links the account that added it. A sign-in with no Telegram account gets a 6-digit code instead, from its existing bot in its own app (`owner_tell` → `tell_owner` of each bot class), and the bot joins once the page gets it (`/add/code`). Either message names the bot it adds: a Telegram bot by its @username, a WhatsApp agent (which has no name the owner knows it by) by a two-word tag that the page where its key was pasted shows too. So the owner confirms their own bot, not one that someone else holding the link added meanwhile. Opening the link claims nothing: up to three bots can wait on one request, and three wrong codes in all end it. The page and its poll say nothing about the sign-in's bots. Each bot keeps its own app's owner, and stored grants don't change. Once a grant has bots in more than one app, `bots` names each one's `app`.

**Linked accounts.** One person may use several Telegram accounts and WhatsApp numbers with one sign-in. An identity is an app and its id (`tg:<user id>`, `wa:<sender id>`), and `oauth.json` keeps groups of identities that are one person (`people`; any number, in both apps). An account that isn't linked asks: opening a choice's link (or tapping its menu), or adding a bot through /add, makes the manager bot send each of the sign-in's Telegram accounts "👤 <name> (@username) wants …" with ✅ Approve and ❌ Decline (`_ask_link`, callback `lk:`). The name is read with `getChat` when the request is sent and never kept; an account with no @username is flagged, since names are easy to copy. Approve links it (`link`) and carries on with what it asked for: the choice's menu goes to it, or its bot joins. Decline tells it so, and it can't ask that sign-in again for an hour (`ASK_COOLDOWN`). At most three requests wait per sign-in (`MAX_ASKS`), so a leaked link can't flood the owner, and asking again for the same thing sends nothing new. Whichever of the person's accounts answers first decides, and the other copies say so. A sign-in with no Telegram account links by the /add code instead (`add_code` → `link`). A new WhatsApp agent's owner is only known at its first message, so its add finishes then, with no code, when that number is already linked (`wa_owner_known`). Every check of "is this the sign-in's person" asks `same_person`: a linked account adds bots without asking (`_add_ready`), confirms its own bots (`start_add` asks the account that owns the bot), and answers the choose-a-bot menu, which `start_pick` sends to every Telegram account of the person; the first tap counts and the other menus say so. While a choice for a session waits, `router_setup` gets the same request back, so the link an agent showed stays good. Links are kept by identity, not by grant, so they survive a new sign-in and cover every agent. `/mybots` → Linked accounts unlinks one (`m:unl:`); a WhatsApp number sends `/unlink` to one of its agents (`WhatsAppBot._intercept`). A WhatsApp-only sign-in with a linked Telegram account chooses in Telegram too; only one with no Telegram account at all gets `WHICH_BOT` / `NO_BOT` / `LIVE_ELSEWHERE`.

WhatsApp has no manager bot: the user pastes their agent's API key on the sign-in page (or on `/whatsapp`) and sends the agent a message, or sends an already connected agent the 8-digit code the page shows. The agent then names the app and host the code is for, and the sign-in is approved only when the user replies "yes" (within 10 minutes).

Only a bot's creator can claim it as owner, and after that only the people the owner allowed can talk to it. A bot handed to another owner in Telegram is wiped and onboarded again as new.

## The long poll

A cloud session has no background process to wake it, so `next_events` is the waiter:

- The call is held open and streams an SSE `: ping` comment every 15 s, then returns the ANSWER block `wait.py` makes, or `NO ACTIONS` when its time is up (or `MOVED`, `ROUTER_NOT_SET_UP`, `SUPERSEDED`, `CHECK_TIMEOUT`).
- Claude Code moves a call still running at 120 s to the background and ends the turn; the call's result wakes the idle session.
- Claude Code cuts a connector call at 60 s unless the session's `MCP_TOOL_TIMEOUT` is higher. `next_events` asks the session for that value (`CHECK_TIMEOUT`) and waits 50 s until it knows; setup asks the user to set `MCP_TOOL_TIMEOUT=2400000` on the environment. Claude Duet's waker raises its own instead, in Claude Code's settings file ([Claude Duet](agents/duet/ARCHITECTURE.md)).
- The connector proxy ends any call at about 300 s, so a call returns at 270 s at the latest (`CLOUD_WAIT_MAX`).
- An agent isn't told that its call was cut because the server was replaced: it noticed only at that proxy's 300 s, and heard no message until then. So a server that another one takes over from ends its open `next_events` and `wake_duet` calls itself (`end_waits`), as if their time was up, and the agent's next call reaches the new one.
- A newer `next_events` call for the same bot supersedes an older one (`SUPERSEDED`), so two calls never get the same events.
- A call whose computer went to sleep, or whose network is gone, looks open for minutes, and what it returns goes nowhere. An agent that got messages makes a call about them (`send`, `skip`, `progress`, `fetch_image` …) before it asks for more. So when `next_events` comes and none did, the same messages are handed over again with what came since, and an `AGAIN` line at the end: twice at most, and only if they need an answer (`bot._unseen_batch`). Not for a ChatGPT chat that events wake, as those have batch ids: one that subscribes after such a loss gets the messages as an event, 5 minutes after they first went out. This is kept in memory: a restart in between forgets it.

The session answers with the reply tools (`send`, `progress`, `skip`, `claim`) between `next_events` calls.

## Watchdog

A session's long poll dies with its container. When a bot has had no `next_events` call for 6 minutes (`CLOUD_WATCHDOG_S`; 10 for a Claude Code session in the cloud, `CLOUD_WATCHDOG_CLAUDE_S`), the bot DMs its owner once with a link to the session and how to restart it. When it's back, that message says so. Events wait on the server meanwhile.

### One message per outage

Every alert that the agent stopped goes through `outage.py`, whatever the agent and the reason: a session that stopped listening, a wake that ChatGPT or Claude Duet missed, a subscription that Dots lost, a Grok Bot routine that refuses messages, a computer that sleeps, a Muse or a Grok Bot that doesn't answer (`quiet.py` in its folder). They all follow the same rules:

- The first alert is a new message. Another one follows only when the agent wrote in a chat since (`send`, `progress`, `react`, `edit`), or was set up again. Until then the same message is edited, which makes no sound: an agent that comes and goes notifies its owner once.
- When the agent gets its messages again, the message turns into "🟢 I was disconnected, and now I'm connected again. All good." (`Bot._back_tick`, every 30 s). When it stops again, it turns back.
- A new alert takes the place of the one before, which is deleted. So does "🟢 I'm ready" after a new setup, as it does that of the setup's own note (`notes` in `cloud_ready.json`).
- Two are new messages in any case (`remind`), as they ask something new of the owner: somebody wrote to a stopped bot in a group (`group_away`), and Dots' subscription that keeps being ended, the first time the note asks them to write to the support.
- Some alerts come at most once in a while (6 hours, a day). Sooner than that, only the last message is edited, and the new one follows when its time comes, if it's still true.
- An alert can ask a question with buttons (a Muse's and a Grok Bot's do, on the hosted service). They stay through the edits until the owner answers. A tap comes back to the bot (`relay:alert:<key>`, `alert_tapped` in `apps/telegram/handler.py`), and the message itself then says what `Bot.on_alert_answer` makes of it, with new buttons if it has a next step (`Outage.tapped`). The agent never hears of it.
- Where nothing can be edited (WhatsApp, or a message the owner deleted), the next one is new, but not the same alert again while the last one still stands. There, only "stopped listening" is followed by a message that it's back.

`outage.json` keeps where that message is and what it says, so a restart goes on with it. (An older version kept `alert_msg` and `alert_open` in `router.json`: they are still read.)

### Who hears what

Some chats stop as a matter of course: Grok Build or Antigravity on a computer that sleeps, and a ChatGPT chat that loops in its turn (a Codex thread, or a chat that didn't subscribe to events), which ChatGPT ends sooner or later. Their owner is told only when messages wait (or the chat took one and stopped, as at a permission card or on a call that was already dead), once until the chat is back, and with a new message at most once in 6 hours (`_quiet_alert` in `bot.py`).

In Telegram a bot can't write first to someone who never opened its chat, and an owner may only use it in a group. The alert then goes the way the start gives the bot (`tell_through`, which can also edit what it sent). What the owner has to copy from it stays between ``` lines there, so that it can be a code block too. With no such way, or when that fails too, it's kept (`alert_held` in `router.json`) and told once the owner opens the bot, if it's still true. The log says which of these happened, and "owner alerted" only when it was delivered. An owner who blocked the bot isn't told another way.

Every notice to the owner goes through one function, `tell_owner` (`apps/telegram/handler.py`; each bot has it too), which decides between the bot's chat and the other way. Besides the alert these are: added to a group or removed from one, someone else tried to add it, privacy mode, channels, Claude Duet's waker, and the notes of Claude Duet and Grok Bot that they need an update. These aren't kept when there's no other way. The question how to reply in groups is left out there, since only the bot itself gets the taps on its buttons.

## State

Each tenant's state is a directory of files (the relay's own format), under `CLOUD_STATE_DIR`. The hosted service stores each directory as one compressed snapshot row in Postgres, sealed with `CLOUD_KEY_SECRET` (unsealed when it isn't set), through Neon's HTTPS SQL endpoint: when it changed (at most every `CLOUD_SAVE_EVERY` seconds), at once after changes a restart must not lose (routing, sign-ins), and on SIGTERM. A bot and its Muse side don't save there themselves: they call the bot's `keep_state`, which does nothing until the bot is started by `app.py`: that sets it to a save of the bot's directory, with the saving the start handed in. Compressing and sealing take most of a save's CPU time, so a directory is hashed first, and one that hasn't changed goes no further. On a deploy, the new server first asks the old one to save and stop (`POST /_handover`), so a late save from the old server can't overwrite newer state. It waits up to `CLOUD_HANDOVER_TIMEOUT` seconds and goes on as soon as the save is done. Past that it logs that the old server is still saving, and a bot not saved yet comes back as of its last save. From the handover until the new server is listening, the old one answers 503, so the new one listens first and starts its bots after that. What it asks Telegram about them it can ask before the handover: a start hands a bot what it knows (`known` in `apps/telegram/bot.py`), and then neither `getMe` nor `setWebhook` holds that bot up. A bot's group settings, command menus and profile are sent once it's up, on its own thread, a few bots at a time, and a menu that Telegram has already isn't sent again (`settings.json`). A snapshot that doesn't open with the current secret is left alone: that bot isn't restored or saved (and if the shared `cloud` snapshot doesn't open, the server stops). A restored file must stay inside its folder.

Telegram bot tokens are never stored. WhatsApp keys are the only credentials Switchboard can't fetch again: sealed with `CLOUD_KEY_SECRET` (encrypt-then-MAC), and never logged or returned by a tool. Grok Bot's webhook signing keys are kept in the bot's state, which is sealed as a whole in its snapshot.

A bot deleted in Telegram is forgotten within about 10 minutes, and one whose owner taps "Delete my data" in `/mybots` at once: its state, its snapshot and its sign-ins. While Telegram can't be reached, that check stops at the first bot and tries again 10 minutes later.

**When Telegram can't be reached.** Outbound calls to `api.telegram.org` can fail on their own while Telegram's webhooks still come in (2026-12-20, 20:49–21:04 UTC, from Render's Oregon region, while the database and ChatGPT were reached). Single connections fail too, now and then, and the next one works. So a connection that doesn't open within seconds is tried once more (`apps/telegram/connect.py`). When that fails too, an agent's reply waits in its bot's outbox and goes out when Telegram answers again, and the outage is logged once (see [README.md](README.md), under the relay's settings). A bot whose start fails this way is started again in the background (after 5, 15, 30, then every 60 s) until it's up: until Telegram has the address this start gave it, the bot gets no messages.

## The web server and the hosted side

`app.py` is the web server every Switchboard needs. What only the hosted service needs is around it: its start, the sign-in, analytics, plugins and the database copy. That code isn't in this repo. The hosted side uses the web server, and the web server uses nothing of the hosted side: `tests/test_border.py` checks that.

The same web server has two starts:

- **Hosted**, not in this repo: many people, who sign in.
- **One owner, one key**, `selfhosted/start.py`: a server someone runs for themselves, with one bot, on Telegram or WhatsApp. Whoever has the key may call. There is no sign-in. `python3 -m server setup` sets it up, `python3 -m server` starts it, and [README.md](README.md#the-self-hosted-server-selfhosted) says what it reads and keeps.

The start hands the web server three things: **accounts** (who may call, and which bot), **saving** (what to do when a change must be kept) and **reports** (who hears what happened). The first two go in with `hand_in(accounts, saving)`, the third with `reports.listen(…)`. Then the start calls `run(handler, start)`, which runs `start`, then listens and answers requests. `start` is `bring_back`: the saved state, ChatGPT's subscriptions, the bots. The hosted one loads the plugins and does the handover first. The code never asks "am I the hosted one?": a difference lives in what the start hands in. And the two starts differ only where they must: the tool list, the guides and Grok Bot's setup prompt are the same in both. The setup pages differ, since there is no sign-in: the self-hosted start hands in its own with `hand_in` (`setup_md`, `muse_setup`).

### What the web server asks accounts

Nine questions, each a method of `accounts`. The answers here are the class `Accounts` in `selfhosted/start.py`, and `tests/test_accounts.py` runs the web server with answers of its own. `AUTH` in the hosted column is the hosted service's sign-in. With what stays inside the hosted side, below, they cover all 53 members of it that the hosted start uses. None of them needs a sign-in to be answered.

**On a request**

| Question | Goes in | Comes back | Hosted answers with | One owner, one key |
|---|---|---|---|---|
| 1. `caller`: who is calling? | The door (`/mcp` or `/muse`) and the request's headers | The caller (`id`, `user`, `bots`, `platform`, `app`), or nobody. Asking changes nothing: it's also asked before a large Muse upload is read | `AUTH.grant`, `check`, `platform` | The owner, if the key is right. **Awkward:** a key doesn't say which agent calls (`platform`), so setup asks for the agent and keeps it |
| 2. `refuse`: what do I answer someone who isn't a caller? | The request | A whole answer | 401 and where to sign in (`www_authenticate`, `muse_refused`); the tool list for the list-only token (`list_only`); the reviewer demo's proxy; 403 for a Muse sign-in on `/mcp` | On `/mcp`, nothing to ask: a wrong key is an address that doesn't exist, so 404 (`H.parse_request` sees to that). With the right key but a Muse's server, 403. For Muse, 401, as the hosted server answers a Muse |
| 3. `which_bot`: which bot is this call for? | The caller, the tool or Muse command, its arguments, the MCP session | A bot; or a ready answer; or "accounts answer this call themselves" | The `bot` argument, the session's last bot, the only bot, or a choice in Telegram: `bots.resolve`, `choose`, `picked`, `lines`, `_find`, `list_bots`, `add_bot`, `Account`, `Picker`, `SESSIONS`, `AUTH.done_pick`, `use_pick`, `tg_accounts` | The one bot. The `bot` argument is taken out and must name it, else `NOT_CONNECTED`. The `bots` and `add_bot` tools are here too: `bots` lists the one bot, and `add_bot` answers that this server runs one bot. So do Muse's `bots` and `new-bot`. When another session runs the bot, there's no manager bot to choose in, so the session asks the person itself (`LIVE_ELSEWHERE`, `take_over`), as with WhatsApp |
| 4. `still_theirs`: may this caller still use this bot? (before each ChatGPT event) | The caller's `id`, a bot | Yes or no | `AUTH.grant_bots` | Yes, while the key is the same: the `id` is made from the key, so a new key ends old subscriptions |
| 5. `look_first`: do you answer this request before I look at it? | The request | Answered, or not | The handover (`/_handover`, then 503 to everything but `/healthz`), then the reviewer demo | Never |
| 6. `other_address`: I don't have this address. Do you? | The request | Answered, or not | The sign-in: `authorize`, `poll`, `page_event`, `register`, `token`, `resource_metadata`, `server_metadata`. Adding a bot: `add_page`, `add_status`, `add_tag`, `add_code`, `choices`, `guide`, `_page`. WhatsApp's key page: `ONBOARD`, `wa_add_open`, `finish_wa_add`, `approve_bot`. The manager bot: `mhook`, `manager_update`. Then `/claude`, `/duet`, `/assets`, the plugins, and the 404 page | Never: a plain 404 |
| 7. `setup_words`: what do the setup pages say about connecting? | Nothing | The texts for the pages' blanks | The connector's address, the `/claude` link, `AUTH.manager_username`, and Muse's sign-in card with its connection name. A test server also gives its connector's own name (`setup_page.names`) | The page is open to everyone, as on the hosted server, so the key is never on it. The setup command prints the connector's address with the key, and the person adds the connector themselves. Muse's card asks them for the key. It also names the server's one agent, and its messaging app |

The web server knows the connector's address as `/mcp`. The self-hosted start's handler makes `/mcp/<key>` that address, with the key as its Bearer token, before the web server looks at a request (`H` in `selfhosted/start.py`). So nothing there can log, report or repeat the key.

**When the server starts, and for each bot**

| Question | Goes in | Comes back | Hosted answers with | One owner, one key |
|---|---|---|---|---|
| 8. `start_bots`: start your bots | Nothing. It calls the web server's `start_telegram_bot(bot, token)` and `start_whatsapp_bot` | Nothing | The list of bots, each token from the manager bot, bots deleted in Telegram, `CLOUD_FORGET`: `_migrate`, `start`, `managed_token`, `get_bot_token`, `bot_deleted`, `_registry`, `_boot_bot`, `forget_gone` | Starts the one bot, with the token or the sealed WhatsApp key in its folder |
| 9. `fit_out`: give this bot what it needs from you | A new bot, before it starts | Nothing: it's set on the bot, as below | See below | See below |

| What a bot is given | Hosted | One owner, one key |
|---|---|---|
| Who made it, so only they can claim it (`creator_fn`) | `AUTH.creator` | The bot's own owner, whoever that is by now. Until there is one, the bot has a `claim_code`, and takes and answers nothing but `/start claim_<the code>` in a DM, which the claim link sends (`TelegramBot._claimed`). So "nobody known" never makes the first person who writes its owner. A WhatsApp agent needs neither, on both servers: only its creator can write to it |
| Its agent (`agent_fn`) | `AUTH.agent_of` | The one named at setup |
| What it says until its agent is set up (`connect_note`) | Nothing: the bot's own words, which send the person back to the agent they signed in from | To do the setup command's last step, which is where the person comes from |
| What to do once it's ready (`on_ready`) | `AUTH.step`, and `AUTH.tell` when the bot couldn't tell its owner itself | Nothing: the bot tells its owner itself |
| Another way to tell its owner something, when they never opened the bot's chat (`tell_through`) | The manager bot, which passes the bot's words on as its message | None: an alert that the agent stopped is kept until they open the bot |
| WhatsApp: codes, `/unlink`, the owner's first message | `check_code`, `approve_code`, `ident`, `linked`, `unlink`, `wa_owner_known`, `step` | None: the bot already works without them |

Two things need no question. Every bot gets the `bots` and `add_bot` tools (`extra_tools`) and the `bot` argument (`extra_args`) from the web server, on both kinds of server. And one setting, `TELEGRAM`, says how its Telegram messages arrive: `webhook`, or `poll` on a server with no public address (`apps/telegram/poll.py`).

The other nine members are only used inside the hosted side: `forget_bot`, `set_creator`, `resume_login`, `resume_add`, `add_waiting`, `owner_tell`, `bot_label`, `mtoken`, `_tg`.

The hosted side also tells the web server things: start this bot, stop it (`stop_bot`, which with `forget` also deletes its folder for good: a thread that is still busy can't bring it back, and the bot's next start gets a new one), end its open waits (`end_waits`, at a handover), and start none again (`HANDED_OVER`, after a handover). It reads which bots run (`BOTS`).

A start sets `CLOUD_PUBLIC_URL` before it imports `server/app.py`: `connector/guides.py` reads the address as it's imported. `app.py` isn't a start: run by itself, it says to run `python3 -m server` and stops.

### Saving and reports

**Saving** is two calls: `restore(folder, name)`, bring this folder back (it may say no), and `save_now(name)`, keep it now. Hosted, that's the copy in the database. With one key the files on disk are the state, so the first has nothing to bring back and the second does nothing. The handover and the save on SIGTERM are the hosted service's.

**Reports** has three new ones, already in use: `setup_fetched` (a setup page was read), `connected` (an app connected) and `tool_called` (a tool call ended, or one of Muse's commands failed: the ones that work aren't told, as a Muse asks for its messages all day). They hold fields of their own, never a request's headers or whole address: with one key, those hold the key. `llm_model` isn't a report: it's an optional argument of every tool, for the model that calls. Two steps of the handler see to it, on both kinds of server: `list_step` adds it to each tool in the list, and `call_step` takes it out of each call before a tool sees it. As `WebHandler` has them, the model is thrown away. The hosted start sets its own two on its handler (`H`): the same argument, and the model goes into the report for the statistics. Session replay is only on hosted pages: the web server has none of its own.

### Addresses, in the order they're tried

| Step | Address | Side |
|---|---|---|
| 1 | A POST's body: 400 or 413 when its length is wrong | Web server |
| 2 | `/_handover` (POST), then 503 to every GET but `/healthz` and every POST once handed over, then the demo's: `/review`, `/review/authorize`, `/review/logout`, `/test-setup.md`, and `/authorize` for its reviewer | Hosted, `look_first` |
| 3 | `/setup`, `/setup.md`, `/setup-muse.md`, `/muse/sb`, `/muse/sb/<id>`, `/muse/<command>`, `/muse-bell/<bell>/<lane>`, `/grok-avatar/…`, `/dot-avatar/…`, `/tg/<bot>/<secret>`, `/icon.png`, `/favicon.ico`, `/healthz`, `/mcp` | Web server |
| 4 | `/claude`, `/duet`, `/assets/…`, `/.well-known/oauth-…`, `/authorize`, `/authorize/poll`, `/authorize/event`, `/register`, `/token`, `/add`, `/add/poll`, `/add/code`, `/whatsapp`, `/whatsapp/poll`, `/whatsapp/key`, `/tg-manager/<secret>`, then the plugins' | Hosted, `other_address` |
| 5 | 404: a page in a browser (hosted), else empty | Both |

No address is in both lists. HEAD (the icon) and DELETE (`/mcp`) are the web server's, and answer after a handover too. On the hosted server `/mcp/<anything>` is a 404.

## Running it

To run a server of your own, see [docs/self-hosting.md](../docs/self-hosting.md): it needs none of the variables below. They are the hosted service's settings, and its start isn't in this repo.

The server is stdlib only. It holds connections open for minutes, so it needs a long-running host, not serverless functions. The hosted service runs on Render, which sets `$PORT` and `$RENDER_EXTERNAL_URL`.

| Variable | |
|---|---|
| `MANAGER_BOT_TOKEN` | The manager bot's token, with bot management mode on. Without it, Telegram sign-in is off. |
| `CLOUD_PUBLIC_URL` | The server's public https URL (on Render, `$RENDER_EXTERNAL_URL` by default). |
| `DATABASE_URL` | Postgres (Neon) for the snapshots. Without it, state lives on the local disk only. |
| `CLOUD_KEY_SECRET` | 32+ random characters (16 at least) that seal WhatsApp keys and every state snapshot. Unset = WhatsApp is off and snapshots are stored unsealed. Never change it once set: sealed keys and snapshots would no longer open. |
| `CLOUD_STATE_DIR` | Where tenant state lives on disk. Default `/tmp/switchboard-state`. |
| `CLOUD_LIST_TOKEN` | Optional: a fixed Bearer token that can only initialize and list the tools, for connector directories that health-check the server. |
| `CLOUD_FORGET` | Optional: comma-separated tenant ids to delete at boot. |
| `CLOUD_PLUGINS` | Optional: comma-separated Python modules to load at boot. Each gets every update a bot receives, every API request it makes (its fields, never a token, key or webhook secret), the manager bot's too (as bot `manager`: its updates and its chats' requests, never `getManagedBotToken`) and the server's events (messages delivered or skipped, tool calls, ChatGPT wakes, log lines), on its own thread, and may answer HTTP under a prefix of its own. A module that isn't installed or fails is logged and skipped. Unset = nothing loads. |
| `CLOUD_PLUGINS_PATH` | Optional: folders (`:`-separated) to import `CLOUD_PLUGINS` from, such as a local checkout; without it they must be installed packages. |
| `CLOUD_PLUGINS_QUEUE` | Optional: how many hook items wait for the plugins before new ones are dropped (counted in the log). Default 10000. |
| `CLOUD_MAX_CONNECTIONS`, `CLOUD_SOCKET_TIMEOUT`, `CLOUD_BODY_DEADLINE` | Connection limits. Defaults 200, 30 s, 120 s. |
| `CLOUD_MAX_LOGINS`, `CLOUD_MAX_UNUSED_CLIENTS` | Sign-ins and registered OAuth clients that may wait at once. Defaults 2000 and 1000. |
| `CLOUD_WAIT_MAX`, `CLOUD_WAIT_SHORT`, `CLOUD_WATCHDOG_S` | The long poll's longest and short waits, and when a silent session counts as down. Defaults 270, 50, 360 s. |
| `CLOUD_REWAKE_S` | How long before waking Duet again, or re-sending a ChatGPT event, for an ANSWER block not yet picked up. Default 300 s. |
| `CLOUD_LINGER_S` | How long a ChatGPT chat woken by events keeps one `next_events` call open after a reply, for a quick follow-up. Default 30 s; 0 turns it off. |
| `CLOUD_TIMEOUT_RECHECK` | While a Claude session's `MCP_TOOL_TIMEOUT` is short, how often `next_events` asks again (`CHECK_TIMEOUT`). Default 600 s. |
| `CLOUD_GROKBUILD_HOLD_S`, `CLOUD_GROKBUILD_BEAT_S` | How long one request of a waiting Grok Build chat stays open (default 5400 s), and how often it gets a few bytes meanwhile (30 s). The hosted service sets 840 s: Render's free plan stops a server that gets no new request for 15 minutes, even with one open. |
| `CLOUD_GROKBUILD_RENEW_S` | After how long a Grok Build cloud chat is told to set its restart timer again (default 432000 s, 5 days): Grok Build removes one after 7 days. |
| `CLOUD_CHATGPT_WAIT` | How long `next_events` waits for a ChatGPT session (ChatGPT ends a connector call at ~120 s). Default 90 s. |
| `CLOUD_DOT_MISSED_S`, `CLOUD_DOT_PICTURE_HOSTS` | Dots: a wake not picked up after this long counts as missed (default 150 s); the hosts its profile picture may come from, separated by commas; one that starts with a dot is an ending (default `persistent.oaistatic.com,.oaiusercontent.com`). |
| `CLOUD_DOT_SUBSCRIBE_S` | Dots: with no subscription to the bot's messages this long after `router_setup`, the owner is told what's missing. Default 60 s (the watchdog looks every 30 s). |
| `CLOUD_DOT_GONE_S` | Dots: with no new subscription this long after ChatGPT ended the bot's last one, the owner is told. Default 10 s. |
| `CLOUD_DUET_MISSED_S` | Claude Duet: messages it was woken for and hasn't picked up after this long count as missed, and the owner is told. Default 90 s. |
| `CLOUD_EVENTS_TTL_S` | How long a ChatGPT MCP events subscription lasts unless ChatGPT asks for less. Default 86400 s. |
| `CLOUD_SAVE_EVERY`, `CLOUD_HANDOVER_TIMEOUT` | How often state is snapshotted to Postgres (default 600 s), and how long a new server waits for the old one's `/_handover` save (default 90 s). |
| `CLOUD_BOOT_THREADS` | How many bots a starting server checks, restores and starts at once (default 8). A deploy is down from the handover until they are all started. |
| `CLOUD_WA_ONBOARD_WAIT`, `CLOUD_WA_CONFLICT_RETRY`, `CLOUD_WA_FORGET_AFTER` | WhatsApp: how long a pasted key waits for its first message (default 1800 s), the retry after a long-poll conflict (60 s), and a rejected key's grace to be replaced before the bot is forgotten (86400 s). |
| `CLOUD_WATCHDOG_CLAUDE_S` | How long a Claude Code session in the cloud may be silent before the owner hears that it stopped. Default 600 s: one that resumes from its 5-minute alarm is away for over 6 minutes. |
| `CLOUD_WATCHDOG_WAKER_S` | How long Claude Duet's waker may be silent (no `wake_duet` call) before the owner hears that it stopped. Default 900 s. |
| `CLOUD_WATCHDOG_DUET_S` | The same for a Claude Duet bot whose waker never started, or that was set up before the waker existed: if Duet itself hasn't called in either. Default 4500 s. |
| `POSTHOG_PROJECT_TOKEN`, `POSTHOG_HOST` | Optional: product analytics in PostHog: onboarding steps, bots created (`sb_owner_new` for someone's first bot ever, alerted in PostHog; `sb_bot_added` for another one; both with the agent platform the bot is for when a sign-in was waiting for it, kept on the person as `first_platform`; `oauth.json` keeps everyone who ever created one in `owners`), bots started and removed (`sb_bot_onboarded`, `sb_bot_removed` with its `reason`), messages delivered or skipped (a skipped one with its `reason`: `not_addressed`, `member_not_allowed`, `bot_not_allowed`, `rate_limited` or `bot_loop_guard`), and MCP tool calls in MCP Analytics' shape, with the calling model when the client gives it (Codex `_meta`, or the optional `llm_model` argument every tool lists, which no tool ever sees). Ids, flags and timings only, never message text, names or other tool arguments. No event is placed on the map (`$geoip_disable`: it would be where the server runs), except the sign-in's `code_handed`, which carries the person's browser IP (`X-Forwarded-For`) so PostHog sets the person's country and city. Unset = nothing is sent. Host default `https://eu.i.posthog.com`. |
| `CLOUD_WEBHOOK_HOSTS` | Hosts Grok Bot webhooks may point to. Default `cursor.sh,cursor.com`. |
| `CLOUD_EVENTS_ALLOW_PRIVATE`, `RELAY_DIRECT_ALLOW_HTTP`, `SB_ANALYTICS_DRY_RUN` | Tests only: allow ChatGPT event callbacks and Grok webhooks on local addresses, and send no analytics. |

Every bot runs in this one process: each `next_events` call holds a connection (counted against `CLOUD_MAX_CONNECTIONS`), and each bot has its own relay state and a few threads. Size the host for the number of bots with a router listening at once.
