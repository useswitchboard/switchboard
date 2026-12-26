# Changelog

What you'd notice as a user of this repo, newest first. It starts with the open source version, in December 2026. There are no numbered releases: `main` is the current version. The [commits](https://github.com/useswitchboard/switchboard/commits/main) have everything else.

## December 2026: the open source version

- **Antigravity** (Google's agent) is a new agent on the hosted service: a chat on your computer listens for the bot and answers it, while the computer is on and awake with Antigravity open (#138).
- **Run your own server.** `python3 -m server setup`, then `python3 -m server`: one person, one Telegram bot or WhatsApp agent, a key instead of a sign-in, and any of the eight agents (#144, #147, #149). The guide: [docs/self-hosting.md](docs/self-hosting.md).
- **No public address needed for Telegram.** A server can ask Telegram for its messages instead of being called by it (#136). Claude Code and Grok Build on the same computer need no public address at all.
- **Grok Build** is a new agent: a chat listens for the bot and answers it (#114). On the hosted service, the person picks a chat's bot with buttons in Telegram, as for Claude and ChatGPT.
- **What only the hosted service needs has left this repo**: its start, the sign-in, analytics, plugins, the database copy, their tests, `review/` and `render.yaml` (#162). `python3 -u server/app.py` starts nothing any more: it says to run `python3 -m server`, the one way to run this repo, and stops.
- New: this changelog and a [code of conduct](CODE_OF_CONDUCT.md).
