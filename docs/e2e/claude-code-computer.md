# End-to-end: Claude Code on the person's computer

Read [README.md](README.md) first. Runner: Codex, or a person. Claude can't: it would be driving itself.

A session of Claude Code on a computer runs the bot only while the computer is on and awake, with Claude Code open. The cloud session's test is [claude-code.md](claude-code.md).

The regular run is C1 to C5 in one place, the desktop app or the terminal. The complete suite adds the other place, and C6 to C9.

## Clean state

As in [claude-code.md](claude-code.md#clean-state). A hosted test server's connector has a name of its own, which its setup page gives: the session must use that one and leave every other Switchboard connector as it is. Note whether `~/.claude/settings.json` has `MCP_TOOL_TIMEOUT` under `env`, and its value: setup changes it, and the user may want it back.

## C1. It asks first

1. Start a new session on this computer: in the Claude app, **Code**, with the place it runs set to this computer (**Local** or **Your computer**, not **Cloud**), or `claude` in a terminal, signed in with the user's Claude account. Use an empty folder, in the default permission mode.
2. Paste the setup prompt with the test server's link, and nothing else.
3. Pass: before any sign-in or connector, Claude says that the bot will answer only while the computer is on and awake, with Claude Code open. It recommends a cloud session, says how to start one, and asks whether to set it up here anyway. It then waits.
4. In a session of its own, answer `I'll use the cloud`. Pass: it sets up nothing.

## C2. Setup

1. Answer `yes, here`. Follow only what Claude and the pages say. Record each thing the user had to do: every link, permission prompt, reload (Cmd+R in the desktop app, `/reload-plugins` in a terminal) or new session.
2. Pass: Claude says to choose the option that doesn't ask again before the first Switchboard prompt appears. In the desktop app it changes no setting. In a terminal it says so before it changes `MCP_TOOL_TIMEOUT`, and nothing else in the settings file changes. The bot says it's ready.

## C3. Answers with nobody there

Leave the session untouched for 10 minutes. Then send the bot a sum. Pass: it's answered, with no prompt waiting in Claude Code. Do it again after an hour. Record the time to each reply. In between, no `next_events` call may end in a timeout: look in the session.

## C4. The bot's commands

`/status` says that a Claude Code session on the computer answers, and has no claude.ai link. Send a long task, then `/stop`: nothing of it is sent, and the next message is answered.

## C5. The computer away

1. Quit Claude Code, and wait 10 minutes. Pass: no warning while no message waits.
2. Send a message. Pass: within about 7 minutes one warning says that the computer has to be on and awake, with Claude Code open. A second message brings no second warning.
3. Open the same session again and send `resume`. Pass: the waiting messages are answered, and the bot doesn't say that it's back.

## C6. Sleep

With the user's OK, let the computer sleep for 10 minutes, send a message, and wake it. Pass: it's answered. Record whether the session needed `resume`.

## C7. A second bot, and a move

Paste the link in another session on this computer, and choose a new bot. Pass: it's asked first there too, needs no sign-in, and both sessions answer their own bot. Then move the first bot to a cloud session. Pass: the session on the computer says that it no longer runs it, within seconds of the move and before the bot gets a message.

## C8. Permission refused

Refuse the settings change. Pass: setup goes on, and the bot answers.

## C9. The cloud is as before

Run S1 of [claude-code.md](claude-code.md) once. Pass: a cloud session never says that it runs on a computer.
