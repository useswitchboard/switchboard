# Notes for AI coding agents

Switchboard puts AI agents on Telegram and WhatsApp. This repo is the server: Switchboard Cloud, which runs every bot, and the relay it runs for each one. [CONTRIBUTING.md](CONTRIBUTING.md) is the full guide for people; this is the short version for agents working in the code.

## Where things are

- `relay/`: the messaging core every platform shares (Telegram and WhatsApp logic, the reply tools, access control, loop guards). Stdlib only. [relay/README.md](relay/README.md) lists each module.
- `cloud/`: Switchboard Cloud, the hosted server. It runs a copy of `relay/` per bot, the MCP connector at `/mcp` with OAuth, and the manager bot. [cloud/ARCHITECTURE.md](cloud/ARCHITECTURE.md) explains how it fits together; [cloud/SETUP.md](cloud/SETUP.md) is the setup page agents read.
- `platforms/<id>/`: one folder per agent platform (Claude, Claude Duet, ChatGPT, GrokBot, Muse) with its `ARCHITECTURE.md`, prompt templates and optional run modules. [platforms/README.md](platforms/README.md) shows how to add one.
- `docs/`: the reference ([docs/REFERENCE.md](docs/REFERENCE.md)) and the Telegram and WhatsApp guides.
- `tests/`: tests against a fake Telegram API and a fake WhatsApp, so they never need a real bot.

## Running the tests

```sh
python -m pip install -r tests/requirements-dev.txt
env -u TELEGRAM_BOT_TOKEN python tests/run.py
```

`tests/run.py` runs the test files in parallel; pass file names to run only those. CI runs the same tests on Python 3.10 to 3.13.

## Rules

- Keep the relay dependency-free: Python standard library only.
- Never put a bot token, a WhatsApp agent key, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots. The relay never prints or logs the bot token.
- Switchboard is hosted only. Don't add self-hosting back; the last version with it is the git tag `last-self-hosted`.
- When behaviour or setup changes, update the docs with it: the README, [docs/REFERENCE.md](docs/REFERENCE.md), [cloud/ARCHITECTURE.md](cloud/ARCHITECTURE.md), [cloud/SETUP.md](cloud/SETUP.md), or the platform's `ARCHITECTURE.md`.
- Keep each pull request to one change. PRs are squash-merged, so the PR title becomes the commit message.
- Report security problems privately, as [SECURITY.md](SECURITY.md) says, never in a public issue.
