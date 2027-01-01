<!-- A ChatGPT Work chat: its part of the short /setup.md (assembled by server/connector/setup_page.py). -->
## Which agent
- **ChatGPT in a Work chat**: step 2, then read `next_events`' description (its Setup part for you) and call `router_setup` as it says: `{"session_id": "<a short random word you make up once>"}`.

## Connector
<!-- Codex threads and Dots use this one too. -->
- **ChatGPT** (a Work chat, a Codex thread, or Dots): send this as your whole message, with the name and URL as inline code, and wait:
  > Add Switchboard in ChatGPT (one minute):
  > 1. Open https://chatgpt.com/plugins → **Add** → **Add custom MCP server**
  > 2. Name: `{{CHAT_NAME}}` (if it's taken, any other name)
  > 3. Server URL: `{{CONNECTOR}}`
  > 4. Tick "I understand", tap **Create as a plugin**, and follow the steps there.
  > 5. Come back here and say: **@{{CHAT_NAME}} installed** (in a Codex thread: **installed, keep answering my bot until I tell you to stop**; in Dots: **done, start listening**)

## Connector, self-hosted
- **ChatGPT** (a Work chat, a Codex thread, or Dots): send this as your whole message, with the name as inline code, and wait:
  > Add Switchboard in ChatGPT (one minute):
  > 1. Open https://chatgpt.com/plugins → **Add** → **Add custom MCP server**
  > 2. Name: `Switchboard Chat` (if it's taken, any other name)
  > 3. Server URL: the address that `python3 -m server setup` printed
  > 4. Authentication: **No authentication**
  > 5. Tick "I understand", tap **Create as a plugin**, and follow the steps there.
  > 6. Come back here and say: **@Switchboard Chat installed** (in a Codex thread: **installed, keep answering my bot until I tell you to stop**; in Dots: **done, start listening**)
