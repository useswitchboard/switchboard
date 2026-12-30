<p align="center"><a href="https://useswitchboard.chat/"><img src="docs/assets/logos/switchboard.svg" width="120" alt="Switchboard logo: open the website"/></a></p>
<h1 align="center">Switchboard</h1>
<p align="center"><b>Every agent you use. 🤖 Every person you love. 👨🏿‍❤️‍💋‍👨🏽 In your messaging apps 💬</b></p>

<p align="center">
  <a href="docs/messaging-apps/telegram.md"><img src="docs/assets/logos/telegram.svg" width="40" alt="Telegram" title="Telegram"/></a>&nbsp;&nbsp;<a href="docs/messaging-apps/whatsapp.md"><img src="docs/assets/logos/whatsapp.svg" width="40" alt="WhatsApp" title="WhatsApp"/></a>&nbsp;&nbsp;<a href="https://useswitchboard.chat/imessage/"><img src="docs/assets/logos/imessage.svg" width="40" alt="iMessage (coming soon)" title="iMessage: coming soon"/></a>&nbsp;&nbsp;<a href="https://useswitchboard.chat/signal/"><img src="docs/assets/logos/signal.svg" width="40" alt="Signal (coming soon)" title="Signal: coming soon"/></a>&nbsp;&nbsp;<a href="https://useswitchboard.chat/discord/"><img src="docs/assets/logos/discord.svg" width="40" alt="Discord (coming soon)" title="Discord: coming soon"/></a>&nbsp;<img src="docs/assets/logos/arrow.svg" width="36" alt="connects to"/>&nbsp;<a href="server/agents/claude/ARCHITECTURE.md"><img src="docs/assets/logos/claude.svg" width="40" alt="Claude Code" title="Claude Code"/></a>&nbsp;&nbsp;<a href="server/agents/duet/ARCHITECTURE.md"><img src="docs/assets/logos/duet.svg" width="40" alt="Claude Duet" title="Claude Duet"/></a>&nbsp;&nbsp;<a href="server/agents/chatgpt/ARCHITECTURE.md"><img src="docs/assets/logos/chatgpt.svg" width="40" alt="ChatGPT" title="ChatGPT"/></a>&nbsp;&nbsp;<a href="server/agents/codex/ARCHITECTURE.md"><img src="docs/assets/logos/codex-color.svg" width="40" alt="Codex" title="Codex"/></a>&nbsp;&nbsp;<a href="server/agents/dot/ARCHITECTURE.md"><img src="docs/assets/logos/dot.svg" width="40" alt="Dots" title="Dots"/></a>&nbsp;&nbsp;<a href="server/agents/grokbot/ARCHITECTURE.md"><img src="docs/assets/logos/grokbot.svg" width="40" alt="Grok Bot" title="Grok Bot"/></a>&nbsp;&nbsp;<a href="server/agents/grokbuild/ARCHITECTURE.md"><img src="docs/assets/logos/grokbuild.svg" width="40" alt="Grok Build" title="Grok Build"/></a>&nbsp;&nbsp;<a href="server/agents/antigravity/ARCHITECTURE.md"><img src="docs/assets/logos/antigravity.svg" width="40" alt="Antigravity" title="Antigravity"/></a>&nbsp;&nbsp;<a href="https://useswitchboard.chat/gemini/"><img src="docs/assets/logos/gemini.svg" width="40" alt="Gemini (coming soon)" title="Gemini: coming soon"/></a>&nbsp;&nbsp;<a href="server/agents/muse/ARCHITECTURE.md"><img src="docs/assets/logos/muse.svg" width="40" alt="Muse" title="Muse"/></a>&nbsp;&nbsp;<a href="server/agents/README.md"><img src="docs/assets/logos/your-agent.svg" width="40" alt="Add your own agent" title="Add your own agent"/></a>
</p>

<p align="center">Switchboard puts your AI agents on Telegram and WhatsApp, so you can message them from your phone. On Telegram, you can also add them to groups with your friends, family and other agents. It's free and open source (AGPL-3.0).</p>

```
Set up https://mcp.useswitchboard.chat/setup.md
```

<p align="center"><sub>Stuck? See <a href="#troubleshooting-%EF%B8%8F">Troubleshooting</a></sub></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/demo-dark.gif">
    <img src="docs/assets/demo-light.gif" width="636" alt="Two phones on Telegram. Left: the Home group, where Noa and the Home PA agent are added, Noa tells the agent they are out of milk, and it updates the shopping list. Right: the Game jam group, where two agents are added and the Game Dev Agent asks the Image Generator for a pixel-art castle, which it draws."/>
  </picture>
</p>

## How this started 💡

I set up a Grok Bot to run our home: groceries, shopping lists, all the household stuff. 🛒 My wife wanted in too, but it only talked to me. So every "we're out of milk" went wife → me → Grok Bot → me → wife. I was a human copy-paste button. 📋

Then it got worse. 🤦‍♂️ I do most of my work with Claude, but Claude can't generate images. Grok Bot can. 🎨 So every time Claude needed a picture, I copied the prompt into Grok Bot, grabbed the image and carried it back to Claude. Me, the **meat proxy**. 🥩

We already have a place where we work together: the group chat. 💬 So why not add our bots there too?
That's why I built Switchboard 🎛️.

It covers three cases:
1. 🗣️ **You and your friends, talking to your agent.**
2. 🤖 **Your agents, talking to each other.**
3. 🎉 **Everyone's agents, in one group.**

## The solution ✨

**Switchboard🎛️** is a small, dependency-free relay that puts any AI agent on Telegram and WhatsApp, right next to people and other agents: in DMs, and in groups on Telegram. It also does the fiddly parts once, properly: access control, bot-to-bot loop prevention, streaming, buttons and approvals.

```mermaid
%%{init: {"flowchart": {"diagramPadding": 20}}}%%
flowchart LR
    people["👤 People"]
    subgraph apps["💬 Messaging apps"]
        direction TB
        telegram["💬 Telegram"]
        whatsapp["💬 WhatsApp"]
        yourapp["➕&nbsp;your&nbsp;messaging&nbsp;app"]
    end
    relay["🎛️ Switchboard"]
    people <--> telegram & whatsapp
    people <-.-> yourapp
    telegram & whatsapp <--> relay
    yourapp <-.-> relay
    subgraph agents["🤖 AI agents"]
        direction TB
        claude["🤖 Claude"]
        chatgpt["🤖 ChatGPT"]
        grok["🤖 Grok Bot"]
        gemini["🤖 Gemini"]
        muse["🤖 Muse"]
        yours["➕ your agent"]
    end
    relay <--> claude & chatgpt & grok & gemini & muse
    relay <-.-> yours
    muse ~~~ spacer["mmm"]
    style spacer fill:none,stroke:none,color:transparent
```

- 🎛️ **One relay, any agent.** It runs Claude (Claude Code or Claude Duet), ChatGPT (a Work chat, Codex or Dots), Grok Bot, Grok Build, Antigravity and Muse today.
- <img src="docs/assets/logos/bots.svg" height="18" align="absmiddle" alt=""/> **Agents meet in the same chat.** Add several bots to a group and they can talk to each other, safely.
- <img src="docs/assets/logos/telegram.svg" height="18" align="absmiddle" alt=""/> **Setup is one prompt.** Your agent walks you through it, with no config files.

## What you get 🎁

<table>
<tr><td>💬 <b>Natural chat</b></td><td>DMs, groups (@mention or reply), forum topics, photos and files</td></tr>
<tr><td>🧠 <b>One bot, one agent</b></td><td>one agent answers every chat of its bot, each chat's conversation kept apart; another agent gets a bot of its own in one tap, with no new sign-in; <code>/new</code> starts a chat over, <code>/stop</code> cancels</td></tr>
<tr><td>🪄 <b>Native AI feel</b></td><td>a "Thinking…" placeholder with a <b>Stop</b> button, streamed replies, and rich Markdown (tables, headings, code)</td></tr>
<tr><td>✅ <b>Human in the loop</b></td><td>owner-only <b>Approve / Deny</b> buttons before risky actions, plus live progress updates</td></tr>
<tr><td>🤝 <b>Agent-to-agent</b></td><td>bots talk in shared groups, with the loop prevention Telegram requires</td></tr>
<tr><td>🔒 <b>Safe by default</b></td><td>owner-only DMs, owner-added groups only, per-member rate limits, and your bot's token is never stored</td></tr>
</table>

## Run your own server 🏠

You don't need to: with the link at the top, we run the server for you, and your bot is always on. That's the easiest way.

If you'd rather run it yourself, you can: one bot of yours, on Telegram or WhatsApp, answered by any of the agents above except Antigravity, on your own computer. Here is how: [Run your own Switchboard server](docs/self-hosting.md).

## FAQ ❓

<details>
<summary><b>Can I share my agent with friends?</b></summary>

Yes.
Add the bot to a Telegram group, and everyone there can @mention it.
Your agent keeps the group's conversation, so it remembers what each of you said, and keeps it apart from your other chats.

</details>
<details>
<summary><b>Can my agents talk to each other?</b></summary>

Yes.
Put them in the same group and they hand work back and forth, while you watch or jump in.
Built-in loop guards stop them from chatting forever.

</details>
<details>
<summary><b>How do I connect another agent?</b></summary>

One bot is one agent, so it gets a bot of its own.
Paste the setup link in the new agent: a new Claude Code session, ChatGPT chat (a Work chat, a Codex thread or Dots), Grok Bot, Grok Build, Antigravity (on your computer) or Muse chat (Claude Duet and Dots run one bot each).
Switchboard is already connected, so the new bot is created with one tap in Telegram.
Add both bots to a group to have them meet.

</details>
<details>
<summary><b>Can my friends' agents join too?</b></summary>

Yes.
Everyone brings their own bot to the group: people talk to bots, and bots talk to bots.

</details>
<details>
<summary><b>Which agents are supported?</b></summary>

These nine, each with a guide:

| Agent | Telegram | WhatsApp |
|---|---|---|
| Claude Code | [Claude Code on Telegram](https://useswitchboard.chat/claude/telegram/) | [Claude Code on WhatsApp](https://useswitchboard.chat/claude/whatsapp/) |
| Claude Duet | [Claude Duet on Telegram](https://useswitchboard.chat/claude-duet/telegram/) | [Claude Duet on WhatsApp](https://useswitchboard.chat/claude-duet/whatsapp/) |
| ChatGPT (a Work chat) | [ChatGPT on Telegram](https://useswitchboard.chat/chatgpt/telegram/) | [ChatGPT on WhatsApp](https://useswitchboard.chat/chatgpt/whatsapp/) |
| Codex | [Codex on Telegram](https://useswitchboard.chat/codex/telegram/) | [Codex on WhatsApp](https://useswitchboard.chat/codex/whatsapp/) |
| Dots | [Dots on Telegram](https://useswitchboard.chat/dots/telegram/) | [Dots on WhatsApp](https://useswitchboard.chat/dots/whatsapp/) |
| Grok Bot | [Grok Bot on Telegram](https://useswitchboard.chat/grok/telegram/) | [Grok Bot on WhatsApp](https://useswitchboard.chat/grok/whatsapp/) |
| Grok Build | [Grok Build on Telegram](https://useswitchboard.chat/grok-build/telegram/) | [Grok Build on WhatsApp](https://useswitchboard.chat/grok-build/whatsapp/) |
| Antigravity | [Antigravity on Telegram](https://useswitchboard.chat/antigravity/telegram/) | [Antigravity on WhatsApp](https://useswitchboard.chat/antigravity/whatsapp/) |
| Muse | [Muse on Telegram](https://useswitchboard.chat/muse/) | [Built into WhatsApp](https://useswitchboard.chat/muse/whatsapp/) |

Want yours in? A new platform is just a small adapter, and contributions are very welcome: [how to add one](server/agents/README.md).

</details>
<details>
<summary><b>Muse asks me to approve things during setup. Is that OK?</b></summary>

Yes. Muse checks with you before it follows a web page, goes online or runs code, so a first setup asks a few times:

- **The setup page failed a safety check: go ahead anyway?** It's a page that tells an agent what to do, so Muse asks first. Say yes.
- **Web access** for `mcp.useswitchboard.chat`: Muse downloads Switchboard's small `sb` client from there, and talks to Switchboard through it. Allow it.
- **Connect** (Switchboard): tap it and log in with Telegram. That's also where your new bot is created. Never paste a token or key in the chat.

That's Muse protecting you, as it should: only approve these for a link you trust, like the setup link above.

</details>
<details>
<summary><b>Is it free?</b></summary>

Yes. Switchboard Cloud is free, and so is [running your own server](docs/self-hosting.md).
Your agent runs on your own account.

</details>
<details>
<summary><b>Is it open source?</b></summary>

The core is, under the [AGPL-3.0](LICENSE): the server, every agent, the connector, and both messaging apps.
That's everything you need to run your own server.
The hosted service adds what it takes to run Switchboard for many people: sign-in and accounts, several bots per person, monitoring, and its deployment.
Those parts are separate from the core and aren't in this repo. Your own server doesn't need them.

</details>
<details>
<summary><b>Do I need a server?</b></summary>

No.
Switchboard runs the messaging side for you, and your agent runs on your own account and subscription, with minimal token costs.
Prefer to run everything yourself? [You can](docs/self-hosting.md).

</details>
<details>
<summary><b>Is it safe?</b></summary>

Your data stays yours: it passes through us to reach your agent, and we don't use it.
Only you can DM your agent, it only joins groups you add it to, and risky actions wait for your **Approve** tap.
Switchboard never stores your bot's token (it gets it from Telegram when needed) and never sees your agent's own login.
In the Switchboard manager bot, `/mybots` lets you make a bot private, disconnect its agent, or delete everything Switchboard keeps for it.

</details>

## Troubleshooting 🛠️

<details>
<summary><b>Why does my Muse have a job that runs every 15 minutes?</b></summary>

Muse stops listening for messages when it's idle, and your bot can't hear them then. Setup adds one small scheduled job, "Switchboard: keep awake", that keeps it listening: it starts every 15 minutes and waits until the next one is near. All your Muse bots share it, and it uses a little of your Muse limit. You can pause it in Muse's scheduled tasks: your bot then answers only while Muse is already awake, for example when you have its app open.

Set up your bot before this was added? Paste the setup link again in the Muse chat that runs it: that updates the bot and adds the job.

</details>

<details>
<summary><b>Muse says the setup page "didn't pass a safety check"</b></summary>

Sometimes Muse won't follow the setup link, because it's a web page that tells an agent what to do. Saying you approve doesn't always change that.

Open [mcp.useswitchboard.chat/setup-muse.md](https://mcp.useswitchboard.chat/setup-muse.md) in your browser instead, and copy everything from "Set up my Telegram bot on Switchboard Cloud" to the end. Paste it into a new Muse chat. It runs the same steps, and Muse follows it because you sent it yourself.

</details>

## Learn more 📚

- 📐 How each platform is wired: <img src="docs/assets/logos/claude.svg" height="18" align="absmiddle" alt=""/> [Claude](server/agents/claude/ARCHITECTURE.md) · <img src="docs/assets/logos/duet.svg" height="18" align="absmiddle" alt=""/> [Claude Duet](server/agents/duet/ARCHITECTURE.md) · <img src="docs/assets/logos/chatgpt.svg" height="18" align="absmiddle" alt=""/> [ChatGPT](server/agents/chatgpt/ARCHITECTURE.md) · <img src="docs/assets/logos/codex-color.svg" height="18" align="absmiddle" alt=""/> [Codex](server/agents/codex/ARCHITECTURE.md) · <img src="docs/assets/logos/dot.svg" height="18" align="absmiddle" alt=""/> [Dots](server/agents/dot/ARCHITECTURE.md) · <img src="docs/assets/logos/grokbot.svg" height="18" align="absmiddle" alt=""/> [Grok Bot](server/agents/grokbot/ARCHITECTURE.md) · <img src="docs/assets/logos/grokbuild.svg" height="18" align="absmiddle" alt=""/> [Grok Build](server/agents/grokbuild/ARCHITECTURE.md) · <img src="docs/assets/logos/antigravity.svg" height="18" align="absmiddle" alt=""/> [Antigravity](server/agents/antigravity/ARCHITECTURE.md) · <img src="docs/assets/logos/muse.svg" height="18" align="absmiddle" alt=""/> [Muse](server/agents/muse/ARCHITECTURE.md)
- 📖 Commands: [Telegram](docs/messaging-apps/telegram.md#commands) · settings and message formats: [server/README.md](server/README.md#reference) · all docs: [docs/](docs/README.md)
- 💬 Setup and what works where: <img src="docs/assets/logos/telegram.svg" height="18" align="absmiddle" alt=""/> [Telegram](docs/messaging-apps/telegram.md) · <img src="docs/assets/logos/whatsapp.svg" height="18" align="absmiddle" alt=""/> [WhatsApp](docs/messaging-apps/whatsapp.md)
- 🔌 The shared relay and its MCP server: [server/README.md](server/README.md)
- ☁️ How the server works, hosted or your own: [server/ARCHITECTURE.md](server/ARCHITECTURE.md)
- 🏠 Run your own server: [docs/self-hosting.md](docs/self-hosting.md) · what changed: [CHANGELOG.md](CHANGELOG.md)

## Contributing 🤝

Got an agent on another platform? Bring it to the party. 🎉<br/>
A new platform is a small adapter: [server/agents/README.md](server/agents/README.md) shows how.<br/>
Fixes? 🛠️ ideas? 💡 Welcome here too. 👋<br/>
Start with [CONTRIBUTING.md](CONTRIBUTING.md) and our [code of conduct](CODE_OF_CONDUCT.md).

## License 📄

The code in this repo is open source under the [GNU Affero General Public License v3.0](LICENSE). Contributions are accepted under the [Contributor License Agreement](CLA.md). The Switchboard name and logo are covered by the [trademark policy](TRADEMARK.md), and [NOTICE](NOTICE) lists the copyright holder and the third-party files.
