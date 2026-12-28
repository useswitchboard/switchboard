<!-- Grok Bot: its part of the short /setup.md (assembled by server/connector/setup_page.py). -->
## Which agent
- **Grok Bot**: step 2, then call the Switchboard `prompt` tool with name `setup`.

## Connector
- **Grok Bot**: add it yourself: a custom MCP server named `{{SHORT_NAME}}`, Remote HTTPS, URL `{{CONNECTOR}}`, no headers or OAuth client ID. If the Connect card takes a description, use "Sign in and pick your messaging app". When the card appears, say "Tap Connect, then pick your messaging app."

## Connector, self-hosted
- **Grok Bot**: tell the person, as your whole message: "In my connectors, add a custom connector. Name: `Switchboard`. URL: the address that `python3 -m server setup` printed. Run on: Grok Bot's computer (on This computer, the bot's routine can't use it). No headers and no client ID. Then come back here and say: done." No Connect card appears.
