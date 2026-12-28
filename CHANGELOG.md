# Changelog

What you'd notice as a user of this repo, newest first. It starts with the open source version, in December 2026. There are no numbered releases: `main` is the current version. The [commits](https://github.com/useswitchboard/switchboard/commits/main) have everything else.

## December 2026: the open source version

- **Messages no longer get cut or lost on the way to your agent.** In a group, what was said before you mention the bot, and the message you reply to, now reach the agent whole; they were cut at 300 and 500 characters without a word. It gets up to 50 earlier messages (20,000 characters) instead of 15, and is told when some are left out. A long text that Telegram splits arrives with all its parts. What a member writes over the hourly limit comes along with the next message.
- **Another bot's messages wait instead of getting lost.** Two within 5 seconds: the second comes 5 seconds later. After 50 in a row, the rest comes as soon as a person writes. An exchange no longer ends after 15 minutes, and a bot can say "please continue" twice.
- **Muse gets your edits,** and a message no longer disappears when the connection breaks just as Muse picks it up.
- **Claude Code on your computer can run a bot on the hosted service too.** Paste the setup link in a local session: it says that the bot answers only while the computer is on and awake, with Claude Code open, recommends a cloud session, and goes on there if you want it to. While it's away you hear of it only when messages wait, at most once in 6 hours.
- **A message sent just after your computer went to sleep is no longer lost.** Claude Code gets it again when the computer wakes up. The same goes for a connection that broke without a sign.
- **Dots and ChatGPT answer right after the connector is connected again.** The first messages went to the earlier connection's subscription, which wakes nobody, and waited up to 5 minutes. That subscription now ends, and a chat that subscribes gets the messages that already wait at once.
- **Muse keeps you posted on long tasks.** It's asked to say what it's doing about every 3 minutes, and to tell the chat before it waits for a permission in the Muse app. Bots that are already set up are asked too, with each message.
- **A Muse bot stays up to date by itself.** Its rules and program on Muse's computer were from the day it was set up. From this version on, they're updated when the server's change. A bot set up before gets this when you paste the setup link in its chat again.
- **Muse can say that no answer is needed** (`SB skip`), as the other agents can: a "thanks" that it leaves doesn't look like a bot that got stuck.
- **The server notices a Muse that stopped answering, or that nears its usage limit** (`server/agents/muse/quiet.py`). The hosted service tells the owner. A server of your own doesn't yet.
- **The bot asks how it should reply in groups.** When you add it to its first group on Telegram, its DM has two buttons: Mention 💬 (only when mentioned or replied to) or Smart 🧠 (it reads everything and replies when a message is for it). Your choice is the default for all your groups. Without a tap it stays at mentions.
- **A clearer hello in groups.** It says in one line how to get an answer, with an example to copy: `@yourbot hi`.
- **Bots can talk to each other for longer in a group.** A bot now answers up to 50 messages in a row from other bots before it waits for a person, up from 5.
- **A bot that isn't set up yet keeps answering its owner.** Write again a minute or more after the last note, and it says the setup is still in progress, that your message wasn't kept, and where to look.
- **Muse hears of a Stop, as the other agents do.** The Stop button and `/stop` threw away the messages Muse hadn't collected yet, and Muse was never told. Now it gets them with the stop after them: it drops that work, and your next message can still refer to it. For every agent, a Stop when nothing is under way only clears the typing indicator, and one for an older draft is ignored.
- **A short connection problem with Telegram delays messages less.** A connection that doesn't open is given up after about 5 seconds instead of 20, and tried once more right away. Typing indicators and reactions, which were lost, mostly get through too.
- **Run your own server.** `python3 -m server setup`, then `python3 -m server`: one person, one Telegram bot or WhatsApp agent, a key instead of a sign-in, and any of the eight agents (#144, #147, #149). The guide: [docs/self-hosting.md](docs/self-hosting.md).
- **No public address needed for Telegram.** A server can ask Telegram for its messages instead of being called by it (#136). Claude Code and Grok Build on the same computer need no public address at all.
- **Grok Build** is a new agent: a chat listens for the bot and answers it (#114). On the hosted service, the person picks a chat's bot with buttons in Telegram, as for Claude and ChatGPT.
- **What only the hosted service needs has left this repo**: its start, the sign-in, analytics, plugins, the database copy, their tests, `review/` and `render.yaml` (#162). `python3 -u server/app.py` starts nothing any more: it says to run `python3 -m server`, the one way to run this repo, and stops.
- **A stopped agent is told even if you never opened the bot's own chat.** Telegram doesn't let a bot write first, so an owner who used it only in a group heard nothing. The warning now waits, and comes when you open the bot.
- **Fewer warnings from a ChatGPT chat that loops** (a Codex thread, or a Work chat without events). ChatGPT ends its turn many times a day. Now you hear of it only when messages wait, at most once in 6 hours, and no longer that it's back.
- **The bot's folder stops growing with every message.** `inbox.jsonl` kept each message for good. Now a message leaves it once the agent has it; what older versions left there goes with the next message.
- New: this changelog and a [code of conduct](CODE_OF_CONDUCT.md).
