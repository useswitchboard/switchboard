"""Switchboard's relay, shared by every platform and every messaging app. Each app has its own modules, named for it
(relay/<app>/: api.py, handler.py…). One package serves every bot: relay/bot.py gives each its R, its own state.

    config    settings: the relay's own, and each bot's (its state dir, app and token)
    bot       one bot's relay, R: each module for this bot (R.access, R.handler…), with its own settings
    telegram/ api.py, the Telegram Bot API (sending with Markdown, buttons, files, effects; editing, Thinking…,
              typing), and handler.py, one Telegram update in, events out (access, owner commands, groups)
    whatsapp/ api.py, the WhatsApp Agent Platform (sending, numbered choices, typing), handler.py, one long-poll
              loop per agent key, and format.py, Markdown into WhatsApp's
    access    who may use the bot: the owner, rate limits, bot loop guards, the group context buffer
    identity  the bot's name and avatar (each platform's generator lives in cloud/<id>/avatar.py)
    events    where events go: a sink the cloud sets for each bot
    replies   what every app's replies share: FILE: blocks, the quote queue, the /stop flag
    format    reply text clean-up shared by every app
    server    the tools: reply tools for every platform, and the Claude router's tools
"""
