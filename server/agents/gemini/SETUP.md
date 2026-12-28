<!-- Gemini in its Agent chat: its part of the short /setup.md (assembled by server/connector/setup_page.py). The link fills in Gemini's
     "add a custom connector" form. Google doesn't document it (tried 2026-12-28). -->
## Which agent
- **Gemini in its Agent chat** (gemini.google.com/agent): step 2, then read `next_events`' description (its Setup part for you) and call `router_setup` with `{"session_id": "gemini"}`.
- **Gemini in any other chat**: tell the person "Switchboard runs in Gemini's Agent. Open https://gemini.google.com/agent and paste this link there." Then stop.

## Connector
- **Gemini**: send exactly this, and wait for "done": [Add Switchboard to Gemini](https://gemini.google.com/customize/connectors?mcp_url={{CONNECTOR}}): add it, sign in, and click **Connect** when you're back in Gemini. Then open Switchboard in the list of connectors, and set **Read only** and **Write/delete** to **Allow**, so your bot doesn't get stuck waiting for permission. Then come back here and say: done.

## Connector, self-hosted
- **Gemini**: tell the person, as your whole message: "Open the link for Gemini that `python3 -m server setup` printed, and connect. Then come back here and say: done. If I ask whether Switchboard may do something, choose **Always allow**."
