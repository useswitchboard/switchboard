# Security

## Reporting a vulnerability

Please don't open a public issue for a security problem.

Report it privately through GitHub instead: on this repository, open the **Security** tab and choose **Report a vulnerability**. Only the maintainers can see the report.

Include what you found, how to reproduce it, and what an attacker could do with it. We'll reply as soon as we can and keep you posted while we fix it.

## Things to keep private

Switchboard runs on your own agent's machine. Never share, commit, or paste into an issue:

- your Telegram bot token (`TELEGRAM_BOT_TOKEN`)
- your `access.json`, `routes.json` or other files from the relay's state directory, which hold chat IDs and user IDs
