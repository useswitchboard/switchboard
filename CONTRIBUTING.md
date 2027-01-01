# Contributing to Switchboard 🎛️

Thanks for wanting to help! Bug fixes, docs, ideas and new agent platforms are all welcome.

## Before you start

- **Questions or ideas?** Start a [Discussion](https://github.com/useswitchboard/switchboard/discussions).
- **Found a bug?** Open an [issue](https://github.com/useswitchboard/switchboard/issues/new/choose) using the bug form.
- **Security problem?** Report it [privately](https://github.com/useswitchboard/switchboard/security/advisories/new), never in a public issue. See [SECURITY.md](SECURITY.md).
- **Bigger change?** Open an issue or discussion first, so we can agree on the approach before you build it.

Be kind: our [code of conduct](CODE_OF_CONDUCT.md) is short.

## Trying your change

Run a server of your own, with a test bot from @BotFather: [docs/self-hosting.md](docs/self-hosting.md). It uses the same code as the hosted service: the web server, the agents, the connector and Telegram. To keep your test bot apart from one you use, give it a folder of its own with `SWITCHBOARD_HOME`.

What only the hosted service needs (sign-in and accounts, several bots per person, analytics, the database copy) isn't in this repo, and every agent has to work without it. [AGENTS.md](AGENTS.md#the-open-source-version-and-the-hosted-service) has the rules.

## Adding a new agent platform

A new platform is a small adapter on the shared relay ([server/ARCHITECTURE.md](server/ARCHITECTURE.md)). It has to work on a server of your own as well as on the hosted service. [server/agents/README.md](server/agents/README.md) walks through it: how the agent connects, how events reach your agent, sessions per conversation, replies, identity, and the prompts and docs each platform needs. Open a [new platform issue](https://github.com/useswitchboard/switchboard/issues/new?template=new_platform.yml) to say you're working on one.

## Running the tests

Switchboard is plain Python with no runtime dependencies. The tests talk to a fake Telegram API, so they never need a real bot.

```sh
python -m pip install -r tests/requirements-dev.txt
python tests/run.py
```

`tests/run.py` runs the test files in parallel (about a minute; `-j` sets how many at once, and file names run only those). Each file needs a process of its own, so `unittest discover` over all of them doesn't work: 5 tests of `test_telegram_unreachable.py` fail after any file that loads the server again.

CI runs the same tests on Python 3.10 to 3.14 on each pull request. One that changes only docs gets just the test that compares them with the code (`test_codified`). The hosted service runs 3.14.

### Writing a test

The tests start a server with a key and one bot, as `python3 -m server` does. They cover the agents, Telegram, the connector, the tools, groups, access and replies.

A test file never imports from another one. What they share is in modules without tests, and a new test takes its set-up from one of these:

- `tests/setups.py`: `OwnBot` is the usual start, the server with a key in the test's own process: `set_up()` claims the bot and sets its agent up, `dm()` writes to it, `call()` uses a tool. `WebServer` is the web server alone, with stand-ins. `own_whatsapp` writes the folder of a server on WhatsApp.
- `tests/inside.py`: what `setups.py` is made of: loading the server, the fakes (Telegram, a Grok Bot routine) and the HTTP calls.
- `tests/outside.py`: the server as a process of its own, used over HTTP only (`World.start_own`).

`tests/test_sign_in_apart.py` keeps this so: it fails when a test file imports another one. The hosted service's own tests use these modules too, from its private repo, so some of what's in them looks unused here.

Before a test moves its clock or checks a result, it waits until the server has done the step before. A test fails only sometimes? Add a delay to the step you suspect, on `main` too: that shows whether your change causes it.

Did you move code, or split a file? Then also check that nothing got lost on the way. A test that runs a line doesn't always check it, so this deletes the server's statements one at a time, in a temporary copy, and runs the tests that go there:

```sh
python3 tests/lost_code.py server/reports.py    # one or more files; without any, every file in the record
```

It lists what no test notices. `tests/data/lost-code.json` holds the ones where that's fine, each with the reason: write a test for a new one, or add it there. The record names a statement by its file, the function it's in and its text, so when a function moves to another file, move its entries too (it says which). A small file takes about 5 minutes, all of them one to two hours. When it's stopped, the same command goes on from there. `tests/run.py` and CI never start it.

## Pull requests

- Keep each PR focused on one change. PRs are squash-merged, so the PR title becomes the commit message.
- Update the docs when behaviour or setup changes: the README, [docs/self-hosting.md](docs/self-hosting.md), [docs/messaging-apps/](docs/messaging-apps), [server/README.md](server/README.md), [server/ARCHITECTURE.md](server/ARCHITECTURE.md), the setup page [server/connector/SETUP.md](server/connector/SETUP.md), or the platform's `ARCHITECTURE.md`.
- Would someone who uses this repo notice the change? Add a line to [CHANGELOG.md](CHANGELOG.md).
- Keep the relay dependency-free.
- **Never** put a bot token, a WhatsApp agent key, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots.

## When a safety test fails

### What the outside gets changed

`tests/data/outside/` records what connected agents and apps get from the server: each agent's tools and instructions, the setup pages, and how every address answers. A test fails when the server no longer matches it. If you meant the change, rewrite the record and commit it, so the pull request shows exactly what changes for people:

```sh
python3 tests/outside.py --update
```

Most of these files began as the hosted service's record, and a server of your own has to give each agent the same. The parts that only the hosted service has (its addresses, its setup pages, what differs on WhatsApp) aren't rewritten here.

The long guides inside the tools' descriptions have a record of their own, `tests/data/guides/`. After a change to one, update that first: `python3 -I tests/test_guide_layers.py --update` (`duet.txt` and `waker.txt` are edited by hand).

### The hosted service's code came back

What only the hosted service needs isn't in this repo. `tests/test_border.py` fails when there is a `server/hosted/`, when something imports it, or when the server's code names PostHog, Neon or Render. `tests/data/border.json` lists the places that still do. There are none, so don't add one: let the start (`server/selfhosted/start.py`) hand the core what it needs, as a function or a value.

### A text an agent reads got longer

An agent reads all of a prompt, a setup page or a guide every time, and the longer the text is, the more of it gets missed. `tests/data/agent_texts.json` holds a limit in words for each of them, and `tests/test_agent_texts.py` fails when one is over its limit. So first try to say the new part in fewer words, or take out something older that isn't needed any more. If the text is worth its new length, raise its number in the same pull request, and say why in the description. The test also asks for the number of a new text, and for a lower one after a cut.

## Licence

By contributing, you agree that your contributions are licensed under the [GNU Affero General Public License v3.0](LICENSE), and you sign the [Contributor License Agreement](CLA.md) once: a bot asks on your first pull request. If an AI agent wrote your commits, you sign for them as the person who opens the pull request. The Switchboard name and logo are covered by the [trademark policy](TRADEMARK.md), and [NOTICE](NOTICE) lists the copyright holder and the third-party files.
