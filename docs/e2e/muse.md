# End-to-end: Muse

Read [README.md](README.md) first. Runner: Claude or Codex, with computer use on the Muse app. Telegram only: Muse is built into WhatsApp, so its sign-in page offers Telegram alone.

| Scenario | Telegram |
|---|---|
| S1–S10 | ✓ |

## Things to know

- Muse uses no connector. It downloads Switchboard's small `sb` client and adds two hooks per bot: the relay hook's worker hands new messages to the bot's Muse chat (request files in `~/switchboard-cloud/requests/<bot>/`), and that chat answers them with all its tools, posting nothing in Muse unless the owner is needed there. The second hook wakes only for a request left waiting over a minute.
- Muse checks with the user before following a page, going online or running code. Expect, and let the user approve: the setup page's safety check ("go ahead anyway?"), web access for the test server's host, and the **Connect** card (sign in with Telegram there; a new bot is created there too).
- Muse's memory spans all its chats, so a new Muse chat may still recall earlier talk: S6 and S10 judge the bot's replies, not Muse's memory.
- Replies take longer than Claude's: two agent runs (tens of seconds; a new group's first reply can take minutes).

## Clean state

Ask Muse to list its hooks, and remove any `switchboard*` hooks from earlier runs (only within the cleanup the user authorized).

## S1. First setup

1. In a new Muse chat, paste only the setup link.
2. Approve Muse's checks as above. On the Connect card, the user signs in with Telegram and creates a new bot.
3. Pass: Muse says it's running and names the bot, it has two hooks, `switchboard-<bot>` and `switchboard-telegram-requests-<bot>`, both enabled, and the bot says it's ready.
4. Muse's test: mention the bot in a group (👀, then the reply there, nothing in the Muse chat); ask for something in a signed-in account (an "on it" message, then the result); ask "what's going on?" while it runs (a status answer, not a second run).

## S5

`/status` names Muse.

## S6. Second bot

In another new Muse chat, paste the setup link. Pass: it doesn't take the first bot; it creates a new one with one tap, and adds that bot's two hooks. Each bot answers its own DM.

## S10. Moving the bot

Run setup again in a new Muse chat and ask it to use the S1 bot. Pass: that bot's two hooks remain (no duplicates), and the bot keeps answering.
