# Contributing to Switchboard 🎛️

Thanks for wanting to help! Bug fixes, docs, ideas and new agent platforms are all welcome.

## Before you start

- **Questions or ideas?** Start a [Discussion](https://github.com/useswitchboard/switchboard/discussions).
- **Found a bug?** Open an [issue](https://github.com/useswitchboard/switchboard/issues/new/choose) using the bug form.
- **Security problem?** Report it [privately](https://github.com/useswitchboard/switchboard/security/advisories/new), never in a public issue. See [SECURITY.md](SECURITY.md).
- **Bigger change?** Open an issue or discussion first, so we can agree on the approach before you build it.

## Adding a new agent platform

A new platform is a small adapter on the shared relay. [platforms/README.md](platforms/README.md) walks through it: how events reach your agent, sessions per conversation, replies, identity, and the prompts and docs each platform needs. Open a [new platform issue](https://github.com/useswitchboard/switchboard/issues/new?template=new_platform.yml) to say you're working on one.

## Running the tests

Switchboard is plain Python with no runtime dependencies. The tests talk to a fake Telegram API, so they never need a real bot.

```sh
python -m pip install -r tests/requirements-dev.txt
env -u TELEGRAM_BOT_TOKEN python -m unittest discover -s tests -v
```

CI runs the same tests on Python 3.10 to 3.13, and checks the syntax of every shell script, on each pull request.

## Pull requests

- Keep each PR focused on one change. PRs are squash-merged, so the PR title becomes the commit message.
- Update the docs when behaviour or setup changes: the README, [docs/REFERENCE.md](docs/REFERENCE.md), or the platform's `ARCHITECTURE.md`.
- Keep the relay dependency-free.
- **Never** put a bot token, `access.json`, `routes.json`, chat IDs or other personal data in code, tests, docs or screenshots.

## Licence

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
