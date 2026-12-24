{{> muse/setup_start}}

The key: I set up this Switchboard server myself, and it gave me a key. You connect with it: I type it into Muse's connection card. Never ask me for a key or token in chat.

{{> muse/setup_sb}}
3. The connection: call credentials.request_api_access with provider "{{PROVIDER}}", api_hosts ["{{HOST}}"], auth_scheme "api_key", placement "bearer_header". Use exactly this provider name, even if you're already connected to Switchboard under another one: each Switchboard server has its own connection. If it says this connection already exists, go on. Otherwise give me its card, tell me "Type your server's key into the card, not into this chat. `python3 -m server setup` printed it.", and wait until I've connected it. If step 4 then says NEEDS_LOGIN, the connection has another key: ask me to disconnect it in Muse's Settings > Connectors, and do this step again.
{{> muse/setup_steps}}
