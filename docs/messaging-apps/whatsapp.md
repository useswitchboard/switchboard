# Switchboard on WhatsApp

Switchboard can talk to you on WhatsApp as well as on Telegram. It uses WhatsApp's official **Agent Platform**: in WhatsApp you create an *agent*, which is a chat of its own, and its API key lets Switchboard read and answer that chat. You don't need a business number, a QR-code pairing or a public webhook.

Agents are rolling out by country. If your WhatsApp has **Settings → Agents**, you can use this.

## How it works

- **Each agent is one chat, and one AI.** A WhatsApp agent is like a Telegram bot: one AI session (Claude Code, Claude Duet, ChatGPT, Codex, Dots, Grok Bot, Grok Build or Antigravity) answers it. For another AI, create another agent ("Claude · Website", "Grok · Home" …) and connect it from that AI's own session.
- **Only you can talk to your agents.** WhatsApp lets an agent talk only to the person who created it, so there are no groups, no other users and no pairing. Your first message makes you the owner.
- Switchboard polls WhatsApp for you, on its server (one long poll per agent key). Your agent's key is stored sealed (encrypted), and never shown, logged or returned by a tool.

## Set it up

1. Paste this into a Claude Code cloud session (claude.ai/code), Claude Duet, a ChatGPT chat (on Medium or higher), Codex thread or Dots, Grok Bot, a Grok Build chat, or a new Antigravity chat on your computer:

   ```
   Set up https://mcp.useswitchboard.chat/setup.md
   ```

2. When the sign-in page asks where you want to chat, pick **WhatsApp**.
3. In WhatsApp: **Settings → Agents**, and add an agent. Name it (e.g. "Claude") and give it a picture if you like: `/newavatar` later sends you one.
4. In the agent's chat, copy its **API key**, and paste it on the sign-in page. Only there: never in a chat.
5. Say hi to your agent. The first message makes you its owner. The sign-in page takes you back to your AI, which finishes the setup, and the agent tells you `🟢 I'm ready.` From then on, every message goes to your agent's session.

**More agents.** Each agent gets its own AI session: create another agent in WhatsApp, start a new session (a new Claude Code session, ChatGPT chat, Grok Bot, Grok Build chat, or Antigravity chat on your computer), paste the setup link there, and paste the new agent's key on its sign-in page.

**Signing in again** (a new session, say) with an agent that's already connected: the sign-in page shows an 8-digit code. Send it to the agent in WhatsApp, and answer *yes* when it asks.

## On a server of your own

You can run Switchboard yourself, for one agent. You need Python 3.10 or newer and this repo. There is no sign-in: your server has a key of its own, and whoever has it may call.

1. In WhatsApp: **Settings → Agents**, and add an agent.
2. In the repo's folder, run `python3 -m server setup`. Pick WhatsApp, and paste the agent's **API key** (Chat info → API key). It doesn't show as you type.
3. When setup asks, say hi to your agent in WhatsApp. That's how setup learns which agent the key is for.
4. Pick the AI that answers: Claude Code, Claude Duet, ChatGPT, Codex, Dots, Grok Bot or Grok Build. Claude Code and Grok Build can run on the same computer. The others, and those two in the cloud, need a public address for your server, such as a tunnel's.
5. Start the server with `python3 -m server`, and leave it running. The agent answers your hi, and you're its owner.
6. Do the last step that setup printed: it connects your AI. The agent then tells you `🟢 I'm ready.`

The key is kept sealed (encrypted) in `~/.switchboard`. What opens it is in the same folder, so keep that folder to yourself: only your user on the computer can read it.

**What's different there:**

- One server runs one agent. For another one, run another server, with its own folder (`SWITCHBOARD_HOME`) and port (`PORT`).
- **A new key**: when WhatsApp stops accepting the key, the server's log says so. Stop the server, run `python3 -m server setup` again with the new key, and start it. The agent keeps its owner and chats, however long that takes.
- There are no sign-in codes and no `/unlink`, because there are no accounts.
- If you pick Telegram in setup later, the WhatsApp key is removed from the folder's settings. The agent's chats stay in the folder, so it goes on from there if you come back.

How the server works: [server/README.md](../../server/README.md#the-self-hosted-server-selfhosted).

## What's different from Telegram

WhatsApp agents can't do everything a [Telegram bot](telegram.md) can, so Switchboard does the closest thing:

| | Telegram | WhatsApp |
|---|---|---|
| While it works | Thinking… and typing | Your message gets blue ticks and the typing indicator, refreshed while it works |
| Progress updates | A status message, edited in place | A `⏳` message only for long work (the first after a minute, then at most one every 3 minutes) |
| Buttons and approvals | Buttons | A numbered list: answer with the number. Approvals: answer *yes* or *no* |
| Formatting | Rich Markdown | WhatsApp's own: *bold*, _italic_, ~strike~, `code`, lists and quotes. Headings become bold lines and tables a monospace block |
| Long replies | Split into messages | Split at 4096 characters. A very long reply comes as 3 messages plus the whole text as a `.md` file |
| Files | Photos and documents | Images (5 MB), video, audio and documents (16 MB), both ways. Voice notes arrive as audio files |
| Editing and reactions | Yes | No: WhatsApp agents can't edit messages or react. Your reactions to the agent's last reply do reach it |
| Groups, topics, smart mode | Yes | No: an agent is a one-to-one chat |
| Bot name and picture | Set by Switchboard | You set them in WhatsApp. `/newavatar` sends you a generated picture to use |

Commands are the same, typed as messages: `/new` (not for a Muse, which keeps its own memory), `/stop`, `/status`, `/help`, `/newavatar`.

One connector sign-in can have several WhatsApp numbers and Telegram accounts: the first agent you add from another number waits for your Approve in Telegram once (or, with no Telegram account, a code), and that links the number ([Telegram: more than one account](telegram.md#more-than-one-account)). Send `/unlink` to an agent of a linked number to undo it.

## Limits

WhatsApp allows each agent 12 messages a minute. Switchboard keeps under that, so very chatty replies queue for a moment. Messages and files are kept by WhatsApp for 30 days.

Agent chats aren't end-to-end encrypted: WhatsApp says a Meta service handles them for the agent. Your personal chats aren't affected.

## If something's wrong

- **The agent stopped answering, no blue ticks**: its key was probably rotated (or WhatsApp was reinstalled), and WhatsApp now rejects the old one. Copy the agent's current API key and paste it on [the WhatsApp page](https://mcp.useswitchboard.chat/whatsapp). It's recognized as the same agent: "✅ The agent's new key is saved. It's answering again." Do it within a day: a key that stays rejected for 24 hours is dropped, and once an account has no key left, its data is deleted.
- **The page says the key didn't work**: copy it again from the agent's chat, the whole of it.
- **"That agent already answers another AI"**: each agent talks to one AI. Add a new agent in WhatsApp for this one.
- **"That took too long"**: the page waits 30 minutes for your first message to the agent. Paste the key again and say hi.
- **The agent says "⏳ Connecting … to me"**: the setup isn't finished. Go back to your AI and follow it.
- **"⚠️ Your Claude agent stopped listening"**: the Claude Code session that answers the agent ended, or waits for a permission. Open the link in that message: allow what it asks for, or if it asks nothing, send *resume*.

Muse is on Telegram only for now: it can't connect a WhatsApp agent.
