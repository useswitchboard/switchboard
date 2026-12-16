# Switchboard docs

Switchboard connects agents to messaging apps. The docs follow the same split:

| You are | Read |
|---|---|
| **Owner** of a bot or agent | [messaging-apps/telegram.md](messaging-apps/telegram.md) or [messaging-apps/whatsapp.md](messaging-apps/whatsapp.md): setup, commands, what works there |
| **Tester** | [e2e/](e2e/README.md): one manual end-to-end script per agent |
| **Developer** | the relay, its settings, state files and event and reply formats: [relay/README.md](../relay/README.md); each agent: [platforms/](../platforms/README.md); the hosted service: [cloud/ARCHITECTURE.md](../cloud/ARCHITECTURE.md) |

## Repo layout

```
relay/              the relay, shared by every platform (see relay/README.md); Switchboard Cloud runs one copy per bot
  config.py · replies.py · access.py · identity.py · events.py · share.py, and per app telegram.py · telegram_handler.py
  messenger.py      picks the messenger (RELAY_MESSENGER): telegram.py, or whatsapp.py · whatsapp_handler.py · whatsapp_format.py
  server.py         the tools: replies for every platform, and the Claude session's setup; the event inbox
  router.py         the bot's one session: the ANSWER block for a batch of events, and its commands
  state.py          routing state (routes, router.json), locked and atomic
  format.py         repairs a reply's literal \n and " • " lists before it's sent; keeps single newlines in Rich Markdown
  prompts.py        renders the prompt templates ({{VAR}}, {{> include}}); templates/ holds the shared pieces
  avatar.py         PNG helpers and the loader for each platform's avatar generator
platforms/          one folder per platform (see platforms/README.md)
  claude/           ARCHITECTURE.md · prompts/ · avatar.py (pixel mascot) · run/wait.py
  chatgpt/          ARCHITECTURE.md (Work chats, Codex threads and Dot: woken by MCP events, or Claude's loop; the same connector)
  grokbot/          ARCHITECTURE.md · prompts/ · run/sink.py (avatar: the Bot's own picture)
  muse/             ARCHITECTURE.md · prompts/ · run/sink.py, spool.py, cli.py
cloud/              Switchboard Cloud, the hosted relay for many bots (see cloud/ARCHITECTURE.md)
                    (cloud/local.py: the connector's tools as a local stdio server, for directories that run it)
tests/              tests against a fake Telegram API; harness/ runs the relay as a stdio MCP server for them
```
