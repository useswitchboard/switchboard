# Switchboard docs

Switchboard connects agents to messaging apps. The docs follow the same split:

| You are | Read |
|---|---|
| **Owner** of a bot or agent | [messaging-apps/telegram.md](messaging-apps/telegram.md) or [messaging-apps/whatsapp.md](messaging-apps/whatsapp.md): setup, commands, what works there |
| **Tester** | [e2e/](e2e/README.md): one manual end-to-end script per agent |
| **Developer** | the relay, its settings, state files and event and reply formats: [relay/README.md](../relay/README.md); each agent: [cloud/PLATFORMS.md](../cloud/PLATFORMS.md); the hosted service: [cloud/ARCHITECTURE.md](../cloud/ARCHITECTURE.md) |

## Repo layout

```
relay/              the relay, shared by every platform (see relay/README.md); Switchboard Cloud runs one copy per bot
  config.py · replies.py · access.py · identity.py · events.py · share.py; each app in its own folder: telegram/ · whatsapp/ (api.py · handler.py)
  messenger.py      picks the messenger (RELAY_MESSENGER): telegram/api.py or whatsapp/api.py
  server.py         the tools: replies for every platform, and the Claude session's setup; the event inbox
  router.py         the bot's one session: the ANSWER block for a batch of events, and its commands
  state.py          routing state (routes, router.json), locked and atomic
  format.py         repairs a reply's literal \n and " • " lists before it's sent; keeps single newlines in Rich Markdown
  prompts.py        renders the prompt templates ({{VAR}}, {{> include}}); templates/ holds the shared pieces
  avatar.py         PNG helpers and the loader for each platform's avatar generator
cloud/              Switchboard Cloud, the hosted relay for many bots (see cloud/ARCHITECTURE.md)
  telegram/ whatsapp/   each messaging app's side of a bot
  claude/           ARCHITECTURE.md · avatar.py (pixel mascot) · wait.py   (each agent platform: cloud/PLATFORMS.md)
  duet/             ARCHITECTURE.md
  chatgpt/          ARCHITECTURE.md (Work chats, Codex threads and Dot: woken by MCP events, or Claude's loop; the same connector)
  grokbot/          ARCHITECTURE.md · the adapter · prompts/ · sink.py (avatar: the Bot's own picture)
  muse/             ARCHITECTURE.md · the adapter · sb.py · prompts/ · sink.py, spool.py, cli.py
                    (cloud/local.py: the connector's tools as a local stdio server, for directories that run it)
tests/              tests against a fake Telegram API; harness/ runs the relay as a stdio MCP server for them
```
