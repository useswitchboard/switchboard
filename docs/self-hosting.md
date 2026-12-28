# Run your own Switchboard server

The easiest way to use Switchboard is the hosted service: paste the setup link from the [README](../README.md) and we run the server for you. This page is for running the server yourself.

Your own server runs **one bot, for one owner, answered by one agent**. The bot is a Telegram bot, or a WhatsApp agent. This page shows Telegram; [WhatsApp](#whatsapp-instead-of-telegram) differs in two steps. It has a key instead of a sign-in, and keeps everything in one folder on your computer. The agent gets the same tools and guides as on the hosted service. All eight agents work: Claude Code, Claude Duet, ChatGPT, Codex, Dots, Grok Bot, Grok Build and Muse.

## What you need

- A computer or server with macOS or Linux, and Python 3.10 or newer. There's nothing else to install. It doesn't run on Windows itself.
- A Telegram account.
- Your agent, on your own account.
- For most agents, a public address (next).

## Does your agent need a public address?

An agent that runs somewhere else has to reach your server over the internet.

| Agent | Public address |
|---|---|
| Claude Code, on the same computer | No |
| Grok Build, in a chat on the same computer | No |
| Claude Code in the cloud (claude.ai/code), Grok Build in a Cloud chat | Yes |
| Claude Duet, ChatGPT, Codex, Dots, Grok Bot, Gemini, Muse | Yes |

Telegram never needs one: your server asks Telegram for new messages.

**How to get one.** Use a tunnel: a small program that gives your computer an `https://` address and passes requests on to `http://localhost:8765`, where the server listens. Pick one whose address stays the same, because the address is part of what your agent saves.

One example is [Tailscale Funnel](https://tailscale.com/kb/1223/funnel). It has worked in our tests. Once Tailscale is set up on your computer, this prints your address, and works until you stop it:

```sh
tailscale funnel 8765
```

Another tunnel, or a web server of yours with `https`, can do the same job. But some agents' services refuse some free tunnel addresses: Cloudflare's quick tunnels (`trycloudflare.com`) were refused by Claude and by Muse when we tried. If your agent can't open the setup page through a tunnel, try another tunnel.

## Set it up

**1. Get the code and run setup.**

```sh
git clone https://github.com/useswitchboard/switchboard.git
cd switchboard
python3 -m server setup
```

Setup asks four things:

| It asks for | What to give |
|---|---|
| The messaging app | Telegram or WhatsApp. |
| The bot's token | In Telegram, send `/newbot` to @BotFather and follow it. It gives you the token. The token doesn't show as you type or paste it. |
| The agent | A number from the list. |
| The public address | `https://` and the name, with nothing after it. For an agent on the same computer, just press Enter. |

It then prints three steps. The next ones on this page are the same three.

**2. Open the claim link first.** It looks like `https://t.me/<your bot>?start=claim_…`. Tap **Start** if Telegram shows it. This makes the bot yours. Until someone opens this link, the bot answers nobody, so don't share it. It works once.

**3. Start the server,** and leave it running:

```sh
python3 -m server
```

The bot now tells you, in Telegram, to connect your agent.

**4. Connect your agent.** Setup printed the exact text for your agent, with your server's address in it:

| Agent | Where you add the server |
|---|---|
| Claude Code on the same computer | In a terminal, with the `claude mcp add …` command that setup printed |
| Claude Code in the cloud, Claude Duet | [claude.ai/settings/connectors](https://claude.ai/settings/connectors), **Add custom connector** |
| ChatGPT, Codex, Dots | [chatgpt.com/plugins](https://chatgpt.com/plugins), **Add custom MCP server**, with **No authentication** |
| Grok Bot | In its connectors, a custom connector that runs on **Grok Bot's computer** |
| Grok Build on the same computer | In a terminal, with the command that setup printed: it opens a filled-in window |
| Grok Build in a Cloud chat | [grok.com/dashboard/plugins](https://grok.com/dashboard/plugins?mcp=add) |
| Gemini | With the link that setup printed: it opens Gemini's connectors page, filled in |
| Muse | Nothing to add first. Its chat shows a card that asks for the key: type it there, never into the chat |

Then say the last line that setup printed to your agent: `Set up <your server's address>/setup.md`. It does the rest.

**5. Say hi.** The bot tells you when it's ready. Write to it after that: what you send before doesn't reach your agent.

What you can do with the bot is in [Telegram](messaging-apps/telegram.md): commands, groups, buttons and files.

## WhatsApp instead of Telegram

Setup's first question is the messaging app. With WhatsApp, two steps differ:

- **Setup asks for your WhatsApp agent's key**, not a bot token. Then it waits for you to say hi to the agent in WhatsApp: that tells it which agent the key belongs to.
- **There is no claim link.** Only the person who made a WhatsApp agent can write to it, so the agent is yours from the start.

Every agent but Muse can answer a WhatsApp agent, as on the hosted service. The steps, and what works on WhatsApp, are in [WhatsApp](messaging-apps/whatsapp.md#on-a-server-of-your-own).

## When the bot answers

A bot on your own server answers only while that computer is on, awake and online, and the server is running. If your agent needs a public address, the tunnel has to run too. An agent on the same computer also has to stay open. Telegram keeps new messages for up to a day, so after a short break the bot goes on with them. If you want a bot that's always on without looking after a computer, use the [hosted service](../README.md).

## Stop, start and update

- **Stop** the server with Ctrl-C. It finishes the message it's handling first.
- **Start** it again with `python3 -m server`. It goes on from where it was: same owner, same chats, same agent.
- **Update** it: stop it, then

  ```sh
  git pull
  python3 -m server
  ```

It uses port 8765. For another one, set `PORT` both times. Setup's printed steps then have the port in them:

```sh
PORT=9000 python3 -m server setup
PORT=9000 python3 -m server
```

Without `PORT`, only this computer can reach the server directly. With `PORT` set, as many hosting services set it, the server takes connections from everywhere on that port. The key still guards every address.

## Change something

Run setup again, then stop the server and start it:

```sh
python3 -m server setup
```

Enter keeps an answer. The bot's owner and chats always stay.

| To | Do this |
|---|---|
| **Move to another agent** | Run setup again and pick it, then connect it as setup says. The last agent is let go when the server starts again. If the new agent is in another app, the key changes too, so the last one can't get in. |
| **Use a new token** (you made one in @BotFather) | Run setup again and type it. |
| **Change the public address** | Run setup again and type it. Then change the address in your agent's app too. |
| **Make a new key** (someone may have seen it) | `python3 -m server setup --new-key`, restart the server, and give your agent the new one. The old key works until the restart. |

## The folder, and your secrets

Everything is in `~/.switchboard`, readable only by you:

| | What it holds |
|---|---|
| `config.json` | What setup wrote: the bot's token, the key, the claim code, the agent and the address |
| `state/` | What the server keeps while it runs: who owns the bot, its groups and settings, and recent messages |

- **The token** controls your bot. **The key** lets anyone who has it act as your agent: read what people send the bot, and answer. The connector's address has the key in it, so treat the whole address like a password. Never paste either into a chat, an issue or a screenshot.
- The setup page (`/setup.md`) is open to everyone who knows your address. It never shows the key. A wrong key gets the same answer as an address that doesn't exist.
- The server sends no analytics, and nothing to Switchboard. It talks to Telegram, and to your agent's service when that is how the agent gets its messages.
- Every tool has an optional `llm_model` argument, where the agent can say which model it is. Your own server throws it away. The hosted service counts which models call it.
- To keep the folder somewhere else, set `SWITCHBOARD_HOME` each time you run setup or the server.

**To remove everything:** stop the server, delete the folder, remove the connector in your agent's app, and delete the bot in @BotFather.

## What's different from the hosted service

| | Hosted service | Your own server |
|---|---|---|
| Connecting an agent | Sign in with Telegram or WhatsApp | A key |
| Making the bot | One tap in Telegram | @BotFather, and its token. On WhatsApp, the agent's key, as on the hosted service |
| Bots | Several, on one sign-in | One. Another bot needs another server, with its own folder and port |
| Apps | Telegram and WhatsApp | Telegram or WhatsApp: one per server |
| `/mybots` | In the manager bot | There is no manager bot: run setup again |
| Always on | Yes | While your computer and the server are |

One more thing you may notice: once a week at most, a stranger who writes to your bot gets a short note that it's private, with a link to Switchboard's website. The bot's profile text and its welcome in a group have the link too. To turn this off, start the server like this:

```sh
RELAY_SHARE=0 python3 -m server
```

A profile text that's already set stays: change it in @BotFather.

## If something's wrong

| What you see | What to do |
|---|---|
| "Switchboard isn't set up on this computer" | Run `python3 -m server setup`. |
| "Telegram doesn't accept the bot's token" | The token was replaced, or the bot was deleted. Run setup again with the bot's current token. |
| "another Switchboard server on this computer already gets this bot's messages" | The server is already running in another window. Stop that one first. |
| "Address already in use" | Another program uses port 8765. [Use another port](#stop-start-and-update). |
| "another program is getting this bot's messages", in the server's log | The bot also runs somewhere else. Stop it there, or make a new bot for Switchboard. |
| The bot doesn't answer at all | Is the server running? Did you open the claim link? |
| The bot answers "Almost there: now connect …" | The server works, and your agent isn't connected yet: do step 4. |
| Your agent can't open the setup page | Open `<your address>/setup.md` in a browser. If it doesn't load, the tunnel or the server isn't running. If it does, your agent's service may refuse that tunnel's address: [try another tunnel](#does-your-agent-need-a-public-address). |

How it works inside: [server/README.md](../server/README.md#the-self-hosted-server-selfhosted).
