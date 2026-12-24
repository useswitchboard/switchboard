# Switchboard docs

Switchboard connects agents to messaging apps. The docs follow the same split:

| You are | Read |
|---|---|
| **Owner** of a bot or agent | [messaging-apps/telegram.md](messaging-apps/telegram.md) or [messaging-apps/whatsapp.md](messaging-apps/whatsapp.md): setup, commands, what works there |
| **Running your own server** | [self-hosting.md](self-hosting.md): setup, the claim link, connecting your agent, a public address |
| **Tester** | [e2e/](e2e/README.md): one manual end-to-end script per agent |
| **Developer** | the relay, its settings, state files and event and reply formats: [server/README.md](../server/README.md); each agent: [server/agents/README.md](../server/agents/README.md); how the server works, hosted or your own: [server/ARCHITECTURE.md](../server/ARCHITECTURE.md); the rules for changing it: [AGENTS.md](../AGENTS.md#rules) |

## Repo layout

```
server/             the server: every bot runs here, one process (see server/ARCHITECTURE.md)
  __main__.py       python3 -m server, a server of your own: runs selfhosted/
  app.py            the web server: the HTTP and MCP endpoint, the bots' start (run as a program, it runs hosted/start.py)
  hosted/           what only the hosted server needs
    start.py        its start: accounts, the sign-in's and WhatsApp's pages, the list of bots, the handover
    account/        oauth.py (sign-in) · bots.py (the bots of an account) · demo.py (the reviewers' simulation)
    plugins.py      CLOUD_PLUGINS: private modules' hooks (updates in, requests out, events) and routes; off when unset
    analytics.py · persist.py (Postgres snapshots)
  selfhosted/       a server of your own: one owner, one bot, a key instead of a sign-in
    setup.py        python3 -m server setup: asks, writes config.json, says what to do next
    start.py        python3 -m server: its start
    folder.py       ~/.switchboard: what setup writes and the start reads · SETUP.md, its setup page
  bot.py            one bot: its agent's tools, the watchdog, setup
  relay.py          R, one bot's relay: each module for this bot, with its own settings and state
  reports.py        what happened, for whoever listens (hosted/analytics.py and hosted/plugins.py, set by hosted/start.py)
  config.py · static/
  apps/             the messaging apps (see server/README.md)
    telegram/ whatsapp/   api.py (its API) · handler.py (messages in, events out) · bot.py (a bot in this app)
    access.py · events.py · replies.py · format.py · identity.py · share.py   what every app shares
  agents/           the agent platforms (see server/agents/README.md); avatar.py loads each one's avatar
    claude/         ARCHITECTURE.md · SETUP.md · avatar.py (pixel mascot) · wait.py
    duet/           ARCHITECTURE.md · SETUP.md
    chatgpt/        ARCHITECTURE.md · SETUP.md (Work chats: woken by MCP events)
    codex/          ARCHITECTURE.md · SETUP.md (Codex threads in ChatGPT: loop in their turn)
    dot/            ARCHITECTURE.md · SETUP.md (ChatGPT's Dots: woken by MCP events, with its own name and picture)
    grokbot/        ARCHITECTURE.md · SETUP.md · the adapter · prompts/ · sink.py (avatar: the Bot's own picture)
    grokbuild/      ARCHITECTURE.md · SETUP.md · the adapter (a chat that listens) · prompts/
    muse/           ARCHITECTURE.md · SETUP.md · the adapter · sb.py · prompts/ · sink.py, spool.py, cli.py
  connector/        what the agents call over MCP
    tools.py        the tools: replies for every platform, and the session's setup; the event inbox
    router.py · history.py   the bot's one session: the ANSWER block for a batch of events, and each chat's history
    guides.py · prompts.py · templates/   tool descriptions, prompt templates
    bot_tools.py    the `bots` and `add_bot` tools, and which bot a call is for
    SETUP.md · setup_page.py              the setup page, with each agent's agents/<agent>/SETUP.md
    mcp_events.py · local.py   ChatGPT's MCP event wake-ups; the tools as a local stdio server
  storage/          state.py (routing state) · keybox.py (encrypted keys)
tests/              tests against a fake Telegram API; harness/ runs the relay as a stdio MCP server for them
  hosted/           the tests of what only the hosted server has
```
