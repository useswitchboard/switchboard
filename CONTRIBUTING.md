# Contributing to Switchboard 🎛️

Thanks for wanting to help! Bug fixes, docs, ideas and new agent platforms are all welcome.

## Before you start

- **Questions or ideas?** Start a [Discussion](https://github.com/useswitchboard/switchboard/discussions).
- **Found a bug?** Open an [issue](https://github.com/useswitchboard/switchboard/issues/new/choose) using the bug form.
- **Security problem?** Report it [privately](https://github.com/useswitchboard/switchboard/security/advisories/new), never in a public issue. See [SECURITY.md](SECURITY.md).
- **Bigger change?** Open an issue or discussion first, so we can agree on the approach before you build it.

## Adding a new agent platform

Switchboard is hosted: every bot runs on Switchboard Cloud ([server/ARCHITECTURE.md](server/ARCHITECTURE.md)). A new platform is a small adapter in the cloud, on the shared relay. [server/agents/README.md](server/agents/README.md) walks through it: sign-in, how events reach your agent, sessions per conversation, replies, identity, and the prompts and docs each platform needs. Open a [new platform issue](https://github.com/useswitchboard/switchboard/issues/new?template=new_platform.yml) to say you're working on one.

## Running the tests

Switchboard is plain Python with no runtime dependencies. The tests talk to a fake Telegram API, so they never need a real bot.

```sh
python -m pip install -r tests/requirements-dev.txt
python tests/run.py
```

`tests/run.py` runs the test files in parallel (about 40 s; `-j` sets how many at once, and file names run only those). One process for everything still works, just slower: `env -u TELEGRAM_BOT_TOKEN python -m unittest discover -s tests -v`.

CI runs the same tests on Python 3.10 to 3.13 on each pull request.

Did you change something the AI reads (a guide, a tool description, a tool's result)? Then also run the AI decision tests: a real Claude uses your version against the same fake Telegram, and each scenario checks what it did.

```sh
python3 tests/ai/run.py
```

They need the `claude` command line and use your own plan or API key (about $1.40 for all of them on Sonnet), so `tests/run.py` and CI never start them. Put the table in the pull request. [docs/e2e/README.md](docs/e2e/README.md#before-this-the-ai-decision-tests) says more.

## Pull requests

- Keep each PR focused on one change. PRs are squash-merged, so the PR title becomes the commit message.
- Update the docs when behaviour or setup changes: the README, [docs/messaging-apps/](docs/messaging-apps) and [server/README.md](server/README.md), [server/ARCHITECTURE.md](server/ARCHITECTURE.md), the setup page [server/connector/SETUP.md](server/connector/SETUP.md), or the platform's `ARCHITECTURE.md`.
- Keep the relay dependency-free.
- **Never** put a bot token, a WhatsApp agent key, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots.

## Licence

By contributing, you agree that your contributions are licensed under the [GNU Affero General Public License v3.0](LICENSE), and you sign the [Contributor License Agreement](CLA.md) once: a bot asks on your first pull request. The Switchboard name and logo are covered by the [trademark policy](TRADEMARK.md), and [NOTICE](NOTICE) lists the copyright holder and the third-party files.
