# End-to-end: Muse

Read [README.md](README.md) first. Runner: Claude or Codex, with computer use on the Muse app. Telegram only: Muse is built into WhatsApp, so its sign-in page offers Telegram alone.

| Scenario | Telegram |
|---|---|
| S1–S10 | ✓ |

## Things to know

- Muse uses no connector. It downloads Switchboard's small `sb` client and adds one hook per bot: its worker hands new messages to the bot's Muse chat (request files in `~/switchboard-cloud/requests/<bot>/`), and that chat answers them with all its tools, posting nothing in Muse unless the owner is needed there.
- Muse checks with the user before following a page, going online or running code. Expect, and let the user approve: the setup page's safety check ("go ahead anyway?"), web access for the test server's host, and the **Connect** card (sign in with Telegram there; a new bot is created there too).
- Muse's memory spans all its chats, so a new Muse chat may still recall earlier talk: S6 and S10 judge the bot's replies, not Muse's memory.
- Replies take longer than Claude's: two agent runs (tens of seconds; a new group's first reply can take minutes).

## Clean state

Ask Muse to list its hooks, and remove any `switchboard*` hooks and the scheduled job `switchboard-keep-awake` from earlier runs (only within the cleanup the user authorized).

## S1. First setup

1. In a new Muse chat, paste only the setup link.
2. Approve Muse's checks as above. On the Connect card, the user signs in with Telegram and creates a new bot.
3. Pass: Muse says it's running and names the bot, its hook `switchboard-<bot>` is enabled, the scheduled job `switchboard-keep-awake` runs every 5 minutes, Muse tells the user about that job, and the bot says it's ready.
4. Close the Muse app for 20 minutes, then message the bot. Pass: it answers as fast as before, and the job posted nothing in Muse.

## S5

`/status` names Muse. Skip the `/new` step: a Muse bot has no `/new`. Pass: it's in neither the menu nor `/help`.

In the owner's DM, ask about something you told Muse in its app. Pass: it answers. Another person's DM or a group doesn't get it.

## Updating a bot

In the S1 chat, paste the setup link again, without naming the bot. Pass: Muse sets the same bot up again. It offers no link for a new bot, there is still one hook and one `switchboard-keep-awake` job, and the bot keeps answering.

## S6. Second bot

In another new Muse chat, paste the setup link. Pass: it doesn't take the first bot; it creates a new one with one tap, and adds that bot's hook. There is still one `switchboard-keep-awake` job. Each bot answers its own DM.

## S10. Moving the bot

Run setup again in a new Muse chat and ask it to use the S1 bot. Pass: that bot's hook remains (no duplicate), and the bot keeps answering.
