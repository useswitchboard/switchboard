# Notes for AI coding agents

Switchboard puts AI agents on Telegram and WhatsApp. This repo is the server, and the relay it runs for each bot. You run it as a server of your own, for one person with one bot. The hosted service, for many people, runs the same code with a sign-in and more around it, from a private repo. [CONTRIBUTING.md](CONTRIBUTING.md) is the full guide for people; this is the short version for agents working in the code.

## Where things are

Everything is in `server/`. `python3 -m server` starts it ([docs/self-hosting.md](docs/self-hosting.md)):

- `server/app.py`, `server/bot.py`: the web server, which the hosted service uses too, and one bot's lifecycle. [server/ARCHITECTURE.md](server/ARCHITECTURE.md) explains how it fits together.
- `server/apps/`: the messaging core every agent shares, with one folder per messaging app (`telegram/`, `whatsapp/`) and the shared parts (access control, loop guards, replies, identity). Stdlib only. [server/README.md](server/README.md) lists each module.
- `server/connector/`: the MCP connector at `/mcp`: the tools, the `ANSWER` block (`router.py`), the guides in tool descriptions (`guides.py`) and the setup page agents read ([server/connector/SETUP.md](server/connector/SETUP.md)).
- `server/selfhosted/`: a server of your own: its setup (`setup.py`), its start (`start.py`), its folder (`folder.py`) and its setup page ([server/selfhosted/SETUP.md](server/selfhosted/SETUP.md)). `server/__main__.py` runs them.
- `server/agents/<id>/`: one folder per agent (Claude, Claude Duet, ChatGPT, Codex, Dots, Grok Bot, Grok Build, Antigravity, Muse), each with its `ARCHITECTURE.md` and its lines for the setup page. [server/agents/README.md](server/agents/README.md) shows how to add one.
- `server/storage/`: state files and sealed WhatsApp keys.
- `docs/`: how to run your own server ([docs/self-hosting.md](docs/self-hosting.md)), the guides for each messaging app ([docs/messaging-apps/](docs/messaging-apps)) and the manual end-to-end tests ([docs/e2e/](docs/e2e)).
- `tests/`: tests against a fake Telegram API and a fake WhatsApp, so they never need a real bot. They start a server with a key and one bot (`OwnBot` in `tests/setups.py`; [CONTRIBUTING.md](CONTRIBUTING.md#writing-a-test)). A guide change also updates `tests/data/guides/` (`python3 tests/test_guide_layers.py --update`).

## Running the tests

```sh
python -m pip install -r tests/requirements-dev.txt
env -u TELEGRAM_BOT_TOKEN python tests/run.py
```

`tests/run.py` runs the test files of `tests/` in parallel; pass file names to run only those. CI runs the same tests on Python 3.10 to 3.14 (the hosted service runs 3.14).

After moving code between files, also run `python3 tests/lost_code.py <the server files>`: it deletes one statement at a time in a temporary copy and lists those no test notices ([CONTRIBUTING.md](CONTRIBUTING.md#writing-a-test)). It takes about 5 minutes for a small file, one to two hours for all of them.

## Rules

- Keep the server dependency-free: Python standard library only.
- Never put a bot token, a WhatsApp agent key, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots. The relay never prints or logs the bot token.
- **Every notice to a bot's owner goes through `tell_owner`** (`Bot.tell_owner`, or `R.handler.tell_owner` in Telegram's handler): an error, a warning, what happened in a group. That one function decides the way: the bot's own chat, or the manager bot on the hosted service when the owner never opened that chat, as Telegram then doesn't let the bot write first. Never send to the owner by yourself: `tests/test_owner_notices.py` fails on it.
- **One problem is one message in a chat**, for everyone, not only the owner:
  - A tap on its button changes that message. It never sends another one.
  - News that comes later is a new message, as a phone tells nobody of an edit. That also goes for news that it's solved or finished, such as "I'm ready". It takes the place of the one before, which is deleted once the new one is there. So it's at the bottom of the chat, also when they wrote something in between.
  - An answer to something a person wrote is a message of its own, and stays.
  - An alert that the agent stopped is the exception (the next rule): it changes quietly.
  - For the owner: `retell_owner` for a problem that goes on or comes back. For another chat: `take_back` in Telegram's handler, once the new message is there. WhatsApp can't change or delete a message.
- **An alert that the agent stopped notifies once per outage**, for every agent and every reason. It goes through `Bot.outage` (`server/outage.py`, `Bot._alert`), never straight to `tell_owner` (`tests/test_owner_notices.py` lists what may):
  - The bot itself says it, in the first person where the text is new ("I haven't answered…"), so its owner sees which bot it is.
  - When the agent is back, that same message is edited to a 🟢 one, and edited again when the agent stops again. An edit notifies nobody, and that's meant: an agent that comes and goes would notify its owner each time.
  - A new message comes only when the agent wrote in a chat since the last one, or was set up again. What goes on in the background, such as a computer that connects, makes none. It takes the place of the one before.
  - Also new, with `remind`: something else that the owner has to do about it, or somebody in a group who waits.
  - So a new alert also needs what ends it (`Bot._listens_again`, or `Quiet._silence` for a Muse).
  - A question in it keeps its buttons through those edits, until the owner answers it.
- When behaviour or setup changes, update the docs with it: the README, [docs/self-hosting.md](docs/self-hosting.md), [docs/messaging-apps/](docs/messaging-apps), [server/README.md](server/README.md), [server/ARCHITECTURE.md](server/ARCHITECTURE.md), the setup page [server/connector/SETUP.md](server/connector/SETUP.md), or the agent's `ARCHITECTURE.md`. Something a user of this repo would notice also gets a line in [CHANGELOG.md](CHANGELOG.md).
- Keep each pull request to one change. PRs are squash-merged, so the PR title becomes the commit message.
- Write a pull request's description for someone who sees only this repo, and keep it short:
  - Nothing about another repo they can't open: no mention, link, pull request number or test count of it.
  - Say what changed and what you tested. No list of what wasn't tested: a pass in an agent's app on one system is enough for the others.
  - Show every change in what people get to read, before and after, with the exact text and where it appears: what the bot sends, and also what the agent says in its own app because a setup text or guide tells it to. Before and after always show the whole message with its buttons, also the parts that stay the same, so people can see that they didn't change. Never shorten it with "…".
  - No status notes or history on top (merges, earlier versions, what goes with what).
- Report security problems privately, as [SECURITY.md](SECURITY.md) says, never in a public issue.

### The open source version and the hosted service

The core (the web server, messaging, the agents, the connector) is for everyone, and it's what this repo holds. What only the hosted service needs (the sign-in, analytics, the database copy, its deployment) is in a private repo, which uses this one at a fixed commit. So a change here reaches the hosted service when that commit is raised.

- There is one way to run this repo: `python3 -m server`, with a key, one bot (Telegram or WhatsApp), and its messages by polling. Don't add a second one, such as a start over stdio.
- No `if hosted:`. The code never asks which server it is. What differs lives in what each start hands the web server ([server/ARCHITECTURE.md](server/ARCHITECTURE.md#the-web-server-and-the-hosted-side)).
- Don't add the hosted service's code here. `tests/test_border.py` fails when it comes back.
- The hosted service's tests use the helpers in `tests/` (`inside.py`, `outside.py`, `setups.py`, the fakes, `run.py`). Some look unused here: don't delete them.
- Go on reading the state that an older version saved. The hosted service's tests check that when it takes a change, and no test here does.
- Every agent works on a server of your own. A new agent, or a change to one, has to work there too.
- Take the easiest method. Where nothing forces a difference, it works exactly as the hosted service does.

## When a safety test fails

These tests fail on a change that people would feel or that must be meant ([CONTRIBUTING.md](CONTRIBUTING.md#when-a-safety-test-fails)):

- **What the outside gets** (`test_outside_selfhosted.py`, `test_outside_selfhosted_whatsapp.py`): each agent's tools and instructions, the setup pages, and how every address answers, compared with the record in `tests/data/outside/`. If the change is meant, rewrite the record with `python3 tests/outside.py --update` and commit it with the change.
- **The border** (`test_border.py`): there is no `server/hosted/`, nothing imports it, and the server's code names no PostHog, Neon or Render. `tests/data/border.json` lists the places that still do: none. Don't add one: let the start hand it in.
- **A text an agent reads got longer** (`test_agent_texts.py`): the prompts, the setup pages and the guides, each with its limit in words in `tests/data/agent_texts.json`. An agent misses more of a longer text, so first try to say the new part in fewer words, or take something older out. If it's worth its length, raise its number with the change.
