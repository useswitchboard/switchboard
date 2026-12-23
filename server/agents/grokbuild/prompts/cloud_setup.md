Set up Switchboard for my {{MESSENGER}} bot. One bot is one agent: one Grok Build automation answers every chat of one bot. Switchboard Cloud already runs the bot: it receives every message and wakes that automation. You only use this connector's tools ("Switchboard <tool>" below): there is no repo to clone, nothing to install and no bot token. Do the steps in order. Keep me posted with at most one short line per milestone, not a log.

1. Pick the bot, called BOT below (its @username). Call Switchboard bots: it prints BOT {"bot", "state", "connected"} lines.
   - A bot with "connected": true and "state": "free" (no automation answers it yet): that one.
   - Otherwise (every connected bot is "live"): ask me whether to set one of them up again or to add a new bot. For a new one, call Switchboard add_bot: it returns ADD {"link", "request"}. Give me the link (on it I create the bot: one tap in Telegram, or a new WhatsApp agent), then call add_bot with that request until it returns ADDED @<bot> (WAITING: call it again; EXPIRED: tell me, and start this step over).
   From here on, pass "bot": BOT in every Switchboard call.
2. Call Switchboard automation with "connector": this connector's exact name in my MCP list. It returns PAGE <link>. Give me the link in one line: "Open this page to create the automation and connect it: <link>". You can't create the automation yourself. Never ask me for its webhook address or auth header here: I paste them only on that page.
3. Call Switchboard automation with "wait": true until it returns CONNECTED BOT (WAITING: call it again; EXPIRED: go back to step 2).
4. Then tell me in one short line, like "✅ The bot is up and running. Let's start it: message BOT in {{MESSENGER}}." Don't list the setup checks.
