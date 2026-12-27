# Changelog

What you'd notice as a user of this repo, newest first. It starts with the open source version, in December 2026. There are no numbered releases: `main` is the current version. The [commits](https://github.com/useswitchboard/switchboard/commits/main) have everything else.

## December 2026: the open source version

- **A bot that isn't set up yet keeps answering its owner.** Write again a minute or more after the last note, and it says the setup is still in progress, that your message wasn't kept, and where to look.
- **Muse no longer loses a message to a Stop nobody pressed.** Telegram sends the Stop button's signal by itself at times, for example with your next message, and that threw away what Muse hadn't collected yet. Now those messages stay. Typing `/stop` still drops them. For every agent, a Stop for a draft that's no longer on screen is ignored.
- **Run your own server.** `python3 -m server setup`, then `python3 -m server`: one person, one Telegram bot or WhatsApp agent, a key instead of a sign-in, and any of the eight agents (#144, #147, #149). The guide: [docs/self-hosting.md](docs/self-hosting.md).
- **No public address needed for Telegram.** A server can ask Telegram for its messages instead of being called by it (#136). Claude Code and Grok Build on the same computer need no public address at all.
- **Grok Build** is a new agent: a chat listens for the bot and answers it (#114). On the hosted service, the person picks a chat's bot with buttons in Telegram, as for Claude and ChatGPT.
- **What only the hosted service needs has left this repo**: its start, the sign-in, analytics, plugins, the database copy, their tests, `review/` and `render.yaml` (#162). `python3 -u server/app.py` starts nothing any more: it says to run `python3 -m server`, the one way to run this repo, and stops.
- **A stopped agent is told even if you never opened the bot's own chat.** Telegram doesn't let a bot write first, so an owner who used it only in a group heard nothing. The warning now waits, and comes when you open the bot.
- **Fewer warnings from a ChatGPT chat that loops** (a Codex thread, or a Work chat without events). ChatGPT ends its turn many times a day. Now you hear of it only when messages wait, at most once in 6 hours, and no longer that it's back.
- New: this changelog and a [code of conduct](CODE_OF_CONDUCT.md).
