# Switchboard docs

Switchboard connects agents to messaging apps. The docs follow the same split:

| You are | Read |
|---|---|
| **Owner** of a bot or agent | [messaging-apps/telegram.md](messaging-apps/telegram.md) or [messaging-apps/whatsapp.md](messaging-apps/whatsapp.md): setup, commands, what works there |
| **Tester** | [e2e/](e2e/README.md): one manual end-to-end script per agent |
| **Developer** | the relay, its settings, state files and event and reply formats: [switchboard/README.md](../switchboard/README.md); each agent: [switchboard/agents/README.md](../switchboard/agents/README.md); the hosted service: [switchboard/ARCHITECTURE.md](../switchboard/ARCHITECTURE.md) |

## Repo layout

```
switchboard/        the server: every bot runs here, one process (see switchboard/ARCHITECTURE.md)
  app.py            the HTTP and MCP endpoint, sign-in pages, boot
  bot.py            one bot: its agent's tools, the watchdog, setup
  relay.py          R, one bot's relay: each module for this bot, with its own settings and state
  config.py · analytics.py · static/
  apps/             the messaging apps (see switchboard/README.md)
    telegram/ whatsapp/   api.py (its API) · handler.py (messages in, events out) · bot.py (a bot on the cloud)
    access.py · events.py · replies.py · format.py · identity.py · share.py   what every app shares
  agents/           the agent platforms (see switchboard/agents/README.md); avatar.py loads each one's avatar
    claude/         ARCHITECTURE.md · avatar.py (pixel mascot) · wait.py
    duet/           ARCHITECTURE.md
    chatgpt/        ARCHITECTURE.md (Work chats, Codex threads and Dot: woken by MCP events, or Claude's loop)
    grokbot/        ARCHITECTURE.md · the adapter · prompts/ · sink.py (avatar: the Bot's own picture)
    muse/           ARCHITECTURE.md · the adapter · sb.py · prompts/ · sink.py, spool.py, cli.py
  connector/        what the agents call over MCP
    tools.py        the tools: replies for every platform, and the session's setup; the event inbox
    router.py · history.py   the bot's one session: the ANSWER block for a batch of events, and each chat's history
    guides.py · prompts.py · templates/ · SETUP.md   tool descriptions, prompt templates, the setup page
    mcp_events.py · local.py   ChatGPT's MCP event wake-ups; the tools as a local stdio server
  storage/          state.py (routing state) · persist.py (Postgres snapshots) · keybox.py (encrypted keys)
  account/          oauth.py (sign-in) · bots.py (which bots a connector runs)
tests/              tests against a fake Telegram API; harness/ runs the relay as a stdio MCP server for them
```
