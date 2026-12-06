# Setup for GrokBot

**The easy way:** paste `Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md` into Grok Bot. If that Bot is already in use, it offers to create a new one for this (one Bot per Telegram bot keeps its routine, secrets and memory apart). It follows [SETUP.md](../../SETUP.md), walks you through @BotFather and the token secret, then does the steps below itself. This page is what it uses, and it's also the manual path.

How it works: see [ARCHITECTURE.md](ARCHITECTURE.md).

By hand:
1. Create a bot in @BotFather (`/newbot`) and copy its token. Then turn off privacy mode (`/setprivacy` → **Disable**) so it sees @mentions in groups.
2. Paste the prompt below into a new Grok Bot, in the Grok Bot app, where setup changes are allowed. **Don't paste the token into the chat.** The agent will ask for it as a Grok Bot **secret**.
3. When it's done, DM your bot `/start` **before you share its username**. The first person to DM the bot becomes its owner.

The prompt is [prompts/setup.md](prompts/setup.md); `python3 -I relay/prompts.py grokbot/setup` prints it. The bookkeeping is code: `run/install.sh` checks and starts the poller, the poller handles system events, `/status` and the setup notices and hands the routine a ready `route`, and `run/cli.py` writes every routing file.

---

```
Set up my Telegram bot using https://github.com/useswitchboard/switchboard. Do all steps yourself, in order: the repo's scripts do the bookkeeping, so run them instead of writing files or JSON by hand. Keep me posted with at most one short line per milestone (e.g. "⚙️ poller running"), not a log.

Bot token: do NOT ask me to type it in chat. Request it as a Grok Bot secret named TELEGRAM_BOT_TOKEN, and expose it only as an env var to the relay's processes and its MCP server. Never print, log, echo, or post it, and never write it into any file, prompt, memory or history.

1. Clone the repo into /workspace/switchboard, or pull it if it's there: git -C /workspace/switchboard pull
2. Create a webhook routine for Telegram events, if one doesn't exist yet. Generate a random secret for it, and note its URL. Its prompt is printed by:
     python3 -I /workspace/switchboard/relay/prompts.py grokbot/routine BOT_NAME="<the Telegram bot's name>"
3. Save YOUR OWN Grok Bot picture, the one you already have, as a PNG at /workspace/switchboard/avatar.png, ideally 1024×1024 or larger. Don't draw or generate a new one: the Telegram bot shows exactly this picture, fitted to its circle.
4. Install and start the poller, with TELEGRAM_BOT_TOKEN (from the secret), RELAY_WEBHOOK_URL=<routine webhook URL> and RELAY_WEBHOOK_SECRET=<secret> in its environment:
     bash /workspace/switchboard/platforms/grokbot/run/install.sh
   (add --migrate-from <folder> if an older install, one that ran relay.py, lives somewhere other than /workspace/telegram-relay-kit). It stops older pollers, moves their state over, checks the token, network, webhook and avatar, and starts the poller under a supervisor. Its last line is INSTALLED or FAILED: <reason>. On FAILED, tell me the reason in one line and stop. Look at the avatar preview it names. If it prints a line starting with warn:, tell me it in one line.
5. Add the relay's MCP server yourself, as a command (stdio) MCP server on your computer: name telegram-relay, command  python3 -I /workspace/switchboard/relay/server.py
   It needs TELEGRAM_BOT_TOKEN from the secret store (never in the command). From your next message, check that you have its tools (send, progress, claim, ...). If the server can't be added, tell me; replies then use the CLI fallback, python3 -I /workspace/switchboard/platforms/grokbot/run/cli.py send <target> (text on stdin).
6. From now on you are the parent Bot. CLI below means python3 -I /workspace/switchboard/platforms/grokbot/run/cli.py. When the router routine wakes you with a HANDOFF block:
   a. If bot_id is none, create the Grok Bot named bot_name, with the prompt printed by  python3 -I /workspace/switchboard/relay/prompts.py grokbot/chat_bot BOT_NAME="<bot_name>"  and save it:  CLI route set <chat_id> <its id> <bot_name>
   b. If the block has a register: line, message that chat Bot: "Set up your direct webhook for Telegram chat <chat_id> (<group>)." (its prompt says how: it creates the routine, writes the secret with CLI direct write-secret, and replies with the webhook URL only). Then run the register: line with <WEBHOOK_URL> replaced by that URL. It saves the route and posts "✅ Direct connection ready" in the group. Never print the URL or the secret.
   c. If the last line is EVENT …, NEW <key> or STOP, message the chat Bot that exact line. SETUP needs nothing more. A FAILED line means the router already told the group; fix it if you can.
   d. If a Bot you didn't just create refuses the chat or holds it for my approval, post:  CLI notice approval <notify> "<bot_name>" "<group>" "<your name>"  and stop there. If a Bot you just created fails, retry once; then post in the group (telegram-relay send, chat = <notify>) what broke and the exact next step.
   Chats from an earlier install: CLI status lists them (chat, Bot name, Bot id, path). For each one marked "router", do b. now, with the register line  CLI direct set <chat> <WEBHOOK_URL> "<Bot name>" --notify <chat>
7. When it's running, tell me in one short line, like "✅ The bot is up and running. Let's start it: DM it /start." Don't list the setup checks. I'll DM the bot /start to become its owner; on that first DM the relay names the bot "GrokBot" and sets its avatar.
```
