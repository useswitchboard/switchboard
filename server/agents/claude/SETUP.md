<!-- Claude in a Claude Code cloud session: its part of the short /setup.md (assembled by server/connector/setup_page.py). -->
## Which agent
- **Claude in a Claude Code cloud session** (you have `get_session`): step 2, then call `router_setup` with `{"session_id": "<get_session's id>"}`.

## Connector
- **Claude in a Claude Code cloud session**: you can't add connectors yourself. Send exactly this, and wait for "done": [Install Switchboard Chat]({{CLAUDE_ADD_LINK}}): install it and sign in.

## Which agent, self-hosted
- **Claude in a Claude Code cloud session** (you have `get_session`): step 2, then call `router_setup` with `{"session_id": "<get_session's id>"}`.
- **Claude Code on a computer** (you don't have `get_session`): step 2, then call `router_setup` with `{"session_id": "<a short random word you make up once>"}`. Use that word wherever a guide says get_session. Skip the steps for tools you don't have (set_session_title, get_environment, send_later).

## Connector, self-hosted
- **Claude in a Claude Code cloud session**: tell the person, as your whole message: "Open https://claude.ai/settings/connectors and tap **Add custom connector**. Name: `Switchboard Chat`. URL: the address that `python3 -m server setup` printed. Then come back here and say: done."
- **Claude Code on a computer**: tell the person, as your whole message: "In a terminal, run the `claude mcp add` command that `python3 -m server setup` printed. Then start Claude Code again and paste this link." Then stop: a session gets a new connector only when it starts.
