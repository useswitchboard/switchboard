"""Switchboard's Telegram relay, shared by every platform.

    config    settings from the environment, and the state dir
    telegram  the Telegram Bot API: sending (Markdown, buttons, files, effects), editing, Thinking…, typing
    access    who may use the bot: the owner, rate limits, bot loop guards, the group context buffer
    identity  the bot's name and avatar (each platform's generator lives in platforms/<id>/avatar.py)
    events    where events go: a sink set by the platform's poller or the MCP server
    handler   one Telegram update in, events out: access rules, owner commands, group membership
    poller    the single getUpdates loop, with the poll lock and 409 backoff
    server    the MCP server: reply tools for every platform, and the Claude router's poller
"""
