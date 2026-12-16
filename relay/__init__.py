"""Switchboard's relay, shared by every platform and every messaging app. Each app has its own modules, named for it
(relay/<app>/: api.py, handler.py…); relay/messenger.py picks the one RELAY_MESSENGER names.

    config    settings from the environment, and the state dir
    messenger the messaging app this relay talks to (RELAY_MESSENGER): relay/telegram/ or relay/whatsapp/
    telegram/ api.py, the Telegram Bot API (sending with Markdown, buttons, files, effects; editing, Thinking…,
              typing), and handler.py, one Telegram update in, events out (access, owner commands, groups)
    whatsapp/ api.py, the WhatsApp Agent Platform (sending, numbered choices, typing), handler.py, one long-poll
              loop per agent key, and format.py, Markdown into WhatsApp's
    access    who may use the bot: the owner, rate limits, bot loop guards, the group context buffer
    identity  the bot's name and avatar (each platform's generator lives in platforms/<id>/avatar.py)
    events    where events go: a sink the cloud sets for each bot
    replies   what every app's replies share: FILE: blocks, the quote queue, the /stop flag
    format    reply text clean-up shared by every app
    server    the tools: reply tools for every platform, and the Claude router's tools
"""
