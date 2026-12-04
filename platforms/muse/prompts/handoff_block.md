HANDOFF {{KEY}}: a new Telegram chat, "{{NAME}}", needs its own side chat. Do these in order, without asking me:
1. chat.create {"name": {{NAME_JSON}}, "context_mode": "fresh"} and note its chat_id.
2. muse.exec:  {{CLI}} route set {{KEY}} <that chat_id> {{NAME_SH}}
3. Make the calls it prints (a briefing for the new chat, then its hook). The chat's waiting messages go to it.
