# End-to-end: Claude Code (cloud session)

Read [README.md](README.md) first. Runner: Claude or Codex, driving claude.ai/code in the user's browser (Claude can also use the desktop app).

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5–S8, S10 | ✓ | ✓ |
| S4, S9 (groups) | ✓ | n/a |

## Clean state

Open `https://claude.ai/plugins`, choose **Show all: Your plugins**, and wait for the whole list. Check **Active** and all of **Not active**. Remove Switchboard connectors for the test server with **More actions → Remove → Delete**, reload, and check they're gone. If your browser tools can't open that page, ask the user to do it.

## S1. First setup

1. Copy the setup prompt from the product website, and change only its URL to the test server's. Record the exact prompt.
2. In the Claude desktop app or claude.ai/code, start a **new** session in a **Cloud** environment, and paste the prompt with nothing else.
3. Follow Claude's connector link (in the current interface: **Continue → Confirm and add → Connect**). Check the URL is the test server's. The user adds the connector if your tools can't.
4. If Claude shows the **Update environment** card (for `MCP_TOOL_TIMEOUT`), the user taps it.
5. On Switchboard's sign-in page:
   - **Telegram:** pick Telegram (on a Telegram-only server: plug the cord, or tap Telegram in the scene). If Chrome offers to open the Telegram app, cancel and use the page's own **use Telegram Web** link (under **No Switchboard chat in Telegram?**): it opens Telegram Web A (t.me's "Open in Web" may pick Web K, which can't create bots). In the manager bot, answer the current request: **Create a new bot**, then **Create**. Tap **Start** in the new bot if asked.
   - **WhatsApp:** pick WhatsApp. The user creates an agent (**Settings → Agents**), copies its API key, pastes it on the sign-in page, and says "hi" to the agent.
6. The bot must tell the user to go back to Claude and say `done`. If it doesn't, that's a finding: don't send `done` from prior knowledge. Otherwise send exactly `done` in the same session.
7. Pass: the connector is connected, Claude says Switchboard is running and keeps a `next_events` loop going, the session renamed itself after the bot, and the bot says it's ready.

Corroborate S2 by reading the session: the marker arrived in an `ANSWER` block, and the session called `send`.

## S5

`/status` links this Claude Code session. Corroborate `/stop` in the session (the task was cancelled), without messaging it.

## S6. Second bot

In another new cloud session, paste the setup link. The connector is already there, so expect no sign-in.
- **Telegram:** the manager bot DMs a menu naming this session; choose a new bot and create it with one tap. The session then runs the new bot.
- **WhatsApp:** the session asks for a new WhatsApp agent: the user creates one and connects it as in S1.

Pass also: the S1 session still runs its bot.

## S10. Moving the bot

In another new cloud session, paste the setup link while the S1 session runs. Expect the session not to ask in Claude: on Telegram it shows a "Choose this session's bot in Telegram" link (no bot names) and the manager bot DMs a menu with "Move @<bot> here"; on WhatsApp the session asks the user. After the tap (or answer), the new session gets `RUNNING @<bot>` and renames itself, and the S1 session gets `MOVED` and stops its loop without retrying. Check the move never happened before the user confirmed.
