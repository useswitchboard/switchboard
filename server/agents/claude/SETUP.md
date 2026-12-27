<!-- Claude Code, in a cloud session or on a computer: its part of the short /setup.md (assembled by server/connector/setup_page.py). -->
## Which agent
- **Claude Code**: first run `echo "${CLAUDE_CODE_REMOTE:-no} $CLAUDE_CODE_SESSION_ID"` in Bash. The desktop app has a `get_session` tool on a computer too, so that tool alone doesn't mean the cloud. **`true`: a cloud session.** Step 2, then call `router_setup` with `{"session_id": "<get_session's id>"}`. **`no`: the person's computer.** Before anything else, ask them "This session runs on your computer, so your bot will answer only while the computer is on and awake, with Claude Code open. I recommend a cloud session, which answers all the time: start a new session at claude.ai/code (or in the Claude app, with Cloud selected), and paste the setup link there. Or should I set it up here anyway?" If they want it here (yes, here, go): step 2, then call `router_setup` with `{"session_id": "<the id it printed>", "on_computer": true}`. If they choose the cloud, set up nothing here.

## Connector
- **Claude Code**: you can't add connectors yourself. Send exactly this, and wait for "done": [Install {{CHAT_NAME}}]({{CLAUDE_ADD_LINK}}): install it and sign in. On a computer, if the tools are still missing after that, run `echo "$CLAUDE_CODE_ENTRYPOINT"`. `claude-desktop`, the desktop app: tell the person "Press Cmd+R to reload the app, then say done here." (Ctrl+R on Windows). Anything else: "Type /reload-plugins, then say done here." Still missing: "Start a new session, and paste the setup link again. Claude Code has to be signed in with your Claude account." Then stop.

## Which agent, self-hosted
- **Claude in a Claude Code cloud session** (`echo ${CLAUDE_CODE_REMOTE:-no}` in Bash prints `true`): step 2, then call `router_setup` with `{"session_id": "<get_session's id>"}`.
- **Claude Code on a computer** (`echo ${CLAUDE_CODE_REMOTE:-no}` in Bash prints `no`): step 2, then call `router_setup` with `{"session_id": "<what `echo $CLAUDE_CODE_SESSION_ID` prints>", "on_computer": true}`. Skip the steps for tools you don't have (set_session_title, get_environment, send_later).

## Connector, self-hosted
- **Claude in a Claude Code cloud session**: tell the person, as your whole message: "Open https://claude.ai/settings/connectors and tap **Add custom connector**. Name: `Switchboard Chat`. URL: the address that `python3 -m server setup` printed. Then come back here and say: done."
- **Claude Code on a computer**: tell the person, as your whole message: "In a terminal, run the `claude mcp add` command that `python3 -m server setup` printed. Then start Claude Code again and paste this link." Then stop: a session gets a new connector only when it starts.
