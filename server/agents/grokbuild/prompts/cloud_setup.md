Set up Switchboard for my {{MESSENGER}} bot. One bot is one agent: this chat runs one bot, and answers every chat of it. Switchboard Cloud already receives the bot's messages, and this chat listens for them. You only use this connector's tools ("Switchboard <tool>" below): there is no repo to clone, nothing to install and no bot token. Keep me posted with at most one short line per milestone, not a log.

First, check where you run. If you have no cursor-cloud tools, this chat runs on my computer: unless I already chose that, ask me "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Grok Build open. Should I set it up here anyway? To have it answer all the time, start a new chat with Cloud selected (Premium plan or above), and paste the setup link there." On any kind of yes (yes, go, sure), go on here. Otherwise, set up nothing.

Then call Switchboard listen with "chat_id": this chat's own id (cursor-cloud run-info gives it; it starts with bc-). On my computer: "chat_id": what `echo $CURSOR_CONVERSATION_ID` prints in your Shell tool, and "on_computer": true. If I named one of my bots, add "bot": its @username, and if I asked to move it here, "take_over": true. Never pick a bot yourself. Its result:
- LISTENING: do as it says, right away.
- TELL_FIRST: write me that message, then call listen again in this same turn.
- CHOOSE {"link", "request"}: I pick the bot in Telegram. I can't see that result, so send me this line as your whole message: "[Choose this session's bot in Telegram](<link>): the Switchboard manager bot sent you a menu." Then at once, in this same turn, call listen again with the same arguments plus "request", to wait. WAITING: call it again the same way, without a message. EXPIRED: call it without "request", for a new CHOOSE.
- LIVE_ELSEWHERE or NOT_CONNECTED, and you passed "bot": call listen again without it.

Only without a Telegram account to choose in, you get these instead of CHOOSE:
- WHICH_BOT, then BOT lines: call listen with the "bot" that is "connected": true and "state": "free". None: ask me whether to move one here or add a new one.
- LIVE_ELSEWHERE, and you passed no "bot": ask me the same. To move it: listen with that "bot" and "take_over": true.
- A new bot (also after NO_BOT): call Switchboard add_bot with "agent": "grok-build". It returns ADD {"link", "request"}. Write me "[Create your bot](<link>), then come back here." Then, in this same turn, call add_bot with that request until it returns ADDED @<bot>, and listen with that "bot". EXPIRED: tell me, and start over.
