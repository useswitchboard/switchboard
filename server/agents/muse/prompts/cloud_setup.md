{{> muse/setup_start}}

Sign-in: I connect you to Switchboard Cloud by logging in with Telegram on Muse's connection card; that also creates my bot. Never ask me for a key or token in chat.

{{> muse/setup_sb}}
3. Sign-in: run  SB sign-in . It prints SIGN_IN <address>. Then call credentials.request_api_access with provider "{{PROVIDER}}", api_hosts ["{{HOST}}"], auth_scheme "oauth2_code", authorization_url <that address, exactly as printed>, token_url "{{CLOUD}}/token", registration_url "{{CLOUD}}/register", issuer_domain "{{HOST}}", token_endpoint_auth_method "none", resource "{{CLOUD}}/muse", scopes "switchboard". Use exactly this provider name, even if you're already connected to Switchboard under another one: each Switchboard server has its own connection. If it says this connection already exists, go on. Otherwise give me its card, and wait until I've connected it (I log in with Telegram and create my bot).
   Once it's connected, your very next action is a message to me in this chat, before step 4 and before any command. Don't skip it: without it I see nothing for minutes and think that setup stopped. Send exactly this: "⏳ Almost there: I'm still setting up your bot. This can take a few minutes, and I'll tell you here when it's ready."
{{> muse/setup_steps}}
