NEW {{KEY}}: that chat asked for a fresh session (the relay already said so there). Do these in order, without asking me:
1. chat.create {"name": {{NAME_JSON}}, "context_mode": "fresh"} and note its chat_id.
2. muse.exec:  {{CLI}} route set {{KEY}} <that chat_id> {{NAME_SH}}
3. Make the calls it prints: it points hook {{HOOK}} at the new chat and archives the old side chat ({{OLD}}).
