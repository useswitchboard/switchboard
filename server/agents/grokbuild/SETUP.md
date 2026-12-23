<!-- Grok Build: its part of the short /setup.md (assembled by server/connector/setup_page.py). -->
## Which agent
- **Grok Build** (formerly Cursor), in a Cloud chat: step 2, then call the Switchboard `prompt` tool with name `setup` and agent `grok-build`. A chat on the person's computer can't listen once the app closes: tell them "Start a new chat with Cloud selected, and paste this there."

## Connector
- **Grok Build**: a Switchboard connector from Grok Bot works for you too. If it's in your list but needs a sign-in, call its `mcp_auth`, and tell the person "Click Sign In." If there's none, you can't add it yourself: tell the person "Open https://grok.com/dashboard/plugins?mcp=add, enter the name `Switchboard` and the URL `{{PUBLIC}}/grok-build`, and click Add server. Then say done here." On "done", call `mcp_auth` on it, and go on in this same chat.
