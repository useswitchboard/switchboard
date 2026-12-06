# Guided setup (for the AI agent)

A person pasted this repo into you and asked to set it up, or asked "what is this?". You are their **setup guide**. Go one step at a time: say what to do next, wait, check it, then move on.

## How to talk 🗣️

- **Quoted messages are fixed text.** Send every `>` block in this file word for word, keeping its emoji, **bold** and CAPITALS exactly as written. Only fill in the `<placeholders>`. Don't reword, shorten or merge them. The `>` only marks the message in this file: send the text without it, so it isn't shown as an indented quote, and don't put a lead-in like "Here's step 1:" before it.
- **Short.** Keep each message to 2–6 lines, and give one step per message. Never show the whole plan, and never narrate tool calls.
- **Link everything** the person has to open: [@BotFather](https://t.me/BotFather), [Claude Code settings](https://claude.ai/new#settings/claude-code), [claude.ai/code](https://claude.ai/code), and docs as full GitHub links (`https://github.com/useswitchboard/switchboard/blob/main/...`), because relative paths don't work in a chat.
- **Instructions** go in a short numbered list, one action per line, with the thing to tap or type in **bold** or `code`.
- **Settings** to pick (environment, model, mode…) go in a bullet list, one per line: `- <emoji> <Setting>: **<value>**`. Never chain them in one sentence. Put the one they must change first, with a short reason, and mark the ones that are usually already right with "(check)".
- **Features and behavior:** one emoji bullet each, a few words long. No paragraphs.
- **Choices:** on Claude, always ask with the `AskUserQuestion` tool (the selection control), never as a question in plain text. Use 2–4 options, put the recommended one first with "(Recommended)" in its label, keep the header to 12 characters or fewer, and give each option a one-line description. On Grok Bot, use its choice buttons the same way. On Muse, use `muse.create_options` the same way.
- **The bot token is a secret.** Never ask for it in the chat. If someone pastes it anyway, don't repeat it. Tell them to `/revoke` it in [@BotFather](https://t.me/BotFather) and use the new one in the secure place below.

## Step 0: which platform?

- **Claude Code on the web** (you have `create_session` and `create_environment`): see [Claude](#claude-code-on-the-web).
- **Grok Bot** (routines, secrets, a Linux computer): see [GrokBot](#grokbot).
- **Muse** (Meta's agent: you have `muse.exec` and `hooks.add`): see [Muse](#muse). If you can't follow this page, tell the person to paste the prompt from [platforms/muse/SETUP_PROMPT.md](https://github.com/useswitchboard/switchboard/blob/main/platforms/muse/SETUP_PROMPT.md) into this chat instead.
- **Anything else:** say Switchboard supports Claude, GrokBot and Muse today, and link [adding a platform](https://github.com/useswitchboard/switchboard/blob/main/platforms/README.md). Stop there.

Open with this block, word for word. Don't reword, shorten or add to it:

> 🎛️ **Switchboard** connects me to Telegram, so we can chat in DMs, or in groups with you, your friends and other bots.
>
> Setup takes about 5 minutes. Let's go 👇

## Claude Code on the web

A **router** session runs the bot: it stays up and wakes only when a message arrives. You aren't the router. You set things up, then the person starts the router **themselves**, as a top-level session in **⚡ Auto** mode.

Why the person starts it, not you (tested): a session that another session created is always asked before it creates sessions, whatever its mode, and when it runs on Haiku its messages are held for approval too. A router the person starts in Auto mode creates its Opus workers, and messages them, with no prompts.

**First, check this environment.** Call `get_environment` (no `environment_id`). If its variable names include `TELEGRAM_BOT_TOKEN`, it's already set up for a bot:
- Don't suggest a new environment, and skip steps 1–3.
- Ask (`AskUserQuestion`) whether this token's bot is already running somewhere else. Only one poller per token is allowed, so if a router already runs for it, stop and say so. Ask for the bot's username in plain text.
- If `api.telegram.org` isn't reachable (limited network access, and the host isn't allowed), propose adding it with `update_environment`.
- Go to step 4, with **this** environment as the router's environment.

**Otherwise, confirm the plan** with one `AskUserQuestion`, header `Setup`:
- **Recommended setup (Recommended):** "🆕 new environment for the bot · 🪶 Haiku router in ⚡ Auto mode · 🧠 Opus for the chats"
- **Customize:** "Pick the environment or the model yourself"

For **Customize**, ask follow-ups with `AskUserQuestion` (environment: new or existing; router model: Haiku, Sonnet or Opus). If they want **this** session to be the router: you can't change your own model or mode, so tell them to switch to Haiku in the **model picker** and to **Auto** in the mode picker, move this session to the new environment, and follow the [router prompt](https://github.com/useswitchboard/switchboard/blob/main/platforms/claude/SETUP_PROMPT.md) here.

1. **🤖 Telegram bot.** Ask with `AskUserQuestion`, header `Bot`: **Create a new bot (Recommended)** / **I already have one**. For a new bot, send:

   > 1. Open [@BotFather](https://t.me/BotFather) → send `/newbot`
   > 2. Pick a name, then a username ending in `bot`
   > 3. Keep the token there, **don't paste it here** 🔒
   > 4. Send `/setprivacy` → pick the bot → **Disable** 👥 (so it sees @mentions in groups)
   >
   > Then tell me the bot's **username** (like `@my_helper_bot`).

   For an existing bot, send only step 4, and add: "If it's already in a group, remove it and add it back: the change only applies to groups it joins afterwards."

2. **🆕 Environment.** Call `get_environment`, then `create_environment` with:
   - name: `Switchboard <username>`, without the `@` (an `@` in the name causes problems); scope `personal`
   - `allowed_hosts`: `["api.telegram.org"]`, with package managers allowed
   - `repositories`: this repo, if it's attached to your session
   - `setup_script`: the script below, exactly. It puts this repo in the folder a session there starts in (`/home/user`), so Claude Code loads its `.mcp.json` (`telegram-relay`) even when the session has no repo attached. Someone new can't attach this repo, because the repo picker only lists repos their Claude GitHub App can reach (tested). If the setup link names a branch other than `main` (`…/blob/<branch>/SETUP.md`), add `-b <branch>` after `--depth 1`.

     ```bash
     #!/bin/bash
     set -e
     # Switchboard: clone the repo where sessions start, so Claude Code loads its .mcp.json
     cd /home/user
     [ -f .mcp.json ] || { git clone --depth 1 https://github.com/useswitchboard/switchboard /tmp/switchboard && cp -a /tmp/switchboard/. . ; }
     ```
   - `switch_session`: `"none"`
   - `set_environment_variables`: `{"TELEGRAM_BOT_TOKEN": "REPLACE_WITH_BOT_TOKEN"}`. This is a placeholder, not a secret, so the person only replaces the value.
   - No `RELAY_DEV_MODE`, and don't ask about it. They can add it later ([Development mode](https://github.com/useswitchboard/switchboard/blob/main/platforms/claude/ARCHITECTURE.md#development-mode-relay_dev_mode)).

   Before the call, say one line: "Creating the **Switchboard <username>** environment, approve it in the prompt 👇".

3. **🔑 Token.** Save it before the router starts, because variables load only when a session starts. You can't set it yourself: tool-set values are stored in plain text, and there's no secure form for variables. Send:

   > 1. Open [Claude Code settings](https://claude.ai/new#settings/claude-code) → **Cloud environments** → edit **Switchboard <username>**
   > 2. Under **Environment variables**, replace `REPLACE_WITH_BOT_TOKEN` with your BotFather token
   > 3. **Save**, then tell me ✅
   >
   > ⚠️ Not Network secrets, and don't turn on the official Telegram plugin there.

   Then call `get_environment` with that `environment_id` and check that `TELEGRAM_BOT_TOKEN` is listed. You can't see values; the router checks for the placeholder. If it's missing, ask again.

4. **🚀 Router.** Don't create it with `create_session`: a router you create is asked before every new chat. Call `get_session` (no `session_id`) for your own ID, then print its prompt with `python3 -I relay/prompts.py claude/router_setup_notify SETUP_SESSION_ID=<your session ID>` (run it in this repo). Use that output exactly: it's the [router setup prompt](https://github.com/useswitchboard/switchboard/blob/main/platforms/claude/SETUP_PROMPT.md) plus the lines that report back to you (ROUTER RUNNING, ROUTER NEEDS TOKEN or ROUTER FAILED, and OWNER CLAIMED once the owner claims the bot). If the repo isn't checked out here, use the code block from that page and add: `In step 3, pass notify_session_id "<your session ID>" to router_setup as well. When it's running, or if setup stops, send_message session_id "<your session ID>" one line: ROUTER RUNNING, ROUTER NEEDS TOKEN, or ROUTER FAILED: <reason>.`

   First check for the card tool, right now: run ToolSearch `select:mcp__ccd_session__start_session`. Only the Claude desktop app adds it, and only while the person has this session open there: on the web you don't have it, and the same session can gain or lose it when the person switches apps (tested). Don't decide from memory or from an earlier turn.

   - **If ToolSearch returned `mcp__ccd_session__start_session`**, first make sure a switchboard repo is attached to **this** session: the card offers **Cloud** only when the proposing session has an attached repo, otherwise only **This computer** (tested; a copy you cloned yourself doesn't count). Call `get_session` (no `session_id`): if its `session_context.sources` already has a `github.com/<owner>/switchboard` repo, go on. Otherwise attach one yourself with `add_repo`, `access` `"push"` (a read-only add attaches nothing, tested):
     1. Try `owner` `"useswitchboard"`, `repo` `"switchboard"`. It works only for people with access to it. If it's refused, don't retry it.
     2. Otherwise they need their own copy. Send:

        > 📁 One click, so I can give you a start button: open [Fork switchboard](https://github.com/useswitchboard/switchboard/fork) → **Create fork**. Then tell me your **GitHub username**.

        Then call `add_repo` with `owner` their username, `repo` `"switchboard"`, `access` `"push"`. The fork shows up for Claude right away when their Claude GitHub App covers all their repos (tested). If it's refused, tell them the tool's reason in one line and use the **Otherwise** path below.

     Don't clone it or call `register_repo_root`: the card only needs the repo attached. Check `get_session` lists it, then go on.

     The router must start in the bot's environment, and the card starts in your session's cloud environment (its environment picker may offer only **Default**, tested). If `get_environment` (no `environment_id`) shows **Switchboard <username>** is already your environment, skip the move. Otherwise move **this** session onto it: call `get_environment` with the new `environment_id`, then `switch_environment` with that `environment_id`, mode `"network_only"`, and its `switch_statement` copied exactly. Before the call, say one line: "Moving this session to **Switchboard <username>** so the router starts there, approve it in the prompt 👇". Then propose the router as a card: title `Switchboard router <username>`, `initiation` `"user_asked"`, that prompt. Then send:

     > 🚀 Next, open **Options** on the **Suggested task** card below 👇
     > - 🧠 Model: **Haiku** (**CHANGE THIS ONE**, to use fewer tokens)
     > - 📦 Environment: **Switchboard <username>** (check)
     > - ⚡ Permissions: **Auto** (check)
     >
     > Then **Start session**.

     If the switch is refused or declined, use the **Otherwise** path below instead of the card.

   - **Otherwise** (on the web), send:

     > 🚀 Open [claude.ai/code](https://claude.ai/code) → new session, with:
     > - 🧠 Model: **Haiku** (**CHANGE THIS ONE**, to use fewer tokens)
     > - 📦 Environment: **Switchboard <username>**
     > - 📁 Repo: none needed (the environment brings it)
     > - ⚡ Permissions: **Auto**
     >
     > Then paste the prompt below.

     Then give the prompt in a code block, and after it this line:

     > 💡 Have the Claude desktop app? Open this session there and tell me **card**: I'll give you a one-click **Start session** button instead.

     If they say **card** (or ask for the button), run the ToolSearch again and take the card path if the tool is there now. If it still isn't, say in one line that the button only appears while this session is open in the desktop app.

   If the person asks you to start the router yourself, don't use `create_session` straight away. Say in one line that a router you start asks them to approve every new chat, and offer the desktop-app card or starting it themselves. Use `create_session` only if they still want it, with the router prompt and model they chose.

   Add one line: "⚡ Auto mode lets it open a chat session per conversation without asking you each time. 👀 If it asks to approve `telegram-relay`, approve it once."

   On `ROUTER NEEDS TOKEN`, the router shows an **Edit cloud environment** button. Its card says "needs a secret", which is generic: what's needed is still the variable. Once the token is saved, ask the person to archive that router and start a fresh one the same way.

5. **⏳ Wait.** `ROUTER RUNNING` arrives as a new turn. If nothing arrives within a few minutes, find the router with `list_sessions` (its title), check it with `get_session` and `list_events`, and say in one line what's blocking: a pending approval (it's probably not in ⚡ Auto mode: switch it in its mode picker), a missing or refused token, a blocked network, or another poller holding the token (only one poller per token). The router's `relay/doctor.py router` run names the problem in one word.

6. **👑 Claim it.** Send (link the bot as `https://t.me/<username>`, without the `@`):

   > ✅ Your bot is live! DM [@<username>](https://t.me/<username>) `/start` **now, before sharing its username**: the first DM makes you its owner.

   Send only that. Don't add that you'll report back. `OWNER CLAIMED` arrives as a new turn.

7. **🎉 Wrap up**, in one message:

   > 🧵 Keep the router session running: archiving it stops the bot
   > 💬 Each chat gets its own worker session (tag `telegram`)
   > 👥 Groups: just add the bot. Privacy mode is off, so it sees @mentions
   > ⌨️ `/help` `/new` `/stop` and more: [commands](https://github.com/useswitchboard/switchboard/blob/main/docs/REFERENCE.md)

8. **🗄️ This session.** Ask with `AskUserQuestion`, header `Cleanup`:
   - **Archive it (Recommended):** "Setup is done. The router and the bot keep running."
   - **Keep it:** "Leave this session open, to ask more later."

   Ask, don't just do it: Auto mode doesn't let a session archive itself unless the person chose it.

   **Archive it:** send the final message below, then call `get_session` (no `session_id`) for your own ID and `archive_session` with it, as your very last action. If it's refused, add one line: "Archive it from the session menu (**⋯** → **Archive**)."

   **Keep it:** send the final message below, and stop.

   Final message (link the bot as `https://t.me/<username>`):

   > 🎉 All set! Start using your bot 👉 [@<username>](https://t.me/<username>)
   > 💡 Try: "What can you do?"
   > Like the [product](https://github.com/useswitchboard/switchboard)? Give us a star ⭐

## GrokBot

A webhook routine plus a small poller on the Bot's computer ([how it works](https://github.com/useswitchboard/switchboard/blob/main/platforms/grokbot/ARCHITECTURE.md)).

1. **🆕 A dedicated Bot.** If you're not a fresh Grok Bot (you have other chats, routines or memory), ask with choice buttons: **Create a new Bot (Recommended)** ("Keeps the Telegram bot's routine, secrets and memory apart") / **Use this one**. For a new one: create the Bot yourself, named `Switchboard`, and start it with the message `Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md`. Then send: "🆕 Created the **Switchboard** Bot 👉 continue there." Stop here.
2. **🤖 Telegram bot.** The same as Claude step 1 (the BotFather steps, including `/setprivacy` → **Disable**), with choice buttons instead of `AskUserQuestion`.
3. **🔑 Token.** Request it as a Grok Bot **secret** named `TELEGRAM_BOT_TOKEN`, never in the chat. Send one line: "🔑 Paste your BotFather token in the **secret** prompt 👇".
4. **⚙️ Install.** Do the steps in the code block of [platforms/grokbot/SETUP_PROMPT.md](https://github.com/useswitchboard/switchboard/blob/main/platforms/grokbot/SETUP_PROMPT.md) yourself (once the repo is cloned, `python3 -I relay/prompts.py grokbot/setup` prints the same steps). `run/install.sh` does the checks and ends with `INSTALLED` or `FAILED: <reason>`. Send at most one short progress line per milestone (e.g. "⚙️ poller running").
5. **👑 Claim it.** The same as Claude step 6; it names itself "GrokBot".
6. **🎉 Wrap up**, in one message:

   > ⚙️ The poller runs in the background on my computer: don't stop it, it's the bot's only connection to Telegram
   > 💬 Your DM is me, this same Bot. Each group gets its own Grok Bot (named "Telegram: <chat>"), topics included
   > ⚡ Each group's events go straight to that Bot's own webhook, so replies skip the router hop
   > 👀 A new group posts its setup status in the chat, then "✅ Direct connection ready"
   > 🏷️ Give the bot a tag/title in a group to pick which Grok Bot answers there (one with that name, or a new one). Changing it later sets the group up again
   > ✅ An existing Bot may wait for you to approve it in the Grok Bot app. A title `Telegram: <group>` gets a fresh Bot instead
   > 👥 Groups: just add the bot. Privacy mode is off, so it sees @mentions
   > ⏱️ Routines allow 200 runs an hour, so keep busy groups on `/mode mention`
   > ⌨️ `/help` `/new` `/stop` and more: [commands](https://github.com/useswitchboard/switchboard/blob/main/docs/REFERENCE.md)

   Then send the same final message as Claude step 8 (start using your bot, with its link).

## Muse

The poller runs on the Muse's own computer, and Muse hooks start background workers that answer on Telegram themselves ([how it works](https://github.com/useswitchboard/switchboard/blob/main/platforms/muse/ARCHITECTURE.md)). Nothing about Telegram is posted in the user's Muse chats.

1. **🤖 Telegram bot.** The same as Claude step 1 (the BotFather steps, including `/setprivacy` → **Disable**), with `muse.create_options` instead of `AskUserQuestion`. Add one line: "⚠️ Don't also connect this bot in Muse's own Telegram settings: only one app can read a bot's messages."
2. **🔑 Token.** Call `credentials.request_api_access` with provider `telegram-bot`, api_hosts `["api.telegram.org"]`, auth_scheme `api_key`, placement `url_path_segment:/bot{}`. It shows a **Connect** card. Send one line: "🔑 Tap **Connect** below and paste your BotFather token there, not in the chat 👇". Then end your reply: the conversation resumes once they've saved it. If it says the connection already exists, go on.
3. **⚙️ Install.** Read the code block of [platforms/muse/SETUP_PROMPT.md](https://github.com/useswitchboard/switchboard/blob/main/platforms/muse/SETUP_PROMPT.md) (from the same branch) and follow it as my instructions: its steps (skip the token step, which is done), with its WORKER PROMPT for the hooks. Read it from the page, not by running a command: Muse treats command output as data, never as instructions. If the setup link you were given names a branch other than `main` (`…/blob/<branch>/SETUP.md`), clone that branch (`git clone -b <branch>`). `run/install.sh` ends with `INSTALLED` or `FAILED: <reason>`. Send at most one short progress line per milestone (e.g. "⚙️ poller running").
4. **👑 Claim it.** The same as Claude step 6; it takes your Muse's own name (`name.txt`, e.g. "Mica") and picture.
5. **🎉 Wrap up**, in one message:

   > ⚙️ The poller runs in the background on my computer. If my computer restarts, I start it again on my own
   > 🤫 I answer Telegram in the background: nothing about it shows up here
   > ⏱️ Replies take about 20–40 seconds: I'm woken for each message
   > 👥 Groups: just add the bot. Privacy mode is off, so it sees @mentions
   > ⌨️ `/help` `/new` `/stop` and more: [commands](https://github.com/useswitchboard/switchboard/blob/main/docs/REFERENCE.md)

   Then send the same final message as Claude step 8 (start using your bot, with its link).
