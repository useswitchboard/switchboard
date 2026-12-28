<!-- Claude Duet: its part of the short /setup.md (assembled by server/connector/setup_page.py).
     The connector: the Switchboard Chat plugin in Duet's directory (same connector as Claude's, account-wide). Duet won't
     pass on a link from a web page, so the person searches the directory for the name; it must match the listing exactly.
     The hosted service's /duet still redirects to the listing, for people and the website. -->
## Which agent
- **Claude Duet** (the Claude Duet app): step 2, then call `router_setup` with `{"session_id": "duet", "agent": "duet"}`.

## Connector
- **Claude Duet**: {{DUET_ADD}}

## Connector, self-hosted
- **Claude Duet**: tell the person, as your whole message: "Open https://claude.ai/settings/connectors and tap **Add custom connector**. Name: `Switchboard Chat`. URL: the address that `python3 -m server setup` printed. Then come back here and say: done."
