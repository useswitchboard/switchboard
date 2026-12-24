"""Switchboard: one server that runs every bot (app.py), each with its own relay, R (relay.py).

    app.py      the web server: the HTTP and MCP endpoint, the bots' start
    hosted/     the hosted server's start: accounts, sign-in pages, the list of bots, the handover
    bot.py      one bot: its agent's tools, the watchdog, setup
    relay.py    one bot's relay, R: each module for this bot (R.access, R.handler…), with its own settings
    apps/       the messaging apps (telegram/, whatsapp/) and what they share
    agents/     the agent platforms (claude/, duet/, chatgpt/, grokbot/, muse/)
    connector/  what agents call over MCP: the tools, the ANSWER block, the guides and prompts
    storage/    routing state, the Postgres snapshots, sealed keys
    account/    sign-in, and which bots a connector runs
"""
