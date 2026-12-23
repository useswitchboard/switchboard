<!-- Grok Build: its part of the short /setup.md (assembled by server/connector/setup_page.py). -->
## Which agent
- **Grok Build** (formerly Cursor), in a Cloud chat: step 2, then call the Switchboard `prompt` tool with name `setup` and agent `grok-build`. In a chat on the person's computer (no `cursor-cloud` tools): set up nothing, tell them "Switchboard doesn't support Grok Build chats on your computer yet. Start a new chat with Cloud selected (Premium plan or above), and paste the setup link there." and stop.

## Connector
- **Grok Build**: a Switchboard connector from Grok Bot works for you too. If it's in your list but needs a sign-in, call its `mcp_auth`, and tell the person "Click Sign In." If there's none, you can't add it yourself: tell the person "Open https://grok.com/dashboard/plugins?mcp=add, enter the name `Switchboard` and the URL `{{PUBLIC}}/grok-build`, and click Add server. Then say done here." On "done", call `mcp_auth` on it, and go on in this same chat.
