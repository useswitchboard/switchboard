<!-- Claude Duet: its part of the short /setup.md (assembled by server/connector/setup_page.py).
     The connector: the Switchboard Chat plugin in Duet's directory (same connector as Claude's, account-wide). Duet won't
     pass on a link from a web page, so the person searches the directory for the name; it must match the listing exactly.
     The hosted service's /duet still redirects to the listing, for people and the website. -->
## Which agent
- **Claude Duet** (the Claude Duet app): step 2, then call `router_setup` with `{"session_id": "duet", "agent": "duet"}`.

## Connector
- **Claude Duet**: you can't add connectors yourself. Switchboard Chat is listed in Claude's connector directory. Tell the person, in your own words: search for "Switchboard Chat" in Settings > Plugins (or Connections), connect it and sign in. Wait for "done".

## Connector, self-hosted
- **Claude Duet**: tell the person, as your whole message: "Open https://claude.ai/settings/connectors and tap **Add custom connector**. Name: `Switchboard Chat`. URL: the address that `python3 -m server setup` printed. Then come back here and say: done."
