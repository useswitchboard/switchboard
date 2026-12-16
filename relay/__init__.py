"""Switchboard's relay, shared by every platform and every messaging app. Each app has its own modules, named for it
(<app>.py, <app>_handler.py…); relay/messenger.py picks the one RELAY_MESSENGER names.

    config    settings from the environment, and the state dir
    messenger the messaging app this relay talks to (RELAY_MESSENGER): telegram or whatsapp
    telegram  the Telegram Bot API: sending (Markdown, buttons, files, effects), editing, Thinking…, typing
    whatsapp  the WhatsApp Agent Platform: sending, numbered choices, typing
    access    who may use the bot: the owner, rate limits, bot loop guards, the group context buffer
    identity  the bot's name and avatar (each platform's generator lives in platforms/<id>/avatar.py)
    events    where events go: a sink the cloud sets for each bot
    telegram_handler  one Telegram update in, events out: access rules, owner commands, group membership
    whatsapp_handler  one long-poll loop per WhatsApp agent key, each message turned into the same events
    format    reply text clean-up shared by every app; whatsapp_format turns Markdown into WhatsApp's
    server    the tools: reply tools for every platform, and the Claude router's tools
"""
