# Notes for AI coding agents

Switchboard puts AI agents on Telegram and WhatsApp. This repo is the server, and the relay it runs for each bot. It starts in two ways: as a server of your own, for one person with one bot, and as the hosted service, for many people. [CONTRIBUTING.md](CONTRIBUTING.md) is the full guide for people; this is the short version for agents working in the code.

## Where things are

Everything is in `server/`. `python3 -m server` starts a server of your own ([docs/self-hosting.md](docs/self-hosting.md)), and `python3 -u server/app.py` the hosted one:

- `server/app.py`, `server/bot.py`: the web server, which both use, and one bot's lifecycle. [server/ARCHITECTURE.md](server/ARCHITECTURE.md) explains how it fits together.
- `server/apps/`: the messaging core every agent shares, with one folder per messaging app (`telegram/`, `whatsapp/`) and the shared parts (access control, loop guards, replies, identity). Stdlib only. [server/README.md](server/README.md) lists each module.
- `server/connector/`: the MCP connector at `/mcp`: the tools, the `ANSWER` block (`router.py`), the guides in tool descriptions (`guides.py`) and the setup page agents read ([server/connector/SETUP.md](server/connector/SETUP.md)).
- `server/selfhosted/`: a server of your own: its setup (`setup.py`), its start (`start.py`), its folder (`folder.py`) and its setup page ([server/selfhosted/SETUP.md](server/selfhosted/SETUP.md)). `server/__main__.py` runs them.
- `server/hosted/`: what only the hosted server needs, and nothing else may use: its start (`start.py`, which `server/app.py` runs), analytics, the plugins and the database copy (`persist.py`), and in `account/` the OAuth sign-in, the manager bot's onboarding and the account's bots.
- `server/agents/<id>/`: one folder per agent (Claude, Claude Duet, ChatGPT, Codex, Dots, Grok Bot, Grok Build, Muse), each with its `ARCHITECTURE.md` and its lines for the setup page. [server/agents/README.md](server/agents/README.md) shows how to add one.
- `server/storage/`: state files and sealed WhatsApp keys.
- `docs/`: how to run your own server ([docs/self-hosting.md](docs/self-hosting.md)), the guides for each messaging app ([docs/messaging-apps/](docs/messaging-apps)) and the manual end-to-end tests ([docs/e2e/](docs/e2e)).
- `tests/`: tests against a fake Telegram API and a fake WhatsApp, so they never need a real bot. They start a server with a key and one bot (`OwnBot` in `tests/setups.py`; [CONTRIBUTING.md](CONTRIBUTING.md#writing-a-test)). `tests/hosted/`: the tests, helpers and records of what only the hosted server has (`server/hosted/`): signing in, several bots or people, the database, analytics. `tests/hosted/ai/`: the AI decision tests, with a real Claude (never started by `tests/run.py` or CI). A guide change also updates `tests/data/guides/` (`python3 tests/test_guide_layers.py --update`).

## Running the tests

```sh
python -m pip install -r tests/requirements-dev.txt
env -u TELEGRAM_BOT_TOKEN python tests/run.py
```

`tests/run.py` runs the test files of `tests/` and `tests/hosted/` in parallel; pass file names to run only those. CI runs the same tests on Python 3.10 to 3.14 (production runs 3.14), and once more without `server/hosted/`, `tests/hosted/` and `review/`.

After a change to the sign-in page (`server/static/`, or its HTML in `server/hosted/account/oauth.py`), also run `python tests/hosted/browser.py`: each way to sign in, in a real browser, in about two minutes. It needs `tests/hosted/requirements-browser.txt` and `python -m playwright install --only-shell chromium`; CI runs it as a job of its own, and `tests/run.py` never does ([CONTRIBUTING.md](CONTRIBUTING.md#the-sign-in-page-in-a-browser)).

A test of an agent, Telegram, the connector or the tools uses a key and goes in `tests/`, where nothing may import from `tests/hosted/` or `server/hosted/`. A test in `tests/hosted/` signs people in with `tests/hosted/signin.py`, never with `app.AUTH` or `server.hosted.account`. `tests/test_sign_in_apart.py` fails otherwise, and lists the sign-in's own tests, which may.

After moving code between files, also run `python3 tests/lost_code.py <the server files>`: it deletes one statement at a time in a temporary copy and lists those no test notices ([CONTRIBUTING.md](CONTRIBUTING.md#writing-a-test)). It takes about 5 minutes for a small file, one to two hours for all of them.

After a change to what the AI reads (the guides, tool descriptions, tool results), also run `python3 tests/hosted/ai/run.py`: a real Claude against the same fake Telegram, twelve scenarios ([docs/e2e/README.md](docs/e2e/README.md#before-this-the-ai-decision-tests)). It uses the person's own Claude plan or API key (about $1.40 for all of them on Sonnet), so ask them first. A new scenario also gets a wrong behaviour in `tests/hosted/test_ai_runner.py`, which shows that it can fail.

## Rules

- Keep the server dependency-free: Python standard library only.
- Never put a bot token, a WhatsApp agent key, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots. The relay never prints or logs the bot token.
- When behaviour or setup changes, update the docs with it: the README, [docs/self-hosting.md](docs/self-hosting.md), [docs/messaging-apps/](docs/messaging-apps), [server/README.md](server/README.md), [server/ARCHITECTURE.md](server/ARCHITECTURE.md), the setup page [server/connector/SETUP.md](server/connector/SETUP.md), or the agent's `ARCHITECTURE.md`. Something a user of this repo would notice also gets a line in [CHANGELOG.md](CHANGELOG.md).
- Keep each pull request to one change. PRs are squash-merged, so the PR title becomes the commit message.
- Report security problems privately, as [SECURITY.md](SECURITY.md) says, never in a public issue.

### The open source version and the hosted service

The core (the web server, messaging, the agents, the connector) is for everyone. What only the hosted service needs is in `server/hosted/`.

- There is one way to run the public version: `python3 -m server`, with a key, one bot (Telegram or WhatsApp), and its messages by polling. Don't add a second one, such as a start over stdio.
- No `if hosted:`. The code never asks which server it is. What differs lives in what each start hands the web server ([server/ARCHITECTURE.md](server/ARCHITECTURE.md#the-web-server-and-the-hosted-side)).
- Nothing outside `server/hosted/` imports from it. `tests/data/border.json` lists the few places left, and that list only gets shorter.
- Every agent works on a server of your own. A new agent, or a change to one, has to work there too.
- For the public version, take the easiest method. Where nothing forces a difference, it works exactly as the hosted service does.
- A test of something only the hosted server has goes in `tests/hosted/`.

## When a safety test fails

These tests fail on a change that people would feel or that must be meant ([CONTRIBUTING.md](CONTRIBUTING.md#when-a-safety-test-fails)):

- **What the outside gets** (`test_outside.py`, and `test_outside_sign_in.py` for the sign-in): each agent's tools and instructions, the setup pages, and how every address answers, compared with the record in `tests/data/outside/`. If the change is meant, rewrite the record with `python3 tests/outside.py --update` and commit it with the change.
- **What monitoring sends** (`test_monitoring.py`): every event, its fields and whose it is, compared with `tests/hosted/data/monitoring.json`. If the change is meant: `python3 tests/hosted/test_monitoring.py --update`. No event may hold anything anyone wrote, a name or a token.
- **The border** (`test_border.py`): the places where the core (web server, messaging, agents, connector) uses the hosted parts (everything in `server/hosted/`: its start, sign-in, analytics, plugins, database), listed in `tests/data/border.json`. Don't add a new place: let `server/hosted/start.py` hand it in. Take a place that's gone off the list.
- **Saved state** (`test_saved_state.py`): people set up with an older server go on with this one, and could go back. If it fails, fix the change: don't rewrite the made-up state to make it pass. Before a deploy, run the update and the rollback with the live server's own code: `python3 tests/hosted/test_saved_state.py --with <the live commit>`.
