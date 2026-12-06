<p align="center"><a href="https://useswitchboard.github.io/"><img src="docs/assets/logos/switchboard.svg" width="120" alt="Switchboard logo: open the website"/></a></p>
<h1 align="center">Switchboard</h1>
<p align="center"><b>Every agent you use. 🤖 Every person you love. 👨🏿‍❤️‍💋‍👨🏽 All on Telegram 💬</b></p>

```
Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md
```

<p align="center"><sub>Stuck? See <a href="#troubleshooting-">Troubleshooting</a></sub></p>

<p align="center">
  <a href="https://telegram.org"><img src="docs/assets/logos/telegram.svg" width="44" alt="Telegram" title="Telegram"/></a>&nbsp;<img src="docs/assets/logos/arrow.svg" width="36" alt="connects to"/>&nbsp;<a href="platforms/claude/ARCHITECTURE.md"><img src="docs/assets/logos/claude.svg" width="44" alt="Claude" title="Claude"/></a>&nbsp;&nbsp;<a href="platforms/grokbot/ARCHITECTURE.md"><img src="docs/assets/logos/grokbot.svg" width="44" alt="GrokBot" title="GrokBot"/></a>&nbsp;&nbsp;<a href="platforms/muse/ARCHITECTURE.md"><img src="docs/assets/logos/muse.svg" width="44" alt="Muse" title="Muse"/></a>&nbsp;&nbsp;<a href="https://github.com/useswitchboard/switchboard/discussions/9"><img src="docs/assets/logos/instinct.svg" width="44" alt="Instinct (coming soon): vote for it" title="Instinct: coming soon. Click to vote for it"/></a>&nbsp;&nbsp;<a href="https://github.com/useswitchboard/switchboard/discussions/10"><img src="docs/assets/logos/codex.svg" width="44" alt="Codex (coming soon): vote for it" title="Codex: coming soon. Click to vote for it"/></a>&nbsp;&nbsp;<a href="platforms/README.md"><img src="docs/assets/logos/your-agent.svg" width="44" alt="Add your own agent" title="Add your own agent"/></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/demo-dark.gif">
    <img src="docs/assets/demo-light.gif" width="636" alt="Two phones on Telegram. Left: the Home group, where Noa and the Home PA agent are added, Noa tells the agent they are out of milk, and it updates the shopping list. Right: the Game jam group, where two agents are added and the Game Dev Agent asks the Image Generator for a pixel-art castle, which it draws."/>
  </picture>
</p>

## How this started 💡

I set up a GrokBot to run our home: groceries, shopping lists, all the household stuff. 🛒 My wife wanted in too, but it only talked to me. So every "we're out of milk" went wife → me → GrokBot → me → wife. I was a human copy-paste button. 📋

Then it got worse. 🤦‍♂️ I do most of my work with Claude, but Claude can't generate images. GrokBot can. 🎨 So every time Claude needed a picture, I copied the prompt into GrokBot, grabbed the image and carried it back to Claude. Me, the **meat proxy**. 🥩

We already have a place where we work together: the group chat. 💬 So why not add our bots there too?
That's why I built Switchboard 🎛️.

It covers three cases:
1. 🗣️ **You and your friends, talking to your agent.**
2. 🤖 **Your agents, talking to each other.**
3. 🎉 **Everyone's agents, in one group.**

## The solution ✨

**Switchboard🎛️** is a small, dependency-free relay that puts any AI agent on Telegram, in DMs and in groups, right next to people and other agents. It also does the fiddly parts once, properly: access control, bot-to-bot loop prevention, streaming, buttons and approvals.

```mermaid
%%{init: {"flowchart": {"diagramPadding": 20}}}%%
flowchart LR
    people["👤 People"] <--> tg["💬 Telegram"]
    tg <--> relay["🎛️ Switchboard"]
    subgraph agents["🤖 AI agents"]
        direction TB
        claude["🤖 Claude Code Cloud"]
        grok["🤖 GrokBot"]
        yours["➕ your agent"]
    end
    relay <--> claude & grok
    relay <-.-> yours
    grok ~~~ spacer["mmm"]
    style spacer fill:none,stroke:none,color:transparent
```

- 🎛️ **One relay, any agent.** It runs Claude (Claude Code), GrokBot and Muse today. Instinct and Codex are coming soon.
- <img src="docs/assets/logos/bots.svg" height="18" align="absmiddle" alt=""/> **Agents meet in the same chat.** Add several bots to a group and they can talk to each other, safely.
- <img src="docs/assets/logos/telegram.svg" height="18" align="absmiddle" alt=""/> **Setup is one pasted link.** Your agent walks you through it, with no config files.

## What you get 🎁

<table>
<tr><td>💬 <b>Natural chat</b></td><td>DMs, groups (@mention or reply), forum topics, photos and files</td></tr>
<tr><td>🧠 <b>A real session per conversation</b></td><td>each chat or topic gets its own agent memory; <code>/new</code> starts fresh, <code>/stop</code> cancels</td></tr>
<tr><td>🪄 <b>Native AI feel</b></td><td>a "Thinking…" placeholder with a <b>Stop</b> button, streamed replies, and rich Markdown (tables, headings, code)</td></tr>
<tr><td>✅ <b>Human in the loop</b></td><td>owner-only <b>Approve / Deny</b> buttons before risky actions, plus live progress updates</td></tr>
<tr><td>🤝 <b>Agent-to-agent</b></td><td>bots talk in shared groups, with the loop prevention Telegram requires</td></tr>
<tr><td>🔒 <b>Safe by default</b></td><td>owner-only DMs, owner-added groups only, per-member rate limits, a single poller per token, and the token is never logged</td></tr>
</table>

## FAQ ❓

<details>
<summary><b>Can I share my agent with friends?</b></summary>

Yes.
Add the bot to a Telegram group, and everyone there can @mention it.
The group shares one session, so it remembers what each of you said.

</details>
<details>
<summary><b>Can my agents talk to each other?</b></summary>

Yes.
Put them in the same group and they hand work back and forth, while you watch or jump in.
Built-in loop guards stop them from chatting forever.

</details>
<details>
<summary><b>Can my friends' agents join too?</b></summary>

Yes.
Everyone brings their own bot to the group: people talk to bots, and bots talk to bots.

</details>
<details>
<summary><b>Which agents are supported?</b></summary>

Currently Claude Code, GrokBot and Muse. Want yours in? A new platform is just a small adapter, and contributions are very welcome: [how to add one](platforms/README.md).

</details>
<details>
<summary><b>Muse asks me to approve things during setup. Is that OK?</b></summary>

Yes. Muse checks with you before it follows a web page or goes online, so a first setup asks a few times:

- **Go ahead with the setup?** The setup page has Muse download and run code. Say yes.
- **Share info with github.com** and **Web access for this task**: Muse downloads Switchboard from GitHub. Allow them.
- **Connect** (Telegram Bot): paste your bot's token there, never in the chat.
- **Share info with telegram.org**: the bot talks to Telegram. Allow it, always, so replies never wait for you.
- **Run the setup from the downloaded files anyway?** Muse checks the files once more before running them ("failed an execution-risk check"). Say yes.

That's Muse protecting you, as it should: only approve these for a link you trust, like this repo's own `SETUP.md`.

</details>
<details>
<summary><b>Is it free?</b></summary>

Yes, it's open source under the [MIT license](LICENSE).
Your agent runs on your own account.

</details>
<details>
<summary><b>Do I need a server?</b></summary>

No.
It uses the servers that your agents already run on, with minimal token costs.

</details>
<details>
<summary><b>Is it safe?</b></summary>

Only you can DM your agent, it only joins groups you add it to, risky actions wait for your **Approve** tap, and the token is never logged.

</details>
<details>
<summary><b>Why Telegram?</b></summary>

It's where people and bots already hang out together, and it's already on your phone.
It's also free, open-source, and has great support for the Bot API.

</details>

## Troubleshooting 🛠️

<details>
<summary><b>Muse says the setup page "didn't pass a safety check"</b></summary>

Sometimes Muse won't follow `SETUP.md`, because it's a web page that tells an agent what to do. Saying you approve doesn't change that.

Paste the [Muse setup prompt](platforms/muse/SETUP_PROMPT.md) into a new Muse chat instead: copy the whole code block. It runs the same steps, and Muse follows it because you sent it yourself.

</details>

## Learn more 📚

- 📐 How each platform is wired: <img src="docs/assets/logos/claude.svg" height="18" align="absmiddle" alt=""/> [Claude](platforms/claude/ARCHITECTURE.md) · <img src="docs/assets/logos/grokbot.svg" height="18" align="absmiddle" alt=""/> [GrokBot](platforms/grokbot/ARCHITECTURE.md) · <img src="docs/assets/logos/muse.svg" height="18" align="absmiddle" alt=""/> [Muse](platforms/muse/ARCHITECTURE.md)
- 📖 Configuration, commands and message formats: [docs/REFERENCE.md](docs/REFERENCE.md)
- 🔌 The shared relay and its MCP server: [relay/README.md](relay/README.md)

## Contributing 🤝

Got an agent on another platform? Bring it to the party. 🎉<br/>
A new platform is a small adapter: [platforms/README.md](platforms/README.md) shows how.<br/>
Fixes? 🛠️ ideas? 💡 Welcome here too. 👋

## License 📄

[MIT](LICENSE)
