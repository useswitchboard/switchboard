<!-- A Codex thread in ChatGPT: its part of the short /setup.md (assembled by server/connector/setup_page.py).
     The connector: ChatGPT's (server/agents/chatgpt/SETUP.md). -->
## Which agent
- **ChatGPT in a Codex thread** (ChatGPT's Codex section, with a `/workspace` shell): nothing can wake this chat, so the bot is answered only while your turn runs, and the person decides how long. Step 2 first, if you don't have the connector yet. Then, before you call any of its tools, ask them, as your whole message, and wait: "👉 Should I keep answering your bot until you tell me to stop? If so, say **yes**." After their yes, read `next_events`' description (its Setup part for you) and call `router_setup` as it says: `{"session_id": "<a short random word you make up once>", "app": "codex"}`.
