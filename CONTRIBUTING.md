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

What only the hosted service needs (sign-in and accounts, several bots per person, analytics, the database copy) is in `server/hosted/`. Nothing outside that folder may depend on it, and every agent has to work without it. [AGENTS.md](AGENTS.md#the-open-source-version-and-the-hosted-service) has the rules.

## Adding a new agent platform

A new platform is a small adapter on the shared relay ([server/ARCHITECTURE.md](server/ARCHITECTURE.md)). It has to work on a server of your own as well as on the hosted service. [server/agents/README.md](server/agents/README.md) walks through it: how the agent connects, how events reach your agent, sessions per conversation, replies, identity, and the prompts and docs each platform needs. Open a [new platform issue](https://github.com/useswitchboard/switchboard/issues/new?template=new_platform.yml) to say you're working on one.

## Running the tests

Switchboard is plain Python with no runtime dependencies. The tests talk to a fake Telegram API, so they never need a real bot.

```sh
python -m pip install -r tests/requirements-dev.txt
python tests/run.py
```

`tests/run.py` runs the test files in parallel (about a minute; `-j` sets how many at once, and file names run only those). Each file needs a process of its own, so `unittest discover` over all of them doesn't work: 5 tests of `test_telegram_unreachable.py` fail after any file that loads the server again.

CI runs the same tests on Python 3.10 to 3.14 on each pull request. Production runs 3.14.

### The sign-in page in a browser

Did you change the sign-in page, its scripts or its styles (`server/static/`)? Then also run the browser test. It goes through each way to sign in, in a real browser, on a desktop and a phone size:

```sh
python -m pip install -r tests/hosted/requirements-browser.txt
python -m playwright install --only-shell chromium
python tests/hosted/browser.py
```

It takes about two minutes; a name runs less (`python tests/hosted/browser.py Phone`). It fails on a JavaScript error, a wrong return address, or a request to anywhere outside your computer. What the page showed when a test failed is in `tests/hosted/browser-shots/`. CI runs it as a job of its own, and keeps those pictures with the run. `tests/run.py` never starts it, so you can run the other tests without the browser.

### Writing a test

There are two folders, and `tests/run.py` runs both:

- `tests/`: the agents, Telegram, the connector, the tools, groups, access and replies. These tests start a server with a key and one bot, as `python3 -m server` does. They have to pass without `server/hosted/` and `tests/hosted/`: a CI job deletes both and runs them.
- `tests/hosted/`: what only the hosted server has (`server/hosted/`): signing in, linked accounts, `/mybots`, several bots or people on one server, the database copy, analytics, the plugins, and connecting WhatsApp on the sign-in page.

A test file never imports from another one. What they share is in modules without tests, and a new test takes its set-up from one of these:

- `tests/setups.py`: `OwnBot` is the usual start, the server with a key in the test's own process: `set_up()` claims the bot and sets its agent up, `dm()` writes to it, `call()` uses a tool. `WebServer` is the web server alone, with stand-ins. `own_whatsapp` writes the folder of a server on WhatsApp.
- `tests/inside.py`: what `setups.py` is made of: loading the server, the fakes (Telegram, a Grok Bot routine) and the HTTP calls.
- `tests/outside.py`: the server as a process of its own, used over HTTP only (`World.start_own`).
- In `tests/hosted/`: `signin.py` signs a person in, as the app and the person do it, and says what the server knows about a sign-in; `hosted_setups.py` has the set-ups (`OneBot`, `WhatsApp`, a fake database); `hosted_outside.py` is `outside.py` with sign-ins and a database.

`tests/test_sign_in_apart.py` keeps this so. It fails when anything outside `tests/hosted/` imports from it or from `server/hosted/`, and when a test other than the sign-in's own reaches into `app.AUTH` or `server/hosted/account/`.

Did you move code, or split a file? Then also check that nothing got lost on the way. A test that runs a line doesn't always check it, so this deletes the server's statements one at a time, in a temporary copy, and runs the tests that go there:

```sh
python3 tests/lost_code.py server/hosted/plugins.py    # one or more files; without any, every file in the record
```

It lists what no test notices. `tests/data/lost-code.json` holds the ones where that's fine, each with the reason: write a test for a new one, or add it there. The record names a statement by its file, the function it's in and its text, so when a function moves to another file, move its entries too (it says which). A small file takes about 5 minutes, all of them one to two hours. When it's stopped, the same command goes on from there. With `--public` it uses the public tests only. `tests/run.py` and CI never start it.

Did you change something the AI reads (a guide, a tool description, a tool's result)? Then also run the AI decision tests: a real Claude uses your version against the same fake Telegram, and each scenario checks what it did.

```sh
python3 tests/hosted/ai/run.py
```

They need the `claude` command line and use your own plan or API key (about $1.40 for all of them on Sonnet), so `tests/run.py` and CI never start them. Put the table in the pull request. [docs/e2e/README.md](docs/e2e/README.md#before-this-the-ai-decision-tests) says more.

## Pull requests

- Keep each PR focused on one change. PRs are squash-merged, so the PR title becomes the commit message.
- Update the docs when behaviour or setup changes: the README, [docs/self-hosting.md](docs/self-hosting.md), [docs/messaging-apps/](docs/messaging-apps), [server/README.md](server/README.md), [server/ARCHITECTURE.md](server/ARCHITECTURE.md), the setup page [server/connector/SETUP.md](server/connector/SETUP.md), or the platform's `ARCHITECTURE.md`.
- Would someone who uses this repo notice the change? Add a line to [CHANGELOG.md](CHANGELOG.md).
- Keep the relay dependency-free.
- **Never** put a bot token, a WhatsApp agent key, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots.

## When a safety test fails

### What the outside gets changed

`tests/data/outside/` records what connected agents and apps get from the server: each agent's tools and instructions, the setup pages, how every address answers, and the sign-in. A test fails when the server no longer matches it. If you meant the change, rewrite the record and commit it, so the pull request shows exactly what changes for people:

```sh
python3 tests/outside.py --update
```

The long guides inside the tools' descriptions have a record of their own, `tests/data/guides/`. After a change to one, update that first: `python3 -I tests/test_guide_layers.py --update` (`duet.txt` and `waker.txt` are edited by hand).

### What monitoring sends changed

`tests/hosted/test_monitoring.py` walks one person through a sign-in, a new bot, a message and its answer, tool calls (one fails) and removing the bot, on Telegram and on WhatsApp, with a fake PostHog. `tests/hosted/data/monitoring.json` records every event, its fields and whose event it is. If you meant the change, rewrite the record and commit it:

```sh
python3 tests/hosted/test_monitoring.py --update
```

It also fails when an event holds a name, anything anyone wrote, a token or a secret. Then fix the change: `--update` refuses to write that.

### The border between the core and the hosted parts moved

The core is the web server (`server/app.py`), messaging, the agents and the connector. The hosted parts are everything in `server/hosted/` (the hosted start, the sign-in, analytics, the plugins, saving to the database), and whatever names PostHog, Neon or Render. `tests/data/border.json` lists each place where the core uses a hosted part, and `tests/test_border.py` compares it with the code. Two are left: the start command, and the tool listing for directories (`server/connector/local.py`).

- **A new place**: don't add it to the list. Let `server/hosted/start.py` hand the core what it needs, as a function or a value. If you only moved or renamed code, change its entry.
- **A place that's gone**: take its entry off the list, by hand. The list only gets shorter.

### Updates and rollbacks

`tests/hosted/test_saved_state.py` starts the server on state that an older version saved (`tests/hosted/data/made-up-saved-state.json`: made-up people, bots and sign-ins), and checks that everyone goes on as before and that the older version could still read what's saved now. When it fails, change the code so that it still reads the old state, and still writes what the old version needs.

Before a deploy, do the update and the rollback for real, with the code of the commit that is live (it needs that commit in your clone, `1b54493` or later, and takes about a minute):

```sh
python3 tests/hosted/test_saved_state.py --with <the live commit>
```

After a deploy, `--make <the live commit>` writes the made-up state again with that version. Do it only when nobody would roll back to an older one. To add someone new and leave everyone in the file as they are, give them a function like `make_more_people`, let `add` run that one, and run `--add` with the commit that the file names.

## Licence

By contributing, you agree that your contributions are licensed under the [GNU Affero General Public License v3.0](LICENSE), and you sign the [Contributor License Agreement](CLA.md) once: a bot asks on your first pull request. The Switchboard name and logo are covered by the [trademark policy](TRADEMARK.md), and [NOTICE](NOTICE) lists the copyright holder and the third-party files.
