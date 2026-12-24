# Security

## Reporting a vulnerability

Please don't open a public issue for a security problem.

Report it privately through GitHub instead: on this repository, open the **Security** tab and choose **Report a vulnerability**. Only the maintainers can see the report.

Include what you found, how to reproduce it, and what an attacker could do with it. We'll reply as soon as we can and keep you posted while we fix it.

## Your data

Your data stays yours: on the hosted service it passes through us to reach your agent, and we don't use it.

## Things to keep private

**On the hosted service,** Switchboard gets your Telegram bot's token by itself and never stores it, so there's no bot token for you to paste anywhere. Keep these private:

- **Your WhatsApp agent key.** Paste it only on Switchboard's sign-in page (or its `/whatsapp` page). Never paste it into a chat with your agent or anyone else, or into an issue.
- **Your sign-in.** Approve a sign-in in Telegram (or send the WhatsApp sign-in code to your agent and reply yes) only if you just started it yourself from your own agent. The manager bot, and your WhatsApp agent, show which app the sign-in is for: check it before you approve.
- **Your bot.** Your Telegram bot belongs to you, in your Telegram account. Only you, as its owner, decide who may talk to it. To stop using Switchboard with a Telegram bot, use "Delete my data" in the manager bot's `/mybots`, or delete the bot in Telegram.

**On a server of your own** ([docs/self-hosting.md](docs/self-hosting.md)), your data stays on your computer, apart from what goes to Telegram and to your agent. Keep these private:

- **Your bot's token.** Type it only when `python3 -m server setup` asks. If it leaks, make a new one in @BotFather and run setup again.
- **The key, and the connector's address, which has the key in it.** Whoever has it can read what people send your bot, and answer. If it leaks, run `python3 -m server setup --new-key` and restart the server.
- **The claim link,** until you've opened it: whoever opens it first owns the bot.
- **The folder `~/.switchboard`.** It holds all of these and recent messages.

Never paste chat IDs, user IDs or screenshots with other people's messages into an issue.
